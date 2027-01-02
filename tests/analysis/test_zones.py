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


def test_pace_zone_fractions_are_of_vo2max_not_of_speed():
    for name, fraction in (('E', 0.74), ('M', 0.84), ('T', 0.88)):
        fast = zones.pace_zones(40.0)[name][0]
        assert zones.vo2_at_velocity(60000.0 / fast) == pytest.approx(fraction * 40.0)


def test_threshold_pace_matches_daniels_table():
    # Daniels' published T pace for VDOT 50 is 4:15/km
    fast, slow = zones.pace_zones(50.0)['T']
    assert fast <= 255.0 + 2.0 and slow >= 255.0 - 2.0


def test_the_easy_factor_slows_easy_alone_and_never_speeds_it_up():
    table = zones.pace_zones(40.0)
    factor = zones.easy_factor(40.0, table['E'][0] * 1.1)
    assert factor == pytest.approx(1.1)
    slowed = zones.pace_zones(40.0, factor)
    assert slowed['E'] == pytest.approx([v * 1.1 for v in table['E']])
    assert {k: v for k, v in slowed.items() if k != 'E'} == {
        k: v for k, v in table.items() if k != 'E'
    }
    assert zones.easy_factor(40.0, table['E'][0] * 0.9) == 1.0
    assert zones.easy_factor(40.0, None) == 1.0


def test_threshold_zones_are_contiguous_and_end_easy_at_89_percent():
    z = zones.threshold_hr_zones(190.0, 210.0)
    assert z['Z2'][1] == pytest.approx(0.89 * 190.0)
    assert z['Z4'][1] == 190.0 and z['Z5'] == (190.0, 210.0)
    names = list(z)
    for low, high in zip(names, names[1:], strict=False):
        assert z[low][1] == z[high][0]
