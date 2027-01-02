"""Narrative insights: turn the metric frames into ranked, actionable findings.

Every builder here answers one question about the training, returns ``None``
when the data cannot support an answer, and carries its own confidence tier so
the report never states a contested number as fact. Thresholds all live in
``AnalysisConfig``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import formatting as fmt
from .athlete import AthleteProfile
from .config import DEFAULTS, AnalysisConfig
from .environment import temp_slowdown_pct

GOOD = 'good'
WARNING = 'warning'
CRITICAL = 'critical'
NEUTRAL = 'neutral'


@dataclass(frozen=True)
class Insight:
    """One finding about the athlete's training.

    Attributes:
        key: Stable identifier for the finding.
        title: Short headline, sentence case.
        detail: One to three sentences with the numbers behind the headline.
            Shown in Details, never on the main screen.
        action: What to do about it, or ``None`` when nothing is called for.
            For a ``warning``/``critical`` finding this is something to do on
            a run in the coming week, said in one short plain sentence,
            because the dashboard lists it under "change this week".
        tier: ``good`` / ``warning`` / ``critical`` / ``neutral``.
        confidence: ``observed`` (measured), ``exploratory`` or ``descriptive``
            (model-dependent, per the design spec's contested-metric rule).
        summary: The finding's primary text: one plain sentence of at most
            ``cfg.dashboard_max_words`` words, free of jargon, that the
            dashboard shows as the "because" beside the action. ``None``
            means the title says it.
    """

    key: str
    title: str
    detail: str
    action: str | None
    tier: str
    confidence: str = 'observed'
    summary: str | None = None


def _times(detail: pd.DataFrame) -> pd.Series:
    return pd.to_datetime(detail['start_time_local'], errors='coerce')


def _window(detail: pd.DataFrame, days: float, end: pd.Timestamp) -> pd.DataFrame:
    t = _times(detail)
    start = end - pd.Timedelta(days, unit='D')
    return detail[(t > start) & (t <= end)]


def _last_time(detail: pd.DataFrame) -> pd.Timestamp | None:
    if detail.empty:
        return None
    t = _times(detail).dropna()
    return None if t.empty else t.max()


def _mean(series: pd.Series) -> float | None:
    values = pd.to_numeric(series, errors='coerce').dropna()
    return float(values.mean()) if len(values) else None


def _pct_change(new: float | None, old: float | None) -> float | None:
    if new is None or old is None or old == 0:
        return None
    return (new - old) / abs(old) * 100.0


# --- aggregates shared by the narrative and the charts -----------------------


def weekly_summary(detail: pd.DataFrame) -> pd.DataFrame:
    """Aggregate the run detail frame into ISO weeks.

    Returns:
        Frame with ``week_start``, ``runs``, ``distance_km``, ``duration_s``,
        ``trimp``, ``easy_share`` (fraction of zone-classified time that was
        easy), sorted chronologically. Empty when there is nothing to group.
    """
    columns = [
        'week_start',
        'runs',
        'distance_km',
        'duration_s',
        'trimp',
        'easy_share',
    ]
    if detail.empty:
        return pd.DataFrame(columns=columns)
    df = detail.copy()
    df['week_start'] = _times(df).dt.to_period('W').dt.start_time
    # coerced once for the whole history, not once per week: this runs several
    # times per analysis
    amounts = {
        name: np.nan_to_num(pd.to_numeric(df[name], errors='coerce').to_numpy(float))
        for name in (
            'distance_m',
            'duration_s',
            'trimp',
            'easy_s',
            'moderate_s',
            'hard_s',
        )
    }
    amounts['zoned_s'] = amounts['easy_s'] + amounts['moderate_s'] + amounts['hard_s']
    rows = []
    for week, index in df.groupby('week_start').indices.items():
        if pd.isna(week):
            continue
        total = {name: float(values[index].sum()) for name, values in amounts.items()}
        zoned = total['zoned_s']
        rows.append(
            {
                'week_start': pd.Timestamp(week),
                'runs': len(index),
                'distance_km': total['distance_m'] / 1000.0,
                'duration_s': total['duration_s'],
                'trimp': total['trimp'],
                'easy_share': total['easy_s'] / zoned if zoned > 0 else None,
            }
        )
    return pd.DataFrame(rows, columns=columns).sort_values('week_start')


def intensity_shares(detail: pd.DataFrame) -> dict[str, float]:
    """Fraction of zone-classified run time spent easy / moderate / hard.

    Returns:
        ``{'easy': f, 'moderate': f, 'hard': f}`` summing to 1, or ``{}`` when
        no run carried HR zone time.
    """
    if detail.empty:
        return {}
    totals = {
        key: float(pd.to_numeric(detail[f'{key}_s'], errors='coerce').dropna().sum())
        for key in ('easy', 'moderate', 'hard')
    }
    total = sum(totals.values())
    if total <= 0:
        return {}
    return {key: value / total for key, value in totals.items()}


def zone_totals(detail: pd.DataFrame) -> dict[str, float]:
    """Total seconds spent in each %HR-reserve zone across every run.

    Returns:
        Zone name -> seconds, dropping zones with no time. ``{}`` when no run
        carried HR data.
    """
    if detail.empty:
        return {}
    out = {}
    for name in ('Z1', 'Z2', 'Z3', 'Z4', 'Z5'):
        column = f'{name.lower()}_s'
        if column not in detail:
            continue
        total = float(pd.to_numeric(detail[column], errors='coerce').dropna().sum())
        if total > 0:
            out[name] = total
    return out


# --- insight builders --------------------------------------------------------


def _form_insight(
    training_load: dict[str, pd.DataFrame], cfg: AnalysisConfig
) -> Insight | None:
    ff = training_load.get('fitness_fatigue')
    if ff is None or ff.empty or 'performance' not in ff:
        return None
    latest = ff.iloc[-1]
    week_ago = ff.iloc[-8] if len(ff) >= 8 else ff.iloc[0]
    form = float(latest['performance'])
    delta = form - float(week_ago['performance'])
    rising = delta > 0
    if form >= 0 and rising:
        tier, title = GOOD, 'Fresh and getting fresher'
    elif form >= 0:
        tier, title = NEUTRAL, 'Fresh, but fatigue is building'
    elif rising:
        tier, title = NEUTRAL, 'Carrying fatigue, recovering'
    else:
        tier, title = WARNING, 'Fatigue is outrunning fitness'
    detail = (
        f'Banister form (fitness − 2×fatigue) sits at {form:,.0f} and has moved '
        f'{delta:+,.0f} over the last week, on a fitness of '
        f'{float(latest["fitness"]):,.0f} against a fatigue of '
        f'{float(latest["fatigue"]):,.0f}.'
    )
    action = (
        'Take two genuinely easy days before your next hard session.'
        if tier == WARNING
        else 'Fitness is the number to grow here — add volume before intensity.'
        if tier == GOOD
        else None
    )
    summary = (
        'Recent fatigue is ahead of your fitness, so expect flat legs.'
        if tier == WARNING
        else None
    )
    return Insight('form', title, detail, action, tier, 'descriptive', summary)


def _acwr_insight(
    training_load: dict[str, pd.DataFrame], cfg: AnalysisConfig
) -> Insight | None:
    acwr = training_load.get('acwr')
    if acwr is None or acwr.empty or 'acwr' not in acwr:
        return None
    series = pd.to_numeric(acwr['acwr'], errors='coerce').dropna()
    if series.empty:
        return None
    value = float(series.iloc[-1])
    low, high = cfg.acwr_sweet_low, cfg.acwr_sweet_high
    if value > high:
        tier = WARNING
        title = 'Acute load is running ahead of your base'
        action = (
            'Keep this week no bigger than a normal week, and skip any extra '
            'hard session.'
        )
    elif value < low:
        tier = NEUTRAL
        title = 'Load has eased off your recent base'
        action = (
            'If this is not a deliberate taper, one extra easy run per week '
            'brings the ratio back into the 0.8–1.3 band.'
        )
    else:
        tier = GOOD
        title = 'Load progression is in the sweet spot'
        action = None
    detail = (
        f'The EWMA acute:chronic workload ratio is {value:.2f} '
        f'(reference band {low:.1f}–{high:.1f}), with acute at '
        f'{float(acwr["acute"].iloc[-1]):,.0f} and chronic at '
        f'{float(acwr["chronic"].iloc[-1]):,.0f}.'
    )
    summary = (
        f'Your training load is climbing fast — {value:.1f}× your usual.'
        if tier == WARNING
        else None
    )
    return Insight('acwr', title, detail, action, tier, 'exploratory', summary)


def _perf_trend_insight(detail: pd.DataFrame, cfg: AnalysisConfig) -> Insight | None:
    scored = detail[detail['perf_index'].notna()]
    n = cfg.trend_window_runs
    if len(scored) < 2 * n:
        return None
    recent = _mean(scored['perf_index'].iloc[-n:])
    prior = _mean(scored['perf_index'].iloc[-2 * n : -n])
    change = _pct_change(recent, prior)
    if change is None:
        return None
    if change >= 2.0:
        tier, title = GOOD, 'Aerobic performance is trending up'
    elif change <= -2.0:
        tier, title = WARNING, 'Aerobic performance is trending down'
    else:
        tier, title = NEUTRAL, 'Aerobic performance is holding steady'
    detail_text = (
        f'Performance index — grade- and heat-neutralised speed per unit of HR '
        f'reserve — averaged {recent:.2f} over the last {n} scored runs against '
        f'{prior:.2f} over the {n} before that ({change:+.1f}%).'
    )
    action = (
        'Keep this week easy, and look at sleep and heat before changing the plan.'
        if tier == WARNING
        else 'Whatever the last block was, it worked; repeat its shape before '
        'escalating.'
        if tier == GOOD
        else None
    )
    summary = (
        f'Your fitness score fell {abs(change):.0f}% over your last {n} runs.'
        if tier == WARNING
        else None
    )
    return Insight('perf_trend', title, detail_text, action, tier, 'observed', summary)


def _volume_insight(detail: pd.DataFrame, cfg: AnalysisConfig) -> Insight | None:
    weekly = weekly_summary(detail)
    if len(weekly) < 3:
        return None
    complete = weekly.iloc[:-1]  # the trailing week is usually partial
    latest = complete.iloc[-1]
    baseline = _mean(complete['distance_km'].iloc[-5:-1])
    km = float(latest['distance_km'])
    ramp = _pct_change(km, baseline)
    if ramp is not None and ramp > cfg.weekly_ramp_warn_pct:
        tier = WARNING
        title = 'Volume stepped up faster than the 10% guideline'
        action = "Repeat last week's distance rather than adding to it."

    elif ramp is not None and ramp < -cfg.weekly_ramp_warn_pct:
        tier = NEUTRAL
        title = 'Volume dropped off the recent baseline'
        action = 'Return to the four-week average before chasing pace again.'
    else:
        tier = GOOD
        title = 'Volume is progressing steadily'
        action = None
    detail_text = (
        f'The last complete week ({fmt.fmt_date(latest["week_start"])}) covered '
        f'{km:.1f} km across {int(latest["runs"])} runs, against a four-week '
        f'average of {baseline:.1f} km.'
        if baseline is not None
        else f'The last complete week covered {km:.1f} km across '
        f'{int(latest["runs"])} runs.'
    )
    if ramp is not None:
        detail_text += f' That is {ramp:+.0f}% week-on-week.'
    summary = (
        f'Last week was {ramp:+.0f}% on your four-week average, past the '
        f'{cfg.weekly_ramp_warn_pct:.0f}% guideline.'
        if tier == WARNING
        else None
    )
    return Insight('volume', title, detail_text, action, tier, 'observed', summary)


def _intensity_insight(detail: pd.DataFrame, cfg: AnalysisConfig) -> Insight | None:
    end = _last_time(detail)
    if end is None:
        return None
    recent = _window(detail, 28, end)
    shares = intensity_shares(recent) or intensity_shares(detail)
    if not shares:
        return None
    easy, moderate, hard = shares['easy'], shares['moderate'], shares['hard']
    target = cfg.easy_share_target
    if moderate >= cfg.grey_zone_share_warn and easy < target:
        tier = WARNING
        title = 'Too much time in the moderate grey zone'
        action = (
            'Slow your easy runs right down, and keep the hard days genuinely hard.'
        )
    elif easy >= target:
        tier = GOOD
        title = 'Intensity distribution matches the 80/20 model'
        action = None
    else:
        tier = NEUTRAL
        title = 'Easy time is below the 80/20 target'
        action = (
            f'Easy time is {easy * 100:.0f}% against a {target * 100:.0f}% '
            'target — the cheapest fix is slowing the recovery runs.'
        )
    detail_text = (
        f'Over the last 28 days, {easy * 100:.0f}% of HR-classified run time was '
        f'easy (Z1–Z2), {moderate * 100:.0f}% moderate (Z3) and '
        f'{hard * 100:.0f}% hard (Z4–Z5).'
    )
    summary = (
        f'{moderate * 100:.0f}% of your running sat in the moderate middle zone.'
        if tier == WARNING
        else None
    )
    return Insight('intensity', title, detail_text, action, tier, 'observed', summary)


def _easy_pace_insight(
    detail: pd.DataFrame, profile: AthleteProfile, cfg: AnalysisConfig
) -> Insight | None:
    """Whether runs that were not hard sessions were kept easy, by heart rate."""
    zone = (profile.pace_zones or {}).get('E')
    limit = profile.easy_hr_limit(cfg)
    end = _last_time(detail)
    if not zone or limit is None or end is None or 'settled_hr' not in detail:
        return None
    recent = _window(detail, 28, end)
    settled = pd.to_numeric(recent['settled_hr'], errors='coerce')
    total = recent[['easy_s', 'moderate_s', 'hard_s']].sum(axis=1)
    not_hard = (total > 0) & (recent['hard_s'] < cfg.readout_hard_share * total)
    settled = settled[not_hard & settled.notna()]
    if len(settled) < 3:
        return None
    over = int((settled > limit).sum())
    ceiling = profile.easy_ceiling
    detail_text = (
        f'Over the last 28 days, heart rate settled above your easy ceiling of '
        f'{ceiling:.0f} bpm on {over} of {len(settled)} runs that were not hard '
        f'sessions, allowing {cfg.easy_hr_tolerance_bpm:.0f} bpm for day-to-day '
        'variation.'
    )
    if over / len(settled) >= 0.5:
        tier = WARNING
        title = 'Easy runs are being run too hard'
        action = (
            f'Keep easy days under {ceiling:.0f} bpm. That is usually '
            f'{fmt.fmt_pace(zone[0])} or slower for you.'
        )
        summary = (
            f'{over} of your last {len(settled)} easier runs settled above your '
            'easy heart rate.'
        )
    else:
        tier = GOOD
        title = 'Easy-day discipline is holding'
        action = summary = None
    return Insight('easy_pace', title, detail_text, action, tier, 'observed', summary)


def _durability_insight(detail: pd.DataFrame, cfg: AnalysisConfig) -> Insight | None:
    duration = pd.to_numeric(detail['duration_s'], errors='coerce')
    decoupling = pd.to_numeric(detail['decoupling_pct'], errors='coerce')
    drift = pd.to_numeric(detail['hr_drift_pct'], errors='coerce')
    long_runs = (duration >= cfg.long_run_min_s) & decoupling.notna()
    if long_runs.sum() < 3:
        return None
    median = float(decoupling[long_runs].median())
    if not math.isfinite(median):
        return None
    threshold = cfg.decoupling_threshold_pct
    if median <= threshold:
        tier = GOOD
        title = 'Aerobic durability is solid on long runs'
        action = None
    else:
        tier = WARNING
        title = 'Long runs decouple more than they should'
        action = (
            'Run the long run at a conversational pace, and take fuel from '
            'about an hour in.'
        )
    detail_text = (
        f'Across {int(long_runs.sum())} runs of an hour or more, median aerobic '
        f'decoupling (first vs second half efficiency) is {median:.1f}% against '
        f'the {threshold:.0f}% reference; median HR drift is '
        f'{float(drift[long_runs].median()):.1f}%.'
    )
    summary = (
        'Your long runs lose efficiency in the second half.'
        if tier == WARNING
        else None
    )
    return Insight('durability', title, detail_text, action, tier, 'observed', summary)


def _efficiency_insight(detail: pd.DataFrame, cfg: AnalysisConfig) -> Insight | None:
    ef = detail[detail['ef'].notna()]
    n = cfg.trend_window_runs
    if len(ef) < 2 * n:
        return None
    recent = _mean(ef['ef'].iloc[-n:])
    prior = _mean(ef['ef'].iloc[-2 * n : -n])
    change = _pct_change(recent, prior)
    if change is None:
        return None
    if change >= 2.0:
        tier, title = GOOD, 'Running economy is improving'
    elif change <= -2.0:
        tier, title = WARNING, 'Running economy has slipped'
    else:
        tier, title = NEUTRAL, 'Running economy is stable'
    detail_text = (
        f'Efficiency factor — flat-equivalent metres per minute per heartbeat — '
        f'averaged {recent:.3f} over the last {n} runs against {prior:.3f} before '
        f'that ({change:+.1f}%).'
    )
    action = (
        'Keep the easy volume steady and add strides to one easy run.'
        if tier == WARNING
        else None
    )
    summary = (
        f'Your aerobic efficiency slipped {abs(change):.0f}% over your last {n} runs.'
        if tier == WARNING
        else None
    )
    return Insight('efficiency', title, detail_text, action, tier, 'observed', summary)


def _pacing_insight(detail: pd.DataFrame, cfg: AnalysisConfig) -> Insight | None:
    known = detail[detail['pacing'].isin(['negative', 'even', 'positive'])]
    if len(known) < 5:
        return None
    counts = known['pacing'].value_counts()
    positive = int(counts.get('positive', 0))
    share = positive / len(known)
    detail_text = (
        f'Of {len(known)} runs with usable pacing data, '
        f'{int(counts.get("negative", 0))} '
        f'were negative-split, {int(counts.get("even", 0))} even and {positive} '
        f'positive (faded in the second half).'
    )
    if share >= 0.4:
        tier = WARNING
        title = 'You fade in the back half more often than not'
        action = 'Start the first kilometre 10–15 s/km slower than you mean to finish.'
    else:
        tier = GOOD
        title = 'Pacing control is good'
        action = None
    summary = (
        f'{positive} of your last {len(known)} runs slowed down in the second half.'
        if tier == WARNING
        else None
    )
    return Insight('pacing', title, detail_text, action, tier, 'observed', summary)


def _heat_insight(detail: pd.DataFrame, cfg: AnalysisConfig) -> Insight | None:
    temps = pd.to_numeric(detail['temperature_c'], errors='coerce').dropna()
    if len(temps) < 5:
        return None
    median_temp = float(temps.median())
    slowdown = temp_slowdown_pct(median_temp, cfg)
    if slowdown <= 0:
        return Insight(
            'heat',
            'Conditions are close to neutral',
            f'Median run temperature is {median_temp:.0f}°C, at or below the '
            f'{cfg.temp_opt_c:.0f}°C reference, so no heat correction is applied.',
            None,
            GOOD,
        )
    pace = pd.to_numeric(detail['avg_pace_s_per_km'], errors='coerce').dropna()
    penalty_s = float(pace.median()) * slowdown / 100.0 if len(pace) else None
    detail_text = (
        f'Median run temperature is {median_temp:.0f}°C — a {slowdown:.1f}% pace '
        f'penalty against the {cfg.temp_opt_c:.0f}°C reference'
    )
    if penalty_s is not None:
        detail_text += (
            f' — roughly {penalty_s:.0f} s/km of your pace at your median '
            'effort. Every performance number in this report is already '
            'corrected for it.'
        )
    else:
        detail_text += '. Performance numbers are already corrected for it.'
    return Insight(
        'heat',
        'Heat, not fitness, explains most of the raw pace',
        detail_text,
        'Judge sessions by HR and by the neutralised performance index, and '
        'set race pace off cool-weather efforts only.',
        NEUTRAL,
    )


def _resting_hr_insight(
    wellness: pd.DataFrame, detail: pd.DataFrame, cfg: AnalysisConfig
) -> Insight | None:
    if wellness is None or wellness.empty or 'resting_hr' not in wellness:
        return None
    wl = wellness.copy()
    wl['date'] = pd.to_datetime(wl['date'], errors='coerce')
    wl = wl.dropna(subset=['date']).sort_values('date')
    rhr = pd.to_numeric(wl['resting_hr'], errors='coerce')
    wl = wl[rhr.notna()]
    if len(wl) < cfg.rhr_baseline_days:
        return None
    end = wl['date'].max()
    recent = pd.to_numeric(
        wl[wl['date'] > end - pd.Timedelta(7, unit='D')]['resting_hr'],
        errors='coerce',
    ).dropna()
    baseline = pd.to_numeric(
        wl[wl['date'] > end - pd.Timedelta(cfg.rhr_baseline_days, unit='D')][
            'resting_hr'
        ],
        errors='coerce',
    ).dropna()
    if recent.empty or baseline.empty:
        return None
    delta = float(recent.mean()) - float(baseline.mean())
    if abs(delta) < 0.05:
        delta = 0.0
    detail_text = (
        f'Resting HR averaged {recent.mean():.1f} bpm over the last 7 days against '
        f'{baseline.mean():.1f} bpm over the last {cfg.rhr_baseline_days} '
        f'({delta:+.1f} bpm).'
    )
    if delta >= cfg.rhr_elevated_bpm:
        return Insight(
            'resting_hr',
            'Resting HR is elevated against its own baseline',
            detail_text,
            'Sleep well and keep runs easy until your resting heart rate settles.',
            WARNING,
            'observed',
            f'Your resting heart rate is {delta:.0f} bpm above your usual.',
        )
    return Insight(
        'resting_hr',
        'Recovery markers look settled',
        detail_text,
        None,
        GOOD,
    )


def _runner_type_insight(cs_fit, cfg: AnalysisConfig) -> Insight | None:
    if cs_fit is None or cs_fit.cs is None:
        return None
    cs = float(cs_fit.cs)
    d_prime = float(cs_fit.d_prime or 0.0)
    ratio = d_prime / cs if cs else 0.0
    speed_leaning = ratio > 40
    if d_prime <= 0:
        # A negative intercept is not a physiological D'; it means the fitted
        # efforts were not maximal, so the runner-type split is unsupported.
        return Insight(
            'runner_type',
            'Critical speed fitted, runner type not supported',
            f'The distance-time fit over {cs_fit.n_efforts} efforts puts critical '
            f'speed at {cs:.2f} m/s ({fmt.fmt_pace(1000.0 / cs)}), but the '
            f"intercept (D') came out negative at {d_prime:,.0f} m — the sign "
            'that these were training runs, not maximal time trials.',
            'For a real critical-speed profile, log two or three all-out efforts '
            'of roughly 3, 6 and 12 minutes within the same week.',
            NEUTRAL,
            'insufficient',
        )
    detail_text = (
        f'A two-parameter fit over {cs_fit.n_efforts} maximal-ish efforts puts '
        f"critical speed at {cs:.2f} m/s ({fmt.fmt_pace(1000.0 / cs)}) with D' of "
        f'{d_prime:,.0f} m of anaerobic reserve.'
    )
    action = (
        'Your anaerobic reserve is the bigger asset — protect the speed work, '
        'and grow the threshold that sets critical speed.'
        if speed_leaning
        else 'Your strength is the aerobic side; short, sharp reps are the '
        'cheapest untapped gain.'
    )
    return Insight(
        'runner_type',
        'Speed-leaning profile' if speed_leaning else 'Endurance-leaning profile',
        detail_text,
        action,
        NEUTRAL,
        cs_fit.confidence,
    )


def _factor_insight(factors, cfg: AnalysisConfig) -> Insight | None:
    if factors is None or getattr(factors, 'importances', None) is None:
        return None
    imp = factors.importances
    if imp.empty or 'perm_importance' not in imp:
        return None
    top = imp.sort_values('perm_importance', ascending=False).iloc[0]
    if float(top['perm_importance']) <= 0:
        return Insight(
            'factors',
            'No wellness factor explains performance yet',
            f'The elastic-net model over daily wellness explains '
            f'R²={factors.cv_r2_mean:.2f} (±{factors.cv_r2_std:.2f}) of the '
            'variance in performance index — indistinguishable from noise at '
            'this sample size.',
            'Keep logging; day-to-day performance here is driven more by session '
            'design and heat than by any single recovery metric.',
            NEUTRAL,
            'exploratory',
        )
    direction = 'higher' if float(top['coef']) > 0 else 'lower'
    return Insight(
        'factors',
        f'{top["feature"]} tracks performance most closely',
        f'Of the daily wellness features, {top["feature"]} carries the largest '
        f'permutation importance ({float(top["perm_importance"]):.3f}), with '
        f'{direction} values associated with a better performance index. The '
        f'model explains R²={factors.cv_r2_mean:.2f} (±{factors.cv_r2_std:.2f}) '
        'in cross-validation.',
        f'Worth an experiment rather than a rule: hold {top["feature"]} '
        'deliberately high (or low) for a block and watch the index.',
        NEUTRAL,
        'exploratory',
    )


def derive_insights(
    detail: pd.DataFrame,
    training_load: dict[str, pd.DataFrame],
    profile: AthleteProfile,
    wellness: pd.DataFrame | None = None,
    cs_fit=None,
    factors=None,
    cfg: AnalysisConfig = DEFAULTS,
) -> list[Insight]:
    """Derive every insight the data supports, in report order.

    Args:
        detail: Per-run detail frame from ``runs.run_detail_table``.
        training_load: The ``daily_load`` / ``acwr`` / ``fitness_fatigue`` frames.
        profile: Athlete profile (zones, HR bounds, VDOT).
        wellness: Daily wellness frame, for recovery markers.
        cs_fit: ``trends.CriticalSpeedFit``, if it was fitted.
        factors: ``factors.FactorResult``, if attribution ran.
        cfg: Analysis configuration.

    Returns:
        The insights that could be derived; findings that need data the athlete
        does not have are simply absent.
    """
    if detail is None or detail.empty:
        return []
    training_load = training_load or {}
    builders = [
        lambda: _perf_trend_insight(detail, cfg),
        lambda: _form_insight(training_load, cfg),
        lambda: _acwr_insight(training_load, cfg),
        lambda: _volume_insight(detail, cfg),
        lambda: _intensity_insight(detail, cfg),
        lambda: _easy_pace_insight(detail, profile, cfg),
        lambda: _durability_insight(detail, cfg),
        lambda: _efficiency_insight(detail, cfg),
        lambda: _pacing_insight(detail, cfg),
        lambda: _heat_insight(detail, cfg),
        lambda: _resting_hr_insight(wellness, detail, cfg),
        lambda: _runner_type_insight(cs_fit, cfg),
        lambda: _factor_insight(factors, cfg),
    ]
    out: list[Insight] = []
    for build in builders:
        try:
            insight = build()
        except Exception:  # noqa: BLE001
            continue
        if insight is not None:
            out.append(insight)
    order = {CRITICAL: 0, WARNING: 1, NEUTRAL: 2, GOOD: 3}
    return sorted(out, key=lambda i: order.get(i.tier, 2))


def headline_stats(
    detail: pd.DataFrame,
    training_load: dict[str, pd.DataFrame],
    profile: AthleteProfile,
    cfg: AnalysisConfig = DEFAULTS,
) -> dict[str, object]:
    """Assemble the stat-tile values the report leads with.

    Returns:
        Mapping of stat key -> value (``None`` where not scored): run count,
        date span, total distance, recent weekly distance, performance index and
        its trend, VDOT, ACWR, form, and the recent easy-time share.
    """
    stats: dict[str, object] = {}
    t = _times(detail).dropna()
    stats['runs'] = int(len(detail))
    stats['first_run'] = t.min() if len(t) else None
    stats['last_run'] = t.max() if len(t) else None
    stats['total_km'] = float(
        pd.to_numeric(detail['distance_m'], errors='coerce').sum() / 1000.0
    )
    weekly = weekly_summary(detail)
    complete = weekly.iloc[:-1] if len(weekly) > 1 else weekly
    stats['weekly_km'] = (
        _mean(complete['distance_km'].iloc[-4:]) if not complete.empty else None
    )
    scored = detail[detail['perf_index'].notna()]
    n = cfg.trend_window_runs
    stats['perf_index'] = _mean(scored['perf_index'].iloc[-n:])
    stats['perf_index_delta_pct'] = (
        _pct_change(
            _mean(scored['perf_index'].iloc[-n:]),
            _mean(scored['perf_index'].iloc[-2 * n : -n]),
        )
        if len(scored) >= 2 * n
        else None
    )
    stats['vdot'] = profile.vdot
    acwr = training_load.get('acwr')
    stats['acwr'] = (
        float(pd.to_numeric(acwr['acwr'], errors='coerce').dropna().iloc[-1])
        if acwr is not None and not acwr.empty
        else None
    )
    ff = training_load.get('fitness_fatigue')
    stats['fitness'] = (
        float(ff['fitness'].iloc[-1]) if ff is not None and not ff.empty else None
    )
    stats['form'] = (
        float(ff['performance'].iloc[-1]) if ff is not None and not ff.empty else None
    )
    ef = pd.to_numeric(detail['ef'], errors='coerce').dropna()
    stats['ef'] = float(ef.iloc[-n:].mean()) if len(ef) else None
    end = t.max() if len(t) else None
    recent = _window(detail, cfg.plan_window_days, end) if end is not None else detail
    shares = intensity_shares(recent) or intensity_shares(detail)
    stats['easy_share'] = shares.get('easy') if shares else None
    return stats
