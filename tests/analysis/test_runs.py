import numpy as np
import pandas as pd
import pytest

from running_analysis import runs
from running_analysis.athlete import AthleteProfile


def _profile(hr_max=200.0, hr_rest=50.0):
    return AthleteProfile(
        hr_max=hr_max,
        hr_rest=hr_rest,
        vdot=45.0,
        hr_zones={
            'Z1': (125.0, 140.0),
            'Z2': (140.0, 155.0),
            'Z3': (155.0, 170.0),
            'Z4': (170.0, 185.0),
            'Z5': (185.0, 200.0),
        },
        pace_zones={'E': (300.0, 340.0)},
    )


def _stream(n=200, speed=3.0, hr=150.0):
    t = np.arange(n, dtype=float)
    return pd.DataFrame(
        {
            'elapsed_s': t,
            'distance_m': t * speed,
            'altitude_m': np.zeros(n),
            'hr': np.full(n, hr),
        }
    )


def _activities(rows=1):
    return pd.DataFrame(
        {
            'activity_id': [str(i + 1) for i in range(rows)],
            'start_time_local': pd.to_datetime(
                [f'2026-01-{i + 1:02d} 07:00:00' for i in range(rows)]
            ),
            'activity_name': [f'run {i}' for i in range(rows)],
            'distance_m': [6000.0] * rows,
            'duration_s': [1800.0] * rows,
            'avg_pace_s_per_km': [300.0] * rows,
            'avg_hr': [150.0] * rows,
            'max_hr': [180.0] * rows,
            'avg_cadence': [160.0] * rows,
            'temperature_c': [12.0] * rows,
            'elevation_gain_m': [5.0] * rows,
        }
    )


def test_hr_zone_seconds_buckets_by_upper_bound():
    profile = _profile()
    stream = pd.DataFrame(
        {'elapsed_s': [0.0, 10.0, 20.0, 30.0], 'hr': [130.0, 130.0, 160.0, 160.0]}
    )
    zone_s = runs.hr_zone_seconds(stream, profile.hr_zones)
    assert zone_s['Z1'] == 10.0  # 130 bpm midpoint
    assert zone_s['Z3'] == 10.0  # 160 bpm midpoint
    # the 130 -> 160 transition lands in the zone of its midpoint (145 -> Z2)
    assert zone_s['Z2'] == 10.0
    assert sum(zone_s.values()) == 30.0


def test_hr_zone_seconds_counts_extremes_into_the_end_zones():
    profile = _profile()
    stream = pd.DataFrame({'elapsed_s': [0.0, 5.0, 10.0], 'hr': [60.0, 60.0, 60.0]})
    assert runs.hr_zone_seconds(stream, profile.hr_zones) == {
        'Z1': 10.0,
        'Z2': 0.0,
        'Z3': 0.0,
        'Z4': 0.0,
        'Z5': 0.0,
    }
    hot = pd.DataFrame({'elapsed_s': [0.0, 5.0], 'hr': [250.0, 250.0]})
    assert runs.hr_zone_seconds(hot, profile.hr_zones)['Z5'] == 5.0


def test_hr_zone_seconds_returns_empty_without_zones_or_hr():
    stream = pd.DataFrame({'elapsed_s': [0.0, 1.0], 'hr': [150.0, 150.0]})
    assert runs.hr_zone_seconds(stream, {}) == {}
    assert (
        runs.hr_zone_seconds(
            pd.DataFrame({'elapsed_s': [0.0, 1.0]}), _profile().hr_zones
        )
        == {}
    )


def test_run_detail_table_populates_every_column():
    activities = _activities(2)
    streams = {'1': _stream(), '2': _stream(speed=3.2, hr=160.0)}
    detail = runs.run_detail_table(activities, streams, _profile())
    assert list(detail.columns) == runs.RUN_DETAIL_COLUMNS
    assert len(detail) == 2
    row = detail.iloc[0]
    assert row['gap_pace_s_per_km'] is not None
    assert row['perf_index'] > 0
    assert row['trimp'] > 0
    assert row['ef'] > 0
    assert row['pacing'] in ('negative', 'even', 'positive', 'unknown')
    assert row['easy_s'] + row['moderate_s'] + row['hard_s'] > 0


def test_run_detail_table_skips_runs_without_a_stream():
    detail = runs.run_detail_table(_activities(2), {'1': _stream()}, _profile())
    assert list(detail['activity_id']) == ['1']


def test_run_detail_table_is_sorted_chronologically():
    activities = _activities(3).iloc[::-1].reset_index(drop=True)
    streams = {aid: _stream() for aid in ('1', '2', '3')}
    detail = runs.run_detail_table(activities, streams, _profile())
    assert list(detail['start_time_local']) == sorted(detail['start_time_local'])


