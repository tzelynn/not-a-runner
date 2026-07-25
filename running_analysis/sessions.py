"""The session catalogue: one concrete workout from a kind and a target distance.

Paces come from the VDOT the caller passes in -- always the CURRENT fitness VDOT
from race_fitness, never AthleteProfile.vdot (an all-time max that would
prescribe paces the runner cannot hold today).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .config import DEFAULTS, AnalysisConfig
from .athlete import AthleteProfile
from . import zones

# Daniels training zone per session kind. "checkpoint"'s design intent is
# "race effort" (its own predicted pace), not the T zone -- T is only the
# fallback `zone_pace`/`build_session` fall back to when no predicted pace is
# supplied (see `build_session`'s `predicted_pace_s_per_km` parameter, C).
_ZONE_FOR_KIND: dict[str, str] = {
    "recovery": "E", "easy": "E", "long": "E", "marathon_pace": "M",
    "threshold": "T", "intervals": "I", "reps": "R", "checkpoint": "T",
}

CONTINUOUS_KINDS: tuple[str, ...] = ("recovery", "easy", "long", "marathon_pace")
QUALITY_KINDS: tuple[str, ...] = ("threshold", "intervals", "reps", "marathon_pace")
ALL_KINDS: tuple[str, ...] = ("rest",) + CONTINUOUS_KINDS + (
    "threshold", "intervals", "reps", "checkpoint")

# Ascending physiological demand; used to step a session easier or harder.
INTENSITY_ORDER: tuple[str, ...] = (
    "rest", "recovery", "easy", "long", "marathon_pace", "threshold",
    "intervals", "reps",
)

_NO_PACE_NOTE = ("Current fitness unknown, so no pace targets are given; "
                 "run this by duration and perceived effort.")

# pace_zones runs a brentq solve; memoize since week_builder calls it per session.
_PACE_CACHE: dict[float, dict[str, tuple[float, float]]] = {}


def _zones_for(vdot: float) -> dict[str, tuple[float, float]]:
    key = round(float(vdot), 3)
    if key not in _PACE_CACHE:
        _PACE_CACHE[key] = zones.pace_zones(key)
    return _PACE_CACHE[key]


@dataclass(frozen=True)
class Segment:
    role: str            # warmup | work | recovery | cooldown
    reps: int
    distance_m: float
    duration_s: float
    pace_lo_s_per_km: float | None
    pace_hi_s_per_km: float | None


@dataclass(frozen=True)
class Session:
    kind: str
    label: str
    segments: tuple[Segment, ...]
    distance_m: float
    duration_s: float
    pace_lo_s_per_km: float | None
    pace_hi_s_per_km: float | None
    hr_lo: float | None
    hr_hi: float | None
    est_trimp: float | None
    notes: tuple[str, ...] = ()


def zone_pace(kind: str, vdot,
              cfg: AnalysisConfig = DEFAULTS) -> tuple[float | None, float | None]:
    """(fast, slow) pace bounds in sec/km for a session kind, or (None, None)."""
    zone = _ZONE_FOR_KIND.get(kind)
    if vdot is None or zone is None:
        return None, None
    lo, hi = _zones_for(float(vdot))[zone]
    if kind == "recovery":
        return (lo + hi) / 2.0, hi       # the slow half of E
    return lo, hi


def _mid(lo, hi, cfg: AnalysisConfig) -> float:
    if lo is None or hi is None:
        return cfg.plan_fallback_easy_pace_s_per_km
    return (lo + hi) / 2.0


def hr_for_pace(pace_s_per_km, vdot, profile: AthleteProfile,
                cfg: AnalysisConfig = DEFAULTS) -> float | None:
    """Expected HR at a pace, via %HRR = %VO2R (Swain & Leutholtz 1997)."""
    if pace_s_per_km is None or vdot is None:
        return None
    if profile.hr_max is None or profile.hr_rest is None:
        return None
    rest = cfg.goal_vo2_rest
    if float(vdot) <= rest:
        return None
    velocity = 60000.0 / float(pace_s_per_km)  # m/min
    pct = (zones.vo2_at_velocity(velocity) - rest) / (float(vdot) - rest)
    pct = min(max(pct, 0.0), 1.0)
    return profile.hr_rest + pct * (profile.hr_max - profile.hr_rest)


def est_trimp(duration_s, hr_lo, hr_hi, profile: AthleteProfile,
              cfg: AnalysisConfig = DEFAULTS) -> float | None:
    """Banister TRIMP for a planned segment, comparable with load.trimp_from_stream."""
    if hr_lo is None or hr_hi is None:
        return None
    if profile.hr_max is None or profile.hr_rest is None:
        return None
    reserve = profile.hr_max - profile.hr_rest
    if reserve <= 0:
        return None
    fraction = min(max((((hr_lo + hr_hi) / 2.0) - profile.hr_rest) / reserve, 0.0), 1.0)
    a, b = (0.86, 1.67) if cfg.sex.upper() == "F" else (cfg.trimp_a, cfg.trimp_b)
    return float(duration_s / 60.0 * fraction * a * math.exp(b * fraction))


def _session_trimp(segments, vdot, profile: AthleteProfile,
                    cfg: AnalysisConfig) -> float | None:
    """Sum per-segment TRIMP so warmup/recovery/cooldown are charged at EASY
    HR and only `work` segments are charged at the hard target HR -- a single
    session-wide TRIMP call would overcharge every non-work segment at the
    work-zone HR.
    """
    total = 0.0
    for seg in segments:
        # A faster pace (smaller sec/km) costs a higher HR, so the bounds
        # cross over: hr_hi from the fast bound (pace_lo), hr_lo from the
        # slow bound (pace_hi) -- same convention as the session-level calc.
        seg_hr_hi = hr_for_pace(seg.pace_lo_s_per_km, vdot, profile, cfg)
        seg_hr_lo = hr_for_pace(seg.pace_hi_s_per_km, vdot, profile, cfg)
        seg_trimp = est_trimp(seg.reps * seg.duration_s, seg_hr_lo, seg_hr_hi,
                              profile, cfg)
        if seg_trimp is None:
            return None
        total += seg_trimp
    return total


def _rep_and_recovery_seconds(kind: str, cfg: AnalysisConfig) -> tuple[float, float]:
    if kind == "threshold":
        return cfg.plan_threshold_rep_min * 60.0, cfg.plan_threshold_recovery_s
    if kind == "intervals":
        rep = cfg.plan_interval_rep_min * 60.0
        return rep, rep * cfg.plan_interval_recovery_ratio
    rep = cfg.plan_rep_seconds  # "reps"
    return rep, rep * cfg.plan_rep_recovery_ratio


def _checkpoint_segments(target_m, predicted_pace_s_per_km, pace_tolerance_s_per_km):
    """A checkpoint's segment is bracketed around its OWN predicted pace, not
    a Daniels training zone (C): the checkpoint exists to verify a specific
    forecast, so the band the runner is told to hold must bracket the very
    time that forecast predicts, not the T-zone pace that happens to share a
    row in `zones.pace_zones`.
    """
    tol = pace_tolerance_s_per_km or 0.0
    pace_lo = max(predicted_pace_s_per_km - tol, 1.0)  # faster bound
    pace_hi = predicted_pace_s_per_km + tol            # slower bound
    duration = target_m / 1000.0 * predicted_pace_s_per_km
    return (Segment("work", 1, target_m, duration, pace_lo, pace_hi),)


def _continuous_segments(kind, target_m, vdot, cfg, mp_tail):
    pace_lo, pace_hi = zone_pace(kind, vdot, cfg)
    pace_mid = _mid(pace_lo, pace_hi, cfg)

    if not (mp_tail and kind == "long"):
        duration = target_m / 1000.0 * pace_mid
        return (Segment("work", 1, target_m, duration, pace_lo, pace_hi),)

    tail_m = target_m * cfg.plan_long_mp_frac
    head_m = target_m - tail_m
    mp_lo, mp_hi = zone_pace("marathon_pace", vdot, cfg)
    mp_mid = _mid(mp_lo, mp_hi, cfg)
    return (
        Segment("work", 1, head_m, head_m / 1000.0 * pace_mid, pace_lo, pace_hi),
        Segment("work", 1, tail_m, tail_m / 1000.0 * mp_mid, mp_lo, mp_hi),
    )


def _interval_segments(kind, target_m, vdot, cfg):
    pace_lo, pace_hi = zone_pace(kind, vdot, cfg)
    easy_lo, easy_hi = zone_pace("easy", vdot, cfg)
    work_mid = _mid(pace_lo, pace_hi, cfg)
    easy_mid = _mid(easy_lo, easy_hi, cfg)

    warm_m = min(target_m * cfg.plan_warmup_frac, target_m / 3.0)
    cool_m = warm_m
    work_budget_m = max(target_m - warm_m - cool_m, cfg.plan_min_work_m)

    rep_s, recovery_s = _rep_and_recovery_seconds(kind, cfg)
    nominal_rep_m = rep_s / work_mid * 1000.0
    recovery_m = recovery_s / easy_mid * 1000.0
    reps = max(1, int(round(work_budget_m / (nominal_rep_m + recovery_m))))
    rep_duration = nominal_rep_m / 1000.0 * work_mid

    return (
        Segment("warmup", 1, warm_m, warm_m / 1000.0 * easy_mid, easy_lo, easy_hi),
        Segment("work", reps, nominal_rep_m, rep_duration, pace_lo, pace_hi),
        Segment("recovery", max(reps - 1, 0), recovery_m, recovery_s, easy_lo, easy_hi),
        Segment("cooldown", 1, cool_m, cool_m / 1000.0 * easy_mid, easy_lo, easy_hi),
    )


def _label(kind: str, segments, distance_m, cfg) -> str:
    if kind == "rest":
        return "Rest"
    pretty = kind.replace("_", " ").title()
    if kind in CONTINUOUS_KINDS or kind == "checkpoint":
        return f"{pretty} {distance_m / 1000:.1f} km"
    work = next(seg for seg in segments if seg.role == "work")
    return f"{pretty} {work.reps} x {work.duration_s / 60:.0f} min"


def build_session(kind: str, target_m: float, vdot, profile: AthleteProfile,
                  cfg: AnalysisConfig = DEFAULTS, mp_tail: bool = False,
                  notes: tuple[str, ...] = (),
                  predicted_pace_s_per_km: float | None = None,
                  pace_tolerance_s_per_km: float | None = None) -> Session:
    """One concrete session of `kind` sized to about `target_m` metres.

    `predicted_pace_s_per_km`/`pace_tolerance_s_per_km` are consulted only for
    `kind == "checkpoint"` (C): a checkpoint's pace band is bracketed around
    its OWN predicted time, converted from `Checkpoint.tolerance_s` by the
    caller, rather than drawn from a Daniels zone. When omitted -- the only
    other caller today is a bare `build_session("checkpoint", ...)` with no
    checkpoint context available -- the session falls back to Daniels' "T"
    (threshold/race-effort) zone as a sensible default.
    """
    if kind == "rest":
        return Session("rest", "Rest", (), 0.0, 0.0, None, None, None, None,
                       0.0, notes)

    is_predicted_checkpoint = kind == "checkpoint" and predicted_pace_s_per_km is not None
    if is_predicted_checkpoint:
        segments = _checkpoint_segments(target_m, predicted_pace_s_per_km,
                                        pace_tolerance_s_per_km)
    elif kind in CONTINUOUS_KINDS or kind == "checkpoint":
        segments = _continuous_segments(kind, target_m, vdot, cfg, mp_tail)
    else:
        segments = _interval_segments(kind, target_m, vdot, cfg)

    distance_m = sum(seg.reps * seg.distance_m for seg in segments)
    duration_s = sum(seg.reps * seg.duration_s for seg in segments)

    if is_predicted_checkpoint:
        pace_lo = segments[0].pace_lo_s_per_km
        pace_hi = segments[0].pace_hi_s_per_km
    else:
        pace_lo, pace_hi = zone_pace(kind, vdot, cfg)
    # A faster pace (smaller sec/km) costs a higher HR, so the bounds cross over.
    hr_hi = hr_for_pace(pace_lo, vdot, profile, cfg)
    hr_lo = hr_for_pace(pace_hi, vdot, profile, cfg)

    if vdot is None:
        notes = notes + (_NO_PACE_NOTE,)

    return Session(
        kind=kind,
        label=_label(kind, segments, distance_m, cfg),
        segments=segments,
        distance_m=distance_m,
        duration_s=duration_s,
        pace_lo_s_per_km=pace_lo,
        pace_hi_s_per_km=pace_hi,
        hr_lo=hr_lo,
        hr_hi=hr_hi,
        est_trimp=_session_trimp(segments, vdot, profile, cfg),
        notes=notes,
    )
