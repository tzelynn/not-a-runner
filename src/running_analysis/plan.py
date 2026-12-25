"""What to run next: the week's stance, volume, intensity split and sessions.

The rest of the analysis answers "what happened". This module answers the
question the athlete opens the report with — what to run over the coming days —
by collapsing numbers the pipeline has already produced into one decision: hold,
build or ease off; how many kilometres that means; how much of it should be
easy; and which session to run next.

Nothing here is a new measurement. Every threshold is an ``AnalysisConfig``
field the report already uses elsewhere, and anything the data cannot support is
omitted rather than guessed: with no weekly history there is no volume target,
with no pace zones the sessions print without paces, and a stance the numbers
cannot decide degrades to ``hold``.
"""

from __future__ import annotations

import datetime as dt
import itertools
import math
from dataclasses import dataclass

import pandas as pd

from . import formatting as fmt
from . import insights as insights_mod
from . import readouts as readouts_mod
from .athlete import AthleteProfile
from .config import DEFAULTS, AnalysisConfig
from .insights import GOOD, NEUTRAL, WARNING
from .recovery import HRV, RESTING_HR, Recovery

BUILD = 'build'
HOLD = 'hold'
EASE = 'ease'

_STANCE_TIER = {BUILD: GOOD, HOLD: NEUTRAL, EASE: WARNING}


@dataclass(frozen=True)
class Session:
    """One kind of session in the coming week.

    Attributes:
        name: What to call it, e.g. ``'Threshold session'``.
        count: How many of these the week asks for.
        detail: The prescription — distance and target pace where both are
            known, distance alone where the pace zones could not be built.
        note: One sentence on what the session is for.
        zone: The Daniels pace zone it is run at (``E``/``T``/``I``), or
            ``None`` when no zone applies.
        km: Distance of one such session, or ``None`` when it is not sized
            (no weekly history, or a session prescribed as repetitions).
        pace: The ``(fast, slow)`` pace band in sec/km, or ``None`` when the
            pace zones could not be built.
    """

    name: str
    count: int
    detail: str
    note: str
    zone: str | None
    km: float | None = None
    pace: tuple[float, float] | None = None


@dataclass(frozen=True)
class WeekPlan:
    """The coming week, as a decision rather than a set of measurements.

    Attributes:
        stance: ``build`` / ``hold`` / ``ease``.
        tier: ``good`` / ``neutral`` / ``warning``, matching the insight tiers
            so the report colours the stance the same way.
        headline: The stance in the imperative, e.g. ``'Hold this week'``.
        summary: The plan's primary text: why this stance, in one plain
            sentence the dashboard shows under the headline.
        reasons: The drivers behind the stance, one sentence each, with the
            numbers that produced them. Shown in Details.
        volume_km: Target distance for the week, or ``None`` when there is no
            weekly history to set one from.
        volume_line: The volume target in words, including where it came from.
        easy_km: Of that target, how much should be easy.
        quality_km: Of that target, how much should be quality.
        intensity_line: The split in words, against what the athlete is
            currently running.
        next_run: The single next session, e.g. ``'Easy run, about 8 km'``.
        next_run_reason: Why that one comes next.
        next_session: The ``Session`` that ``next_run`` names, or ``None``
            when the week has no session menu.
        sessions: The week's session menu.
        fixes: Recurring changes the recent runs asked for, most frequent first.
    """

    stance: str
    tier: str
    headline: str
    summary: str
    reasons: list[str]
    volume_km: float | None
    volume_line: str
    easy_km: float | None
    quality_km: float | None
    intensity_line: str
    next_run: str
    next_run_reason: str
    sessions: list[Session]
    fixes: list[readouts_mod.AdviceItem]
    next_session: Session | None = None


def _num(value) -> float | None:
    """Coerce a value to a finite float, mapping NaN and blanks to ``None``."""
    if value is None:
        return None
    try:
        out = float(value)
    except TypeError, ValueError:
        return None
    return out if math.isfinite(out) else None


