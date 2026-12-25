"""Today's run, adjusted to how the body has recovered.

The week is planned from training; this decides whether *today* is the day to
run what it says. The rule is the one the HRV-guided trials used: a hard
session goes ahead only while the seven-day heart-rate variability sits inside
the athlete's own normal range, and is swapped for easy running until it does.
Resting heart rate is read the same way, and only the two agreeing -- over the
week and again last night -- is taken as a reason to rest.

It only ever takes away. A good night does not add a session, no missed
distance is made up, and a hard session moves only to a later easy day this
week that keeps it clear of the other hard ones. With no such day it is
dropped, and the schedule says so.

Nothing is remembered between runs. The week is laid out afresh each day, and
a hard session whose day has passed unrun is found and placed again, whether
it was missed or this module moved it.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, replace

import pandas as pd

from . import plan as plan_mod
from . import readouts as readouts_mod
from .config import DEFAULTS, AnalysisConfig
from .formatting import fmt_pace_range
from .insights import GOOD, NEUTRAL, WARNING
from .plan import EASY_KIND, LONG, QUALITY, REST, ScheduledDay, WeekSchedule
from .recovery import HRV, RESTING_HR, SLEEP, Recovery

READY = 'ready'
SHORT_NIGHT = 'short night'
STRAINED = 'strained'
REST_DAY = 'rest'
UNKNOWN = 'unknown'

_RUNS = (LONG, QUALITY, EASY_KIND)


@dataclass(frozen=True)
class Readiness:
    """Whether today suits hard running.

    Attributes:
        level: ``ready`` / ``short night`` / ``strained`` / ``rest`` /
            ``unknown``.
        tier: The insight tier for it.
        text: One plain sentence saying what it was read from.
    """

    level: str
    tier: str
    text: str


@dataclass(frozen=True)
class DayPlan:
    """The week after today's reading, and what to run next.

    Attributes:
        schedule: The week on days, adjusted.
        readiness: What it was adjusted to.
        change: What was changed about today, in one sentence, or ``None``.
        planned: The session today held before the change, or ``None``.
    """

    schedule: WeekSchedule | None
    readiness: Readiness
    change: str | None = None
    planned: str | None = None


def _flags(recovery: Recovery) -> tuple[set[str], set[str]]:
    """The heart signals over their line for the week, and for last night."""
    week = {s.key for s in recovery.signals if s.ok is False} - {SLEEP}
    last = recovery.daily.iloc[-1]
    night = set()
    if last.get(RESTING_HR, float('nan')) >= last.get(f'{RESTING_HR}_hi', float('nan')):
        night.add(RESTING_HR)
    if last.get(HRV, float('nan')) < last.get(f'{HRV}_lo', float('nan')):
        night.add(HRV)
    return week, night


def read_readiness(
    recovery: Recovery | None,
    today: dt.date,
    *,
    rested_yesterday: bool = False,
    cfg: AnalysisConfig = DEFAULTS,
) -> Readiness:
    """Read today's readiness off the overnight numbers.

    Args:
        recovery: The recovery reading, from ``recovery.read_recovery``.
        today: The day being decided.
        rested_yesterday: Whether yesterday held no run. A second rest day in a
            row is not prescribed: easy running is what the trials used, and a
            week of low readings must not become a week of none.
        cfg: Analysis configuration.

    Returns:
        The reading. ``unknown`` when there is no recent night or too few to
        compare, in which case nothing is changed.
    """
    if recovery is None or recovery.daily.empty:
        return Readiness(
            UNKNOWN, NEUTRAL, 'No overnight numbers yet, so the plan stands as it is.'
        )
    latest = recovery.daily.index[-1].date()
    if (today - latest).days > cfg.ready_max_age_days:
        return Readiness(
            UNKNOWN, NEUTRAL, 'No recent night on file. Sync to check today’s run.'
        )
    hearts = [s for s in recovery.signals if s.key != SLEEP]
    if all(s.ok is None for s in hearts):
        return Readiness(
            UNKNOWN, NEUTRAL, 'Too few nights yet to know what is normal for you.'
        )
    week, night = _flags(recovery)
    both = {RESTING_HR, HRV}
    if week == both and night == both and not rested_yesterday:
        return Readiness(
            REST_DAY,
            WARNING,
            'Your resting heart rate is up and your heart-rate variability down, '
            'this week and last night.',
        )
    if week:
        text = {
            frozenset({RESTING_HR}): 'Your resting heart rate has been above your '
            'normal range this week.',
            frozenset({HRV}): 'Your heart-rate variability has been below your '
            'normal range this week.',
        }.get(
            frozenset(week),
            'Your resting heart rate is up and your heart-rate variability down '
            'this week.',
        )
        return Readiness(STRAINED, WARNING, text)
    slept = recovery.daily.iloc[-1].get(SLEEP)
    if latest == today and pd.notna(slept) and slept < cfg.ready_short_night_h:
        return Readiness(
            SHORT_NIGHT, NEUTRAL, f'You slept {slept:.1f} hours last night.'
        )
    return Readiness(READY, GOOD, 'Your overnight numbers are in their normal range.')


# --- the week -----------------------------------------------------------------


@dataclass(frozen=True)
class _Ran:
    """What was run on one day."""

    km: float
    sessions: tuple[str, ...]

    @property
    def hard(self) -> bool:
        return readouts_mod.HARD in self.sessions

    @property
    def easy_only(self) -> bool:
        return all(
            s in (readouts_mod.EASY, readouts_mod.LONG_EASY) for s in self.sessions
        )


def _ran(detail: pd.DataFrame, reads: list, today: dt.date) -> dict[dt.date, _Ran]:
    """What the last fortnight's days held, by date."""
    if detail is None or detail.empty:
        return {}
    session = {r.activity_id: r.session for r in reads or []}
    times = pd.to_datetime(detail['start_time_local'], errors='coerce')
    out: dict[dt.date, _Ran] = {}
    for index in detail.index[times >= pd.Timestamp(today - dt.timedelta(days=14))]:
        day = times[index].date()
        if day > today:
            continue
        km = plan_mod._num(detail.at[index, 'distance_m']) or 0.0
        before = out.get(day, _Ran(0.0, ()))
        kind = session.get(str(detail.at[index, 'activity_id']), '')
        out[day] = _Ran(before.km + km / 1000.0, (*before.sessions, kind))
    return out


