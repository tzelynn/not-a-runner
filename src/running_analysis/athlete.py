"""Derive athlete-level parameters used across the analysis layer."""
from __future__ import annotations

import datetime as dt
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
    #: The tested threshold heart rate the zones are cut from, or ``None`` when
    #: they come from heart-rate reserve.
    hr_threshold: float | None = None

    @property
    def easy_ceiling(self) -> float | None:
        """The top of Z2, where easy running ends, or ``None`` without zones."""
        zone = (self.hr_zones or {}).get('Z2')
        return None if zone is None else zone[1]

    def easy_hr_limit(self, cfg: AnalysisConfig = DEFAULTS) -> float | None:
        """The ceiling plus what heart rate varies by from one day to the next."""
        ceiling = self.easy_ceiling
        return None if ceiling is None else ceiling + cfg.easy_hr_tolerance_bpm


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


def recent_vdot(
    activities: pd.DataFrame | None, today: dt.date, days: int
) -> float | None:
    """The best VDOT run in the last ``days`` days, or ``None`` without one.

    The best rather than the mean for the reason ``derive_profile`` maximises:
    an effort is a lower bound on fitness.

    Args:
        activities: The activity frame.
        today: The day to count back from.
        days: How far back an effort still describes the athlete.

    Returns:
        The VDOT of the best effort of 1500 m or more in the window.
    """
    needed = {'start_time_local', 'distance_m', 'duration_s'}
    if activities is None or not needed <= set(activities.columns):
        return None
    when = pd.to_datetime(activities['start_time_local'], errors='coerce')
    since = pd.Timestamp(today) - pd.Timedelta(days, unit='D')
    until = pd.Timestamp(today) + pd.Timedelta(1, unit='D')
    recent = activities[(when >= since) & (when < until)]
    ran = recent[(recent['distance_m'] >= 1500.0) & (recent['duration_s'] > 0)]
    return max(
        (
            zones.vdot_from_effort(float(d), float(t))
            for d, t in zip(ran['distance_m'], ran['duration_s'], strict=True)
        ),
        default=None,
    )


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

    # a threshold at or above the highest heart rate on file is a typing error
    threshold = cfg.hr_threshold
    if threshold is not None and hr_max is not None and threshold >= hr_max:
        threshold = None
    if threshold is not None:
        hrz = zones.threshold_hr_zones(float(threshold), hr_max)
    elif hr_max is not None and hr_rest is not None:
        hrz = zones.hr_zones(hr_max, hr_rest)
    else:
        hrz = {}
    pz = zones.pace_zones(vdot) if vdot is not None else {}
    return AthleteProfile(hr_max, hr_rest, vdot, hrz, pz, threshold)
