"""Race time from fitness, as an ensemble of published predictors.

No single model is trustworthy across the range. Daniels' VDOT tables are the
general-purpose answer but assume the athlete's endurance profile matches the
table's. Riegel is well calibrated up to the half marathon and significantly
fast at the marathon. Critical speed is only meaningful over the few minutes the
model was built for. Tanda predicts the marathon from training volume and so is
the only member that knows the athlete has to *survive* the distance. The
endurance-profile member is the athlete's own Peronnet-Thibault curve, and the
only one fitted to the shape of their efforts rather than to the level.

So all five are computed where they apply, combined by weighted least squares,
and the disagreement they cannot themselves account for is folded into the
reported interval. A prediction resting on one member is tiered down and says
so.

Four things weight the members that the parent design did not:

* **Extrapolation is priced.** A member anchored on a five-minute interval
  predicting a ninety-minute race is doing something a member anchored on an
  hour is not, so each member declares the duration it stands on and its sigma
  grows with the log of how far it has to reach.
* **Daniels is widened by endurance-profile mismatch.** Its error there is not
  random: an athlete whose own curve falls away faster than the table's is
  predicted fast by it, every time. The mismatch is measured in published SDs of
  the endurance index and inflates that member's error accordingly.
* **Only unexplained disagreement is charged.** Members carrying a fourteen
  minute error bar are expected to land fourteen minutes apart; taking their raw
  spread as extra variance charges it twice, and on a real history that was
  nearly nine minutes of interval the evidence did not support. DerSimonian &
  Laird's ``tau²`` is the excess their own errors do not explain, and ``I²`` is
  what tiers the prediction down.
* **The members are not independent.** The endurance-corrected member *is* the
  Daniels member with a shape correction on it, so each declares a ``family``
  and the combination is generalised least squares over that correlation rather
  than an inverse-variance mean that counts one estimate twice.

Then ``durability`` applies what no pace model can see — this athlete's own
fatigue resistance and whether their training volume supports the distance.

Sources: Daniels & Gilbert 1979; Riegel, American Scientist 69(3):285-290, 1981;
Vickers & Vertosick, BMC Sports Sci Med Rehabil 8:26, 2016; Tanda, J Sports Sci
Med 10(3):522-530, 2011; Jones et al. critical-power review, PMC8192409;
Peronnet & Thibault, J Appl Physiol 67(1):453-465, 1989; DerSimonian & Laird,
Control Clin Trials 7(3):177-188, 1986; Higgins & Thompson, Stat Med
21(11):1539-1558, 2002. See
docs/superpowers/specs/2026-09-06-personalised-race-prediction-design.md and
docs/superpowers/specs/2026-09-11-prediction-reliability-design.md.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import brentq

from . import durability as durability_mod
from . import efforts as efforts_mod
from . import endurance as endurance_mod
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

#: The Daniels table and the endurance correction applied to it are one
#: estimate re-priced, not two independent ones. They share a family so the
#: combination does not count them as two votes.
_DANIELS_FAMILY = 'daniels'


@dataclass(frozen=True)
class PredictionMember:
    """One predictor's answer, or its reason for having none.

    Attributes:
        name: Display name of the model.
        time_s: Predicted finish time in seconds, or ``None``.
        sigma_s: This member's own standard error in seconds, or ``None``.
        source: Citation for the model.
        unavailable_reason: Why this member could not be used, or ``None``.
        anchor_s: Duration of the effort this member stands on, in seconds, or
            ``None`` for a model fitted at the race distance itself. How far
            the member has to reach from here prices its error.
        extrapolation: How many e-folds it reached, once priced. ``None``
            until the member is weighted.
        family: Which underlying estimate this member re-prices. Members
            sharing a family are strongly correlated and must not be counted
            as independent votes — the endurance-corrected member *is* the
            Daniels member with a shape correction on it. Defaults to the
            member's own name, which makes an unfamilied member its own
            family.
    """

    name: str
    time_s: float | None
    sigma_s: float | None
    source: str
    unavailable_reason: str | None
    anchor_s: float | None = None
    extrapolation: float | None = None
    family: str = ''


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
        endurance: The athlete's fitted endurance profile, or ``None``.
        daniels_ei: The endurance index Daniels' table assumes at this VDOT,
            for comparison with the athlete's own.
        derate: The durability and readiness adjustment applied, or ``None``.
        raw_time_s: The ensemble's time *before* that adjustment, so the
            report can show what it moved.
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
    endurance: endurance_mod.EnduranceProfile | None = None
    daniels_ei: float | None = None
    derate: durability_mod.Derate | None = None
    raw_time_s: float | None = None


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
    endurance: endurance_mod.EnduranceProfile | None = None,
    durability: durability_mod.Durability | None = None,
    readiness: durability_mod.Readiness | None = None,
    vdot_anchor_s: float | None = None,
    cfg: AnalysisConfig = DEFAULTS,
) -> RacePrediction | None:
    """Combine every applicable predictor into one time and one interval.

    The order matters and is the order of the design spec: compute every
    member, price how far each had to extrapolate, combine by inverse variance,
    widen for uncertainty in the fitness itself, adjust for heat, and only then
    apply the durability and readiness derate. The derate is last because it is
    about the athlete on the day rather than about any model, and it is
    reported separately for the same reason.

    Args:
        vdot: Fitness in ml/kg/min.
        distance_m: Race distance in metres.
        curve: Mean-maximal curve, for the individualised Riegel exponent.
        cs_fit: A ``trends.CriticalSpeedFit``, used only inside its window.
        weekly_km: Mean weekly distance over the eight weeks before the race.
        train_pace: Mean training pace over the same window, in s/km.
        sigma_vdot: Uncertainty in ``vdot``, propagated into the interval.
        temp_c: Race-day temperature. Without it the prediction is temperate.
        endurance: The athlete's own ``endurance.EnduranceProfile``. Supplies
            the fifth member and widens Daniels where the two disagree.
        durability: A ``durability.Durability``, for the derate.
        readiness: A ``durability.Readiness``, for the derate.
        vdot_anchor_s: Duration of the effort the VDOT was calibrated from.
            Without it Daniels is treated as anchored at ``cfg.ei_t_mas_s``,
            which is the shortest defensible assumption and so the most
            conservative one.
        cfg: Analysis configuration.

    Returns:
        A ``RacePrediction``, or ``None`` when no member could be computed.
    """
    if vdot is None or not np.isfinite(vdot) or vdot <= 0:
        return None
    if distance_m is None or not np.isfinite(distance_m) or distance_m <= 0:
        return None

    daniels_ei = endurance_mod.daniels_endurance_index(vdot, cfg)
    daniels = _daniels_member(
        vdot, distance_m, vdot_anchor_s, endurance, daniels_ei, cfg
    )
    members = [
        daniels,
        _endurance_member(endurance, daniels, daniels_ei, cfg),
        _riegel_member(vdot, distance_m, curve, cfg),
        _cs_member(cs_fit, distance_m, cfg),
        _tanda_member(distance_m, weekly_km, train_pace, cfg),
    ]
    members = [_price_extrapolation(m, cfg) for m in members]
    usable = [m for m in members if m.time_s is not None]
    if not usable:
        return None

    time_s, lo_s, hi_s, i_squared = _combine(usable, cfg)
    time_s, lo_s, hi_s = _widen_for_fitness(
        time_s, lo_s, hi_s, vdot, distance_m, sigma_vdot, cfg
    )
    if temp_c is not None:
        factor = 1.0 + temp_slowdown_pct(float(temp_c), cfg) / 100.0
        time_s, lo_s, hi_s = time_s * factor, lo_s * factor, hi_s * factor

    raw_time_s = time_s
    adjustment = durability_mod.derate(time_s, durability, readiness, cfg)
    factor = adjustment.factor
    time_s, lo_s, hi_s = time_s * factor, lo_s * factor, hi_s * factor

    confidence, caveat = _tier(usable, time_s, i_squared, cfg)
    caveat = _with_profile_caveat(caveat, endurance, adjustment)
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
        endurance=endurance,
        daniels_ei=daniels_ei,
        derate=adjustment,
        raw_time_s=float(raw_time_s),
    )


def _price_extrapolation(
    member: PredictionMember, cfg: AnalysisConfig
) -> PredictionMember:
    """Grow a member's sigma with how far it had to reach from its anchor.

    A model anchored on a five-minute effort and asked about a ninety-minute
    race has reached almost three e-folds; one anchored on an hour has reached
    half of one. Treating those two answers as equally precise is what lets a
    short interval decide a long race. Members with no anchor (Tanda is fitted
    at the marathon and applied only there) are returned unchanged.
    """
    if member.time_s is None or member.sigma_s is None or not member.anchor_s:
        return member
    if member.anchor_s <= 0 or member.time_s <= 0:
        return member
    reach = abs(math.log(member.time_s / member.anchor_s))
    sigma = member.sigma_s * (1.0 + cfg.race_extrapolation_sigma * reach)
    return PredictionMember(
        member.name,
        member.time_s,
        float(sigma),
        member.source,
        member.unavailable_reason,
        member.anchor_s,
        float(reach),
        member.family,
    )


def _with_profile_caveat(
    caveat: str | None,
    endurance: endurance_mod.EnduranceProfile | None,
    adjustment: durability_mod.Derate,
) -> str | None:
    """Fold the endurance-profile caveat into the prediction's own."""
    parts = [c for c in (caveat, endurance.caveat if endurance else None) if c]
    if adjustment.capped:
        parts.append(adjustment.reasons[-1])
    return ' '.join(parts) if parts else None


