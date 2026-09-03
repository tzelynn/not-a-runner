"""Derive athlete-level parameters used across the analysis layer."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import DEFAULTS, AnalysisConfig
from . import zones


@dataclass(frozen=True)
class AthleteProfile:
    hr_max: float | None
    hr_rest: float | None
    vdot: float | None
    hr_zones: dict[str, tuple[float, float]]
    pace_zones: dict[str, tuple[float, float]]


def _max_hr(activities: pd.DataFrame, wellness: pd.DataFrame, cfg: AnalysisConfig) -> float | None:
    candidates = []
    for df, col in ((activities, "max_hr"), (wellness, "max_hr")):
        if col in df:
            m = df[col].astype(float).max()
            if pd.notna(m):
                candidates.append(float(m))
    if candidates:
        return max(candidates)
    if cfg.age is not None:
        return 208.0 - 0.7 * cfg.age
    return None


def derive_profile(
    activities: pd.DataFrame, wellness: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS
) -> AthleteProfile:
    hr_max = _max_hr(activities, wellness, cfg)
    hr_rest = None
    if "resting_hr" in wellness and wellness["resting_hr"].notna().any():
        hr_rest = float(np.nanpercentile(wellness["resting_hr"].astype(float), cfg.hr_rest_percentile))

    vdot = None
    if {"distance_m", "duration_s"} <= set(activities.columns):
        vdots = []
        for _, row in activities.iterrows():
            d, t = row["distance_m"], row["duration_s"]
            if pd.notna(d) and pd.notna(t) and d >= 1500.0 and t > 0:
                vdots.append(zones.vdot_from_effort(float(d), float(t)))
        if vdots:
            vdot = max(vdots)

    hrz = zones.hr_zones(hr_max, hr_rest) if hr_max is not None and hr_rest is not None else {}
    pz = zones.pace_zones(vdot) if vdot is not None else {}
    return AthleteProfile(hr_max, hr_rest, vdot, hrz, pz)
