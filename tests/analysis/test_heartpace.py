import datetime as dt

import numpy as np
import pandas as pd
import pytest

from running_analysis import heartpace
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS

PROFILE = AthleteProfile(200.0, 50.0, 40.0, {'Z2': (140.0, 155.0)}, {})


def _minutes(runs=12, per_run=20, slope=30.0, day_sd=0.0, drift=0.0, seed=0):
    """Runs whose heart rate is 158 at 2.5 m/s, half an hour in."""
    rng = np.random.default_rng(seed)
    rows = []
    for run in range(runs):
        speed = rng.uniform(2.2, 3.2)
        day = rng.normal(0.0, day_sd)
        for i in range(per_run):
            v = speed + rng.normal(0.0, 0.03)
            t = 600.0 + i * 60.0
            hr = 158.0 + slope * (v - 2.5) + day + drift * (t - 1800.0) / 3600.0
            rows.append((str(run), t, v, hr))
    return pd.DataFrame(rows, columns=['activity_id', 'elapsed_s', 'speed_mps', 'hr'])


def test_easy_pace_is_where_heart_rate_meets_the_limit():
    # the limit is 155 + 3, which this heart reaches at exactly 2.5 m/s
    assert heartpace.easy_fast_pace(_minutes(), PROFILE) == pytest.approx(400.0)


def test_drift_within_a_run_is_not_read_as_the_cost_of_speed():
    found = heartpace.easy_fast_pace(_minutes(drift=20.0), PROFILE)
    assert found == pytest.approx(400.0)


def test_good_and_bad_days_do_not_make_easy_pace_faster():
    found = [
        heartpace.easy_fast_pace(_minutes(runs=40, day_sd=5.0, seed=s), PROFILE)
        for s in range(5)
    ]
    assert np.median(found) == pytest.approx(400.0, rel=0.05)


def test_easy_pace_is_never_slower_than_anything_run():
    minutes = _minutes()
    minutes['hr'] += 40.0
    slowest = 1000.0 / minutes['speed_mps'].min()
    assert heartpace.easy_fast_pace(minutes, PROFILE) == pytest.approx(slowest)


@pytest.mark.parametrize(
    'minutes',
    [
        _minutes(runs=DEFAULTS.easy_min_runs - 1),
        _minutes(runs=10, per_run=2),
        _minutes(slope=-10.0),
    ],
)
def test_easy_pace_is_refused_rather_than_guessed(minutes):
    assert heartpace.easy_fast_pace(minutes, PROFILE) is None


def test_easy_pace_needs_heart_rate_zones():
    bare = AthleteProfile(None, None, 40.0, {}, {})
    assert heartpace.easy_fast_pace(_minutes(), bare) is None


def test_usual_hr_is_the_median_inside_the_band_or_nothing():
    minutes = _minutes()
    everything = heartpace.usual_hr(minutes, (200.0, 600.0))
    assert everything == pytest.approx(minutes['hr'].median())
    assert heartpace.usual_hr(minutes, (100.0, 150.0)) is None


def test_only_recent_runs_are_read():
    n = 1200
    t = np.arange(n, dtype=float)
    stream = pd.DataFrame(
        {
            'elapsed_s': t,
            'distance_m': t * 2.5,
            'altitude_m': 10.0,
            'speed_mps': 2.5,
            'hr': 150.0,
        }
    )
    detail = pd.DataFrame(
        {
            'activity_id': ['old', 'new'],
            'start_time_local': pd.to_datetime(['2026-01-01', '2026-12-20']),
        }
    )
    found = heartpace.recent_minutes(
        detail, {'old': stream, 'new': stream}, dt.date(2027, 1, 1)
    )
    assert set(found['activity_id']) == {'new'}
