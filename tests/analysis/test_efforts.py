import numpy as np
import pandas as pd
import pytest

from running_analysis import efforts
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS

PROFILE = AthleteProfile(
    hr_max=190.0, hr_rest=50.0, vdot=45.0, hr_zones={}, pace_zones={}
)


def _stream(seconds, speed_by_second, hr_by_second=None):
    """A per-second stream from a speed schedule, distance integrated from it."""
    t = np.arange(seconds, dtype=float)
    speed = np.asarray(speed_by_second, dtype=float)
    dist = np.concatenate([[0.0], np.cumsum(speed)[:-1]])
    frame = {'elapsed_s': t, 'distance_m': dist}
    if hr_by_second is not None:
        frame['hr'] = np.asarray(hr_by_second, dtype=float)
    return pd.DataFrame(frame)


def _with_surge(total=1800, base=3.0, surge=5.0, at=600, length=300, hr=None):
    speed = np.full(total, base)
    speed[at : at + length] = surge
    hr_arr = None
    if hr is not None:
        hr_arr = np.full(total, hr[0], dtype=float)
        hr_arr[at : at + length] = hr[1]
    return _stream(total, speed, hr_arr)


def _row(curve, duration):
    match = curve[curve['duration_s'] == duration]
    return None if match.empty else match.iloc[0]


def test_curve_finds_a_surge_buried_inside_an_easy_run():
    # A 300 s surge at 5.0 m/s inside 30 min at 3.0 m/s. As a whole activity
    # the run averages 3.33 m/s and the surge is invisible.
    streams = {'1': _with_surge()}
    curve = efforts.mean_maximal_curve(streams, _activities(), PROFILE)

    best_300 = _row(curve, 300.0)
    assert best_300 is not None
    assert best_300['speed_mps'] == pytest.approx(5.0, abs=0.02)
    assert best_300['distance_m'] == pytest.approx(1500.0, abs=10.0)


def test_longer_windows_are_slower_than_the_surge_that_seeds_them():
    # The best 600 s window is the surge plus 300 s of easy running:
    # (300*5.0 + 300*3.0) / 600 = 4.0 m/s. Derived here, not read off the module.
    streams = {'1': _with_surge()}
    curve = efforts.mean_maximal_curve(streams, _activities(), PROFILE)

    assert _row(curve, 600.0)['speed_mps'] == pytest.approx(4.0, abs=0.05)
    # and the curve is monotonically non-increasing in duration, as any
    # mean-maximal curve must be
    speeds = curve.sort_values('duration_s')['speed_mps'].to_numpy()
    assert np.all(np.diff(speeds) <= 1e-9)


def test_curve_takes_the_best_window_across_activities():
    streams = {
        '1': _with_surge(surge=5.0),
        '2': _with_surge(surge=6.0),
    }
    curve = efforts.mean_maximal_curve(streams, _activities(), PROFILE)

    best = _row(curve, 300.0)
    assert best['speed_mps'] == pytest.approx(6.0, abs=0.02)
    assert best['activity_id'] == '2'


def test_windows_shorter_than_the_stream_only():
    # A 200 s stream can support the 60 s and 120 s windows and nothing longer.
    streams = {'1': _stream(200, np.full(200, 3.0))}
    curve = efforts.mean_maximal_curve(streams, _activities(), PROFILE)

    assert set(curve['duration_s']) == {60.0, 120.0}


def test_uneven_sampling_is_handled_by_elapsed_time_not_row_count():
    # 10 s sampling: 180 rows spanning 1800 s. A row-offset implementation
    # would read window 300 as 300 rows = 3000 s and find nothing.
    t = np.arange(0, 1800, 10, dtype=float)
    dist = t * 3.0
    stream = pd.DataFrame({'elapsed_s': t, 'distance_m': dist})
    curve = efforts.mean_maximal_curve({'1': stream}, _activities(), PROFILE)

    assert _row(curve, 300.0)['speed_mps'] == pytest.approx(3.0, abs=0.05)


