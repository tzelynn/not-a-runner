import dataclasses

import numpy as np
import pandas as pd
import pytest

from running_analysis import readouts
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS

PROFILE = AthleteProfile(
    hr_max=190.0,
    hr_rest=50.0,
    vdot=45.0,
    hr_zones={'Z1': (120.0, 134.0)},
    pace_zones={'E': (418.3, 524.6), 'T': (351.7, 372.9)},
)


def _run(**overrides):
    row = {
        'activity_id': '1',
        'start_time_local': pd.Timestamp('2026-01-01 07:00'),
        'distance_m': 10000.0,
        'duration_s': 3000.0,
        'avg_pace_s_per_km': 480.0,
        'gap_pace_s_per_km': 480.0,
        'avg_hr': 130.0,
        'perf_index': 3.0,
        'trimp': 90.0,
        'ef': 0.88,
        'decoupling_pct': 2.0,
        'pacing': 'even',
        'easy_s': 2700.0,
        'moderate_s': 300.0,
        'hard_s': 0.0,
    }
    row.update(overrides)
    return row


def _frame(*rows):
    return pd.DataFrame(list(rows))


def _one(**overrides):
    return readouts.run_readouts(_frame(_run(**overrides)), PROFILE)[0]


def test_an_easy_run_kept_easy_reads_as_a_good_aerobic_run():
    read = _one()
    assert read.session == readouts.EASY
    assert read.tier == 'good'
    assert read.verdict == 'Aerobic easy run done properly'
    assert '90% of the time stayed below the moderate zone' in read.detail
    assert read.advice is None


def test_a_long_easy_run_is_named_as_a_long_run():
    read = _one(duration_s=DEFAULTS.long_run_min_s + 60.0)
    assert read.session == readouts.LONG_EASY
    assert 'long run' in read.verdict


ZONED = dataclasses.replace(
    PROFILE, hr_zones={'Z1': (131.0, 147.0), 'Z2': (147.0, 163.0)}
)


def _zoned(**overrides):
    row = {'easy_s': 1400.0, 'moderate_s': 2200.0, 'hard_s': 0.0, **overrides}
    return readouts.run_readouts(_frame(_run(**row)), ZONED)[0]


def test_a_run_settled_a_beat_over_the_ceiling_is_easy():
    # 39% of its time was in Z1-Z2, but it sat at 164 against a ceiling of 163
    read = _zoned(settled_hr=164.0, late_hr=165.0)
    assert read.session == readouts.EASY
    assert read.tier == 'good'
    assert 'settled at 164 bpm' in read.summary and '163' in read.summary


def test_a_run_settled_clearly_over_the_ceiling_is_not_easy():
    read = _zoned(settled_hr=168.0, late_hr=168.0)
    assert read.session == readouts.STEADY
    assert 'settled at 168 bpm' in read.detail
    assert 'under 163 bpm' in read.advice


def test_an_easy_run_that_climbed_late_says_so_without_failing_it():
    read = _zoned(
        settled_hr=164.0, late_hr=170.0, duration_s=3700.0, decoupling_pct=8.3
    )
    assert read.session == readouts.LONG_EASY
    assert read.tier == 'neutral'
    assert read.verdict == 'Easy, drifted high at the end'
    assert '8.3%' in read.detail and '163 bpm' in read.advice
    assert len(read.summary.split()) <= DEFAULTS.dashboard_max_words


def test_a_large_fade_still_reads_as_a_fade():
    read = _zoned(
        settled_hr=164.0, late_hr=170.0, duration_s=7200.0, decoupling_pct=12.0
    )
    assert read.verdict == 'Faded over the second half'


def test_hard_work_makes_a_run_hard_wherever_heart_rate_settled():
    read = _zoned(settled_hr=150.0, late_hr=150.0, hard_s=1000.0)
    assert read.session == readouts.HARD


def test_an_easy_heart_rate_is_never_failed_on_pace():
    assert _zoned(settled_hr=150.0, late_hr=152.0, gap_pace_s_per_km=330.0).tier == (
        'good'
    )


def test_a_long_run_that_decouples_is_told_why_and_what_to_do():
    read = _one(duration_s=5400.0, decoupling_pct=9.2)
    assert read.tier == 'warning'
    assert read.verdict == 'Faded over the second half'
    assert '9.2%' in read.detail and '5% reference' in read.detail
    assert 'carbohydrate' in read.advice


def test_a_grey_zone_run_is_told_to_pick_a_side_with_the_threshold_pace():
    read = _one(easy_s=1200.0, moderate_s=1800.0, hard_s=0.0)
    assert read.session == readouts.STEADY
    assert read.tier == 'warning'
    assert '60% of the time sat in Z3' in read.detail
    assert '5:52–6:13/km' in read.advice


def test_a_hard_session_held_together_reads_as_good():
    read = _one(easy_s=1200.0, moderate_s=600.0, hard_s=1200.0, pacing='negative')
    assert read.session == readouts.HARD
    assert read.tier == 'good'
    assert '40% of the time was at Z4–Z5' in read.detail
    assert read.advice is None


