"""Calibrated per-run performance index: grade+temp-neutralized speed per HR cost."""
from __future__ import annotations

import pandas as pd

from .config import DEFAULTS, AnalysisConfig
from .athlete import AthleteProfile
from .gap import gap_pace
from .environment import neutralize_pace_for_temp


def performance_index(
    activity_row, stream: pd.DataFrame, profile: AthleteProfile, cfg: AnalysisConfig = DEFAULTS
) -> float | None:
    return performance_index_from_gap(activity_row, lambda: gap_pace(stream, cfg), profile, cfg)


def performance_index_from_gap(
    activity_row, gap_s_per_km, profile: AthleteProfile, cfg: AnalysisConfig = DEFAULTS
) -> float | None:
    """`performance_index` for a run whose grade-adjusted pace is already known.

    Args:
        activity_row: The run's activity summary row.
        gap_s_per_km: Its grade-adjusted pace (s/km), ``None``, or a callable
            returning either, so the pace is only computed when it is needed.
        profile: Athlete profile (HR bounds).
        cfg: Analysis configuration.

    Returns:
        The performance index, or ``None`` when the run cannot be scored.
    """
    if profile.hr_max is None or profile.hr_rest is None:
        return None
    avg_hr = activity_row.get("avg_hr")
    if avg_hr is None or pd.isna(avg_hr):
        return None
    reserve = profile.hr_max - profile.hr_rest
    if reserve <= 0:
        return None
    hr_frac = (float(avg_hr) - profile.hr_rest) / reserve
    if hr_frac <= 0:
        return None
    gp = gap_s_per_km() if callable(gap_s_per_km) else gap_s_per_km
    if gp is None or gp <= 0:
        return None
    temp = activity_row.get("temperature_c")
    if temp is not None and pd.notna(temp):
        gp = neutralize_pace_for_temp(gp, float(temp), cfg)
    v_ref = 1000.0 / gp  # m/s flat + temp-neutral
    return v_ref / hr_frac


def performance_table(
    activities: pd.DataFrame,
    streams_by_id: dict[str, pd.DataFrame],
    profile: AthleteProfile,
    cfg: AnalysisConfig = DEFAULTS,
) -> pd.DataFrame:
    rows = []
    for _, row in activities.iterrows():
        try:
            aid = str(row["activity_id"])
            stream = streams_by_id.get(aid)
            if stream is None:
                continue
            idx = performance_index(row, stream, profile, cfg)
            if idx is None:
                continue
            rows.append(
                {"activity_id": aid, "start_time_local": row.get("start_time_local"), "perf_index": idx}
            )
        except Exception:  # noqa: BLE001
            continue
    return pd.DataFrame(rows, columns=["activity_id", "start_time_local", "perf_index"])
