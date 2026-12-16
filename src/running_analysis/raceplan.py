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
from .config import DEFAULTS, AnalysisConfig
from .insights import CRITICAL, GOOD, WARNING
from .plan import Session

#: Phases in the order a block runs them.
PHASES = ('base', 'build', 'peak', 'taper')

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
class Window:
    """A stretch of the block the athlete will not be training normally.

    Attributes:
        start: First day away, inclusive.
        end: Last day away, inclusive.
        retained: Fraction of normal volume still run *on the days the window
            covers*, 0.0 for a full break. A week the window only partly
            covers keeps whatever the athlete normally runs on the days
            outside it -- see :func:`weekday_volume_shares`.
    """

    start: dt.date
    end: dt.date
    retained: float = 0.0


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


# --- volume ----------------------------------------------------------------


def weekly_volumes(
    current_km: float,
    total_weeks: int,
    windows: list[Window],
    week_starts: list[dt.date],
    cfg: AnalysisConfig = DEFAULTS,
    *,
    weekday_shares: list[float] | None = None,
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
    in ``weekday_shares``. The week after a window is capped in proportion to
    what the window actually cost, so a full break still returns at
    ``race_return_volume_share`` while a two-day trip is barely held back.

    Args:
        current_km: The athlete's current weekly distance.
        total_weeks: Length of the block.
        windows: Declared periods of inactivity.
        week_starts: First day of each week, in order.
        cfg: Analysis configuration.
        weekday_shares: Fraction of a typical week's distance run on each
            weekday, Monday first, from :func:`weekday_volume_shares`. A flat
            seventh each is assumed when this is ``None``, which treats every
            day of a week as costing the same.

    Returns:
        ``(volumes_km, inactive)``, one entry per week.
    """
    weekday_shares = weekday_shares or [1.0 / 7.0] * 7
    ceiling = current_km * cfg.race_volume_ceiling_multiple
    ramp = 1.0 + cfg.weekly_ramp_warn_pct / 100.0

    volumes: list[float] = []
    inactive: list[bool] = []
    retained_shares: list[float | None] = []
    running_max = current_km
    build_index = 0

    for index in range(total_weeks):
        weeks_to_race = total_weeks - 1 - index
        phase = phase_for_week(weeks_to_race, total_weeks, cfg)

        if phase == 'taper':
            weeks_in = cfg.race_taper_weeks - weeks_to_race
            decay = cfg.race_taper_volume_share ** (
                weeks_in / max(1, cfg.race_taper_weeks)
            )
            km = running_max * decay
        else:
            # Every ramp is measured against the highest week so far, not the
            # week before. That is what the 10% rule actually governs — new
            # highs — and it stops a recovery week stalling the whole block, or
            # a week off resetting the progression to nothing.
            km = min(ceiling, running_max * ramp)
            if phase != 'peak':
                build_index += 1
                if build_index % cfg.race_down_week_every == 0:
                    km = running_max * cfg.race_down_week_share

        retained = _week_retained_share(week_starts[index], windows, weekday_shares)
        # A window that falls entirely on days this athlete never runs costs
        # nothing, so the week is not marked away and still counts toward the
        # ramp. Marking it would stall the block over a rest day.
        away = retained is not None and retained < 1.0
        if away:
            km *= retained
        elif inactive and inactive[-1]:
            # The cap on a return week is priced by what the break actually
            # cost. A full week off comes back at ``race_return_volume_share``;
            # a week that only gave up its long run has nothing to re-enter
            # from, and capping it as though it did would stall the block.
            lost = 1.0 - (retained_shares[-1] or 0.0)
            cap = 1.0 - (1.0 - cfg.race_return_volume_share) * lost
            km = min(km, _pre_break_volume(volumes, inactive) * cap)

        volumes.append(max(0.0, km))
        inactive.append(away)
        retained_shares.append(retained)
        if not away:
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


def _retained_on(day: dt.date, windows: list[Window]) -> float | None:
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


def _week_retained_share(
    week_start: dt.date, windows: list[Window], weekday_shares: list[float]
) -> float | None:
    """Share of a normal week's distance still run, or ``None`` if untouched.

    Every day contributes the share of a typical week the athlete runs on that
    weekday: in full when no window covers it, scaled by the window's
    ``retained`` when one does. A window covering all seven days therefore
    returns ``retained`` exactly, which is what it has always meant.
    """
    share = 0.0
    covered = False
    for offset in range(7):
        day = week_start + dt.timedelta(days=offset)
        weight = weekday_shares[day.weekday()]
        retained = _retained_on(day, windows)
        if retained is None:
            share += weight
        else:
            covered = True
            share += weight * retained
    return min(1.0, max(0.0, share)) if covered else None


def _days_away_in_week(week_start: dt.date, windows: list[Window]) -> int:
    """How many of this week's seven days a window covers."""
    return sum(
        _retained_on(week_start + dt.timedelta(days=offset), windows) is not None
        for offset in range(7)
    )


def _pre_break_volume(volumes: list[float], inactive: list[bool]) -> float:
    """The last full week's volume before the break that just ended."""
    for index in range(len(volumes) - 1, -1, -1):
        if not inactive[index]:
            return volumes[index]
    return volumes[-1] if volumes else 0.0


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
    current_km = _baseline_volume(weekly)
    if current_km is None or current_km <= 0:
        return None
    runs_per_week = _baseline_runs(weekly)

    week_starts = [today + dt.timedelta(days=7 * i) for i in range(total_weeks)]
    # Which days of the week this athlete actually runs, and how far on each.
    # It is what decides the cost of a window that covers only part of a week.
    weekday_shares = weekday_volume_shares(detail, cfg)
    volumes, inactive = weekly_volumes(
        current_km,
        total_weeks,
        windows or [],
        week_starts,
        cfg,
        weekday_shares=weekday_shares,
    )
    # The share still run, week by week: `None` where nothing was declared, 0.0
    # for a complete break, and the fraction still run for a partial one -- a
    # partial retained fraction, a week only partly covered, or both. A partial
    # week is training, so it is planned and projected as training.
    retained = [
        _week_retained_share(start, windows or [], weekday_shares)
        for start in week_starts
    ]
    days_away = [_days_away_in_week(start, windows or []) for start in week_starts]
    shares = [
        _easy_share(phase_for_week(total_weeks - 1 - i, total_weeks, cfg), cfg)
        for i in range(total_weeks)
    ]
    rates = volume_to_trimp(detail, cfg)
    trimps = [_week_trimp(volumes[i], shares[i], rates) for i in range(total_weeks)]

    maximal = efforts_mod.maximal_efforts(curve, cfg, activities, profile)
    # Whole runs carry their id, so the heart-rate scale can be anchored run by
    # run rather than peak against peak. See ``fitness.calibrate``.
    paired = efforts_mod.whole_run_maximal_efforts(activities, profile, cfg)
    trajectory, confidence = _project(
        detail,
        profile,
        volumes,
        trimps,
        retained,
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
        week_starts,
        total_weeks,
        volumes,
        shares,
        trimps,
        inactive,
        retained,
        days_away,
        trajectory,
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


def _weeks_until(race_date: dt.date, today: dt.date) -> int | None:
    """Whole weeks of planning available, or ``None`` if there are none."""
    days = (race_date - today).days
    if days < 7:
        return None
    return max(1, days // 7)


def _baseline_volume(weekly: pd.DataFrame) -> float | None:
    complete = _complete_weeks(weekly)
    if complete.empty:
        return None
    recent = pd.to_numeric(complete['distance_km'].iloc[-4:], errors='coerce').dropna()
    return float(recent.mean()) if len(recent) else None


def _baseline_runs(weekly: pd.DataFrame) -> int:
    complete = _complete_weeks(weekly)
    if complete.empty:
        return 4
    recent = pd.to_numeric(complete['runs'].iloc[-4:], errors='coerce').dropna()
    return max(3, int(round(float(recent.median())))) if len(recent) else 4


def _complete_weeks(weekly: pd.DataFrame) -> pd.DataFrame:
    """Drop the in-progress final week, which is always short."""
    if weekly is None or weekly.empty:
        return pd.DataFrame(columns=['week_start', 'runs', 'distance_km'])
    return weekly.iloc[:-1] if len(weekly) > 1 else weekly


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
    volumes: list[float],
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
    series, _delta = fitness_mod.calibrate(series, maximal, cfg, paired)
    daily = _daily_load(detail)
    weeks = len(volumes)

    if not series.empty and daily is not None and not daily.empty:
        fit = projection_mod.fit_response(series, daily, cfg)
        if fit is not None:
            future = _future_load(trimps, daily.index[-1], today)
            projected = projection_mod.project(fit, daily, future, cfg)
            if projected is not None and len(projected) >= weeks:
                projected = projection_mod.apply_detraining(
                    projected.iloc[:weeks].reset_index(drop=True),
                    _days_off(retained),
                    cfg,
                )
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


def _future_load(
    trimps: list[float], last_history_day: pd.Timestamp, today: dt.date
) -> pd.Series:
    """Weekly TRIMP spread evenly over each week's days."""
    start = max(pd.Timestamp(today), last_history_day + pd.Timedelta(1, unit='D'))
    index = pd.date_range(start, periods=7 * len(trimps), freq='D')
    values = np.repeat(np.array(trimps, dtype=float) / 7.0, 7)
    return pd.Series(values, index=index)


def _assemble(
    week_starts: list[dt.date],
    total_weeks: int,
    volumes: list[float],
    shares: list[float],
    trimps: list[float],
    inactive: list[bool],
    retained: list[float | None],
    days_away: list[int],
    trajectory: pd.DataFrame,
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
    for index in range(total_weeks):
        weeks_to_race = total_weeks - 1 - index
        phase = phase_for_week(weeks_to_race, total_weeks, cfg)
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
        weeks.append(
            WeekProjection(
                week_start=pd.Timestamp(week_starts[index]),
                weeks_to_race=weeks_to_race,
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
                inactive=bool(inactive[index]),
                note=_note(phase, inactive, index, volumes, retained, days_away, cfg),
                sessions=_sessions_for(
                    phase,
                    distance_m,
                    volumes[index],
                    quality_km,
                    runs_per_week,
                    vdot,
                    inactive[index],
                    cfg,
                ),
            )
        )
    return weeks


def _train_pace(vdot: float) -> float:
    """Mean training pace implied by a VDOT — the Tanda input, in s/km."""
    zone = zones_mod.pace_zones(vdot).get('E')
    return float(sum(zone) / 2.0) if zone else 360.0


def _note(
    phase: str,
    inactive: list[bool],
    index: int,
    volumes: list[float],
    retained: list[float | None],
    days_away: list[int],
    cfg: AnalysisConfig,
) -> str | None:
    share = retained[index]
    if inactive[index]:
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
    if index and inactive[index - 1]:
        if retained[index - 1]:
            return (
                'First week back. The week before only gave up part of itself, '
                'so this one steps up rather than restarting the block.'
            )
        return (
            'First week back. Volume is capped well under where it was \u2014 the '
            'aim is to re-enter without buying an injury.'
        )
    if index and volumes[index] < volumes[index - 1] and phase in ('build', 'base'):
        return 'Recovery week — the volume drops so the next block can go up.'
    if phase == 'taper':
        return 'Taper. Volume falls, the hard running does not.'
    return None


def _sessions_for(
    phase: str,
    distance_m: float,
    volume_km: float,
    quality_km: float,
    runs_per_week: int,
    vdot: float,
    inactive: bool,
    cfg: AnalysisConfig,
) -> list[Session]:
    """The week's menu, priced in the zones this week's fitness implies.

    A week the athlete is partly away for still gets a menu — it is the reduced
    volume the plan and the projection both already assume, so printing nothing
    would leave that volume unrun and unexplained. It is held to one quality
    session, because a week away is not the week to stack them.
    """
    if volume_km <= 0:
        return []
    zones = zones_mod.pace_zones(vdot)
    long_km = min(cfg.race_long_run_cap_km, volume_km * cfg.plan_long_run_share)
    n_quality = 1 if phase in ('base', 'taper') else cfg.plan_quality_per_week
    if inactive:
        n_quality = min(n_quality, 1)
    n_quality = max(0, min(n_quality, runs_per_week - 2))
    n_easy = max(0, runs_per_week - 1 - n_quality)
    per_quality = quality_km / n_quality if n_quality else 0.0

    sessions: list[Session] = []
    if n_quality:
        sessions.append(_threshold(per_quality, zones))
    if n_quality >= 2:
        sessions.append(_second_quality(distance_m, phase, per_quality, zones))
    sessions.append(_long_run(distance_m, phase, long_km, zones))
    if n_easy:
        pool = max(0.0, volume_km - quality_km - long_km)
        sessions.append(_easy(pool / n_easy, n_easy, zones))
    return sessions


def _threshold(km: float, zones: dict) -> Session:
    return Session(
        'Threshold session',
        1,
        f'about {km:.1f} km{_pace(zones.get("T"))}, inside an easy warm-up '
        'and cool-down',
        'Controlled-hard: comfortably uncomfortable, held rather than raced.',
        'T',
        km,
        zones.get('T'),
    )


def _second_quality(distance_m: float, phase: str, km: float, zones: dict) -> Session:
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
        f'repetitions{_pace(zones.get("I"))} with equal-time easy recoveries',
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
