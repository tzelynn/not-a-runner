"""Race time from fitness, as an ensemble of published predictors.

No single model is trustworthy across the range. Daniels' VDOT tables are the
general-purpose answer but assume the athlete's endurance profile matches the
table's. Riegel is well calibrated up to the half marathon and significantly
fast at the marathon. Critical speed is only meaningful over the few minutes the
model was built for. Tanda predicts the marathon from training volume and so is
the only member that knows the athlete has to *survive* the distance.

So all four are computed where they apply, combined by inverse-variance
weighting, and their disagreement is folded into the reported interval. A
prediction resting on one member is tiered down and says so.

Sources: Daniels & Gilbert 1979; Riegel, American Scientist 69(3):285-290, 1981;
Vickers & Vertosick, BMC Sports Sci Med Rehabil 8:26, 2016; Tanda, J Sports Sci
Med 10(3):522-530, 2011; Jones et al. critical-power review, PMC8192409.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import brentq

from . import zones
from .config import DEFAULTS, AnalysisConfig
from .environment import temp_slowdown_pct

#: Official distances. The half and the marathon are the real ones, not 21.1/42.2.
STANDARD_DISTANCES: dict[str, float] = {
    '5k': 5000.0,
    '10k': 10000.0,
    'half': 21097.5,
    'marathon': 42195.0,
}

#: The z-multiplier for an 80% two-sided interval.
_Z = {80.0: 1.2816, 90.0: 1.6449, 95.0: 1.9600}

#: Riegel needs a spread of durations before its slope means anything.
_MIN_RIEGEL_POINTS = 3
_MIN_RIEGEL_SPREAD = 3.0

#: Sigma floor for a member with no published error, as a fraction of its time.
#: Daniels and Riegel publish no per-athlete error, so they carry a nominal 2%.
_NOMINAL_SIGMA_FRAC = 0.02


@dataclass(frozen=True)
class PredictionMember:
    """One predictor's answer, or its reason for having none.

    Attributes:
        name: Display name of the model.
        time_s: Predicted finish time in seconds, or ``None``.
        sigma_s: This member's own standard error in seconds, or ``None``.
        source: Citation for the model.
        unavailable_reason: Why this member could not be used, or ``None``.
    """

    name: str
    time_s: float | None
    sigma_s: float | None
    source: str
    unavailable_reason: str | None


@dataclass(frozen=True)
class RacePrediction:
    """The combined prediction and the evidence behind it.

    Attributes:
        distance_m: Race distance.
        time_s: Point estimate in seconds.
        lo_s: Fast end of the interval.
        hi_s: Slow end of the interval.
        interval_pct: Width of that interval.
        vdot: The fitness the prediction was made from.
        members: Every model tried, used or not.
        confidence: ``modelled`` / ``indicative`` / ``single-model``.
        caveat: What weakens this prediction, or ``None``.
    """

    distance_m: float
    time_s: float
    lo_s: float
    hi_s: float
    interval_pct: float
    vdot: float
    members: list[PredictionMember]
    confidence: str
    caveat: str | None


def time_at_vdot(vdot: float | None, distance_m: float) -> float | None:
    """Time to cover ``distance_m`` at ``vdot``, per Daniels-Gilbert.

    The fixed point of ``zones.velocity_at_vdot``: the time whose sustainable
    velocity covers exactly this distance in exactly that time. Distance
    covered rises monotonically with duration, so the root is unique.

    Args:
        vdot: Fitness in ml/kg/min.
        distance_m: Race distance in metres.

    Returns:
        Seconds, or ``None`` when the inputs cannot support a solve.
    """
    if vdot is None or not np.isfinite(vdot) or vdot <= 0:
        return None
    if distance_m is None or not np.isfinite(distance_m) or distance_m <= 0:
        return None

    def covered(t_s: float) -> float:
        return zones.velocity_at_vdot(vdot, t_s) * (t_s / 60.0) - distance_m

    lo, hi = 10.0, 60.0 * 60.0 * 12.0
    try:
        if covered(lo) > 0 or covered(hi) < 0:
            return None
        return float(brentq(covered, lo, hi))
    except ValueError, RuntimeError:
        return None


def riegel_time(t_ref_s: float, d_ref_m: float, d_target_m: float, k: float) -> float:
    """Riegel's ``T2 = T1 * (D2/D1)^k``."""
    return float(t_ref_s * (d_target_m / d_ref_m) ** k)