def _easy(day: ScheduledDay, km: float | None, pace) -> ScheduledDay:
    """``day`` as an easy run of ``km``."""
    size = f'about {km:.0f} km' if km else 'easy'
    return replace(
        day,
        kind=EASY_KIND,
        session='Easy run',
        km=km,
        pace=pace,
        zone='E',
        detail=f'{size} at {fmt_pace_range(*pace)}' if pace else size,
        note='Keep it conversational. If it still feels hard, cut it short.',
    )


def _rest(day: ScheduledDay) -> ScheduledDay:
    return replace(
        day,
        kind=REST,
        session='Rest',
        km=None,
        pace=None,
        zone=None,
        detail='',
        note='Rest day. If you feel unwell, wait until you do not.',
    )


def _move(day: ScheduledDay, session: ScheduledDay) -> ScheduledDay:
    """``session`` on the date of ``day``."""
    return replace(session, date=day.date, weekday=day.weekday)


def _room(
    days: list[ScheduledDay],
    kind: str,
    hard: set[dt.date],
    since: dt.date,
    ran: dict[dt.date, _Ran],
    cfg: AnalysisConfig,
) -> int | None:
    """The first easy day from ``since`` that a ``kind`` session can take."""
    taken = hard | {
        d.date for d in days if d.date >= since and d.kind in (LONG, QUALITY)
    }
    # the long run only has to stay clear of hard running still to come
    if kind == LONG:
        taken = {d for d in taken if d >= since}
    for i, day in enumerate(days):
        if day.date < since or day.kind != EASY_KIND or day.date in ran:
            continue
        if all(abs((day.date - t).days) >= cfg.plan_min_hard_gap_days for t in taken):
            return i
    return None


def _full_day(day: ScheduledDay) -> str:
    return f'{day.date:%A}'


def _name(day: ScheduledDay) -> str:
    return day.session[0].lower() + day.session[1:]


