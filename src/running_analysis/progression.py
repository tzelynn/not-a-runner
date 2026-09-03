"""Progression metrics over time."""
from __future__ import annotations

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


def best_efforts(
    activities: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS
) -> pd.DataFrame:
    """Fastest run at each standard distance bucket, with the run it came from.

    Buckets match a run to a standard distance within 10% (same rule as
    ``progression_metrics``' pace-duration curve), so a 5.2 km run counts as a
    5 km effort.

    Args:
        activities: Activity summary frame.
        cfg: Analysis configuration (unused; keeps the metric-module signature).

    Returns:
        One row per bucket with ``distance_bucket_m``, ``activity_id``,
        ``start_time_local``, ``distance_m``, ``duration_s``, ``avg_speed_mps``
        and ``pace_s_per_km``, sorted by bucket. Empty when nothing matches.
    """
    columns = [
        "distance_bucket_m",
        "activity_id",
        "start_time_local",
        "distance_m",
        "duration_s",
        "avg_speed_mps",
        "pace_s_per_km",
    ]
    needed = {"distance_m", "avg_speed_mps"}
    if not needed <= set(activities.columns) or activities.empty:
        return pd.DataFrame(columns=columns)
    tmp = activities.copy()
    tmp["distance_bucket_m"] = tmp["distance_m"].apply(
        lambda d: _bucket(float(d)) if pd.notna(d) else None
    )
    tmp = tmp.dropna(subset=["distance_bucket_m", "avg_speed_mps"])
    rows = []
    for bucket, grp in tmp.groupby("distance_bucket_m"):
        best = grp.loc[grp["avg_speed_mps"].idxmax()]
        speed = float(best["avg_speed_mps"])
        rows.append(
            {
                "distance_bucket_m": int(bucket),
                "activity_id": best.get("activity_id"),
                "start_time_local": best.get("start_time_local"),
                "distance_m": float(best["distance_m"]),
                "duration_s": float(best["duration_s"])
                if pd.notna(best.get("duration_s"))
                else None,
                "avg_speed_mps": speed,
                "pace_s_per_km": 1000.0 / speed if speed > 0 else None,
            }
        )
    return pd.DataFrame(rows, columns=columns).sort_values("distance_bucket_m")
