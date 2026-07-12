import pytest
from scipy.optimize import brentq

from running_analysis import zones


def test_vdot_from_5k_in_20min_matches_daniels_table():
    # Daniels: 5000 m in 20:00 -> VDOT ~= 49.8
    assert zones.vdot_from_effort(5000.0, 1200.0) == pytest.approx(49.8, abs=0.6)


def test_velocity_at_vdot_inverts_vdot():
    vdot = zones.vdot_from_effort(5000.0, 1200.0)
    v = zones.velocity_at_vdot(vdot, 1200.0)  # m/min for a 20-min effort
    assert v * 20.0 == pytest.approx(5000.0, abs=25.0)  # back to ~5 km


def test_hr_zones_karvonen_bounds():
    z = zones.hr_zones(hr_max=190.0, hr_rest=50.0)
    # Z3 = 70-80% HRR -> 0.7*140+50=148 .. 0.8*140+50=162
    assert z["Z3"] == pytest.approx((148.0, 162.0))


def test_pace_zones_ordered_easy_slower_than_interval():
    pz = zones.pace_zones(50.0)
    # Easy pace (bigger sec/km) is slower than Interval pace
    assert min(pz["E"]) > min(pz["I"])


def test_pace_zones_vvo2max_matches_direct_solve():
    vdot = 50.0
    # Independently solve for velocity-at-VO2max: vo2_at_velocity(v) == vdot.
    v_vo2max = brentq(lambda v: zones.vo2_at_velocity(v) - vdot, 1.0, 1000.0)
    expected_fast_bound = 1000.0 / (v_vo2max / 60.0)  # sec/km at 100% VO2max
    assert min(zones.pace_zones(vdot)["I"]) == pytest.approx(
        expected_fast_bound, abs=1.0
    )
