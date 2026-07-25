import pytest

from running_analysis import feasibility, goals, scenarios
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS
from running_analysis.plan_spec import Goal
from running_analysis.race_fitness import CurrentFitness

_TODAY = "2026-07-25"


def _fitness(vdot=45.0, slope=0.2):
    return CurrentFitness(vdot=vdot, slope_per_week=slope, n_efforts=6,
                          confidence="moderate")


def _profile():
    return AthleteProfile(hr_max=190.0, hr_rest=50.0, vdot=None,
                          hr_zones={}, pace_zones={})


def _vdot_target(required):
    return goals.GoalTarget("higher_vo2max", required, None, None, "VDOT", "test")


def test_horizon_weeks_uses_default_when_no_date_or_past_date():
    assert feasibility.horizon_weeks(_TODAY, None) == float(DEFAULTS.plan_default_weeks)
    assert feasibility.horizon_weeks(_TODAY, "2026-01-01") == float(DEFAULTS.plan_default_weeks)
    assert feasibility.horizon_weeks(_TODAY, "2026-08-22") == pytest.approx(4.0)


def test_verdict_ladder_walks_from_comfortable_to_out_of_reach():
    fit = _fitness(vdot=45.0, slope=0.2)
    mid, low, high = scenarios.project_vdot(fit, _TODAY, "2026-10-17")
    verdicts = [
        feasibility.assess(_vdot_target(r), fit, _TODAY, "2026-10-17", 30000.0).verdict
        for r in (low - 1.0, (low + mid) / 2, (mid + high) / 2, high + 1.0)
    ]
    assert verdicts == ["comfortable", "realistic", "ambitious", "out_of_reach"]


def test_boundaries_are_inclusive_of_the_easier_verdict():
    fit = _fitness()
    mid, low, high = scenarios.project_vdot(fit, _TODAY, "2026-10-17")
    assert feasibility.assess(_vdot_target(low), fit, _TODAY, "2026-10-17", 30000.0).verdict == "comfortable"
    assert feasibility.assess(_vdot_target(mid), fit, _TODAY, "2026-10-17", 30000.0).verdict == "realistic"
    assert feasibility.assess(_vdot_target(high), fit, _TODAY, "2026-10-17", 30000.0).verdict == "ambitious"


def test_not_applicable_when_the_goal_has_no_numeric_target():
    bare = goals.required_fitness(Goal("lower_hr", {}), 45.0, _profile())
    result = feasibility.assess(bare, _fitness(), _TODAY, "2026-10-17", 30000.0)
    assert result.verdict == "not_applicable"
    assert result.notes


def test_not_applicable_when_fitness_is_unknown():
    unknown = CurrentFitness(vdot=None, slope_per_week=0.0, n_efforts=0,
                             confidence="insufficient")
    result = feasibility.assess(_vdot_target(50.0), unknown, _TODAY, "2026-10-17", 30000.0)
    assert result.verdict == "not_applicable"


def test_earliest_date_is_monotonic_in_the_required_gap():
    fit = _fitness(vdot=45.0, slope=0.4)
    near = feasibility.assess(_vdot_target(46.0), fit, _TODAY, "2026-08-01", 30000.0)
    far = feasibility.assess(_vdot_target(50.0), fit, _TODAY, "2026-08-01", 30000.0)
    assert near.earliest_date < far.earliest_date


def test_earliest_date_is_none_on_a_flat_or_declining_trend():
    flat = feasibility.assess(_vdot_target(50.0), _fitness(slope=0.0), _TODAY, "2026-08-01", 30000.0)
    assert flat.earliest_date is None
    assert any("flat or declining" in n for n in flat.notes)


