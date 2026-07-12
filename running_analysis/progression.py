"""Progression metrics over time."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import DEFAULTS, AnalysisConfig

_BUCKETS = [1000, 3000, 5000, 10000, 21100, 42200]


def _bucket(distance_m: float) -> int | None:
    for b in _BUCKETS:
        if abs(distance_m - b) <= 0.1 * b:  # within 10% of a standard distance
            return b
    return None


def progression_metrics(
    perf_table: pd.DataFrame, activities: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS
) -> dict[str, pd.DataFrame]:
    perf_trend = perf_table.sort_values("start_time_local").reset_index(drop=True)
    perf_trend["perf_index_roll"] = perf_trend["perf_index"].rolling(5, min_periods=1).mean()

    rows = []
    if {"distance_m", "avg_speed_mps"} <= set(activities.columns):
        tmp = activities.copy()
        tmp["distance_bucket_m"] = tmp["distance_m"].apply(
            lambda d: _bucket(float(d)) if pd.notna(d) else None
        )
        tmp = tmp.dropna(subset=["distance_bucket_m", "avg_speed_mps"])
        for bucket, grp in tmp.groupby("distance_bucket_m"):
            rows.append(
                {"distance_bucket_m": int(bucket), "best_speed_mps": float(grp["avg_speed_mps"].max())}
            )
    curve = pd.DataFrame(rows, columns=["distance_bucket_m", "best_speed_mps"]).sort_values(
        "distance_bucket_m"
    )
    return {"perf_trend": perf_trend, "pace_duration_curve": curve}
