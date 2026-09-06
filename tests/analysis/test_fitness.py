import dataclasses

import numpy as np
import pandas as pd
import pytest

from running_analysis import fitness, zones
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS

PROFILE = AthleteProfile(
    hr_max=190.0, hr_rest=50.0, vdot=45.0, hr_zones={}, pace_zones={}
)
RESERVE = 140.0


def _run(**overrides):
    row = {
        'activity_id': '1',
        'start_time_local': pd.Timestamp('2026-03-01 07:00:00'),
        'distance_m': 10000.0,
        'duration_s': 3000.0,
        'gap_pace_s_per_km': 300.0,
        'avg_hr': 155.0,
        'temperature_c': 10.0,
        'decoupling_pct': 2.0,
        'perf_index': 1.0,
    }
    row.update(overrides)
    return row


def _detail(*rows):
    return pd.DataFrame(list(rows) or [_run()])


def _expected_vdot(gap_pace_s_per_km, avg_hr, temp_c=10.0):
    """Independently re-derive the Swain estimate, without touching fitness.py."""
    pace = gap_pace_s_per_km
    if temp_c > DEFAULTS.temp_opt_c:
        pace = pace / (
            1.0 + DEFAULTS.temp_k_pct_per_c * (temp_c - DEFAULTS.temp_opt_c) / 100.0
        )
    v_m_per_min = 60000.0 / pace
    vo2 = zones.vo2_at_velocity(v_m_per_min)
    hr_frac = (avg_hr - 50.0) / RESERVE
    return 3.5 + (vo2 - 3.5) / hr_frac


def test_vdot_matches_an_independently_derived_swain_estimate():
    series = fitness.vdot_series(_detail(), PROFILE)

    assert len(series) == 1
    assert series['vdot'].iloc[0] == pytest.approx(
        _expected_vdot(300.0, 155.0), abs=1e-6
    )
    assert series['hr_frac'].iloc[0] == pytest.approx((155.0 - 50.0) / RESERVE)


def test_a_faster_run_at_the_same_heart_rate_reads_as_fitter():
    slow = fitness.vdot_series(_detail(_run(gap_pace_s_per_km=330.0)), PROFILE)
    fast = fitness.vdot_series(_detail(_run(gap_pace_s_per_km=270.0)), PROFILE)

    assert fast['vdot'].iloc[0] > slow['vdot'].iloc[0]


def test_the_same_pace_at_a_lower_heart_rate_reads_as_fitter():
    hard = fitness.vdot_series(_detail(_run(avg_hr=170.0)), PROFILE)
    easy = fitness.vdot_series(_detail(_run(avg_hr=140.0)), PROFILE)

    assert easy['vdot'].iloc[0] > hard['vdot'].iloc[0]


def test_heat_is_neutralised_before_the_estimate():
    # The same clock pace in the heat reflects more fitness, so the warm run
    # must score higher once neutralised.
    cool = fitness.vdot_series(_detail(_run(temperature_c=10.0)), PROFILE)
    warm = fitness.vdot_series(_detail(_run(temperature_c=25.0)), PROFILE)

    assert warm['vdot'].iloc[0] > cool['vdot'].iloc[0]
    assert warm['vdot'].iloc[0] == pytest.approx(
        _expected_vdot(300.0, 155.0, temp_c=25.0), abs=1e-6
    )


def test_a_run_without_a_temperature_is_still_scored():
    series = fitness.vdot_series(_detail(_run(temperature_c=None)), PROFILE)

    assert len(series) == 1
    assert series['vdot'].iloc[0] == pytest.approx(_expected_vdot(300.0, 155.0))


@pytest.mark.parametrize(
    ('field', 'value'),
    [
        ('avg_hr', 108.0),  # hr_frac 0.41, below fitness_hr_frac_min
        ('avg_hr', 178.0),  # hr_frac 0.91, above fitness_hr_frac_max
        ('duration_s', 600.0),  # under fitness_min_duration_s
        ('decoupling_pct', 14.0),  # over fitness_max_decoupling_pct
        ('gap_pace_s_per_km', None),  # treadmill: no GAP
        ('gap_pace_s_per_km', 0.0),  # non-positive denominator
        ('avg_hr', None),  # no heart rate
    ],
)
def test_gates_drop_a_run_rather_than_emitting_nan(field, value):
    series = fitness.vdot_series(_detail(_run(**{field: value})), PROFILE)

    assert series.empty
    assert list(series.columns) == fitness.VDOT_SERIES_COLUMNS


def test_a_run_missing_decoupling_entirely_is_still_scored():
    # decoupling is best-effort upstream; its absence is not evidence of drift
    series = fitness.vdot_series(_detail(_run(decoupling_pct=None)), PROFILE)

    assert len(series) == 1


def test_no_heart_rate_bounds_means_no_series_and_a_named_caveat():
    bare = AthleteProfile(
        hr_max=None, hr_rest=None, vdot=None, hr_zones={}, pace_zones={}
    )
    series = fitness.vdot_series(_detail(), bare)

    assert series.empty
    assert list(series.columns) == fitness.VDOT_SERIES_COLUMNS
    assert series.attrs['confidence'] == 'insufficient'
    assert 'heart' in series.attrs['caveat'].lower()


