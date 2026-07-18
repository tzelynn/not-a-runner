"""Current race-fitness estimate: EWMA of recent qualifying-effort VDOTs.

A VDOT derived from one run is only meaningful for a near-maximal effort, so we
filter to 'qualifying efforts' (long enough, hard enough, recent enough) before
weighting. Works off activities columns only (distance_m, duration_s, avg_hr) --
no stream dependency.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import DEFAULTS, AnalysisConfig
from .athlete import AthleteProfile
from . import zones

_EFFORT_COLS = ["start_time_local", "vdot", "distance_m", "duration_s"]


@dataclass(frozen=True)
class CurrentFitness:
    vdot: float | None
    slope_per_week: float
    n_efforts: int
    confidence: str  # "insufficient" | "low" | "moderate"


def _hr_fraction(avg_hr, profile: AthleteProfile):
    if profile.hr_max is None or profile.hr_rest is None:
        return None
    reserve = profile.hr_max - profile.hr_rest
    if reserve <= 0:
        return None
    return (float(avg_hr) - profile.hr_rest) / reserve


def effort_vdots(activities, profile: AthleteProfile, today,
                 cfg: AnalysisConfig = DEFAULTS, hrr_floor=None) -> pd.DataFrame:
    floor = cfg.pred_effort_hrr_floor if hrr_floor is None else hrr_floor
    hr_available = profile.hr_max is not None and profile.hr_rest is not None
    cutoff = pd.Timestamp(today) - pd.Timedelta(days=cfg.pred_recency_window_days)
    rows = []
    for _, r in activities.iterrows():
        d, t, st = r.get("distance_m"), r.get("duration_s"), r.get("start_time_local")
        if d is None or t is None or pd.isna(d) or pd.isna(t):
            continue
        if float(d) < cfg.pred_min_effort_dist_m or float(t) <= 0:
            continue
        if st is None or pd.isna(st):
            continue
        ts = pd.Timestamp(st)
        if ts < cutoff:
            continue
        if hr_available:
            avg_hr = r.get("avg_hr")
            if avg_hr is None or pd.isna(avg_hr):
                continue
            frac = _hr_fraction(avg_hr, profile)
            if frac is None or frac < floor:
                continue
        rows.append({
            "start_time_local": ts,
            "vdot": zones.vdot_from_effort(float(d), float(t)),
            "distance_m": float(d),
            "duration_s": float(t),
        })
    return pd.DataFrame(rows, columns=_EFFORT_COLS)


def current_vdot(efforts: pd.DataFrame, today, profile: AthleteProfile,
                 cfg: AnalysisConfig = DEFAULTS) -> CurrentFitness:
    if efforts.empty:
        return CurrentFitness(None, 0.0, 0, "insufficient")
    hr_available = profile.hr_max is not None and profile.hr_rest is not None
    ages_days = (pd.Timestamp(today) - efforts["start_time_local"]).dt.total_seconds() / 86400.0
    ages = ages_days.to_numpy(dtype=float)
    v = efforts["vdot"].to_numpy(dtype=float)
    w = 0.5 ** (ages / cfg.pred_fitness_halflife_days)
    vdot = float(np.sum(w * v) / np.sum(w))

    n = len(efforts)
    slope = 0.0
    if n >= cfg.pred_min_trend_efforts and np.ptp(ages) > 0:
        weeks = -ages / 7.0  # more recent -> larger (closer to 0)
        slope = float(np.polyfit(weeks, v, 1)[0])

    confidence = "moderate" if (n >= cfg.pred_min_effort_efforts and hr_available) else "low"
    return CurrentFitness(vdot, slope, n, confidence)


def estimate_fitness(activities, profile: AthleteProfile, today,
                     cfg: AnalysisConfig = DEFAULTS):
    efforts = effort_vdots(activities, profile, today, cfg)
    widened = False
    if efforts.empty:
        efforts = effort_vdots(activities, profile, today, cfg,
                               hrr_floor=cfg.pred_effort_hrr_floor_relaxed)
        widened = True
    fitness = current_vdot(efforts, today, profile, cfg)
    if widened and fitness.vdot is not None:
        fitness = CurrentFitness(fitness.vdot, fitness.slope_per_week,
                                 fitness.n_efforts, "low")
    return fitness, efforts


def best_recent_effort(efforts: pd.DataFrame):
    """(dist_m, time_s) of the highest-VDOT qualifying effort, or None.

    Used as the Riegel cross-check reference.
    """
    if efforts.empty:
        return None
    row = efforts.loc[efforts["vdot"].idxmax()]
    return (float(row["distance_m"]), float(row["duration_s"]))
