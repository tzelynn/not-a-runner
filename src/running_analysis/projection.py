"""Project the fitness trajectory forward over a planned training load.

Three tiers, one return shape, and the tier always travels with the numbers.

``modelled`` fits Banister's impulse-response — ``vdot ~ p0 + k1*fitness -
k2*fatigue`` — against the observed VDOT series, reusing ``load.fitness_fatigue``
as the basis. Rolling it forward over a planned future load then gives the
weekly projection directly, and two useful properties come free: inactivity is
not a special case (it is zero load), and taper works, because fatigue decays at
tau ~ 7 d while fitness decays at tau ~ 42 d.

``load.py`` says plainly that Banister parameters "are not identifiable at this
data scale", and that is the right warning. So the fit must *earn* its use: it
is scored out-of-sample under ``TimeSeriesSplit`` and rejected outright unless it
beats predicting the mean, over enough runs and enough days. A rejected fit falls
back to ``trend`` — a Theil-Sen slope damped onto an asymptote, because a good
six weeks extrapolated linearly to a twenty-week horizon predicts a world
record — and below that to ``insufficient``, which holds fitness flat.

``hr_frac`` is a covariate, not decoration. ``fitness.vdot_series`` rises with
intensity as well as with fitness, so without it a block of hard sessions reads
as a fitness gain. Projections hold it at the athlete's own median, so what is
projected is a change in fitness rather than an assumed change in session mix.

Sources: Banister/Calvert impulse-response; Busso 2003 for the time constants;
Mujika & Padilla, Sports Med 2000;30(2):79-87 and 30(3):145-54 for detraining.
"""

from __future__ import annotations

import dataclasses
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import lsq_linear
from sklearn.model_selection import TimeSeriesSplit

from . import load as load_mod
from .config import DEFAULTS, AnalysisConfig

PROJECTION_COLUMNS = [
    'week_start',
    'weeks_out',
    'vdot',
    'vdot_lo',
    'vdot_hi',
    'sigma',
]

#: z-multiplier per reported interval width.
_Z = {80.0: 1.2816, 90.0: 1.6449, 95.0: 1.9600}

#: Splits used to score a candidate fit out of sample.
_CV_SPLITS = 3

#: Detraining switches to its slower second phase after this long off.
_DETRAIN_PHASE_DAYS = 14.0

#: Ceiling on how much a big planned week can accelerate the trend tier. Doing
#: half again as much as usual does not buy half again as much adaptation.
_MAX_LOAD_RATIO = 1.5


@dataclass(frozen=True)
class ResponseFit:
    """A fitted impulse-response, and the evidence it earned its use with.

    Attributes:
        p0: Baseline VDOT with no training in the system.
        k1: Weight on the fitness term (non-negative).
        k2: Weight on the fatigue term (non-negative; it is subtracted).
        hr_coef: Weight on the intensity covariate.
        hr_frac_ref: The athlete's median HR-reserve fraction, held constant
            when projecting so intensity does not masquerade as fitness.
        tau_fitness: Fitness time constant, in days.
        tau_fatigue: Fatigue time constant, in days.
        r2: Mean out-of-sample R-squared under ``TimeSeriesSplit``.
        sigma: Out-of-sample residual standard deviation, in VDOT.
        n: Observations the fit was made from.
        confidence: Always ``'modelled'`` — a fit that did not qualify is
            ``None``, never a softened one.
    """

    p0: float
    k1: float
    k2: float
    hr_coef: float
    hr_frac_ref: float
    tau_fitness: float
    tau_fatigue: float
    r2: float
    sigma: float
    n: int
    confidence: str = 'modelled'


