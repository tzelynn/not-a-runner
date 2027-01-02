"""The block to race day, the goal, and the loop between them.

``plan.py`` answers "what should I run this week" reactively. This answers
"what should I run between now and a date", which is a different question: it
needs a horizon, phases, a taper, and a projection of what the block will make
the athlete capable of.

The loop is what makes it honest. Weekly volume and intensity are converted to
weekly TRIMP using *this athlete's own* observed cost per kilometre at easy and
at quality intensity, and that becomes the future load the projection is rolled
forward over. So the predicted race time is a prediction *of this plan* — change
the plan and the time changes. A plan that did not feed the projection would be
decoration next to it.

Nothing here invents a threshold: every constant is an ``AnalysisConfig`` field
with a citation, and anything the data cannot support is refused rather than
guessed. A race in the past has no plan; a history with no fitness estimate has
no plan; a block too short for a taper is a taper, and says so.
"""

from __future__ import annotations

import datetime as dt
import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import athlete as athlete_mod
from . import breaks as breaks_mod
from . import durability as durability_mod
from . import efforts as efforts_mod
from . import endurance as endurance_mod
from . import fitness as fitness_mod
from . import formatting as fmt
from . import insights as insights_mod
from . import load as load_mod
from . import projection as projection_mod
from . import racetime
from . import runs as runs_mod
from . import zones as zones_mod
from .athlete import AthleteProfile
from .breaks import Window
from .config import DEFAULTS, AnalysisConfig
from .insights import CRITICAL, GOOD, WARNING
from .plan import Session

#: Phases in the order a block runs them.
PHASES = ('base', 'build', 'peak', 'taper')

#: What a week on the way back from a break says.
RETURN_NOTE = (
    'Easing back in after time off: shorter runs, all of them easy. The hard '
    'running returns with your usual distance.'
)

#: What the last week before a break says.
BEFORE_NOTE = (
    'Your last week before time off. Train as normal: extra distance now would '
    'add risk, not fitness.'
)

#: Verdict bands for the probability of hitting a goal, and their tiers.
_VERDICTS = (
    (0.75, 'likely', GOOD),
    (0.40, 'realistic', GOOD),
    (0.15, 'ambitious', WARNING),
    (0.0, 'unlikely', CRITICAL),
)

#: Beyond this many weeks, "when would this be achievable" stops being a date
#: and starts being a fantasy.
_MAX_ACHIEVABLE_WEEKS = 104.0

_Z = {80.0: 1.2816, 90.0: 1.6449, 95.0: 1.9600}


@dataclass(frozen=True)
class WeekProjection:
    """One week of the block, and what it is projected to make possible.

    Attributes:
        week_start: Monday of this week.
        weeks_to_race: Weeks remaining; 0 is race week.
        phase: One of ``PHASES``.
        volume_km: Planned distance.
        easy_km: Of that, run easy.
        quality_km: Of that, run at threshold or faster.
        trimp: Planned training load, in the athlete's own TRIMP units.
        vdot: Projected fitness at the end of this week.
        vdot_lo: Fast end of the projected fitness band.
        vdot_hi: Slow end of the projected fitness band.
        predicted_s: Race time this fitness implies.
        lo_s: Fast end of the predicted time.
        hi_s: Slow end of the predicted time.
        inactive: Whether an inactivity window covers this week.
        note: One sentence when the week is unusual, else ``None``.
        sessions: The week's session menu, priced in this week's zones.
    """

    week_start: pd.Timestamp
    weeks_to_race: int
    phase: str
    volume_km: float
    easy_km: float
    quality_km: float
    trimp: float
    vdot: float
    vdot_lo: float
    vdot_hi: float
    predicted_s: float | None
    lo_s: float | None
    hi_s: float | None
    inactive: bool
    note: str | None
    sessions: list[Session]


@dataclass(frozen=True)
class GoalAssessment:
    """Whether the goal is on, and what would have to change if it is not.

    Attributes:
        goal_s: The target time.
        goal_pace_s_per_km: The pace it asks for.
        probability: P(finish at or inside the goal).
        verdict: ``likely`` / ``realistic`` / ``ambitious`` / ``unlikely``.
        tier: Insight tier for the verdict.
        required_vdot: Fitness the goal needs on race day.
        required_gain_per_week: Fitness gain per week that implies.
        max_plausible_gain_per_week: The literature ceiling on that rate.
        achievable_time_s: What this block is projected to deliver instead.
        achievable_date: When the goal would be reachable at the maximum
            plausible rate, or ``None`` if that is beyond a sane horizon.
        gaps: What the shortfall is made of, in read order.
        suggestions: What to do about it.
    """

    goal_s: float
    goal_pace_s_per_km: float
    probability: float
    verdict: str
    tier: str
    required_vdot: float | None
    required_gain_per_week: float | None
    max_plausible_gain_per_week: float
    achievable_time_s: float
    achievable_date: dt.date | None
    gaps: list[str]
    suggestions: list[str]


@dataclass(frozen=True)
class RacePlan:
    """The whole block, its prediction, and its confidence.

    Attributes:
        race_date: The target date.
        distance_m: The race distance.
        distance_label: How to print that distance.
        weeks: One entry per week, earliest first, race week last.
        prediction: The race-week prediction.
        goal: The goal assessment, or ``None`` when no goal was given.
        confidence: ``modelled`` / ``trend`` / ``insufficient``.
        caveats: What weakens this plan.
        endurance: The athlete's own fitted endurance profile.
        durability: Their measured fatigue resistance on long runs.
        readiness: Whether the training volume supports the distance.
    """

    race_date: dt.date
    distance_m: float
    distance_label: str
    weeks: list[WeekProjection]
    prediction: racetime.RacePrediction | None
    goal: GoalAssessment | None
    confidence: str
    caveats: list[str]
    endurance: endurance_mod.EnduranceProfile | None = None
    durability: durability_mod.Durability | None = None
    readiness: durability_mod.Readiness | None = None


# --- phases ----------------------------------------------------------------


def phase_for_week(
    weeks_to_race: int, total_weeks: int, cfg: AnalysisConfig = DEFAULTS
) -> str:
    """Which phase a week belongs to, counting back from race day."""
    if weeks_to_race < cfg.race_taper_weeks:
        return 'taper'
    if weeks_to_race < cfg.race_taper_weeks + cfg.race_peak_weeks:
        return 'peak'
    built = total_weeks - cfg.race_taper_weeks - cfg.race_peak_weeks
    if built > cfg.race_base_min_weeks and weeks_to_race >= total_weeks - (
        built - cfg.race_base_min_weeks
    ):
        return 'base'
    return 'build'


def is_recovery_week(weeks_to_race: int, cfg: AnalysisConfig = DEFAULTS) -> bool:
    """Whether a week is a recovery week, counting back from race day.

    Counted from the race rather than from today because the block is rebuilt
    on every sync: a cadence counted forward restarts each time, so the fourth
    week is always three weeks away and the recovery week never arrives. The
    last week before the peak phase is always one.
    """
    into_build = weeks_to_race - cfg.race_taper_weeks - cfg.race_peak_weeks
    return into_build >= 0 and into_build % cfg.race_down_week_every == 0


# --- volume ----------------------------------------------------------------


