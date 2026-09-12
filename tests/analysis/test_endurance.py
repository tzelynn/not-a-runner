import numpy as np
import pandas as pd
import pytest

from running_analysis import endurance, zones
from running_analysis.config import DEFAULTS

T_MAS = DEFAULTS.ei_t_mas_s


def _curve(durations, speeds, hr_frac=0.95):
    """A mean-maximal curve with a chosen shape and effort level."""
    fracs = hr_frac if isinstance(hr_frac, list | tuple) else [hr_frac] * len(durations)
    return pd.DataFrame(
        {
            'duration_s': [float(d) for d in durations],
            'distance_m': [
                float(d) * float(v) for d, v in zip(durations, speeds, strict=True)
            ],
            'speed_mps': [float(v) for v in speeds],
            'activity_id': [str(i) for i in range(len(durations))],
            'start_time_local': pd.NaT,
            'avg_hr': [180.0] * len(durations),
            'hr_frac': list(fracs),
        }
    )


def _log_curve(ei, v_ref, durations, hr_frac=0.95):
    """A curve generated from a known endurance index, to recover it from."""
    speeds = [v_ref * (1.0 + ei / 100.0 * np.log(d / T_MAS)) for d in durations]
    return _curve(durations, speeds, hr_frac)


DURATIONS = (600.0, 1200.0, 1800.0, 3600.0)


def test_a_known_index_is_recovered_from_a_curve_built_from_it():
    # Shrinkage toward the -6.40 prior pulls a fitted -7.0 slightly up, so the
    # test asserts the direction and the neighbourhood, not an exact equality.
    profile = endurance.fit_endurance_index(_log_curve(-7.0, 4.0, DURATIONS))

    assert profile.confidence == 'fitted'
    assert profile.raw_ei == pytest.approx(-7.0, abs=0.1)
    assert -7.0 < profile.ei < DEFAULTS.ei_prior


def test_a_steep_curve_predicts_a_slower_race_than_a_shallow_one():
    steep = endurance.fit_endurance_index(_log_curve(-9.0, 4.0, DURATIONS))
    shallow = endurance.fit_endurance_index(_log_curve(-4.5, 4.0, DURATIONS))

    half = 21097.5
    assert endurance.time_for_distance(steep, half) > endurance.time_for_distance(
        shallow, half
    )


def test_the_index_is_shrunk_toward_the_prior_and_clamped_to_the_published_range():
    absurd = endurance.fit_endurance_index(_log_curve(-40.0, 4.0, DURATIONS))

    assert absurd.raw_ei < DEFAULTS.ei_min
    assert absurd.ei == pytest.approx(DEFAULTS.ei_min)


def test_a_clamped_index_still_passes_through_the_athletes_own_efforts():
    # The bug this guards: clamping the slope while keeping the intercept the
    # raw fit produced leaves a curve sitting above every point it was fitted
    # to, which then predicts a race faster than any effort in the history.
    curve = _log_curve(-16.5, 4.0, DURATIONS)
    profile = endurance.fit_endurance_index(curve)

    modelled = [endurance.sustainable_speed(profile, d) for d in curve['duration_s']]
    observed = list(curve['speed_mps'])
    assert any(m <= o for m, o in zip(modelled, observed, strict=True)), (
        'the fitted curve is above every observed effort'
    )
    assert sum(modelled) == pytest.approx(sum(observed), rel=0.15)


def test_intensity_is_controlled_for_rather_than_read_as_lost_endurance():
    # Constant true speed, but the long efforts were run easy. Without the
    # heart-rate covariate the fit reads the drop in effort as a collapse in
    # endurance; with it, the index stays near the prior.
    durations = [600.0, 1200.0, 1800.0, 3600.0]
    hr = [0.88, 0.80, 0.74, 0.66]
    speeds = [4.0 * f / 0.88 for f in hr]
    profile = endurance.fit_endurance_index(_curve(durations, speeds, hr))

    naive = np.polyfit(np.log(np.array(durations) / T_MAS), speeds, 1)
    naive_ei = 100.0 * naive[0] / naive[1]
    assert naive_ei < DEFAULTS.ei_min  # what the uncontrolled fit would have said
    assert profile.ei > naive_ei


def test_a_curve_run_all_at_one_effort_and_never_hard_is_not_fitted():
    # No heart-rate spread to control for and nothing near-maximal: the honest
    # answer is the published prior, not a number dressed up as personal.
    profile = endurance.fit_endurance_index(_log_curve(-7.0, 4.0, DURATIONS, 0.55))

    assert profile.confidence == 'prior'
    assert profile.ei == pytest.approx(DEFAULTS.ei_prior)
    assert profile.n_points == 0


def test_too_narrow_a_duration_range_is_not_a_slope():
    narrow = _log_curve(-7.0, 4.0, (600.0, 900.0, 1200.0))

    assert endurance.fit_endurance_index(narrow).confidence == 'prior'


def test_efforts_below_t_mas_are_not_used():
    # Only the four points at or beyond 420 s should reach the fit.
    curve = _log_curve(-7.0, 4.0, (60.0, 120.0, 300.0, *DURATIONS))

    assert endurance.fit_endurance_index(curve).n_points == len(DURATIONS)


def test_a_curve_that_does_not_fall_away_is_refused():
    rising = _curve(DURATIONS, [3.0, 3.2, 3.4, 3.6])

    assert endurance.fit_endurance_index(rising).confidence == 'prior'


def test_no_curve_falls_back_to_the_prior_anchored_on_the_vdot():
    profile = endurance.fit_endurance_index(None, vdot=45.0)

    assert profile.confidence == 'prior'
    assert profile.v_ref_mps == pytest.approx(
        zones.velocity_at_vdot(45.0, T_MAS) / 60.0
    )
    assert endurance.time_for_distance(profile, 10000.0) is not None


def test_speed_is_held_at_t_mas_rather_than_extrapolated_into_a_sprint():
    profile = endurance.fit_endurance_index(_log_curve(-7.0, 4.0, DURATIONS))

    assert endurance.sustainable_speed(profile, 60.0) == pytest.approx(
        endurance.sustainable_speed(profile, T_MAS)
    )


def test_the_daniels_index_is_a_real_number_in_the_published_neighbourhood():
    # Daniels' own curve has an endurance index too; it is what the tables
    # assume about every athlete at that fitness.
    index = endurance.daniels_endurance_index(45.0)

    assert index is not None
    assert -12.0 < index < 0.0


def test_the_verdict_names_the_gap_with_the_table_in_both_directions():
    steep = endurance.fit_endurance_index(_log_curve(-9.5, 4.0, DURATIONS))
    daniels = endurance.daniels_endurance_index(45.0)

    # A steeper index than the table's means the table is optimistic: it reads
    # faster than the athlete's own curve does at race distance.
    assert 'reads faster' in endurance.endurance_verdict(steep, daniels)
    assert 'reads slower' in endurance.endurance_verdict(steep, -12.0)


def test_time_for_distance_is_consistent_with_the_speed_it_solves():
    profile = endurance.fit_endurance_index(_log_curve(-6.0, 4.0, DURATIONS))
    t = endurance.time_for_distance(profile, 10000.0)

    assert t is not None
    assert endurance.sustainable_speed(profile, t) * t == pytest.approx(
        10000.0, rel=1e-6
    )