def fit_response(
    series: pd.DataFrame, daily_load: pd.Series, cfg: AnalysisConfig = DEFAULTS
) -> ResponseFit | None:
    """Fit the impulse-response, or refuse.

    Args:
        series: A ``fitness.vdot_series`` frame.
        daily_load: Calendar-dense daily TRIMP, from ``load.daily_load_series``.
        cfg: Analysis configuration.

    Returns:
        A ``ResponseFit``, or ``None`` when the data cannot support one or the
        best candidate failed out-of-sample validation.
    """
    prepared = _prepare(series, daily_load, cfg)
    if prepared is None:
        return None
    dates, y, hr_frac = prepared

    best: ResponseFit | None = None
    for tau_fitness, tau_fatigue in cfg.race_tau_grid:
        candidate = _fit_one(
            dates, y, hr_frac, daily_load, float(tau_fitness), float(tau_fatigue)
        )
        if candidate is None:
            continue
        if best is None or candidate.r2 > best.r2:
            best = candidate

    if best is None or best.r2 <= cfg.race_model_min_r2:
        return None
    return best


def _prepare(
    series: pd.DataFrame, daily_load: pd.Series, cfg: AnalysisConfig
) -> tuple[pd.DatetimeIndex, np.ndarray, np.ndarray] | None:
    """Aligned run dates, VDOTs and intensities, or ``None`` if unusable."""
    if series is None or series.empty or daily_load is None or daily_load.empty:
        return None
    if not {'start_time_local', 'vdot'} <= set(series.columns):
        return None

    frame = series.dropna(subset=['start_time_local', 'vdot']).copy()
    if frame.empty:
        return None
    frame = frame.sort_values('start_time_local')
    dates = pd.to_datetime(frame['start_time_local']).dt.normalize()

    inside = dates.isin(daily_load.index)
    frame, dates = frame[inside], dates[inside]
    if len(frame) < cfg.race_model_min_runs:
        return None
    span_days = (dates.iloc[-1] - dates.iloc[0]).days
    if span_days < cfg.race_model_min_days:
        return None

    hr_frac = pd.to_numeric(frame.get('hr_frac'), errors='coerce')
    hr_frac = hr_frac.fillna(hr_frac.median()) if hr_frac is not None else None
    if hr_frac is None or not np.isfinite(hr_frac).all():
        hr_frac = pd.Series(0.0, index=frame.index)

    return (
        pd.DatetimeIndex(dates),
        frame['vdot'].to_numpy(dtype=float),
        hr_frac.to_numpy(dtype=float),
    )


def _basis(
    daily_load: pd.Series, tau_fitness: float, tau_fatigue: float
) -> pd.DataFrame:
    """Fitness and fatigue convolutions at the given time constants."""
    cfg = dataclasses.replace(
        DEFAULTS, banister_tau_fitness=tau_fitness, banister_tau_fatigue=tau_fatigue
    )
    return load_mod.fitness_fatigue(daily_load, cfg)


def _design(
    basis: pd.DataFrame, dates: pd.DatetimeIndex, hr_frac: np.ndarray
) -> np.ndarray:
    """``[1, fitness, fatigue, hr_frac]`` sampled at the run dates.

    Intensity is centred on the athlete's own median, which is the value
    projections hold it at — so at their typical session mix the term
    contributes nothing, and only departures from it are corrected for.

    An athlete whose sessions were all the same intensity gives a constant
    ``hr_frac`` column, which duplicates the intercept and makes the design
    singular. There is nothing to control for in that case, so the column is
    replaced by zeros and its coefficient comes back as zero.
    """
    sampled = basis.loc[dates]
    intensity = hr_frac - float(np.median(hr_frac))
    if not np.any(np.abs(intensity) > 1e-9):
        intensity = np.zeros(len(dates))
    return np.column_stack(
        [
            np.ones(len(dates)),
            sampled['fitness'].to_numpy(dtype=float),
            sampled['fatigue'].to_numpy(dtype=float),
            intensity,
        ]
    )


def _solve(x: np.ndarray, y: np.ndarray) -> np.ndarray | None:
    """Bounded least squares: fitness may only help, fatigue may only hurt.

    The columns are scaled to unit magnitude before solving — fitness and
    fatigue are sums of TRIMP and run into the thousands, which conditions the
    problem badly — and unscaled afterwards. The scales are positive, so the
    sign constraints survive.
    """
    scale = np.max(np.abs(x), axis=0)
    scale[scale == 0] = 1.0
    lower = np.array([-np.inf, 0.0, -np.inf, -np.inf])
    upper = np.array([np.inf, np.inf, 0.0, np.inf])
    try:
        result = lsq_linear(x / scale, y, bounds=(lower, upper))
    except ValueError, np.linalg.LinAlgError:
        return None
    if not np.isfinite(result.x).all():
        return None
    return result.x / scale


