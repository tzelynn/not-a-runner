"""Whether the athlete is recovering, read off resting HR, HRV and sleep.

Three nightly series say little on their own: a resting heart rate of 60 is
neither good nor bad until it is set against what is normal for this person.
So each is smoothed over a week and compared with a line. For heart rate and
HRV the line comes from the athlete's own last four weeks; for sleep it is the
published seven hours, because sleeping badly for a month does not make it
enough.

The same reading drives the Today chip and the Trends chart, so the two cannot
tell different stories.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass

import pandas as pd

from .config import DEFAULTS, AnalysisConfig
from .insights import GOOD, NEUTRAL, WARNING

RESTING_HR = 'resting_hr'
HRV = 'hrv_ms'
SLEEP = 'sleep_h'

SETTLED = 'settled'
STRAINED = 'strained'
SHORT_SLEEP = 'short on sleep'
UNKNOWN = 'too early'


@dataclass(frozen=True)
class Signal:
    """One recovery signal, as it stands now.

    Attributes:
        key: ``resting_hr`` / ``hrv_ms`` / ``sleep_h``.
        ok: Whether the last week is on the recovered side of the line;
            ``None`` when there are too few nights to say.
        value: The latest seven-day mean.
        limit: The line it is judged against.
        baseline: The athlete's own four-week mean.
    """

    key: str
    ok: bool | None
    value: float | None
    limit: float | None
    baseline: float | None


@dataclass(frozen=True)
class Recovery:
    """The reading, with the daily series behind it.

    Attributes:
        state: ``settled`` / ``strained`` / ``short on sleep`` / ``too early``.
        tier: The insight tier for that state.
        signals: One per series that has any data.
        daily: One row per calendar day with, for each series, the night's
            value, its ``_avg`` (seven-day mean) and the ``_lo`` / ``_hi`` of
            the normal range (``NaN`` where that side has no limit).
    """

    state: str
    tier: str
    signals: list[Signal]
    daily: pd.DataFrame


def _nightly(wellness: pd.DataFrame | None) -> pd.DataFrame:
    """The three series on a dense calendar, gaps left as ``NaN``."""
    if wellness is None or wellness.empty or 'date' not in wellness:
        return pd.DataFrame()
    blank = pd.Series(float('nan'), index=wellness.index)

    def column(name: str) -> pd.Series:
        return pd.to_numeric(wellness.get(name, blank), errors='coerce').astype(float)

    frame = pd.DataFrame(
        {
            'date': pd.to_datetime(wellness['date'], errors='coerce').dt.normalize(),
            RESTING_HR: column('resting_hr'),
            HRV: column('hrv_avg_ms'),
            SLEEP: column('sleep_duration_s') / 3600.0,
        }
    ).dropna(subset=['date'])
    if frame.empty:
        return pd.DataFrame()
    # a zero is a night the watch was not worn, not a heart rate or a sleep
    values = frame.set_index('date').sort_index()
    values = values.where(values > 0)
    values = values[~values.index.duplicated(keep='last')].dropna(how='all')
    if values.empty:
        return pd.DataFrame()
    return values.reindex(pd.date_range(values.index[0], values.index[-1], freq='D'))


def read_recovery(
    wellness: pd.DataFrame | None,
    cfg: AnalysisConfig = DEFAULTS,
    through: dt.date | None = None,
) -> Recovery | None:
    """Judge the last week of nights against what is normal.

    Resting heart rate is strained at ``cfg.rhr_elevated_bpm`` over the
    baseline; HRV when its weekly mean drops ``cfg.recovery_hrv_sd`` standard
    deviations below it; sleep under ``cfg.recovery_sleep_min_h``. An HRV above
    the range is shown but never flagged.

    Args:
        wellness: The daily wellness frame.
        cfg: Analysis configuration.
        through: The last night to read, for the reading as it stood on an
            earlier day; every night on file when ``None``.

    Returns:
        The reading, or ``None`` when the export has no recovery data at all.
    """
    daily = _nightly(wellness)
    if through is not None and not daily.empty:
        daily = daily[daily.index <= pd.Timestamp(through)].copy()
    if daily.empty:
        return None
    signals: list[Signal] = []
    for key in (RESTING_HR, HRV, SLEEP):
        night = daily[key]
        if night.notna().sum() == 0:
            continue
        week = night.rolling(
            cfg.recovery_week_days, min_periods=cfg.recovery_min_week_nights
        ).mean()
        month = night.rolling(
            cfg.rhr_baseline_days, min_periods=cfg.recovery_min_baseline_nights
        )
        base = month.mean()
        nan = pd.Series(float('nan'), index=night.index)
        if key == RESTING_HR:
            lo, hi = nan, base + cfg.rhr_elevated_bpm
            limit = hi
        elif key == HRV:
            spread = month.std() * cfg.recovery_hrv_sd
            lo, hi = base - spread, base + spread
            limit = lo
        else:
            lo, hi = pd.Series(cfg.recovery_sleep_min_h, index=night.index), nan
            limit = lo
        daily[f'{key}_avg'], daily[f'{key}_lo'], daily[f'{key}_hi'] = week, lo, hi
        value, line = week.iloc[-1], limit.iloc[-1]
        known = pd.notna(value) and pd.notna(line)
        ok = None
        if known:
            ok = bool(value < line) if key == RESTING_HR else bool(value >= line)
        signals.append(
            Signal(
                key,
                ok,
                float(value) if pd.notna(value) else None,
                float(line) if pd.notna(line) else None,
                float(base.iloc[-1]) if pd.notna(base.iloc[-1]) else None,
            )
        )
    by_key = {s.key: s.ok for s in signals}
    if by_key.get(RESTING_HR) is False or by_key.get(HRV) is False:
        state, tier = STRAINED, WARNING
    elif by_key.get(RESTING_HR) is None and by_key.get(HRV) is None:
        # sleep alone does not say whether the body has recovered
        state, tier = UNKNOWN, NEUTRAL
    elif by_key.get(SLEEP) is False:
        state, tier = SHORT_SLEEP, WARNING
    else:
        state, tier = SETTLED, GOOD
    return Recovery(state, tier, signals, daily)
