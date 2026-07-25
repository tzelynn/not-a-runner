import pytest

from datetime import timedelta

from running_analysis import checkpoints, goals, scenarios, sessions
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS
from running_analysis.periodization import Phase, build_phases
from running_analysis.plan_spec import Constraints
from running_analysis.race_fitness import CurrentFitness
from running_analysis.week_builder import PlannedDay, Week, build_week, week_start_for

_TODAY = "2026-07-27"   # a Monday
_VDOT = 45.0


def _profile(hr_max=190.0, hr_rest=50.0):
    return AthleteProfile(hr_max=hr_max, hr_rest=hr_rest, vdot=None,
                          hr_zones={}, pace_zones={})


def _fitness(vdot=_VDOT, slope=0.2):
    return CurrentFitness(vdot=vdot, slope_per_week=slope, n_efforts=6,
                          confidence="moderate")


def _weeks(count=12):
    phases, _ = build_phases(count)
    emphasis = {"easy": 0.40, "long": 0.20, "threshold": 0.20,
                "intervals": 0.15, "reps": 0.03, "marathon_pace": 0.02}
    constraints = Constraints(days_per_week=4,
                              preferred_days=("Tue", "Thu", "Sat", "Sun"),
                              minutes_available={"Tue": 60.0, "Thu": 60.0,
                                                 "Sat": 150.0, "Sun": 90.0})
    out, start = [], week_start_for(_TODAY)
    index = 1
    for phase in phases:
        for _ in range(phase.weeks):
            out.append(build_week(index, phase, 40000.0, emphasis, constraints,
                                  _VDOT, _profile(), start, frozenset()))
            start = start + timedelta(days=7)
            index += 1
    return out


def _goal(distance_m=10000.0):
    return goals.GoalTarget("speed_target", 50.0, None, distance_m, "race time", "10K")


def test_checkpoint_distance_is_a_sub_distance_of_the_goal():
    assert checkpoints.checkpoint_distance_for(42195.0) == 21097.5
    assert checkpoints.checkpoint_distance_for(21097.5) == 10000.0
    assert checkpoints.checkpoint_distance_for(10000.0) == 5000.0


def test_short_goals_fall_back_to_the_minimum_checkpoint_distance():
    # a 5K goal has no standard distance at or below 2.5 km
    assert checkpoints.checkpoint_distance_for(5000.0) == DEFAULTS.plan_min_checkpoint_m


def test_endurance_goals_use_the_weeks_long_run():
    got = checkpoints.checkpoint_distance_for(30000.0, week_long_run_m=14000.0,
                                              kind="endurance_target")
    assert got == 14000.0


def test_checkpoints_are_spaced_at_the_configured_cadence():
    result = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile())
    indices = [c.week_index for c in result if not c.is_goal_race]
    assert indices
    for earlier, later in zip(indices, indices[1:]):
        assert later - earlier == DEFAULTS.plan_checkpoint_every_weeks


def test_no_checkpoints_inside_the_taper_except_the_goal_race():
    weeks = _weeks(12)
    taper_indices = {w.index for w in weeks if w.phase_name == "taper"}
    result = checkpoints.schedule_checkpoints(
        weeks, _goal(), _fitness(), _TODAY, _profile(), target_date="2026-10-17")
    for checkpoint in result:
        if checkpoint.week_index in taper_indices:
            assert checkpoint.is_goal_race


def test_prediction_is_evaluated_at_the_checkpoints_own_date():
    fitness = _fitness(slope=0.3)
    result = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), fitness, _TODAY, _profile())
    first = next(c for c in result if not c.is_goal_race)
    expected = scenarios.project_to_date(
        fitness, _TODAY, first.date, first.distance_m)
    assert first.predicted_time_s == pytest.approx(expected.mid.central_time_s)
    assert first.low_time_s == pytest.approx(expected.low_time_s)
    assert first.high_time_s == pytest.approx(expected.high_time_s)


def test_later_checkpoints_are_faster_on_an_improving_trend():
    result = [c for c in checkpoints.schedule_checkpoints(
        _weeks(18), _goal(), _fitness(slope=0.3), _TODAY, _profile())
        if not c.is_goal_race]
    same_distance = [c for c in result if c.distance_m == result[0].distance_m]
    paces = [c.predicted_pace_s_per_km for c in same_distance]
    assert paces == sorted(paces, reverse=True)  # sec/km falls as fitness rises


def test_predicted_hr_matches_the_pace_relation():
    result = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile())
    first = next(c for c in result if not c.is_goal_race)
    projected_vdot = scenarios.project_vdot(_fitness(), _TODAY, first.date)[0]
    expected = sessions.hr_for_pace(first.predicted_pace_s_per_km,
                                    projected_vdot, _profile())
    assert first.predicted_avg_hr == pytest.approx(expected)


def test_predicted_hr_is_none_without_hr_data():
    result = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile(None, None))
    assert all(c.predicted_avg_hr is None for c in result)


def test_tolerance_is_half_the_projection_band():
    result = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile())
    first = result[0]
    assert first.tolerance_s == pytest.approx(
        (first.high_time_s - first.low_time_s) / 2.0)


def test_goal_race_is_appended_last_when_a_target_date_exists():
    result = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile(),
        target_date="2026-10-17")
    assert result[-1].is_goal_race
    assert result[-1].date == "2026-10-17"
    assert result[-1].distance_m == 10000.0
    assert sum(c.is_goal_race for c in result) == 1


def test_no_goal_race_without_a_target_date():
    result = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile())
    assert not any(c.is_goal_race for c in result)