def riegel_exponent(
    curve: pd.DataFrame, distance_m: float, cfg: AnalysisConfig = DEFAULTS
) -> tuple[float, int]:
    """The athlete's own fatigue exponent, shrunk toward the population prior.

    Fits ``log t = a + k log d`` over the mean-maximal curve. With few points
    the fitted slope is noise, so it is shrunk toward the prior in proportion
    to how much evidence there is, and clamped to the published spread across
    training levels either way.

    Args:
        curve: A ``efforts.mean_maximal_curve`` frame.
        distance_m: The race distance; selects the marathon prior for long races.
        cfg: Analysis configuration.

    Returns:
        ``(k, n_points_used)``. ``n`` is 0 when the prior was used unchanged.
    """
    prior = (
        cfg.riegel_k_marathon_prior
        if distance_m >= STANDARD_DISTANCES['half']
        else cfg.riegel_k_prior
    )
    points = _riegel_points(curve)
    if points is None:
        return prior, 0
    durations, distances = points

    slope = float(np.polyfit(np.log(distances), np.log(durations), 1)[0])
    if not np.isfinite(slope):
        return prior, 0

    n = len(durations)
    shrunk = (n * slope + _MIN_RIEGEL_POINTS * prior) / (n + _MIN_RIEGEL_POINTS)
    return float(np.clip(shrunk, cfg.riegel_k_min, cfg.riegel_k_max)), n


def _riegel_points(curve: pd.DataFrame) -> tuple[np.ndarray, np.ndarray] | None:
    """Durations and distances usable for a Riegel fit, or ``None``."""
    if curve is None or curve.empty:
        return None
    if not {'duration_s', 'distance_m'} <= set(curve.columns):
        return None
    durations = pd.to_numeric(curve['duration_s'], errors='coerce').to_numpy(float)
    distances = pd.to_numeric(curve['distance_m'], errors='coerce').to_numpy(float)
    keep = np.isfinite(durations) & np.isfinite(distances)
    keep &= (durations > 0) & (distances > 0)
    durations, distances = durations[keep], distances[keep]
    if len(durations) < _MIN_RIEGEL_POINTS:
        return None
    if durations.max() / durations.min() < _MIN_RIEGEL_SPREAD:
        return None
    return durations, distances


def tanda_pace(
    weekly_km: float, train_pace_s_per_km: float, cfg: AnalysisConfig = DEFAULTS
) -> float:
    """Marathon pace from mean weekly distance and mean training pace.

    ``Pm = c0 + c1*exp(c2*K) + c3*P`` over the eight weeks before the race
    (Tanda 2011). The only member that knows volume determines whether the
    athlete can hold the pace for the whole distance.
    """
    return float(
        cfg.tanda_c0
        + cfg.tanda_c1 * math.exp(cfg.tanda_c2 * weekly_km)
        + cfg.tanda_c3 * train_pace_s_per_km
    )


def predict_time(
    vdot: float | None,
    distance_m: float,
    *,
    curve: pd.DataFrame | None = None,
    cs_fit=None,
    weekly_km: float | None = None,
    train_pace: float | None = None,
    sigma_vdot: float = 0.0,
    temp_c: float | None = None,
    cfg: AnalysisConfig = DEFAULTS,
) -> RacePrediction | None:
    """Combine every applicable predictor into one time and one interval.

    Args:
        vdot: Fitness in ml/kg/min.
        distance_m: Race distance in metres.
        curve: Mean-maximal curve, for the individualised Riegel exponent.
        cs_fit: A ``trends.CriticalSpeedFit``, used only inside its window.
        weekly_km: Mean weekly distance over the eight weeks before the race.
        train_pace: Mean training pace over the same window, in s/km.
        sigma_vdot: Uncertainty in ``vdot``, propagated into the interval.
        temp_c: Race-day temperature. Without it the prediction is temperate.
        cfg: Analysis configuration.

    Returns:
        A ``RacePrediction``, or ``None`` when no member could be computed.
    """
    if vdot is None or not np.isfinite(vdot) or vdot <= 0:
        return None
    if distance_m is None or not np.isfinite(distance_m) or distance_m <= 0:
        return None

    members = [
        _daniels_member(vdot, distance_m),
        _riegel_member(vdot, distance_m, curve, cfg),
        _cs_member(cs_fit, distance_m, cfg),
        _tanda_member(distance_m, weekly_km, train_pace, cfg),
    ]
    usable = [m for m in members if m.time_s is not None]
    if not usable:
        return None

    time_s, lo_s, hi_s = _combine(usable, cfg)
    time_s, lo_s, hi_s = _widen_for_fitness(
        time_s, lo_s, hi_s, vdot, distance_m, sigma_vdot, cfg
    )
    if temp_c is not None:
        factor = 1.0 + temp_slowdown_pct(float(temp_c), cfg) / 100.0
        time_s, lo_s, hi_s = time_s * factor, lo_s * factor, hi_s * factor

    confidence, caveat = _tier(usable, time_s, cfg)
    return RacePrediction(
        distance_m=float(distance_m),
        time_s=float(time_s),
        lo_s=float(lo_s),
        hi_s=float(hi_s),
        interval_pct=cfg.race_interval_pct,
        vdot=float(vdot),
        members=members,
        confidence=confidence,
        caveat=caveat,
    )


