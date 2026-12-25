"""The weeks ahead: this week as part of a race block, and the month after it.

``plan.py`` decides a week from recent training alone. With a race saved, that
is the wrong question: the week has a place in a block, and the block is what
should set its distance and its sessions. This module takes the block
``raceplan`` already lays out and turns its first week into the ``WeekPlan``
the Today screen leads with, then puts the following weeks on days too.

Recent training keeps its veto. A block says what this week *should* be; if the
load, the form or last week's jump say the body is behind, the week is eased
and the block picks up from there on the next rebuild.

With no race there is nothing to ramp towards, so the month repeats the week's
own target rather than inventing a progression.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, replace

import pandas as pd

from . import breaks as breaks_mod
from . import insights as insights_mod
from . import plan as plan_mod
from . import raceplan
from .athlete import AthleteProfile
from .breaks import Window
from .config import DEFAULTS, AnalysisConfig
from .insights import GOOD, NEUTRAL
from .plan import ScheduledDay, Session, WeekPlan, WeekSchedule

EASING_BACK = 'Ease back in'
_BACK_WORDS = (
    'Short, easy runs first; the hard running returns with your usual distance.'
)

RACE_KIND = 'race'
AWAY_KIND = 'away'


@dataclass(frozen=True)
class RaceTarget:
    """The race a week is being planned towards.

    Attributes:
        date: Race day.
        distance_m: Race distance in metres.
        label: How to print that distance, e.g. ``'half marathon'``.
        windows: Declared periods away.
    """

    date: dt.date
    distance_m: float
    label: str
    windows: tuple[Window, ...] = ()


@dataclass(frozen=True)
class OneWeek:
    """Run days chosen for a single week, leaving the usual ones alone.

    Attributes:
        run_days: The weekdays to run on, ``'Mon'`` … ``'Sun'``.
        long_run_day: The weekday for the long run, or ``None``.
    """

    run_days: tuple[str, ...]
    long_run_day: str | None = None


@dataclass(frozen=True)
class WeekAhead:
    """One week of the month ahead, placed on days.

    Attributes:
        week_start: Monday of the week.
        phase: The block phase, or ``None`` without a race.
        volume_km: The week's target, or ``None`` when there is none to set.
        recovery: Whether it is a planned recovery week.
        note: One sentence when the week is unusual, else ``None``.
        sessions: The week's menu.
        schedule: The menu on days; its ``days`` are empty when the run days
            are neither chosen nor readable from the history.
    """

    week_start: dt.date
    phase: str | None
    volume_km: float | None
    recovery: bool
    note: str | None
    sessions: list[Session]
    schedule: WeekSchedule


def _to_go(weeks: int) -> str:
    if weeks == 0:
        return 'race week'
    return f'{weeks} week{"" if weeks == 1 else "s"} to go'


def _phase_words(
    week: raceplan.BlockWeek, race: RaceTarget, today: dt.date
) -> tuple[str, str, str, str]:
    """``(stance, tier, headline, summary)`` for a week the block decides."""
    to_go = _to_go(week.weeks_to_race)
    if week.weeks_to_race == 0:
        days = (race.date - today).days
        when = 'today' if days == 0 else 'tomorrow' if days == 1 else f'in {days} days'
        return (
            plan_mod.HOLD,
            GOOD,
            'Race week',
            f'Your {race.label} is {when}. The training is done: keep runs '
            'short and relaxed.',
        )
    if week.returning:
        return (plan_mod.HOLD, NEUTRAL, EASING_BACK, f'{to_go}. {_BACK_WORDS}')
    if week.inactive:
        return (
            plan_mod.HOLD,
            NEUTRAL,
            'Time away this week',
            f'{to_go}. The plan already counts this break, so do not cram the '
            'missed runs in.',
        )
    if week.recovery:
        return (
            plan_mod.HOLD,
            NEUTRAL,
            'Recovery week',
            f'{to_go}. This week is lighter on purpose, so the next ones can go up.',
        )
    stance, tier, headline, why = {
        'base': (
            plan_mod.BUILD,
            GOOD,
            'Build your base',
            'Mostly easy running now, with a little more distance as weeks pass.',
        ),
        'build': (
            plan_mod.BUILD,
            GOOD,
            'Build towards race day',
            'The hard running steps up while the distance keeps growing.',
        ),
        'peak': (
            plan_mod.BUILD,
            GOOD,
            'Peak training',
            'These are the biggest weeks of the block, closest to what the race asks.',
        ),
        'taper': (
            plan_mod.HOLD,
            GOOD,
            'Taper for your race',
            'Run less but keep a little speed, so you arrive fresh.',
        ),
    }[week.phase]
    return stance, tier, headline, f'{to_go}. {why}'


def _through_this_week(weekly: pd.DataFrame, today: dt.date) -> pd.DataFrame:
    """The weekly summary with a row for this week even before its first run.

    ``plan`` reads every row but the last as complete. Until the week's first
    run the last row *is* last week, so a jump last week would go unseen on
    exactly the day the block ramps from it.
    """
    monday = pd.Timestamp(today - dt.timedelta(days=today.weekday()))
    if weekly.empty or pd.Timestamp(weekly['week_start'].iloc[-1]) >= monday:
        return weekly
    row = {'week_start': monday, 'runs': 0, 'distance_km': 0.0}
    return pd.DataFrame([*weekly.to_dict('records'), row])


def race_week_plan(
    base: WeekPlan,
    week: raceplan.BlockWeek,
    race: RaceTarget,
    detail: pd.DataFrame,
    training_load: dict[str, pd.DataFrame],
    profile: AthleteProfile,
    reads: list,
    today: dt.date,
    cfg: AnalysisConfig = DEFAULTS,
    recovery=None,
) -> WeekPlan:
    """This week, decided by its place in the block.

    Args:
        base: The week :func:`plan.build_week_plan` would give without a race;
            its recurring fixes carry over.
        week: The block's current week, from :func:`raceplan.block_weeks`.
        race: The race.
        detail: Per-run detail frame.
        training_load: The load frames, for the check that can ease the week.
        profile: Supplies the pace zones.
        reads: Per-run readings, for the next-run choice.
        today: The day the week is planned on.
        cfg: Analysis configuration.
        recovery: The recovery reading the week began on. Both heart signals
            out of range ease the week; one holds it at the recent high.

    Returns:
        A ``WeekPlan`` with the block's distance, split and sessions, or an
        eased version of them when recent training says to back off.
    """
    weekly = _through_this_week(insights_mod.weekly_summary(detail), today)
    strain, reasons, strain_why = plan_mod._stance(
        weekly, training_load or {}, cfg, ramping=True, recovery=recovery
    )
    stance, tier, headline, summary = _phase_words(week, race, today)
    volume, sessions = week.volume_km, week.sessions
    easy_share = week.easy_km / volume if volume > 0 else cfg.easy_share_target
    place = f'{week.phase} phase, {_to_go(week.weeks_to_race)}'
    volume_line = f'About {volume:.0f} km: {place}.'

    # A week that is already light needs no easing on top.
    light = week.recovery or week.inactive or week.returning or week.phase == 'taper'
    high = float(weekly['distance_km'].iloc[-5:-1].max()) if len(weekly) > 1 else None
    if strain == plan_mod.EASE and not light:
        eased, _ = plan_mod._volume_target(weekly, plan_mod.EASE, cfg)
        volume = min(volume, eased) if eased is not None else volume
        stance, tier = plan_mod.EASE, plan_mod._STANCE_TIER[plan_mod.EASE]
        headline, summary = 'Ease off this week', strain_why
        volume_line = (
            f'About {volume:.0f} km instead of the {week.volume_km:.0f} km the '
            f'block had here ({place}): recent training says to back off first.'
        )
        sessions = raceplan.sessions_for(
            week.phase,
            race.distance_m,
            volume,
            volume * (1.0 - easy_share),
            max(1, sum(s.count for s in week.sessions)),
            (profile.pace_zones or {}) if profile is not None else {},
            one_quality=True,
            cfg=cfg,
        )
    elif plan_mod.strained_signals(recovery) and not light and high and volume > high:
        volume = high
        stance, tier = plan_mod.HOLD, plan_mod._STANCE_TIER[plan_mod.HOLD]
        headline, summary = 'Hold this week', strain_why
        volume_line = (
            f'About {volume:.0f} km, your recent high, instead of the '
            f'{week.volume_km:.0f} km the block had here ({place}).'
        )
        sessions = raceplan.sessions_for(
            week.phase,
            race.distance_m,
            volume,
            volume * (1.0 - easy_share),
            max(1, sum(s.count for s in week.sessions)),
            (profile.pace_zones or {}) if profile is not None else {},
            cfg=cfg,
        )
    reasons = [
        f'Your {race.label} on {race.date.isoformat()} sets this week: {place}.',
        *([week.note] if week.note else []),
        *reasons,
    ]
    easy_km = volume * easy_share
    next_run, why, next_session = plan_mod._next_run(detail, reads, sessions, stance)
    return replace(
        base,
        stance=stance,
        tier=tier,
        headline=headline,
        summary=summary,
        reasons=reasons,
        volume_km=volume,
        volume_line=volume_line,
        easy_km=easy_km,
        quality_km=volume - easy_km,
        intensity_line=(
            f'Of that, roughly {easy_km:.0f} km easy and {volume - easy_km:.0f} km '
            f'quality: the {week.phase} phase runs {easy_share * 100:.0f}% easy.'
        ),
        next_run=next_run,
        next_run_reason=why,
        next_session=next_session,
        sessions=sessions,
    )


def _on_days(
    sessions: list[Session],
    detail: pd.DataFrame,
    monday: dt.date,
    race: RaceTarget | None,
    run_days: list[str] | None,
    long_run_day: str | None,
    cfg: AnalysisConfig,
    windows: tuple[Window, ...] = (),
) -> WeekSchedule:
    """Place one week's menu on days, around the race and any time away."""
    menu = _Menu(sessions)
    placed = plan_mod.week_schedule(menu, detail, monday, run_days, long_run_day, cfg)
    dates = [monday + dt.timedelta(days=i) for i in range(7)]
    # a gap read from the history is behind the athlete: those days were rest
    declared = [w for w in windows if not w.observed]
    away = {d for d in dates if breaks_mod.retained_on(d, declared) == 0.0}
    in_week = race is not None and race.date in dates
    blocked = set(away)
    if in_week:
        # nothing hard or long in the last days before the race, nothing after
        last = race.date - dt.timedelta(days=cfg.plan_min_hard_gap_days)
        blocked |= {d for d in dates if d > last}
    if not blocked:
        return placed

    usual = [plan_mod._weekday_index(d) for d in run_days or []]
    if not any(i is not None for i in usual):
        shares = raceplan.weekday_volume_shares(detail, cfg)
        known = plan_mod._history_weeks(detail) >= cfg.race_volume_window_weeks
        if not known and not in_week:
            return placed
        usual = [i for i in range(7) if shares[i] > 0] if known else []
    left = [
        plan_mod.WEEKDAYS[i] for i in usual if i is not None and dates[i] not in blocked
    ]
    if left:
        out = plan_mod.week_schedule(menu, detail, monday, left, long_run_day, cfg)
    else:
        out = WeekSchedule([], placed.source, [], None, [])
    days = out.days or [
        ScheduledDay(
            d, plan_mod.WEEKDAYS[i], plan_mod.REST, 'Rest', None, None, None, '', ''
        )
        for i, d in enumerate(dates)
    ]
    days = [_special_day(day, race, away) for day in days]
    return WeekSchedule(days, placed.source, out.run_days, out.long_day, out.notes)


