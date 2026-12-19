"""Grade-adjusted pace from Minetti 2002 cost-of-running polynomial."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import DEFAULTS, AnalysisConfig


def _cr(grade, coeffs):
    """Minetti's cost of running at ``grade``; works on a float or an array."""
    c5, c4, c3, c2, c1, c0 = coeffs
    g = grade
    return c5 * g**5 + c4 * g**4 + c3 * g**3 + c2 * g**2 + c1 * g + c0


def grade_adjust_factor(grade: float, cfg: AnalysisConfig = DEFAULTS) -> float:
    g = max(-cfg.grade_clamp, min(cfg.grade_clamp, grade))
    return _cr(g, cfg.minetti_coeffs) / cfg.minetti_coeffs[-1]


def gap_series(stream: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS) -> pd.Series:
    dist = stream["distance_m"].to_numpy(dtype=float)
    window = min(cfg.altitude_smooth_window, len(stream))
    alt = (
        stream["altitude_m"]
        .rolling(window, center=True, min_periods=1)
        .median()
        .to_numpy(dtype=float)
    )
    d_dist = np.diff(dist, prepend=dist[0])
    d_alt = np.diff(alt, prepend=alt[0])
    grade = np.divide(d_alt, d_dist, out=np.zeros_like(d_alt), where=d_dist > 0)
    grade = np.clip(grade, -cfg.grade_clamp, cfg.grade_clamp)
    factors = _cr(grade, cfg.minetti_coeffs) / cfg.minetti_coeffs[-1]
    return pd.Series(factors, index=stream.index)


def gap_pace(stream: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS) -> float | None:
    needed = {"distance_m", "altitude_m", "elapsed_s"}
    if not needed.issubset(stream.columns) or len(stream) < 2:
        return None
    dist = stream["distance_m"].to_numpy(dtype=float)
    window = min(cfg.altitude_smooth_window, len(stream))
    alt = (
        stream["altitude_m"]
        .rolling(window, center=True, min_periods=1)
        .median()
        .to_numpy(dtype=float)
    )
    t = stream["elapsed_s"].to_numpy(dtype=float)
    d_dist = np.diff(dist)
    d_alt = np.diff(alt)
    d_t = np.diff(t)
    valid = (d_dist > 0) & (d_t > 0)
    if not valid.any():
        return None
    grade = np.clip(d_alt[valid] / d_dist[valid], -cfg.grade_clamp, cfg.grade_clamp)
    factors = _cr(grade, cfg.minetti_coeffs) / cfg.minetti_coeffs[-1]
    adj_dist = (d_dist[valid] * factors).sum()
    total_t = d_t[valid].sum()
    if not np.isfinite(adj_dist) or adj_dist <= 0:
        return None
    return total_t / adj_dist * 1000.0  # sec per flat-equivalent km