def _daniels_member(
    vdot: float,
    distance_m: float,
    vdot_anchor_s: float | None,
    endurance: endurance_mod.EnduranceProfile | None,
    daniels_ei: float | None,
    cfg: AnalysisConfig,
) -> PredictionMember:
    """Daniels' table, widened where the athlete's endurance profile disagrees.

    The table is a one-parameter model: one VDOT fixes the time at every
    distance through a population-average fall-off. Where the athlete's own
    fall-off differs, the table is not noisy about this race, it is
    systematically wrong about it — always in the same direction — so the
    mismatch inflates this member's error rather than being averaged away. One
    published SD of the endurance index roughly doubles the error bar.
    """
    source = (
        'Daniels & Gilbert 1979, Oxygen Power; endurance-index spread from '
        'Peronnet, Thibault, Rhodes & McKenzie, Med Sci Sports Exerc '
        '19(6):610-615, 1987.'
    )
    t = time_at_vdot(vdot, distance_m)
    if t is None:
        return PredictionMember(
            'Daniels VDOT', None, None, source, 'The VDOT solve did not converge.'
        )
    sigma = t * _NOMINAL_SIGMA_FRAC
    if endurance is not None and daniels_ei is not None and cfg.ei_prior_sd > 0:
        mismatch = abs(endurance.ei - daniels_ei) / cfg.ei_prior_sd
        sigma *= 1.0 + cfg.race_daniels_ei_sigma * mismatch
    anchor = vdot_anchor_s if vdot_anchor_s and vdot_anchor_s > 0 else cfg.ei_t_mas_s
    return PredictionMember(
        'Daniels VDOT', t, sigma, source, None, float(anchor), family=_DANIELS_FAMILY
    )


