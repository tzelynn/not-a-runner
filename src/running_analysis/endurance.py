"""The athlete's own endurance profile, fitted to their own effort curve.

Daniels' VDOT is a one-parameter model: one number fixes the predicted time at
every distance, through a population-average curve
(``zones.pct_vo2max_at_time``). The individual parameter that curve suppresses
is the *endurance index* — how much sustainable speed is lost per e-fold of
duration. Its published between-athlete range is wide: -4.07 to -9.96 %MAS per
ln-unit, mean -6.40 (Peronnet, Thibault, Rhodes & McKenzie 1987, 18 male
marathon runners). Over the ~2.5 e-folds between a seven-minute effort and a
half marathon that spread is worth about 9% of race pace, which is the whole
gap between a prediction an athlete recognises and one they do not.

So this module fits Peronnet & Thibault's logarithmic model to the athlete's own
mean-maximal curve:

    v(t) = v_ref + s * ln(t / t_MAS),    EI = 100 * s / v_ref

``t_MAS`` is 420 s, the time to exhaustion at maximal aerobic speed that model
assumes. The two-parameter form is fitted directly, so no separate vVO2max
estimate is needed and no second source of error is introduced.

The member this produces is the only one in the ensemble fitted to the *shape*
of the athlete's effort curve rather than to its level. A runner whose long
efforts fall away steeply relative to their short ones gets a steep index and a
slower race, from their own data.

Sources: Peronnet & Thibault, J Appl Physiol 67(1):453-465, 1989; Peronnet,
Thibault, Rhodes & McKenzie, Med Sci Sports Exerc 19(6):610-615, 1987;
Vandewalle, BioMed Res Int 2018:8203062 (logarithmic and power-law models
extrapolate to long distances better than the asymptotic family).
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from scipy.optimize import brentq

from . import efforts as efforts_mod
from . import zones
from .config import DEFAULTS, AnalysisConfig

#: Confidence tiers, worst to best. ``prior`` means nothing was fitted.
TIERS = ('prior', 'weak', 'fitted')


@dataclass(frozen=True)
class EnduranceProfile:
    """How fast this athlete's sustainable speed falls away with duration.

    Attributes:
        ei: Endurance index — % of maximal aerobic speed lost per e-fold of
            duration. Negative; nearer zero is more endurance.
        v_ref_mps: Fitted sustainable speed at ``t_mas_s``, in m/s.
        t_mas_s: The duration ``v_ref_mps`` refers to.
        n_points: Curve points the fit used. 0 when the prior was used alone.
        raw_ei: The unshrunk fitted index, or ``None`` when nothing was fitted.
        longest_fit_s: Longest effort duration in the fit, in seconds.
        confidence: One of ``TIERS``.
        caveat: What weakens this profile, or ``None``.
        source: Citation.
    """

    ei: float
    v_ref_mps: float | None
    t_mas_s: float
    n_points: int
    raw_ei: float | None
    longest_fit_s: float | None
    confidence: str
    caveat: str | None
    source: str = (
        'Peronnet & Thibault, J Appl Physiol 67(1):453-465, 1989; population '
        'index from Peronnet, Thibault, Rhodes & McKenzie, Med Sci Sports '
        'Exerc 19(6):610-615, 1987.'
    )


def fit_endurance_index(
    curve: pd.DataFrame | None,
    vdot: float | None = None,
    cfg: AnalysisConfig = DEFAULTS,
) -> EnduranceProfile:
    """Fit ``v = v_ref + s*ln(t/t_MAS)`` to the athlete's mean-maximal curve.

    Only points at or beyond ``cfg.ei_t_mas_s`` are used: the model is defined
    beyond the time to exhaustion at maximal aerobic speed, and below it the
    anaerobic contribution dominates the shape. The points also have to span
    ``cfg.ei_min_spread`` in duration, for the same reason Riegel's exponent
    does — a slope fitted across ten minutes of range is not a slope.

    **Intensity is controlled for, not assumed away.** The curve's long points
    routinely come from easy long runs and its short ones from hard sessions,
    so a raw fit reads a drop in effort as a drop in endurance and lands
    absurdly steep. Where the curve carries enough spread in ``hr_frac``, it
    enters the design matrix and the duration coefficient is then the fall-off
    *at constant effort* — the same reason ``projection`` carries ``hr_frac``
    rather than dropping it. Where it does not, only heart-rate-gated points
    are used, and where there are too few of those, nothing is fitted.

    **The level is re-anchored after the index is shrunk.** Shrinking or
    clamping the slope while keeping the intercept the raw fit produced leaves
    a curve that passes nowhere near the athlete's own efforts — it was the
    steep slope that justified that intercept. So the level is refitted by
    least squares with the final index held fixed.

    Args:
        curve: A ``efforts.mean_maximal_curve`` frame, or ``None``.
        vdot: Fitness, used only to supply ``v_ref_mps`` when nothing could be
            fitted, so a prior-only profile can still predict.
        cfg: Analysis configuration.

    Returns:
        An ``EnduranceProfile``. Never ``None``: with no usable curve it
        carries the population prior and says so.
    """
    points = _fit_points(curve, cfg)
    if points is None:
        return _prior_profile(vdot, cfg)

    durations, speeds, effort, gated = points
    x = np.log(durations / cfg.ei_t_mas_s)
    fit = _fit(x, speeds, effort)
    if fit is None:
        return _prior_profile(vdot, cfg)
    slope, intercept, neutral = fit

    raw_ei = 100.0 * slope / intercept
    n = len(durations)
    shrunk = (n * raw_ei + cfg.ei_min_points * cfg.ei_prior) / (n + cfg.ei_min_points)
    ei = float(np.clip(shrunk, cfg.ei_min, cfg.ei_max))

    v_ref = _reanchor(x, neutral, ei)
    if v_ref is None:
        return _prior_profile(vdot, cfg)

    confidence = 'fitted' if n > cfg.ei_min_points else 'weak'
    caveat = None
    if not gated:
        caveat = (
            'The endurance profile is fitted from your best efforts at each '
            'duration with their heart-rate cost controlled for, rather than '
            'from efforts that were all near-maximal. It reads the shape of '
            'your curve, not its level.'
        )
    elif confidence == 'weak':
        caveat = (
            f'Only {n} efforts long enough to fit the endurance profile, so it '
            'is mostly the published average rather than yours.'
        )
    return EnduranceProfile(
        ei=ei,
        v_ref_mps=float(v_ref),
        t_mas_s=float(cfg.ei_t_mas_s),
        n_points=int(n),
        raw_ei=float(raw_ei),
        longest_fit_s=float(durations.max()),
        confidence=confidence,
        caveat=caveat,
    )


def _fit(
    x: np.ndarray, speeds: np.ndarray, effort: np.ndarray | None
) -> tuple[float, float, np.ndarray] | None:
    """``(slope, intercept, intensity-neutralised speeds)``, or ``None``.

    With an intensity covariate the returned speeds are the observed ones with
    the effort term removed, so the re-anchoring step sees what the athlete
    would have run at their median effort.
    """
    if effort is None:
        design = np.column_stack([np.ones_like(x), x])
    else:
        design = np.column_stack([np.ones_like(x), x, effort])
    try:
        coefficients, *_ = np.linalg.lstsq(design, speeds, rcond=None)
    except np.linalg.LinAlgError:
        return None
    if not np.isfinite(coefficients).all():
        return None
    intercept, slope = float(coefficients[0]), float(coefficients[1])
    if intercept <= 0 or slope >= 0:
        # a curve that does not fall away with duration is not an endurance
        # profile; it is noise, or a curve of efforts that were never maximal
        return None
    neutral = speeds if effort is None else speeds - coefficients[2] * effort
    return slope, intercept, neutral


def _reanchor(x: np.ndarray, speeds: np.ndarray, ei: float) -> float | None:
    """Least-squares level for a curve whose index is already decided."""
    shape = 1.0 + ei / 100.0 * x
    denominator = float(np.sum(shape**2))
    if denominator <= 0:
        return None
    v_ref = float(np.sum(speeds * shape) / denominator)
    return v_ref if np.isfinite(v_ref) and v_ref > 0 else None


def sustainable_speed(
    profile: EnduranceProfile, t_s: float, cfg: AnalysisConfig = DEFAULTS
) -> float | None:
    """Speed in m/s this profile says is sustainable for ``t_s`` seconds.

    Below ``t_mas_s`` the logarithmic model is not defined, so the speed at
    ``t_mas_s`` is held rather than extrapolated upwards — an honest floor on
    the model's range rather than an invented sprint.
    """
    if profile is None or profile.v_ref_mps is None or profile.v_ref_mps <= 0:
        return None
    if t_s is None or not np.isfinite(t_s) or t_s <= 0:
        return None
    ratio = max(float(t_s), profile.t_mas_s) / profile.t_mas_s
    speed = profile.v_ref_mps * (1.0 + profile.ei / 100.0 * math.log(ratio))
    return float(speed) if np.isfinite(speed) and speed > 0 else None


def time_for_distance(
    profile: EnduranceProfile, distance_m: float, cfg: AnalysisConfig = DEFAULTS
) -> float | None:
    """Time to cover ``distance_m`` on this endurance profile, in seconds.

    Distance covered, ``v(t)*t``, rises monotonically with ``t`` while the
    speed stays positive, so the root is unique — the same argument
    ``racetime.time_at_vdot`` rests on.

    Returns:
        Seconds, or ``None`` when the profile cannot cover the distance at any
        duration (a steep index eventually drives the speed to zero).
    """
    if distance_m is None or not np.isfinite(distance_m) or distance_m <= 0:
        return None
    if sustainable_speed(profile, profile.t_mas_s if profile else 0.0, cfg) is None:
        return None

    def covered(t_s: float) -> float:
        speed = sustainable_speed(profile, t_s, cfg)
        return -distance_m if speed is None else speed * t_s - distance_m

    lo, hi = profile.t_mas_s, 60.0 * 60.0 * 12.0
    try:
        if covered(lo) > 0:
            # shorter than the model's own floor; it has nothing to say
            return None
        if covered(hi) < 0:
            return None
        return float(brentq(covered, lo, hi))
    except ValueError, RuntimeError:
        return None


def daniels_endurance_index(
    vdot: float | None, cfg: AnalysisConfig = DEFAULTS
) -> float | None:
    """The endurance index Daniels' table assumes at this fitness.

    Fits the same logarithmic model to ``zones.velocity_at_vdot`` over the
    durations the athlete's own curve is fitted across, so the two indices are
    comparable. The gap between them is the report's answer to "why is this
    slower than the VDOT calculator said".

    Args:
        vdot: Fitness in ml/kg/min.
        cfg: Analysis configuration.

    Returns:
        The index, or ``None`` when the VDOT solve fails.
    """
    if vdot is None or not np.isfinite(vdot) or vdot <= 0:
        return None
    durations = np.array(
        [t for t in cfg.mmp_durations_s if t >= cfg.ei_t_mas_s], dtype=float
    )
    if len(durations) < 2:
        return None
    try:
        speeds = np.array(
            [zones.velocity_at_vdot(vdot, t) / 60.0 for t in durations], dtype=float
        )
    except ValueError, RuntimeError:
        return None
    if not np.isfinite(speeds).all():
        return None
    slope, intercept = np.polyfit(np.log(durations / cfg.ei_t_mas_s), speeds, 1)
    if not np.isfinite(slope) or not np.isfinite(intercept) or intercept <= 0:
        return None
    return float(100.0 * slope / intercept)


def endurance_verdict(
    profile: EnduranceProfile, daniels_ei: float | None, cfg: AnalysisConfig = DEFAULTS
) -> str:
    """One sentence on where this athlete's endurance profile sits.

    Says both things a percentile has to say: where the number falls against
    the published spread, and what that means for the prediction.
    """
    if profile is None:
        return 'No endurance profile could be fitted.'
    spread = (
        'more endurance than the published average'
        if profile.ei > cfg.ei_prior
        else 'less endurance than the published average'
    )
    if abs(profile.ei - cfg.ei_prior) < 0.25 * cfg.ei_prior_sd:
        spread = 'right on the published average'
    sentence = (
        f'Your sustainable speed falls away {abs(profile.ei):.1f}% per e-fold '
        f'of duration, against a published {abs(cfg.ei_prior):.1f}% '
        f'(SD {cfg.ei_prior_sd:.1f}) across marathon runners — {spread}.'
    )
    if daniels_ei is None:
        return sentence
    gap = profile.ei - daniels_ei
    if abs(gap) < 0.25 * cfg.ei_prior_sd:
        return (
            f'{sentence} That is what the VDOT table assumes for you, so the '
            'table and your own curve agree.'
        )
    direction = 'faster' if gap < 0 else 'slower'
    return (
        f'{sentence} The VDOT table assumes {abs(daniels_ei):.1f}%, so a '
        f'calculator built on it reads {direction} than your own curve does at '
        'race distance.'
    )


def _fit_points(
    curve: pd.DataFrame | None, cfg: AnalysisConfig
) -> tuple[np.ndarray, np.ndarray, np.ndarray | None, bool] | None:
    """``(durations, speeds, centred effort, was_gated)``, or ``None``.

    Two ways in, tried in order. Heart-rate-gated points are the honest ones
    and need no covariate. Failing that, the whole curve is usable *provided*
    the effort each point was run at can be controlled for; without heart rate
    there is nothing to control for and nothing is fitted.
    """
    if curve is None or curve.empty:
        return None
    if not {'duration_s', 'speed_mps'} <= set(curve.columns):
        return None

    if 'hr_frac' in curve.columns:
        gated = _long_enough(efforts_mod.gate_maximal(curve, cfg), cfg)
        if _usable(gated, cfg):
            durations, speeds = _arrays(gated)
            return durations, speeds, None, True

    usable = _long_enough(curve, cfg)
    if not _usable(usable, cfg) or 'hr_frac' not in usable.columns:
        return None
    effort = pd.to_numeric(usable['hr_frac'], errors='coerce')
    if effort.isna().any():
        return None
    values = effort.to_numpy(dtype=float)
    if float(values.max() - values.min()) < cfg.ei_hr_frac_spread:
        # every point was run at the same effort, so there is nothing to
        # control for and the covariate would only duplicate the intercept
        return None
    durations, speeds = _arrays(usable)
    return durations, speeds, values - float(np.median(values)), False


def _usable(frame: pd.DataFrame, cfg: AnalysisConfig) -> bool:
    """Whether a set of points can carry a slope at all."""
    if len(frame) < cfg.ei_min_points:
        return False
    durations = pd.to_numeric(frame['duration_s'], errors='coerce').to_numpy(float)
    return bool(durations.max() / durations.min() >= cfg.ei_min_spread)


def _long_enough(frame: pd.DataFrame, cfg: AnalysisConfig) -> pd.DataFrame:
    durations = pd.to_numeric(frame['duration_s'], errors='coerce')
    speeds = pd.to_numeric(frame['speed_mps'], errors='coerce')
    keep = durations.notna() & speeds.notna() & (durations >= cfg.ei_t_mas_s)
    return frame[keep & (speeds > 0)]


def _arrays(frame: pd.DataFrame) -> tuple[np.ndarray, np.ndarray]:
    return (
        pd.to_numeric(frame['duration_s'], errors='coerce').to_numpy(float),
        pd.to_numeric(frame['speed_mps'], errors='coerce').to_numpy(float),
    )


def _prior_profile(vdot: float | None, cfg: AnalysisConfig) -> EnduranceProfile:
    """The population index, anchored on the VDOT where there is one."""
    v_ref = None
    if vdot is not None and np.isfinite(vdot) and vdot > 0:
        try:
            v_ref = float(zones.velocity_at_vdot(vdot, cfg.ei_t_mas_s) / 60.0)
        except ValueError, RuntimeError:
            v_ref = None
    return EnduranceProfile(
        ei=float(cfg.ei_prior),
        v_ref_mps=v_ref,
        t_mas_s=float(cfg.ei_t_mas_s),
        n_points=0,
        raw_ei=None,
        longest_fit_s=None,
        confidence='prior',
        caveat=(
            'No efforts long enough to fit your own endurance profile, so the '
            'published average is used. Run a hard effort of ten minutes or '
            'more and it becomes yours.'
        ),
    )