def _complete_weeks(weekly: pd.DataFrame) -> pd.DataFrame:
    """Drop the trailing week, which is usually still in progress."""
    if weekly is None or weekly.empty:
        return pd.DataFrame()
    return weekly.iloc[:-1] if len(weekly) > 1 else weekly


def _latest_acwr(training_load: dict[str, pd.DataFrame]) -> float | None:
    """The most recent acute:chronic ratio, or ``None`` when it was not fitted."""
    acwr = (training_load or {}).get('acwr')
    if acwr is None or acwr.empty or 'acwr' not in acwr:
        return None
    values = pd.to_numeric(acwr['acwr'], errors='coerce').dropna()
    return float(values.iloc[-1]) if len(values) else None


def _recent_window(detail: pd.DataFrame, cfg: AnalysisConfig) -> pd.DataFrame:
    """The last ``cfg.plan_window_days`` of runs, by the frame's own clock."""
    times = pd.to_datetime(detail['start_time_local'], errors='coerce')
    end = times.dropna().max() if len(times.dropna()) else None
    if end is None:
        return detail
    start = end - pd.Timedelta(cfg.plan_window_days, unit='D')
    return detail[(times > start) & (times <= end)]


def _pace(zone: tuple[float, float] | None) -> str:
    """A pace zone as ``m:ss–m:ss/km``, or an empty string when unknown."""
    return f' at {fmt.fmt_pace_range(zone[0], zone[1])}' if zone else ''