def adapt_week(
    schedule: WeekSchedule | None,
    readiness: Readiness,
    detail: pd.DataFrame,
    reads: list,
    today: dt.date,
    cfg: AnalysisConfig = DEFAULTS,
) -> DayPlan:
    """Fit the rest of the week to today's reading and to what has been run.

    Args:
        schedule: This week on its days.
        readiness: Today's reading.
        detail: The run detail frame.
        reads: The run readings, for how hard each run was.
        today: The day being decided.
        cfg: Analysis configuration.

    Returns:
        The week with today adjusted and any missed hard session placed again
        or dropped, each said in a note.
    """
    if schedule is None or not schedule.days:
        return DayPlan(schedule, readiness)
    ran = _ran(detail, reads, today)
    days = list(schedule.days)
    notes = list(schedule.notes)
    hard = {day for day, run in ran.items() if run.hard}
    pace = next((d.pace for d in days if d.zone == 'E' and d.pace), None)
    race_week = any(d.kind not in (*_RUNS, REST, 'away') for d in days)
    now = next((i for i, d in enumerate(days) if d.date == today), None)
    if now is None:
        return DayPlan(schedule, readiness)

    if not race_week:
        _replace_missed(days, notes, hard, ran, readiness, today, cfg)

    change = planned = None
    day = days[now]
    if day.date not in ran and day.kind in _RUNS:
        after = today + dt.timedelta(days=1)
        if day.kind == QUALITY:
            days, change = _hard_day(days, now, hard, ran, readiness, pace, cfg)
        elif readiness.level == REST_DAY:
            to = _room(days, LONG, hard, after, ran, cfg) if day.kind == LONG else None
            days[now] = _rest(day)
            change = f'Rest today instead of the {_name(day)}.'
            if to is not None:
                days[to] = _move(days[to], day)
                change = f'Rest today; the {_name(day)} moves to {_full_day(days[to])}.'
        elif readiness.level == STRAINED and day.kind == LONG:
            # any race-pace finish goes; the distance stays, run by feel
            days[now] = replace(
                _easy(day, day.km, pace),
                kind=LONG,
                session=day.session,
                note='Easy all the way today, and turn back early if it feels heavy.',
            )
            change = 'Run all of it easy today, and stop early if it feels heavy.'
        if change is not None:
            planned = day.session
    return DayPlan(
        replace(schedule, days=days, notes=notes), readiness, change, planned
    )


def _hard_day(days, now, hard, ran, readiness, pace, cfg):
    """Today's hard session: run it, move it, or let it go."""
    day = days[now]
    yesterday = day.date - dt.timedelta(days=1)
    tired_legs = yesterday in hard
    must = readiness.level in (STRAINED, REST_DAY)
    if not must and readiness.level != SHORT_NIGHT and not tired_legs:
        return days, None
    # today gives the session up, so it does not block the day it moves to
    days = list(days)
    days[now] = _easy(day, day.km, pace)
    to = _room(days, QUALITY, hard, day.date + dt.timedelta(days=1), ran, cfg)
    if to is None and not must:
        days[now] = day
        why = 'Yesterday was hard' if tired_legs else 'After a short night'
        return days, f'{why}, so run this one by feel and stop early if it drags.'
    name = _name(day)
    if to is not None:
        # the two days trade places, distance and all
        days[now] = _easy(day, days[to].km or day.km, pace)
        days[to] = _move(days[to], day)
        moved = f'the {name} moves to {_full_day(days[to])}'
    else:
        moved = f'the {name} is left out this week'
    if readiness.level == REST_DAY:
        days[now] = _rest(day)
        return days, f'Rest today; {moved}.'
    if not must and tired_legs:
        return days, f'Easy today after yesterday’s hard run; {moved}.'
    return days, f'Easy today; {moved}.'


def _replace_missed(days, notes, hard, ran, readiness, today, cfg) -> None:
    """Put a long or hard session whose day went by without it on a later day."""
    since = today
    if today in ran or readiness.level != READY:
        since = today + dt.timedelta(days=1)
    week = {d.date for d in days}
    spent = bool(hard & week)
    longest = max((run.km for day, run in ran.items() if day in week), default=0.0)
    for kind in (LONG, QUALITY):
        for i, day in enumerate(days):
            if day.kind != kind or day.date > today:
                continue
            if day.date == today and today not in ran:
                continue
            if kind == LONG:
                missed = longest < (day.km or 0.0) * cfg.race_down_week_share
            else:
                run = ran.get(day.date)
                missed = not spent and (run is None or run.easy_only)
            if not missed:
                continue
            to = _room(days, kind, hard, since, ran, cfg)
            if to is None:
                if day.date not in ran:
                    notes.append(
                        f'{_full_day(day)}’s {_name(day)} was missed. There is no '
                        'good day left for it this week, so let it go.'
                    )
                continue
            days[to] = _move(days[to], day)
            days[i] = _rest(day) if day.date not in ran else days[i]
            notes.append(
                f'{_full_day(day)}’s {_name(day)} has moved to '
                f'{_full_day(days[to])}, in place of the easy run.'
            )


def ran_on(detail: pd.DataFrame, day: dt.date) -> bool:
    """Whether any run on file started on ``day``."""
    return day in _ran(detail, [], day)


def next_day(weeks: list[WeekSchedule | None], detail, today: dt.date):
    """The next day with something to run, across this week and the ones after.

    Args:
        weeks: Schedules in order, this week's first.
        detail: The run detail frame; a day already run is behind you.
        today: The day being decided.

    Returns:
        The ``ScheduledDay``, or ``None`` when nothing is placed on days.
    """
    done = set(_ran(detail, [], today))
    for week in weeks:
        for day in week.days if week is not None else []:
            if day.date < today or day.date in done or day.kind in (REST, 'away'):
                continue
            return day
    return None