def test_maximal_efforts_gate_on_heart_rate():
    # Z5 during the surge (hr_frac 0.93) is maximal; the easy run around it is not.
    hot = _with_surge(hr=(140.0, 180.0))
    streams = {'1': hot}
    curve = efforts.mean_maximal_curve(streams, _activities(), PROFILE)

    surge = _row(curve, 300.0)
    assert surge['hr_frac'] == pytest.approx((180.0 - 50.0) / 140.0, abs=0.01)

    gated = efforts.maximal_efforts(curve, DEFAULTS)
    assert (1500.0, 300.0) in [
        (pytest.approx(d, abs=10.0), pytest.approx(t, abs=1.0)) for d, t in gated
    ]
    # the hour-long window averages an easy heart rate and is not maximal
    assert all(t <= 600.0 for _, t in gated)


def test_an_all_easy_run_yields_no_maximal_effort():
    streams = {'1': _stream(1800, np.full(1800, 3.0), np.full(1800, 130.0))}
    curve = efforts.mean_maximal_curve(streams, _activities(), PROFILE)

    assert not curve.empty  # the curve still exists
    assert efforts.maximal_efforts(curve, DEFAULTS) == []


def test_a_stream_without_heart_rate_still_yields_a_curve():
    streams = {'1': _with_surge()}
    curve = efforts.mean_maximal_curve(streams, _activities(), PROFILE)

    assert _row(curve, 300.0)['speed_mps'] == pytest.approx(5.0, abs=0.02)
    assert curve['hr_frac'].isna().all()
    assert efforts.maximal_efforts(curve, DEFAULTS) == []


def test_no_hr_bounds_means_no_hr_fraction():
    bare = AthleteProfile(
        hr_max=None, hr_rest=None, vdot=None, hr_zones={}, pace_zones={}
    )
    streams = {'1': _with_surge(hr=(140.0, 180.0))}
    curve = efforts.mean_maximal_curve(streams, _activities(), bare)

    assert curve['hr_frac'].isna().all()
    assert efforts.maximal_efforts(curve, DEFAULTS) == []


def test_efforts_feed_critical_speed_directly():
    from running_analysis import trends

    streams = {
        '1': _with_surge(hr=(140.0, 180.0)),
        '2': _with_surge(surge=5.5, at=600, length=180, hr=(140.0, 182.0)),
    }
    curve = efforts.mean_maximal_curve(streams, _activities(), PROFILE)
    fit = trends.fit_critical_speed(efforts.maximal_efforts(curve, DEFAULTS), DEFAULTS)

    # the shape fit_critical_speed expects, and genuinely maximal efforts, so
    # the intercept is a real D' rather than the negative one whole activities give
    assert fit.cs is not None
    assert fit.confidence != 'insufficient'


def test_empty_and_degenerate_inputs_return_the_declared_columns():
    empty = efforts.mean_maximal_curve({}, _activities(), PROFILE)
    assert list(empty.columns) == efforts.MMP_COLUMNS
    assert empty.empty
    assert efforts.maximal_efforts(empty, DEFAULTS) == []

    # a stream with one row, and one missing the columns entirely
    short = efforts.mean_maximal_curve(
        {'1': pd.DataFrame({'elapsed_s': [0.0], 'distance_m': [0.0]})},
        _activities(),
        PROFILE,
    )
    assert short.empty
    junk = efforts.mean_maximal_curve(
        {'1': pd.DataFrame({'nope': [1.0, 2.0]})}, _activities(), PROFILE
    )
    assert junk.empty


def test_curve_carries_the_run_each_effort_came_from():
    curve = efforts.mean_maximal_curve({'2': _with_surge()}, _activities(), PROFILE)
    best = _row(curve, 300.0)
    assert best['activity_id'] == '2'
    assert str(best['start_time_local'])[:10] == '2026-01-08'


def _activities():
    return pd.DataFrame(
        {
            'activity_id': ['1', '2'],
            'start_time_local': pd.to_datetime(
                ['2026-01-01 07:00:00', '2026-01-08 07:00:00']
            ),
        }
    )


def test_whole_runs_are_offered_as_candidates_too():
    # The curve samples fixed durations, so a complete 20-minute time trial is
    # only ever seen as sub-windows of itself, run at 20-minute pace. The whole
    # run is the actual maximal effort and must be available.
    streams = {'1': _stream(1200, np.full(1200, 4.0), np.full(1200, 182.0))}
    activities = pd.DataFrame(
        {
            'activity_id': ['1'],
            'start_time_local': pd.to_datetime(['2026-01-01 07:00:00']),
            'distance_m': [4800.0],
            'duration_s': [1200.0],
            'avg_hr': [182.0],
        }
    )
    curve = efforts.mean_maximal_curve(streams, activities, PROFILE)

    without = efforts.maximal_efforts(curve, DEFAULTS)
    with_whole = efforts.maximal_efforts(curve, DEFAULTS, activities, PROFILE)

    assert (4800.0, 1200.0) not in without
    assert (4800.0, 1200.0) in with_whole


