import pytest

from running_analysis import goals, race_models, zones
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS, SESSION_CATEGORIES
from running_analysis.plan_spec import Goal


def _profile(hr_max=190.0, hr_rest=50.0):
    return AthleteProfile(hr_max=hr_max, hr_rest=hr_rest, vdot=None,
                          hr_zones={}, pace_zones={})


def test_vdot_for_time_round_trips_vdot_race_time():
    target = race_models.vdot_race_time(48.0, 10000.0)
    assert goals.vdot_for_time(10000.0, target) == pytest.approx(48.0, abs=1e-3)


def test_vdot_for_time_clamps_outside_the_search_range():
    # absurdly slow -> the low bound; absurdly fast -> the high bound
    assert goals.vdot_for_time(5000.0, 20 * 3600.0) == DEFAULTS.goal_vdot_search_lo
    assert goals.vdot_for_time(5000.0, 60.0) == DEFAULTS.goal_vdot_search_hi


def test_speed_target_pair_normalizes_every_input_form():
    assert goals.speed_target_pair(
        {"distance_m": 5000.0, "target_time_s": 1200.0}) == (5000.0, 1200.0)
    dist, time_s = goals.speed_target_pair({"distance_m": 5000.0, "avg_speed_mps": 4.0})
    assert (dist, time_s) == (5000.0, 1250.0)
    dist, time_s = goals.speed_target_pair({"duration_s": 1250.0, "avg_speed_mps": 4.0})
    assert (dist, time_s) == (5000.0, 1250.0)


def test_vdot_for_submax_hr_matches_the_hrr_vo2r_relation():
    prof = _profile(hr_max=190.0, hr_rest=50.0)
    pace = 330.0
    got = goals.vdot_for_submax_hr(150.0, pace, prof)
    pct = (150.0 - 50.0) / (190.0 - 50.0)
    expected = 3.5 + (zones.vo2_at_velocity(60000.0 / pace) - 3.5) / pct
    assert got == pytest.approx(expected)


def test_lower_target_hr_demands_more_fitness():
    prof = _profile()
    easier = goals.vdot_for_submax_hr(160.0, 330.0, prof)
    harder = goals.vdot_for_submax_hr(145.0, 330.0, prof)
    assert harder > easier


def test_vdot_for_submax_hr_none_without_hr_profile():
    assert goals.vdot_for_submax_hr(150.0, 330.0, _profile(None, None)) is None


def test_required_fitness_speed_target():
    goal = Goal("speed_target", {"distance_m": 10000.0, "target_time_s": 2700.0})
    target = goals.required_fitness(goal, 45.0, _profile())
    assert target.distance_m == 10000.0
    assert target.required_vdot == pytest.approx(
        goals.vdot_for_time(10000.0, 2700.0))
    # C1: a speed_target's distance must also constrain volume -- required
    # long run is min(distance, marathon-plan long run), peak weekly derived
    # from the 30% long-run fraction. 10 km < the 32 km cap, so long run = 10 km.
    assert target.required_peak_weekly_m == pytest.approx(
        10000.0 / DEFAULTS.plan_long_run_max_frac)


def test_required_fitness_speed_target_caps_the_long_run_at_the_marathon_standard():
    # A marathon speed_target's required long run is capped at the standard
    # marathon-plan longest run (32 km), not the full 42.195 km distance.
    goal = Goal("speed_target", {"distance_m": 42195.0, "target_time_s": 14400.0})
    target = goals.required_fitness(goal, 45.0, _profile())
    assert target.required_peak_weekly_m == pytest.approx(
        DEFAULTS.plan_marathon_long_run_m / DEFAULTS.plan_long_run_max_frac)


def test_required_fitness_higher_vo2max_uses_gain_then_default():
    prof = _profile()
    explicit = goals.required_fitness(Goal("higher_vo2max", {"gain": 3.0}), 45.0, prof)
    assert explicit.required_vdot == pytest.approx(48.0)
    default = goals.required_fitness(Goal("higher_vo2max", {}), 45.0, prof)
    assert default.required_vdot == pytest.approx(45.0 + DEFAULTS.goal_vo2max_default_gain)
    absolute = goals.required_fitness(Goal("higher_vo2max", {"target_vdot": 52.0}), 45.0, prof)
    assert absolute.required_vdot == pytest.approx(52.0)