def test_earliest_date_is_none_not_an_overflow_on_a_near_zero_positive_slope():
    # E: a slope this close to zero (e.g. a plateaued effort series producing
    # slope_per_week=1e-15) must be treated the same as slope <= 0 -- left
    # unguarded, `gap / slope` produces a horizon of years-to-millennia and
    # `_date_after_weeks` raises OverflowError building the timedelta, which
    # the deliberate broad except in cli.run_plan's goal loop then catches by
    # dropping the ENTIRE goal (and, pre-fix, the whole Goals section with
    # it -- see test_cli.py's `test_plan_flat_slope_goal_does_not_drop_the_
    # goals_section`).
    tiny = feasibility.assess(
        _vdot_target(55.0), _fitness(vdot=45.0, slope=1e-15), _TODAY,
        "2026-12-05", 30000.0)
    assert tiny.earliest_date is None
    assert any("flat or declining" in n for n in tiny.notes)


def test_earliest_date_is_none_on_a_slope_just_below_the_flat_epsilon():
    just_below = DEFAULTS.plan_flat_slope_epsilon * 0.5
    result = feasibility.assess(
        _vdot_target(55.0), _fitness(vdot=45.0, slope=just_below), _TODAY,
        "2026-12-05", 30000.0)
    assert result.earliest_date is None


def test_earliest_date_is_computed_for_a_slope_meaningfully_above_the_epsilon():
    # sanity: the epsilon only swallows near-zero slopes, not ordinary ones
    result = feasibility.assess(
        _vdot_target(55.0), _fitness(vdot=45.0, slope=0.3), _TODAY,
        "2026-12-05", 30000.0)
    assert result.earliest_date is not None


def test_already_met_goal_reports_today():
    met = feasibility.assess(_vdot_target(40.0), _fitness(vdot=45.0), _TODAY, "2026-10-17", 30000.0)
    assert met.earliest_date == _TODAY
    assert met.verdict == "comfortable"


def test_volume_goal_verdict_scales_with_the_horizon():
    # 21.1 km long run -> 70.3 km peak week, from 45 km now: needs ~8 ramp
    # weeks. NEW-2: the base here is 45 km (not the round 40 km originally
    # used) specifically so 70.3 km stays UNDER the 1.6x safety cap
    # (72 km) -- this test isolates verdict-scales-with-horizon from the
    # separate cap-floor behavior (which has its own dedicated test below).
    target = goals.required_fitness(
        Goal("endurance_target", {"distance_m": 21097.5}), 45.0, _profile())
    tight = feasibility.assess(target, _fitness(), _TODAY, "2026-08-22", 45000.0)
    roomy = feasibility.assess(target, _fitness(), _TODAY, "2027-07-25", 45000.0)
    assert tight.verdict == "out_of_reach"
    assert roomy.verdict == "comfortable"


# --- NEW-2: volume verdict must be scored against the ACHIEVABLE (capped) peak ---

def test_volume_requirement_above_the_cap_can_never_read_comfortable():
    # A marathon-length speed_target derives a peak week far beyond what the
    # plan_peak_volume_cap_mult ceiling permits; even with a generous horizon
    # that would make an uncapped ramp look "comfortable", the plan will
    # never actually build past the cap, so this dimension must never read
    # comfortable.
    target = goals.GoalTarget("endurance_target", None, 106666.67, 32000.0,
                              "long-run distance", "32 km")
    current = 49500.0  # cap = 49500 * 1.6 = 79200, well below the 106.7 km ask
    result = feasibility.assess(target, _fitness(), _TODAY, "2029-07-25", current)
    assert result.verdict != "comfortable"
    assert result.verdict in ("ambitious", "out_of_reach")
    assert any("safe ceiling" in n for n in result.notes)


def test_volume_goal_out_of_reach_without_a_base():
    target = goals.GoalTarget("endurance_target", None, 70000.0, 21097.5,
                              "long-run distance", "21.1 km")
    result = feasibility.assess(target, _fitness(), _TODAY, "2027-07-25", 0.0)
    assert result.verdict == "out_of_reach"
    assert any("establish a base" in n for n in result.notes)


def test_volume_goal_already_within_current_volume_is_comfortable():
    target = goals.GoalTarget("endurance_target", None, 30000.0, 9000.0,
                              "long-run distance", "9 km")
    result = feasibility.assess(target, _fitness(), _TODAY, "2026-10-17", 40000.0)
    assert result.verdict == "comfortable"
    assert result.earliest_date == _TODAY


