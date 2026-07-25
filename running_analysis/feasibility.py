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


def horizon_weeks(today, target_date, cfg: AnalysisConfig = DEFAULTS) -> float:
    """Weeks to the target date; the default horizon if absent or already past."""
    if target_date is None:
        return float(cfg.plan_default_weeks)
    weeks = (date.fromisoformat(str(target_date))
             - date.fromisoformat(str(today))).days / 7.0
    return float(cfg.plan_default_weeks) if weeks <= 0 else weeks


def horizon_end_date(today, target_date, cfg: AnalysisConfig = DEFAULTS) -> str:
    """The date the horizon ends, substituting a default when none was given."""
    weeks = horizon_weeks(today, target_date, cfg)
    return str(date.fromisoformat(str(today)) + timedelta(days=int(round(weeks * 7))))


def _date_after_weeks(today, weeks: float) -> str:
    return str(date.fromisoformat(str(today)) + timedelta(days=int(round(weeks * 7))))


def _earliest_vdot_date(required: float, fitness: CurrentFitness, today,
                        cfg: AnalysisConfig) -> tuple[str | None, tuple[str, ...]]:
    gap = required - fitness.vdot
    if gap <= 0:
        return str(date.fromisoformat(str(today))), ()
    slope = min(fitness.slope_per_week, cfg.proj_max_vdot_gain_per_week)
    if slope <= 0:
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
        return Feasibility(
            kind=goal_target.kind, verdict="comfortable", required=peak,
            projected=float(current_weekly_m), projected_low=None,
            projected_high=None, earliest_date=str(date.fromisoformat(str(today))),
            weeks_available=weeks,
            notes=("Current weekly volume already supports this distance.",)
                  + goal_target.notes,
        )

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

    notes: tuple[str, ...] = (
        f"Needs about {needed:.0f} ramp weeks at "
        f"{cfg.plan_max_volume_ramp_pct * 100:.0f}%/week from "
        f"{current_weekly_m / 1000:.0f} km to a {peak / 1000:.0f} km peak week.",
    )
    if verdict == "out_of_reach":
        notes += ("The plan ramps as far as is safe within the horizon rather "
                  "than reaching the target distance.",)
    return Feasibility(
        kind=goal_target.kind, verdict=verdict, required=peak,
        projected=float(current_weekly_m), projected_low=None, projected_high=None,
        earliest_date=_date_after_weeks(today, needed), weeks_available=weeks,
        notes=notes + goal_target.notes,
    )


def assess(goal_target: GoalTarget, fitness: CurrentFitness, today, target_date,
           current_weekly_m, cfg: AnalysisConfig = DEFAULTS) -> Feasibility:
    weeks = horizon_weeks(today, target_date, cfg)

    if goal_target.kind == "endurance_target":
        return _assess_volume(goal_target, today, weeks, current_weekly_m, cfg)

    if goal_target.required_vdot is None or fitness.vdot is None:
        note = ("This goal has no single numeric fitness target, so progress is "
                "tracked as a trend instead of scored against a threshold."
                if goal_target.required_vdot is None else
                "Current fitness could not be estimated, so reachability is unknown.")
        return Feasibility(
            kind=goal_target.kind, verdict="not_applicable",
            required=goal_target.required_vdot, projected=None,
            projected_low=None, projected_high=None, earliest_date=None,
            weeks_available=weeks, notes=(note,) + goal_target.notes,
        )

    return _assess_vdot(goal_target, fitness, today, target_date, weeks, cfg)