@dataclass(frozen=True)
class _Menu:
    """Just enough of a ``WeekPlan`` for ``plan.week_schedule`` to place."""

    sessions: list[Session]


def _special_day(
    day: ScheduledDay, race: RaceTarget | None, away: set[dt.date]
) -> ScheduledDay:
    if race is not None and day.date == race.date:
        return replace(
            day,
            kind=RACE_KIND,
            session=f'Race: {race.label}',
            km=race.distance_m / 1000.0,
            pace=None,
            zone=None,
            detail='',
            note='Race day. Start slower than feels right.',
        )
    if day.date in away:
        return replace(
            day, kind=AWAY_KIND, session='Away', note='Away: no run planned.'
        )
    return day


def _broken_week(
    volume: float,
    monday: dt.date,
    detail: pd.DataFrame,
    profile: AthleteProfile,
    windows: tuple[Window, ...],
    run_days: list[str] | None,
    cfg: AnalysisConfig,
) -> tuple[float, list[Session], breaks_mod.WeekShape] | None:
    """An ordinary week cut to what time off leaves of it, without a race.

    ``None`` when no break or return touches the week.
    """
    shares = raceplan.weekday_volume_shares(detail, cfg)
    shape = breaks_mod.week_shape(monday, windows, shares, cfg)
    if not shape.returning and (shape.kept is None or shape.kept >= 1.0):
        return None
    km = volume * sum(
        w * (1.0 if s is None else s)
        for w, s in zip(shares, shape.day_shares, strict=True)
    )
    usual = (
        [plan_mod.WEEKDAYS.index(d) for d in run_days]
        if run_days
        else [i for i in range(7) if shares[i] > 0]
    )
    left = [
        i
        for i in usual
        if breaks_mod.retained_on(monday + dt.timedelta(days=i), windows) != 0.0
    ]
    quality = 0.0 if shape.returning else km * (1.0 - cfg.easy_share_target)
    sessions = raceplan.sessions_for(
        'base',
        0.0,
        km,
        quality,
        len(left),
        (profile.pace_zones or {}) if profile is not None else {},
        one_quality=True,
        cfg=cfg,
    )
    return km, sessions, shape


