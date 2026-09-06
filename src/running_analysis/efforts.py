"""Maximal efforts extracted from inside the activity streams.

A session of 5x1000 m contains five near-maximal three-minute efforts, but as a
whole activity it averages out to nothing — which is why feeding whole runs to
``trends.fit_critical_speed`` produces the negative D' the report has to label
"unclassified". This module searches each stream for the best rolling effort at
each of a set of durations, so those efforts are visible, and gates them on
heart rate so a fast downhill kilometre is not mistaken for a maximal one.

Windows are located by elapsed time, not by row count: streams are exported at
full resolution but are not guaranteed evenly sampled, and a fixed row offset
would silently read a different duration on a 10-second-sampled file.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .athlete import AthleteProfile
from .config import DEFAULTS, AnalysisConfig

MMP_COLUMNS = [
    'duration_s',
    'distance_m',
    'speed_mps',
    'activity_id',
    'start_time_local',
    'avg_hr',
    'hr_frac',
]


def _best_window(
    elapsed: np.ndarray, distance: np.ndarray, duration: float
) -> tuple[int, int] | None:
    """Index pair of the furthest window covering at least ``duration``.

    Args:
        elapsed: Elapsed seconds, ascending.
        distance: Cumulative distance in metres, same length as ``elapsed``.
        duration: Window length in seconds.

    Returns:
        ``(start_index, end_index)`` of the window covering the most distance,
        or ``None`` when the stream is shorter than ``duration``.
    """
    ends = np.searchsorted(elapsed, elapsed + duration, side='left')
    valid = ends < len(elapsed)
    if not valid.any():
        return None
    starts = np.flatnonzero(valid)
    ends = ends[valid]
    covered = distance[ends] - distance[starts]
    if not np.isfinite(covered).any():
        return None
    best = int(np.nanargmax(covered))
    return int(starts[best]), int(ends[best])


def _usable(
    stream: pd.DataFrame,
) -> tuple[np.ndarray, np.ndarray, np.ndarray | None] | None:
    """Elapsed, cumulative-distance and heart-rate arrays, or ``None``.

    All three are filtered by the same mask and sorted by the same order, so a
    window's indices address the same samples in each.
    """
    if not {'elapsed_s', 'distance_m'} <= set(stream.columns) or len(stream) < 2:
        return None
    elapsed = stream['elapsed_s'].to_numpy(dtype=float)
    distance = stream['distance_m'].to_numpy(dtype=float)
    keep = np.isfinite(elapsed) & np.isfinite(distance)
    if keep.sum() < 2:
        return None
    order = np.argsort(elapsed[keep], kind='stable')
    hr = None
    if 'hr' in stream.columns:
        hr = stream['hr'].to_numpy(dtype=float)[keep][order]
    return elapsed[keep][order], distance[keep][order], hr


def mean_maximal_curve(
    streams_by_id: dict[str, pd.DataFrame],
    activities: pd.DataFrame,
    profile: AthleteProfile,
    cfg: AnalysisConfig = DEFAULTS,
) -> pd.DataFrame:
    """Best rolling effort at each duration, across every stream.

    Args:
        streams_by_id: Activity id -> stream frame, as ``loaders.iter_streams``
            yields them.
        activities: Activity summary frame, read only for ``start_time_local``.
        profile: Athlete profile; supplies the HR-reserve bounds. Without them
            ``hr_frac`` is ``None`` for every row and nothing is ever gated in
            as maximal.
        cfg: Analysis configuration.

    Returns:
        One row per duration in ``cfg.mmp_durations_s`` that at least one
        stream is long enough to support, carrying the effort's distance, mean
        speed, the run it came from and the mean heart rate over the window.
        Sorted by duration. Empty with ``MMP_COLUMNS`` when nothing qualifies.
    """
    starts = _start_times(activities)
    reserve = _reserve(profile)

    best: dict[float, dict] = {}
    for activity_id, stream in streams_by_id.items():
        arrays = _usable(stream)
        if arrays is None:
            continue
        elapsed, distance, hr = arrays
        for duration in cfg.mmp_durations_s:
            window = _best_window(elapsed, distance, float(duration))
            if window is None:
                continue
            i, j = window
            covered = float(distance[j] - distance[i])
            spanned = float(elapsed[j] - elapsed[i])
            if covered <= 0 or spanned <= 0:
                continue
            speed = covered / spanned
            if best.get(duration, {}).get('speed_mps', -np.inf) >= speed:
                continue
            avg_hr = _mean_hr(hr, i, j)
            best[duration] = {
                'duration_s': float(duration),
                'distance_m': covered,
                'speed_mps': speed,
                'activity_id': str(activity_id),
                'start_time_local': starts.get(str(activity_id)),
                'avg_hr': avg_hr,
                'hr_frac': _hr_frac(avg_hr, profile, reserve),
            }

    rows = [best[d] for d in sorted(best)]
    return pd.DataFrame(rows, columns=MMP_COLUMNS)


def maximal_efforts(
    curve: pd.DataFrame,
    cfg: AnalysisConfig = DEFAULTS,
    activities: pd.DataFrame | None = None,
    profile: AthleteProfile | None = None,
) -> list[tuple[float, float]]:
    """Efforts run at a near-maximal heart rate.

    The curve samples fixed durations, so a complete effort that falls between
    two of them — a 20-minute time trial, when the sampled durations are 10 and
    30 — is only ever seen as a sub-window of itself, at the slower pace those
    sub-windows were run at. Whole runs are therefore offered as candidates too
    when the activity frame is given. A session of intervals averages its
    recoveries in and so implies a low VDOT, which is harmless: every consumer
    of this list takes the best effort, and a weak candidate is simply
    discarded.

    Args:
        curve: A ``mean_maximal_curve`` frame.
        cfg: Analysis configuration; ``race_maximal_hr_frac`` is the gate.
        activities: Optional activity frame, to add whole runs as candidates.
        profile: Athlete profile; required to gate the whole runs on HR.

    Returns:
        ``(distance_m, time_s)`` pairs — the shape
        ``trends.fit_critical_speed`` takes. Empty when nothing carries heart
        rate, which is the honest answer: without it there is no way to tell a
        maximal effort from a downhill one.
    """
    out = []
    if curve is not None and not curve.empty and 'hr_frac' in curve.columns:
        gated = curve[curve['hr_frac'].notna()]
        gated = gated[gated['hr_frac'] >= cfg.race_maximal_hr_frac]
        out += [
            (float(row.distance_m), float(row.duration_s))
            for row in gated.itertuples()
            if row.distance_m > 0 and row.duration_s > 0
        ]
    out += _whole_run_efforts(activities, profile, cfg)
    return out


def _whole_run_efforts(
    activities: pd.DataFrame | None,
    profile: AthleteProfile | None,
    cfg: AnalysisConfig,
) -> list[tuple[float, float]]:
    """Whole runs whose average heart rate clears the maximal gate."""
    reserve = _reserve(profile)
    if activities is None or activities.empty or reserve is None:
        return []
    needed = {'distance_m', 'duration_s', 'avg_hr'}
    if not needed <= set(activities.columns):
        return []
    frame = activities.dropna(subset=list(needed))
    hr_frac = (frame['avg_hr'] - float(profile.hr_rest)) / reserve
    frame = frame[hr_frac >= cfg.race_maximal_hr_frac]
    return [
        (float(row.distance_m), float(row.duration_s))
        for row in frame.itertuples()
        if row.distance_m > 0 and row.duration_s > 0
    ]


def _start_times(activities: pd.DataFrame) -> dict[str, object]:
    if activities is None or activities.empty:
        return {}
    if not {'activity_id', 'start_time_local'} <= set(activities.columns):
        return {}
    return {
        str(row.activity_id): row.start_time_local for row in activities.itertuples()
    }


def _reserve(profile: AthleteProfile) -> float | None:
    if profile is None or profile.hr_max is None or profile.hr_rest is None:
        return None
    reserve = float(profile.hr_max) - float(profile.hr_rest)
    return reserve if reserve > 0 else None


def _mean_hr(hr: np.ndarray | None, i: int, j: int) -> float | None:
    if hr is None:
        return None
    window = hr[i : j + 1]
    if not np.isfinite(window).any():
        return None
    return float(np.nanmean(window))


def _hr_frac(
    avg_hr: float | None, profile: AthleteProfile, reserve: float | None
) -> float | None:
    if avg_hr is None or reserve is None:
        return None
    return (avg_hr - float(profile.hr_rest)) / reserve
