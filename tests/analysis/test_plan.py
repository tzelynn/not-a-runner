import datetime as _dt

import numpy as np
import pandas as pd
import pytest

from running_analysis import plan, readouts
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS
from running_analysis.plan import Session as _Session
from running_analysis.plan import WeekPlan as _WeekPlan
from running_analysis.plan import week_schedule

PROFILE = AthleteProfile(
    hr_max=190.0,
    hr_rest=50.0,
    vdot=45.0,
    hr_zones={'Z1': (120.0, 134.0)},
    pace_zones={'E': (418.3, 524.6), 'T': (351.7, 372.9), 'I': (325.0, 340.0)},
)


def _detail(weeks=6, per_week=4, km=10.0, easy_s=2700.0, moderate_s=300.0):
    """A run every other day, `per_week` runs a week, at a steady weekly volume."""
    rows = []
    start = pd.Timestamp('2026-01-05 07:00')  # a Monday
    for week in range(weeks):
        for run in range(per_week):
            rows.append(
                {
                    'activity_id': f'{week}-{run}',
                    'start_time_local': start
                    + pd.Timedelta(week, unit='W')
                    + pd.Timedelta(run, unit='D'),
                    'distance_m': km * 1000.0,
                    'duration_s': 3000.0,
                    'avg_pace_s_per_km': 480.0,
                    'gap_pace_s_per_km': 480.0,
                    'avg_hr': 130.0,
                    'perf_index': 3.0,
                    'trimp': 90.0,
                    'ef': 0.88,
                    'decoupling_pct': 2.0,
                    'pacing': 'even',
                    'easy_s': easy_s,
                    'moderate_s': moderate_s,
                    'hard_s': 0.0,
                }
            )
    return pd.DataFrame(rows)


def _load(acwr=1.0, form=100.0):
    dates = pd.date_range('2026-01-05', periods=40, freq='D')
    return {
        'acwr': pd.DataFrame(
            {'date': dates, 'acute': 60.0, 'chronic': 55.0, 'acwr': acwr}
        ),
        'fitness_fatigue': pd.DataFrame(
            {'date': dates, 'fitness': 500.0, 'fatigue': 200.0, 'performance': form}
        ),
    }


def _plan(detail=None, training_load=None, profile=PROFILE, cfg=DEFAULTS):
    detail = _detail() if detail is None else detail
    reads = readouts.run_readouts(detail, profile, cfg)
    return plan.build_week_plan(detail, training_load, profile, reads, cfg)


def test_no_runs_means_no_plan():
    assert plan.build_week_plan(pd.DataFrame(), {}, PROFILE) is None


def test_a_ratio_over_the_sweet_spot_stops_the_week_growing_and_no_more():
    # the ratio does not predict running injury (Frandsen 2025), so on its own
    # it may hold a week but not cut one
    week = _plan(training_load=_load(acwr=1.6))
    assert week.stance == plan.HOLD
    assert 'climbing fast' in week.summary
    assert any('1.60' in reason and 'above' in reason for reason in week.reasons)


def test_a_ratio_under_the_sweet_spot_says_build():
    week = _plan(training_load=_load(acwr=0.6))
    assert week.stance == plan.BUILD
    assert week.headline == 'Build on this week'
    assert any('room to add' in reason for reason in week.reasons)


def test_a_ratio_inside_the_sweet_spot_says_hold():
    week = _plan(training_load=_load(acwr=1.0))
    assert week.stance == plan.HOLD
    assert any('inside the 0.8–1.3 sweet spot' in reason for reason in week.reasons)


def test_negative_form_overrides_a_comfortable_ratio():
    week = _plan(training_load=_load(acwr=1.0, form=-120.0))
    assert week.stance == plan.EASE
    assert any('fatigue is currently ahead of fitness' in r for r in week.reasons)


