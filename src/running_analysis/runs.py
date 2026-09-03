"""Per-run detail table: one row per run, joining the pure metric modules.

This is the single pass over the activity streams. Every column is best-effort:
a run whose stream cannot support a metric carries ``None`` for it (never NaN
propagated from a broken input, never an exception), so downstream consumers
can skip that run for that metric alone.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import efficiency, load, performance, trends
from .athlete import AthleteProfile
from .config import DEFAULTS, AnalysisConfig
from .gap import gap_pace

ZONE_NAMES = ('Z1', 'Z2', 'Z3', 'Z4', 'Z5')

# Seiler's three-zone intensity model mapped onto the %HR-reserve zones.
EASY_ZONES = ('Z1', 'Z2')
MODERATE_ZONES = ('Z3',)
HARD_ZONES = ('Z4', 'Z5')

RUN_DETAIL_COLUMNS = [
    'activity_id',
    'start_time_local',
    'activity_name',
    'distance_m',
    'duration_s',
    'avg_pace_s_per_km',
    'gap_pace_s_per_km',
    'avg_hr',
    'max_hr',
    'avg_cadence',
    'temperature_c',
    'elevation_gain_m',
    'perf_index',
    'trimp',
    'ef',
    'decoupling_pct',
    'hr_drift_pct',
    'pacing',
    *(f'{name.lower()}_s' for name in ZONE_NAMES),
    'easy_s',
    'moderate_s',
    'hard_s',
]


def hr_zone_seconds(
    stream: pd.DataFrame, hr_zones: dict[str, tuple[float, float]]
) -> dict[str, float]:
    """Split a stream's elapsed time across the %HR-reserve zones.

    Samples below Z1's upper bound fall in Z1 and samples above Z4's upper
    bound fall in Z5, so warm-up drift and maximal surges are still counted.

    Args:
        stream: Activity stream with ``hr`` and ``elapsed_s`` columns.
        hr_zones: Zone name -> (low, high) bpm, as ``athlete.AthleteProfile``
            supplies it.

    Returns:
        Zone name -> seconds, or ``{}`` when the stream cannot support it.
    """
    names = [name for name in ZONE_NAMES if name in hr_zones]
    if not names or 'hr' not in stream or 'elapsed_s' not in stream or len(stream) < 2:
        return {}
    hr = stream['hr'].to_numpy(dtype=float)
    t = stream['elapsed_s'].to_numpy(dtype=float)
    dt = np.diff(t)
    mid = (hr[:-1] + hr[1:]) / 2.0
    valid = np.isfinite(mid) & np.isfinite(dt) & (dt > 0)
    if not valid.any():
        return {}
    bounds = np.array([hr_zones[name][1] for name in names], dtype=float)
    idx = np.clip(np.searchsorted(bounds, mid[valid], side='left'), 0, len(names) - 1)
    out = dict.fromkeys(names, 0.0)
    for i, name in enumerate(names):
        out[name] = float(dt[valid][idx == i].sum())
    return out


def _avg_pace(row, distance_m: float | None, duration_s: float | None) -> float | None:
    pace = row.get('avg_pace_s_per_km')
    if pace is not None and pd.notna(pace) and float(pace) > 0:
        return float(pace)
    if distance_m and duration_s and distance_m > 0:
        return duration_s / (distance_m / 1000.0)
    return None


def _float_or_none(value) -> float | None:
    if value is None or pd.isna(value):
        return None
    return float(value)


def run_detail_table(
    activities: pd.DataFrame,
    streams_by_id: dict[str, pd.DataFrame],
    profile: AthleteProfile,
    cfg: AnalysisConfig = DEFAULTS,
) -> pd.DataFrame:
    """Build the per-run detail frame, one row per run that has a stream.

    Args:
        activities: Activity summary frame from ``loaders.load_activities``.
        streams_by_id: Activity id -> stream frame.
        profile: Athlete profile (supplies HR bounds and zones).
        cfg: Analysis configuration.

    Returns:
        A frame with ``RUN_DETAIL_COLUMNS``, sorted by ``start_time_local``.
    """
    rows: list[dict] = []
    for _, activity in activities.iterrows():
        try:
            aid = str(activity['activity_id'])
            stream = streams_by_id.get(aid)
            if stream is None:
                continue
            distance_m = _float_or_none(activity.get('distance_m'))
            duration_s = _float_or_none(activity.get('duration_s'))
            trimp = None
            if profile.hr_max is not None and profile.hr_rest is not None:
                trimp = load.trimp_from_stream(
                    stream, profile.hr_max, profile.hr_rest, cfg
                )
            zone_s = hr_zone_seconds(stream, profile.hr_zones)
            row = {
                'activity_id': aid,
                'start_time_local': activity.get('start_time_local'),
                'activity_name': activity.get('activity_name'),
                'distance_m': distance_m,
                'duration_s': duration_s,
                'avg_pace_s_per_km': _avg_pace(activity, distance_m, duration_s),
                'gap_pace_s_per_km': gap_pace(stream, cfg),
                'avg_hr': _float_or_none(activity.get('avg_hr')),
                'max_hr': _float_or_none(activity.get('max_hr')),
                'avg_cadence': _float_or_none(activity.get('avg_cadence')),
                'temperature_c': _float_or_none(activity.get('temperature_c')),
                'elevation_gain_m': _float_or_none(activity.get('elevation_gain_m')),
                'perf_index': performance.performance_index(
                    activity, stream, profile, cfg
                ),
                'trimp': trimp,
                'ef': efficiency.efficiency_factor(stream, cfg),
                'decoupling_pct': efficiency.decoupling_pct(stream, cfg),
                'hr_drift_pct': efficiency.hr_drift(stream, cfg),
                'pacing': trends.pacing_strategy(stream),
            }
            for name in ZONE_NAMES:
                row[f'{name.lower()}_s'] = zone_s.get(name)
            for label, group in (
                ('easy_s', EASY_ZONES),
                ('moderate_s', MODERATE_ZONES),
                ('hard_s', HARD_ZONES),
            ):
                row[label] = (
                    sum(zone_s[name] for name in group if name in zone_s)
                    if zone_s
                    else None
                )
            rows.append(row)
        except Exception:  # noqa: BLE001
            continue
    df = pd.DataFrame(rows, columns=RUN_DETAIL_COLUMNS)
    if not df.empty:
        df = df.sort_values('start_time_local').reset_index(drop=True)
    return df


def perf_table_from_details(detail: pd.DataFrame) -> pd.DataFrame:
    """Extract the scored-run performance table from a run detail frame.

    Equivalent to ``performance.performance_table`` over the same inputs, but
    reusing the single stream pass.
    """
    columns = ['activity_id', 'start_time_local', 'perf_index']
    if detail.empty:
        return pd.DataFrame(columns=columns)
    scored = detail[detail['perf_index'].notna()]
    return scored[columns].reset_index(drop=True)


def daily_trimp_from_details(detail: pd.DataFrame) -> dict[str, float]:
    """Sum each run's TRIMP onto its calendar day (``YYYY-MM-DD`` keys)."""
    daily: dict[str, float] = {}
    for _, row in detail.iterrows():
        trimp = row.get('trimp')
        start = row.get('start_time_local')
        if trimp is None or pd.isna(trimp) or start is None or pd.isna(start):
            continue
        day = str(start)[:10]
        daily[day] = daily.get(day, 0.0) + float(trimp)
    return daily