def _endurance_member(
    endurance: endurance_mod.EnduranceProfile | None,
    daniels: PredictionMember,
    daniels_ei: float | None,
    cfg: AnalysisConfig,
) -> PredictionMember:
    """Daniels' answer, re-priced with the athlete's own fall-off with duration.

    The level and the shape come from different places on purpose. Daniels'
    table is good at the level — it is calibrated against a real effort through
    the VDOT — and structurally blind to the shape, because one number cannot
    encode both. The athlete's own mean-maximal curve is the opposite: its
    shape is measured, and its level is whatever intensity they happened to run
    those windows at. So the level is taken from Daniels and only the
    *extrapolation* from the anchor out to race duration is re-run on the
    athlete's index:

        correction = (1 + EI_own/100 * ln(t/t_anchor))
                     / (1 + EI_table/100 * ln(t/t_anchor))

    At the anchor the two agree by construction, and they diverge exactly as
    far as the two indices do. A standalone member built on the curve's own
    level was tried first and is not what ships: on a history whose long
    efforts are easy runs it predicts a level nobody could race.
    """
    source = (
        'Peronnet & Thibault, J Appl Physiol 67(1):453-465, 1989, applied to '
        "the Daniels prediction using your own curve's fall-off with duration."
    )
    if endurance is None or endurance.confidence == 'prior':
        return PredictionMember(
            'Endurance-corrected VDOT',
            None,
            None,
            source,
            'No efforts of seven minutes or more spanning enough of a range to '
            'fit your own fall-off with duration, so this would only repeat '
            'the Daniels answer.',
        )
    if daniels.time_s is None or daniels_ei is None or not daniels.anchor_s:
        return PredictionMember(
            'Endurance-corrected VDOT',
            None,
            None,
            source,
            'There is no Daniels prediction to correct.',
        )

    reach = math.log(daniels.time_s / daniels.anchor_s)
    own = 1.0 + endurance.ei / 100.0 * reach
    table = 1.0 + daniels_ei / 100.0 * reach
    if own <= 0 or table <= 0:
        return PredictionMember(
            'Endurance-corrected VDOT',
            None,
            None,
            source,
            'The correction reaches past where the logarithmic model holds.',
        )
    ratio = float(
        np.clip(
            table / own,
            1.0 - cfg.ei_max_correction_pct / 100.0,
            1.0 + cfg.ei_max_correction_pct / 100.0,
        )
    )
    t = daniels.time_s * ratio
    # The correction is a difference between two indices, so its error is the
    # published between-athlete SD of the index carried through the same reach.
    index_sigma = abs(cfg.ei_prior_sd / 100.0 * reach) * t
    sigma = math.hypot(t * _NOMINAL_SIGMA_FRAC, index_sigma)
    if endurance.confidence == 'weak':
        sigma *= 2.0
    return PredictionMember(
        'Endurance-corrected VDOT',
        t,
        sigma,
        source,
        None,
        float(daniels.anchor_s),
        family=_DANIELS_FAMILY,
    )


