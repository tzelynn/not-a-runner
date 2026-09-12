"""A VDOT observation from every heart-rate-equipped run.

Race prediction needs a fitness *trajectory*, and a trajectory needs many
observations. Maximal efforts are far too rare in a training history to supply
them, so fitness is read off ordinary runs instead: %HR-reserve is equivalent to
%VO2 reserve (Swain & Leutholtz 1997), so a steady run at a known
grade- and temperature-neutralised speed and a known HR-reserve fraction implies
a VO2max. Passed through Daniels' own oxygen-cost curve (``zones.vo2_at_velocity``)
the estimate lands on the VDOT scale by construction.

The equivalence only holds over a band of intensities and only on a steady run,
so four gates guard the estimate. A run failing any of them produces no
observation at all rather than a number that silently poisons the fit.

Two known properties, both handled downstream rather than hidden here:

* **The level is biased low.** A true VDOT-50 runner scores about 44-48 by this
  method, because %HRR only approximates %VO2R. ``calibrate`` shifts the series
  onto the Daniels axis using the athlete's own maximal efforts; without one,
  the series is explicitly ``uncalibrated`` and says so.
* **The estimate moves with the conditions of the run, not only with fitness.**
  Three of those conditions are measurable, so each is carried on every row and
  the projection centres it on the athlete's own median — what is projected is
  then a change in fitness rather than a change in how they happened to train.
  They are named in ``cfg.fitness_covariates``:

  - ``hr_frac`` — the same athlete reads ~44 off an easy run and ~48 off a
    threshold run, so a block of hard sessions would otherwise read as a gain.
  - ``log_duration_s`` — heart rate drifts up through a long run at a fixed
    oxygen cost, so the average overstates what the pace was bought at and the
    inversion comes back low. Measured at Spearman -0.60 against the estimate,
    against +0.23 for intensity: this is the *larger* confound of the two, and
    controlling for it is what takes the out-of-sample R2 of the projection's
    own design from -0.10 to +0.42.
  - ``stress_dev`` — the day's average stress against the athlete's own
    trailing median. A day of elevated autonomic load raises heart rate at a
    given oxygen cost, biasing the estimate low by the same mechanism. Worth a
    further 4% of the residual. It is the *only* wellness field that survived
    out-of-sample validation; resting HR, HRV, sleep and body battery were all
    tested and are not carried. See
    docs/superpowers/specs/2026-09-11-prediction-reliability-design.md.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import zones
from .athlete import AthleteProfile
from .config import DEFAULTS, AnalysisConfig
from .environment import neutralize_pace_for_temp

VDOT_SERIES_COLUMNS = [
    'activity_id',
    'start_time_local',
    'vdot',
    'hr_frac',
    'duration_s',
    'log_duration_s',
    'stress_dev',
]

#: Which way each covariate is allowed to move the estimate: ``+1`` for one
#: that can only raise it, ``-1`` for one that can only lower it, ``0`` for a
#: covariate whose direction is a matter for the data.
#:
#: These are mechanisms, not preferences, and they are constrained for the same
#: reason ``projection`` constrains fitness to help and fatigue to hurt. An
#: unconstrained covariate that happens to trend with a training block will
#: absorb the fitness signal instead of the bias it was added for, and come
#: back with the wrong sign to prove it: on a fixture whose run durations rise
#: week by week alongside real fitness, an unbounded duration term took a
#: coefficient of +9.8 and drove the fitness term to zero, leaving a projection
#: that ignored the training plan entirely.
COVARIATE_DIRECTIONS: dict[str, int] = {
    # The estimate rises with intensity: the same athlete reads ~44 off an easy
    # run and ~48 off a threshold one.
    'hr_frac': +1,
    # Cardiac drift only ever makes a long run's average heart rate overstate
    # the oxygen cost it was bought at, so the estimate can only come back low.
    'log_duration_s': -1,
    # A day of elevated autonomic load raises heart rate at a given oxygen
    # cost, by the same mechanism and in the same direction.
    'stress_dev': -1,
}

#: Resting oxygen uptake, one metabolic equivalent (ml/kg/min). The floor the
#: VO2 *reserve* is measured from, which is what %HRR maps onto.
VO2_REST = 3.5

_NO_HR_CAVEAT = (
    'No maximum or resting heart rate, so no heart-rate reserve and no fitness '
    'estimate. Record a maximal effort, or pass --age for the Tanaka fallback.'
)
_UNCALIBRATED_CAVEAT = (
    'No maximal effort in the training history to calibrate against, so the '
    'fitness estimate is on its own heart-rate-derived scale rather than an '
    'effort-anchored one. Race a distance, or run a time trial.'
)
_CALIBRATED_NOTE = 'Anchored to the best maximal efforts found in the streams.'


def vdot_series(
    detail: pd.DataFrame,
    profile: AthleteProfile,
    cfg: AnalysisConfig = DEFAULTS,
    wellness: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """One VDOT observation per run that can support one.

    Args:
        detail: A ``runs.run_detail_table`` frame.
        profile: Athlete profile; supplies the heart-rate reserve.
        cfg: Analysis configuration.
        wellness: Optional daily wellness frame, read only for ``avg_stress``.
            Without it ``stress_dev`` is all-NaN and the projection drops that
            covariate, which is the same behaviour as an export that has no
            stress readings.

    Returns:
        A frame of ``VDOT_SERIES_COLUMNS`` sorted by ``start_time_local``, with
        ``attrs['confidence']`` and, where relevant, ``attrs['caveat']``. Empty
        with those columns when nothing qualifies.
    """
    reserve = _reserve(profile)
    if reserve is None:
        return _empty('insufficient', _NO_HR_CAVEAT)
    if detail is None or detail.empty:
        return _empty('uncalibrated', _UNCALIBRATED_CAVEAT)

    rows = []
    for row in detail.to_dict('records'):
        observation = _observe(row, profile, reserve, cfg)
        if observation is not None:
            rows.append(observation)

    series = pd.DataFrame(rows, columns=VDOT_SERIES_COLUMNS)
    if not series.empty:
        series = series.sort_values('start_time_local').reset_index(drop=True)
        series['stress_dev'] = _stress_deviation(series, wellness, cfg)
    series.attrs['confidence'] = 'uncalibrated'
    series.attrs['caveat'] = _UNCALIBRATED_CAVEAT
    return series


def stress_baseline(
    wellness: pd.DataFrame | None, cfg: AnalysisConfig = DEFAULTS
) -> pd.Series | None:
    """Daily average stress as a deviation from its own trailing median.

    The absolute level of a proprietary stress score means nothing across
    athletes, and little across seasons. What is readable is *this* athlete
    being more loaded than they usually are, so the covariate is the day's
    reading against the trailing ``cfg.fitness_stress_baseline_days`` median of
    their own.

    Args:
        wellness: A ``loaders.load_wellness`` frame.
        cfg: Analysis configuration.

    Returns:
        A date-indexed series of deviations, or ``None`` when the export has
        too few days of stress readings to establish a baseline at all.
    """
    if wellness is None or wellness.empty:
        return None
    if not {'date', 'avg_stress'} <= set(wellness.columns):
        return None
    frame = wellness[['date', 'avg_stress']].copy()
    frame['date'] = pd.to_datetime(frame['date'], errors='coerce')
    frame['avg_stress'] = pd.to_numeric(frame['avg_stress'], errors='coerce')
    frame = frame.dropna().sort_values('date')
    if len(frame) < cfg.fitness_stress_min_days:
        return None

    stress = frame.set_index('date')['avg_stress']
    # min_periods is a quarter of the window so the first weeks of an export
    # still produce a baseline, rather than discarding them entirely.
    baseline = stress.rolling(
        f'{cfg.fitness_stress_baseline_days}D',
        min_periods=max(1, cfg.fitness_stress_baseline_days // 4),
    ).median()
    return (stress - baseline).dropna()


def _stress_deviation(
    series: pd.DataFrame, wellness: pd.DataFrame | None, cfg: AnalysisConfig
) -> pd.Series:
    """Each run's day of ``stress_baseline``, aligned onto the series index."""
    blank = pd.Series(np.nan, index=series.index, dtype=float)
    deviations = stress_baseline(wellness, cfg)
    if deviations is None or deviations.empty:
        return blank
    days = pd.to_datetime(series['start_time_local'], errors='coerce').dt.normalize()
    lookup = deviations.groupby(deviations.index.normalize()).median()
    return days.map(lookup).astype(float)


