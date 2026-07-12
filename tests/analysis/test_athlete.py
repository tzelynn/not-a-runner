import pandas as pd

from running_analysis import athlete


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