def _riegel_member(
    vdot: float, distance_m: float, curve: pd.DataFrame | None, cfg: AnalysisConfig
) -> PredictionMember:
    source = (
        'Riegel, American Scientist 69(3):285-290, 1981; exponent range and '
        'marathon prior from Vickers & Vertosick, BMC Sports Sci Med Rehabil '
        '8:26, 2016.'
    )
    anchor = _riegel_anchor(curve, cfg, vdot)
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
    # Riegel carries its own measured error, not the nominal one: it is
    # published as significantly fast at long distances and its errors skew
    # toward optimism. On top of that, an exponent fitted from few points is
    # barely the athlete's own, so the member tightens as the evidence for k
    # grows.
    sigma = t * (cfg.riegel_sigma_frac + 0.02 / max(1, n))
    return PredictionMember('Riegel', t, sigma, source, None, float(t_ref))


def _riegel_anchor(
    curve: pd.DataFrame | None, cfg: AnalysisConfig, vdot: float | None = None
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
    gated = efforts_mod.gate_maximal(curve, cfg)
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
    window_mid = (cfg.cs_min_dur_s + cfg.cs_max_dur_s) / 2.0
    return PredictionMember(
        'Critical speed', t, t * 0.03, source, None, float(window_mid)
    )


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
) -> tuple[float, float, float, float]:
    """Combine the members, charging only the disagreement they cannot explain.

    Two corrections to a plain inverse-variance mean, both of which the
    shipping version got wrong in the same direction — too wide, then too
    confident:

    **Heterogeneity is estimated, not assumed.** Members carrying a fourteen
    minute sigma are *expected* to land fourteen minutes apart, so taking the
    raw spread as between-model variance charges it twice. DerSimonian & Laird
    1986 give the excess — the part their own error bars do not already
    explain — and on a real history that excess was exactly zero while the raw
    spread was charging nearly nine minutes.

    **The members are not independent.** ``Endurance-corrected VDOT`` *is*
    ``Daniels VDOT`` with a shape correction on it, and inverse-variance
    weighting would count that as two votes and understate the combined error.
    So the combination is generalised least squares over a correlation matrix
    built from each member's ``family``.

    Args:
        members: The usable members, each with a time.
        cfg: Analysis configuration.

    Returns:
        ``(point, lo, hi, i_squared)``. ``i_squared`` is the share of the
        observed spread that the members' own errors do not explain, and is
        what ``_tier`` reads.
    """
    times = np.array([m.time_s for m in members], dtype=float)
    sigmas = np.array(
        [
            m.sigma_s if m.sigma_s else t * _NOMINAL_SIGMA_FRAC
            for m, t in zip(members, times, strict=True)
        ],
        dtype=float,
    )
    sigmas = np.where(sigmas > 0, sigmas, 1.0)

    tau_sq, i_squared = _heterogeneity(times, sigmas)
    effective = np.sqrt(sigmas**2 + tau_sq)
    point, sigma = _generalised_mean(times, effective, members, cfg)

    z = _Z.get(cfg.race_interval_pct, 1.2816)
    return point, point - z * sigma, point + z * sigma, i_squared


