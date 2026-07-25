"""Is the goal reachable by the requested date? Answer honestly, then plan anyway.

A plan is always generated regardless of verdict; when a goal is out of reach the
plan targets the projected fitness instead and the report says so.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

from .config import DEFAULTS, AnalysisConfig
from .goals import GoalTarget
from .race_fitness import CurrentFitness
from . import scenarios

VERDICTS: tuple[str, ...] = (
    "comfortable", "realistic", "ambitious", "out_of_reach", "not_applicable",
)

# Severity order for combining two verdicts on one goal (worse wins).
_VERDICT_RANK: dict[str, int] = {
    "comfortable": 0, "realistic": 1, "ambitious": 2, "out_of_reach": 3,
}


def worse_verdict(a: str, b: str) -> str:
    return a if _VERDICT_RANK[a] >= _VERDICT_RANK[b] else b


@dataclass(frozen=True)
class Feasibility:
    kind: str
    verdict: str
    required: float | None
    projected: float | None
    projected_low: float | None
    projected_high: float | None
    earliest_date: str | None
    weeks_available: float
    notes: tuple[str, ...] = ()
    # Populated only when a goal has BOTH a fitness (VDOT) dimension and a
    # volume dimension (currently: speed_target) -- `required`/`projected`
    # above stay VDOT-only so single-dimension callers are unaffected; the
    # volume dimension lives here so the report can label the units apart.
    required_volume_m: float | None = None
    projected_volume_m: float | None = None
    volume_verdict: str | None = None


def horizon_weeks(today, target_date, cfg: AnalysisConfig = DEFAULTS) -> float:
    """Weeks to the target date; the default horizon if absent or already past."""
    if target_date is None:
        return float(cfg.plan_default_weeks)
    weeks = (date.fromisoformat(str(target_date))
             - date.fromisoformat(str(today))).days / 7.0
    return float(cfg.plan_default_weeks) if weeks <= 0 else weeks


def _date_after_weeks(today, weeks: float) -> str:
    return str(date.fromisoformat(str(today)) + timedelta(days=int(round(weeks * 7))))


def horizon_end_date(today, target_date, cfg: AnalysisConfig = DEFAULTS) -> str:
    """The date the horizon ends, substituting a default when none was given."""
    return _date_after_weeks(today, horizon_weeks(today, target_date, cfg))


def _earliest_vdot_date(required: float, fitness: CurrentFitness, today,
                        cfg: AnalysisConfig) -> tuple[str | None, tuple[str, ...]]:
    gap = required - fitness.vdot
    if gap <= 0:
        return str(date.fromisoformat(str(today))), ()
    slope = min(fitness.slope_per_week, cfg.proj_max_vdot_gain_per_week)
    # E: a slope this close to zero is flat for any practical horizon -- left
    # unguarded, `gap / slope` for e.g. slope_per_week=1e-15 produces a
    # horizon of years-to-millennia, and `_date_after_weeks` raises
    # OverflowError building the timedelta. Treat it the same as slope <= 0
    # rather than let that exception propagate into the broad except in
    # cli.run_plan's goal loop, which used to silently drop the ENTIRE goals
    # section (and the goal-derived volume floor with it) for a single
    # plateaued goal.
    if slope <= cfg.plan_flat_slope_epsilon:
        return None, (
            "The current fitness trend is flat or declining, so this goal is not "
            "reached on the present trajectory; the plan aims to change that trend.",
        )
    return _date_after_weeks(today, gap / slope), ()


def _assess_vdot(goal_target: GoalTarget, fitness: CurrentFitness, today,
                 target_date, weeks: float, cfg: AnalysisConfig) -> Feasibility:
    end = horizon_end_date(today, target_date, cfg)
    mid, low, high = scenarios.project_vdot(fitness, today, end, cfg)
    required = goal_target.required_vdot

    if required <= low:
        verdict = "comfortable"
    elif required <= mid:
        verdict = "realistic"
    elif required <= high:
        verdict = "ambitious"
    else:
        verdict = "out_of_reach"

    earliest, notes = _earliest_vdot_date(required, fitness, today, cfg)
    if verdict == "out_of_reach":
        notes += ("Sessions target the projected fitness rather than the goal; "
                  "retune the goal or the date.",)
    return Feasibility(
        kind=goal_target.kind, verdict=verdict, required=required,
        projected=mid, projected_low=low, projected_high=high,
        earliest_date=earliest, weeks_available=weeks,
        notes=notes + goal_target.notes,
    )


def _assess_volume(goal_target: GoalTarget, today, weeks: float,
                   current_weekly_m, cfg: AnalysisConfig) -> Feasibility:
    peak = goal_target.required_peak_weekly_m

    if not current_weekly_m or current_weekly_m <= 0:
        return Feasibility(
            kind=goal_target.kind, verdict="out_of_reach", required=peak,
            projected=0.0, projected_low=None, projected_high=None,
            earliest_date=None, weeks_available=weeks,
            notes=("No recent running volume to ramp from; establish a base of "
                   "easy running before targeting a distance.",) + goal_target.notes,
        )

    if peak <= current_weekly_m:
        # I: without this note, a goal whose volume requirement is already
        # met renders as a flat line for the ENTIRE plan under base/build/
        # peak headings with nothing explaining why -- looking like a plan
        # that forgot to ramp, rather than one deliberately holding volume
        # steady because this goal is pursued through intensity instead.
        return Feasibility(
            kind=goal_target.kind, verdict="comfortable", required=peak,
            projected=float(current_weekly_m), projected_low=None,
            projected_high=None, earliest_date=str(date.fromisoformat(str(today))),
            weeks_available=weeks,
            notes=("Current weekly volume already supports this distance; volume "
                  "is held steady rather than ramped further, and this goal is "
                  "pursued through quality/intensity emphasis instead of "
                  "additional volume.",) + goal_target.notes,
        )

    # NEW-2: the plan itself (periodization.weekly_volumes) never lets the
    # peak week exceed `plan_peak_volume_cap_mult` x current volume, no
    # matter what a goal's distance implies -- so scoring the ramp against an
    # uncapped literal requirement while every other number in the report
    # (periodization's actual peak, the overview table) reflects the capped
    # plan produced self-contradicting reports: a "comfortable" verdict next
    # to a peak the plan will never reach. When the cap binds, this
    # dimension can be at best 'ambitious', never 'comfortable'.
    achievable_peak = current_weekly_m * cfg.plan_peak_volume_cap_mult
    capped_by_ceiling = peak > achievable_peak
    plan_peak = min(peak, achievable_peak)

    # Weeks of compounding ramp needed, inflated for the recovery-week overhead.
    ramp_weeks = (math.log(peak / current_weekly_m)
                  / math.log(1.0 + cfg.plan_max_volume_ramp_pct))
    overhead = cfg.plan_down_week_every / (cfg.plan_down_week_every - 1)
    needed = ramp_weeks * overhead

    if needed <= weeks * cfg.plan_feasibility_comfortable_frac:
        verdict = "comfortable"
    elif needed <= weeks:
        verdict = "realistic"
    elif needed <= weeks * cfg.plan_feasibility_ambitious_frac:
        verdict = "ambitious"
    else:
        verdict = "out_of_reach"
    if capped_by_ceiling:
        verdict = worse_verdict(verdict, "ambitious")

    notes: tuple[str, ...] = (
        f"Needs about {needed:.0f} ramp weeks at "
        f"{cfg.plan_max_volume_ramp_pct * 100:.0f}%/week from "
        f"{current_weekly_m / 1000:.1f} km to a {peak / 1000:.1f} km peak week.",
    )
    if capped_by_ceiling:
        notes += (
            f"The goal implies a {peak / 1000:.1f} km peak week, above the "
            f"{achievable_peak / 1000:.1f} km safe ceiling "
            f"({cfg.plan_peak_volume_cap_mult:.1f}x current volume) the plan "
            "will actually build to; this dimension cannot be rated better "
            "than 'ambitious'.",
        )
    if verdict == "out_of_reach":
        notes += ("The plan ramps as far as is safe within the horizon rather "
                  "than reaching the target distance.",)
    return Feasibility(
        kind=goal_target.kind, verdict=verdict, required=peak,
        projected=float(plan_peak), projected_low=None, projected_high=None,
        earliest_date=_date_after_weeks(today, needed), weeks_available=weeks,
        notes=notes + goal_target.notes,
    )


def _assess_dual(goal_target: GoalTarget, fitness: CurrentFitness, today,
                 target_date, weeks: float, current_weekly_m,
                 cfg: AnalysisConfig) -> Feasibility:
    """A goal with BOTH a required VDOT and a required peak weekly volume
    (currently: speed_target). A goal must never read comfortable on fitness
    alone when the plan will not build the distance, so both dimensions are
    scored and the worse verdict wins; the earliest date the goal is truly
    reached is the later of the two (both conditions must hold at once).
    """
    volume_feas = _assess_volume(goal_target, today, weeks, current_weekly_m, cfg)

    if fitness.vdot is None:
        notes = (("Current fitness could not be estimated, so only the volume "
                  "dimension of this goal could be assessed.",)
                  + volume_feas.notes)
        return Feasibility(
            kind=goal_target.kind, verdict=volume_feas.verdict,
            required=None, projected=None, projected_low=None, projected_high=None,
            earliest_date=volume_feas.earliest_date, weeks_available=weeks,
            notes=tuple(dict.fromkeys(notes)),
            required_volume_m=volume_feas.required,
            projected_volume_m=volume_feas.projected,
            volume_verdict=volume_feas.verdict,
        )

    vdot_feas = _assess_vdot(goal_target, fitness, today, target_date, weeks, cfg)
    verdict = worse_verdict(vdot_feas.verdict, volume_feas.verdict)
    # NEW-3: a None earliest_date on either dimension means "not reached on
    # this trajectory," not "reached immediately" -- dropping the None and
    # maxing over what's left silently turned that into `today` whenever the
    # OTHER dimension happened to have a date. Both conditions must hold at
    # once, so if either is unreached the combined goal is unreached too.
    if vdot_feas.earliest_date is None or volume_feas.earliest_date is None:
        earliest = None
    else:
        earliest = max(vdot_feas.earliest_date, volume_feas.earliest_date)
    notes = tuple(dict.fromkeys(vdot_feas.notes + volume_feas.notes))
    return Feasibility(
        kind=goal_target.kind, verdict=verdict,
        required=vdot_feas.required, projected=vdot_feas.projected,
        projected_low=vdot_feas.projected_low, projected_high=vdot_feas.projected_high,
        earliest_date=earliest, weeks_available=weeks, notes=notes,
        required_volume_m=volume_feas.required,
        projected_volume_m=volume_feas.projected,
        volume_verdict=volume_feas.verdict,
    )


def assess(goal_target: GoalTarget, fitness: CurrentFitness, today, target_date,
           current_weekly_m, cfg: AnalysisConfig = DEFAULTS) -> Feasibility:
    weeks = horizon_weeks(today, target_date, cfg)

    has_vdot = goal_target.required_vdot is not None
    has_volume = goal_target.required_peak_weekly_m is not None

    if goal_target.kind == "endurance_target":
        return _assess_volume(goal_target, today, weeks, current_weekly_m, cfg)

    if has_vdot and has_volume:
        return _assess_dual(goal_target, fitness, today, target_date, weeks,
                            current_weekly_m, cfg)

    if has_volume:
        return _assess_volume(goal_target, today, weeks, current_weekly_m, cfg)

    if not has_vdot or fitness.vdot is None:
        note = ("This goal has no single numeric fitness target, so progress is "
                "tracked as a trend instead of scored against a threshold."
                if not has_vdot else
                "Current fitness could not be estimated, so reachability is unknown.")
        return Feasibility(
            kind=goal_target.kind, verdict="not_applicable",
            required=goal_target.required_vdot, projected=None,
            projected_low=None, projected_high=None, earliest_date=None,
            weeks_available=weeks, notes=(note,) + goal_target.notes,
        )

    return _assess_vdot(goal_target, fitness, today, target_date, weeks, cfg)
