"""Temperature -> pace adjustment (El Helou 2012 / Ely 2007, local linear approx)."""
from __future__ import annotations

from .config import DEFAULTS, AnalysisConfig


def temp_slowdown_pct(temp_c: float, cfg: AnalysisConfig = DEFAULTS) -> float:
    if temp_c <= cfg.temp_opt_c:
        return 0.0
    return cfg.temp_k_pct_per_c * (temp_c - cfg.temp_opt_c)


def neutralize_pace_for_temp(
    pace_s_per_km: float, temp_c: float, cfg: AnalysisConfig = DEFAULTS
) -> float:
    factor = 1.0 + temp_slowdown_pct(temp_c, cfg) / 100.0
    return pace_s_per_km / factor
