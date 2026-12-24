"""How the running has changed: the last eight weeks against 3, 6 and 12 months ago.

Trends draws each number over time; this module answers a then-against-now
question instead, for four things:

* **Heart rate at each pace**, read off steady, flat minutes inside runs rather
  than whole-run averages, with the conditions that move heart rate at a fixed
  pace — time into the run, a poor night, days off, a heavy week — fitted and
  taken out. A condition is kept only if it predicts heart rate in runs the fit
  has not seen, and every day-level condition is a deviation from the athlete's
  own rolling baseline, because the raw values (resting heart rate, weekly
  mileage) move with fitness and adjusting for them would erase the very change
  being measured.
* **Form at each pace**: cadence, stride length, ground contact, vertical
  oscillation, and how much of a speed-up comes from stride rather than cadence.
* **Best times** at standard distances, found inside runs and checked against
  the duration-aware maximal-effort bar.
* **The rest**: volume, long-run decoupling, performance index, Garmin VO2max.

Pure: frames in, plain dicts and dataclasses out. ``dashboard`` formats them.
The spec, with every condition's measured out-of-sample score, is
docs/superpowers/specs/2026-12-19-progress-tab-design.md.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd
from scipy.optimize import lsq_linear
from sklearn.model_selection import GroupKFold

from . import efforts
from .athlete import AthleteProfile
from .config import DEFAULTS, AnalysisConfig

NOW = 'now'

# Each condition: the sign its mechanism allows ('+' may only raise heart rate,
# '-' may only lower it) and the unit its effect is read in. Order is the order
# they are listed on the card.
CONDITIONS: dict[str, str] = {
    'log_elapsed': '+',
    'km_before': '+',
    'rhr_dev': '+',
    'hrv_dev': '-',
    'sleep_dev': '-',
    'stress_dev': '+',
    'temp_c': '+',
    'days_since': '+',
    'freshness': '-',
}

KEPT = 'kept'
NO_EFFECT = 'no effect'
NO_DATA = 'no data'

MINUTE_COLUMNS = [
    'activity_id',
    'start_time_local',
    'elapsed_s',
    'km_before',
    'speed_mps',
    'hr',
    'cadence_spm',
    'stride_cm',
    'gct_ms',
    'vo_mm',
]

# Smallest share of minutes that must carry a real (not filled) value before a
# condition can be tested at all.
_MIN_COVERAGE = 0.3
# Samples a slice needs before its means mean anything.
_MIN_SAMPLES = 5
# Spread of ln(speed) a window needs before its speed-up split is fitted.
_MIN_LOG_SPEED_SD = 0.04


@dataclass(frozen=True)
class Window:
    """One eight-week comparison window.

    Attributes:
        key: ``'now'`` or ``'<n>m'``.
        months: How many months before now the window ends (0 for now).
        start: First day, inclusive.
        end: Last day, inclusive.
    """

    key: str
    months: int
    start: pd.Timestamp
    end: pd.Timestamp

    def holds(self, times: pd.Series) -> pd.Series:
        """Which of ``times`` fall in the window."""
        days = pd.to_datetime(times, errors='coerce').dt.normalize()
        return (days >= self.start) & (days <= self.end)


@dataclass(frozen=True)
class Condition:
    """One candidate condition and what the athlete's data said about it.

    Attributes:
        key: A ``CONDITIONS`` key.
        verdict: ``kept``, ``no effect`` or ``no data``.
        beta: Fitted bpm per unit when kept, else ``None``.
        median: The athlete's median, which the comparison is moved to.
        gain_bpm: Held-out RMSE it saved when it was added (kept only).
    """

    key: str
    verdict: str
    beta: float | None = None
    median: float | None = None
    gain_bpm: float | None = None


@dataclass(frozen=True)
class HeartModel:
    """Heart rate at a steady minute, as a function of speed and conditions.

    Attributes:
        speed_coef: ``(b1, b2)`` of the quadratic speed term.
        conditions: Every candidate, kept or not, in ``CONDITIONS`` order.
        rmse_bpm: Held-out RMSE with the kept conditions.
        base_rmse_bpm: Held-out RMSE with speed and period alone.
        n_minutes: Minutes the fit used.
        n_runs: Runs they came from.
    """

    speed_coef: tuple[float, float]
    conditions: list[Condition]
    rmse_bpm: float
    base_rmse_bpm: float
    n_minutes: int
    n_runs: int

    def kept(self) -> list[Condition]:
        """The conditions the comparison adjusts for."""
        return [c for c in self.conditions if c.verdict == KEPT]

    def speed_curve(self, speed: np.ndarray) -> np.ndarray:
        """The speed part of the fit, without its intercept."""
        b1, b2 = self.speed_coef
        return b1 * speed + b2 * speed**2


@dataclass
class Progress:
    """Everything the Progress tab draws, as raw numbers.

    Attributes:
        windows: Now first, then each lookback.
        heart: Heart rate at each pace (``None`` when it cannot be read).
        heart_reason: Why ``heart`` is ``None``.
        model: The fitted heart-rate model.
        reference: The conditions every minute was moved to.
        form: Cadence, stride, contact and oscillation at each pace.
        speed_up: Window key -> share of a speed-up that comes from stride.
        bests: Distance (m) -> window key -> best effort dict or ``None``.
        others: Metric key -> window key -> value or ``None``.
        runs: Window key -> runs in it.
    """

    windows: list[Window]
    heart: dict | None = None
    heart_reason: str | None = None
    model: HeartModel | None = None
    reference: dict = field(default_factory=dict)
    form: dict | None = None
    speed_up: dict = field(default_factory=dict)
    bests: dict = field(default_factory=dict)
    others: dict = field(default_factory=dict)
    runs: dict = field(default_factory=dict)


# --- windows --------------------------------------------------------------------------


def comparison_windows(end, cfg: AnalysisConfig = DEFAULTS) -> list[Window]:
    """The window ending at ``end`` and one ending each lookback before it.

    Args:
        end: The last day of "now" (the last run in the export).
        cfg: Analysis configuration.

    Returns:
        ``[now, 3m, 6m, 12m]`` for the default lookbacks.
    """
    end = pd.Timestamp(end).normalize()
    span = pd.Timedelta(7 * cfg.progress_window_weeks - 1, unit='D')
    out = [Window(NOW, 0, end - span, end)]
    for months in cfg.progress_lookbacks_months:
        stop = end - pd.DateOffset(months=months)
        out.append(Window(f'{months}m', months, stop - span, stop))
    return out


# --- steady minutes -------------------------------------------------------------------


def _column(stream: pd.DataFrame, name: str) -> np.ndarray:
    if name not in stream.columns:
        return np.full(len(stream), np.nan)
    return pd.to_numeric(stream[name], errors='coerce').to_numpy(dtype=float)


def _slice_stats(
    slices: np.ndarray, cols: dict[str, np.ndarray]
) -> dict[str, np.ndarray]:
    """Per-slice aggregates of one stream, NaN-skipping like a pandas groupby.

    This is the hot loop of the Progress tab (one call per run, every sync), so
    it reduces contiguous runs of a stably sorted key with ``reduceat`` rather
    than building a ``groupby`` per run. Missing values are skipped exactly as
    pandas skips them: ``first``/``last`` are the first and last *valid* value,
    ``mean`` ignores NaN and ``std`` is the NaN-skipping sample deviation.
    Plain arrays come back, one value per slice in slice order: a frame per run
    cost more than the arithmetic in it.
    """
    order = np.argsort(slices, kind='stable')
    key = slices[order]
    cols = {k: v[order] for k, v in cols.items()}
    starts = np.unique(key, return_index=True)[1]
    n = len(key)
    counts = np.diff(np.append(starts, n))

    def mean(x):
        ok = ~np.isnan(x)
        total = np.add.reduceat(np.where(ok, x, 0.0), starts)
        k = np.add.reduceat(ok.astype(float), starts)
        with np.errstate(divide='ignore', invalid='ignore'):
            return np.where(k > 0, total / k, np.nan), k

    def std(x):
        m, k = mean(x)
        ok = ~np.isnan(x)
        dev = np.where(ok, x - np.repeat(m, counts), 0.0)
        ss = np.add.reduceat(dev * dev, starts)
        with np.errstate(divide='ignore', invalid='ignore'):
            return np.where(k > 1, np.sqrt(ss / (k - 1)), np.nan)

    def edge(x, last):
        pos = np.arange(n, dtype=float)
        ok = ~np.isnan(x)
        if last:
            idx = np.maximum.reduceat(np.where(ok, pos, -1.0), starts)
            hit = idx >= 0
        else:
            idx = np.minimum.reduceat(np.where(ok, pos, np.inf), starts)
            hit = np.isfinite(idx)
        res = np.full(len(starts), np.nan)
        res[hit] = x[idx[hit].astype(int)]
        return res

    t = cols['t']
    t0 = np.minimum.reduceat(t, starts)
    t1 = np.maximum.reduceat(t, starts)
    return {
        'elapsed_s': t0,
        'n': counts,
        'span_s': t1 - t0,
        'dist0': np.fmin.reduceat(cols['dist'], starts),
        'dist1': np.fmax.reduceat(cols['dist'], starts),
        'alt0': edge(cols['alt'], last=False),
        'alt1': edge(cols['alt'], last=True),
        'speed_mean': mean(cols['speed'])[0],
        'speed_sd': std(cols['speed']),
        'hr': mean(cols['hr'])[0],
        'cadence_spm': mean(cols['cad'])[0],
        'gct_ms': mean(cols['gct'])[0],
        'vo_mm': mean(cols['vo'])[0],
    }


def stream_minutes(
    stream: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS
) -> pd.DataFrame:
    """Cut one stream into slices and keep the steady, flat, running ones.

    Args:
        stream: One activity stream.
        cfg: Analysis configuration.

    Returns:
        One row per kept slice with ``elapsed_s`` (its start), ``km_before``,
        ``speed_mps``, ``hr``, ``cadence_spm`` (both feet), ``stride_cm``,
        ``gct_ms`` and ``vo_mm``. Empty when nothing qualifies; a stream with
        no altitude at all (a treadmill) yields nothing, since its grade and its
        speed are both unknown.
    """
    columns = MINUTE_COLUMNS[2:]
    if stream is None or len(stream) < 2 or 'elapsed_s' not in stream.columns:
        return pd.DataFrame(columns=columns)
    t = _column(stream, 'elapsed_s')
    dist = _column(stream, 'distance_m')
    alt = (
        pd.Series(_column(stream, 'altitude_m'))
        .rolling(cfg.altitude_smooth_window, center=True, min_periods=1)
        .median()
        .to_numpy()
    )
    speed = _column(stream, 'speed_mps')
    if not np.isfinite(speed).any():
        # no device speed: read it off the distance trace instead
        with np.errstate(divide='ignore', invalid='ignore'):
            speed = np.gradient(dist, t) if len(t) > 1 else speed
    cols = {
        't': t,
        'dist': dist,
        'alt': alt,
        'speed': speed,
        'hr': _column(stream, 'hr'),
        # the stream counts one foot; the summary and the literature count both
        'cad': _column(stream, 'cadence') * 2.0,
        'gct': _column(stream, 'ground_contact_ms'),
        'vo': _column(stream, 'vertical_oscillation_mm'),
    }
    slices = np.floor(t / cfg.progress_minute_s)
    rows = np.isfinite(t) & np.isfinite(slices) & (t >= cfg.progress_skip_s)
    if not rows.any():
        return pd.DataFrame(columns=columns)
    out = _slice_stats(slices[rows], {k: v[rows] for k, v in cols.items()})
    covered = out['dist1'] - out['dist0']
    with np.errstate(divide='ignore', invalid='ignore'):
        speed = covered / out['span_s']
        grade = (out['alt1'] - out['alt0']) / covered
        cv = out['speed_sd'] / out['speed_mean']
    keep = (
        (out['n'] >= _MIN_SAMPLES)
        & (out['span_s'] >= 0.5 * cfg.progress_minute_s)
        & np.isfinite(speed)
        & (speed >= cfg.progress_min_speed_mps)
        & np.isfinite(grade)
        & (np.abs(grade) <= cfg.progress_flat_grade)
        & np.isfinite(cv)
        & (cv <= cfg.progress_steady_cv)
        & np.isfinite(out['hr'])
        & (out['hr'] > 0)
    )
    out = {name: values[keep] for name, values in out.items()}
    out['speed_mps'] = speed[keep]
    out['km_before'] = out['dist0'] / 1000.0
    for name in ('gct_ms', 'vo_mm', 'cadence_spm'):
        out[name] = np.where(out[name] > 0, out[name], np.nan)
    out['stride_cm'] = out['speed_mps'] / (out['cadence_spm'] / 60.0) * 100.0
    return pd.DataFrame({name: out[name] for name in columns})


def steady_minutes(
    detail: pd.DataFrame,
    streams_by_id: dict,
    cfg: AnalysisConfig = DEFAULTS,
) -> pd.DataFrame:
    """Every run's steady, flat minutes, in one frame.

    Args:
        detail: A ``runs.run_detail_table`` frame — the runs, and nothing else.
        streams_by_id: Activity id -> stream.
        cfg: Analysis configuration.

    Returns:
        ``MINUTE_COLUMNS``; empty when no run has a usable stream.
    """
    parts = []
    if detail is not None and not detail.empty:
        for row in detail[['activity_id', 'start_time_local']].itertuples(index=False):
            stream = streams_by_id.get(str(row.activity_id))
            if stream is None:
                continue
            try:
                minutes = stream_minutes(stream, cfg)
            except Exception:  # noqa: BLE001
                continue
            if minutes.empty:
                continue
            minutes.insert(0, 'start_time_local', row.start_time_local)
            minutes.insert(0, 'activity_id', str(row.activity_id))
            parts.append(minutes)
    if not parts:
        return pd.DataFrame(columns=MINUTE_COLUMNS)
    out = pd.concat(parts, ignore_index=True)
    out['start_time_local'] = pd.to_datetime(out['start_time_local'], errors='coerce')
    return out[MINUTE_COLUMNS]


# --- conditions -----------------------------------------------------------------------


def _deviation(daily: pd.Series, days: int) -> pd.Series:
    """Each day's value minus the median of the ``days`` before it."""
    daily = daily.sort_index()
    base = daily.rolling(f'{days}D', min_periods=max(3, days // 4)).median().shift(1)
    return daily - base


def _wellness_daily(wellness: pd.DataFrame | None) -> pd.DataFrame:
    if wellness is None or wellness.empty or 'date' not in wellness.columns:
        return pd.DataFrame()
    w = wellness.copy()
    w['date'] = pd.to_datetime(w['date'], errors='coerce').dt.normalize()
    w = w.dropna(subset=['date']).drop_duplicates('date', keep='last').set_index('date')
    return w.sort_index()


def run_conditions(
    detail: pd.DataFrame,
    wellness: pd.DataFrame | None,
    cfg: AnalysisConfig = DEFAULTS,
) -> pd.DataFrame:
    """The run-level conditions, one row per run.

    Args:
        detail: A ``runs.run_detail_table`` frame.
        wellness: Daily wellness, or ``None``.
        cfg: Analysis configuration.

    Returns:
        Indexed by ``activity_id`` (string): ``rhr_dev``, ``hrv_dev``,
        ``sleep_dev``, ``stress_dev``, ``temp_c``, ``days_since`` and
        ``freshness``, ``NaN`` where the data does not reach.
    """
    keys = [
        'rhr_dev',
        'hrv_dev',
        'sleep_dev',
        'stress_dev',
        'temp_c',
        'days_since',
        'freshness',
    ]
    if detail is None or detail.empty:
        return pd.DataFrame(columns=keys)
    runs = detail[
        ['activity_id', 'start_time_local', 'distance_m', 'temperature_c']
    ].copy()
    runs['activity_id'] = runs['activity_id'].astype(str)
    runs['t'] = pd.to_datetime(runs['start_time_local'], errors='coerce')
    runs = runs.dropna(subset=['t']).sort_values('t')
    runs['day'] = runs['t'].dt.normalize()
    out = pd.DataFrame(index=runs['activity_id'])

    days = cfg.rhr_baseline_days
    w = _wellness_daily(wellness)

    def from_wellness(column: str, scale: float = 1.0, lag: int = 0) -> np.ndarray:
        if w.empty or column not in w.columns:
            return np.full(len(runs), np.nan)
        daily = pd.to_numeric(w[column], errors='coerce') / scale
        dev = _deviation(daily.dropna(), days)
        lookup = runs['day'] - pd.Timedelta(lag, unit='D')
        return lookup.map(dev).to_numpy(dtype=float)

    out['rhr_dev'] = from_wellness('resting_hr')
    out['hrv_dev'] = from_wellness('hrv_avg_ms')
    out['sleep_dev'] = from_wellness('sleep_duration_s', scale=3600.0)
    # the stress that can matter is the day before's: today's includes the run
    out['stress_dev'] = from_wellness('avg_stress', lag=1)
    out['temp_c'] = pd.to_numeric(runs['temperature_c'], errors='coerce').to_numpy()

    gap = runs['t'].diff().dt.total_seconds() / 86400.0
    out['days_since'] = gap.clip(upper=cfg.progress_days_since_cap).to_numpy()

    km = (
        (pd.to_numeric(runs['distance_m'], errors='coerce') / 1000.0)
        .groupby(runs['day'])
        .sum()
    )
    km = km.reindex(pd.date_range(km.index.min(), km.index.max()), fill_value=0.0)
    acute_days = cfg.recovery_week_days
    chronic_days = int(cfg.banister_tau_fitness)
    acute = km.rolling(acute_days, min_periods=acute_days).sum().shift(1)
    chronic = (
        km.rolling(chronic_days, min_periods=chronic_days).sum().shift(1)
        * acute_days
        / chronic_days
    )
    out['freshness'] = runs['day'].map(acute - chronic).to_numpy(dtype=float)
    return out[keys]


def with_conditions(
    minutes: pd.DataFrame,
    detail: pd.DataFrame,
    wellness: pd.DataFrame | None,
    cfg: AnalysisConfig = DEFAULTS,
) -> pd.DataFrame:
    """``minutes`` with every condition column attached.

    Args:
        minutes: A ``steady_minutes`` frame.
        detail: The run detail frame the minutes came from.
        wellness: Daily wellness, or ``None``.
        cfg: Analysis configuration.

    Returns:
        A copy with one column per ``CONDITIONS`` key.
    """
    out = minutes.copy()
    per_run = run_conditions(detail, wellness, cfg)
    for key in per_run.columns:
        out[key] = out['activity_id'].map(per_run[key]).astype(float)
    minutes_in = pd.to_numeric(out['elapsed_s'], errors='coerce') / 60.0
    out['log_elapsed'] = np.log(minutes_in.where(minutes_in > 0))
    out['km_before'] = pd.to_numeric(out['km_before'], errors='coerce')
    return out


# --- the heart-rate model -------------------------------------------------------------


def _periods(times: pd.Series, cfg: AnalysisConfig) -> np.ndarray:
    t = pd.to_datetime(times)
    return ((t - t.min()).dt.days // cfg.progress_period_days).to_numpy()


def _design(frame: pd.DataFrame, keys: list[str], medians: dict, periods: np.ndarray):
    v = frame['speed_mps'].to_numpy(dtype=float)
    cols = [np.ones(len(frame)), v, v**2]
    for p in np.unique(periods)[1:]:
        cols.append((periods == p).astype(float))
    n_base = len(cols)
    for key in keys:
        x = frame[key].to_numpy(dtype=float) - medians[key]
        cols.append(np.where(np.isfinite(x), x, 0.0))
    return np.column_stack(cols), n_base


def _bounds(n_base: int, keys: list[str]):
    lo = [-np.inf] * n_base
    hi = [np.inf] * n_base
    for key in keys:
        lo.append(0.0 if CONDITIONS[key] == '+' else -np.inf)
        hi.append(0.0 if CONDITIONS[key] == '-' else np.inf)
    return lo, hi


def _solve(x: np.ndarray, y: np.ndarray, lo, hi) -> np.ndarray:
    if all(np.isinf(lo)) and all(np.isinf(hi)):
        return np.linalg.lstsq(x, y, rcond=None)[0]
    return lsq_linear(x, y, bounds=(lo, hi), method='bvls').x


class _HeldOut:
    """Held-out error of the heart-rate model for any set of conditions.

    Forward selection scores dozens of condition sets on the same folds, and
    every design is a subset of one full design's columns. So each fold's
    training rows are reduced once, by QR, to a triangle as wide as that full
    design; the least-squares problem on a subset of the triangle's columns has
    the same solution as on the rows themselves, and is a few numbers across.
    """

    def __init__(self, frame, keys, medians, periods, groups, folds) -> None:
        self._keys = list(keys)
        x, self._n_base = _design(frame, self._keys, medians, periods)
        y = frame['hr'].to_numpy(dtype=float)
        self._folds = []
        for train, test in GroupKFold(n_splits=folds).split(x, y, groups):
            q, r = np.linalg.qr(x[train])
            self._folds.append((r, q.T @ y[train], x[test], y[test]))

    def rmse(self, chosen: list[str]) -> float:
        """The held-out RMSE, in bpm, of the model using ``chosen``."""
        cols = [
            *range(self._n_base),
            *(self._n_base + self._keys.index(key) for key in chosen),
        ]
        lo, hi = _bounds(self._n_base, chosen)
        errors = []
        for r, qty, x_test, y_test in self._folds:
            coef = _solve(r[:, cols], qty, lo, hi)
            errors.append((x_test[:, cols] @ coef - y_test) ** 2)
        return float(np.sqrt(np.mean(np.concatenate(errors))))


def fit_heart_model(
    minutes: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS
) -> HeartModel | None:
    """Fit heart rate at a steady minute and choose the conditions it adjusts for.

    Forward selection over ``CONDITIONS``: at each step the candidate that most
    lowers the held-out RMSE (``GroupKFold`` over runs) is added, until none
    lowers it by ``cfg.progress_min_gain_bpm``. Each coefficient is bounded to
    its mechanism's sign. A period intercept per ``cfg.progress_period_days``
    soaks up fitness, so conditions are judged on variation inside a block.

    Args:
        minutes: A ``with_conditions`` frame.
        cfg: Analysis configuration.

    Returns:
        The model, or ``None`` with fewer runs than twice the folds.
    """
    if minutes is None or minutes.empty:
        return None
    frame = minutes.dropna(subset=['speed_mps', 'hr', 'start_time_local']).reset_index(
        drop=True
    )
    groups = frame['activity_id'].to_numpy()
    n_runs = len(np.unique(groups))
    if n_runs < 2 * cfg.progress_cv_folds:
        return None
    periods = _periods(frame['start_time_local'], cfg)

    testable, untestable, medians = [], [], {}
    for key in CONDITIONS:
        values = (
            frame[key].to_numpy(dtype=float) if key in frame.columns else np.array([])
        )
        real = values[np.isfinite(values)] if len(values) else values
        if len(real) < _MIN_COVERAGE * len(frame) or np.nanstd(real) == 0:
            untestable.append(key)
            continue
        medians[key] = float(np.median(real))
        testable.append(key)

    held_out = _HeldOut(
        frame, testable, medians, periods, groups, cfg.progress_cv_folds
    )
    base = held_out.rmse([])
    chosen: list[str] = []
    gains: dict[str, float] = {}
    best = base
    while True:
        trials = [(held_out.rmse([*chosen, k]), k) for k in testable if k not in chosen]
        if not trials:
            break
        score, key = min(trials)
        if best - score < cfg.progress_min_gain_bpm:
            break
        gains[key] = best - score
        chosen.append(key)
        best = score

    x, n_base = _design(frame, chosen, medians, periods)
    lo, hi = _bounds(n_base, chosen)
    coef = _solve(x, frame['hr'].to_numpy(dtype=float), lo, hi)
    betas = dict(zip(chosen, coef[n_base:], strict=True))
    conditions = []
    for key in CONDITIONS:
        if key in chosen and abs(betas[key]) > 0:
            conditions.append(
                Condition(key, KEPT, float(betas[key]), medians[key], gains[key])
            )
        elif key in untestable:
            conditions.append(Condition(key, NO_DATA))
        else:
            conditions.append(Condition(key, NO_EFFECT, median=medians.get(key)))
    return HeartModel(
        speed_coef=(float(coef[1]), float(coef[2])),
        conditions=conditions,
        rmse_bpm=best,
        base_rmse_bpm=base,
        n_minutes=len(frame),
        n_runs=n_runs,
    )


def adjusted_hr(
    minutes: pd.DataFrame, model: HeartModel, cfg: AnalysisConfig = DEFAULTS
) -> pd.DataFrame:
    """Each minute's heart rate moved to reference conditions and its band's centre.

    Args:
        minutes: A ``with_conditions`` frame.
        model: The fitted model.
        cfg: Analysis configuration.

    Returns:
        A copy with ``band`` (the band's fast edge in s/km, see ``pace_band``)
        and ``hr_ref``.
    """
    out = minutes.dropna(subset=['speed_mps', 'hr']).copy()
    hr = out['hr'].to_numpy(dtype=float)
    for cond in model.kept():
        x = out[cond.key].to_numpy(dtype=float) - cond.median
        hr = hr - cond.beta * np.where(np.isfinite(x), x, 0.0)
    v = out['speed_mps'].to_numpy(dtype=float)
    band = pace_band(1000.0 / v, cfg)
    centre_v = 1000.0 / (band + cfg.progress_band_s / 2.0)
    hr = hr - (model.speed_curve(v) - model.speed_curve(centre_v))
    out['band'] = band
    out['hr_ref'] = hr
    return out


def pace_band(pace_s_per_km, cfg: AnalysisConfig = DEFAULTS) -> np.ndarray:
    """The fast edge of the ``cfg.progress_band_s`` band each pace falls in."""
    pace = np.asarray(pace_s_per_km, dtype=float)
    return np.floor(pace / cfg.progress_band_s) * cfg.progress_band_s


# --- bootstrapped band means ----------------------------------------------------------


@dataclass(frozen=True)
class _Cells:
    """Per-run, per-band sums for one window, ready to resample."""

    bands: np.ndarray
    sums: np.ndarray  # runs x bands
    counts: np.ndarray  # runs x bands


def _cells(frame: pd.DataFrame, value: str, bands: np.ndarray) -> _Cells | None:
    frame = frame[np.isfinite(frame[value].to_numpy(dtype=float))]
    if frame.empty:
        return None
    runs = frame['activity_id'].to_numpy()
    run_ids, run_idx = np.unique(runs, return_inverse=True)
    band_idx = np.searchsorted(bands, frame['band'].to_numpy(dtype=float))
    sums = np.zeros((len(run_ids), len(bands)))
    counts = np.zeros((len(run_ids), len(bands)))
    np.add.at(sums, (run_idx, band_idx), frame[value].to_numpy(dtype=float))
    np.add.at(counts, (run_idx, band_idx), 1.0)
    return _Cells(bands, sums, counts)


def _resample(cells: _Cells, rng: np.random.Generator, n: int) -> np.ndarray:
    """``n`` x bands of band means over runs drawn with replacement."""
    runs = cells.sums.shape[0]
    weights = rng.multinomial(runs, np.full(runs, 1.0 / runs), size=n).astype(float)
    with np.errstate(invalid='ignore', divide='ignore'):
        return (weights @ cells.sums) / (weights @ cells.counts)


def _qualified(cells: _Cells, cfg: AnalysisConfig) -> np.ndarray:
    minutes = cells.counts.sum(axis=0)
    runs = (cells.counts > 0).sum(axis=0)
    return (minutes >= cfg.progress_min_band_minutes) & (
        runs >= cfg.progress_min_band_runs
    )


def _band_table(frame, windows, value, bands, cfg, rng) -> dict:
    """Window key -> {cells, draws, qualified, mean, lo, hi, minutes, runs}."""
    tail = (1.0 - cfg.progress_interval) / 2.0
    out = {}
    for window in windows:
        part = frame[window.holds(frame['start_time_local'])]
        cells = _cells(part, value, bands) if not part.empty else None
        if cells is None:
            out[window.key] = None
            continue
        draws = _resample(cells, rng, cfg.progress_bootstrap)
        with np.errstate(invalid='ignore', divide='ignore'):
            mean = cells.sums.sum(axis=0) / cells.counts.sum(axis=0)
        lo = np.full(len(bands), np.nan)
        hi = np.full(len(bands), np.nan)
        # a band this window never ran is all-NaN in every draw: leave it NaN
        seen = np.isfinite(draws).any(axis=0)
        if seen.any():
            lo[seen] = np.nanquantile(draws[:, seen], tail, axis=0)
            hi[seen] = np.nanquantile(draws[:, seen], 1.0 - tail, axis=0)
        out[window.key] = {
            'cells': cells,
            'draws': draws,
            'qualified': _qualified(cells, cfg),
            'mean': mean,
            'lo': lo,
            'hi': hi,
            'minutes': cells.counts.sum(axis=0),
            'runs': (cells.counts > 0).sum(axis=0),
        }
    return out


def _change(
    table: dict, now_key: str, then_key: str, cfg: AnalysisConfig
) -> dict | None:
    """Now minus then, averaged over the bands both windows can show."""
    now, then = table.get(now_key), table.get(then_key)
    if now is None or then is None:
        return None
    both = now['qualified'] & then['qualified']
    if not both.any():
        return None
    weight = np.minimum(now['minutes'], then['minutes']) * both
    weight = weight / weight.sum()
    point = float(np.nansum((now['mean'] - then['mean']) * weight))
    gaps = now['draws'] - then['draws']
    # a draw that happened to leave a band out is averaged over the bands it has
    present = np.isfinite(gaps) * weight
    with np.errstate(invalid='ignore', divide='ignore'):
        diffs = np.nansum(gaps * weight, axis=1) / present.sum(axis=1)
    diffs = diffs[np.isfinite(diffs)]
    tail = (1.0 - cfg.progress_interval) / 2.0
    return {
        'value': point,
        'lo': float(np.quantile(diffs, tail)),
        'hi': float(np.quantile(diffs, 1.0 - tail)),
        'bands': int(both.sum()),
    }


def _bands_out(table: dict, bands: np.ndarray, windows: list[Window]) -> list[dict]:
    """One entry per band at least one window can show, slow to fast."""
    rows = []
    for i, band in enumerate(bands):
        per = {}
        for window in windows:
            t = table.get(window.key)
            if t is None or not t['qualified'][i]:
                per[window.key] = None
                continue
            per[window.key] = {
                'value': float(t['mean'][i]),
                'lo': float(t['lo'][i]),
                'hi': float(t['hi'][i]),
                'minutes': int(t['minutes'][i]),
                'runs': int(t['runs'][i]),
            }
        if any(v is not None for v in per.values()):
            rows.append({'band_s': float(band), 'windows': per})
    rows.sort(key=lambda r: -r['band_s'])
    return rows


# --- the four comparisons -------------------------------------------------------------


def heart_at_pace(
    frame: pd.DataFrame, windows: list[Window], cfg: AnalysisConfig = DEFAULTS
) -> dict | None:
    """Reference-condition heart rate per pace band and window, and the changes.

    Args:
        frame: An ``adjusted_hr`` frame.
        windows: ``comparison_windows``.
        cfg: Analysis configuration.

    Returns:
        ``{'bands': [...], 'changes': {lookback: change}}`` with ``changes``
        values ``{'value', 'lo', 'hi', 'bands'}`` in bpm, now minus then. ``None``
        when no band qualifies in the "now" window.
    """
    if frame is None or frame.empty:
        return None
    bands = np.unique(frame['band'].to_numpy(dtype=float))
    rng = np.random.default_rng(cfg.progress_seed)
    table = _band_table(frame, windows, 'hr_ref', bands, cfg, rng)
    if table.get(NOW) is None or not table[NOW]['qualified'].any():
        return None
    return {
        'bands': _bands_out(table, bands, windows),
        'changes': {w.key: _change(table, NOW, w.key, cfg) for w in windows[1:]},
    }


FORM_METRICS = ('cadence_spm', 'stride_cm', 'gct_ms', 'vo_mm')


def form_at_pace(
    frame: pd.DataFrame, windows: list[Window], cfg: AnalysisConfig = DEFAULTS
) -> dict | None:
    """Cadence, stride, contact time and oscillation per pace band and window.

    Not adjusted for conditions: none of them has a better direction, and the
    question is how the running looks, not whether it is fitter.

    Args:
        frame: A ``steady_minutes`` frame.
        windows: ``comparison_windows``.
        cfg: Analysis configuration.

    Returns:
        ``{metric: {'bands': [...], 'changes': {...}}}`` for each metric in
        ``FORM_METRICS`` the export carries; ``None`` when it carries none.
    """
    if frame is None or frame.empty:
        return None
    frame = frame.copy()
    frame['band'] = pace_band(1000.0 / frame['speed_mps'].to_numpy(dtype=float), cfg)
    bands = np.unique(frame['band'].to_numpy(dtype=float))
    out = {}
    for metric in FORM_METRICS:
        values = pd.to_numeric(frame[metric], errors='coerce')
        if values.notna().sum() == 0:
            continue
        rng = np.random.default_rng(cfg.progress_seed)
        table = _band_table(
            frame.assign(**{metric: values}), windows, metric, bands, cfg, rng
        )
        if table.get(NOW) is None or not table[NOW]['qualified'].any():
            continue
        out[metric] = {
            'bands': _bands_out(table, bands, windows),
            'changes': {w.key: _change(table, NOW, w.key, cfg) for w in windows[1:]},
        }
    return out or None


def speed_up_share(frame: pd.DataFrame, windows: list[Window]) -> dict:
    """Window key -> share of a speed-up that comes from a longer stride.

    Speed is stride times cadence, so ``d ln(stride)/d ln(speed)`` and
    ``d ln(cadence)/d ln(speed)`` sum to one: the first is the stride share.

    Args:
        frame: A ``steady_minutes`` frame.
        windows: ``comparison_windows``.

    Returns:
        Window key -> share (0-1, clipped), or ``None`` where the window's paces
        are too uniform to fit it.
    """
    out = {}
    for window in windows:
        part = frame[window.holds(frame['start_time_local'])]
        part = part[(part['stride_cm'] > 0) & (part['speed_mps'] > 0)]
        if len(part) < 10:
            out[window.key] = None
            continue
        x = np.log(part['speed_mps'].to_numpy(dtype=float))
        y = np.log(part['stride_cm'].to_numpy(dtype=float))
        if np.std(x) < _MIN_LOG_SPEED_SD:
            out[window.key] = None
            continue
        slope = float(np.polyfit(x, y, 1)[0])
        out[window.key] = float(np.clip(slope, 0.0, 1.0))
    return out


def best_times(
    detail: pd.DataFrame,
    streams_by_id: dict,
    profile: AthleteProfile,
    windows: list[Window],
    cfg: AnalysisConfig = DEFAULTS,
) -> dict:
    """The fastest stretch over each standard distance, per window.

    Args:
        detail: The run detail frame.
        streams_by_id: Activity id -> stream.
        profile: Athlete profile, for the heart-rate reserve.
        windows: ``comparison_windows``.
        cfg: Analysis configuration.

    Returns:
        Distance (m) -> window key -> ``{'time_s', 'activity_id',
        'start_time_local', 'maximal'}`` or ``None``. ``maximal`` is ``None``
        when there is no heart rate to judge it by.
    """
    reserve = None
    if (
        profile is not None
        and profile.hr_max is not None
        and profile.hr_rest is not None
    ):
        reserve = float(profile.hr_max) - float(profile.hr_rest)
        reserve = reserve if reserve > 0 else None
    found: dict[float, dict] = {
        d: dict.fromkeys(w.key for w in windows) for d in cfg.progress_best_distances_m
    }
    if detail is None or detail.empty:
        return found
    for window in windows:
        runs = detail[window.holds(detail['start_time_local'])]
        for row in runs[['activity_id', 'start_time_local']].itertuples(index=False):
            stream = streams_by_id.get(str(row.activity_id))
            if stream is None:
                continue
            for metres in cfg.progress_best_distances_m:
                effort = efforts.fastest_over_distance(stream, metres)
                if effort is None:
                    continue
                best = found[metres][window.key]
                if best is not None and best['time_s'] <= effort['time_s']:
                    continue
                maximal = None
                if reserve is not None and effort['avg_hr'] is not None:
                    frac = (effort['avg_hr'] - float(profile.hr_rest)) / reserve
                    maximal = bool(
                        frac >= efforts.maximal_hr_frac(effort['time_s'], cfg)
                    )
                found[metres][window.key] = {
                    'time_s': effort['time_s'],
                    'activity_id': str(row.activity_id),
                    'start_time_local': row.start_time_local,
                    'maximal': maximal,
                }
    return found


OTHER_METRICS = (
    'weekly_km',
    'runs_per_week',
    'longest_km',
    'long_run_decoupling',
    'perf_index',
    'garmin_vo2max',
)


def other_trends(
    detail: pd.DataFrame,
    activities: pd.DataFrame,
    windows: list[Window],
    cfg: AnalysisConfig = DEFAULTS,
) -> dict:
    """Volume, long-run decoupling, performance index and Garmin VO2max per window.

    Args:
        detail: The run detail frame.
        activities: The activity frame (for Garmin's own ``vo2max``).
        windows: ``comparison_windows``.
        cfg: Analysis configuration.

    Returns:
        Metric key (``OTHER_METRICS``) -> window key -> value or ``None``.
    """
    out = {m: {} for m in OTHER_METRICS}
    weeks = float(cfg.progress_window_weeks)
    for window in windows:
        runs = (
            detail[window.holds(detail['start_time_local'])]
            if detail is not None and not detail.empty
            else pd.DataFrame()
        )
        k = window.key
        if runs.empty:
            for m in OTHER_METRICS:
                out[m][k] = None
            continue
        dist = pd.to_numeric(runs['distance_m'], errors='coerce')
        out['weekly_km'][k] = float(dist.sum() / 1000.0 / weeks)
        out['runs_per_week'][k] = float(len(runs) / weeks)
        out['longest_km'][k] = (
            float(dist.max() / 1000.0) if dist.notna().any() else None
        )
        long = runs[
            pd.to_numeric(runs['duration_s'], errors='coerce') >= cfg.long_run_min_s
        ]
        dec = pd.to_numeric(long['decoupling_pct'], errors='coerce').dropna()
        out['long_run_decoupling'][k] = float(dec.median()) if len(dec) else None
        perf = pd.to_numeric(runs['perf_index'], errors='coerce').dropna()
        out['perf_index'][k] = float(perf.median()) if len(perf) else None
        vo2 = None
        if (
            activities is not None
            and not activities.empty
            and 'vo2max' in activities.columns
        ):
            acts = activities[window.holds(activities['start_time_local'])]
            values = pd.to_numeric(acts['vo2max'], errors='coerce').dropna()
            vo2 = float(values.median()) if len(values) else None
        out['garmin_vo2max'][k] = vo2
    return out


# --- orchestration --------------------------------------------------------------------


def build_progress(
    detail: pd.DataFrame,
    activities: pd.DataFrame,
    wellness: pd.DataFrame | None,
    streams_by_id: dict,
    profile: AthleteProfile,
    cfg: AnalysisConfig = DEFAULTS,
) -> Progress | None:
    """Everything the Progress tab shows.

    Args:
        detail: The run detail frame.
        activities: The activity frame.
        wellness: Daily wellness, or ``None``.
        streams_by_id: Activity id -> stream.
        profile: Athlete profile.
        cfg: Analysis configuration.

    Returns:
        A ``Progress``, or ``None`` with no runs at all.
    """
    if detail is None or detail.empty:
        return None
    end = pd.to_datetime(detail['start_time_local'], errors='coerce').max()
    if pd.isna(end):
        return None
    windows = comparison_windows(end, cfg)
    result = Progress(windows=windows)
    result.runs = {
        w.key: int(w.holds(detail['start_time_local']).sum()) for w in windows
    }

    minutes = steady_minutes(detail, streams_by_id, cfg)
    if minutes.empty:
        result.heart_reason = (
            'No run has a stream with steady, flat minutes to compare.'
        )
    else:
        result.form = form_at_pace(minutes, windows, cfg)
        result.speed_up = speed_up_share(minutes, windows)
        conditioned = with_conditions(minutes, detail, wellness, cfg)
        model = fit_heart_model(conditioned, cfg)
        if model is None:
            result.heart_reason = (
                f'Needs steady minutes from at least {2 * cfg.progress_cv_folds} runs '
                'to tell fitness from the day’s conditions.'
            )
        else:
            result.model = model
            result.reference = {c.key: c.median for c in model.kept()}
            result.heart = heart_at_pace(
                adjusted_hr(conditioned, model, cfg), windows, cfg
            )
            if result.heart is None:
                result.heart_reason = (
                    'Not enough steady minutes in the last eight weeks.'
                )
    result.bests = best_times(detail, streams_by_id, profile, windows, cfg)
    result.others = other_trends(detail, activities, windows, cfg)
    return result