def weekly_volumes(
    current_km: float,
    total_weeks: int,
    windows: list[Window],
    week_starts: list[dt.date],
    cfg: AnalysisConfig = DEFAULTS,
    *,
    weekday_shares: list[float] | None = None,
    highest_km: float | None = None,
    recovery: list[bool] | None = None,
) -> tuple[list[float], list[bool]]:
    """Weekly distance for the whole block, and which weeks are inactive.

    Ramps at no more than the 10% rule against the highest week so far, takes a
    recovery week on the configured cadence through base and build, holds the
    ramp through the peak so the peak is genuinely the block's biggest, caps
    total growth at ``race_volume_ceiling_multiple``, and tapers by exponential
    decay to ``race_taper_volume_share`` of the peak.

    An inactivity window scales only the days it actually covers. Flying out on
    a Saturday does not cost the Tuesday and Thursday already run that week, so
    the week keeps whatever share of a normal week's distance those days carry
    in ``weekday_shares``. The days after it are held to the return
    ``breaks.return_share`` prescribes for a break of that length, and the
    ramp picks up from the pre-break volume once that return is over.

    Args:
        current_km: The athlete's current weekly distance.
        total_weeks: Length of the block.
        windows: Declared and observed periods of inactivity.
        week_starts: First day of each week, in order.
        cfg: Analysis configuration.
        weekday_shares: Fraction of a typical week's distance run on each
            weekday, Monday first, from :func:`weekday_volume_shares`. A flat
            seventh each is assumed when this is ``None``, which treats every
            day of a week as costing the same.
        highest_km: The volume the first ramp is measured against, from
            :func:`ramp_base`. ``current_km`` when ``None``.
        recovery: Which weeks are recovery weeks, from
            :func:`is_recovery_week`. When ``None`` they are counted forward
            from the first week instead.

    Returns:
        ``(volumes_km, inactive)``, one entry per week.
    """
    weekday_shares = weekday_shares or [1.0 / 7.0] * 7
    ramp = 1.0 + cfg.weekly_ramp_warn_pct / 100.0

    volumes: list[float] = []
    inactive: list[bool] = []
    running_max = highest_km if highest_km is not None else current_km
    ceiling = max(current_km * cfg.race_volume_ceiling_multiple, running_max)
    build_index = 0
    # The block is rebuilt every sync, so the week before it counts too: the
    # first week after a return must not start ramping just because the
    # return is no longer in the list.
    disturbed = False
    if week_starts:
        last = breaks_mod.week_shape(
            week_starts[0] - dt.timedelta(days=7), windows, weekday_shares, cfg
        )
        disturbed = last.returning or (last.kept is not None and last.kept < 1.0)

    for index in range(total_weeks):
        weeks_to_race = total_weeks - 1 - index
        phase = phase_for_week(weeks_to_race, total_weeks, cfg)
        shape = breaks_mod.week_shape(week_starts[index], windows, weekday_shares, cfg)
        # A window that falls entirely on days this athlete never runs costs
        # nothing, so the week is not marked away and still counts toward the
        # ramp. Marking it would stall the block over a rest day.
        away = shape.kept is not None and shape.kept < 1.0

        if phase == 'taper':
            weeks_in = cfg.race_taper_weeks - weeks_to_race
            factor = cfg.race_taper_volume_share ** (
                weeks_in / max(1, cfg.race_taper_weeks)
            )
        else:
            # Every ramp is measured against the highest week so far, not the
            # week before. That is what the 10% rule actually governs — new
            # highs — and it stops a recovery week stalling the whole block, or
            # a week off resetting the progression to nothing. A week coming
            # out of a break gets back to that high before going past it.
            step = 1.0 if shape.returning or disturbed else ramp
            factor = min(ceiling / running_max, step) if running_max > 0 else step
            if phase != 'peak':
                build_index += 1
                down = (
                    recovery[index]
                    if recovery is not None
                    else build_index % cfg.race_down_week_every == 0
                )
                if down:
                    factor = cfg.race_down_week_share

        km = 0.0
        for offset, share in enumerate(shape.day_shares):
            day = week_starts[index] + dt.timedelta(days=offset)
            if share is None:
                day_factor = factor
            elif breaks_mod.retained_on(day, windows) is not None:
                day_factor = factor * share
            else:
                day_factor = min(factor, share)
            km += running_max * weekday_shares[offset] * day_factor

        volumes.append(max(0.0, km))
        inactive.append(away)
        disturbed = away or shape.returning
        if not disturbed:
            running_max = max(running_max, volumes[-1])

    return volumes, inactive


def weekday_volume_shares(
    detail: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS
) -> list[float]:
    """How a typical week's distance is spread across the days of the week.

    A week away is not automatically a week lost. Leaving on a Saturday costs
    the Saturday long run and nothing else if Tuesday and Thursday have already
    been run, so the volume a window removes has to be weighted by the days it
    actually covers -- and by *this* athlete's days, not a flat seventh each.

    The habit is read over the same trailing ``cfg.race_volume_window_weeks``
    the plan already reads volume over, so the profile and the volume it scales
    describe the same block of training.

    Args:
        detail: A ``runs.run_detail_table`` frame.
        cfg: Analysis configuration.

    Returns:
        Seven fractions summing to 1.0, Monday first. A history with no usable
        dates or distances gives a flat seventh each, which reproduces the
        whole-week behaviour exactly.
    """
    flat = [1.0 / 7.0] * 7
    if detail is None or detail.empty:
        return flat
    if 'start_time_local' not in detail.columns or 'distance_m' not in detail.columns:
        return flat

    frame = detail[['start_time_local', 'distance_m']].copy()
    frame['start_time_local'] = pd.to_datetime(
        frame['start_time_local'], errors='coerce'
    )
    frame['distance_m'] = pd.to_numeric(frame['distance_m'], errors='coerce')
    frame = frame.dropna()
    frame = frame[frame['distance_m'] > 0]
    if frame.empty:
        return flat

    cutoff = frame['start_time_local'].max() - pd.Timedelta(
        7 * cfg.race_volume_window_weeks, unit='D'
    )
    recent = frame[frame['start_time_local'] >= cutoff]
    if recent.empty:
        recent = frame

    by_day = recent.groupby(recent['start_time_local'].dt.weekday)['distance_m'].sum()
    weights = [float(by_day.get(day, 0.0)) for day in range(7)]
    total = sum(weights)
    return [weight / total for weight in weights] if total > 0 else flat


def volume_to_trimp(
    detail: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS
) -> tuple[float, float] | None:
    """The athlete's own TRIMP cost per km, easy and quality.

    This is what closes the loop between the plan and the projection: planned
    kilometres become planned load in the units the fitted model was trained on,
    measured from this athlete rather than assumed.

    Args:
        detail: A ``runs.run_detail_table`` frame.
        cfg: Analysis configuration.

    Returns:
        ``(easy_trimp_per_km, quality_trimp_per_km)``, or ``None`` when the
        history carries no TRIMP to measure.
    """
    if detail is None or detail.empty or 'trimp' not in detail.columns:
        return None
    frame = detail.dropna(subset=['trimp', 'distance_m']).copy()
    frame = frame[frame['distance_m'] > 0]
    if frame.empty:
        return None

    per_km = frame['trimp'] / (frame['distance_m'] / 1000.0)
    hard = pd.to_numeric(frame.get('hard_s'), errors='coerce').fillna(0.0)
    total = frame['duration_s'].replace(0.0, np.nan)
    quality_share = (hard / total).fillna(0.0)

    is_quality = quality_share > cfg.readout_hard_share
    easy = per_km[~is_quality]
    quality = per_km[is_quality]
    if easy.empty and quality.empty:
        return None
    easy_rate = float(easy.median()) if not easy.empty else float(per_km.median())
    quality_rate = float(quality.median()) if not quality.empty else easy_rate * 1.5
    return easy_rate, quality_rate


# --- the plan ---------------------------------------------------------------


