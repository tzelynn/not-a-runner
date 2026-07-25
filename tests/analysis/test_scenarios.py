import pytest

from running_analysis import scenarios
from running_analysis.athlete import AthleteProfile
from running_analysis.race_fitness import CurrentFitness

_TODAY = "2026-07-18"


def _fitness(vdot=50.0, slope=0.2):
    return CurrentFitness(vdot=vdot, slope_per_week=slope, n_efforts=6, confidence="moderate")


def _profile(hr_max=190.0, hr_rest=50.0):
    return AthleteProfile(hr_max=hr_max, hr_rest=hr_rest, vdot=None, hr_zones={}, pace_zones={})


def test_projection_caps_improvement_rate():
    fast = _fitness(slope=5.0)  # absurd; must be capped
    proj = scenarios.project_to_date(fast, _TODAY, "2026-08-15", 10000.0)
    weeks = proj.weeks
    # projected vdot rise cannot exceed cap * weeks
    from running_analysis import zones
    projected_vdot = zones.vdot_from_effort(10000.0, proj.mid.central_time_s)
    assert projected_vdot <= 50.0 + 0.5 * weeks + 1e-6


def test_projection_band_widens_with_horizon():
    fit = _fitness(slope=0.0)
    near = scenarios.project_to_date(fit, _TODAY, "2026-08-01", 10000.0)
    far = scenarios.project_to_date(fit, _TODAY, "2026-12-01", 10000.0)
    near_spread = near.high_time_s - near.low_time_s
    far_spread = far.high_time_s - far.low_time_s
    assert far_spread > near_spread


def test_projection_preserves_negative_slope():
    declining = _fitness(slope=-0.3)
    proj = scenarios.project_to_date(declining, _TODAY, "2026-09-01", 10000.0)
    baseline = scenarios.project_to_date(_fitness(slope=0.0), _TODAY, "2026-09-01", 10000.0)
    # declining fitness -> slower central time than a flat projection
    assert proj.mid.central_time_s > baseline.mid.central_time_s


def test_detrain_zero_break_is_noop():
    prof = _profile()
    d = scenarios.detrain(50.0, 0, 10000.0, prof)
    assert d.vdot_after == pytest.approx(50.0)
    assert d.time_after_s == pytest.approx(d.time_before_s)
    assert d.hr_rise_bpm == pytest.approx(0.0)


def test_detrain_monotonic_and_bounded_by_floor():
    prof = _profile()
    short = scenarios.detrain(50.0, 10, 10000.0, prof)
    long = scenarios.detrain(50.0, 60, 10000.0, prof)
    assert long.vdot_after < short.vdot_after
    assert long.time_after_s > short.time_after_s
    assert long.vdot_after >= 50.0 * 0.70 - 1e-6  # floor
    assert long.hr_rise_bpm > short.hr_rise_bpm > 0


def test_detrain_hr_none_when_profile_missing_hr():
    prof = _profile(hr_max=None, hr_rest=None)
    d = scenarios.detrain(50.0, 30, 10000.0, prof)
    assert d.hr_rise_bpm is None


def test_project_vdot_orders_band_and_widens_with_horizon():
    fit = _fitness(vdot=50.0, slope=0.0)
    near_mid, near_lo, near_hi = scenarios.project_vdot(fit, _TODAY, "2026-08-01")
    far_mid, far_lo, far_hi = scenarios.project_vdot(fit, _TODAY, "2026-12-01")
    assert near_lo <= near_mid <= near_hi
    assert (far_hi - far_lo) > (near_hi - near_lo)


def test_project_vdot_caps_upside_but_keeps_decline():
    absurd = scenarios.project_vdot(_fitness(vdot=50.0, slope=5.0), _TODAY, "2026-09-26")
    weeks = scenarios.weeks_between(_TODAY, "2026-09-26")
    assert absurd[0] == pytest.approx(50.0 + 0.5 * weeks)  # capped at 0.5/wk
    declining = scenarios.project_vdot(_fitness(vdot=50.0, slope=-0.3), _TODAY, "2026-09-26")
    assert declining[0] == pytest.approx(50.0 - 0.3 * weeks)  # decline preserved


def test_project_vdot_floors_low_bound_above_zero():
    _, low, _ = scenarios.project_vdot(_fitness(vdot=1.2, slope=0.0), _TODAY, "2027-07-18")
    assert low >= 1.0


def test_project_to_date_still_agrees_with_project_vdot():
    fit = _fitness(vdot=50.0, slope=0.2)
    proj = scenarios.project_to_date(fit, _TODAY, "2026-10-01", 10000.0)
    mid, low, high = scenarios.project_vdot(fit, _TODAY, "2026-10-01")
    from running_analysis import race_models
    assert proj.low_time_s == pytest.approx(race_models.vdot_race_time(high, 10000.0))
    assert proj.high_time_s == pytest.approx(race_models.vdot_race_time(low, 10000.0))
