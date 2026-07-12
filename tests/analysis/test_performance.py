import numpy as np
import pandas as pd

from running_analysis import performance
from running_analysis.athlete import AthleteProfile


def _profile():
    return AthleteProfile(hr_max=190.0, hr_rest=50.0, vdot=50.0, hr_zones={}, pace_zones={})


def _flat_stream(speed=3.0, n=120, hr=150.0):
    t = np.arange(n, dtype=float)
    return pd.DataFrame(
        {"elapsed_s": t, "distance_m": t * speed, "altitude_m": np.zeros(n), "hr": [hr] * n}
    )


def test_index_higher_when_faster_at_same_hr():
    prof = _profile()
    row = {"temperature_c": 10.0, "avg_hr": 150.0}
    slow = performance.performance_index(row, _flat_stream(3.0, hr=150.0), prof)
    fast = performance.performance_index(row, _flat_stream(3.5, hr=150.0), prof)
    assert fast > slow > 0


def test_index_higher_when_lower_hr_same_speed():
    prof = _profile()
    low = performance.performance_index({"temperature_c": 10.0, "avg_hr": 140.0}, _flat_stream(3.0, hr=140.0), prof)
    high = performance.performance_index({"temperature_c": 10.0, "avg_hr": 160.0}, _flat_stream(3.0, hr=160.0), prof)
    assert low > high


def test_zero_reserve_returns_none():
    prof = AthleteProfile(hr_max=150.0, hr_rest=150.0, vdot=50.0, hr_zones={}, pace_zones={})
    row = {"temperature_c": 10.0, "avg_hr": 150.0}
    assert performance.performance_index(row, _flat_stream(), prof) is None


def test_performance_table_drops_unscorable(tmp_path):
    prof = _profile()
    activities = pd.DataFrame(
        {
            "activity_id": ["1", "2"],
            "start_time_local": pd.to_datetime(["2026-01-01", "2026-01-02"]),
            "temperature_c": [10.0, 10.0],
            "avg_hr": [150.0, np.nan],
        }
    )
    streams = {"1": _flat_stream(), "2": _flat_stream()}
    tbl = performance.performance_table(activities, streams, prof)
    assert list(tbl["activity_id"]) == ["1"]  # row 2 has no avg_hr