def _daniels_member(vdot: float, distance_m: float) -> PredictionMember:
    source = 'Daniels & Gilbert 1979, Oxygen Power.'
    t = time_at_vdot(vdot, distance_m)
    if t is None:
        return PredictionMember(
            'Daniels VDOT', None, None, source, 'The VDOT solve did not converge.'
        )
    return PredictionMember('Daniels VDOT', t, t * _NOMINAL_SIGMA_FRAC, source, None)


def _riegel_member(
    vdot: float, distance_m: float, curve: pd.DataFrame | None, cfg: AnalysisConfig
) -> PredictionMember:
    source = (
        'Riegel, American Scientist 69(3):285-290, 1981; exponent range and '
        'marathon prior from Vickers & Vertosick, BMC Sports Sci Med Rehabil '
        '8:26, 2016.'
    )
    anchor = _riegel_anchor(curve, cfg)
    if anchor is None:
        return PredictionMember(
            'Riegel',
            None,
            None,
            source,
            'No effort hard enough to count as maximal, so there is nothing to '
            'extrapolate a race from.',
        )
    d_ref, t_ref = anchor
    k, n = riegel_exponent(curve, distance_m, cfg)
    t = riegel_time(t_ref, d_ref, distance_m, k)
    # An exponent fitted from few points is barely the athlete's own, so the
    # member's error shrinks as the evidence for k grows.
    sigma = t * (_NOMINAL_SIGMA_FRAC + 0.02 / max(1, n))
    return PredictionMember('Riegel', t, sigma, source, None)


def _riegel_anchor(
    curve: pd.DataFrame | None, cfg: AnalysisConfig
) -> tuple[float, float] | None:
    """The longest *maximal* effort on the curve, as ``(distance_m, time_s)``.

    Riegel extrapolates from a race. Anchoring it on an easy long run instead
    predicts what that pace would extrapolate to, which is not a race time and
    is not worth cross-checking Daniels against — the same error as feeding
    whole activities to a critical-speed fit. So the anchor is gated on heart
    rate even though the exponent is fitted from the whole curve shape.
    """
    if curve is None or curve.empty or 'hr_frac' not in curve.columns:
        return None
    gated = curve[curve['hr_frac'].notna()]
    gated = gated[gated['hr_frac'] >= cfg.race_maximal_hr_frac]
    points = _riegel_points(gated)
    if points is None:
        # a single maximal effort is still a usable anchor, even when there are
        # too few to fit a slope from
        usable = gated[(gated['duration_s'] > 0) & (gated['distance_m'] > 0)]
        if usable.empty:
            return None
        best = usable.loc[usable['duration_s'].idxmax()]
        return float(best['distance_m']), float(best['duration_s'])
    durations, distances = points
    best = int(np.argmax(durations))
    return float(distances[best]), float(durations[best])