def test_returns_empty_when_fitness_is_unknown():
    unknown = CurrentFitness(None, 0.0, 0, "insufficient")
    assert checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), unknown, _TODAY, _profile()) == []


def _weeks_with_blackout(count, blackout_week_index, blackouts):
    """Like _weeks(), but week `blackout_week_index` (1-based) is built with
    the given blackout dates so it comes out fully empty (no training days)."""
    phases, _ = build_phases(count)
    emphasis = {"easy": 0.40, "long": 0.20, "threshold": 0.20,
                "intervals": 0.15, "reps": 0.03, "marathon_pace": 0.02}
    constraints = Constraints(days_per_week=4,
                              preferred_days=("Tue", "Thu", "Sat", "Sun"),
                              minutes_available={"Tue": 60.0, "Thu": 60.0,
                                                 "Sat": 150.0, "Sun": 90.0})
    out, start = [], week_start_for(_TODAY)
    index = 1
    for phase in phases:
        for _ in range(phase.weeks):
            wk_blackouts = blackouts if index == blackout_week_index else frozenset()
            out.append(build_week(index, phase, 40000.0, emphasis, constraints,
                                  _VDOT, _profile(), start, wk_blackouts))
            start = start + timedelta(days=7)
            index += 1
    return out


def test_no_checkpoint_scheduled_in_a_fully_blacked_out_week():
    # I4: a week with no training days (e.g. fully blacked out) must not get
    # a checkpoint via the week.start_date fallback -- that date sits inside
    # the very blackout that emptied the week.
    weeks = _weeks_with_blackout(12, 3, frozenset(
        week_start_for(_TODAY) + timedelta(days=14 + i) for i in range(7)))
    blacked_week = next(w for w in weeks if w.index == 3)
    assert blacked_week.volume_m == 0.0  # sanity: the week really is empty
    result = checkpoints.schedule_checkpoints(
        weeks, _goal(), _fitness(), _TODAY, _profile())
    assert not any(c.week_index == 3 for c in result)


def test_no_checkpoint_lands_on_a_blackout_date():
    blackout_dates = frozenset(
        week_start_for(_TODAY) + timedelta(days=14 + i) for i in range(7))
    weeks = _weeks_with_blackout(12, 3, blackout_dates)
    result = checkpoints.schedule_checkpoints(
        weeks, _goal(), _fitness(), _TODAY, _profile())
    from datetime import date as date_cls
    assert not any(date_cls.fromisoformat(c.date) in blackout_dates for c in result)


def test_goal_race_not_scheduled_for_a_past_target_date():
    # I3: a past target_date must be treated as absent for the goal race,
    # not scheduled literally months in the past.
    result = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile(),
        target_date="2026-01-01")
    assert not any(c.is_goal_race for c in result)


def test_goal_race_not_scheduled_for_todays_date():
    # weeks<=0 is the same "treat as absent" boundary feasibility.horizon_weeks
    # uses; today itself should not produce a goal-race checkpoint either.
    result = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile(),
        target_date=_TODAY)
    assert not any(c.is_goal_race for c in result)


def _fake_week(index, long_run_m, volume_m, phase_name="build"):
    """A minimal Week with a single 'long' session, for controlling exactly
    what checkpoints.py sees as that week's long-run distance -- real
    build_week output is too coupled to the ramp/phase math to force a
    specific down-week dip deterministically."""
    long_session = sessions.build_session(
        "long", long_run_m, _VDOT, _profile())
    day = PlannedDay(date="2026-08-01", weekday="Sat", session=long_session,
                     is_blackout=False)
    return Week(index=index, phase_name=phase_name, start_date="2026-07-27",
               days=(day,), volume_m=volume_m, quality_count=0, warnings=())


def test_endurance_checkpoint_distance_is_never_decreasing():
    # M16: the checkpoint distance follows that week's long run, which dips
    # on scheduled down-weeks -- the SERIES of checkpoints must still be
    # non-decreasing so consecutive checkpoints are comparable progress.
    weeks = [
        _fake_week(3, long_run_m=8000.0, volume_m=30000.0),
        _fake_week(6, long_run_m=6000.0, volume_m=25000.0),   # a down-week dip
        _fake_week(9, long_run_m=9000.0, volume_m=32000.0),
    ]
    goal = goals.GoalTarget("endurance_target", None, 15000.0, 12000.0,
                           "long-run distance", "12 km")
    result = checkpoints.schedule_checkpoints(weeks, goal, _fitness(), _TODAY, _profile())
    distances = [c.distance_m for c in result]
    assert distances == sorted(distances)
    # the dip must be clamped up to the prior checkpoint's distance, not
    # silently reported as a real (and misleading) decrease
    assert distances[1] == pytest.approx(distances[0])


def test_checkpoint_skipped_when_it_would_exceed_the_weeks_volume():
    # I5 guard: a checkpoint distance longer than the week's entire planned
    # volume is not a meaningful time trial for that week. Every week here
    # is built at a 40 km volume (_weeks()'s fixed volume_m), and a 200 km
    # goal forces a 42.195 km checkpoint candidate -- every candidate week
    # must be skipped rather than scheduling a TT the week can't support.
    weeks = _weeks(12)
    goal = _goal(distance_m=200000.0)
    result = checkpoints.schedule_checkpoints(
        weeks, goal, _fitness(), _TODAY, _profile())
    non_race = [c for c in result if not c.is_goal_race]
    assert non_race == []
    for checkpoint in result:
        if checkpoint.is_goal_race:
            continue
        week = next(w for w in weeks if w.index == checkpoint.week_index)
        assert checkpoint.distance_m <= week.volume_m