def test_a_ramp_past_the_ten_percent_guideline_says_ease_off():
    detail = _detail(weeks=5)
    last_week = _detail(weeks=1, km=20.0)
    last_week['start_time_local'] += pd.Timedelta(5, unit='W')
    last_week['activity_id'] = ['ramp-' + str(i) for i in range(len(last_week))]
    # a trailing partial week keeps the ramped week from being the incomplete one
    tail = _detail(weeks=1)
    tail['start_time_local'] += pd.Timedelta(6, unit='W')
    tail['activity_id'] = ['tail-' + str(i) for i in range(len(tail))]
    week = _plan(detail=pd.concat([detail, last_week, tail], ignore_index=True))
    assert week.stance == plan.EASE
    assert any('past the 10% guideline' in reason for reason in week.reasons)


def test_holding_repeats_the_last_complete_week():
    week = _plan()
    assert week.volume_km == 40.0  # 4 runs x 10 km
    assert 'repeat last week' in week.volume_line


def test_building_adds_the_ten_percent_the_guideline_allows():
    week = _plan(training_load=_load(acwr=0.6))
    assert week.volume_km == 44.0
    assert 'plus 10%' in week.volume_line


def test_the_intensity_split_follows_the_easy_share_target():
    week = _plan()
    assert week.easy_km == 32.0  # 80% of 40
    assert week.quality_km == 8.0
    assert '80/20 split' in week.intensity_line


def test_the_intensity_line_names_the_grey_zone_when_the_athlete_lives_there():
    week = _plan(detail=_detail(easy_s=900.0, moderate_s=2100.0))
    assert 'moderate grey zone' in week.intensity_line
    assert 'the single biggest thing to change' in week.intensity_line


def test_the_long_run_is_never_shorter_than_an_easy_run():
    for per_week in range(2, 8):
        week = _plan(detail=_detail(per_week=per_week))
        distances = {}
        for session in week.sessions:
            if session.zone == 'E':
                distances[session.name] = float(
                    session.detail.split('about ')[1].split(' km')[0]
                )
        assert distances['Long easy run'] >= distances.get('Easy run', 0.0)


def test_the_sessions_carry_the_athletes_own_paces_in_min_per_km():
    week = _plan()
    detail = ' '.join(s.detail for s in week.sessions)
    assert '6:58–8:45/km' in detail  # E zone
    assert '5:52–6:13/km' in detail  # T zone
    assert 'sec/km' not in detail and 'None' not in detail


def test_easing_off_keeps_one_quality_session_rather_than_two():
    hard = _plan(training_load=_load(form=-120.0))
    steady = _plan(training_load=_load(acwr=1.0))
    assert sum(1 for s in hard.sessions if s.zone in ('T', 'I')) == 1
    assert sum(1 for s in steady.sessions if s.zone in ('T', 'I')) == 2


def test_a_week_too_short_for_a_second_quality_day_does_not_get_one():
    week = _plan(detail=_detail(per_week=3), training_load=_load(acwr=1.0))
    assert sum(1 for s in week.sessions if s.zone in ('T', 'I')) == 1


def test_sessions_render_without_paces_when_the_zones_are_unknown():
    profile = AthleteProfile(
        hr_max=190.0, hr_rest=50.0, vdot=None, hr_zones={}, pace_zones={}
    )
    week = _plan(profile=profile)
    assert week.sessions
    for session in week.sessions:
        assert '/km' not in session.detail
        assert 'None' not in session.detail


def test_a_single_run_a_week_is_not_shaped_into_a_session_menu():
    week = _plan(detail=_detail(per_week=1))
    assert week.sessions == []
    assert week.volume_km is not None  # the volume target still stands


def test_the_next_run_after_a_hard_session_is_the_easy_one():
    detail = _detail()
    detail.loc[detail.index[-1], ['easy_s', 'moderate_s', 'hard_s']] = [
        300.0,
        300.0,
        2400.0,
    ]
    week = _plan(detail=detail)
    assert week.next_run.startswith('Easy run')
    assert 'hard session' in week.next_run_reason
    assert 'each' not in week.next_run  # it names one run, not the week's set