def _fit_one(
    dates: pd.DatetimeIndex,
    y: np.ndarray,
    hr_frac: np.ndarray,
    daily_load: pd.Series,
    tau_fitness: float,
    tau_fatigue: float,
) -> ResponseFit | None:
    """One tau pair: cross-validate, then refit on everything."""
    basis = _basis(daily_load, tau_fitness, tau_fatigue)
    x = _design(basis, dates, hr_frac)

    scores, residuals = [], []
    splitter = TimeSeriesSplit(n_splits=_CV_SPLITS)
    for train_idx, test_idx in splitter.split(x):
        coef = _solve(x[train_idx], y[train_idx])
        if coef is None:
            return None
        predicted = x[test_idx] @ coef
        actual = y[test_idx]
        denominator = float(np.sum((actual - actual.mean()) ** 2))
        if denominator <= 0:
            continue
        scores.append(1.0 - float(np.sum((actual - predicted) ** 2)) / denominator)
        residuals.extend(actual - predicted)
    if not scores:
        return None

    coef = _solve(x, y)
    if coef is None:
        return None
    return ResponseFit(
        p0=float(coef[0]),
        k1=float(coef[1]),
        k2=float(-coef[2]),
        hr_coef=float(coef[3]),
        hr_frac_ref=float(np.median(hr_frac)),
        tau_fitness=tau_fitness,
        tau_fatigue=tau_fatigue,
        r2=float(np.mean(scores)),
        sigma=float(np.std(residuals)) if residuals else 0.0,
        n=len(y),
    )


def project(
    fit: ResponseFit,
    daily_load: pd.Series,
    future_load: pd.Series,
    cfg: AnalysisConfig = DEFAULTS,
) -> pd.DataFrame | None:
    """Roll the fitted response forward over a planned future load.

    Args:
        fit: A ``ResponseFit``.
        daily_load: The historical daily TRIMP.
        future_load: Planned daily TRIMP, indexed by future dates.
        cfg: Analysis configuration.

    Returns:
        One row per whole future week, with a widening band. ``None`` when
        there is nothing to project over.
    """
    if fit is None or future_load is None or future_load.empty:
        return None
    combined = pd.concat([daily_load, future_load])
    combined = combined[~combined.index.duplicated(keep='last')].sort_index()

    basis = _basis(combined, fit.tau_fitness, fit.tau_fatigue)
    # Intensity is centred in the design, so holding it at the athlete's own
    # median contributes nothing here: what is projected is a change in
    # fitness, never an assumed change in session mix.
    trajectory = fit.p0 + fit.k1 * basis['fitness'] - fit.k2 * basis['fatigue']

    rows = []
    for week, (week_start, days) in enumerate(_weeks(future_load), start=1):
        rows.append(
            _row(week_start, week, float(trajectory.loc[days[-1]]), fit.sigma, cfg)
        )
    if not rows:
        return None
    return _frame(rows, 'modelled')


