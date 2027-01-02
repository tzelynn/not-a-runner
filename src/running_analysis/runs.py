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
    'settled_hr',
    'late_hr',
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


def settled_heart_rate(
    stream: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS
) -> tuple[float | None, float | None]:
    """Where heart rate settled after the warm-up, and where it ended up.

    The median, because it is what a run was mostly run at: the climb at the
    start and a late drift or a hill do not move it.

    Args:
        stream: Activity stream with ``hr`` and ``elapsed_s`` columns.
        cfg: Analysis configuration.

    Returns:
        ``(settled, late)`` in bpm: the time-weighted median after
        ``cfg.progress_skip_s`` (or the second half of a run too short for
        that) and the mean of the last quarter of that stretch. Both ``None``
        without heart rate.
    """
    if 'hr' not in stream or 'elapsed_s' not in stream or len(stream) < 2:
        return None, None
    hr = stream['hr'].to_numpy(dtype=float)
    t = stream['elapsed_s'].to_numpy(dtype=float)
    dt = np.diff(t)
    mid = (hr[:-1] + hr[1:]) / 2.0
    valid = np.isfinite(mid) & np.isfinite(dt) & (dt > 0)
    if not valid.any():
        return None, None
    start, end = t[:-1][valid], t[1:][valid].max()
    warm = min(start[0] + cfg.progress_skip_s, (start[0] + end) / 2.0)
    late_from = end - (end - warm) / 4.0
    mid, dt = mid[valid], dt[valid]
    settled, late = start >= warm, start >= late_from
    if not settled.any():
        return None, None
    order = np.argsort(mid[settled])
    passed = np.cumsum(dt[settled][order])
    middle = np.searchsorted(passed, passed[-1] / 2.0)
    return (
        float(mid[settled][order][middle]),
        float(np.average(mid[late], weights=dt[late])) if late.any() else None,
    )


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
            # one grade-adjusted pace per run: the row, the index and EF share it
            gap = gap_pace(stream, cfg)
            row = {
                'activity_id': aid,
                'start_time_local': activity.get('start_time_local'),
                'activity_name': activity.get('activity_name'),
                'distance_m': distance_m,
                'duration_s': duration_s,
                'avg_pace_s_per_km': _avg_pace(activity, distance_m, duration_s),
                'gap_pace_s_per_km': gap,
                'avg_hr': _float_or_none(activity.get('avg_hr')),
                'max_hr': _float_or_none(activity.get('max_hr')),
                'avg_cadence': _float_or_none(activity.get('avg_cadence')),
                'temperature_c': _float_or_none(activity.get('temperature_c')),
                'elevation_gain_m': _float_or_none(activity.get('elevation_gain_m')),
                'perf_index': performance.performance_index_from_gap(
                    activity, gap, profile, cfg
                ),
                'trimp': trimp,
                'ef': efficiency.efficiency_factor_from_gap(stream, gap),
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
            row['settled_hr'], row['late_hr'] = settled_heart_rate(stream, cfg)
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


def _trace_value(value: float) -> float | None:
    """Round a trace sample for the payload, mapping NaN to ``None``."""
    return round(float(value), 1) if np.isfinite(value) else None


def _smooth_pace(pace: list, slice_s: float, cfg: AnalysisConfig) -> list:
    """Smooth a trace's pace enough to read its shape.

    A rolling median, so a stop at the lights or a GPS jump is outvoted rather
    than averaged in and the edge of an interval stays an edge, then a rolling
    mean over the same window to take the steps off.

    Args:
        pace: Pace per slice, ``None`` where there is none.
        slice_s: Seconds each slice spans.
        cfg: Analysis configuration.

    Returns:
        The smoothed pace, as long as ``pace`` and ``None`` in the same places.
    """
    raw = pd.Series(pace, dtype=float)
    # odd, so the window is centred; three slices is the least that can smooth
    half = max(1, round(cfg.dashboard_trace_smooth_s / slice_s / 2))
    window = {'window': 2 * half + 1, 'center': True, 'min_periods': 1}
    smooth = raw.rolling(**window).median().rolling(**window).mean()
    return [_trace_value(v) for v in smooth.where(raw.notna())]


def run_trace(stream: pd.DataFrame | None, cfg: AnalysisConfig = DEFAULTS) -> dict:
    """Downsample one run's stream into a chartable pace and heart-rate trace.

    The stream is cut into at most ``cfg.dashboard_trace_points`` equal slices
    of elapsed time and each slice is reduced to its mean, so a two-hour run and
    a twenty-minute one both arrive as a few hundred points. Pace is taken per
    slice as elapsed time over distance covered, which is the honest average
    of a slice rather than a mean of noisy instantaneous paces: distance is
    interpolated at the slice edges, so a slice holding one sample still has
    one.

    Args:
        stream: The run's stream frame, with ``elapsed_s`` and ideally
            ``distance_m`` and ``hr``.
        cfg: Analysis configuration.

    Returns:
        ``{'t_s', 'dist_m', 'pace_s_per_km', 'pace_smooth', 'hr'}``, each a
        list of equal length, ``None`` where a slice carried no usable value.
        ``pace_smooth`` is the pace over ``cfg.dashboard_trace_smooth_s``.
        Every list is empty when the stream cannot support a trace.
    """
    keys = ('t_s', 'dist_m', 'pace_s_per_km', 'pace_smooth', 'hr')
    empty = {key: [] for key in keys}
    if stream is None or 'elapsed_s' not in stream or len(stream) < 2:
        return empty
    t = pd.to_numeric(stream['elapsed_s'], errors='coerce').to_numpy(dtype=float)
    dist = (
        pd.to_numeric(stream['distance_m'], errors='coerce').to_numpy(dtype=float)
        if 'distance_m' in stream
        else np.full(len(t), np.nan)
    )
    hr = (
        pd.to_numeric(stream['hr'], errors='coerce').to_numpy(dtype=float)
        if 'hr' in stream
        else np.full(len(t), np.nan)
    )
    keep = np.isfinite(t)
    t, dist, hr = t[keep], dist[keep], hr[keep]
    if len(t) < 2 or t[-1] <= t[0]:
        return empty
    n = max(2, min(int(cfg.dashboard_trace_points), len(t)))
    edges = np.linspace(t[0], t[-1], n + 1)
    idx = np.clip(np.searchsorted(edges, t, side='right') - 1, 0, n - 1)
    finite = np.isfinite(dist)
    edge_d = np.interp(edges, t[finite], dist[finite]) if finite.sum() >= 2 else None
    out = {key: [] for key in empty}
    for i in range(n):
        mask = idx == i
        if not mask.any():
            continue
        seg_d = dist[mask]
        seg_hr = hr[mask]
        pace = np.nan
        if edge_d is not None:
            moved = edge_d[i + 1] - edge_d[i]
            if moved > 0:
                pace = (edges[i + 1] - edges[i]) / (moved / 1000.0)
        out['t_s'].append(_trace_value(t[mask].mean()))
        out['dist_m'].append(
            _trace_value(np.nanmean(seg_d)) if np.isfinite(seg_d).any() else None
        )
        out['pace_s_per_km'].append(_trace_value(pace))
        out['hr'].append(
            _trace_value(np.nanmean(seg_hr)) if np.isfinite(seg_hr).any() else None
        )
    out['pace_smooth'] = _smooth_pace(out['pace_s_per_km'], edges[1] - edges[0], cfg)
    return out
