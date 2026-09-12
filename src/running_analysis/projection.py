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

The covariates are not decoration. ``fitness.vdot_series`` moves with the
conditions of the run as well as with fitness — with intensity, with duration
(heart rate drifts up through a long run at a fixed oxygen cost) and with the
day's autonomic load. Without them a block of hard sessions, or a block of long
easy ones, reads as a change in fitness. Every column named in
``cfg.fitness_covariates`` that the series can support enters the design centred
on the athlete's own median, and projections hold each at that median — so what
is projected is a change in fitness rather than an assumed change in how they
train. Duration is the largest of the three: without it this design scores
R² = −0.10 out of sample on a real history and is correctly refused; with it,
+0.42. See docs/superpowers/specs/2026-09-11-prediction-reliability-design.md.

The band around the projection is the standard error of the *fitted trajectory*,
``sqrt(xᵀ Σ x)`` propagated from the parameter covariance, plus a horizon term.
It is deliberately not the residual standard deviation: that is the spread of
one more run's estimate, and a hundred runs scattering ±2.7 VDOT pin the level
to ±0.3. Conflating the two was worth twelve minutes of a half-marathon
interval.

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

from . import fitness as fitness_mod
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

#: Design columns that are always present: intercept, fitness, fatigue.
_N_STRUCTURAL = 3

#: Spread below which a covariate column counts as constant, and so as a
#: duplicate of the intercept. Covariates are centred, so this is absolute.
_CONSTANT_TOL = 1e-9


