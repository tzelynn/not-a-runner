"""Macro plan structure: phase sequence and the weekly volume ramp.

Everything is anchored to the runner's trailing volume rather than an abstract
ideal, and the ramp is capped conservatively (Daniels 2014; Pfitzinger 2009).
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .config import DEFAULTS, AnalysisConfig

PHASE_ORDER: tuple[str, ...] = ("base", "build", "peak", "taper")

# Quality (hard) sessions per week by phase, before the config cap is applied.
_QUALITY_BY_PHASE: dict[str, int] = {
    "base": 1, "build": 2, "peak": 3, "taper": 1, "sharpening": 2,
}


@dataclass(frozen=True)
class Phase:
    name: str
    weeks: int
    quality_per_week: int


def recent_weekly_m(activities: pd.DataFrame, today,
                    cfg: AnalysisConfig = DEFAULTS) -> float:
    """Mean weekly running metres over the trailing lookback window."""
    if activities is None or activities.empty:
        return 0.0
    if "start_time_local" not in activities or "distance_m" not in activities:
        return 0.0
    end = pd.Timestamp(today).normalize()
    start = end - pd.Timedelta(days=7 * cfg.plan_volume_lookback_weeks)
    stamps = pd.to_datetime(activities["start_time_local"], errors="coerce")
    metres = pd.to_numeric(activities["distance_m"], errors="coerce")
    mask = stamps.notna() & metres.notna() & (stamps >= start) & (stamps < end)
    if not mask.any():
        return 0.0
    return float(metres[mask].sum() / cfg.plan_volume_lookback_weeks)


def build_phases(weeks_available,
                 cfg: AnalysisConfig = DEFAULTS) -> tuple[list[Phase], list[str]]:
    """Phase sequence for the horizon, plus any warnings about collapsing it.

    The returned phases' total may round up from `weeks_available` by a week;
    that total is the plan's authoritative length.
    """
    warnings: list[str] = []
    total = int(max(1, round(float(weeks_available))))

    def quality(name: str) -> int:
        return min(_QUALITY_BY_PHASE[name], cfg.plan_max_quality_per_week)

    if total < cfg.plan_min_weeks:
        warnings.append(
            f"A {total}-week horizon is too short to periodize "
            f"(below {cfg.plan_min_weeks} weeks); using a single sharpening block.")
        return [Phase("sharpening", total, quality("sharpening"))], warnings

    taper_weeks = min(cfg.plan_taper_weeks, max(1, total // 4))
    body = total - taper_weeks

    names = ["base", "build", "peak"]
    fractions = list(cfg.plan_phase_split)
    while len(names) > 1 and body < cfg.plan_phase_min_weeks * len(names):
        dropped = names.pop()          # drop peak first, then build
        fractions.pop()
        warnings.append(
            f"Horizon too short to fit a {dropped} phase; it was dropped.")

    scale = sum(fractions)
    allocation = [max(cfg.plan_phase_min_weeks, int(body * f / scale))
                  for f in fractions]
    allocation[0] = max(cfg.plan_phase_min_weeks,
                        allocation[0] + (body - sum(allocation)))

    phases = [Phase(name, weeks, quality(name))
              for name, weeks in zip(names, allocation) if weeks > 0]
    phases.append(Phase("taper", taper_weeks, quality("taper")))
    return phases, warnings


def weekly_volumes(current_weekly_m, peak_target_m, phases: list[Phase],
                   cfg: AnalysisConfig = DEFAULTS) -> tuple[list[float], list[str]]:
    """Target weekly volume (metres) for each week of the plan.

    Week 1 ramps from the runner's ACTUAL recent volume, never from a floor
    that would silently override the ramp rule (a 1000 m/wk runner and a
    4500 m/wk runner must not land on the same week-1 target). The
    `plan_min_weekly_m` floor applies only when there is essentially no
    running history to ramp from (current volume is ~0), and that
    substitution is always warned about explicitly, since it is a real jump
    rather than a gentle ramp.
    """
    warnings: list[str] = []
    total_weeks = sum(p.weeks for p in phases)
    taper_weeks = sum(p.weeks for p in phases if p.name == "taper")
    ramp_weeks = total_weeks - taper_weeks

    current = float(current_weekly_m or 0.0)
    if current <= 0.0:
        base = cfg.plan_min_weekly_m
        warnings.append(
            f"No recent running volume on record; week 1 starts from a "
            f"{cfg.plan_min_weekly_m / 1000:.1f} km base rather than ramping "
            "from zero -- build this gently and back off if it feels hard.")
    else:
        base = current
    cap = base * cfg.plan_peak_volume_cap_mult
    # A goal-derived peak is a FLOOR, never a ceiling: it may RAISE the plan's
    # peak above the runner's current volume (an under-prepared runner training
    # for a longer race), but must never LOWER it below what they already do
    # (a short-race goal must not prescribe detraining). The safety ceiling
    # (`cap`, a multiple of current volume) still applies on top of that.
    peak = min(max(float(peak_target_m), base), cap) if peak_target_m is not None else cap
    if peak_target_m is not None and float(peak_target_m) > cap:
        warnings.append(
            f"The goal implies a {float(peak_target_m) / 1000:.1f} km peak week; "
            f"capped at {cap / 1000:.1f} km "
            f"({cfg.plan_peak_volume_cap_mult:.1f}x current volume) to keep the "
            "ramp within a safe progression rate.")

    volumes: list[float] = []
    ramp_ref = min(base, peak)
    for index in range(ramp_weeks):
        week_number = index + 1
        if week_number == 1:
            volumes.append(ramp_ref)
            continue
        if week_number % cfg.plan_down_week_every == 0:
            # A recovery week dips, but ramp_ref is deliberately left unchanged:
            # the ramp resumes from the pre-down value next week, not from the
            # dip. Down weeks are a deload, not a reset of progressive overload.
            down_vol = min(ramp_ref * cfg.plan_down_week_frac, peak)
            volumes.append(down_vol)
            continue
        ramp_ref = min(ramp_ref * (1.0 + cfg.plan_max_volume_ramp_pct), peak)
        volumes.append(ramp_ref)

    reached = max(volumes) if volumes else peak
    for fraction in cfg.plan_taper_fracs[:taper_weeks]:
        volumes.append(reached * fraction)
    while len(volumes) < total_weeks:
        volumes.append(reached * cfg.plan_taper_fracs[-1])

    return volumes[:total_weeks], warnings
