"""Race-time prediction models (VDOT, Critical Speed, Riegel) and ensemble.

Units: distance metres, time seconds, pace sec/km; velocity internally m/min
(foundation convention in zones.py).
"""
from __future__ import annotations

from dataclasses import dataclass

from scipy.optimize import brentq

from .config import DEFAULTS, AnalysisConfig
from . import zones

_MARATHON_M = 42195.0
_SANITY_HI = 1.5   # cross-check models may widen the band only within +/- these
_SANITY_LO = 0.67  # multiples of the VDOT central estimate


@dataclass(frozen=True)
class RacePrediction:
    distance_m: float
    central_time_s: float
    low_s: float
    high_s: float
    pace_s_per_km: float
    per_model: dict
    confidence: str
    caveats: tuple[str, ...] = ()


def vdot_race_time(vdot: float, dist_m: float) -> float:
    """Time (s) to cover dist_m at the given VDOT.

    Inverse of zones.velocity_at_vdot: solve for t_min such that
    velocity_at_vdot(vdot, t_min*60) * t_min == dist_m. Total distance is
    monotonic increasing in time, so brentq brackets cleanly over 0.05..600 min.
    """
    def gap(t_min: float) -> float:
        v = zones.velocity_at_vdot(vdot, t_min * 60.0)  # m/min
        return v * t_min - dist_m
    t_min = brentq(gap, 0.05, 600.0)
    return t_min * 60.0


def riegel_time(ref_dist_m: float, ref_time_s: float, target_dist_m: float,
                exp: float | None = None, cfg: AnalysisConfig = DEFAULTS) -> float:
    e = cfg.riegel_exponent if exp is None else exp
    return ref_time_s * (target_dist_m / ref_dist_m) ** e


def cs_race_time(cs, d_prime, dist_m: float):
    """Time (s) for dist_m from CS (m/s) + D' (m): t = (dist - D')/cs."""
    if not cs or cs <= 0:
        return None
    t = (dist_m - (d_prime or 0.0)) / cs
    return t if t > 0 else None


def ensemble_race_time(vdot, dist_m, cs_fit=None, ref_effort=None,
                       cfg: AnalysisConfig = DEFAULTS) -> RacePrediction:
    central = vdot_race_time(vdot, dist_m)
    per_model = {"vdot": central}

    cs_t = None
    if cs_fit is not None and getattr(cs_fit, "cs", None):
        cs_t = cs_race_time(cs_fit.cs, getattr(cs_fit, "d_prime", None), dist_m)
    per_model["cs"] = cs_t

    rg_t = None
    if ref_effort is not None:
        rd, rt = ref_effort
        if rd and rt and rd > 0:
            rg_t = riegel_time(rd, rt, dist_m, cfg=cfg)
    per_model["riegel"] = rg_t

    times = [central]
    lo_bound, hi_bound = central * _SANITY_LO, central * _SANITY_HI
    for t in (cs_t, rg_t):
        if t is not None and lo_bound <= t <= hi_bound:
            times.append(t)

    caveats = []
    if abs(dist_m - _MARATHON_M) < 1.0:
        caveats.append(
            "Marathon extrapolates beyond VDOT's validated range and assumes "
            "adequate long-run endurance / fueling."
        )

    # confidence reflects cross-checks that actually corroborated the range
    # (survived the sanity band), not merely models that were computed
    confidence = "moderate" if len(times) >= 2 else "low"
    return RacePrediction(
        distance_m=dist_m,
        central_time_s=central,
        low_s=min(times),
        high_s=max(times),
        pace_s_per_km=central / (dist_m / 1000.0),
        per_model=per_model,
        confidence=confidence,
        caveats=tuple(caveats),
    )