def _cs_member(cs_fit, distance_m: float, cfg: AnalysisConfig) -> PredictionMember:
    source = 'Critical-power model; Jones et al. review, PMC8192409.'
    if cs_fit is None or cs_fit.cs is None or cs_fit.cs <= 0:
        return PredictionMember(
            'Critical speed', None, None, source, 'No critical-speed fit.'
        )
    if cs_fit.confidence == 'insufficient':
        return PredictionMember(
            'Critical speed', None, None, source, 'Not enough distinct efforts to fit.'
        )
    d_prime = cs_fit.d_prime or 0.0
    if d_prime <= 0:
        return PredictionMember(
            'Critical speed',
            None,
            None,
            source,
            "A negative intercept is not a D' — the fitted efforts were not maximal.",
        )
    t = (distance_m - d_prime) / cs_fit.cs
    if not np.isfinite(t) or not cfg.cs_min_dur_s <= t <= 1800.0:
        return PredictionMember(
            'Critical speed',
            None,
            None,
            source,
            'The model only holds for efforts of roughly 2 to 30 minutes.',
        )
    return PredictionMember('Critical speed', t, t * 0.03, source, None)


def _tanda_member(
    distance_m: float,
    weekly_km: float | None,
    train_pace: float | None,
    cfg: AnalysisConfig,
) -> PredictionMember:
    source = 'Tanda, J Sports Sci Med 10(3):522-530, 2011.'
    if abs(distance_m - STANDARD_DISTANCES['marathon']) > 500.0:
        return PredictionMember(
            'Tanda', None, None, source, 'Published for the marathon only.'
        )
    if not weekly_km or not train_pace or weekly_km <= 0 or train_pace <= 0:
        return PredictionMember(
            'Tanda',
            None,
            None,
            source,
            'Needs eight weeks of weekly distance and mean training pace.',
        )
    t = tanda_pace(weekly_km, train_pace, cfg) * distance_m / 1000.0
    return PredictionMember('Tanda', t, cfg.tanda_rmse_s, source, None)


def _combine(
    members: list[PredictionMember], cfg: AnalysisConfig
) -> tuple[float, float, float]:
    """Inverse-variance weighted mean, widened by the spread between members."""
    times = np.array([m.time_s for m in members], dtype=float)
    sigmas = np.array(
        [
            m.sigma_s if m.sigma_s else t * _NOMINAL_SIGMA_FRAC
            for m, t in zip(members, times, strict=True)
        ],
        dtype=float,
    )
    sigmas = np.where(sigmas > 0, sigmas, 1.0)

    weights = 1.0 / sigmas**2
    point = float(np.sum(weights * times) / np.sum(weights))
    sigma_within = float(math.sqrt(1.0 / np.sum(weights)))
    # Models disagreeing is itself evidence of uncertainty, over and above each
    # model's own error — so the spread enters the interval rather than being
    # averaged away.
    sigma_between = float((times.max() - times.min()) / 2.0)
    sigma = math.hypot(sigma_within, sigma_between)

    z = _Z.get(cfg.race_interval_pct, 1.2816)
    return point, point - z * sigma, point + z * sigma


def _widen_for_fitness(
    time_s: float,
    lo_s: float,
    hi_s: float,
    vdot: float,
    distance_m: float,
    sigma_vdot: float,
    cfg: AnalysisConfig,
) -> tuple[float, float, float]:
    """Fold uncertainty in the fitness estimate into the time interval."""
    if not sigma_vdot or sigma_vdot <= 0:
        return time_s, lo_s, hi_s
    z = _Z.get(cfg.race_interval_pct, 1.2816)
    fast = time_at_vdot(vdot + z * sigma_vdot, distance_m)
    slow = time_at_vdot(vdot - z * sigma_vdot, distance_m)
    if fast is None or slow is None:
        return time_s, lo_s, hi_s
    centre = time_at_vdot(vdot, distance_m) or time_s
    # Map the fitness interval onto the ensemble's own scale, then combine.
    lo_extra = max(0.0, (centre - fast) * time_s / centre)
    hi_extra = max(0.0, (slow - centre) * time_s / centre)
    return time_s, lo_s - lo_extra, hi_s + hi_extra


def _tier(
    members: list[PredictionMember], time_s: float, cfg: AnalysisConfig
) -> tuple[str, str | None]:
    """Confidence tier and the caveat that goes with it."""
    if len(members) < 2:
        return (
            'single-model',
            f'Only {members[0].name} could be computed, so there is no '
            'cross-check on this prediction.',
        )
    times = [m.time_s for m in members]
    spread_pct = (max(times) - min(times)) / time_s * 100.0
    if spread_pct > cfg.race_spread_warn_pct:
        return (
            'indicative',
            f'The models disagree by {spread_pct:.0f}% — wider than the '
            f'{cfg.race_spread_warn_pct:.0f}% this report treats as agreement. '
            'Read the range, not the middle.',
        )
    return 'modelled', None