def _stance(
    weekly: pd.DataFrame,
    training_load: dict[str, pd.DataFrame],
    cfg: AnalysisConfig,
    *,
    ramping: bool = False,
    recovery: Recovery | None = None,
) -> tuple[str, list[str], str]:
    """Decide whether the coming week should build, hold or ease off.

    Args:
        weekly: The ISO-week summary from ``insights.weekly_summary``.
        training_load: The ``acwr`` / ``fitness_fatigue`` frames.
        cfg: Analysis configuration.
        ramping: Whether a race block is raising the volume on purpose. Last
            week is then judged against the highest of the four before it, at
            ``cfg.race_ramp_ease_pct``: a planned ramp always sits well above
            the four-week mean and would otherwise flag itself.
        recovery: The recovery reading the week began on. Both heart signals
            out of range ease the week; one of them stops it from building.

    Returns:
        ``(stance, reasons, summary)`` — the stance, one sentence per driver
        that contributed to it in the order they were read, and the plain
        sentence for the driver that decided it.
    """
    reasons: list[str] = []
    ease = build = steady = False
    plain: dict[str, str] = {}

    flagged = strained_signals(recovery)
    if flagged:
        ease = len(flagged) == 2
        steady = True
        what = ' and '.join(
            {
                RESTING_HR: 'resting heart rate above',
                HRV: 'heart-rate variability below',
            }[key]
            for key in flagged
        )
        plain[EASE if ease else HOLD] = (
            f'You began the week with your {what} your normal range.'
        )
        reasons.append(
            f'The week began with your seven-day {what} your own normal range — '
            + (
                'two signals agreeing, so the load comes down.'
                if ease
                else 'a reason not to add load yet.'
            )
        )

    acwr = _latest_acwr(training_load)
    if acwr is not None:
        if acwr > cfg.acwr_sweet_high:
            # not a reason to ease on its own: in the largest cohort of runners
            # a high ratio did not go with more injuries (Frandsen 2025)
            steady = True
            plain.setdefault(
                HOLD, f'Your training load is climbing fast — {acwr:.1f}× your usual.'
            )
            reasons.append(
                f'Acute:chronic load is {acwr:.2f}, above the '
                f'{cfg.acwr_sweet_high:.1f} top of the sweet spot — the last '
                'week has outrun the last month. The ratio is a weak guide to '
                'injury, so it stops the week growing and no more.'
            )
        elif acwr < cfg.acwr_sweet_low:
            build = True
            plain.setdefault(
                BUILD,
                'Your training load is below your usual, so there is room to add.',
            )
            reasons.append(
                f'Acute:chronic load is {acwr:.2f}, below the '
                f'{cfg.acwr_sweet_low:.1f} floor of the sweet spot — there is '
                'room to add.'
            )
        else:
            plain.setdefault(HOLD, 'Your training load is in a safe range.')
            reasons.append(
                f'Acute:chronic load is {acwr:.2f}, inside the '
                f'{cfg.acwr_sweet_low:.1f}–{cfg.acwr_sweet_high:.1f} sweet spot.'
            )

    complete = _complete_weeks(weekly)
    if len(complete) >= 2:
        latest = float(complete['distance_km'].iloc[-1])
        baseline = pd.to_numeric(
            complete['distance_km'].iloc[-5:-1], errors='coerce'
        ).dropna()
        usual = float(baseline.max() if ramping else baseline.mean())
        against = 'four-week high' if ramping else 'four-week average'
        limit = cfg.race_ramp_ease_pct if ramping else cfg.weekly_ramp_warn_pct
        if len(baseline) and usual > 0:
            ramp = (latest - usual) / usual * 100.0
            if ramp > limit:
                ease = True
                plain.setdefault(
                    EASE,
                    f'Last week jumped {ramp:.0f}% on your usual; let it settle '
                    'before adding more.',
                )
                reasons.append(
                    f'Last week was {latest:.1f} km, {ramp:+.0f}% on the '
                    f'{against} of {usual:.1f} km — past '
                    f'the {limit:.0f}% guideline.'
                )
            elif ramp < -cfg.weekly_ramp_warn_pct:
                plain.setdefault(
                    HOLD, 'Last week was lighter than usual; get back to normal first.'
                )
                reasons.append(
                    f'Last week was {latest:.1f} km, {ramp:+.0f}% on the '
                    f'{against} — '
                    + (
                        'a light week, so the block picks up from the average.'
                        if ramping
                        else 'the week to return to the baseline, not to exceed it.'
                    )
                )
            else:
                plain.setdefault(HOLD, 'Your weekly distance is growing steadily.')
                reasons.append(
                    f'Last week was {latest:.1f} km, {ramp:+.0f}% on the '
                    f'{against} — a steady progression.'
                )

    ff = (training_load or {}).get('fitness_fatigue')
    if ff is not None and not ff.empty and 'performance' in ff:
        form = _num(ff['performance'].iloc[-1])
        if form is not None and form < 0:
            ease = True
            plain.setdefault(
                EASE,
                'Fatigue is currently ahead of fitness, so ease off and absorb it.',
            )
            reasons.append(
                f'Banister form is {form:,.0f} — fatigue is currently ahead of '
                'fitness (descriptive, read the direction rather than the digits).'
            )

    fallback = 'Not enough history to call it, so hold steady.'
    if ease:
        return EASE, reasons, plain.get(EASE, fallback)
    if build and not steady:
        return BUILD, reasons, plain.get(BUILD, fallback)
    return HOLD, reasons, plain.get(HOLD, fallback)


def strained_signals(recovery: Recovery | None) -> list[str]:
    """Which heart signals are on the strained side of their line."""
    if recovery is None:
        return []
    return [
        s.key for s in recovery.signals if s.key in (RESTING_HR, HRV) and s.ok is False
    ]


def _volume_target(
    weekly: pd.DataFrame, stance: str, cfg: AnalysisConfig
) -> tuple[float | None, str]:
    """Set the week's distance target from the recent weeks and the stance."""
    complete = _complete_weeks(weekly)
    if complete.empty:
        return None, (
            'No complete training week to set a target from yet — log a full '
            'week and the target appears here.'
        )
    latest = _num(complete['distance_km'].iloc[-1])
    recent = pd.to_numeric(complete['distance_km'].iloc[-4:], errors='coerce').dropna()
    average = float(recent.mean()) if len(recent) else latest
    if latest is None:
        return None, 'The last complete week carried no distance to build on.'
    if stance == EASE:
        target = min(latest, average)
        line = (
            f'Bring the week back to about {target:.0f} km — the lower of last '
            f'week ({latest:.1f} km) and the four-week average ({average:.1f} km). '
            'The cost of a ramp lands two to three weeks later, not this week.'
        )
    elif stance == BUILD:
        target = latest * (1.0 + cfg.weekly_ramp_warn_pct / 100.0)
        line = (
            f'About {target:.0f} km — last week plus '
            f'{cfg.weekly_ramp_warn_pct:.0f}%, the most a week should grow by.'
        )
    else:
        target = latest
        line = (
            f'About {target:.0f} km — repeat last week rather than adding to it. '
            'Consistency at this volume is what the next step up is built on.'
        )
    return target, line