def _heterogeneity(
    times: np.ndarray, sigmas: np.ndarray
) -> tuple[float, float]:
    """DerSimonian-Laird ``tau²`` and Higgins-Thompson ``I²``.

    ``tau²`` is the between-model variance left over once each member's own
    error is accounted for, and ``I²`` is that excess as a share of the total
    spread. Both are zero when the members agree no worse than their error
    bars predict, which is the common case and the one the raw spread got
    wrong.

    Sources: DerSimonian & Laird, Control Clin Trials 7(3):177-188, 1986;
    Higgins & Thompson, Stat Med 21(11):1539-1558, 2002.
    """
    if len(times) < 2:
        return 0.0, 0.0
    weights = 1.0 / sigmas**2
    total = float(np.sum(weights))
    mean = float(np.sum(weights * times) / total)
    q = float(np.sum(weights * (times - mean) ** 2))
    dof = len(times) - 1
    excess = q - dof
    if excess <= 0:
        return 0.0, 0.0
    scaling = total - float(np.sum(weights**2)) / total
    tau_sq = excess / scaling if scaling > 0 else 0.0
    return float(max(0.0, tau_sq)), float(excess / q) if q > 0 else 0.0


def _generalised_mean(
    times: np.ndarray,
    sigmas: np.ndarray,
    members: list[PredictionMember],
    cfg: AnalysisConfig,
) -> tuple[float, float]:
    """Pool within each family first, then across families.

    Two levels, because the members are related in two different ways.

    *Within* a family the members re-price one estimate, so they must not be
    counted as two opinions: ``Daniels VDOT`` and ``Endurance-corrected VDOT``
    together contribute one vote, not two-thirds of the ensemble. Pooling them
    first is what enforces that.

    *Across* families they are genuinely different models, but still read the
    same athlete's curve, so the spread between them understates the shared
    error. That correlation enters the variance.

    The point estimate stays an inverse-variance weighted mean at both levels
    rather than a full generalised-least-squares solve. GLS is the
    minimum-variance combination in theory and unusable here in practice: with
    two members correlated at 0.9 it assigns one of them a negative weight and
    returns a time faster than every model in the ensemble. A report that
    predicts a time no model predicted is not reporting an ensemble. So the
    weights stay non-negative and the correlation is spent on the interval,
    where it belongs.
    """
    order: list[str] = []
    grouped: dict[str, list[int]] = {}
    for index, member in enumerate(members):
        family = member.family or member.name
        if family not in grouped:
            grouped[family] = []
            order.append(family)
        grouped[family].append(index)

    pooled_times, pooled_sigmas = [], []
    for family in order:
        rows = grouped[family]
        point, sigma = _pool(
            times[rows], sigmas[rows], cfg.race_member_rho_family
        )
        pooled_times.append(point)
        pooled_sigmas.append(sigma)

    return _pool(
        np.array(pooled_times, dtype=float),
        np.array(pooled_sigmas, dtype=float),
        cfg.race_member_rho_cross,
    )


