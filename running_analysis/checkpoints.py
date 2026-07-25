"""Checkpoint time trials: falsifiable forecasts along the plan.

Each checkpoint's predicted time is projected to the checkpoint's OWN date, not
today, so the runner can verify the plan is working (or find out that it isn't).
"""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date

from .config import DEFAULTS, AnalysisConfig
from .athlete import AthleteProfile
from .goals import GoalTarget
from .race_fitness import CurrentFitness
from . import scenarios, sessions as sessions_mod, week_builder

_QUALITY_KINDS = ("threshold", "intervals", "reps")


@dataclass(frozen=True)
class Checkpoint:
    date: str
    week_index: int
    distance_m: float
    predicted_time_s: float
    predicted_pace_s_per_km: float
    predicted_avg_hr: float | None
    low_time_s: float
    high_time_s: float
    tolerance_s: float
    is_goal_race: bool
    notes: tuple[str, ...] = ()


def checkpoint_distance_for(goal_distance_m, week_long_run_m=None, kind=None,
                            cfg: AnalysisConfig = DEFAULTS) -> float:
    """The largest candidate distance at or below half the goal distance.

    Endurance goals check the week's long run instead -- the thing being trained
    is duration on feet, not a shorter time trial.
    """
    if kind == "endurance_target" and week_long_run_m:
        return float(week_long_run_m)
    if not goal_distance_m:
        return cfg.plan_min_checkpoint_m
    half = float(goal_distance_m) / 2.0
    candidates = [d for d in cfg.plan_checkpoint_distances_m if d <= half]
    return max(candidates) if candidates else cfg.plan_min_checkpoint_m


def _checkpoint_day(week) -> str | None:
    """The week's first quality day, else its long-run day, else its first run.

    Returns None when the week has no training days at all (e.g. a fully
    blacked-out week) -- falling back to `week.start_date` in that case would
    land the checkpoint squarely inside the blackout that emptied the week.
    """
    runs = [d for d in week.days if d.session is not None and d.session.kind != "rest"]
    if not runs:
        return None
    for day in runs:
        if day.session.kind in _QUALITY_KINDS:
            return day.date
    for day in runs:
        if day.session.kind == "long":
            return day.date
    return runs[0].date


def _long_run_m(week) -> float | None:
    longs = [d.session.distance_m for d in week.days
             if d.session is not None and d.session.kind == "long"]
    return max(longs) if longs else None


def reanchor_fitness_for_date(fitness: CurrentFitness, when, blackouts: frozenset,
                              cfg: AnalysisConfig = DEFAULTS) -> CurrentFitness:
    """H: a checkpoint's own predicted time/pace/HR must start from the same
    blackout-re-anchored VDOT baseline that `week_builder` prescribes THAT
    checkpoint's week's other sessions from -- not the raw, un-re-anchored
    `fitness`. Pre-fix, a checkpoint falling in a week re-anchored after a
    qualifying blackout (`week_builder.vdot_for_week`) had its prediction
    computed from the un-re-anchored fitness while the rest of that week's
    sessions were prescribed from the re-anchored/decaying VDOT -- a ~28
    s/km gap between "what this checkpoint predicts" and "the pace prescribed
    around it". Returns `fitness` unchanged when no re-anchor applies (the
    overwhelmingly common case, and the only case exercised by callers that
    never pass blackouts).
    """
    if fitness.vdot is None:
        return fitness
    week_start = week_builder.week_start_for(when)
    reanchored, _ = week_builder.vdot_for_week(week_start, fitness.vdot, blackouts, cfg)
    if reanchored == fitness.vdot:
        return fitness
    return replace(fitness, vdot=reanchored)


def _predict(distance_m, fitness, today, when, profile, cs_fit, ref_effort,
             cfg, week_index, is_goal_race, blackouts=frozenset(), notes=()) -> Checkpoint:
    fitness = reanchor_fitness_for_date(fitness, when, blackouts, cfg)
    projection = scenarios.project_to_date(
        fitness, today, when, distance_m, cfg, cs_fit, ref_effort)
    time_s = projection.mid.central_time_s
    pace = time_s / (distance_m / 1000.0)
    projected_vdot, _, _ = scenarios.project_vdot(fitness, today, when, cfg)
    return Checkpoint(
        date=str(when),
        week_index=week_index,
        distance_m=distance_m,
        predicted_time_s=time_s,
        predicted_pace_s_per_km=pace,
        predicted_avg_hr=sessions_mod.hr_for_pace(pace, projected_vdot, profile, cfg),
        low_time_s=projection.low_time_s,
        high_time_s=projection.high_time_s,
        tolerance_s=(projection.high_time_s - projection.low_time_s) / 2.0,
        is_goal_race=is_goal_race,
        notes=notes,
    )


