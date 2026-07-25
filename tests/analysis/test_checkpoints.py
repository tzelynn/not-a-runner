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
    result, _ = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile())
    indices = [c.week_index for c in result if not c.is_goal_race]
    assert indices
    for earlier, later in zip(indices, indices[1:]):
        assert later - earlier == DEFAULTS.plan_checkpoint_every_weeks


def test_no_checkpoints_inside_the_taper_except_the_goal_race():
    weeks = _weeks(12)
    taper_indices = {w.index for w in weeks if w.phase_name == "taper"}
    result, _ = checkpoints.schedule_checkpoints(
        weeks, _goal(), _fitness(), _TODAY, _profile(), target_date="2026-10-17")
    for checkpoint in result:
        if checkpoint.week_index in taper_indices:
            assert checkpoint.is_goal_race


def test_prediction_is_evaluated_at_the_checkpoints_own_date():
    fitness = _fitness(slope=0.3)
    result, _ = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), fitness, _TODAY, _profile())
    first = next(c for c in result if not c.is_goal_race)
    expected = scenarios.project_to_date(
        fitness, _TODAY, first.date, first.distance_m)
    assert first.predicted_time_s == pytest.approx(expected.mid.central_time_s)
    assert first.low_time_s == pytest.approx(expected.low_time_s)
    assert first.high_time_s == pytest.approx(expected.high_time_s)


def test_later_checkpoints_are_faster_on_an_improving_trend():
    result = [c for c in checkpoints.schedule_checkpoints(
        _weeks(18), _goal(), _fitness(slope=0.3), _TODAY, _profile())[0]
        if not c.is_goal_race]
    same_distance = [c for c in result if c.distance_m == result[0].distance_m]
    paces = [c.predicted_pace_s_per_km for c in same_distance]
    assert paces == sorted(paces, reverse=True)  # sec/km falls as fitness rises


def test_predicted_hr_matches_the_pace_relation():
    result, _ = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile())
    first = next(c for c in result if not c.is_goal_race)
    projected_vdot = scenarios.project_vdot(_fitness(), _TODAY, first.date)[0]
    expected = sessions.hr_for_pace(first.predicted_pace_s_per_km,
                                    projected_vdot, _profile())
    assert first.predicted_avg_hr == pytest.approx(expected)


def test_predicted_hr_is_none_without_hr_data():
    result, _ = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile(None, None))
    assert all(c.predicted_avg_hr is None for c in result)


def test_tolerance_is_half_the_projection_band():
    result, _ = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile())
    first = result[0]
    assert first.tolerance_s == pytest.approx(
        (first.high_time_s - first.low_time_s) / 2.0)


def test_goal_race_is_appended_last_when_a_target_date_exists():
    result, _ = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile(),
        target_date="2026-10-17")
    assert result[-1].is_goal_race
    assert result[-1].date == "2026-10-17"
    assert result[-1].distance_m == 10000.0
    assert sum(c.is_goal_race for c in result) == 1


def test_goal_race_on_a_blackout_date_still_scheduled_but_warns():
    # NEW-17: the earlier blackout guard (I4/`_checkpoint_day`) only covers
    # non-goal checkpoints picked FROM a week's own days -- the goal race is
    # scheduled directly against target_date and must be checked against
    # the blackout set the same way, so the conflict is at least surfaced.
    from datetime import date as date_cls
    race_date = date_cls.fromisoformat("2026-10-17")
    blackouts = frozenset(race_date + timedelta(days=i) for i in range(-2, 3))
    result, warnings = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile(),
        target_date="2026-10-17", blackouts=blackouts)
    race = next(c for c in result if c.is_goal_race)
    assert race.date == "2026-10-17"  # still scheduled
    assert any("blackout" in w and "2026-10-17" in w for w in warnings)


def test_goal_race_off_a_blackout_date_does_not_warn():
    result, warnings = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile(),
        target_date="2026-10-17", blackouts=frozenset())
    assert any(c.is_goal_race for c in result)
    assert not any("blackout" in w for w in warnings)