@dataclass(frozen=True)
class ResponseFit:
    """A fitted impulse-response, and the evidence it earned its use with.

    Attributes:
        p0: Baseline VDOT with no training in the system.
        k1: Weight on the fitness term (non-negative).
        k2: Weight on the fatigue term (non-negative; it is subtracted).
        hr_coef: Weight on the intensity covariate, or 0.0 where the series
            could not support one. Kept as its own field because intensity is
            the covariate the parent spec named; the full set is in
            ``covariates``.
        hr_frac_ref: The athlete's median HR-reserve fraction, held constant
            when projecting so intensity does not masquerade as fitness.
        tau_fitness: Fitness time constant, in days.
        tau_fatigue: Fatigue time constant, in days.
        r2: Mean out-of-sample R-squared under ``TimeSeriesSplit``.
        sigma: Out-of-sample residual standard deviation, in VDOT. The spread
            of one *further observation* — not the uncertainty in the level,
            which is ``cov``, and is far smaller once there are many runs.
        n: Observations the fit was made from.
        confidence: Always ``'modelled'`` — a fit that did not qualify is
            ``None``, never a softened one.
        covariates: Names of the observation-condition columns that entered the
            design, in order. A subset of ``cfg.fitness_covariates``: one the
            series cannot support — missing, all-NaN, or constant, which would
            duplicate the intercept — is dropped rather than zeroed.
        covariate_refs: The median each was centred on, and the value each is
            held at when projecting.
        covariate_coefs: The fitted weight on each, in the same order.
        cov: Parameter covariance of the whole design, scaled by the
            out-of-sample residual variance. What the projection's band is
            propagated through.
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
    covariates: tuple[str, ...] = ()
    covariate_refs: tuple[float, ...] = ()
    covariate_coefs: tuple[float, ...] = ()
    cov: np.ndarray | None = None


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
    dates, y, covariates = prepared

    best: ResponseFit | None = None
    for tau_fitness, tau_fatigue in cfg.race_tau_grid:
        candidate = _fit_one(
            dates, y, covariates, daily_load, float(tau_fitness), float(tau_fatigue)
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
) -> tuple[pd.DatetimeIndex, np.ndarray, Covariates] | None:
    """Aligned run dates, VDOTs and centred covariates, or ``None``."""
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

    return pd.DatetimeIndex(dates), frame['vdot'].to_numpy(dtype=float), covariates(
        frame, cfg
    )


@dataclass(frozen=True)
class Covariates:
    """The observation-condition columns a series can actually support.

    Attributes:
        names: Column names, in design order.
        refs: The median each was centred on. Projections hold each here, so a
            projected week contributes nothing from any of them.
        values: ``(n_runs, n_covariates)`` of already-centred values.
    """

    names: tuple[str, ...]
    refs: tuple[float, ...]
    values: np.ndarray

    def __len__(self) -> int:
        """How many covariates survived."""
        return len(self.names)

    def bounds(self) -> tuple[list[float], list[float]]:
        """Lower and upper bound per covariate, from its known mechanism.

        See ``fitness.COVARIATE_DIRECTIONS``: cardiac drift can only bias the
        estimate low, intensity can only bias it high, and a covariate left
        free to do either will happily absorb the fitness signal instead of
        the bias it was added for.
        """
        lower, upper = [], []
        for name in self.names:
            direction = fitness_mod.COVARIATE_DIRECTIONS.get(name, 0)
            lower.append(0.0 if direction > 0 else -np.inf)
            upper.append(0.0 if direction < 0 else np.inf)
        return lower, upper

    def coef(self, name: str, fitted: np.ndarray) -> float:
        """The fitted weight on one named covariate, or 0.0 if it was dropped.

        ``fitted`` is the covariate block of a solve, in ``names`` order.
        """
        if name not in self.names:
            return 0.0
        return float(fitted[self.names.index(name)])

    def ref(self, name: str, default: float = 0.0) -> float:
        """The median one named covariate was centred on, or ``default``."""
        if name not in self.names:
            return default
        return float(self.refs[self.names.index(name)])


def covariates(frame: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS) -> Covariates:
    """Centre every ``cfg.fitness_covariates`` column the frame can support.

    A column is dropped rather than zeroed when it is absent, all-NaN, or
    constant. Constant matters: a constant column duplicates the intercept and
    makes the design singular, which is what ``scipy`` complains about from
    inside ``lsq_linear``. Missing values inside an otherwise usable column are
    filled with that column's median, so the run contributes nothing from that
    covariate rather than being dropped from the fit entirely — a single day
    with no wellness reading should not cost a whole run.

    Args:
        frame: A ``fitness.vdot_series`` frame.
        cfg: Analysis configuration; ``fitness_covariates`` names the columns.

    Returns:
        A ``Covariates``, possibly empty.
    """
    names: list[str] = []
    refs: list[float] = []
    columns: list[np.ndarray] = []
    for name in cfg.fitness_covariates:
        if name not in frame.columns:
            continue
        values = pd.to_numeric(frame[name], errors='coerce')
        if not np.isfinite(values).any():
            continue
        reference = float(values.median())
        centred = values.fillna(reference).to_numpy(dtype=float) - reference
        if not np.isfinite(centred).all():
            continue
        if not np.any(np.abs(centred) > _CONSTANT_TOL):
            continue
        names.append(name)
        refs.append(reference)
        columns.append(centred)

    stacked = (
        np.column_stack(columns) if columns else np.empty((len(frame), 0), dtype=float)
    )
    return Covariates(tuple(names), tuple(refs), stacked)


def _basis(
    daily_load: pd.Series, tau_fitness: float, tau_fatigue: float
) -> pd.DataFrame:
    """Fitness and fatigue convolutions at the given time constants."""
    cfg = dataclasses.replace(
        DEFAULTS, banister_tau_fitness=tau_fitness, banister_tau_fatigue=tau_fatigue
    )
    return load_mod.fitness_fatigue(daily_load, cfg)


def _design(
    basis: pd.DataFrame, dates: pd.DatetimeIndex, covariates: Covariates
) -> np.ndarray:
    """``[1, fitness, fatigue, *covariates]`` sampled at the run dates.

    The covariates arrive already centred on the athlete's own medians, which
    are the values projections hold them at — so at their typical session the
    terms contribute nothing, and only departures from it are corrected for.
    ``covariates`` has already dropped anything constant, so the design cannot
    be made singular by a column that duplicates the intercept.
    """
    sampled = basis.loc[dates]
    return np.column_stack(
        [
            np.ones(len(dates)),
            sampled['fitness'].to_numpy(dtype=float),
            sampled['fatigue'].to_numpy(dtype=float),
            covariates.values,
        ]
    )


def _solve(
    x: np.ndarray, y: np.ndarray, covariates: Covariates | None = None
) -> np.ndarray | None:
    """Bounded least squares: fitness may only help, fatigue may only hurt.

    The columns are scaled to unit magnitude before solving — fitness and
    fatigue are sums of TRIMP and run into the thousands, which conditions the
    problem badly — and unscaled afterwards. The scales are positive, so the
    sign constraints survive.

    Each covariate is bounded the same way and for the same reason, by the
    direction its mechanism allows (``fitness.COVARIATE_DIRECTIONS``). Left
    free, a covariate that trends with the training block absorbs the fitness
    signal rather than the bias it was added for: on a fixture whose runs grow
    longer as the athlete gets fitter, an unbounded duration term took a
    coefficient of +9.8, drove ``k1`` to zero, and left a projection that
    ignored the plan.
    """
    scale = np.max(np.abs(x), axis=0)
    scale[scale == 0] = 1.0
    n_covariates = x.shape[1] - _N_STRUCTURAL
    if covariates is not None and len(covariates) == n_covariates:
        cov_lower, cov_upper = covariates.bounds()
    else:
        cov_lower = [-np.inf] * n_covariates
        cov_upper = [np.inf] * n_covariates
    lower = np.array([-np.inf, 0.0, -np.inf] + cov_lower)
    upper = np.array([np.inf, np.inf, 0.0] + cov_upper)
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
    covariates: Covariates,
    daily_load: pd.Series,
    tau_fitness: float,
    tau_fatigue: float,
) -> ResponseFit | None:
    """One tau pair: cross-validate, then refit on everything."""
    basis = _basis(daily_load, tau_fitness, tau_fatigue)
    x = _design(basis, dates, covariates)

    scores, residuals = [], []
    splitter = TimeSeriesSplit(n_splits=_CV_SPLITS)
    for train_idx, test_idx in splitter.split(x):
        coef = _solve(x[train_idx], y[train_idx], covariates)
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

    coef = _solve(x, y, covariates)
    if coef is None:
        return None
    sigma = float(np.std(residuals)) if residuals else 0.0
    fitted = coef[_N_STRUCTURAL:]
    return ResponseFit(
        p0=float(coef[0]),
        k1=float(coef[1]),
        k2=float(-coef[2]),
        hr_coef=covariates.coef('hr_frac', fitted),
        hr_frac_ref=covariates.ref('hr_frac'),
        tau_fitness=tau_fitness,
        tau_fatigue=tau_fatigue,
        r2=float(np.mean(scores)),
        sigma=sigma,
        n=len(y),
        covariates=covariates.names,
        covariate_refs=covariates.refs,
        covariate_coefs=tuple(float(v) for v in fitted),
        cov=_parameter_covariance(x, sigma),
    )


def _parameter_covariance(x: np.ndarray, sigma: float) -> np.ndarray | None:
    """``sigma^2 (XᵀX)⁻¹`` — how well the design pins each coefficient down.

    Scaled by the *out-of-sample* residual variance rather than the in-sample
    one, so a design that fitted its own data and nothing else does not also
    get to claim a tight band.

    ``pinv`` rather than ``inv``: a rank-deficient design should give a wide
    band, not raise. A non-positive sigma means the residuals were degenerate,
    which is not evidence of certainty, so it returns ``None`` and the caller
    falls back to the horizon term alone.
    """
    if sigma <= 0 or not np.isfinite(sigma):
        return None
    try:
        gram = np.linalg.pinv(x.T @ x)
    except np.linalg.LinAlgError:
        return None
    cov = sigma**2 * gram
    return cov if np.isfinite(cov).all() else None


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
    # Every covariate is centred in the design, so holding each at the
    # athlete's own median contributes nothing here: what is projected is a
    # change in fitness, never an assumed change in how they train.
    trajectory = fit.p0 + fit.k1 * basis['fitness'] - fit.k2 * basis['fatigue']

    rows = []
    for week, (week_start, days) in enumerate(_weeks(future_load), start=1):
        end = days[-1]
        design_row = np.array(
            [1.0, float(basis['fitness'].loc[end]), float(basis['fatigue'].loc[end])]
            + [0.0] * len(fit.covariates)
        )
        rows.append(
            _row(
                week_start,
                week,
                float(trajectory.loc[end]),
                _level_sigma(fit.cov, design_row, fit.sigma),
                cfg,
                cfg.race_horizon_sigma_per_week_modelled,
            )
        )
    if not rows:
        return None
    return _frame(rows, 'modelled')


def _level_sigma(
    cov: np.ndarray | None, design_row: np.ndarray, fallback: float
) -> float:
    """``sqrt(xᵀ Σ x)`` — the standard error of the fitted level at this week.

    This is the uncertainty in *where the trajectory is*, which is what a
    projection band should show. It is much smaller than the residual standard
    deviation, and correctly so: the residual is the scatter of one further
    run, and many scattered runs still pin a level tightly. Where the
    covariance could not be formed the residual is the conservative fallback.
    """
    if cov is None or cov.shape[0] != len(design_row):
        return float(fallback)
    variance = float(design_row @ cov @ design_row)
    if not np.isfinite(variance) or variance < 0:
        return float(fallback)
    return float(np.sqrt(variance))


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
    current, slope_per_week, sigma_level = prepared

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
                sigma_level,
                cfg,
            )
        )
    return _frame(rows, 'trend')


def _trend_inputs(
    series: pd.DataFrame, cfg: AnalysisConfig
) -> tuple[float, float, float] | None:
    """Current VDOT, a clamped weekly slope, and the level's own error.

    The level is read off the fitted line at the last run's date, not off the
    last run. One observation of a quantity whose run-to-run scatter is two to
    three VDOT is not a fitness reading: on a real history the last run was a
    long easy one, it read 26.7 against a fitted 31.3, and the whole race
    prediction inherited the difference — about fifteen minutes of a half
    marathon. The line is Theil-Sen, and its intercept is taken the same
    robust way, as the median of ``y - slope*x``.

    The covariates are residualised out first, for the same reason the
    modelled tier centres them: otherwise a window that happened to end on
    long easy runs reads as a fitness decline. What comes back is the level at
    the athlete's own typical session.
    """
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

    values = _residualise(window, cfg)
    if len(window) < 3:
        return float(values[-1]), 0.0, 0.0

    weeks = (times - times.iloc[0]).dt.total_seconds().to_numpy() / (7 * 86400.0)
    clamp = cfg.race_max_vdot_gain_per_week
    slope = float(np.clip(_theil_sen(weeks, values), -clamp, clamp))
    intercept = float(np.median(values - slope * weeks))
    current = intercept + slope * float(weeks[-1])
    # The error on a level fitted from n points, not the scatter of one point.
    residuals = values - (intercept + slope * weeks)
    sigma = float(np.std(residuals) / np.sqrt(len(values)))
    return current, slope, sigma


def _residualise(window: pd.DataFrame, cfg: AnalysisConfig) -> np.ndarray:
    """VDOTs with the covariate effects removed, at the athlete's own median.

    Least squares rather than the bounded solve: there is no fitness or
    fatigue term here whose sign needs constraining, only the conditions of
    each run. A design that will not solve leaves the values untouched, which
    is what this tier did before covariates existed.
    """
    values = window['vdot'].to_numpy(dtype=float)
    conditions = covariates(window, cfg)
    if not len(conditions) or len(window) <= len(conditions) + 1:
        return values
    design = np.column_stack([np.ones(len(window)), conditions.values])
    try:
        coef, *_ = np.linalg.lstsq(design, values, rcond=None)
    except np.linalg.LinAlgError:
        return values
    if not np.isfinite(coef).all():
        return values
    # Add the intercept back: the covariates are centred, so this is the level
    # at the athlete's typical session rather than a series of residuals.
    return values - conditions.values @ coef[1:]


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
    horizon_sigma_per_week: float | None = None,
) -> dict:
    """One projected week, with the band the model and the horizon earn it.

    ``horizon_sigma_per_week`` lets a tier buy a smaller horizon penalty than
    the default: a fit that beat the mean out of sample has demonstrated it
    tracks this athlete, so what is left is mostly the plan not being followed.
    An unvalidated extrapolation gets no such discount.
    """
    if horizon_sigma_per_week is None:
        horizon_sigma_per_week = cfg.race_horizon_sigma_per_week
    sigma = float(np.hypot(sigma_model, horizon_sigma_per_week * weeks_out))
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
