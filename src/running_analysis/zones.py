"""VDOT (Daniels-Gilbert) primitives and HR/pace training zones.

Unit discipline: velocity in m/min, time in minutes.
"""
from __future__ import annotations

import math

from scipy.optimize import brentq

# Daniels %VO2max intensity fractions per zone (ranges of Daniels' E/M/T/I/R).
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

# Friel's running zones as fractions of threshold heart rate. Z1's floor only
# labels the zone: slower minutes count as Z1 anyway.
_THRESHOLD_HR_ZONE_PCT = {
    'Z1': (0.75, 0.85),
    'Z2': (0.85, 0.89),
    'Z3': (0.89, 0.94),
    'Z4': (0.94, 1.00),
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


def threshold_hr_zones(
    hr_threshold: float, hr_max: float | None
) -> dict[str, tuple[float, float]]:
    """Heart-rate zones cut from a tested threshold heart rate.

    Args:
        hr_threshold: Average heart rate of the last 20 minutes of a 30-minute
            time trial.
        hr_max: The highest heart rate on file, the top of Z5.

    Returns:
        Zone name -> ``(low, high)`` in bpm.
    """
    out = {
        name: (lo * hr_threshold, hi * hr_threshold)
        for name, (lo, hi) in _THRESHOLD_HR_ZONE_PCT.items()
    }
    out['Z5'] = (hr_threshold, max(hr_max or 0.0, hr_threshold))
    return out


def _pace_at(vdot: float, fraction: float) -> float:
    """Pace in sec/km whose oxygen cost is ``fraction`` of VO2max."""
    velocity = brentq(lambda v: vo2_at_velocity(v) - fraction * vdot, 1.0, 1000.0)
    return 60000.0 / velocity


def easy_factor(vdot: float, easy_fast_s: float | None) -> float:
    """How much slower than Daniels' easy pace this athlete has to run.

    Args:
        vdot: The fitness the paces are priced from now.
        easy_fast_s: ``heartpace.easy_fast_pace``, or ``None`` if unmeasured.

    Returns:
        A multiplier on the easy pace, never below 1: a low heart rate is not
        a reason to run easy days faster than the table.
    """
    if easy_fast_s is None:
        return 1.0
    return max(1.0, easy_fast_s / _pace_at(vdot, _PACE_ZONE_PCT['E'][1]))


def pace_zones(vdot: float, easy: float = 1.0) -> dict[str, tuple[float, float]]:
    """Pace ranges per Daniels zone, in sec/km (lo=fast bound, hi=slow bound).

    The fractions are of VO2max, so each is solved through the oxygen-cost
    curve. They are not fractions of speed: the curve has a negative intercept,
    and reading them that way makes every zone below 100% too slow.

    Args:
        vdot: The fitness to price from.
        easy: :func:`easy_factor`, applied to the easy zone alone.

    Returns:
        Zone name -> ``(fast, slow)``.
    """
    out = {
        name: (_pace_at(vdot, hi), _pace_at(vdot, lo))
        for name, (lo, hi) in _PACE_ZONE_PCT.items()
    }
    fast, slow = out['E']
    out['E'] = (fast * easy, slow * easy)
    return out