def test_the_next_run_after_an_easy_day_is_the_quality_one():
    week = _plan(training_load=_load(acwr=1.0))
    assert week.next_run.startswith('Threshold session')
    assert 'ready for' in week.next_run_reason


def test_the_next_run_says_how_long_it_has_been():
    week = _plan()
    assert 'Last run was' in week.next_run_reason and 'days ago' in week.next_run_reason


def test_the_plan_collects_the_changes_the_recent_runs_asked_for():
    # runs held in the grey zone: every one of them asks for the same change
    week = _plan(detail=_detail(easy_s=600.0, moderate_s=2400.0))
    assert week.fixes
    assert week.fixes[0].verdict == 'Stuck in the moderate middle'
    assert week.fixes[0].runs > 1
    assert '5:52–6:13/km' in week.fixes[0].advice


def test_a_well_executed_block_asks_for_no_changes():
    assert _plan().fixes == []


def test_the_plan_survives_a_bundle_with_no_training_load():
    week = _plan(training_load={})
    assert week.stance == plan.HOLD
    assert week.volume_km == 40.0
    assert week.sessions


def test_a_single_week_of_history_still_sets_a_target():
    week = _plan(detail=_detail(weeks=1))
    assert week.volume_km == 40.0
    assert week.reasons == [] or all(isinstance(r, str) for r in week.reasons)


def test_every_number_the_plan_prints_is_finite():
    week = _plan()
    for value in (week.volume_km, week.easy_km, week.quality_km):
        assert value is not None and np.isfinite(value)


# --- the week on days ----------------------------------------------------------

_E = (400.0, 440.0)
_T = (300.0, 310.0)
_MONDAY = _dt.date(2026, 12, 14)


def _habit_detail(weeks=10, days=(1, 3, 5, 6), long_day=6):
    """Runs on fixed weekdays for `weeks` weeks, the long one on `long_day`."""
    rows = []
    start = _MONDAY - _dt.timedelta(weeks=weeks)
    for w in range(weeks):
        for d in days:
            day = start + _dt.timedelta(days=7 * w + d)
            rows.append(
                {
                    'start_time_local': f'{day} 07:00:00',
                    'distance_m': 16000.0 if d == long_day else 7000.0,
                }
            )
    return pd.DataFrame(rows)


def _menu(n_easy=2, n_quality=1, volume=40.0):
    sessions = []
    if n_quality:
        sessions.append(_Session('Threshold session', 1, 'x', 'n', 'T', 6.0, _T))
    if n_quality >= 2:
        sessions.append(_Session('Interval session', 1, 'x', 'n', 'I', 6.0, _T))
    sessions.append(_Session('Long easy run', 1, 'x', 'n', 'E', 14.0, _E))
    if n_easy:
        sessions.append(_Session('Easy run', n_easy, 'x', 'n', 'E', 10.0, _E))
    return _WeekPlan(
        'hold',
        'neutral',
        'Hold this week',
        's',
        [],
        volume,
        '',
        32.0,
        8.0,
        '',
        'Easy run',
        'r',
        sessions,
        [],
    )


def _hard(days):
    return [i for i, d in enumerate(days) if d.kind in ('long', 'quality')]


def test_habit_puts_the_long_run_on_the_biggest_day():
    out = week_schedule(_menu(), _habit_detail(), _MONDAY)
    assert out.source == 'habit'
    assert len(out.days) == 7
    assert out.long_day == 'Sun'
    assert {d.weekday for d in out.days if d.kind != 'rest'} == {
        'Tue',
        'Thu',
        'Sat',
        'Sun',
    }