def break_week_plan(
    plan: WeekPlan | None,
    detail: pd.DataFrame,
    profile: AthleteProfile,
    windows: tuple[Window, ...],
    today: dt.date,
    run_days: list[str] | None = None,
    cfg: AnalysisConfig = DEFAULTS,
) -> tuple[WeekPlan | None, float | None]:
    """This week without a race, when a break or a return shapes it.

    Args:
        plan: The week recent training alone would give.
        detail: Per-run detail frame.
        profile: Supplies the pace zones.
        windows: Every break, declared or observed.
        today: The day the week is planned on.
        run_days: The user's chosen weekdays, or ``None`` for habit.
        cfg: Analysis configuration.

    Returns:
        ``(plan, normal_km)``: the week's plan, unchanged when no break bears
        on it, and the volume of an ordinary week for the weeks after it, or
        ``None`` when this week is the ordinary one.
    """
    if plan is None or plan.volume_km is None:
        return plan, None
    monday = breaks_mod.monday(today)
    before = breaks_mod.training_before(windows, today, cfg)
    base = plan.volume_km
    if before < today:
        # what was normal is what was run before the break, not inside it
        weeks = raceplan._complete_weeks(insights_mod.weekly_summary(detail), before)
        recent = pd.to_numeric(weeks['distance_km'].iloc[-4:], errors='coerce').dropna()
        base = float(recent.mean()) if len(recent) else base
    broken = _broken_week(base, monday, detail, profile, windows, run_days, cfg)
    if broken is None:
        # the first full week after a return goes back to that normal week
        if before < today and base > plan.volume_km:
            return _resized(plan, base, cfg, detail, profile, today), base
        return plan, base if before < today else None
    km, sessions, shape = broken
    easy = sum((s.km or 0.0) * s.count for s in sessions if s.zone == 'E')
    if shape.returning:
        headline, summary = EASING_BACK, _BACK_WORDS
        note = raceplan.RETURN_NOTE
        line = f'About {km:.0f} km, on the way back to your usual {base:.0f} km.'
    else:
        headline = 'Time away this week'
        summary = 'Run your other days as normal, and do not cram the missed runs in.'
        note = 'Part of this week is time off, so its distance is not made up.'
        line = f'About {km:.0f} km on the days you are here.'
    _, why, chosen = plan_mod._next_run(detail, [], sessions, plan_mod.EASE)
    return (
        replace(
            plan,
            stance=plan_mod.HOLD,
            tier=NEUTRAL,
            headline=headline,
            summary=summary,
            reasons=[note, *plan.reasons],
            volume_km=km,
            volume_line=line,
            easy_km=easy,
            quality_km=max(0.0, km - easy),
            intensity_line=(
                'All of it easy.' if shape.returning else plan.intensity_line
            ),
            next_run=f'{chosen.name} — {chosen.detail}' if chosen else 'Rest',
            next_run_reason=why,
            next_session=chosen,
            sessions=sessions,
        ),
        base,
    )