def _pool(
    times: np.ndarray, sigmas: np.ndarray, rho: float
) -> tuple[float, float]:
    """Inverse-variance mean, with its variance inflated by the correlation.

    ``var = wᵀ Σ w`` for the normalised inverse-variance weights ``w`` and the
    equicorrelated covariance ``Σ``. At ``rho = 0`` this is the familiar
    ``1/Σ(1/σ²)``; at ``rho = 1`` it collapses to the weighted average of the
    members' own sigmas, which is right — perfectly correlated estimates buy
    no precision by being averaged.
    """
    if len(times) == 1:
        return float(times[0]), float(sigmas[0])
    weights = 1.0 / sigmas**2
    weights = weights / float(np.sum(weights))
    point = float(np.sum(weights * times))
    correlation = np.full((len(times), len(times)), float(rho), dtype=float)
    np.fill_diagonal(correlation, 1.0)
    covariance = np.outer(sigmas, sigmas) * correlation
    variance = float(weights @ covariance @ weights)
    if not np.isfinite(variance) or variance <= 0:
        variance = float(1.0 / np.sum(1.0 / sigmas**2))
    return point, float(math.sqrt(variance))


def _widen_for_fitness(
    time_s: float,
    lo_s: float,
    hi_s: float,
    vdot: float,
    distance_m: float,
    sigma_vdot: float,
    cfg: AnalysisConfig,
) -> tuple[float, float, float]:
    """Fold uncertainty in the fitness estimate into the time interval.

    In quadrature, not end to end. How wrong the models are about a runner of
    a given fitness, and how unsure we are of that fitness, are two
    independent errors: adding their half-widths arithmetically assumes they
    always land the same way at the same time, which no pair of independent
    errors does. On a twelve-week half-marathon projection that assumption was
    worth about six minutes of interval on its own.
    """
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
    return (
        time_s,
        time_s - math.hypot(time_s - lo_s, lo_extra),
        time_s + math.hypot(hi_s - time_s, hi_extra),
    )


def _tier(
    members: list[PredictionMember],
    time_s: float,
    i_squared: float,
    cfg: AnalysisConfig,
) -> tuple[str, str | None]:
    """Confidence tier and the caveat that goes with it.

    Disagreement is judged against the members' own error bars rather than
    against a flat percentage of the predicted time. Two models with ±11
    minute error bars landing 12 minutes apart are agreeing; saying "the
    models disagree by 12%" about that is simply wrong, and it was tiering
    down predictions the evidence supported. ``I²`` is the published statistic
    for the distinction — the share of the observed spread that the members'
    own errors do not explain.
    """
    if len(members) < 2:
        return (
            'single-model',
            f'Only {members[0].name} could be computed, so there is no '
            'cross-check on this prediction.',
        )
    if i_squared > cfg.race_heterogeneity_warn:
        times = [m.time_s for m in members]
        spread_pct = (max(times) - min(times)) / time_s * 100.0
        return (
            'indicative',
            f'The models disagree by {spread_pct:.0f}%, which is more than '
            f'their own error bars account for ({i_squared * 100:.0f}% of the '
            'spread is unexplained). Read the range, not the middle.',
        )
    return 'modelled', None