def _intensity_target(
    detail: pd.DataFrame, target_km: float | None, cfg: AnalysisConfig
) -> tuple[float | None, float | None, str]:
    """Split the volume target into easy and quality, against current practice."""
    easy_km = target_km * cfg.easy_share_target if target_km is not None else None
    quality_km = target_km - easy_km if target_km is not None else None
    shares = insights_mod.intensity_shares(_recent_window(detail, cfg))
    target_pct = cfg.easy_share_target * 100.0
    if target_km is None:
        line = (
            f'Aim for {target_pct:.0f}% of run time easy — the split the '
            'polarised-training model is built on.'
        )
    else:
        line = (
            f'Of that, roughly {easy_km:.0f} km easy and {quality_km:.0f} km '
            f'quality — the {target_pct:.0f}/{100 - target_pct:.0f} split.'
        )
    if shares:
        easy_now = shares['easy'] * 100.0
        moderate_now = shares['moderate'] * 100.0
        line += (
            f' Over the last {cfg.plan_window_days:.0f} days you ran '
            f'{easy_now:.0f}% of your time easy'
        )
        if moderate_now >= cfg.grey_zone_share_warn * 100.0:
            line += (
                f' and {moderate_now:.0f}% in the moderate grey zone, which is '
                'the single biggest thing to change.'
            )
        elif easy_now < target_pct:
            line += ', so the easy days are where the gap is.'
        else:
            line += ', which is already there.'
    return easy_km, quality_km, line


def _session_menu(
    weekly: pd.DataFrame,
    profile: AthleteProfile,
    stance: str,
    target_km: float | None,
    quality_km: float | None,
    cfg: AnalysisConfig,
    detail: pd.DataFrame | None = None,
    today: dt.date | None = None,
) -> list[Session]:
    """Shape the week into sessions, sized from the athlete's own run frequency."""
    zones = (profile.pace_zones or {}) if profile is not None else {}
    complete = _complete_weeks(weekly)
    runs = pd.to_numeric(complete['runs'].iloc[-4:], errors='coerce').dropna()
    per_week = int(round(float(runs.median()))) if len(runs) else 0
    if per_week < 2:
        return []
    wanted = (
        cfg.plan_quality_when_easing if stance == EASE else cfg.plan_quality_per_week
    )
    # a week keeps its long run and at least one easy day before it buys a
    # second quality session
    n_quality = max(0, min(wanted, per_week - 2))
    n_easy = per_week - 1 - n_quality

    per_quality = (
        quality_km / n_quality if quality_km is not None and n_quality else None
    )
    # the easy pool is everything that is not quality, and the long run is the
    # longest run in it: its share of the week, but never less than an even
    # split, or the "long" run comes out shorter than the easy ones
    pool = target_km - (quality_km or 0.0) if target_km is not None else None
    long_km = per_easy = None
    if pool is not None and pool > 0:
        long_km = max(target_km * cfg.plan_long_run_share, pool / (n_easy + 1))
        per_easy = (pool - long_km) / n_easy if n_easy > 0 else None

    sessions: list[Session] = []
    from .raceplan import LongestRun, interval_detail, threshold_detail

    if long_km is not None and detail is not None and today is not None:
        furthest = LongestRun(detail, cfg).limit(today - dt.timedelta(today.weekday()))
        long_km = max(pool / (n_easy + 1), min(long_km, furthest or long_km))
        per_easy = (pool - long_km) / n_easy if n_easy > 0 else None
    if n_quality:
        sized = per_quality is not None
        sessions.append(
            Session(
                'Threshold session',
                1,
                threshold_detail(per_quality, target_km, zones.get('T'), cfg)
                if sized
                else f'a defined block{_pace(zones.get("T"))}, inside an easy '
                'warm-up and cool-down',
                'The one session that should feel controlled-hard: comfortably '
                'uncomfortable, held, not raced.',
                'T',
                per_quality,
                zones.get('T'),
            )
        )
    if n_quality >= 2:
        sessions.append(
            Session(
                'Interval session',
                1,
                interval_detail(per_quality, target_km, zones.get('I'), cfg)
                if sized
                else f'repetitions{_pace(zones.get("I"))} with equal-time easy '
                'recoveries',
                "The week's top end, run as short repeats rather than as one "
                'long hard effort.',
                'I',
                per_quality,
                zones.get('I'),
            )
        )
    long_detail = (
        f'about {long_km:.0f} km' if long_km is not None else 'your longest run'
    )
    sessions.append(
        Session(
            'Long easy run',
            1,
            f'{long_detail}{_pace(zones.get("E"))}',
            'The aerobic anchor of the week — run it slow enough that the last '
            'kilometre costs the same heart rate as the first.',
            'E',
            long_km,
            zones.get('E'),
        )
    )
    if n_easy > 0:
        each = ' each' if n_easy > 1 else ''
        easy_detail = (
            f'about {per_easy:.0f} km{each}' if per_easy is not None else 'easy'
        )
        sessions.append(
            Session(
                'Easy run',
                n_easy,
                f'{easy_detail}{_pace(zones.get("E"))}',
                'These carry the volume. If they cost anything, they were run '
                'too fast.',
                'E',
                per_easy,
                zones.get('E'),
            )
        )
    return sessions