def test_an_easy_whole_run_is_not_a_maximal_effort():
    activities = pd.DataFrame(
        {
            'activity_id': ['1'],
            'start_time_local': pd.to_datetime(['2026-01-01 07:00:00']),
            'distance_m': [12000.0],
            'duration_s': [3600.0],
            'avg_hr': [130.0],
        }
    )
    assert (
        efforts.maximal_efforts(
            efforts.mean_maximal_curve({}, activities, PROFILE),
            DEFAULTS,
            activities,
            PROFILE,
        )
        == []
    )


def test_whole_runs_need_a_profile_to_be_gated():
    activities = pd.DataFrame(
        {
            'activity_id': ['1'],
            'start_time_local': pd.to_datetime(['2026-01-01 07:00:00']),
            'distance_m': [4800.0],
            'duration_s': [1200.0],
            'avg_hr': [182.0],
        }
    )
    bare = AthleteProfile(
        hr_max=None, hr_rest=None, vdot=None, hr_zones={}, pace_zones={}
    )
    empty = efforts.mean_maximal_curve({}, activities, bare)
    assert efforts.maximal_efforts(empty, DEFAULTS, activities, bare) == []


# --- the two gates: what counts as a run, and what counts as maximal --------


def test_a_stream_with_no_activity_row_is_not_on_the_curve():
    # loaders.iter_streams yields every stream file in the export, rides
    # included. A ride at 8 m/s would define this athlete's whole curve.
    streams = {
        '1': _with_surge(hr=(150, 185)),
        'ride': _stream(1800, np.full(1800, 8.0), np.full(1800, 120.0)),
    }
    curve = efforts.mean_maximal_curve(streams, _activities(), PROFILE)

    assert set(curve['activity_id']) == {'1'}
    assert curve['speed_mps'].max() < 8.0


def test_an_empty_activity_frame_does_not_discard_every_stream():
    streams = {'1': _with_surge(hr=(150, 185))}
    curve = efforts.mean_maximal_curve(streams, pd.DataFrame(), PROFILE)

    assert not curve.empty


def test_the_maximal_bar_falls_with_duration_and_holds_below_the_reference():
    short = efforts.maximal_hr_frac(120.0)
    reference = efforts.maximal_hr_frac(DEFAULTS.race_maximal_ref_s)
    hour = efforts.maximal_hr_frac(3600.0)
    long = efforts.maximal_hr_frac(9600.0)

    # below the reference Daniels' curve is already at its ceiling, so the bar
    # is exactly the flat one it always was
    assert short == pytest.approx(DEFAULTS.race_maximal_hr_frac)
    assert reference == pytest.approx(DEFAULTS.race_maximal_hr_frac)
    assert hour < reference
    assert long < hour
    assert long >= DEFAULTS.race_maximal_hr_frac_floor


def test_a_long_race_pace_effort_counts_as_maximal_and_an_easy_one_does_not():
    frame = pd.DataFrame(
        {
            'duration_s': [9600.0, 9600.0, 600.0],
            'hr_frac': [0.84, 0.62, 0.84],
        }
    )
    gated = efforts.gate_maximal(frame)

    # 84% of reserve for two and a half hours is a race; for ten minutes it is
    # not, and 62% is not maximal at any length
    assert list(gated.index) == [0]


def test_a_frame_with_no_heart_rate_gates_nothing_in():
    frame = pd.DataFrame({'duration_s': [600.0, 3600.0]})

    assert efforts.gate_maximal(frame).empty


def test_whole_run_efforts_carry_the_id_that_makes_them_pairable():
    activities = pd.DataFrame(
        {
            'activity_id': ['a', 'b'],
            'distance_m': [21097.5, 10000.0],
            'duration_s': [9000.0, 3000.0],
            'avg_hr': [172.0, 120.0],
        }
    )
    rows = efforts.whole_run_maximal_efforts(activities, PROFILE)

    assert list(rows['activity_id']) == ['a']
    assert set(efforts.WHOLE_RUN_COLUMNS) <= set(rows.columns)