def _observe(
    row: dict,
    profile: AthleteProfile,
    reserve: float,
    cfg: AnalysisConfig,
) -> dict | None:
    """One run's VDOT, or ``None`` when any gate rejects it."""
    duration = _num(row.get('duration_s'))
    if duration is None or duration < cfg.fitness_min_duration_s:
        return None

    decoupling = _num(row.get('decoupling_pct'))
    # Absence of a decoupling reading is not evidence of drift — it is a
    # best-effort metric upstream — so only a measured excess rejects the run.
    if decoupling is not None and decoupling > cfg.fitness_max_decoupling_pct:
        return None

    avg_hr = _num(row.get('avg_hr'))
    if avg_hr is None:
        return None
    hr_frac = (avg_hr - float(profile.hr_rest)) / reserve
    if not cfg.fitness_hr_frac_min <= hr_frac <= cfg.fitness_hr_frac_max:
        return None

    pace = _num(row.get('gap_pace_s_per_km'))
    if pace is None or pace <= 0:
        return None
    temp = _num(row.get('temperature_c'))
    if temp is not None:
        pace = neutralize_pace_for_temp(pace, temp, cfg)
    if pace <= 0:
        return None

    vo2 = zones.vo2_at_velocity(60000.0 / pace)
    vdot = VO2_REST + (vo2 - VO2_REST) / hr_frac
    if not np.isfinite(vdot) or vdot <= 0:
        return None

    return {
        'activity_id': str(row.get('activity_id')),
        'start_time_local': row.get('start_time_local'),
        'vdot': float(vdot),
        'hr_frac': float(hr_frac),
        'duration_s': float(duration),
        'log_duration_s': float(np.log(duration)),
        'stress_dev': np.nan,  # filled once the whole series is assembled
    }