def _next_run(
    detail: pd.DataFrame,
    reads: list[readouts_mod.RunReadout],
    sessions: list[Session],
    stance: str,
) -> tuple[str, str, Session | None]:
    """Name the single next session and say why it comes first."""
    easy = next((s for s in sessions if s.name == 'Easy run'), None) or next(
        (s for s in sessions if s.zone == 'E'), None
    )
    quality = next((s for s in sessions if s.zone in ('T', 'I')), None)

    def _as_text(session: Session | None, fallback: str) -> str:
        return f'{session.name} — {session.detail}' if session else fallback

    last = reads[-1] if reads else None
    gap_days = None
    if detail is not None and not detail.empty:
        times = pd.to_datetime(detail['start_time_local'], errors='coerce').dropna()
        if len(times):
            gap_days = int(
                (pd.Timestamp.now().normalize() - times.max().normalize()).days
            )

    if last is not None and last.session in (
        readouts_mod.HARD,
        readouts_mod.STEADY,
        readouts_mod.LONG_EASY,
    ):
        chosen = easy
        reason = (
            f'Your last run was a {last.session.lower()} session. The easy day '
            'after it is what makes the next quality session repeatable.'
        )
    elif stance == EASE:
        chosen = easy
        reason = (
            'While the load comes back down, every run is an easy run — the '
            'quality day is worth more once it is fresh.'
        )
    else:
        chosen = quality or easy
        reason = (
            "Your last run was easy, so the legs are ready for the week's one "
            'genuinely hard session.'
        )
    if gap_days is not None and gap_days >= 1:
        reason += f' Last run was {gap_days} day{"s" if gap_days != 1 else ""} ago.'
    return _as_text(chosen, 'An easy run'), reason, chosen