def build_race_plan(
    detail: pd.DataFrame,
    profile: AthleteProfile,
    distance_m: float,
    race_date: dt.date,
    *,
    today: dt.date,
    windows: list[Window] | None = None,
    goal_s: float | None = None,
    temp_c: float | None = None,
    curve: pd.DataFrame | None = None,
    cs_fit=None,
    activities: pd.DataFrame | None = None,
    wellness: pd.DataFrame | None = None,
    distance_label: str | None = None,
    easy_fast_s: float | None = None,
    cfg: AnalysisConfig = DEFAULTS,
) -> RacePlan | None:
    """Build the block to race day and project what it delivers.

    Args:
        detail: A ``runs.run_detail_table`` frame.
        profile: The athlete profile; needs a VDOT.
        distance_m: Race distance.
        race_date: Race day.
        today: The day the plan is built from.
        windows: Declared periods of inactivity.
        goal_s: Target finish time, if any.
        temp_c: Expected race-day temperature, if known.
        curve: A ``efforts.mean_maximal_curve`` frame, for Riegel.
        cs_fit: A ``trends.CriticalSpeedFit``, for the critical-speed member.
        activities: Activity frame, so whole runs can also be candidates for
            the maximal effort the fitness scale is anchored to.
        wellness: Daily wellness frame. Read only for ``avg_stress``, which
            conditions each run's fitness estimate on how loaded the athlete
            was that day. Without it that covariate is simply dropped.
        distance_label: Display name for the distance.
        easy_fast_s: ``heartpace.easy_fast_pace``, which the easy sessions are
            held to.
        cfg: Analysis configuration.

    Returns:
        A ``RacePlan``, or ``None`` when the inputs cannot support one.
    """
    total_weeks = _weeks_until(race_date, today)
    if total_weeks is None:
        return None
    if detail is None or detail.empty or profile is None or profile.vdot is None:
        return None

    weekly = insights_mod.weekly_summary(detail)
    skeleton = _skeleton(detail, weekly, race_date, today, windows or [], cfg)
    if skeleton is None:
        return None
    runs_per_week = _baseline_runs(weekly, today)
    volumes, shares = skeleton.volumes, skeleton.shares
    rates = volume_to_trimp(detail, cfg)
    trimps = [_week_trimp(volumes[i], shares[i], rates) for i in range(total_weeks)]

    maximal = efforts_mod.maximal_efforts(curve, cfg, activities, profile)
    # Whole runs carry their id, so the heart-rate scale can be anchored run by
    # run rather than peak against peak. See ``fitness.calibrate``.
    paired = efforts_mod.whole_run_maximal_efforts(activities, profile, cfg)
    trajectory, confidence = _project(
        detail,
        profile,
        trimps,
        skeleton.retained,
        today,
        maximal,
        paired,
        wellness,
        cfg,
    )
    if trajectory is None:
        return None

    # The three things a pace model cannot see, all measured once from the
    # history and then held fixed across the block: the shape of this athlete's
    # own effort curve, how well they hold together over a long one, and
    # whether the volume the plan builds to supports the distance.
    endurance = endurance_mod.fit_endurance_index(curve, profile.vdot, cfg)
    durability = durability_mod.measure_durability(detail, cfg)
    # Readiness is the exception: it is the volume behind the race, so it is
    # re-read at every week off the plan up to that point. Held at the block's
    # final value it would price week one's prediction with mileage the athlete
    # has not run yet.
    readiness = [
        _readiness_for(i, volumes, detail, distance_m, cfg) for i in range(total_weeks)
    ]
    anchor_s = _vdot_anchor_s(maximal)

    weeks = _assemble(
        detail,
        skeleton,
        trimps,
        trajectory,
        training_zones(
            _pace_vdots(trajectory, profile, activities, today, cfg), easy_fast_s
        ),
        distance_m,
        runs_per_week,
        curve,
        cs_fit,
        temp_c,
        endurance,
        durability,
        readiness,
        anchor_s,
        cfg,
    )
    prediction = _race_week_prediction(
        weeks,
        trajectory,
        distance_m,
        curve,
        cs_fit,
        volumes,
        shares,
        temp_c,
        endurance,
        durability,
        readiness[-1] if readiness else None,
        anchor_s,
        cfg,
    )
    goal = (
        assess_goal(weeks, prediction, goal_s, race_date, today, profile, windows, cfg)
        if goal_s
        else None
    )
    return RacePlan(
        race_date=race_date,
        distance_m=float(distance_m),
        distance_label=distance_label or _label(distance_m),
        weeks=weeks,
        prediction=prediction,
        goal=goal,
        confidence=confidence,
        caveats=_caveats(
            total_weeks, confidence, temp_c, rates, maximal, endurance, durability, cfg
        ),
        endurance=endurance,
        durability=durability,
        readiness=readiness[-1] if readiness else None,
    )


def _monday(day: dt.date) -> dt.date:
    return day - dt.timedelta(days=day.weekday())


def weeks_to_race(race_date: dt.date, day: dt.date) -> int:
    """Calendar weeks between the week holding ``day`` and race week (0)."""
    return (_monday(race_date) - _monday(day)).days // 7


def _weeks_until(race_date: dt.date, today: dt.date) -> int | None:
    """Calendar weeks in the block, this one and race week both included.

    ``None`` when the race is under a week away: there is no fitness change
    left to project.
    """
    if (race_date - today).days < 7:
        return None
    return weeks_to_race(race_date, today) + 1


def _planned_recovery(
    shapes: list, total: int, cfg: AnalysisConfig, before=None
) -> list[bool]:
    """Which weeks are recovery weeks once time off is counted as recovery.

    A lighter week beside a week mostly off, or inside a return, is rest on
    top of rest: the week is trained normally instead. ``before`` is the shape
    of the week the block starts after.
    """
    resting = [
        shape.returning
        or (shape.kept is not None and shape.kept < cfg.race_down_week_share)
        for shape in ([before] if before is not None else []) + shapes
    ]
    if before is None:
        resting.insert(0, False)
    return [
        is_recovery_week(total - 1 - i, cfg) and not any(resting[i : i + 3])
        for i in range(total)
    ]


def ramp_base(
    weekly: pd.DataFrame,
    race_date: dt.date,
    today: dt.date,
    cfg: AnalysisConfig = DEFAULTS,
) -> tuple[float, float] | None:
    """What the athlete runs now, and the volume the next ramp starts from.

    The block is rebuilt on every sync, so where the ramp restarts decides
    whether it ever goes anywhere. Restarted from the four-week mean it stalls
    within weeks, because the mean trails the ramp. So a week that reached the
    mean is built on directly, a planned recovery week is looked past to the
    highest week before it, and any other light week falls back to the mean.

    Args:
        weekly: The ``insights.weekly_summary`` frame.
        race_date: Race day; decides which past weeks were recovery weeks.
        today: The day the plan is built from; its own week is not counted.
        cfg: Analysis configuration.

    Returns:
        ``(current_km, base_km)``, or ``None`` with no complete week of
        running to read.
    """
    complete = _complete_weeks(weekly, today)
    recent = pd.to_numeric(complete['distance_km'].iloc[-4:], errors='coerce').dropna()
    if recent.empty or float(recent.mean()) <= 0:
        return None
    mean = float(recent.mean())
    last = float(recent.iloc[-1])
    if last >= mean:
        return mean, last
    last_start = pd.Timestamp(complete['week_start'].iloc[-1]).date()
    if is_recovery_week(weeks_to_race(race_date, last_start), cfg):
        return mean, float(recent.max())
    return mean, mean


def _baseline_runs(weekly: pd.DataFrame, today: dt.date) -> int:
    complete = _complete_weeks(weekly, today)
    if complete.empty:
        return 4
    recent = pd.to_numeric(complete['runs'].iloc[-4:], errors='coerce').dropna()
    return max(3, int(round(float(recent.median())))) if len(recent) else 4


