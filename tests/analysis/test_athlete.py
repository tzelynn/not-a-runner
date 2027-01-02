import warnings
from dataclasses import replace

import pandas as pd
import pytest

from running_analysis import athlete
from running_analysis.config import DEFAULTS


def test_derive_profile_basic():
    activities = pd.DataFrame(
        {
            "distance_m": [5000.0, 3000.0],
            "duration_s": [1200.0, 780.0],
            "max_hr": [188.0, 190.0],
        }
    )
    wellness = pd.DataFrame({"resting_hr": [48.0, 50.0, 52.0, 47.0], "max_hr": [185.0, 180.0, 170.0, 175.0]})
    p = athlete.derive_profile(activities, wellness)
    assert p.hr_max == 190.0                       # max across sources
    assert 45.0 <= p.hr_rest <= 49.0               # ~5th percentile of resting_hr
    assert p.vdot > 40.0                           # 5k in 20:00 -> ~49.8
    assert "Z3" in p.hr_zones and "E" in p.pace_zones


def test_tanaka_hrmax_fallback():
    activities = pd.DataFrame(
        {
            "distance_m": [5000.0, 3000.0],
            "duration_s": [1200.0, 780.0],
        }
    )
    wellness = pd.DataFrame({"resting_hr": [48.0, 50.0, 52.0, 47.0]})
    cfg = replace(DEFAULTS, age=30)
    p = athlete.derive_profile(activities, wellness, cfg)
    assert p.hr_max == 208 - 0.7 * 30
    assert p.hr_max == 187.0


def test_no_age_no_hrmax_gives_none():
    activities = pd.DataFrame(
        {
            "distance_m": [5000.0, 3000.0],
            "duration_s": [1200.0, 780.0],
        }
    )
    wellness = pd.DataFrame({"resting_hr": [48.0, 50.0, 52.0, 47.0]})
    p = athlete.derive_profile(activities, wellness, DEFAULTS)
    assert p.hr_max is None
    assert p.hr_zones == {}


def test_empty_inputs_yield_none_and_empty_zones():
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        p = athlete.derive_profile(pd.DataFrame(), pd.DataFrame())
    assert p.hr_max is None
    assert p.hr_rest is None
    assert p.vdot is None
    assert p.hr_zones == {}
    assert p.pace_zones == {}


def test_vdot_ignores_short_efforts():
    activities = pd.DataFrame(
        {
            "distance_m": [800.0],
            "duration_s": [150.0],
        }
    )
    wellness = pd.DataFrame({"resting_hr": [48.0, 50.0, 52.0, 47.0]})
    p = athlete.derive_profile(activities, wellness)
    assert p.vdot is None
    assert p.pace_zones == {}


def _with_threshold(threshold):
    acts = pd.DataFrame(
        {'distance_m': [5000.0], 'duration_s': [1500.0], 'max_hr': [200.0]}
    )
    well = pd.DataFrame({'resting_hr': [50.0, 50.0], 'max_hr': [150.0, 150.0]})
    return athlete.derive_profile(acts, well, replace(DEFAULTS, hr_threshold=threshold))


def test_a_tested_threshold_sets_the_zones_and_the_easy_limit():
    profile = _with_threshold(180.0)
    assert profile.hr_threshold == 180.0
    assert profile.easy_ceiling == pytest.approx(160.2)
    assert profile.easy_hr_limit() == pytest.approx(160.2 + 3.0)


def test_a_threshold_above_the_highest_heart_rate_is_not_used():
    profile = _with_threshold(205.0)
    assert profile.hr_threshold is None
    assert profile.hr_zones == _with_threshold(None).hr_zones