def test_no_goal_race_without_a_target_date():
    result, _ = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile())
    assert not any(c.is_goal_race for c in result)


def test_returns_empty_when_fitness_is_unknown():
    unknown = CurrentFitness(None, 0.0, 0, "insufficient")
    assert checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), unknown, _TODAY, _profile()) == ([], [])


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


def test_checkpoint_prediction_reflects_the_same_blackout_reanchor_as_its_week():
    # H: a checkpoint's PREDICTED time must start from the same blackout-
    # re-anchored VDOT baseline that `week_builder` prescribes the rest of
    # that week's sessions from -- prior to the fix, the prediction assumed
    # unbroken training straight through the blackout while the week's other
    # sessions were built at the re-anchored/detrained VDOT, an inconsistency
    # worth ~28 s/km after a real blackout.
    from datetime import date as date_cls
    from running_analysis import week_builder as wb_mod

    blackout_start = week_start_for(_TODAY) + timedelta(days=7)  # inside week 2
    blackouts = frozenset(blackout_start + timedelta(days=i) for i in range(10))
    weeks = _weeks(12)
    fitness = _fitness(slope=0.0)  # isolate the re-anchor effect from the trend

    result, _ = checkpoints.schedule_checkpoints(
        weeks, _goal(), fitness, _TODAY, _profile(), blackouts=blackouts)
    non_race = [c for c in result if not c.is_goal_race]
    assert non_race

    reanchored_any = False
    for checkpoint in non_race:
        week_start = next(w.start_date for w in weeks if w.index == checkpoint.week_index)
        reanchored_vdot, note = wb_mod.vdot_for_week(
            date_cls.fromisoformat(week_start), fitness.vdot, blackouts)
        if note is not None:
            reanchored_any = True
        expected_fitness = checkpoints.reanchor_fitness_for_date(
            fitness, checkpoint.date, blackouts)
        expected = scenarios.project_to_date(
            expected_fitness, _TODAY, checkpoint.date, checkpoint.distance_m)
        assert checkpoint.predicted_time_s == pytest.approx(expected.mid.central_time_s)
        if note is not None:
            # and confirm the fix actually matters here: the UN-re-anchored
            # (pre-fix) prediction would have disagreed.
            naive = scenarios.project_to_date(
                fitness, _TODAY, checkpoint.date, checkpoint.distance_m)
            assert checkpoint.predicted_time_s != pytest.approx(naive.mid.central_time_s)
    assert reanchored_any  # sanity: the blackout really did re-anchor a week here


def test_no_checkpoint_scheduled_in_a_fully_blacked_out_week():
    # I4: a week with no training days (e.g. fully blacked out) must not get
    # a checkpoint via the week.start_date fallback -- that date sits inside
    # the very blackout that emptied the week.
    weeks = _weeks_with_blackout(12, 3, frozenset(
        week_start_for(_TODAY) + timedelta(days=14 + i) for i in range(7)))
    blacked_week = next(w for w in weeks if w.index == 3)
    assert blacked_week.volume_m == 0.0  # sanity: the week really is empty
    result, _ = checkpoints.schedule_checkpoints(
        weeks, _goal(), _fitness(), _TODAY, _profile())
    assert not any(c.week_index == 3 for c in result)


def test_no_checkpoint_lands_on_a_blackout_date():
    blackout_dates = frozenset(
        week_start_for(_TODAY) + timedelta(days=14 + i) for i in range(7))
    weeks = _weeks_with_blackout(12, 3, blackout_dates)
    result, _ = checkpoints.schedule_checkpoints(
        weeks, _goal(), _fitness(), _TODAY, _profile())
    from datetime import date as date_cls
    assert not any(date_cls.fromisoformat(c.date) in blackout_dates for c in result)


def test_goal_race_not_scheduled_for_a_past_target_date():
    # I3: a past target_date must be treated as absent for the goal race,
    # not scheduled literally months in the past.
    result, _ = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile(),
        target_date="2026-01-01")
    assert not any(c.is_goal_race for c in result)