def build_week_plan(
    detail: pd.DataFrame,
    training_load: dict[str, pd.DataFrame],
    profile: AthleteProfile,
    reads: list[readouts_mod.RunReadout] | None = None,
    cfg: AnalysisConfig = DEFAULTS,
    recovery: Recovery | None = None,
    today: dt.date | None = None,
) -> WeekPlan | None:
    """Turn the analysis into a plan for the coming week.

    Args:
        detail: Per-run detail frame from ``runs.run_detail_table``.
        training_load: The ``daily_load`` / ``acwr`` / ``fitness_fatigue``
            frames; the plan reads the ratio and the form from them when they
            were fitted and works without them when they were not.
        profile: Athlete profile; supplies the pace zones the sessions are
            prescribed in.
        reads: Per-run readings from ``readouts.run_readouts``, for the next-run
            choice and the recurring fixes.
        cfg: Analysis configuration.
        recovery: The recovery reading the week began on, so the week's target
            holds still while each day is adjusted on its own.
        today: The day the week is planned on; without it the long run is not
            held to the longest of the last month.

    Returns:
        The plan, or ``None`` when there are no runs to build one from.
    """
    if detail is None or detail.empty:
        return None
    reads = reads or []
    weekly = insights_mod.weekly_summary(detail)
    stance, reasons, summary = _stance(
        weekly, training_load or {}, cfg, recovery=recovery
    )
    target_km, volume_line = _volume_target(weekly, stance, cfg)
    easy_km, quality_km, intensity_line = _intensity_target(detail, target_km, cfg)
    sessions = _session_menu(
        weekly, profile, stance, target_km, quality_km, cfg, detail, today
    )
    next_run, next_reason, next_session = _next_run(detail, reads, sessions, stance)
    headline = {
        BUILD: 'Build on this week',
        HOLD: 'Hold this week',
        EASE: 'Ease off this week',
    }[stance]
    window = reads[-cfg.report_recent_runs :] if reads else []
    return WeekPlan(
        stance=stance,
        tier=_STANCE_TIER[stance],
        headline=headline,
        summary=summary,
        reasons=reasons,
        volume_km=target_km,
        volume_line=volume_line,
        easy_km=easy_km,
        quality_km=quality_km,
        intensity_line=intensity_line,
        next_run=next_run,
        next_run_reason=next_reason,
        sessions=sessions,
        fixes=readouts_mod.advice_summary(window),
        next_session=next_session,
    )


# --- the week on days --------------------------------------------------------

WEEKDAYS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')

HABIT = 'habit'
CHOSEN = 'chosen'
THIS_WEEK = 'this_week'

LONG = 'long'
QUALITY = 'quality'
EASY_KIND = 'easy'
REST = 'rest'


@dataclass(frozen=True)
class ScheduledDay:
    """One day of the coming week, with the session placed on it.

    Attributes:
        date: The calendar day.
        weekday: ``Mon`` … ``Sun``.
        kind: ``long`` / ``quality`` / ``easy`` / ``rest``.
        session: The session's name, e.g. ``'Threshold session'``, or
            ``'Rest'``.
        km: Planned distance, or ``None`` when the session is not sized.
        pace: ``(fast, slow)`` pace band in sec/km, or ``None``.
        zone: The Daniels zone it is run at, or ``None`` on a rest day.
        detail: The full prescription, as the session menu words it.
        note: What the session is for.
    """

    date: dt.date
    weekday: str
    kind: str
    session: str
    km: float | None
    pace: tuple[float, float] | None
    zone: str | None
    detail: str
    note: str


@dataclass(frozen=True)
class WeekSchedule:
    """The week's session menu placed on days.

    Attributes:
        days: Seven ``ScheduledDay`` entries, Monday first, or empty when the
            history cannot say which days to use and the user has not chosen.
        source: ``habit`` (read from the athlete's own run days), ``chosen``
            (the user picked them) or ``this_week`` (picked for one week only).
        run_days: The weekdays used, ``Mon`` … ``Sun``.
        long_day: The weekday the long run went on, or ``None``.
        notes: One sentence per compromise made — sessions merged because
            there were fewer days than sessions, or hard days that could not be
            kept apart — so nothing is dropped or moved silently.
    """

    days: list[ScheduledDay]
    source: str
    run_days: list[str]
    long_day: str | None
    notes: list[str]


def _weekday_index(name: str) -> int | None:
    """``'Tue'`` / ``'tuesday'`` → 1, or ``None`` when unrecognised."""
    key = (name or '').strip()[:3].title()
    return WEEKDAYS.index(key) if key in WEEKDAYS else None