def calibrate(
    series: pd.DataFrame,
    efforts: list[tuple[float, float]],
    cfg: AnalysisConfig = DEFAULTS,
    paired: pd.DataFrame | None = None,
) -> tuple[pd.DataFrame, float | None]:
    """Shift the heart-rate-derived series onto the Daniels axis.

    A maximal effort has a VDOT that Daniels' own tables define exactly. The
    difference between that and what the heart-rate estimate said about the
    same athlete is a single scalar, absorbing individual running economy and
    the athlete's own HR/VO2 relationship. It is a shift, not a rescale: the
    shape of the trajectory is what the projection reads, and one anchor point
    cannot justify changing it.

    **Pair the two sides run by run where the runs are known.** ``paired``
    carries the whole runs that cleared the maximal gate, with their ids, so
    each one contributes ``truth - estimate`` for the *same* effort, and the
    median of those offsets is the shift. This is the honest comparison and it
    is robust: on a real history the per-run offsets cluster inside about a
    point of each other, while the two sides' maxima can be fifteen apart
    because they describe different runs.

    Without ``paired`` the fallback is maximum against maximum, which is what
    this function did before ids were available. It is only safe on the effort
    side. An effort is a *lower bound* on fitness rather than a measurement of
    it — the best-effort curve contains short windows cut from inside longer
    efforts, and those imply a far lower VDOT than the athlete owns, so taking
    the best discards them, the same reason ``athlete.derive_profile``
    maximises. The heart-rate estimate is not a lower bound but a noisy
    estimate, and the maximum of a noisy estimate is its worst reading, not its
    best. Pair where you can.

    Args:
        series: A ``vdot_series`` frame.
        efforts: ``(distance_m, time_s)`` maximal efforts, from
            ``efforts.maximal_efforts``.
        cfg: Analysis configuration (unused; keeps the metric-module signature).
        paired: Optional ``efforts.whole_run_maximal_efforts`` frame, whose
            ``activity_id`` lets each effort be matched to its own estimate.

    Returns:
        The shifted series and the offset applied, or the series unchanged and
        ``None`` when there is nothing to anchor to.
    """
    if series is None or series.empty or not efforts:
        out = (
            series
            if series is not None
            else _empty('uncalibrated', _UNCALIBRATED_CAVEAT)
        )
        out = out.copy()
        out.attrs['confidence'] = 'uncalibrated'
        out.attrs['caveat'] = _UNCALIBRATED_CAVEAT
        return out, None

    delta = _paired_offset(series, paired)
    if delta is None:
        observed = float(np.max(series['vdot'].to_numpy(dtype=float)))
        truths = [zones.vdot_from_effort(d, t) for d, t in efforts if d > 0 and t > 0]
        if not truths:
            out = series.copy()
            out.attrs['confidence'] = 'uncalibrated'
            out.attrs['caveat'] = _UNCALIBRATED_CAVEAT
            return out, None
        delta = float(np.max(truths)) - observed

    out = series.copy()
    out['vdot'] = out['vdot'] + delta
    out.attrs['confidence'] = 'calibrated'
    out.attrs['caveat'] = _CALIBRATED_NOTE
    return out, delta


