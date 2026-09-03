"""Runner typing (critical speed) and per-run pacing descriptors."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import DEFAULTS, AnalysisConfig


@dataclass(frozen=True)
class CriticalSpeedFit:
    cs: float | None          # m/s
    d_prime: float | None     # m
    confidence: str           # "insufficient" | "low" | "moderate" | "ok"
    n_efforts: int


def fit_critical_speed(
    efforts: list[tuple[float, float]], cfg: AnalysisConfig = DEFAULTS
) -> CriticalSpeedFit:
    usable = [
        (d, t) for d, t in efforts if cfg.cs_min_dur_s <= t <= cfg.cs_max_dur_s
    ]
    times = {round(t, 1) for _, t in usable}
    if len(usable) < cfg.cs_min_efforts or len(times) < cfg.cs_min_efforts:
        return CriticalSpeedFit(None, None, "insufficient", len(usable))
    d = np.array([e[0] for e in usable], dtype=float)
    t = np.array([e[1] for e in usable], dtype=float)
    cs, d_prime = np.polyfit(t, d, 1)  # slope = CS, intercept = D'
    confidence = "low" if len(usable) == 2 else "moderate"
    return CriticalSpeedFit(float(cs), float(d_prime), confidence, len(usable))


def pacing_strategy(stream: pd.DataFrame) -> str:
    if "elapsed_s" not in stream or "distance_m" not in stream or len(stream) < 4:
        return "unknown"
    t = stream["elapsed_s"].to_numpy(dtype=float)
    dist = stream["distance_m"].to_numpy(dtype=float)
    mid = (t[0] + t[-1]) / 2.0
    i = int(np.searchsorted(t, mid))
    if i <= 0 or i >= len(t) - 1:
        return "unknown"
    v1 = (dist[i] - dist[0]) / (t[i] - t[0])
    v2 = (dist[-1] - dist[i]) / (t[-1] - t[i])
    ratio = v2 / v1 if v1 else 1.0
    if ratio > 1.03:
        return "negative"
    if ratio < 0.97:
        return "positive"
    return "even"