def _history_weeks(detail: pd.DataFrame) -> float:
    """How many weeks the run history spans."""
    if detail is None or detail.empty:
        return 0.0
    times = pd.to_datetime(detail['start_time_local'], errors='coerce').dropna()
    if times.empty:
        return 0.0
    return (times.max() - times.min()).days / 7.0


def _gap(a: int, b: int) -> int:
    """Days between two weekdays in a repeating week."""
    diff = abs(a - b) % 7
    return min(diff, 7 - diff)


def _slots(plan: WeekPlan) -> list[tuple[str, Session]]:
    """The menu as one ``(kind, session)`` slot per run, hardest first."""
    out: list[tuple[str, Session]] = []
    for session in plan.sessions:
        if session.zone in ('T', 'I', 'M', 'R'):
            kind = QUALITY
        elif session.name.startswith('Long'):
            kind = LONG
        else:
            kind = EASY_KIND
        out.extend((kind, session) for _ in range(max(1, session.count)))
    order = {LONG: 0, QUALITY: 1, EASY_KIND: 2}
    return sorted(out, key=lambda slot: order[slot[0]])


def _days(n: int) -> str:
    return f'{n} day{"" if n == 1 else "s"}'


def _merge_easy(
    slots: list[tuple[str, Session]], days: int, notes: list[str]
) -> list[tuple[str, Session]]:
    """Fit the slots onto ``days`` by combining easy runs, then saying so."""
    wanted = len(slots)
    if wanted <= days:
        return slots
    easy = [slot for slot in slots if slot[0] == EASY_KIND]
    hard = [slot for slot in slots if slot[0] != EASY_KIND]
    room = max(0, days - len(hard))
    if easy and room == 0:
        notes.append(
            f'{wanted} sessions on {_days(days)}: the easy runs are left out, '
            'so add a day if you can.'
        )
        easy = []
    elif len(easy) > room:
        merged = len(easy) - room + 1
        base = easy[0][1]
        total = sum(s.km for _, s in easy[:merged] if s.km is not None)
        km = total if all(s.km is not None for _, s in easy[:merged]) else None
        combined = Session(
            base.name,
            1,
            f'about {km:.0f} km{_pace(base.pace)}' if km else base.detail,
            base.note,
            base.zone,
            km,
            base.pace,
        )
        easy = [(EASY_KIND, combined), *easy[merged:]]
        notes.append(
            f'{wanted} sessions on {_days(days)}: {merged} easy runs are combined '
            'into one.'
        )
    if len(hard) > days:
        dropped = len(hard) - days
        notes.append(
            f'{wanted} sessions on {_days(days)}: {dropped} hard session'
            f'{"s are" if dropped > 1 else " is"} left out this week.'
        )
        hard = hard[:days]
    return hard + easy