def _resized(plan, km, cfg, detail, profile, today) -> WeekPlan:
    """``plan`` holding at ``km``, with its menu sized to match."""
    quality = km * (1.0 - cfg.easy_share_target)
    sessions = plan_mod._session_menu(
        insights_mod.weekly_summary(detail),
        profile,
        plan_mod.HOLD,
        km,
        quality,
        cfg,
        detail,
        today,
    )
    return replace(
        plan,
        stance=plan_mod.HOLD,
        tier=NEUTRAL,
        headline='Back to normal',
        summary='Your return is done: this week goes back to your usual distance.',
        volume_km=km,
        volume_line=f'About {km:.0f} km, what you ran before the time off.',
        easy_km=km - quality,
        quality_km=quality,
        sessions=sessions,
    )


def weeks_ahead(
    plan: WeekPlan | None,
    detail: pd.DataFrame,
    profile: AthleteProfile,
    today: dt.date,
    race: RaceTarget | None = None,
    block: list[raceplan.BlockWeek] | None = None,
    run_days: list[str] | None = None,
    long_run_day: str | None = None,
    cfg: AnalysisConfig = DEFAULTS,
    this_week: OneWeek | None = None,
    windows: tuple[Window, ...] | None = None,
    normal_km: float | None = None,
) -> list[WeekAhead]:
    """This week and the ``cfg.plan_month_weeks`` after it, on days.

    Args:
        plan: This week's plan; week one is always exactly this.
        detail: Per-run detail frame, for the habitual run days.
        profile: Supplies the pace zones.
        today: Any day of the current week.
        race: The race, when one is saved.
        block: The block to it, from :func:`raceplan.block_weeks`. The weeks
            stop at race week: nothing is planned past it.
        run_days: The user's chosen weekdays, or ``None`` for habit.
        long_run_day: The user's chosen long-run day, or ``None``.
        cfg: Analysis configuration.
        this_week: Days chosen for this week alone. They place week one and
            nothing after it.
        windows: Every break to place around; the race's own when ``None``.
        normal_km: Without a race, the volume of an ordinary week when this
            one is not ordinary, from :func:`break_week_plan`.

    Returns:
        Up to five weeks, this one first. Empty when there is no plan.
    """
    if plan is None:
        return []
    monday = today - dt.timedelta(days=today.weekday())
    if windows is None:
        windows = race.windows if race is not None else ()

    def place(sessions: list[Session], start: dt.date) -> WeekSchedule:
        return _on_days(
            sessions, detail, start, race, run_days, long_run_day, cfg, windows
        )

    if this_week is None:
        now = place(plan.sessions, monday)
    else:
        now = replace(
            _on_days(
                plan.sessions,
                detail,
                monday,
                race,
                list(this_week.run_days),
                this_week.long_run_day,
                cfg,
                windows,
            ),
            source=plan_mod.THIS_WEEK,
        )
    first = block[0] if block else None
    out = [
        WeekAhead(
            monday,
            first.phase if first else None,
            plan.volume_km,
            first.recovery if first else False,
            first.note if first else None,
            plan.sessions,
            now,
        )
    ]
    if block:
        out += [
            WeekAhead(
                week.week_start,
                week.phase,
                week.volume_km,
                week.recovery,
                week.note,
                week.sessions,
                place(week.sessions, week.week_start),
            )
            for week in block[1 : cfg.plan_month_weeks + 1]
        ]
        return out

    volume = plan.volume_km
    quality = plan.quality_km
    sessions = plan.sessions
    if plan.stance == plan_mod.EASE:
        # an eased week is a one-off: the weeks after it go back to normal
        weekly = insights_mod.weekly_summary(detail)
        recent = plan_mod._complete_weeks(weekly)['distance_km'].iloc[-4:]
        volume = float(pd.to_numeric(recent, errors='coerce').mean())
        quality = volume * (1.0 - cfg.easy_share_target)
        sessions = plan_mod._session_menu(
            weekly, profile, plan_mod.HOLD, volume, quality, cfg
        )
    if normal_km is not None and normal_km != volume:
        volume = normal_km
        sessions = plan_mod._session_menu(
            insights_mod.weekly_summary(detail),
            profile,
            plan_mod.HOLD,
            volume,
            volume * (1.0 - cfg.easy_share_target),
            cfg,
        )
    for i in range(1, cfg.plan_month_weeks + 1):
        start = monday + dt.timedelta(days=7 * i)
        km, menu, note = volume, sessions, None
        broken = (
            _broken_week(volume, start, detail, profile, windows, run_days, cfg)
            if volume and windows
            else None
        )
        if broken is not None:
            km, menu, shape = broken
            note = raceplan.RETURN_NOTE if shape.returning else None
        out.append(WeekAhead(start, None, km, False, note, menu, place(menu, start)))
    return out
