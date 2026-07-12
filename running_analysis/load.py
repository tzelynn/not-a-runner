"""Training load: Banister TRIMP, ACWR (exploratory), fitness-fatigue (descriptive)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import DEFAULTS, AnalysisConfig


def trimp_from_stream(
    stream: pd.DataFrame, hr_max: float, hr_rest: float, cfg: AnalysisConfig = DEFAULTS
) -> float | None:
    if "hr" not in stream or "elapsed_s" not in stream or len(stream) < 2:
        return None
    hr = stream["hr"].to_numpy(dtype=float)
    t = stream["elapsed_s"].to_numpy(dtype=float)
    reserve = hr_max - hr_rest
    if reserve <= 0:
        return None
    x = np.clip((hr - hr_rest) / reserve, 0.0, 1.0)
    a = cfg.trimp_a if cfg.sex.upper() == "M" else 0.86
    b = cfg.trimp_b if cfg.sex.upper() == "M" else 1.67
    dt_min = np.diff(t) / 60.0
    x_mid = (x[:-1] + x[1:]) / 2.0
    valid = np.isfinite(x_mid) & (dt_min > 0)
    if not valid.any():
        return None
    return float(np.sum(dt_min[valid] * x_mid[valid] * a * np.exp(b * x_mid[valid])))


def daily_load_series(daily_trimp: dict[str, float]) -> pd.Series:
    if not daily_trimp:
        return pd.Series(dtype=float)
    idx = pd.to_datetime(sorted(daily_trimp))
    full = pd.date_range(idx.min(), idx.max(), freq="D")
    s = pd.Series({pd.to_datetime(k): v for k, v in daily_trimp.items()}, dtype=float)
    return s.reindex(full, fill_value=0.0)


def acwr_series(daily_load: pd.Series, cfg: AnalysisConfig = DEFAULTS) -> pd.DataFrame:
    acute = daily_load.ewm(alpha=cfg.acwr_lambda_acute, adjust=False).mean()
    chronic = daily_load.ewm(alpha=cfg.acwr_lambda_chronic, adjust=False).mean()
    acwr = acute / chronic.replace(0.0, np.nan)
    df = pd.DataFrame({"acute": acute, "chronic": chronic, "acwr": acwr})
    df.attrs["confidence"] = "exploratory"
    df.attrs["caveat"] = "ACWR is mathematically contested; unstable off a low base."
    return df


def fitness_fatigue(daily_load: pd.Series, cfg: AnalysisConfig = DEFAULTS) -> pd.DataFrame:
    n = len(daily_load)
    w = daily_load.to_numpy(dtype=float)
    fit = np.zeros(n)
    fat = np.zeros(n)
    for t in range(n):
        lags = t - np.arange(t + 1)
        fit[t] = np.sum(w[: t + 1] * np.exp(-lags / cfg.banister_tau_fitness))
        fat[t] = np.sum(w[: t + 1] * np.exp(-lags / cfg.banister_tau_fatigue))
    perf = cfg.banister_k1 * fit - cfg.banister_k2 * fat
    df = pd.DataFrame(
        {"fitness": fit, "fatigue": fat, "performance": perf}, index=daily_load.index
    )
    df.attrs["confidence"] = "descriptive"
    df.attrs["caveat"] = "Banister params are not identifiable at this data scale."
    return df
