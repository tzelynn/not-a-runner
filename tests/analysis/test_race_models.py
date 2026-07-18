import math

import pytest

from running_analysis import race_models, zones
from running_analysis.trends import CriticalSpeedFit

_MARATHON = 42195.0


def test_vdot_race_time_round_trips_vdot_from_effort():
    # time predicted at a VDOT, fed back through vdot_from_effort, recovers it
    for vdot in (40.0, 50.0, 60.0):
        for dist in (5000.0, 10000.0, 21097.5):
            t = race_models.vdot_race_time(vdot, dist)
            assert t > 0
            recovered = zones.vdot_from_effort(dist, t)
            assert recovered == pytest.approx(vdot, abs=0.2)


def test_vdot_race_time_monotonic_in_distance():
    v = 50.0
    assert race_models.vdot_race_time(v, 5000.0) < race_models.vdot_race_time(v, 10000.0)


def test_riegel_time_matches_power_law():
    t = race_models.riegel_time(5000.0, 1200.0, 10000.0)
    assert t == pytest.approx(1200.0 * 2.0 ** 1.06, rel=1e-9)


def test_cs_race_time_linear_and_guards_below_d_prime():
    assert race_models.cs_race_time(5.0, 200.0, 5000.0) == pytest.approx((5000.0 - 200.0) / 5.0)
    assert race_models.cs_race_time(5.0, 200.0, 100.0) is None
    assert race_models.cs_race_time(0.0, 200.0, 5000.0) is None


def test_ensemble_central_is_vdot_and_range_brackets_models():
    cs_fit = CriticalSpeedFit(cs=5.0, d_prime=200.0, confidence="moderate", n_efforts=3)
    pred = race_models.ensemble_race_time(50.0, 10000.0, cs_fit=cs_fit, ref_effort=(5000.0, 1200.0))
    assert pred.per_model["vdot"] == pytest.approx(pred.central_time_s)
    assert pred.low_s <= pred.central_time_s <= pred.high_s
    assert pred.confidence == "moderate"  # >= 2 models
    assert pred.pace_s_per_km == pytest.approx(pred.central_time_s / 10.0)


def test_ensemble_vdot_only_collapses_range_and_lowers_confidence():
    pred = race_models.ensemble_race_time(50.0, 10000.0)
    assert pred.low_s == pytest.approx(pred.central_time_s)
    assert pred.high_s == pytest.approx(pred.central_time_s)
    assert pred.confidence == "low"


def test_marathon_carries_endurance_caveat():
    pred = race_models.ensemble_race_time(50.0, _MARATHON)
    assert any("Marathon" in c for c in pred.caveats)


def test_ensemble_confidence_ignores_out_of_band_crosscheck():
    # a CS estimate far below the VDOT central time is rejected by the sanity
    # band: it must not inflate confidence, and the range stays VDOT-only.
    cs_fit = CriticalSpeedFit(cs=50.0, d_prime=0.0, confidence="moderate", n_efforts=3)
    pred = race_models.ensemble_race_time(50.0, 10000.0, cs_fit=cs_fit)
    assert pred.per_model["cs"] is not None          # it was computed
    assert pred.low_s == pytest.approx(pred.central_time_s)   # but excluded from range
    assert pred.high_s == pytest.approx(pred.central_time_s)
    assert pred.confidence == "low"
