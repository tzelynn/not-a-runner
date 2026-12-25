"""Time off from running: declared in advance, or read from the history.

A break changes three things. The days inside it carry no running. The days
after it come back in steps, because fitness and tissue tolerance both fall
while nothing is being run. And the weeks before it stop needing a recovery
week, because the break is one.

The return follows Daniels' time-off table: up to five days off costs nothing;
after that the way back lasts as long as the break did, easy running only, at
half and then three quarters of the usual load, starting at a third when the
break was longer than four weeks.

The plan is rebuilt on every sync, so a return cannot live only in the
declared dates: once the break is behind the athlete it is read off the gap in
their runs instead (:func:`observed_break`). That also catches the break
nobody declared -- an illness, a busy fortnight.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, replace

import pandas as pd

from .config import DEFAULTS, AnalysisConfig

_DAY = dt.timedelta(days=1)


@dataclass(frozen=True)
class Window:
    """A stretch of the block the athlete will not be training normally.

    Attributes:
        start: First day away, inclusive.
        end: Last day away, inclusive.
        retained: Fraction of normal volume still run *on the days the window
            covers*, 0.0 for a full break. A week the window only partly
            covers keeps whatever the athlete normally runs on the days
            outside it -- see ``raceplan.weekday_volume_shares``.
        observed: Whether it was read from the run history rather than
            declared by the athlete.
    """

    start: dt.date
    end: dt.date
    retained: float = 0.0
    observed: bool = False


@dataclass(frozen=True)
class WeekShape:
    """What time off does to one calendar week.

    Attributes:
        returning: Whether a running day of the week is part of a return.
        days_away: Days covered by a window.
        kept: Share of a normal week still run, counting only the days away;
            ``None`` when no window touches the week.
        day_shares: Seven caps on each day's share of its normal distance,
            Monday first; ``None`` where the day is an ordinary one.
    """

    returning: bool
    days_away: int
    kept: float | None
    day_shares: list[float | None]


def monday(day: dt.date) -> dt.date:
    """The Monday of the week holding ``day``."""
    return day - dt.timedelta(days=day.weekday())


def retained_on(day: dt.date, windows) -> float | None:
    """Retained fraction for one day, or ``None`` if no window covers it.

    Windows may overlap -- a fortnight away can contain a few days on which
    nothing at all is run. Where several cover the same day the most
    restrictive one wins, so the answer does not depend on the order they were
    declared in.
    """
    covering = [
        max(0.0, min(1.0, float(window.retained)))
        for window in windows or ()
        if window.start <= day <= window.end
    ]
    return min(covering) if covering else None


def _absences(windows, cfg: AnalysisConfig) -> list[tuple[dt.date, int]]:
    """``(last day, length)`` of every unbroken stretch without real training.

    A window that keeps at least ``cfg.return_maintained_share`` of normal
    running is not one: that much is enough to hold endurance.
    """
    days = sorted(
        {
            window.start + dt.timedelta(days=i)
            for window in windows or ()
            for i in range((window.end - window.start).days + 1)
        }
    )
    out: list[tuple[dt.date, int]] = []
    for day in days:
        if retained_on(day, windows) >= cfg.return_maintained_share:
            continue
        if out and out[-1][0] == day - _DAY:
            out[-1] = (day, out[-1][1] + 1)
        else:
            out.append((day, 1))
    return out


def return_steps(days_off: int, cfg: AnalysisConfig = DEFAULTS) -> list[float]:
    """The share of normal load for each day of the way back.

    Args:
        days_off: Consecutive days without running.
        cfg: Analysis configuration.

    Returns:
        One share per day, first day back first; empty when the break was too
        short to need a return.
    """
    if days_off <= cfg.return_free_days:
        return []
    steps = (
        cfg.return_steps_short
        if days_off <= cfg.return_short_max_days
        else cfg.return_steps_long
    )
    length = min(days_off, cfg.return_max_days)
    return [steps[i * len(steps) // length] for i in range(length)]


def return_share(day: dt.date, windows, cfg: AnalysisConfig = DEFAULTS) -> float | None:
    """The share of normal load ``day`` is capped at while returning.

    Returns:
        The share, or ``None`` when the day is not part of a return. Where two
        returns overlap the lower one holds.
    """
    shares = []
    for end, length in _absences(windows, cfg):
        steps = return_steps(length, cfg)
        back = (day - end).days - 1
        if 0 <= back < len(steps):
            shares.append(steps[back])
    return min(shares) if shares else None


def week_shape(
    week_start: dt.date,
    windows,
    weekday_shares: list[float],
    cfg: AnalysisConfig = DEFAULTS,
) -> WeekShape:
    """How time off bears on the week starting ``week_start``.

    Args:
        week_start: The week's Monday.
        windows: Every break, declared or observed.
        weekday_shares: The share of a normal week run on each weekday, Monday
            first. A break or a return over rest days changes nothing.
        cfg: Analysis configuration.

    Returns:
        The week's shape.
    """
    kept, away, returning = 0.0, 0, False
    day_shares: list[float | None] = []
    for offset in range(7):
        day = week_start + dt.timedelta(days=offset)
        weight = weekday_shares[offset]
        held = retained_on(day, windows)
        if held is not None:
            away += 1
            kept += weight * held
            day_shares.append(held)
            continue
        kept += weight
        back = return_share(day, windows, cfg)
        returning = returning or (back is not None and weight > 0)
        day_shares.append(back)
    share = min(1.0, max(0.0, kept)) if away else None
    return WeekShape(returning, away, share, day_shares)


def _run_dates(detail: pd.DataFrame | None) -> list[dt.date]:
    if detail is None or detail.empty or 'start_time_local' not in detail.columns:
        return []
    times = pd.to_datetime(detail['start_time_local'], errors='coerce').dropna()
    return sorted({t.date() for t in times})


def observed_break(
    detail: pd.DataFrame | None,
    wellness: pd.DataFrame | None,
    today: dt.date,
    cfg: AnalysisConfig = DEFAULTS,
) -> Window | None:
    """The latest gap in the runs that this week still has to allow for.

    A gap counts only as far as the export reaches. Days after the last night
    or run on file are unknown, not days off: they may simply not have been
    synced yet.

    Args:
        detail: The run detail frame.
        wellness: Daily wellness frame, for how far the export reaches.
        today: The day the plan is built on.
        cfg: Analysis configuration.

    Returns:
        The break, or ``None`` when there was none longer than
        ``cfg.return_free_days``, or its return ended before last week.
    """
    runs = [day for day in _run_dates(detail) if day <= today]
    if not runs:
        return None
    seen = runs[-1]
    if wellness is not None and not wellness.empty and 'date' in wellness:
        nights = pd.to_datetime(wellness['date'], errors='coerce').dropna()
        if len(nights):
            seen = max(seen, nights.max().date())
    # today is still open: a run may yet happen
    seen = min(seen, today - _DAY)
    marks = [*runs, seen + _DAY] if seen > runs[-1] else runs
    for i in range(len(marks) - 1, 0, -1):
        gap = Window(marks[i - 1] + _DAY, marks[i] - _DAY, observed=True)
        length = (gap.end - gap.start).days + 1
        if return_steps(length, cfg):
            return gap if _bears_on(gap, today, cfg) else None
    return None


def _bears_on(window: Window, today: dt.date, cfg: AnalysisConfig) -> bool:
    """Whether a break still shapes the week ``today`` is in.

    It does until one full week after the return, which goes back to what was
    run before the break.
    """
    length = (window.end - window.start).days + 1
    last = window.end + dt.timedelta(days=len(return_steps(length, cfg)))
    return monday(today) <= monday(last) + dt.timedelta(days=7)


def current_breaks(
    declared,
    detail: pd.DataFrame | None,
    wellness: pd.DataFrame | None,
    today: dt.date,
    cfg: AnalysisConfig = DEFAULTS,
) -> list[Window]:
    """The declared breaks as they turned out, plus any the history shows.

    A run inside a full break cancels the days before it: someone who planned a
    fortnight off and came back after one week is back. A break that went as
    declared keeps its own dates through the return, rather than the slightly
    longer gap in the runs, or each rebuild would move the way back.

    Args:
        declared: Breaks the athlete entered.
        detail: The run detail frame.
        wellness: Daily wellness frame.
        today: The day the plan is built on.
        cfg: Analysis configuration.

    Returns:
        The windows to plan around, earliest first.
    """
    runs = [day for day in _run_dates(detail) if day <= today]
    out: list[Window] = []
    for window in declared or ():
        kept = window
        inside = [day for day in runs if window.start <= day <= window.end]
        # with some running kept, a run inside it is the plan, not a return
        if inside and window.retained <= 0.0:
            kept = replace(window, start=inside[-1] + _DAY)
        if kept.start <= kept.end and _bears_on(kept, today, cfg):
            out.append(kept)
    seen = observed_break(detail, wellness, today, cfg)
    slack = dt.timedelta(days=cfg.break_slack_days)
    if seen is not None and not any(
        w.retained < cfg.return_maintained_share
        and w.start <= seen.start + slack
        and w.end >= seen.end - slack
        for w in out
    ):
        out.append(seen)
    return sorted(out, key=lambda w: (w.start, w.end))


def training_before(windows, today: dt.date, cfg: AnalysisConfig = DEFAULTS) -> dt.date:
    """The day whose training history says what a normal week is.

    Today, unless a break is under way or just over: the weeks inside it are
    not what the athlete normally runs, so it is read as at the break's start.
    """
    starts = [
        w.start
        for w in windows or ()
        if w.start <= today and w.retained < cfg.return_maintained_share
    ]
    return min([today, *starts])