def week_schedule(
    plan: WeekPlan | None,
    detail: pd.DataFrame,
    today: dt.date,
    run_days: list[str] | None = None,
    long_run_day: str | None = None,
    cfg: AnalysisConfig = DEFAULTS,
) -> WeekSchedule:
    """Place the week's session menu on the days of the current week.

    The long run goes on the chosen long-run day, else on the day carrying
    the most of the athlete's habitual volume. Each quality session goes on
    the remaining day furthest from every other hard day, never closer than
    ``cfg.plan_min_hard_gap_days`` when the days allow it; easy runs fill what
    is left. Easy distance is shared out by the athlete's own weekday habit
    where there is one, evenly otherwise.

    Args:
        plan: The week's plan from :func:`build_week_plan`.
        detail: Per-run detail frame; supplies the habitual run days.
        today: Any day in the week to schedule; the week runs Monday to
            Sunday around it.
        run_days: The user's chosen weekdays (``'Tue'`` …), or ``None`` to use
            habit. A user choice always wins.
        long_run_day: The user's chosen long-run weekday, or ``None``.
        cfg: Analysis configuration.

    Returns:
        The schedule. Its ``days`` are empty — and the dashboard shows the
        menu without days — when there is no menu, or when nothing was chosen
        and the history is shorter than ``cfg.race_volume_window_weeks``.
    """
    from .raceplan import weekday_volume_shares

    chosen = [i for i in (_weekday_index(d) for d in run_days or []) if i is not None]
    chosen = sorted(set(chosen))
    source = CHOSEN if chosen else HABIT
    empty = WeekSchedule([], source, [], None, [])
    if plan is None or not plan.sessions:
        return empty
    have_habit = _history_weeks(detail) >= cfg.race_volume_window_weeks
    shares = weekday_volume_shares(detail, cfg) if have_habit else [1 / 7] * 7
    notes: list[str] = []

    slots = _slots(plan)
    if chosen:
        candidates = list(chosen)
    else:
        if not have_habit:
            return empty
        # every day the athlete habitually runs is a candidate; the hard days
        # are placed first and the easy runs then take the biggest of the rest
        candidates = [i for i in range(7) if shares[i] > 0]
        if not candidates:
            return empty
    slots = _merge_easy(slots, len(candidates), notes)

    placed: dict[int, tuple[str, Session]] = {}
    free = list(candidates)
    long_slot = next((slot for slot in slots if slot[0] == LONG), None)
    long_idx = _weekday_index(long_run_day) if long_run_day else None
    if long_slot is not None:
        if long_idx is None or long_idx not in free:
            long_idx = max(free, key=lambda i: (shares[i], i))
        placed[long_idx] = long_slot
        free.remove(long_idx)

    quality = [s for s in slots if s[0] == QUALITY][: len(free)]
    if quality:
        wanted = cfg.plan_min_hard_gap_days

        def spread(combo: tuple[int, ...]) -> int:
            hard = [*placed, *combo]
            return min(
                (_gap(a, b) for i, a in enumerate(hard) for b in hard[i + 1 :]),
                default=7,
            )

        best = max(
            itertools.combinations(sorted(free), len(quality)),
            key=lambda c: (
                min(spread(c), wanted),
                sum(shares[i] for i in c),
                spread(c),
                [-i for i in c],
            ),
        )
        if spread(best) < wanted:
            notes.append(
                'Your days put two hard sessions next to each other; run the '
                'second one easy if your legs feel heavy.'
            )
        for i, slot in zip(best, quality, strict=True):
            placed[i] = slot
            free.remove(i)

    easy_slots = [s for s in slots if s[0] == EASY_KIND]
    easy_days = sorted(sorted(free, key=lambda i: (-shares[i], i))[: len(easy_slots)])
    pool = [s.km for _, s in easy_slots]
    if pool and all(km is not None for km in pool) and easy_days:
        total = float(sum(pool))
        weights = [shares[i] for i in easy_days]
        if have_habit and sum(weights) > 0:
            split = [total * w / sum(weights) for w in weights]
            longest = long_slot[1].km if long_slot is not None else None
            if longest and max(split) > longest:
                # habit may not make an easy run longer than the long one
                split = [total / len(easy_days)] * len(easy_days)
        else:
            split = [total / len(easy_days)] * len(easy_days)
    else:
        split = [None] * len(easy_days)
    for i, slot, km in zip(easy_days, easy_slots, split, strict=False):
        session = slot[1]
        placed[i] = (
            EASY_KIND,
            Session(
                session.name,
                1,
                f'about {km:.0f} km{_pace(session.pace)}' if km else session.detail,
                session.note,
                session.zone,
                km,
                session.pace,
            ),
        )

    monday = today - dt.timedelta(days=today.weekday())
    out: list[ScheduledDay] = []
    for i in range(7):
        day = monday + dt.timedelta(days=i)
        if i in placed:
            kind, session = placed[i]
            out.append(
                ScheduledDay(
                    day,
                    WEEKDAYS[i],
                    kind,
                    session.name,
                    session.km,
                    session.pace,
                    session.zone,
                    session.detail,
                    session.note,
                )
            )
        else:
            out.append(
                ScheduledDay(
                    day, WEEKDAYS[i], REST, 'Rest', None, None, None, '', 'Rest day.'
                )
            )
    long_day = next((d.weekday for d in out if d.kind == LONG), None)
    return WeekSchedule(
        out, source, [WEEKDAYS[i] for i in sorted(placed)], long_day, notes
    )