def trend_projection(
    series: pd.DataFrame,
    weeks: int,
    inactive_days_by_week: dict[int, float],
    cfg: AnalysisConfig = DEFAULTS,
    load_ratio_by_week: dict[int, float] | None = None,
) -> pd.DataFrame | None:
    """Damped extrapolation of the observed trend, with explicit detraining.

    Used when the impulse-response fit did not qualify. The slope is robust
    (Theil-Sen), clamped to a plausible ceiling, and damped onto an asymptote,
    so gains shrink week by week rather than compounding to absurdity.

    ``load_ratio_by_week`` scales each week's gain by how much training that
    week plans relative to the history the slope was measured over. Without it
    the planned block would have no effect on this tier at all, and the report
    would show a plan and a projection that quietly ignore each other.

    Args:
        series: A ``fitness.vdot_series`` frame.
        weeks: Weeks to project.
        inactive_days_by_week: 1-based week number -> days not training.
        cfg: Analysis configuration.
        load_ratio_by_week: 1-based week number -> planned load as a multiple
            of the recent baseline. Capped, so a big week cannot buy an
            implausible gain.

    Returns:
        One row per week, or ``None`` when the series cannot support a slope.
    """
    prepared = _trend_inputs(series, cfg)
    if prepared is None or weeks < 1:
        return None
    current, slope_per_week = prepared

    tau = max(cfg.race_trend_damp_weeks, 1e-6)
    vdot = current
    break_start: float | None = None
    days_off = 0.0
    rows = []
    week_start = pd.Timestamp.now().normalize()

    for week in range(1, weeks + 1):
        off = float(inactive_days_by_week.get(week, 0.0) or 0.0)
        active = max(0.0, min(7.0, 7.0 - off)) / 7.0
        if load_ratio_by_week:
            active *= min(_MAX_LOAD_RATIO, max(0.0, load_ratio_by_week.get(week, 1.0)))
        # marginal of slope*tau*(1 - exp(-w/tau)), so weekly gains shrink
        increment = (
            slope_per_week * tau * (np.exp(-(week - 1) / tau) - np.exp(-week / tau))
        )
        vdot += increment * active

        if off > 0:
            if break_start is None:
                break_start = vdot
                days_off = 0.0
            days_off += off
            vdot = detrain(break_start, days_off, cfg)
        else:
            break_start, days_off = None, 0.0

        rows.append(
            _row(
                week_start + pd.Timedelta(7 * (week - 1), unit='D'),
                week,
                vdot,
                0.0,
                cfg,
            )
        )
    return _frame(rows, 'trend')


def _trend_inputs(
    series: pd.DataFrame, cfg: AnalysisConfig
) -> tuple[float, float] | None:
    """Current VDOT and a clamped weekly slope, or ``None``."""
    if series is None or series.empty:
        return None
    if not {'start_time_local', 'vdot'} <= set(series.columns):
        return None
    frame = series.dropna(subset=['start_time_local', 'vdot']).copy()
    if frame.empty:
        return None
    frame = frame.sort_values('start_time_local')
    times = pd.to_datetime(frame['start_time_local'])
    cutoff = times.iloc[-1] - pd.Timedelta(cfg.race_trend_window_days, unit='D')
    window = frame[times >= cutoff]
    times = times[times >= cutoff]
    if window.empty:
        return None

    current = float(window['vdot'].iloc[-1])
    if len(window) < 3:
        return current, 0.0

    weeks = (times - times.iloc[0]).dt.total_seconds().to_numpy() / (7 * 86400.0)
    slope = _theil_sen(weeks, window['vdot'].to_numpy(dtype=float))
    clamp = cfg.race_max_vdot_gain_per_week
    return current, float(np.clip(slope, -clamp, clamp))


def _theil_sen(x: np.ndarray, y: np.ndarray) -> float:
    """Median of pairwise slopes — robust to the odd freak run."""
    slopes = []
    for i in range(len(x)):
        dx = x[i + 1 :] - x[i]
        dy = y[i + 1 :] - y[i]
        usable = dx > 0
        if usable.any():
            slopes.extend(dy[usable] / dx[usable])
    if not slopes:
        return 0.0
    return float(np.median(slopes))


def detrain(vdot: float, days_off: float, cfg: AnalysisConfig = DEFAULTS) -> float:
    """VDOT after a break, in two phases.

    Plasma volume falls first and fastest; the slower second phase is driven by
    the maximal arteriovenous oxygen difference (Mujika & Padilla 2000).

    Args:
        vdot: Fitness at the start of the break.
        days_off: Days without training.
        cfg: Analysis configuration.

    Returns:
        The reduced VDOT. Unchanged for a non-positive break.
    """
    if vdot is None or days_off is None or days_off <= 0:
        return vdot
    short_days = min(float(days_off), _DETRAIN_PHASE_DAYS)
    long_days = max(0.0, float(days_off) - _DETRAIN_PHASE_DAYS)
    lost_pct = (
        cfg.race_detrain_pct_per_week_short * short_days / 7.0
        + cfg.race_detrain_pct_per_week_long * long_days / 7.0
    )
    return float(vdot * max(0.0, 1.0 - lost_pct / 100.0))