def _complete_weeks(weekly: pd.DataFrame, today: dt.date) -> pd.DataFrame:
    """Drop the week ``today`` is in, which is still being run."""
    if weekly is None or weekly.empty:
        return pd.DataFrame(columns=['week_start', 'runs', 'distance_km'])
    starts = pd.to_datetime(weekly['week_start'])
    complete = weekly[starts < pd.Timestamp(_monday(today))]
    return complete if not complete.empty else weekly


@dataclass(frozen=True)
class _Skeleton:
    """The block before any fitness is projected onto it, week by week."""

    week_starts: list[dt.date]
    volumes: list[float]
    inactive: list[bool]
    recovery: list[bool]
    retained: list[float | None]
    days_away: list[int]
    returning: list[bool]
    observed: list[bool]
    phases: list[str]
    shares: list[float]


def _skeleton(
    detail: pd.DataFrame,
    weekly: pd.DataFrame,
    race_date: dt.date,
    today: dt.date,
    windows: list[Window],
    cfg: AnalysisConfig,
) -> _Skeleton | None:
    """Lay out phases and volumes on calendar weeks, race week last."""
    # during and just after a break, "what the athlete runs now" is what they
    # ran before it
    base = ramp_base(
        weekly, race_date, breaks_mod.training_before(windows, today, cfg), cfg
    )
    total = weeks_to_race(race_date, today) + 1
    if base is None or total < 1:
        return None
    current_km, base_km = base
    starts = [_monday(today) + dt.timedelta(days=7 * i) for i in range(total)]
    # Which days of the week this athlete actually runs, and how far on each.
    # It is what decides the cost of a window that covers only part of a week.
    weekday_shares = weekday_volume_shares(detail, cfg)
    phases = [phase_for_week(total - 1 - i, total, cfg) for i in range(total)]
    shapes = [breaks_mod.week_shape(d, windows, weekday_shares, cfg) for d in starts]
    before = breaks_mod.week_shape(
        starts[0] - dt.timedelta(days=7), windows, weekday_shares, cfg
    )
    recovery = _planned_recovery(shapes, total, cfg, before)
    volumes, inactive = weekly_volumes(
        current_km,
        total,
        windows,
        starts,
        cfg,
        weekday_shares=weekday_shares,
        highest_km=base_km,
        recovery=recovery,
    )
    return _Skeleton(
        week_starts=starts,
        volumes=volumes,
        inactive=inactive,
        recovery=recovery,
        # The share still run, week by week: `None` where nothing was
        # declared, 0.0 for a complete break, and the fraction still run for a
        # partial one. A partial week is training, so it is planned as training.
        retained=[shape.kept for shape in shapes],
        days_away=[shape.days_away for shape in shapes],
        returning=[shape.returning for shape in shapes],
        # a gap read from the history is described as a return, not a trip
        observed=[
            not any(
                not w.observed and w.start <= d + dt.timedelta(days=6) and w.end >= d
                for w in windows
            )
            for d in starts
        ],
        phases=phases,
        # the way back from a break is run easy, all of it
        shares=[
            1.0 if shape.returning else _easy_share(phase, cfg)
            for shape, phase in zip(shapes, phases, strict=True)
        ],
    )


@dataclass(frozen=True)
class BlockWeek:
    """One calendar week of the block, without a projection.

    Attributes:
        week_start: Monday of the week.
        weeks_to_race: Weeks remaining; 0 is race week.
        phase: One of ``PHASES``.
        volume_km: Planned distance, not counting the race itself.
        easy_km: Of that, run easy.
        quality_km: Of that, run at threshold or faster.
        recovery: Whether this is a planned recovery week.
        inactive: Whether time away costs this week any running.
        returning: Whether the week is part of the way back from a break.
        note: One sentence when the week is unusual, else ``None``.
        sessions: The week's session menu, at that week's fitness.
    """

    week_start: dt.date
    weeks_to_race: int
    phase: str
    volume_km: float
    easy_km: float
    quality_km: float
    recovery: bool
    inactive: bool
    note: str | None
    sessions: list[Session]
    returning: bool = False


def training_vdots(
    detail: pd.DataFrame,
    profile: AthleteProfile,
    today: dt.date,
    *,
    curve: pd.DataFrame | None = None,
    activities: pd.DataFrame | None = None,
    wellness: pd.DataFrame | None = None,
    race_date: dt.date | None = None,
    windows: list[Window] | None = None,
    cfg: AnalysisConfig = DEFAULTS,
) -> list[float]:
    """The fitness training paces are priced from, this week first.

    The same numbers :func:`build_race_plan` prices its sessions from, so the
    Today and Race screens cannot give one athlete two easy paces. It is *not*
    ``profile.vdot``, which is the best effort ever run and may be years old.

    Args:
        detail: A ``runs.run_detail_table`` frame.
        profile: The athlete profile; needs a VDOT.
        today: The day the plan is built from.
        curve: A ``efforts.mean_maximal_curve`` frame.
        activities: The activity frame.
        wellness: Daily wellness frame, read for ``avg_stress``.
        race_date: Race day, for one value per week of the block.
        windows: Declared periods of inactivity.
        cfg: Analysis configuration.

    Returns:
        One VDOT per week to ``race_date``, or a single one for this week
        without a race; empty when there is no effort to price from.
    """
    if detail is None or detail.empty or profile is None or profile.vdot is None:
        return []
    trimps: list[float] = [_recent_weekly_trimp(_daily_load(detail)) or 0.0]
    retained: list[float | None] = [None]
    if race_date is not None:
        weekly = insights_mod.weekly_summary(detail)
        skeleton = _skeleton(detail, weekly, race_date, today, windows or [], cfg)
        if skeleton is not None:
            rates = volume_to_trimp(detail, cfg)
            trimps = [
                _week_trimp(km, easy, rates)
                for km, easy in zip(skeleton.volumes, skeleton.shares, strict=True)
            ]
            retained = skeleton.retained
    trajectory, _ = _project(
        detail,
        profile,
        trimps,
        retained,
        today,
        efforts_mod.maximal_efforts(curve, cfg, activities, profile),
        efforts_mod.whole_run_maximal_efforts(activities, profile, cfg),
        wellness,
        cfg,
    )
    return _pace_vdots(trajectory, profile, activities, today, cfg)


def training_zones(
    week_vdots: list[float], easy_fast_s: float | None = None
) -> list[dict[str, tuple[float, float]]]:
    """Pace zones for each week, the easy one held to the athlete's heart rate.

    How much slower than the table easy has to be is settled at today's fitness
    and carried through the block, so easy pace still improves as fitness does.

    Args:
        week_vdots: :func:`training_vdots`, this week first.
        easy_fast_s: ``heartpace.easy_fast_pace``, or ``None`` if unmeasured.

    Returns:
        One ``zones.pace_zones`` mapping per week.
    """
    if not week_vdots:
        return []
    easy = zones_mod.easy_factor(week_vdots[0], easy_fast_s)
    return [zones_mod.pace_zones(vdot, easy) for vdot in week_vdots]


def _pace_vdots(
    trajectory: pd.DataFrame,
    profile: AthleteProfile,
    activities: pd.DataFrame | None,
    today: dt.date,
    cfg: AnalysisConfig,
) -> list[float]:
    """The projected fitness per week, re-levelled when its level is not known.

    With too few runs behind it, or no hard effort to anchor the heart-rate
    scale to, the trajectory's shape still stands but its level does not. It is
    then moved to start from the best recent effort.
    """
    vdots = [float(v) for v in trajectory['vdot']]
    if trajectory.attrs.get('anchored_runs', 0) >= cfg.train_min_runs:
        return vdots
    level = athlete_mod.recent_vdot(activities, today, cfg.train_recent_days)
    shift = (profile.vdot if level is None else level) - vdots[0]
    return [v + shift for v in vdots]