def test_bare_lower_hr_has_no_numeric_target():
    target = goals.required_fitness(Goal("lower_hr", {}), 45.0, _profile())
    assert target.required_vdot is None
    assert target.metric_name


def test_lower_hr_degrades_with_a_note_when_hr_is_missing():
    goal = Goal("lower_hr", {"avg_hr": 150.0, "at_pace_s_per_km": 330.0})
    target = goals.required_fitness(goal, 45.0, _profile(None, None))
    assert target.required_vdot is None
    assert any("HRmax" in n for n in target.notes)


def test_endurance_target_becomes_a_peak_volume_requirement():
    goal = Goal("endurance_target", {"distance_m": 21097.5})
    target = goals.required_fitness(goal, 45.0, _profile())
    assert target.required_vdot is None
    assert target.required_peak_weekly_m == pytest.approx(
        21097.5 / DEFAULTS.plan_long_run_max_frac)


def test_endurance_target_converts_a_duration_at_easy_pace():
    goal = Goal("endurance_target", {"duration_s": 7200.0})
    target = goals.required_fitness(goal, 45.0, _profile())
    expected_long = 7200.0 / goals.easy_pace_s_per_km(45.0) * 1000.0
    assert target.distance_m == pytest.approx(expected_long)


def test_easy_pace_falls_back_when_vdot_unknown():
    assert goals.easy_pace_s_per_km(None) == DEFAULTS.plan_fallback_easy_pace_s_per_km


def test_emphasis_profiles_sum_to_one_and_split_speed_by_distance():
    short = goals.emphasis(Goal("speed_target", {"distance_m": 5000.0, "target_time_s": 1200.0}))
    long = goals.emphasis(Goal("speed_target", {"distance_m": 42195.0, "target_time_s": 14400.0}))
    assert sum(short.values()) == pytest.approx(1.0)
    assert short["reps"] > long["reps"]           # short races need speed work
    assert long["marathon_pace"] > short["marathon_pace"]


def test_blend_of_one_goal_is_that_goal():
    goal = Goal("higher_vo2max", {})
    blended, warnings = goals.blend_emphasis([goal])
    assert blended == goals.emphasis(goal)
    assert warnings == []


def test_blend_weights_the_primary_more_and_renormalizes():
    primary, secondary = Goal("higher_vo2max", {}), Goal("endurance_target", {"distance_m": 30000.0})
    blended, _ = goals.blend_emphasis([primary, secondary])
    assert sum(blended.values()) == pytest.approx(1.0)
    assert set(blended) == set(SESSION_CATEGORIES)
    # intervals come from the primary; it must dominate the secondary's pull
    assert blended["intervals"] > goals.emphasis(secondary)["intervals"]
    reversed_blend, _ = goals.blend_emphasis([secondary, primary])
    assert blended["intervals"] > reversed_blend["intervals"]


def test_conflict_warning_fires_on_opposed_goals_only():
    opposed = [Goal("higher_vo2max", {}), Goal("endurance_target", {"distance_m": 30000.0})]
    _, warnings = goals.blend_emphasis(opposed)
    assert any("different directions" in w for w in warnings)

    compatible = [Goal("endurance_target", {"distance_m": 30000.0}),
                  Goal("speed_target", {"distance_m": 42195.0, "target_time_s": 14400.0})]
    _, warnings = goals.blend_emphasis(compatible)
    assert not any("different directions" in w for w in warnings)


def test_short_speed_plus_long_endurance_is_called_out():
    _, warnings = goals.blend_emphasis([
        Goal("speed_target", {"distance_m": 5000.0, "target_time_s": 1200.0}),
        Goal("endurance_target", {"distance_m": 30000.0}),
    ])
    assert any("competing adaptations" in w for w in warnings)