def schedule_checkpoints(weeks, goal_target: GoalTarget, fitness: CurrentFitness,
                         today, profile: AthleteProfile, target_date=None,
                         cs_fit=None, ref_effort=None,
                         cfg: AnalysisConfig = DEFAULTS,
                         blackouts: frozenset = frozenset()
                         ) -> tuple[list[Checkpoint], list[str]]:
    if fitness.vdot is None or not weeks:
        return [], []

    out: list[Checkpoint] = []
    warnings: list[str] = []
    # M16: an endurance_target checkpoint follows that week's long run, which
    # dips on scheduled down-weeks -- tracked here so the checkpoint SERIES
    # is non-decreasing even though the underlying long run isn't, letting
    # the runner compare consecutive checkpoints as genuine progress.
    best_endurance_m = 0.0
    # G: M16's non-decreasing clamp above was endurance_target-only, so every
    # OTHER goal kind's checkpoint distance could still oscillate across a
    # scheduled down-week (10K, 10K, 21.1K, 10K, 21.1K, ...) purely because
    # that week's long run happened to be shorter, even though the runner's
    # fitness never regressed. Track the same running best for every other
    # kind so consecutive checkpoints stay comparable.
    best_non_endurance_m = 0.0
    for week in weeks:
        if week.index % cfg.plan_checkpoint_every_weeks != 0:
            continue
        if week.phase_name == "taper":
            continue  # racing into a taper defeats its purpose
        day = _checkpoint_day(week)
        if day is None:
            continue  # no training days this week (e.g. fully blacked out)
        distance_m = checkpoint_distance_for(
            goal_target.distance_m, _long_run_m(week), goal_target.kind, cfg)
        if goal_target.kind == "endurance_target":
            distance_m = max(distance_m, best_endurance_m)
            best_endurance_m = distance_m
        else:
            # NEW-7/NEW-8: a time trial is only a meaningful (and safe)
            # checkpoint relative to what the runner has actually built up
            # to -- the week's LONG RUN, not its entire planned volume (a
            # week's volume is spread across several easy days; a single
            # max-effort time trial at 2-3x the longest run the runner has
            # actually run is an injury mechanism, not a checkpoint). When
            # the ideal sub-distance isn't supportable, fall back to the
            # largest configured checkpoint distance the long run CAN
            # support instead of silently dropping the checkpoint outright
            # -- across a whole plan that silent drop can delete every
            # non-goal checkpoint with no warning at all.
            long_run_m = _long_run_m(week) or 0.0
            if distance_m > long_run_m:
                fallback = [d for d in cfg.plan_checkpoint_distances_m
                           if d <= long_run_m]
                if fallback:
                    distance_m = max(fallback)
                else:
                    warnings.append(
                        f"Week {week.index}: no configured checkpoint distance "
                        f"fits this week's {long_run_m / 1000:.1f} km long run; "
                        "no checkpoint scheduled this week.")
                    continue
            # G: mirror the endurance_target clamp above -- a distance already
            # proven at an earlier checkpoint stays available through a later
            # down-week's shrunk long run, the same precedent M16 already
            # accepted for endurance_target.
            distance_m = max(distance_m, best_non_endurance_m)
            best_non_endurance_m = distance_m
        out.append(_predict(
            distance_m, fitness, today, day, profile,
            cs_fit, ref_effort, cfg, week.index, False, blackouts=blackouts,
            notes=("Run this as a genuine time trial on a flat route; a result "
                   "outside the tolerance means the plan needs retuning.",)))

    # I3: a target_date in the past is treated as absent everywhere else in
    # the plan (feasibility.horizon_weeks); the goal race must not be the one
    # place that still schedules against it literally.
    if (target_date is not None and goal_target.distance_m
            and date.fromisoformat(str(target_date)) > date.fromisoformat(str(today))):
        # NEW-17: the earlier blackout guard (I4/`_checkpoint_day`) only
        # covers non-goal checkpoints picked FROM a week's own days; the
        # goal race is scheduled against `target_date` directly and must be
        # checked against the blackout set the same way.
        if date.fromisoformat(str(target_date)) in blackouts:
            warnings.append(
                f"The goal race date {target_date} falls inside a declared "
                "blackout; it is still scheduled here, but resolve that "
                "conflict (move the race date or the blackout).")
        out.append(_predict(
            float(goal_target.distance_m), fitness, today, target_date, profile,
            cs_fit, ref_effort, cfg, weeks[-1].index, True, blackouts=blackouts,
            notes=("Goal race.",)))

    return out, warnings