def block_weeks(
    detail: pd.DataFrame,
    profile: AthleteProfile,
    distance_m: float,
    race_date: dt.date,
    *,
    today: dt.date,
    windows: list[Window] | None = None,
    run_days: list[int] | None = None,
    week_vdots: list[float] | None = None,
    easy_fast_s: float | None = None,
    cfg: AnalysisConfig = DEFAULTS,
) -> list[BlockWeek]:
    """The same block :func:`build_race_plan` projects, without projecting it.

    What the Today screen trains from. It shares the phases, the volumes and,
    through ``week_vdots``, the paces with the projection, so the two screens
    cannot disagree about the plan. It still answers in the last week, when
    there is nothing left to project.

    Args:
        detail: A ``runs.run_detail_table`` frame.
        profile: The athlete profile; supplies the pace zones.
        distance_m: Race distance.
        race_date: Race day.
        today: The day the plan is built from.
        windows: Declared periods of inactivity.
        run_days: The weekdays the user chose to run on, 0 for Monday; read
            from the history when ``None``.
        week_vdots: :func:`training_vdots` for this race, to price each week's
            sessions from; the profile's zones are used for every week without.
        easy_fast_s: ``heartpace.easy_fast_pace``, which the easy sessions are
            held to.
        cfg: Analysis configuration.

    Returns:
        This week to race week, or an empty list when the race has passed or
        there is no running to build from.
    """
    if race_date < today or detail is None or detail.empty:
        return []
    weekly = insights_mod.weekly_summary(detail)
    skeleton = _skeleton(detail, weekly, race_date, today, windows or [], cfg)
    if skeleton is None:
        return []
    per_week = len(run_days) if run_days else _baseline_runs(weekly, today)
    shares = weekday_volume_shares(detail, cfg)
    usual = run_days or [day for day in range(7) if shares[day] > 0]
    zones = (profile.pace_zones or {}) if profile is not None else {}
    week_zones = training_zones(week_vdots or [], easy_fast_s)
    total = len(skeleton.volumes)
    longest = LongestRun(detail, cfg)
    out = []
    for i, volume in enumerate(skeleton.volumes):
        easy_km = volume * skeleton.shares[i]
        # a week partly away is spread over the running days it has left
        left = [
            day
            for day in usual
            if breaks_mod.retained_on(
                skeleton.week_starts[i] + dt.timedelta(days=day), windows or []
            )
            != 0.0
        ]
        sessions = sessions_for(
            skeleton.phases[i],
            distance_m,
            volume,
            volume - easy_km,
            min(per_week, len(left)) if skeleton.inactive[i] else per_week,
            week_zones[i] if week_zones else zones,
            one_quality=skeleton.inactive[i],
            race_week=i == total - 1,
            longest_km=longest.limit(skeleton.week_starts[i]),
            cfg=cfg,
        )
        longest.plan(skeleton.week_starts[i], sessions)
        if i == total - 1:
            # the race replaces the long run, so it is not part of the target
            long_km = volume - sum((s.km or 0.0) * s.count for s in sessions)
            volume, easy_km = volume - long_km, easy_km - long_km
        out.append(
            BlockWeek(
                week_start=skeleton.week_starts[i],
                weeks_to_race=total - 1 - i,
                phase=skeleton.phases[i],
                volume_km=volume,
                easy_km=easy_km,
                quality_km=volume - easy_km,
                recovery=skeleton.recovery[i],
                inactive=skeleton.inactive[i],
                note=_note(skeleton, i),
                sessions=sessions,
                returning=skeleton.returning[i],
            )
        )
    return out


def _easy_share(phase: str, cfg: AnalysisConfig) -> float:
    """How much of a week is easy. Base runs easier; the taper holds the peak."""
    if phase == 'base':
        return min(0.92, cfg.easy_share_target + 0.05)
    return cfg.easy_share_target


def _week_trimp(
    volume_km: float, easy_share: float, rates: tuple[float, float] | None
) -> float:
    if rates is None or volume_km <= 0:
        return 0.0
    easy_rate, quality_rate = rates
    easy_km = volume_km * easy_share
    return float(easy_km * easy_rate + (volume_km - easy_km) * quality_rate)


def _project(
    detail: pd.DataFrame,
    profile: AthleteProfile,
    trimps: list[float],
    retained: list[float | None],
    today: dt.date,
    maximal: list[tuple[float, float]],
    paired: pd.DataFrame | None,
    wellness: pd.DataFrame | None,
    cfg: AnalysisConfig,
) -> tuple[pd.DataFrame | None, str]:
    """The best trajectory the data supports, and the tier it earned."""
    series = fitness_mod.vdot_series(detail, profile, cfg, wellness)
    # The heart-rate estimate is on its own scale, biased low; a genuinely
    # maximal effort has a VDOT Daniels' tables define exactly. Anchor to it
    # where there is one, and say so where there is not.
    series, delta = fitness_mod.calibrate(series, maximal, cfg, paired)
    daily = _daily_load(detail)
    weeks = len(trimps)
    # How many runs the level rests on, and none when nothing anchors the scale.
    anchored = 0 if delta is None else len(series)

    if not series.empty and daily is not None and not daily.empty:
        fit = projection_mod.fit_response(series, daily, cfg)
        if fit is not None:
            future = _future_load(trimps, daily, today)
            projected = projection_mod.project(fit, daily, future, cfg)
            if projected is not None and len(projected) >= weeks:
                projected = projection_mod.apply_detraining(
                    projected.iloc[:weeks].reset_index(drop=True),
                    _days_off(retained),
                    cfg,
                )
                projected.attrs['anchored_runs'] = anchored
                return projected, 'modelled'

    if not series.empty:
        # The observed trend happened under the historical load, so what
        # matters to this tier is how the plan compares with *that*, not with
        # the plan's own average.
        baseline = _recent_weekly_trimp(daily)
        ratios = (
            {week: trimps[week - 1] / baseline for week in range(1, weeks + 1)}
            if baseline
            else None
        )
        trend = projection_mod.trend_projection(
            series, weeks, _days_off(retained), cfg, load_ratio_by_week=ratios
        )
        if trend is not None:
            trend.attrs['anchored_runs'] = anchored
            return trend, 'trend'

    return projection_mod.hold_projection(profile.vdot, weeks, cfg), 'insufficient'


def _days_off(retained: list[float | None]) -> dict[int, float]:
    """1-based week number -> days not training, for the weeks that are off.

    A week at a retained fraction is not a week off: the plan already charges
    it less load, and charging it a full week of detraining on top would take
    the same break out of the projection twice. Days off scale with what is
    not being run.
    """
    return {
        week: 7.0 * (1.0 - share)
        for week, share in enumerate(retained, start=1)
        if share is not None and share < 1.0
    }


def _recent_weekly_trimp(daily: pd.Series | None, days: int = 28) -> float | None:
    """Mean weekly TRIMP over the recent history, or ``None``."""
    if daily is None or daily.empty:
        return None
    recent = daily.iloc[-days:]
    total = float(recent.sum())
    return total / (len(recent) / 7.0) if len(recent) and total > 0 else None


def _daily_load(detail: pd.DataFrame) -> pd.Series | None:
    daily_trimp = runs_mod.daily_trimp_from_details(detail)
    if not daily_trimp:
        return None
    return load_mod.daily_load_series(daily_trimp)


