"""What the athlete's heart does at each pace, in the weather they run in.

Daniels' table prices an easy pace from fitness alone. It cannot know that the
athlete trains at 30 °C or how their heart rate climbs with speed, so its easy
pace can sit well above their easy heart rate. This module measures that link
from their own steady, flat minutes (``progress.steady_minutes``) and answers
two questions: the fastest pace that usually keeps heart rate easy, and the
usual heart rate at a given pace.

Both read heart rate *given pace*. The reverse, the median pace of minutes at
an easy heart rate, selects the athlete's best days and comes out too fast.
"""

from __future__ import annotations

import datetime as dt

import numpy as np
import pandas as pd

from . import progress
from .athlete import AthleteProfile
from .config import DEFAULTS, AnalysisConfig


def recent_minutes(
    detail: pd.DataFrame,
    streams_by_id: dict,
    today: dt.date,
    cfg: AnalysisConfig = DEFAULTS,
) -> pd.DataFrame:
    """The steady, flat minutes of the last ``cfg.train_recent_days`` days.

    Args:
        detail: A ``runs.run_detail_table`` frame.
        streams_by_id: Activity id -> stream.
        today: The day to count back from.
        cfg: Analysis configuration.

    Returns:
        A ``progress.MINUTE_COLUMNS`` frame, empty when nothing qualifies.
    """
    if detail is None or detail.empty:
        return pd.DataFrame(columns=progress.MINUTE_COLUMNS)
    when = pd.to_datetime(detail['start_time_local'], errors='coerce')
    since = pd.Timestamp(today) - pd.Timedelta(cfg.train_recent_days, unit='D')
    until = pd.Timestamp(today) + pd.Timedelta(1, unit='D')
    recent = detail[(when >= since) & (when < until)]
    return progress.steady_minutes(recent, streams_by_id, cfg)


def easy_fast_pace(
    minutes: pd.DataFrame, profile: AthleteProfile, cfg: AnalysisConfig = DEFAULTS
) -> float | None:
    """The fastest pace at which heart rate usually stays easy.

    Heart rate is regressed on speed and time into the run, every run weighing
    the same, and the line is solved at ``cfg.easy_ref_elapsed_s`` for the same
    limit a run's label is judged against.

    Args:
        minutes: A ``recent_minutes`` frame.
        profile: The athlete profile; supplies the top of Z2.
        cfg: Analysis configuration.

    Returns:
        Seconds per km, or ``None`` when there are too few minutes or runs, or
        heart rate does not rise with speed in them.
    """
    limit = profile.easy_hr_limit(cfg)
    if limit is None or minutes is None or len(minutes) < cfg.easy_min_minutes:
        return None
    if minutes['activity_id'].nunique() < cfg.easy_min_runs:
        return None
    speed = minutes['speed_mps'].to_numpy(dtype=float)
    hr = minutes['hr'].to_numpy(dtype=float)
    late = (
        minutes['elapsed_s'].to_numpy(dtype=float) - cfg.easy_ref_elapsed_s
    ) / 3600.0
    per_run = minutes.groupby('activity_id')['hr'].transform('size')
    weight = 1.0 / np.sqrt(per_run.to_numpy(dtype=float))
    design = np.column_stack([np.ones(len(speed)), speed, late])
    (level, slope, _), _, rank, _ = np.linalg.lstsq(
        design * weight[:, None], hr * weight, rcond=None
    )
    if rank < design.shape[1] or slope <= 0:
        return None
    # never beyond what has been run: past its ends the line is a guess
    solved = np.clip((limit - level) / slope, speed.min(), speed.max())
    return float(1000.0 / solved)


def usual_hr(
    minutes: pd.DataFrame,
    band: tuple[float, float],
    cfg: AnalysisConfig = DEFAULTS,
) -> float | None:
    """The median heart rate of the minutes run inside a pace band.

    Args:
        minutes: A ``recent_minutes`` frame.
        band: ``(fast, slow)`` in seconds per km.
        cfg: Analysis configuration.

    Returns:
        Beats per minute, or ``None`` when the pace has hardly been run.
    """
    if minutes is None or minutes.empty:
        return None
    pace = 1000.0 / minutes['speed_mps'].astype(float)
    inside = minutes[(pace >= band[0]) & (pace <= band[1])]
    if (
        len(inside) < cfg.progress_min_band_minutes
        or inside['activity_id'].nunique() < cfg.progress_min_band_runs
    ):
        return None
    return float(inside['hr'].median())