def hold_projection(
    vdot: float | None, weeks: int, cfg: AnalysisConfig = DEFAULTS
) -> pd.DataFrame | None:
    """Hold current fitness flat — the honest answer when nothing else fits."""
    if vdot is None or not np.isfinite(vdot) or weeks < 1:
        return None
    week_start = pd.Timestamp.now().normalize()
    rows = [
        _row(
            week_start + pd.Timedelta(7 * (week - 1), unit='D'),
            week,
            float(vdot),
            0.0,
            cfg,
        )
        for week in range(1, weeks + 1)
    ]
    return _frame(rows, 'insufficient')


def _weeks(future_load: pd.Series) -> list[tuple[pd.Timestamp, pd.DatetimeIndex]]:
    """Whole 7-day blocks of the future load, in order."""
    index = future_load.sort_index().index
    return [
        (index[start], index[start : start + 7])
        for start in range(0, len(index) - 6, 7)
    ]


def _row(
    week_start: pd.Timestamp,
    weeks_out: int,
    vdot: float,
    sigma_model: float,
    cfg: AnalysisConfig,
) -> dict:
    """One projected week, with the band the horizon earns it."""
    sigma = float(np.hypot(sigma_model, cfg.race_horizon_sigma_per_week * weeks_out))
    z = _Z.get(cfg.race_interval_pct, 1.2816)
    return {
        'week_start': week_start,
        'weeks_out': weeks_out,
        'vdot': float(vdot),
        'vdot_lo': float(vdot - z * sigma),
        'vdot_hi': float(vdot + z * sigma),
        'sigma': sigma,
    }


def _frame(rows: list[dict], confidence: str) -> pd.DataFrame:
    frame = pd.DataFrame(rows, columns=PROJECTION_COLUMNS)
    frame.attrs['confidence'] = confidence
    return frame


def apply_detraining(
    projected: pd.DataFrame,
    inactive_days_by_week: dict[int, float],
    cfg: AnalysisConfig = DEFAULTS,
) -> pd.DataFrame:
    """Cap a projection by what a break empirically costs.

    The impulse-response model was fitted on an athlete who kept training, and
    over a genuine break its fast-decaying fatigue term can make time off look
    like a taper — two weeks away projecting a faster race than two weeks of
    training. That is an artefact of extrapolating the model outside the
    behaviour it was fitted on, and it is contradicted by direct measurement:
    two to three weeks of cessation costs 4-7% of VO2max.

    So where the two disagree, the more pessimistic one wins. Break weeks are
    capped at the empirical decay from the fitness held when the break started,
    and the shortfall is carried into the weeks after it, decaying away over as
    many weeks as the break lasted.

    Args:
        projected: A projection frame from any tier.
        inactive_days_by_week: 1-based week number -> days not training.
        cfg: Analysis configuration.

    Returns:
        The projection, capped. Unchanged when no week is inactive.
    """
    if projected is None or projected.empty or not inactive_days_by_week:
        return projected

    out = projected.copy()
    values = out['vdot'].to_numpy(dtype=float).copy()
    at_break_start: float | None = None
    days_off = 0.0
    break_weeks = 0
    deficit = 0.0
    recovering = 0

    for i in range(len(values)):
        off = float(inactive_days_by_week.get(i + 1, 0.0) or 0.0)
        if off > 0:
            if at_break_start is None:
                at_break_start = values[i - 1] if i else values[i]
                days_off, break_weeks = 0.0, 0
            days_off += off
            break_weeks += 1
            capped = detrain(at_break_start, days_off, cfg)
            deficit = max(0.0, values[i] - capped)
            values[i] = min(values[i], capped)
            recovering = break_weeks
        else:
            if at_break_start is not None:
                at_break_start = None
            if deficit > 0 and recovering > 0:
                values[i] -= deficit
                deficit -= deficit / recovering
                recovering -= 1
            else:
                deficit, recovering = 0.0, 0

    out['vdot'] = values
    z = _Z.get(cfg.race_interval_pct, 1.2816)
    out['vdot_lo'] = out['vdot'] - z * out['sigma']
    out['vdot_hi'] = out['vdot'] + z * out['sigma']
    return out