def test_a_run_that_was_hard_throughout_is_not_called_a_quality_session():
    read = _one(easy_s=300.0, moderate_s=300.0, hard_s=2400.0, pacing='positive')
    assert read.session == readouts.HARD
    assert read.tier == 'warning'
    assert read.verdict == 'Hard from start to finish'
    assert '80% of the run sat at Z4–Z5' in read.detail
    assert 'warm-up' in read.advice


def test_a_hard_session_that_faded_gets_a_pacing_correction():
    read = _one(easy_s=1200.0, moderate_s=600.0, hard_s=1200.0, pacing='positive')
    assert read.tier == 'warning'
    assert read.verdict == 'Quality session faded in the second half'
    assert 'slower' in read.advice


def test_a_hard_session_that_decoupled_is_not_treated_as_a_fault():
    read = _one(easy_s=1200.0, moderate_s=600.0, hard_s=1200.0, decoupling_pct=14.0)
    assert read.tier == 'neutral'
    assert 'by design' in read.detail
    assert read.advice is None


def test_a_run_with_no_zone_time_is_left_unread_rather_than_guessed():
    read = _one(easy_s=None, moderate_s=None, hard_s=None)
    assert read.session == readouts.UNCLASSIFIED
    assert read.tier == 'neutral'
    assert read.verdict == 'Not enough data to read this run'


def test_classify_session_reads_a_bare_mapping():
    assert readouts.classify_session({'easy_s': 100.0}) == readouts.EASY
    assert readouts.classify_session({}) == readouts.UNCLASSIFIED


def test_form_compares_a_run_against_the_median_of_the_runs_before_it():
    frame = _frame(*[_run(activity_id=str(i), perf_index=3.0) for i in range(4)])
    frame.loc[3, 'perf_index'] = 3.6
    reads = readouts.run_readouts(frame, PROFILE)
    # no baseline for the first three runs
    assert [r.form_delta_pct for r in reads[:3]] == [None, None, None]
    assert reads[3].form_delta_pct == pytest.approx(20.0)
    assert reads[3].form_direction == readouts.BETTER
    assert '20% better' in reads[3].detail


def test_a_move_inside_the_noise_floor_reads_as_in_line():
    frame = _frame(*[_run(activity_id=str(i), perf_index=3.0) for i in range(4)])
    frame.loc[3, 'perf_index'] = 3.0 * (1 + DEFAULTS.readout_form_delta_pct / 200.0)
    reads = readouts.run_readouts(frame, PROFILE)
    assert reads[3].form_direction == readouts.FLAT
    assert 'in line with your last 3 runs' in reads[3].detail


def test_a_drop_is_reported_without_being_called_a_trend():
    frame = _frame(*[_run(activity_id=str(i), perf_index=3.0) for i in range(4)])
    frame.loc[3, 'perf_index'] = 2.4
    reads = readouts.run_readouts(frame, PROFILE)
    assert reads[3].form_direction == readouts.WORSE
    assert '20% below' in reads[3].detail
    assert 'one run is weather and sleep' in reads[3].detail


def test_an_unscored_run_has_no_form_reading_and_does_not_poison_the_baseline():
    frame = _frame(
        *[_run(activity_id=str(i), perf_index=3.0) for i in range(3)],
        _run(activity_id='3', perf_index=np.nan),
        _run(activity_id='4', perf_index=3.0),
    )
    reads = readouts.run_readouts(frame, PROFILE)
    assert reads[3].form_delta_pct is None
    assert reads[4].form_direction == readouts.FLAT


def test_advice_summary_collapses_repeats_and_orders_by_count():
    frame = _frame(
        _run(activity_id='a', easy_s=1200.0, moderate_s=1800.0),
        _run(activity_id='b', duration_s=5400.0, decoupling_pct=9.0),
        _run(activity_id='c', easy_s=1200.0, moderate_s=1800.0),
        _run(activity_id='d'),
    )
    items = readouts.advice_summary(readouts.run_readouts(frame, PROFILE))
    assert [(i.verdict, i.runs) for i in items] == [
        ('Stuck in the moderate middle', 2),
        ('Faded over the second half', 1),
    ]
    assert all(item.advice for item in items)


def test_advice_summary_is_empty_when_every_run_was_executed_well():
    frame = _frame(_run(activity_id='a'), _run(activity_id='b'))
    assert readouts.advice_summary(readouts.run_readouts(frame, PROFILE)) == []


def test_an_empty_frame_reads_as_nothing():
    assert readouts.run_readouts(pd.DataFrame(), PROFILE) == []


def test_advice_falls_back_to_generic_wording_without_pace_zones():
    bare = AthleteProfile(
        hr_max=None, hr_rest=None, vdot=None, hr_zones={}, pace_zones={}
    )
    frame = _frame(_run(easy_s=1200.0, moderate_s=1800.0, hard_s=0.0))
    read = readouts.run_readouts(frame, bare)[0]
    assert 'threshold pace' in read.advice
    assert '/km' not in read.advice
