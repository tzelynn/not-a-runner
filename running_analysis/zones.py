"""VDOT (Daniels-Gilbert) primitives and HR/pace training zones.

Unit discipline: velocity in m/min, time in minutes.
"""
from __future__ import annotations

import math

from scipy.optimize import brentq

# Daniels %VO2max intensity fractions per zone (midpoints of Daniels' E/M/T/I/R).
_PACE_ZONE_PCT = {
    "E": (0.59, 0.74),
    "M": (0.75, 0.84),
    "T": (0.83, 0.88),
    "I": (0.95, 1.00),
    "R": (1.00, 1.10),
}
_HR_ZONE_PCT = {
    "Z1": (0.50, 0.60),
    "Z2": (0.60, 0.70),
    "Z3": (0.70, 0.80),
    "Z4": (0.80, 0.90),
    "Z5": (0.90, 1.00),
}


def vo2_at_velocity(v_m_per_min: float) -> float:
    return -4.60 + 0.182258 * v_m_per_min + 0.000104 * v_m_per_min**2


def pct_vo2max_at_time(t_min: float) -> float:
    return (
        0.8
        + 0.1894393 * math.exp(-0.012778 * t_min)
        + 0.2989558 * math.exp(-0.1932605 * t_min)
    )


def vdot_from_effort(dist_m: float, time_s: float) -> float:
    t_min = time_s / 60.0
    v = dist_m / t_min
    return vo2_at_velocity(v) / pct_vo2max_at_time(t_min)


def velocity_at_vdot(vdot: float, time_s: float) -> float:
    """Velocity (m/min) sustainable for time_s at the given VDOT."""
    t_min = time_s / 60.0
    target_vo2 = vdot * pct_vo2max_at_time(t_min)
    # solve vo2_at_velocity(v) = target_vo2 for v > 0
    return brentq(lambda v: vo2_at_velocity(v) - target_vo2, 1.0, 1000.0)


def hr_zones(hr_max: float, hr_rest: float) -> dict[str, tuple[float, float]]:
    reserve = hr_max - hr_rest
    return {
        name: (lo * reserve + hr_rest, hi * reserve + hr_rest)
        for name, (lo, hi) in _HR_ZONE_PCT.items()
    }


def pace_zones(vdot: float) -> dict[str, tuple[float, float]]:
    """Pace ranges per Daniels zone, in sec/km (lo=fast bound, hi=slow bound)."""
    # reference: velocity at vVO2max ~ velocity for a 6-min effort at this VDOT
    v_vo2max = velocity_at_vdot(vdot, 360.0) / pct_vo2max_at_time(6.0)  # ~100% VO2max vel
    out: dict[str, tuple[float, float]] = {}
    for name, (lo_pct, hi_pct) in _PACE_ZONE_PCT.items():
        v_fast = v_vo2max * hi_pct  # higher %VO2max -> faster
        v_slow = v_vo2max * lo_pct
        pace_fast = 1000.0 / (v_fast / 60.0)  # sec/km
        pace_slow = 1000.0 / (v_slow / 60.0)
        out[name] = (pace_fast, pace_slow)
    return out
