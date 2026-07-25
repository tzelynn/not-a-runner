"""Translate a plan goal into a required fitness target and a session emphasis.

Required-fitness math reuses the prediction engine unchanged: race-time goals
invert race_models.vdot_race_time, and HR goals use the %HRR = %VO2R identity
(Swain & Leutholtz 1997) over zones.vo2_at_velocity.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import brentq

from .config import DEFAULTS, AnalysisConfig
from .athlete import AthleteProfile
from .plan_spec import Goal
from . import race_models, zones

_HM_M = 21097.5


@dataclass(frozen=True)
class GoalTarget:
    kind: str
    required_vdot: float | None
    required_peak_weekly_m: float | None
    distance_m: float | None
    metric_name: str
    description: str
    notes: tuple[str, ...] = ()


def speed_target_pair(params: dict) -> tuple[float, float]:
    """Normalize a speed_target's params to (dist_m, target_time_s).

    plan_spec validation guarantees one of the three legal shapes.
    """
    if params.get("target_time_s") is not None:
        return float(params["distance_m"]), float(params["target_time_s"])
    speed = float(params["avg_speed_mps"])
    if params.get("distance_m") is not None:
        dist = float(params["distance_m"])
        return dist, dist / speed
    duration = float(params["duration_s"])
    return speed * duration, duration


def vdot_for_time(dist_m: float, time_s: float,
                  cfg: AnalysisConfig = DEFAULTS) -> float:
    """VDOT whose predicted race time at dist_m equals time_s.

    Race time is monotonically decreasing in VDOT, so the bracket is clean.
    Targets outside the searchable range clamp to its bounds rather than raising.
    """
    lo, hi = cfg.goal_vdot_search_lo, cfg.goal_vdot_search_hi

    def gap(vdot: float) -> float:
        return race_models.vdot_race_time(vdot, dist_m) - time_s

    if gap(lo) <= 0:   # even the slowest searchable VDOT beats the target
        return lo
    if gap(hi) >= 0:   # even the fastest cannot reach it
        return hi
    return float(brentq(gap, lo, hi))


def vdot_for_submax_hr(avg_hr, pace_s_per_km, profile: AthleteProfile,
                       cfg: AnalysisConfig = DEFAULTS) -> float | None:
    """VDOT at which `pace_s_per_km` costs `avg_hr`.

    %HRR = %VO2R (Swain & Leutholtz 1997), so with VO2rest = cfg.goal_vo2_rest:
        pct = (HR - HRrest) / (HRmax - HRrest)
        VDOT = VO2rest + (VO2_at_pace - VO2rest) / pct
    """
    if profile.hr_max is None or profile.hr_rest is None:
        return None
    reserve = profile.hr_max - profile.hr_rest
    if reserve <= 0:
        return None
    pct = (float(avg_hr) - profile.hr_rest) / reserve
    if pct <= 0:
        return None
    velocity = 60000.0 / float(pace_s_per_km)  # m/min
    rest = cfg.goal_vo2_rest
    return rest + (zones.vo2_at_velocity(velocity) - rest) / pct


def easy_pace_s_per_km(vdot, cfg: AnalysisConfig = DEFAULTS) -> float:
    """Middle of the Daniels E zone, or a nominal fallback when VDOT is unknown."""
    if vdot is None:
        return cfg.plan_fallback_easy_pace_s_per_km
    lo, hi = zones.pace_zones(float(vdot))["E"]
    return (lo + hi) / 2.0


def required_fitness(goal: Goal, current_vdot, profile: AthleteProfile,
                     cfg: AnalysisConfig = DEFAULTS) -> GoalTarget:
    p = goal.params

    if goal.kind == "speed_target":
        dist_m, time_s = speed_target_pair(p)
        # A race distance constrains volume as much as it constrains fitness:
        # the plan must actually build the distance, not just the pace. The
        # required long run follows the standard marathon-plan longest run
        # (Pfitzinger & Douglas 2009) rather than the full race distance --
        # a marathon plan does not run the marathon in training.
        required_long_run = min(dist_m, cfg.plan_marathon_long_run_m)
        return GoalTarget(
            kind="speed_target",
            required_vdot=vdot_for_time(dist_m, time_s, cfg),
            required_peak_weekly_m=required_long_run / cfg.plan_long_run_max_frac,
            distance_m=dist_m,
            metric_name="race time",
            description=f"{dist_m / 1000:.1f} km in {time_s / 60:.1f} min",
        )

    if goal.kind == "higher_vo2max":
        if p.get("target_vdot") is not None:
            required = float(p["target_vdot"])
        else:
            gain = float(p.get("gain", cfg.goal_vo2max_default_gain))
            required = (0.0 if current_vdot is None else float(current_vdot)) + gain
        return GoalTarget(
            kind="higher_vo2max",
            required_vdot=required,
            required_peak_weekly_m=None,
            distance_m=None,
            metric_name="VDOT",
            description=f"VDOT {required:.1f}",
        )

    if goal.kind == "lower_hr":
        if p.get("avg_hr") is None:
            return GoalTarget(
                kind="lower_hr", required_vdot=None, required_peak_weekly_m=None,
                distance_m=p.get("distance_m"),
                metric_name="efficiency factor / submaximal HR",
                description="general aerobic-efficiency emphasis",
            )
        required = vdot_for_submax_hr(p["avg_hr"], p["at_pace_s_per_km"], profile, cfg)
        notes = () if required is not None else (
            "HRmax/HRrest unavailable, so the lower_hr target cannot be quantified; "
            "it contributes training emphasis only.",
        )
        return GoalTarget(
            kind="lower_hr", required_vdot=required, required_peak_weekly_m=None,
            distance_m=p.get("distance_m"),
            metric_name="efficiency factor / submaximal HR",
            description=(f"{float(p['avg_hr']):.0f} bpm at "
                         f"{float(p['at_pace_s_per_km']):.0f} s/km"),
            notes=notes,
        )

    # endurance_target
    if p.get("distance_m") is not None:
        long_m = float(p["distance_m"])
    else:
        long_m = float(p["duration_s"]) / easy_pace_s_per_km(current_vdot, cfg) * 1000.0
    return GoalTarget(
        kind="endurance_target",
        required_vdot=None,
        required_peak_weekly_m=long_m / cfg.plan_long_run_max_frac,
        distance_m=long_m,
        metric_name="long-run distance",
        description=f"{long_m / 1000:.1f} km continuous",
    )


def _profile_key(goal: Goal) -> str:
    if goal.kind != "speed_target":
        return goal.kind
    dist_m, _ = speed_target_pair(goal.params)
    if dist_m < 10000.0:
        return "speed_target_short"
    if dist_m <= _HM_M:
        return "speed_target_mid"
    return "speed_target_long"


def emphasis(goal: Goal, cfg: AnalysisConfig = DEFAULTS) -> dict[str, float]:
    return dict(cfg.plan_emphasis_profiles[_profile_key(goal)])


def _total_variation(a: dict, b: dict, categories) -> float:
    """0 for identical profiles, 1 for disjoint ones.

    Total variation rather than cosine distance: every profile here is
    easy-dominant, so cosine distance spans only ~0.03-0.24 across all pairs and
    no threshold can separate conflicting goals from compatible ones.
    """
    return 0.5 * float(np.sum(np.abs(
        np.array([a[c] for c in categories]) - np.array([b[c] for c in categories]))))


def _is_short_speed(goal: Goal) -> bool:
    return (goal.kind == "speed_target"
            and speed_target_pair(goal.params)[0] < 10000.0)


def _is_long_endurance(goal: Goal) -> bool:
    return (goal.kind == "endurance_target"
            and float(goal.params.get("distance_m") or 0.0) > _HM_M)


def blend_emphasis(goals: list[Goal],
                   cfg: AnalysisConfig = DEFAULTS) -> tuple[dict[str, float], list[str]]:
    """Primary-weighted blend of each goal's emphasis, plus conflict warnings."""
    categories = tuple(cfg.plan_session_categories)
    vectors = [emphasis(g, cfg) for g in goals]

    if len(vectors) == 1:
        blended = dict(vectors[0])
    else:
        w_primary = cfg.plan_primary_goal_weight
        w_secondary = (1.0 - w_primary) / (len(vectors) - 1)
        blended = {c: 0.0 for c in categories}
        for i, vec in enumerate(vectors):
            weight = w_primary if i == 0 else w_secondary
            for category, value in vec.items():
                blended[category] += weight * value
        total = sum(blended.values())
        blended = {c: v / total for c, v in blended.items()}

    warnings: list[str] = []
    for goal, vec in zip(goals[1:], vectors[1:]):
        distance = _total_variation(vectors[0], vec, categories)
        if distance > cfg.plan_goal_conflict_threshold:
            warnings.append(
                f"Goals '{goals[0].kind}' and '{goal.kind}' pull in different "
                f"directions (emphasis distance {distance:.2f}); the primary "
                "dominates the session mix.")
    if any(_is_short_speed(g) for g in goals) and any(_is_long_endurance(g) for g in goals):
        warnings.append(
            "A sub-10K speed target and a >HM endurance target on one horizon "
            "demand competing adaptations; consider consecutive training blocks "
            "instead of one plan.")
    return blended, warnings