def _future_load(trimps: list[float], daily: pd.Series, today: dt.date) -> pd.Series:
    """Weekly TRIMP spread over each week's days, from this Monday on.

    The days of this week already behind us carry what was actually run, and
    only what is left of the week's plan is spread over the rest of it, so
    running on Tuesday is not then planned a second time on Thursday.
    """
    monday = pd.Timestamp(_monday(today))
    index = pd.date_range(monday, periods=7 * len(trimps), freq='D')
    values = np.repeat(np.array(trimps, dtype=float) / 7.0, 7)
    behind = int((index < pd.Timestamp(today)).sum())
    if daily.index[-1] >= pd.Timestamp(today):
        behind += 1  # today's run is already in the history
    done = daily.reindex(index[:behind], fill_value=0.0).to_numpy(dtype=float)
    values[:behind] = done
    if behind < 7:
        values[behind:7] = max(0.0, trimps[0] - float(done.sum())) / (7 - behind)
    return pd.Series(values, index=index)


def _assemble(
    detail: pd.DataFrame,
    skeleton: _Skeleton,
    trimps: list[float],
    trajectory: pd.DataFrame,
    week_zones: list[dict],
    distance_m: float,
    runs_per_week: int,
    curve,
    cs_fit,
    temp_c: float | None,
    endurance,
    durability,
    readiness: list,
    anchor_s: float | None,
    cfg: AnalysisConfig,
) -> list[WeekProjection]:
    weeks: list[WeekProjection] = []
    longest = LongestRun(detail, cfg)
    volumes, shares = skeleton.volumes, skeleton.shares
    total_weeks = len(volumes)
    for index in range(total_weeks):
        phase = skeleton.phases[index]
        row = trajectory.iloc[index]
        vdot = float(row['vdot'])
        easy_km = volumes[index] * shares[index]
        quality_km = volumes[index] - easy_km
        prediction = racetime.predict_time(
            vdot,
            distance_m,
            curve=curve,
            cs_fit=cs_fit,
            weekly_km=_window_volume(index, volumes, cfg),
            train_pace=_train_pace(vdot),
            sigma_vdot=float(row['sigma']),
            temp_c=temp_c,
            endurance=endurance,
            durability=durability,
            readiness=readiness[index],
            vdot_anchor_s=anchor_s,
            cfg=cfg,
        )
        sessions = sessions_for(
            phase,
            distance_m,
            volumes[index],
            quality_km,
            runs_per_week,
            week_zones[index],
            one_quality=skeleton.inactive[index],
            race_week=index == total_weeks - 1,
            longest_km=longest.limit(skeleton.week_starts[index]),
            cfg=cfg,
        )
        longest.plan(skeleton.week_starts[index], sessions)
        weeks.append(
            WeekProjection(
                week_start=pd.Timestamp(skeleton.week_starts[index]),
                weeks_to_race=total_weeks - 1 - index,
                phase=phase,
                volume_km=float(volumes[index]),
                easy_km=float(easy_km),
                quality_km=float(quality_km),
                trimp=float(trimps[index]),
                vdot=vdot,
                vdot_lo=float(row['vdot_lo']),
                vdot_hi=float(row['vdot_hi']),
                predicted_s=prediction.time_s if prediction else None,
                lo_s=prediction.lo_s if prediction else None,
                hi_s=prediction.hi_s if prediction else None,
                inactive=bool(skeleton.inactive[index]),
                note=_note(skeleton, index),
                sessions=sessions,
            )
        )
    return weeks


def _train_pace(vdot: float) -> float:
    """Mean training pace implied by a VDOT — the Tanda input, in s/km."""
    zone = zones_mod.pace_zones(vdot).get('E')
    return float(sum(zone) / 2.0) if zone else 360.0


def _note(skeleton: _Skeleton, index: int) -> str | None:
    """One sentence for a week that is out of the ordinary, else ``None``."""
    phase = skeleton.phases[index]
    volumes, inactive = skeleton.volumes, skeleton.inactive
    retained, days_away = skeleton.retained, skeleton.days_away
    if index == len(volumes) - 1:
        return 'Race week. The race takes the place of the long run.'
    share = retained[index]
    if skeleton.returning[index]:
        return RETURN_NOTE
    if inactive[index] and not skeleton.observed[index]:
        if share and volumes[index] > 0:
            if days_away[index] < 7:
                return (
                    f'Away for {days_away[index]} of this week\u2019s seven days. '
                    f'The plan keeps about {share * 100:.0f}% of a normal week '
                    '\u2014 the running days outside the trip, at their usual '
                    'distance. Run them as written.'
                )
            return (
                f'Away this week, but still running: the plan keeps about '
                f'{share * 100:.0f}% of normal volume. Hold the number of '
                'runs and take the distance out of each one \u2014 that is the '
                'cheapest way to lose a week.'
            )
        return (
            'Away this week. The plan expects the training to stop, and the '
            'projection already accounts for what that costs.'
        )
    if index and (inactive[index - 1] or skeleton.returning[index - 1]):
        return (
            'Back to your usual distance. The build-up carries on from where it '
            'was before the time off.'
        )
    ahead = index + 1
    if ahead < len(volumes) and inactive[ahead] and (retained[ahead] or 0.0) < 0.5:
        return BEFORE_NOTE
    if skeleton.recovery[index]:
        return 'Recovery week — the volume drops so the next block can go up.'
    if phase == 'taper':
        return 'Taper. Volume falls, the hard running does not.'
    return None


def sessions_for(
    phase: str,
    distance_m: float,
    volume_km: float,
    quality_km: float,
    runs_per_week: int,
    zones: dict,
    *,
    one_quality: bool = False,
    race_week: bool = False,
    longest_km: float | None = None,
    cfg: AnalysisConfig = DEFAULTS,
) -> list[Session]:
    """One block week's session menu.

    A week the athlete is partly away for still gets a menu — it is the reduced
    volume the plan and the projection both already assume, so printing nothing
    would leave that volume unrun and unexplained.

    Args:
        phase: One of ``PHASES``.
        distance_m: Race distance; shapes the long run and the second quality
            session.
        volume_km: The week's distance.
        quality_km: Of that, how much is quality.
        runs_per_week: How many runs to spread it over.
        zones: Pace zones to price the sessions in; may be empty.
        one_quality: Hold the week to a single quality session: a week partly
            away, or one being eased, is not the week to stack them.
        race_week: Drop the long run, because the race is the long run.
        longest_km: The furthest the long run may go, from
            :class:`LongestRun`, or ``None`` for no such limit.
        cfg: Analysis configuration.

    Returns:
        The menu, hardest first. Empty when there is no distance to run.
    """
    if volume_km <= 0:
        return []
    n_quality = 1 if phase in ('base', 'taper') else cfg.plan_quality_per_week
    if one_quality:
        n_quality = min(n_quality, 1)
    if quality_km <= 0:
        n_quality = 0
    n_quality = max(0, min(n_quality, runs_per_week - 2))
    n_easy = max(0, runs_per_week - 1 - n_quality)
    per_quality = quality_km / n_quality if n_quality else 0.0
    # the long run is the longest run of the week: never less than an even
    # split of what is not quality, or three runs a week gives an easy run
    # nearly twice as long as the long one
    aerobic_km = volume_km - (quality_km if n_quality else 0.0)
    long_km = min(
        cfg.race_long_run_cap_km,
        max(
            min(volume_km * cfg.plan_long_run_share, longest_km or math.inf),
            aerobic_km / (n_easy + 1),
        ),
    )

    sessions: list[Session] = []
    if n_quality:
        sessions.append(_threshold(per_quality, volume_km, zones, cfg))
    if n_quality >= 2:
        sessions.append(
            _second_quality(distance_m, phase, per_quality, volume_km, zones, cfg)
        )
    if not race_week:
        sessions.append(_long_run(distance_m, phase, long_km, zones))
    if n_easy:
        pool = max(0.0, aerobic_km - long_km)
        sessions.append(_easy(pool / n_easy, n_easy, zones))
    return sessions