def _paired_offset(
    series: pd.DataFrame, paired: pd.DataFrame | None
) -> float | None:
    """Median ``truth - estimate`` over runs present on both sides, or ``None``."""
    if paired is None or paired.empty or 'activity_id' not in series.columns:
        return None
    needed = {'activity_id', 'distance_m', 'duration_s'}
    if not needed <= set(paired.columns):
        return None
    estimates = (
        series.assign(activity_id=series['activity_id'].astype(str))
        .set_index('activity_id')['vdot']
        .to_dict()
    )
    offsets = []
    for row in paired.itertuples():
        estimate = estimates.get(str(row.activity_id))
        if estimate is None or not np.isfinite(estimate):
            continue
        if row.distance_m <= 0 or row.duration_s <= 0:
            continue
        truth = zones.vdot_from_effort(float(row.distance_m), float(row.duration_s))
        if np.isfinite(truth):
            offsets.append(truth - float(estimate))
    return float(np.median(offsets)) if offsets else None


def garmin_crosscheck(
    series: pd.DataFrame, activities: pd.DataFrame, wellness: pd.DataFrame
) -> str | None:
    """Compare the derived fitness with Garmin's own VO2max, in words.

    Reported, never blended. Firstbeat's estimator is proprietary and cannot be
    validated here, so folding it into the number would smuggle in an
    unauditable input; disagreeing with it loudly is the honest alternative.

    Args:
        series: A ``vdot_series`` frame.
        activities: Activity frame, read for ``vo2max``.
        wellness: Wellness frame, read for ``vo2max_running``.

    Returns:
        One sentence, or ``None`` when either side has no number to compare.
    """
    if series is None or series.empty or 'vdot' not in series.columns:
        return None
    theirs = _garmin_median(activities, 'vo2max')
    if theirs is None:
        theirs = _garmin_median(wellness, 'vo2max_running')
    if theirs is None:
        return None

    ours = float(np.median(series['vdot'].to_numpy(dtype=float)))
    gap = ours - theirs
    if abs(gap) <= 3.0:
        return (
            f'Garmin puts your VO2max at {theirs:.0f}; this report derives '
            f'{ours:.0f} from your own runs. They agree within 3 ml/kg/min.'
        )
    direction = 'higher' if gap > 0 else 'lower'
    return (
        f'Garmin puts your VO2max at {theirs:.0f}; this report derives '
        f"{ours:.0f} from your own runs — {abs(gap):.0f} {direction}. Garmin's "
        'estimate is proprietary and is not used in any number here.'
    )


def _garmin_median(frame: pd.DataFrame, column: str) -> float | None:
    if frame is None or frame.empty or column not in frame.columns:
        return None
    values = pd.to_numeric(frame[column], errors='coerce').to_numpy(dtype=float)
    values = values[np.isfinite(values) & (values > 0)]
    if not len(values):
        return None
    return float(np.median(values))


def _empty(confidence: str, caveat: str) -> pd.DataFrame:
    frame = pd.DataFrame(columns=VDOT_SERIES_COLUMNS)
    frame.attrs['confidence'] = confidence
    frame.attrs['caveat'] = caveat
    return frame


def _reserve(profile: AthleteProfile) -> float | None:
    if profile is None or profile.hr_max is None or profile.hr_rest is None:
        return None
    reserve = float(profile.hr_max) - float(profile.hr_rest)
    return reserve if reserve > 0 else None


def _num(value: object) -> float | None:
    """Float, or ``None`` for anything missing or unparseable."""
    if value is None or (isinstance(value, float) and not np.isfinite(value)):
        return None
    try:
        if pd.isna(value):
            return None
    except TypeError, ValueError:
        return None
    try:
        out = float(value)
    except TypeError, ValueError:
        return None
    return out if np.isfinite(out) else None