def test_run_detail_table_degrades_without_hr_bounds():
    profile = AthleteProfile(None, None, None, {}, {})
    detail = runs.run_detail_table(_activities(1), {'1': _stream()}, profile)
    assert len(detail) == 1
    assert detail.iloc[0]['trimp'] is None
    assert detail.iloc[0]['perf_index'] is None
    assert detail.iloc[0]['easy_s'] is None
    # metrics that need no HR bounds still land
    assert detail.iloc[0]['gap_pace_s_per_km'] is not None


def test_perf_table_from_details_matches_performance_table_shape():
    detail = runs.run_detail_table(
        _activities(2), {'1': _stream(), '2': _stream()}, _profile()
    )
    perf = runs.perf_table_from_details(detail)
    assert list(perf.columns) == ['activity_id', 'start_time_local', 'perf_index']
    assert len(perf) == 2
    assert runs.perf_table_from_details(pd.DataFrame()).empty


def test_perf_table_from_details_drops_unscored_runs():
    detail = pd.DataFrame(
        {
            'activity_id': ['1', '2'],
            'start_time_local': pd.to_datetime(['2026-01-01', '2026-01-02']),
            'perf_index': [3.5, None],
        }
    )
    assert list(runs.perf_table_from_details(detail)['activity_id']) == ['1']


def test_daily_trimp_from_details_sums_per_calendar_day():
    detail = pd.DataFrame(
        {
            'start_time_local': pd.to_datetime(
                ['2026-01-01 07:00', '2026-01-01 18:00', '2026-01-02 07:00']
            ),
            'trimp': [50.0, 25.0, None],
        }
    )
    assert runs.daily_trimp_from_details(detail) == {'2026-01-01': 75.0}


def _paced_stream(paces, step_s=5):
    """A stream whose every sample covers ground at the given pace."""
    t = np.arange(len(paces) + 1) * float(step_s)
    moved = np.concatenate([[0.0], np.cumsum(step_s / np.asarray(paces) * 1000.0)])
    return pd.DataFrame({'elapsed_s': t, 'distance_m': moved, 'hr': 150.0})


def test_the_smoothed_pace_steadies_a_jagged_run():
    noisy = np.where(np.arange(240) % 2, 400.0, 320.0)
    trace = runs.run_trace(_paced_stream(noisy))
    raw = np.array(trace['pace_s_per_km'], dtype=float)
    smooth = np.array(trace['pace_smooth'], dtype=float)
    assert len(smooth) == len(raw)
    assert np.nanstd(smooth) < np.nanstd(raw) / 4


def test_a_stop_does_not_bend_the_smoothed_pace():
    paces = np.full(240, 360.0)
    paces[120:123] = 6000.0  # fifteen seconds at the lights
    trace = runs.run_trace(_paced_stream(paces))
    assert np.nanmax(trace['pace_s_per_km']) > 1000
    assert np.nanmax(trace['pace_smooth']) == pytest.approx(360.0, abs=2)


def test_a_three_minute_interval_keeps_its_pace_when_smoothed():
    paces = np.full(240, 400.0)
    paces[100:136] = 280.0
    trace = runs.run_trace(_paced_stream(paces))
    assert np.nanmin(trace['pace_smooth']) == pytest.approx(280.0, abs=2)


def test_the_smoothed_pace_is_missing_where_the_pace_is():
    stream = _paced_stream(np.full(60, 360.0)).drop(columns='distance_m')
    trace = runs.run_trace(stream)
    assert trace['pace_smooth'] == [None] * len(trace['t_s'])


def test_settled_heart_rate_skips_the_warm_up_and_reads_the_late_climb():
    t = np.arange(0.0, 3600.0)
    hr = np.where(t < 600, 120.0, np.where(t < 2850, 150.0, 170.0))
    settled, late = runs.settled_heart_rate(pd.DataFrame({'elapsed_s': t, 'hr': hr}))
    assert settled == 150.0
    assert late == pytest.approx(170.0, abs=0.1)


def test_settled_heart_rate_weighs_time_not_samples():
    # dense samples at 180 for a minute, sparse ones at 150 for half an hour
    t = np.concatenate([np.arange(600.0, 660.0, 0.1), np.arange(660.0, 2460.0, 60.0)])
    hr = np.where(t < 660, 180.0, 150.0)
    frame = pd.DataFrame({'elapsed_s': np.r_[0.0, t], 'hr': np.r_[100.0, hr]})
    assert runs.settled_heart_rate(frame)[0] == 150.0


def test_settled_heart_rate_of_a_short_run_and_of_none():
    t = np.arange(0.0, 600.0)
    hr = np.where(t < 300, 120.0, 150.0)
    assert runs.settled_heart_rate(pd.DataFrame({'elapsed_s': t, 'hr': hr}))[0] == 150
    assert runs.settled_heart_rate(pd.DataFrame({'elapsed_s': t})) == (None, None)
