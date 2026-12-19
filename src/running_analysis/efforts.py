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

Two gates decide whether a window counts as maximal, and both matter:

* **It has to be a run.** ``loaders.iter_streams`` yields every stream file in
  the export, including the rides and swims ``loaders.load_activities`` filters
  out. A ride sits on this curve at four or five metres per second and makes
  every model downstream — Riegel, critical speed, the endurance profile —
  answer about a bike. Only streams belonging to a row of the activity frame
  are read.
* **The heart-rate bar has to move with duration.** Nobody holds 90% of heart-
  rate reserve for two and a half hours, so a flat bar silently defines a
  maximal effort as a short one and throws away the athlete's best evidence —
  the long race-pace efforts that are the whole point of anchoring a race
  prediction. ``maximal_hr_frac`` scales the bar with Daniels' own
  %VO2max-versus-duration curve instead.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import zones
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


def fastest_over_distance(stream: pd.DataFrame, metres: float) -> dict | None:
    """The quickest stretch of one stream covering ``metres``.

    For every start sample, the first sample at or past ``metres`` further on
    is found and the crossing is interpolated, so the time is for exactly the
    distance rather than for whatever sample happened to land past it.

    Args:
        stream: One activity stream with ``elapsed_s`` and ``distance_m``.
        metres: The distance.

    Returns:
        ``{'time_s', 'avg_hr'}`` (``avg_hr`` ``None`` without heart rate), or
        ``None`` when the stream is shorter than ``metres``.
    """
    arrays = _usable(stream)
    if arrays is None:
        return None
    elapsed, distance, hr = arrays
    distance = np.maximum.accumulate(distance)
    ends = np.searchsorted(distance, distance + metres, side='left')
    valid = (ends < len(distance)) & (ends > 0)
    if not valid.any():
        return None
    starts = np.flatnonzero(valid)
    ends = ends[valid]
    before = ends - 1
    span = distance[ends] - distance[before]
    with np.errstate(divide='ignore', invalid='ignore'):
        frac = np.where(
            span > 0, (distance[starts] + metres - distance[before]) / span, 1.0
        )
    crossing = elapsed[before] + frac * (elapsed[ends] - elapsed[before])
    times = crossing - elapsed[starts]
    times = np.where(times > 0, times, np.inf)
    best = int(np.argmin(times))
    if not np.isfinite(times[best]):
        return None
    return {
        'time_s': float(times[best]),
        'avg_hr': _mean_hr(hr, int(starts[best]), int(ends[best])),
    }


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
        activities: Activity summary frame. Read for ``start_time_local``, and
            as the list of which streams are runs at all — a stream with no row
            here is a ride or a swim and is skipped. An empty frame disables
            that filter rather than discarding everything.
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
    known = set(starts)

    best: dict[float, dict] = {}
    for activity_id, stream in streams_by_id.items():
        if known and str(activity_id) not in known:
            # a ride or a swim: its stream is in the export, its summary row is
            # not, and its speed would define this athlete's whole curve
            continue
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


def maximal_hr_frac(duration_s: float, cfg: AnalysisConfig = DEFAULTS) -> float:
    """The heart-rate-reserve fraction a *maximal* effort of this length runs at.

    A flat bar is the wrong shape. Daniels' own oxygen-cost curve says a
    maximal effort is at or above 100% of VO2max for anything under about
    eleven minutes, but only 89% of it at an hour and 82% at two and a half;
    %HR reserve is equivalent to %VO2 reserve (Swain & Leutholtz 1997), so the
    heart-rate bar has to fall the same way. Held flat at 90%, the gate defines
    "maximal" as "short", throws away every long race-pace effort in the
    history, and leaves a race prediction anchored on an interval — which is
    the opposite of what anchoring is for.

    The bar is therefore ``cfg.race_maximal_hr_frac`` scaled by
    ``pct_vo2max_at_time`` relative to its value at ``cfg.race_maximal_ref_s``.
    Below the reference the curve is already at its ceiling, so the bar is
    exactly the flat one it always was; above it the bar falls with the
    physiology. It never falls below ``cfg.race_maximal_hr_frac_floor``: an
    effort that easy is not maximal at any duration.

    Args:
        duration_s: Length of the effort in seconds.
        cfg: Analysis configuration.

    Returns:
        The heart-rate-reserve fraction to gate at.
    """
    if duration_s is None or not np.isfinite(duration_s) or duration_s <= 0:
        return float(cfg.race_maximal_hr_frac)
    reference = min(1.0, zones.pct_vo2max_at_time(cfg.race_maximal_ref_s / 60.0))
    if reference <= 0:
        return float(cfg.race_maximal_hr_frac)
    pct = min(1.0, zones.pct_vo2max_at_time(float(duration_s) / 60.0))
    bar = cfg.race_maximal_hr_frac * pct / reference
    return float(np.clip(bar, cfg.race_maximal_hr_frac_floor, 1.0))


