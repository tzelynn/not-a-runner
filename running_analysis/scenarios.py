"""What-if scenarios: future-date projection and detraining after a break."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import DEFAULTS, AnalysisConfig
from .athlete import AthleteProfile
from .race_fitness import CurrentFitness
from . import race_models


@dataclass(frozen=True)
class ProjectedRace:
    target_date: str
    distance_m: float
    weeks: float
    mid: race_models.RacePrediction
    low_time_s: float
    high_time_s: float
    assumptions: tuple[str, ...]


@dataclass(frozen=True)
class DetrainEffect:
    break_days: int
    distance_m: float
    vdot_before: float
    vdot_after: float
    time_before_s: float
    time_after_s: float
    pace_delta_s_per_km: float
    hr_rise_bpm: float | None
    caveats: tuple[str, ...]


def weeks_between(today, target_date) -> float:
    """Non-negative whole-day horizon in weeks."""
    days = (pd.Timestamp(target_date) - pd.Timestamp(today)).days
    return max(0.0, days / 7.0)


def project_vdot(fitness: CurrentFitness, today, target_date,
                 cfg: AnalysisConfig = DEFAULTS) -> tuple[float, float, float]:
    """Projected (mid, low, high) VDOT at target_date.

    Upside slope is capped at a physiological gain rate; a negative observed
    slope is kept as-is (honest). The band widens with the horizon.
    """
    weeks = weeks_between(today, target_date)
    slope = min(fitness.slope_per_week, cfg.proj_max_vdot_gain_per_week)
    mid = fitness.vdot + slope * weeks
    band = cfg.proj_vdot_uncertainty_base + cfg.proj_vdot_uncertainty_per_week * weeks
    return mid, max(mid - band, 1.0), mid + band


def project_to_date(fitness: CurrentFitness, today, target_date, dist_m,
                    cfg: AnalysisConfig = DEFAULTS, cs_fit=None, ref_effort=None) -> ProjectedRace:
    weeks = weeks_between(today, target_date)
    vdot_mid, vdot_low, vdot_high = project_vdot(fitness, today, target_date, cfg)

    mid = race_models.ensemble_race_time(vdot_mid, dist_m, cs_fit, ref_effort, cfg)
    # higher VDOT -> faster -> shorter time; lower VDOT -> longer time
    low_time = race_models.vdot_race_time(vdot_high, dist_m)
    high_time = race_models.vdot_race_time(vdot_low, dist_m)
    assumptions = (
        "Assumes recent training load is sustained.",
        "Projection capped at physiological gain rate; band widens with horizon.",
    )
    return ProjectedRace(str(target_date), dist_m, weeks, mid, low_time, high_time, assumptions)


def detrained_vdot(current_vdot, break_days,
                   cfg: AnalysisConfig = DEFAULTS) -> float:
    """VDOT after `break_days` off, decaying toward `detrain_floor_frac` of
    current (Mujika & Padilla 2000; Coyle 1984). Extracted so other callers
    (week_builder's post-blackout re-anchor) can get just the VDOT number
    without needing a distance/profile to compute race-time deltas too.
    """
    floor = current_vdot * cfg.detrain_floor_frac
    return floor + (current_vdot - floor) * np.exp(-break_days / cfg.detrain_tau_days)


def detrain(current_vdot, break_days, dist_m, profile: AthleteProfile,
            cfg: AnalysisConfig = DEFAULTS, cs_fit=None, ref_effort=None) -> DetrainEffect:
    vdot_after = detrained_vdot(current_vdot, break_days, cfg)

    before = race_models.ensemble_race_time(current_vdot, dist_m, cs_fit, ref_effort, cfg)
    after = race_models.ensemble_race_time(vdot_after, dist_m, cs_fit, ref_effort, cfg)
    pace_delta = (after.central_time_s - before.central_time_s) / (dist_m / 1000.0)

    hr_rise = None
    if profile.hr_max is not None and profile.hr_rest is not None:
        denom = 1.0 - cfg.detrain_floor_frac
        lost_frac = 1.0 - vdot_after / current_vdot
        hr_rise_frac = cfg.detrain_submax_hr_rise_frac * (lost_frac / denom) if denom > 0 else 0.0
        hr_rise = float(hr_rise_frac * (profile.hr_max - profile.hr_rest))

    caveats = (
        "Detraining estimate; individual response varies (Mujika & Padilla 2000; Coyle 1984).",
    )
    return DetrainEffect(
        break_days=int(break_days),
        distance_m=dist_m,
        vdot_before=float(current_vdot),
        vdot_after=float(vdot_after),
        time_before_s=before.central_time_s,
        time_after_s=after.central_time_s,
        pace_delta_s_per_km=float(pace_delta),
        hr_rise_bpm=hr_rise,
        caveats=caveats,
    )