def test_no_two_hard_days_are_adjacent_when_the_days_allow_it():
    out = week_schedule(
        _menu(n_easy=2, n_quality=2), _habit_detail(days=(0, 1, 2, 3, 5, 6)), _MONDAY
    )
    hard = _hard(out.days)
    assert len(hard) == 3
    for a in hard:
        for b in hard:
            if a != b:
                gap = min(abs(a - b), 7 - abs(a - b))
                assert gap >= DEFAULTS.plan_min_hard_gap_days
    assert out.notes == []


def test_the_week_adds_up_to_the_menu():
    plan = _menu()
    out = week_schedule(plan, _habit_detail(), _MONDAY)
    menu_km = sum((s.km or 0) * s.count for s in plan.sessions)
    assert sum(d.km or 0 for d in out.days) == pytest.approx(menu_km)


def test_easy_distance_follows_the_habit():
    # Tuesday runs are habitually twice as long as Thursday ones
    rows = _habit_detail(days=(1, 3, 6))
    tuesdays = pd.to_datetime(rows['start_time_local']).dt.weekday == 1
    rows.loc[tuesdays, 'distance_m'] = 14000.0
    out = week_schedule(_menu(n_quality=0), rows, _MONDAY)
    by_day = {d.weekday: d for d in out.days}
    assert by_day['Tue'].kind == by_day['Thu'].kind == 'easy'
    assert by_day['Tue'].km > by_day['Thu'].km


def test_thin_history_and_no_choice_gives_no_days():
    out = week_schedule(_menu(), _habit_detail(weeks=3), _MONDAY)
    assert out.days == []


def test_chosen_days_are_the_only_days_used_and_win_over_habit():
    out = week_schedule(
        _menu(),
        _habit_detail(),
        _MONDAY,
        run_days=['Mon', 'Wed', 'Fri', 'Sat'],
        long_run_day='Sat',
    )
    assert out.source == 'chosen'
    assert out.long_day == 'Sat'
    used = {d.weekday for d in out.days if d.kind != 'rest'}
    assert used == {'Mon', 'Wed', 'Fri', 'Sat'}


def test_chosen_days_work_without_any_history():
    out = week_schedule(
        _menu(), _habit_detail(weeks=1), _MONDAY, run_days=['Tue', 'Thu', 'Sat', 'Sun']
    )
    assert len(out.days) == 7 and out.source == 'chosen'


def test_too_few_days_merges_easy_runs_and_says_so():
    plan = _menu(n_easy=2)
    out = week_schedule(plan, _habit_detail(), _MONDAY, run_days=['Tue', 'Thu', 'Sun'])
    kinds = sorted(d.kind for d in out.days if d.kind != 'rest')
    assert kinds == ['easy', 'long', 'quality']
    easy = next(d for d in out.days if d.kind == 'easy')
    assert easy.km == pytest.approx(20.0)  # nothing dropped: both easy runs
    assert any('combined' in note for note in out.notes)


def test_back_to_back_hard_days_are_stated_not_hidden():
    out = week_schedule(
        _menu(n_easy=0), _habit_detail(), _MONDAY, run_days=['Sat', 'Sun']
    )
    assert len(_hard(out.days)) == 2
    assert any('next to each other' in note for note in out.notes)


def test_no_menu_no_schedule():
    assert week_schedule(None, _habit_detail(), _MONDAY).days == []


# --- recovery -----------------------------------------------------------------


def _began(**change):
    from running_analysis import recovery
    from tests.analysis.test_recovery import _nights

    return recovery.read_recovery(_nights(**change))


def test_one_strained_signal_stops_a_week_building_and_two_ease_it():
    load = _load(acwr=0.6)

    def stance(**change):
        return plan.build_week_plan(
            _detail(), load, PROFILE, [], recovery=_began(**change)
        )

    assert stance().stance == plan.BUILD
    held = stance(hrv=40)
    assert held.stance == plan.HOLD
    assert 'heart-rate variability' in held.summary
    assert stance(hr=58, hrv=40).stance == plan.EASE
