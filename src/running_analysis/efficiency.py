"""Aerobic decoupling, efficiency factor, and HR drift (Friel / TrainingPeaks)."""
from __future__ import annotations

import pandas as pd

from .config import DEFAULTS, AnalysisConfig
from .gap import gap_pace


def efficiency_factor(stream: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS) -> float | None:
    if "hr" not in stream:
        return None
    return efficiency_factor_from_gap(stream, gap_pace(stream, cfg))


def efficiency_factor_from_gap(stream: pd.DataFrame, gap_s_per_km: float | None) -> float | None:
    """`efficiency_factor` for a stream whose grade-adjusted pace is already known.

    Args:
        stream: The activity stream (supplies ``hr``).
        gap_s_per_km: Its grade-adjusted pace in seconds per km, or ``None``.

    Returns:
        Flat-equivalent metres per minute per beat, or ``None``.
    """
    if "hr" not in stream:
        return None
    gp = gap_s_per_km
    avg_hr = stream["hr"].astype(float).mean()
    if gp is None or gp <= 0 or not avg_hr or avg_hr <= 0:
        return None
    speed_m_per_min = 1000.0 / gp * 60.0  # flat-equivalent m/min
    return speed_m_per_min / avg_hr


def _half(stream: pd.DataFrame, first: bool) -> pd.DataFrame:
    t = stream["elapsed_s"].astype(float)
    mid = (t.min() + t.max()) / 2.0
    return stream[t < mid] if first else stream[t >= mid]


def decoupling_pct(stream: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS) -> float | None:
    if "elapsed_s" not in stream or len(stream) < 4:
        return None
    first = _half(stream, True)
    second = _half(stream, False)
    if first.empty or second.empty:
        return None
    ef1 = efficiency_factor(first, cfg)
    ef2 = efficiency_factor(second, cfg)
    if ef1 is None or ef2 is None or ef1 == 0:
        return None
    return (ef1 - ef2) / ef1 * 100.0


def hr_drift(stream: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS) -> float | None:
    if "hr" not in stream or "elapsed_s" not in stream or len(stream) < 4:
        return None
    first = _half(stream, True)
    second = _half(stream, False)
    if first.empty or second.empty:
        return None
    h1 = first["hr"].astype(float).mean()
    h2 = second["hr"].astype(float).mean()
    if not h1 or h1 <= 0:
        return None
    return (h2 / h1 - 1.0) * 100.0