def test_goal_race_not_scheduled_for_todays_date():
    # weeks<=0 is the same "treat as absent" boundary feasibility.horizon_weeks
    # uses; today itself should not produce a goal-race checkpoint either.
    result, _ = checkpoints.schedule_checkpoints(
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
    result, _ = checkpoints.schedule_checkpoints(weeks, goal, _fitness(), _TODAY, _profile())
    distances = [c.distance_m for c in result]
    assert distances == sorted(distances)
    # the dip must be clamped up to the prior checkpoint's distance, not
    # silently reported as a real (and misleading) decrease
    assert distances[1] == pytest.approx(distances[0])


def test_speed_target_checkpoint_distance_is_never_decreasing():
    # G: M16's non-decreasing clamp originally only covered endurance_target
    # -- every OTHER goal kind's checkpoint distance could still oscillate
    # across a scheduled down-week (e.g. 21.1K, 10K, 21.1K, 10K, ...) purely
    # because that particular week's long run happened to be shorter, even
    # though the runner's fitness never regressed.
    weeks = [
        _fake_week(3, long_run_m=25000.0, volume_m=60000.0),
        _fake_week(6, long_run_m=12000.0, volume_m=40000.0),   # a down-week dip
        _fake_week(9, long_run_m=25000.0, volume_m=60000.0),
    ]
    goal = _goal(distance_m=42195.0)
    result, _ = checkpoints.schedule_checkpoints(weeks, goal, _fitness(), _TODAY, _profile())
    distances = [c.distance_m for c in result]
    assert distances == sorted(distances)
    # the down-week's dip must be clamped up to the prior checkpoint's
    # distance, not reported as a real (and misleading) decrease
    assert distances[1] == pytest.approx(distances[0])


def test_checkpoint_falls_back_to_a_supportable_distance_instead_of_the_weeks_volume():
    # NEW-7: the safety guard is against the week's LONG RUN (what the
    # runner has actually built up to), not the week's entire planned
    # volume, which is spread across several easy days -- a max-effort time
    # trial at 2-3x the longest run actually run is an injury mechanism.
    # Every week here is built at a 40 km volume with a ~12 km long run
    # (_weeks()'s fixed volume_m), and a 200 km goal forces a 42.195 km
    # checkpoint candidate, far beyond that long run.
    #
    # NEW-8: rather than silently dropping every candidate week (which can
    # delete EVERY non-goal checkpoint from a plan with no warning), the
    # ideal distance falls back to the largest configured checkpoint
    # distance the week's long run CAN support.
    weeks = _weeks(12)
    goal = _goal(distance_m=200000.0)
    result, warnings = checkpoints.schedule_checkpoints(
        weeks, goal, _fitness(), _TODAY, _profile())
    non_race = [c for c in result if not c.is_goal_race]
    assert non_race, "checkpoints must fall back, not disappear entirely"
    for checkpoint in non_race:
        week = next(w for w in weeks if w.index == checkpoint.week_index)
        long_run_m = max(
            (d.session.distance_m for d in week.days
             if d.session is not None and d.session.kind == "long"), default=0.0)
        assert checkpoint.distance_m <= long_run_m + 1e-6
        # and it must still be strictly less than the week's whole volume
        assert checkpoint.distance_m <= week.volume_m


def test_checkpoint_warns_and_is_skipped_when_no_distance_fits_the_long_run():
    # NEW-8: when even the smallest configured checkpoint distance can't fit
    # the week's long run, the checkpoint is skipped -- but honestly, with a
    # warning, rather than silently vanishing.
    weeks = [_fake_week(3, long_run_m=1000.0, volume_m=5000.0)]
    goal = _goal(distance_m=200000.0)
    result, warnings = checkpoints.schedule_checkpoints(
        weeks, goal, _fitness(), _TODAY, _profile())
    assert result == []
    assert any("no configured checkpoint distance fits" in w for w in warnings)