def gate_maximal(
    frame: pd.DataFrame,
    cfg: AnalysisConfig = DEFAULTS,
    duration_column: str = 'duration_s',
) -> pd.DataFrame:
    """Rows whose ``hr_frac`` clears the bar for their own duration.

    Args:
        frame: Any frame carrying ``hr_frac`` and a duration column.
        cfg: Analysis configuration.
        duration_column: Which column holds the effort duration in seconds.

    Returns:
        The subset that counts as maximal. Empty when nothing does, and empty
        when the frame carries no heart rate — without it there is no way to
        tell a maximal effort from a downhill one.
    """
    if frame is None or frame.empty:
        return frame
    if 'hr_frac' not in frame.columns or duration_column not in frame.columns:
        return frame.iloc[0:0]
    hr_frac = pd.to_numeric(frame['hr_frac'], errors='coerce')
    durations = pd.to_numeric(frame[duration_column], errors='coerce')
    bars = durations.map(lambda t: maximal_hr_frac(t, cfg))
    return frame[hr_frac.notna() & durations.notna() & (hr_frac >= bars)]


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
        cfg: Analysis configuration; ``maximal_hr_frac`` supplies the gate.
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
        gated = gate_maximal(curve, cfg)
        out += [
            (float(row.distance_m), float(row.duration_s))
            for row in gated.itertuples()
            if row.distance_m > 0 and row.duration_s > 0
        ]
    out += _whole_run_efforts(activities, profile, cfg)
    return out


WHOLE_RUN_COLUMNS = ['activity_id', 'distance_m', 'duration_s', 'hr_frac']


def whole_run_maximal_efforts(
    activities: pd.DataFrame | None,
    profile: AthleteProfile | None,
    cfg: AnalysisConfig = DEFAULTS,
) -> pd.DataFrame:
    """Whole runs whose average heart rate clears the maximal gate, with ids.

    The id is what makes these pairable with a per-run frame. A window cut out
    of a run is not: the window is faster than the run it came from, so
    comparing it with anything computed over the whole run compares two
    different efforts. ``fitness.calibrate`` needs the pairing, so it needs
    these rather than the flat ``maximal_efforts`` list.

    Args:
        activities: Activity frame.
        profile: Athlete profile; supplies the HR-reserve bounds.
        cfg: Analysis configuration.

    Returns:
        A frame of ``WHOLE_RUN_COLUMNS``, empty when nothing qualifies.
    """
    reserve = _reserve(profile)
    empty = pd.DataFrame(columns=WHOLE_RUN_COLUMNS)
    if activities is None or activities.empty or reserve is None:
        return empty
    needed = {'activity_id', 'distance_m', 'duration_s', 'avg_hr'}
    if not needed <= set(activities.columns):
        return empty
    frame = activities.dropna(subset=list(needed)).copy()
    frame['hr_frac'] = (frame['avg_hr'] - float(profile.hr_rest)) / reserve
    frame = gate_maximal(frame, cfg)
    frame = frame[(frame['distance_m'] > 0) & (frame['duration_s'] > 0)]
    if frame.empty:
        return empty
    out = frame[['activity_id', 'distance_m', 'duration_s', 'hr_frac']].copy()
    out['activity_id'] = out['activity_id'].astype(str)
    return out.reset_index(drop=True)


def _whole_run_efforts(
    activities: pd.DataFrame | None,
    profile: AthleteProfile | None,
    cfg: AnalysisConfig,
) -> list[tuple[float, float]]:
    """Whole runs whose average heart rate clears the maximal gate."""
    frame = whole_run_maximal_efforts(activities, profile, cfg)
    return [
        (float(row.distance_m), float(row.duration_s)) for row in frame.itertuples()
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