def test_empty_detail_returns_the_declared_columns():
    series = fitness.vdot_series(pd.DataFrame(), PROFILE)

    assert series.empty
    assert list(series.columns) == fitness.VDOT_SERIES_COLUMNS


def test_gates_are_configurable():
    cfg = dataclasses.replace(DEFAULTS, fitness_min_duration_s=300.0)
    short = _detail(_run(duration_s=600.0))

    assert fitness.vdot_series(short, PROFILE).empty
    assert len(fitness.vdot_series(short, PROFILE, cfg)) == 1


def test_calibration_shifts_the_series_onto_the_daniels_axis():
    series = fitness.vdot_series(_detail(), PROFILE)
    observed = series['vdot'].iloc[0]
    # a genuinely maximal 3000 m in 11:00 has a known Daniels VDOT
    effort = (3000.0, 660.0)
    truth = zones.vdot_from_effort(*effort)

    shifted, delta = fitness.calibrate(series, [effort])

    assert delta == pytest.approx(truth - observed, abs=1e-6)
    assert shifted['vdot'].iloc[0] == pytest.approx(truth, abs=1e-6)
    assert shifted.attrs['confidence'] == 'calibrated'


def test_calibration_anchors_on_the_best_effort_not_the_average():
    series = fitness.vdot_series(
        _detail(
            _run(activity_id='1'),
            _run(activity_id='2', gap_pace_s_per_km=310.0),
        ),
        PROFILE,
    )
    efforts = [(3000.0, 660.0), (5000.0, 1180.0)]

    shifted, delta = fitness.calibrate(series, efforts)

    assert delta is not None
    # every observation moves by the same single offset — a shift, not a rescale
    moved = shifted['vdot'].to_numpy() - series['vdot'].to_numpy()
    assert np.allclose(moved, delta)


def test_calibration_without_a_maximal_effort_leaves_the_series_alone():
    series = fitness.vdot_series(_detail(), PROFILE)

    shifted, delta = fitness.calibrate(series, [])

    assert delta is None
    assert shifted['vdot'].iloc[0] == pytest.approx(series['vdot'].iloc[0])
    assert shifted.attrs['confidence'] == 'uncalibrated'
    assert 'maximal' in shifted.attrs['caveat'].lower()


def test_calibration_of_an_empty_series_is_a_no_op():
    empty = fitness.vdot_series(pd.DataFrame(), PROFILE)
    shifted, delta = fitness.calibrate(empty, [(3000.0, 660.0)])

    assert shifted.empty
    assert delta is None


def test_garmin_crosscheck_reports_agreement_without_blending():
    series = fitness.vdot_series(_detail(), PROFILE)
    ours = series['vdot'].iloc[0]
    activities = pd.DataFrame({'activity_id': ['1'], 'vo2max': [ours]})
    wellness = pd.DataFrame(
        {'date': pd.to_datetime(['2026-03-01']), 'vo2max_running': [ours]}
    )

    note = fitness.garmin_crosscheck(series, activities, wellness)

    assert note is not None
    assert 'agree' in note.lower()
    # and the series itself is untouched — the cross-check is reported, not merged
    assert series['vdot'].iloc[0] == pytest.approx(ours)


def test_garmin_crosscheck_names_a_disagreement():
    series = fitness.vdot_series(_detail(), PROFILE)
    far = series['vdot'].iloc[0] + 9.0
    activities = pd.DataFrame({'activity_id': ['1'], 'vo2max': [far]})

    note = fitness.garmin_crosscheck(series, activities, pd.DataFrame())

    assert note is not None
    assert 'Garmin' in note
    assert any(ch.isdigit() for ch in note)


def test_garmin_crosscheck_is_silent_without_garmin_numbers():
    series = fitness.vdot_series(_detail(), PROFILE)

    assert fitness.garmin_crosscheck(series, pd.DataFrame(), pd.DataFrame()) is None
    assert (
        fitness.garmin_crosscheck(pd.DataFrame(), pd.DataFrame(), pd.DataFrame())
        is None
    )


def test_calibration_ignores_sub_maximal_windows_cut_from_longer_efforts():
    # The best-effort curve reports the fastest 60 s, 5 min and 20 min found
    # anywhere in the streams. Inside a 20-minute time trial the first minute
    # is run at 20-minute pace, so vdot_from_effort on it lands far below what
    # the athlete owns. Averaging over these drags the whole fitness scale
    # down; anchoring on the best discards them.
    series = fitness.vdot_series(_detail(), PROFILE)
    time_trial = (4716.0, 1200.0)
    inner_minute = (236.0, 60.0)
    assert zones.vdot_from_effort(*inner_minute) < zones.vdot_from_effort(*time_trial)

    with_junk, delta_junk = fitness.calibrate(series, [time_trial, inner_minute])
    clean, delta_clean = fitness.calibrate(series, [time_trial])

    assert delta_junk == pytest.approx(delta_clean)
    assert with_junk['vdot'].iloc[0] == pytest.approx(clean['vdot'].iloc[0])
