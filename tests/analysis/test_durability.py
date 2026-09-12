import dataclasses

import pandas as pd
import pytest

from running_analysis import durability
from running_analysis.config import DEFAULTS

HALF = 21097.5
MARATHON = 42195.0
TEN_K = 10000.0


def _detail(rows):
    """A run-detail frame with only the columns durability reads."""
    return pd.DataFrame(
        rows, columns=['start_time_local', 'duration_s', 'distance_m', 'decoupling_pct']
    )


def _long_runs(decouplings, duration_s=4500.0):
    return _detail(
        [
            [
                pd.Timestamp('2026-06-01') + pd.Timedelta(i, unit='D'),
                duration_s,
                15000.0,
                d,
            ]
            for i, d in enumerate(decouplings)
        ]
    )


def test_durability_is_the_median_of_the_long_runs_not_the_mean():
    # One badly paced long run is a pacing fact, not a durability one.
    measured = durability.measure_durability(_long_runs([4.0, 5.0, 6.0, 40.0]))

    assert measured.confidence == 'measured'
    assert measured.decoupling_pct == pytest.approx(5.5)
    assert measured.n_long_runs == 4


def test_short_runs_are_not_long_runs_however_many_there_are():
    short = _long_runs([6.0] * 20, duration_s=DEFAULTS.long_run_min_s - 1.0)

    assert durability.measure_durability(short).confidence == 'unmeasured'


def test_too_few_long_runs_is_unmeasured_rather_than_guessed():
    measured = durability.measure_durability(_long_runs([6.0, 7.0]))

    assert measured.confidence == 'unmeasured'
    assert measured.decoupling_pct is None
    assert measured.excess_pct is None


def test_a_drifting_athlete_is_slowed_and_a_steady_one_is_not():
    drifting = durability.measure_durability(_long_runs([11.0, 12.0, 13.0]))
    steady = durability.measure_durability(_long_runs([2.0, 2.5, 3.0]))

    slow = durability.derate(2.0 * 3600.0, drifting, None)
    fast = durability.derate(2.0 * 3600.0, steady, None)

    assert slow.durability_pct > 0
    assert fast.durability_pct < 0
    assert slow.factor > 1.0 > fast.factor


def test_durability_does_not_bite_on_a_race_too_short_to_fatigue_in():
    drifting = durability.measure_durability(_long_runs([12.0, 13.0, 14.0]))

    short = durability.derate(DEFAULTS.durability_t0_s - 600.0, drifting, None)
    long = durability.derate(DEFAULTS.durability_ref_s, drifting, None)

    assert short.durability_pct == 0.0
    assert long.durability_pct > 0.0


def test_the_durability_component_is_capped_at_the_published_half_range():
    catastrophic = durability.measure_durability(_long_runs([60.0, 61.0, 62.0]))
    adjusted = durability.derate(3.0 * 3600.0, catastrophic, None)

    assert adjusted.durability_pct == pytest.approx(DEFAULTS.durability_max_pct)


def test_low_volume_and_a_short_long_run_each_cost_time_on_a_long_race():
    ready = durability.assess_readiness(MARATHON, 60.0, 30.0)
    unready = durability.assess_readiness(MARATHON, 20.0, 12.0)

    assert ready.penalty_pct == 0.0
    assert not ready.shortfalls
    assert unready.penalty_pct > 0.0
    assert len(unready.shortfalls) == 2


def test_volume_is_not_the_limiter_over_ten_kilometres():
    unready = durability.assess_readiness(TEN_K, 15.0, 8.0)

    assert unready.penalty_pct == 0.0
    assert not unready.shortfalls


def test_the_penalty_scales_with_how_far_short_the_volume_falls():
    nearly = durability.assess_readiness(HALF, 38.0, 20.0)
    barely = durability.assess_readiness(HALF, 10.0, 20.0)

    assert 0.0 < nearly.penalty_pct < barely.penalty_pct


def test_the_total_is_capped_and_says_so():
    catastrophic = durability.measure_durability(_long_runs([90.0, 91.0, 92.0]))
    unready = durability.assess_readiness(MARATHON, 5.0, 3.0)
    adjusted = durability.derate(4.0 * 3600.0, catastrophic, unready)

    assert adjusted.capped
    assert adjusted.total_pct == pytest.approx(DEFAULTS.race_derate_cap_pct)
    assert 'capped' in adjusted.reasons[-1]


def test_nothing_measured_means_nothing_adjusted():
    adjusted = durability.derate(3600.0, None, None)

    assert adjusted.total_pct == 0.0
    assert adjusted.factor == 1.0
    assert not adjusted.reasons


def test_the_longest_run_is_read_from_the_recent_window_only():
    frame = _detail(
        [
            [pd.Timestamp('2025-01-01'), 12000.0, 35000.0, 4.0],
            [pd.Timestamp('2026-06-01'), 5400.0, 18000.0, 4.0],
        ]
    )

    assert durability.longest_run_km(frame, days=84.0) == pytest.approx(18.0)
    assert durability.longest_run_km(frame, days=1000.0) == pytest.approx(35.0)


def test_the_thresholds_are_configuration_not_literals():
    lenient = dataclasses.replace(DEFAULTS, ready_weekly_km_floor=10.0)

    assert durability.assess_readiness(MARATHON, 20.0, 30.0).penalty_pct > 0.0
    assert durability.assess_readiness(MARATHON, 20.0, 30.0, lenient).penalty_pct == 0.0