class LongestRun:
    """The longest run of the last month, and the furthest the next may go.

    One run much longer than anything recent is what the injury data flags,
    not the week's total. The block's own long runs count as they come, so a
    limit in week six is measured from week five rather than from today.
    """

    def __init__(self, detail: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS) -> None:
        """Start from the runs already on file."""
        self._cfg = cfg
        times = pd.to_datetime(detail['start_time_local'], errors='coerce')
        km = pd.to_numeric(detail['distance_m'], errors='coerce') / 1000.0
        keep = times.notna() & (km > 0)
        self._runs = [
            (when.date(), float(far))
            for when, far in zip(times[keep], km[keep], strict=True)
        ]

    def limit(self, week_start: dt.date) -> float | None:
        """The furthest one run of that week should go, in km.

        ``None`` when the month before it holds no run to measure from.
        """
        since = week_start - dt.timedelta(days=self._cfg.long_run_spike_days)
        recent = [km for day, km in self._runs if since <= day < week_start]
        if not recent:
            return None
        return max(recent) * (1.0 + self._cfg.long_run_spike_pct / 100.0)

    def plan(self, week_start: dt.date, sessions: list[Session]) -> None:
        """Count a planned week's longest run towards the weeks after it."""
        planned = [s.km for s in sessions if s.km]
        if planned:
            self._runs.append((week_start + dt.timedelta(days=6), max(planned)))


def threshold_detail(
    km: float, week_km: float, zone: tuple[float, float] | None, cfg: AnalysisConfig
) -> str:
    """A threshold run in words, its hard part held to a tenth of the week."""
    most = week_km * cfg.threshold_week_share
    if km <= most:
        return f'about {km:.1f} km{_pace(zone)}, inside an easy warm-up and cool-down'
    return f'{km:.1f} km in all: about {most:.1f} km{_pace(zone)}, the rest easy'


def interval_detail(
    km: float, week_km: float, zone: tuple[float, float] | None, cfg: AnalysisConfig
) -> str:
    """An interval session in words, with how much fast running it holds."""
    fast = min(km, week_km * cfg.interval_week_share)
    return (
        f'repetitions{_pace(zone)} with equal-time easy recoveries, about '
        f'{fast:.1f} km of fast running'
    )


def _threshold(km: float, week_km: float, zones: dict, cfg: AnalysisConfig) -> Session:
    return Session(
        'Threshold session',
        1,
        threshold_detail(km, week_km, zones.get('T'), cfg),
        'Controlled-hard: comfortably uncomfortable, held rather than raced.',
        'T',
        km,
        zones.get('T'),
    )


def _second_quality(
    distance_m: float,
    phase: str,
    km: float,
    week_km: float,
    zones: dict,
    cfg: AnalysisConfig,
) -> Session:
    if distance_m >= racetime.STANDARD_DISTANCES['half'] and phase == 'peak':
        return Session(
            'Race-pace session',
            1,
            f'about {km:.1f} km at marathon pace{_pace(zones.get("M"))}',
            'Rehearses the pace you intend to race at, so race day is a '
            'repeat rather than an experiment.',
            'M',
            km,
            zones.get('M'),
        )
    return Session(
        'Interval session',
        1,
        interval_detail(km, week_km, zones.get('I'), cfg),
        "The week's top end, run as short repeats rather than one long effort.",
        'I',
        None,
        zones.get('I'),
    )


def _long_run(distance_m: float, phase: str, km: float, zones: dict) -> Session:
    detail = f'about {km:.0f} km{_pace(zones.get("E"))}'
    note = (
        'The aerobic anchor of the week — slow enough that the last kilometre '
        'costs the same heart rate as the first.'
    )
    if distance_m >= racetime.STANDARD_DISTANCES['marathon'] and phase in (
        'build',
        'peak',
    ):
        detail += f', the last third at marathon pace{_pace(zones.get("M"))}'
        note = (
            'Long runs are where a marathon is decided. Finishing at race pace '
            'teaches the legs to hold it tired.'
        )
    return Session('Long easy run', 1, detail, note, 'E', km, zones.get('E'))


def _easy(km: float, count: int, zones: dict) -> Session:
    each = ' each' if count > 1 else ''
    return Session(
        'Easy run',
        count,
        f'about {km:.0f} km{each}{_pace(zones.get("E"))}',
        'These carry the volume. If they cost anything, they were run too fast.',
        'E',
        km,
        zones.get('E'),
    )


def _pace(zone: tuple[float, float] | None) -> str:
    return f' at {fmt.fmt_pace_range(zone[0], zone[1])}' if zone else ''


def _race_week_prediction(
    weeks: list[WeekProjection],
    trajectory: pd.DataFrame,
    distance_m: float,
    curve,
    cs_fit,
    volumes: list[float],
    shares: list[float],
    temp_c: float | None,
    endurance,
    durability,
    readiness,
    anchor_s: float | None,
    cfg: AnalysisConfig,
) -> racetime.RacePrediction | None:
    """The prediction for race week, with Tanda fed the block's own numbers."""
    if not weeks:
        return None
    final = weeks[-1]
    row = trajectory.iloc[len(weeks) - 1]
    return racetime.predict_time(
        final.vdot,
        distance_m,
        curve=curve,
        cs_fit=cs_fit,
        weekly_km=_window_volume(len(volumes) - 1, volumes, cfg),
        train_pace=_train_pace(final.vdot),
        sigma_vdot=float(row['sigma']),
        temp_c=temp_c,
        endurance=endurance,
        durability=durability,
        readiness=readiness,
        vdot_anchor_s=anchor_s,
        cfg=cfg,
    )


def _label(distance_m: float) -> str:
    for name, metres in racetime.STANDARD_DISTANCES.items():
        if abs(distance_m - metres) < 100.0:
            return {'5k': '5 km', '10k': '10 km', 'half': 'half marathon'}.get(
                name, 'marathon'
            )
    return f'{distance_m / 1000.0:g} km'


def _vdot_anchor_s(maximal: list[tuple[float, float]]) -> float | None:
    """Duration of the effort the fitness scale was anchored to, in seconds.

    ``fitness.calibrate`` shifts the whole VDOT series onto the *best* maximal
    effort, so that effort is what Daniels is standing on. Its duration is what
    prices how far Daniels has to reach to reach race day.
    """
    if not maximal:
        return None
    best = max(
        ((d, t) for d, t in maximal if d > 0 and t > 0),
        key=lambda e: zones_mod.vdot_from_effort(e[0], e[1]),
        default=None,
    )
    return float(best[1]) if best else None


def _readiness_for(
    index: int,
    volumes: list[float],
    detail: pd.DataFrame,
    distance_m: float,
    cfg: AnalysisConfig,
) -> durability_mod.Readiness:
    """Readiness as it stands in week ``index``, off the plan up to there.

    The volume behind a race run in week ``index`` is the plan's own trailing
    ``cfg.race_volume_window_weeks``, the same window Tanda's regression reads.
    Nothing beyond week ``index`` counts: a prediction for this week may not
    borrow mileage from a peak the athlete has not reached.
    """
    return durability_mod.assess_readiness(
        distance_m,
        _window_volume(index, volumes, cfg),
        _planned_longest_run_km(volumes[: index + 1], detail, cfg),
        cfg,
    )


def _window_volume(
    index: int, volumes: list[float], cfg: AnalysisConfig
) -> float | None:
    """Mean weekly distance over the window of weeks ending at ``index``."""
    if not volumes:
        return None
    start = max(0, index - cfg.race_volume_window_weeks + 1)
    return float(np.mean(volumes[start : index + 1]))