# --- C1: a speed_target must be scored on BOTH fitness and volume ---

def _weeks_from_today(weeks):
    from datetime import date, timedelta
    return str(date.fromisoformat(_TODAY) + timedelta(days=int(weeks * 7)))


def test_speed_target_reports_out_of_reach_when_volume_cannot_build_in_time():
    # A 45:00 10K over 16 weeks from a 4.5 km/week base: VDOT alone is very
    # comfortable (45:00 for 10K is a modest ~35 VDOT), but the plan cannot
    # build to the ~33 km peak week the distance requires -> the combined
    # verdict must be the volume dimension's out_of_reach, never comfortable.
    goal = Goal("speed_target", {"distance_m": 10000.0, "target_time_s": 2700.0})
    target = goals.required_fitness(goal, 45.0, _profile())
    assert target.required_peak_weekly_m == pytest.approx(33333.33, abs=1.0)
    result = feasibility.assess(target, _fitness(vdot=45.0, slope=0.2), _TODAY,
                               _weeks_from_today(16), 4500.0)
    assert result.verdict == "out_of_reach"
    assert result.volume_verdict == "out_of_reach"
    assert any("ramps as far as is safe" in n for n in result.notes)


def test_speed_target_dual_assessment_reports_both_dimensions():
    goal = Goal("speed_target", {"distance_m": 10000.0, "target_time_s": 2700.0})
    target = goals.required_fitness(goal, 45.0, _profile())
    result = feasibility.assess(target, _fitness(vdot=45.0, slope=0.2), _TODAY,
                               _weeks_from_today(52), 40000.0)
    # Plenty of horizon and volume headroom -> both dimensions comfortable.
    assert result.required == pytest.approx(target.required_vdot)
    assert result.required_volume_m == pytest.approx(target.required_peak_weekly_m)
    assert result.volume_verdict is not None


def test_speed_target_verdict_is_the_worse_of_the_two_dimensions():
    goal = Goal("speed_target", {"distance_m": 10000.0, "target_time_s": 2700.0})
    target = goals.required_fitness(goal, 45.0, _profile())
    # Fitness is already miles ahead (VDOT 80 far exceeds what's required),
    # but volume still cannot build from a near-zero base in 16 weeks.
    fit = CurrentFitness(vdot=80.0, slope_per_week=0.0, n_efforts=6, confidence="moderate")
    result = feasibility.assess(target, fit, _TODAY, _weeks_from_today(16), 1000.0)
    assert result.verdict == "out_of_reach"


def test_out_of_reach_dual_goal_never_reports_earliest_as_today():
    # NEW-3: a flat/declining VDOT trend makes the fitness dimension's
    # earliest_date None (not reached on this trajectory). The volume
    # dimension, with plenty of current base, reports earliest_date=today
    # (already comfortable). The old `max(dates)` (dropping Nones first)
    # collapsed this to `today` -- the combined goal reads out_of_reach yet
    # claims it's already been reached, which is incoherent.
    goal = Goal("speed_target", {"distance_m": 10000.0, "target_time_s": 2100.0})  # 35:00 10K
    target = goals.required_fitness(goal, 30.0, _profile())
    flat = CurrentFitness(vdot=30.0, slope_per_week=0.0, n_efforts=6, confidence="moderate")
    result = feasibility.assess(target, flat, _TODAY, "2026-10-17", 60000.0)
    assert result.verdict == "out_of_reach"
    assert result.earliest_date is None


def test_speed_target_without_current_fitness_still_scores_volume():
    goal = Goal("speed_target", {"distance_m": 10000.0, "target_time_s": 2700.0})
    target = goals.required_fitness(goal, 45.0, _profile())
    unknown = CurrentFitness(vdot=None, slope_per_week=0.0, n_efforts=0,
                             confidence="insufficient")
    result = feasibility.assess(target, unknown, _TODAY, _weeks_from_today(16), 4500.0)
    assert result.verdict == "out_of_reach"  # volume dimension still binds
    assert result.required is None
    assert result.required_volume_m == pytest.approx(target.required_peak_weekly_m)
