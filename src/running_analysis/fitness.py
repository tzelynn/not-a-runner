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
* **The estimate rises with intensity.** The same athlete reads ~44 off an easy
  run and ~48 off a threshold run. So a change in *session mix* would otherwise
  look like a change in fitness. ``hr_frac`` is carried on every row precisely
  so the projection can control for it, rather than reading a hard training
  block as a fitness gain.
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
]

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
    detail: pd.DataFrame, profile: AthleteProfile, cfg: AnalysisConfig = DEFAULTS
) -> pd.DataFrame:
    """One VDOT observation per run that can support one.

    Args:
        detail: A ``runs.run_detail_table`` frame.
        profile: Athlete profile; supplies the heart-rate reserve.
        cfg: Analysis configuration.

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
    series.attrs['confidence'] = 'uncalibrated'
    series.attrs['caveat'] = _UNCALIBRATED_CAVEAT
    return series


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
    }


def calibrate(
    series: pd.DataFrame,
    efforts: list[tuple[float, float]],
    cfg: AnalysisConfig = DEFAULTS,
) -> tuple[pd.DataFrame, float | None]:
    """Shift the heart-rate-derived series onto the Daniels axis.

    A maximal effort has a VDOT that Daniels' own tables define exactly. The
    difference between that and what the heart-rate estimate said about the
    same athlete is a single scalar, absorbing individual running economy and
    the athlete's own HR/VO2 relationship. It is a shift, not a rescale: the
    shape of the trajectory is what the projection reads, and one anchor point
    cannot justify changing it.

    Both sides are taken at their maximum, because an effort is a *lower bound*
    on fitness rather than a measurement of it. The best-effort curve contains
    short windows cut from inside longer efforts — the first minute of a
    twenty-minute time trial is run at twenty-minute pace — and those imply a
    far lower VDOT than the athlete owns. Averaging over them drags the whole
    scale down; taking the best discards them, which is the same reason
    ``athlete.derive_profile`` maximises rather than averages.

    Args:
        series: A ``vdot_series`` frame.
        efforts: ``(distance_m, time_s)`` maximal efforts, from
            ``efforts.maximal_efforts``.
        cfg: Analysis configuration (unused; keeps the metric-module signature).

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