def _planned_longest_run_km(
    volumes: list[float], detail: pd.DataFrame, cfg: AnalysisConfig
) -> float | None:
    """The longest run the athlete will have done by the end of ``volumes``.

    Readiness is about the block as well as the history, so the answer is the
    longer of what they have already run and what the plan's biggest week so
    far builds to — capped, like every long run in this module, at
    ``cfg.race_long_run_cap_km``. Predicting a marathon off a history with no
    long runs, for a plan that contains twelve of them, would be pricing a
    shortfall the block is about to fix.
    """
    run = durability_mod.longest_run_km(detail)
    if volumes:
        planned = min(cfg.race_long_run_cap_km, max(volumes) * cfg.plan_long_run_share)
        run = planned if run is None else max(run, planned)
    return run


def _caveats(
    total_weeks: int,
    confidence: str,
    temp_c: float | None,
    rates: tuple[float, float] | None,
    maximal: list[tuple[float, float]],
    endurance,
    durability,
    cfg: AnalysisConfig,
) -> list[str]:
    out = []
    if total_weeks <= cfg.race_taper_weeks:
        out.append(
            f'Only {total_weeks} weeks to race day, which is a taper and '
            'nothing else. There is no time to build fitness that would show '
            'up on the day.'
        )
    if confidence == 'trend':
        out.append(
            'The impulse-response model did not validate out of sample, so the '
            'projection is a damped extrapolation of your recent trend.'
        )
    if confidence == 'insufficient':
        out.append(
            'Not enough history to project a trajectory, so fitness is held '
            'flat at its current estimate.'
        )
    if rates is None:
        out.append(
            'No TRIMP in the history, so planned volume could not be converted '
            'into training load; the projection does not respond to the plan.'
        )
    if not maximal:
        out.append(
            'No effort in the history was hard enough to count as maximal, so '
            'the fitness estimate is on its own heart-rate-derived scale rather '
            'than anchored to a known race pace. Run a time trial and every '
            'number here gets firmer.'
        )
    if temp_c is None:
        out.append(
            'Predicted on a flat course in temperate conditions. Hills and heat '
            'both cost time and neither is modelled here.'
        )
    if endurance is not None and endurance.confidence != 'fitted':
        out.append(
            'Your endurance profile — how much speed you lose per e-fold of '
            'duration — is partly the published average rather than yours. '
            f'{endurance.caveat}'
        )
    if durability is not None and durability.confidence != 'measured':
        out.append(
            f'Fewer than {cfg.durability_min_runs} runs of an hour or more with '
            'a usable decoupling reading, so your durability could not be '
            'measured and no durability adjustment was made. That is the '
            'adjustment that matters most over a long race.'
        )
    out.append(
        "The durability and readiness adjustments are this report's own "
        'model. The magnitudes they are sized against are published (Zanini '
        '2025; Nuuttila 2024; van Poppel et al.), but the coefficients turning '
        'them into a percentage of race pace are a modelling choice, not a '
        'fitted one.'
    )
    return out


# --- the goal ---------------------------------------------------------------


def assess_goal(
    weeks: list[WeekProjection],
    prediction: racetime.RacePrediction | None,
    goal_s: float | None,
    race_date: dt.date,
    today: dt.date,
    profile: AthleteProfile,
    windows: list[Window] | None = None,
    cfg: AnalysisConfig = DEFAULTS,
) -> GoalAssessment | None:
    """Rate the goal, and say what would have to change if it is out of reach.

    A probability on its own is not actionable, so the assessment also names the
    fitness gain the goal requires against the rate the literature says is
    possible — so an arithmetically impossible target is called impossible
    rather than handed a small probability — and says what this block *will*
    deliver instead.
    """
    if not weeks or prediction is None or not goal_s or goal_s <= 0:
        return None

    z = _Z.get(cfg.race_interval_pct, 1.2816)
    sigma = max(1e-6, (prediction.hi_s - prediction.lo_s) / (2.0 * z))
    probability = float(_phi((goal_s - prediction.time_s) / sigma))
    verdict, tier = next(
        (name, t) for floor, name, t in _VERDICTS if probability >= floor
    )

    required = _vdot_for_time(goal_s, prediction.distance_m)
    current = float(profile.vdot)
    horizon = max(1, len(weeks))
    required_gain = (required - current) / horizon if required else None
    achievable_date = _achievable_date(required, current, today, cfg)

    gaps, suggestions = _gap_analysis(
        weeks, prediction, goal_s, required, required_gain, windows, cfg
    )
    return GoalAssessment(
        goal_s=float(goal_s),
        goal_pace_s_per_km=float(goal_s / (prediction.distance_m / 1000.0)),
        probability=probability,
        verdict=verdict,
        tier=tier,
        required_vdot=required,
        required_gain_per_week=required_gain,
        max_plausible_gain_per_week=cfg.race_max_vdot_gain_per_week,
        achievable_time_s=float(prediction.time_s),
        achievable_date=achievable_date,
        gaps=gaps,
        suggestions=suggestions,
    )


def _vdot_for_time(goal_s: float, distance_m: float) -> float | None:
    """The fitness a target time asks for. Monotone, so a bisection suffices."""
    low, high = 20.0, 90.0
    if racetime.time_at_vdot(high, distance_m) is None:
        return None
    for _ in range(60):
        mid = (low + high) / 2.0
        predicted = racetime.time_at_vdot(mid, distance_m)
        if predicted is None:
            return None
        if predicted > goal_s:
            low = mid
        else:
            high = mid
    return float((low + high) / 2.0)


def _achievable_date(
    required: float | None, current: float, today: dt.date, cfg: AnalysisConfig
) -> dt.date | None:
    if required is None or required <= current:
        return today
    weeks_needed = (required - current) / cfg.race_max_vdot_gain_per_week
    if weeks_needed > _MAX_ACHIEVABLE_WEEKS:
        return None
    return today + dt.timedelta(weeks=math.ceil(weeks_needed))


def _gap_analysis(
    weeks: list[WeekProjection],
    prediction: racetime.RacePrediction,
    goal_s: float,
    required: float | None,
    required_gain: float | None,
    windows: list[Window] | None,
    cfg: AnalysisConfig,
) -> tuple[list[str], list[str]]:
    """What the shortfall is made of, and what to do about it."""
    gaps: list[str] = []
    suggestions: list[str] = []
    shortfall = prediction.time_s - goal_s
    if shortfall <= 0:
        return gaps, suggestions

    gaps.append(
        f'This block projects {fmt.fmt_duration(prediction.time_s)}, which is '
        f'{fmt.fmt_duration(shortfall)} outside the goal.'
    )
    if required_gain is not None and required_gain > cfg.race_max_vdot_gain_per_week:
        gaps.append(
            f'Hitting it needs {required_gain:.2f} VDOT a week for '
            f'{len(weeks)} weeks. The fastest rate the literature supports for '
            f'a trained runner is about {cfg.race_max_vdot_gain_per_week:.2f}, '
            'so this is not a matter of training harder.'
        )
        suggestions.append(
            'Pick a later race, or a goal this block can actually reach.'
        )
    away = [w for w in weeks if w.inactive]
    if away:
        gaps.append(
            f'{len(away)} of the {len(weeks)} weeks are time off. That is '
            'fitness the block never gets to build, and some of what you have '
            'now will be lost while you are away.'
        )
        suggestions.append(
            'If any of the time off can move, moving it earlier in the block '
            'costs less than losing the weeks nearest the race.'
        )
    if weeks[-1].volume_km and weeks[0].volume_km:
        suggestions.append(
            'Volume is the lever with the most left in it: the plan already '
            'ramps as fast as the 10% rule allows, so more weeks, not bigger '
            'ones, is what buys fitness here.'
        )
    return gaps, suggestions


def _phi(x: float) -> float:
    """Standard normal CDF."""
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))
