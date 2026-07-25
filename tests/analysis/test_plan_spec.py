import json
from datetime import date

import pytest

from running_analysis import plan_spec
from running_analysis.plan_spec import PlanSpecError

_VALID = {
    "target_date": "2026-10-04",
    "goals": [
        {"kind": "speed_target", "distance_m": 21097.5, "target_time_s": 6300},
        {"kind": "lower_hr", "avg_hr": 150, "at_pace_s_per_km": 330},
    ],
    "constraints": {
        "days_per_week": 4,
        "preferred_days": ["Tue", "Thu", "Sat", "Sun"],
        "minutes_available": {"Tue": 60, "Thu": 60, "Sat": 120, "Sun": 90},
        "blackouts": [{"from": "2026-08-10", "to": "2026-08-12", "reason": "travel"}],
    },
}


def test_parses_a_valid_spec_and_keeps_goal_order():
    spec = plan_spec.parse_spec(_VALID)
    assert spec.target_date == "2026-10-04"
    assert [g.kind for g in spec.goals] == ["speed_target", "lower_hr"]  # first is primary
    assert spec.goals[0].params["distance_m"] == 21097.5
    assert spec.constraints.preferred_days == ("Tue", "Thu", "Sat", "Sun")
    assert spec.constraints.minutes_available["Sat"] == 120.0


def test_ignores_underscore_prefixed_keys():
    raw = dict(_VALID, _help=["docs", "for", "humans"])
    assert plan_spec.parse_spec(raw).target_date == "2026-10-04"


def test_rejects_unknown_top_level_key():
    raw = dict(_VALID, target_dat="2026-10-04")  # typo for target_date
    with pytest.raises(PlanSpecError, match="unknown top-level key"):
        plan_spec.parse_spec(raw)


def test_blackout_dates_expands_inclusive_range():
    dates = plan_spec.blackout_dates(plan_spec.parse_spec(_VALID).constraints)
    assert dates == frozenset({date(2026, 8, 10), date(2026, 8, 11), date(2026, 8, 12)})


def test_requires_at_least_one_goal():
    with pytest.raises(PlanSpecError, match="at least one goal"):
        plan_spec.parse_spec({"goals": []})


def test_rejects_unknown_goal_kind():
    with pytest.raises(PlanSpecError, match="unknown goal kind"):
        plan_spec.parse_spec({"goals": [{"kind": "run_faster_somehow"}]})


def test_speed_target_with_time_requires_a_distance():
    with pytest.raises(PlanSpecError, match="target_time_s also needs distance_m"):
        plan_spec.parse_spec({"goals": [{"kind": "speed_target", "target_time_s": 1500}]})


def test_speed_target_needs_exactly_one_speed_form():
    with pytest.raises(PlanSpecError, match="exactly one of avg_speed_mps"):
        plan_spec.parse_spec({"goals": [
            {"kind": "speed_target", "distance_m": 5000, "target_time_s": 1200, "avg_speed_mps": 4.0}]})


def test_endurance_target_needs_exactly_one_dimension():
    with pytest.raises(PlanSpecError, match="exactly one of distance_m / duration_s"):
        plan_spec.parse_spec({"goals": [
            {"kind": "endurance_target", "distance_m": 21097.5, "duration_s": 7200}]})


def test_lower_hr_with_hr_requires_a_pace():
    with pytest.raises(PlanSpecError,
                        match="lower_hr with avg_hr also needs at_pace_s_per_km"):
        plan_spec.parse_spec({"goals": [{"kind": "lower_hr", "avg_hr": 150}]})


def test_bare_lower_hr_is_legal():
    spec = plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}]})
    assert spec.goals[0].params == {}


def test_rejects_out_of_range_days_per_week():
    with pytest.raises(PlanSpecError, match="days_per_week must be 1-7"):
        plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}],
                              "constraints": {"days_per_week": 9}})


def test_rejects_days_per_week_exceeding_preferred_days():
    with pytest.raises(PlanSpecError,
                        match="days_per_week=5 exceeds the 2 preferred_days given"):
        plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}],
                              "constraints": {"days_per_week": 5,
                                              "preferred_days": ["Mon", "Wed"]}})


def test_rejects_minutes_available_outside_preferred_days():
    with pytest.raises(PlanSpecError, match="not in preferred_days"):
        plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}],
                              "constraints": {"days_per_week": 2,
                                              "preferred_days": ["Mon", "Wed"],
                                              "minutes_available": {"Fri": 60}}})


def test_rejects_backwards_blackout():
    spec = plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}], "constraints": {
        "blackouts": [{"from": "2026-08-20", "to": "2026-08-01"}]}})
    with pytest.raises(PlanSpecError,
                        match="blackout 'to' 2026-08-01 is before 'from' 2026-08-20"):
        plan_spec.blackout_dates(spec.constraints)


def test_rejects_blackout_missing_from_key():
    with pytest.raises(PlanSpecError, match="needs 'from' and 'to'"):
        plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}], "constraints": {
            "blackouts": [{"reason": "travel"}]}})


def test_rejects_blackout_missing_to_key():
    with pytest.raises(PlanSpecError, match="needs 'from' and 'to'"):
        plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}], "constraints": {
            "blackouts": [{"start": "2026-08-20", "end": "2026-08-01"}]}})


def test_rejects_non_numeric_days_per_week():
    with pytest.raises(PlanSpecError, match="days_per_week must be an integer"):
        plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}],
                              "constraints": {"days_per_week": "three"}})


def test_rejects_non_numeric_minutes_available():
    with pytest.raises(PlanSpecError, match="minutes_available.*must be a number"):
        plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}], "constraints": {
            "preferred_days": ["Tue"],
            "minutes_available": {"Tue": "sixty"}}})


def test_accepts_numeric_days_per_week_as_float_or_numeric_string():
    spec_float = plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}],
                                       "constraints": {"days_per_week": 3.0}})
    assert spec_float.constraints.days_per_week == 3

    spec_str = plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}],
                                     "constraints": {"days_per_week": "3"}})
    assert spec_str.constraints.days_per_week == 3


def test_rejects_non_iso_target_date():
    with pytest.raises(PlanSpecError, match="ISO date"):
        plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}], "target_date": "4 Oct 2026"})


def test_load_missing_file_points_at_init(tmp_path):
    with pytest.raises(PlanSpecError, match="--init"):
        plan_spec.load_plan_spec(tmp_path / "nope.json")


def test_load_invalid_json_names_the_file(tmp_path):
    path = tmp_path / "plan_spec.json"
    path.write_text("{not json")
    with pytest.raises(PlanSpecError, match="not valid JSON"):
        plan_spec.load_plan_spec(path)


def test_round_trips_through_a_file(tmp_path):
    path = tmp_path / "plan_spec.json"
    path.write_text(json.dumps(_VALID))
    spec = plan_spec.load_plan_spec(path)
    assert spec.goals[0].kind == "speed_target"


def test_template_is_valid_and_refuses_to_overwrite(tmp_path):
    path = tmp_path / "sub" / "plan_spec.json"
    plan_spec.write_template(path)
    spec = plan_spec.load_plan_spec(path)          # the template must itself validate
    assert len(spec.goals) >= 1
    assert "_help" in json.loads(path.read_text())  # documentation for humans
    with pytest.raises(PlanSpecError, match="already exists"):
        plan_spec.write_template(path)


def test_weekday_names_are_normalized():
    spec = plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}], "constraints": {
        "days_per_week": 2, "preferred_days": ["monday", "WED"]}})
    assert spec.constraints.preferred_days == ("Mon", "Wed")


# -- Numeric goal-param validation/coercion -------------------------------


def test_rejects_non_numeric_param_in_lower_hr():
    with pytest.raises(PlanSpecError, match="lower_hr.avg_hr must be a number"):
        plan_spec.parse_spec({"goals": [
            {"kind": "lower_hr", "avg_hr": "abc", "at_pace_s_per_km": 330}]})


def test_rejects_non_numeric_param_in_higher_vo2max():
    with pytest.raises(PlanSpecError,
                        match="higher_vo2max.target_vdot must be a number"):
        plan_spec.parse_spec({"goals": [
            {"kind": "higher_vo2max", "target_vdot": "abc"}]})


def test_rejects_non_numeric_param_in_endurance_target():
    with pytest.raises(PlanSpecError,
                        match="endurance_target.distance_m must be a number"):
        plan_spec.parse_spec({"goals": [
            {"kind": "endurance_target", "distance_m": "5k"}]})


def test_rejects_non_numeric_param_in_speed_target():
    with pytest.raises(PlanSpecError,
                        match="speed_target.distance_m must be a number"):
        plan_spec.parse_spec({"goals": [
            {"kind": "speed_target", "distance_m": "abc", "target_time_s": 2700.0}]})


def test_rejects_none_list_and_dict_as_numeric_goal_param():
    with pytest.raises(PlanSpecError, match="must be a number"):
        plan_spec.parse_spec({"goals": [
            {"kind": "endurance_target", "distance_m": [5000]}]})
    with pytest.raises(PlanSpecError, match="must be a number"):
        plan_spec.parse_spec({"goals": [
            {"kind": "endurance_target", "distance_m": {"m": 5000}}]})


def test_numeric_strings_are_accepted_and_coerced_to_float():
    spec = plan_spec.parse_spec({"goals": [
        {"kind": "endurance_target", "distance_m": "5000"}]})
    value = spec.goals[0].params["distance_m"]
    assert value == 5000.0
    assert isinstance(value, float)


def test_numeric_json_values_are_coerced_to_float_too():
    spec = plan_spec.parse_spec({"goals": [
        {"kind": "endurance_target", "duration_s": 5000}]})
    value = spec.goals[0].params["duration_s"]
    assert value == 5000.0
    assert isinstance(value, float)


def test_rejects_zero_and_negative_distance_duration_time_speed():
    cases = [
        {"kind": "endurance_target", "distance_m": 0},
        {"kind": "endurance_target", "duration_s": -100},
        {"kind": "speed_target", "distance_m": 5000, "target_time_s": 0},
        {"kind": "speed_target", "avg_speed_mps": -1.0, "distance_m": 5000},
    ]
    for goal in cases:
        with pytest.raises(PlanSpecError, match="must be positive"):
            plan_spec.parse_spec({"goals": [goal]})


def test_gain_may_be_zero_or_negative():
    spec_zero = plan_spec.parse_spec({"goals": [
        {"kind": "higher_vo2max", "gain": 0}]})
    assert spec_zero.goals[0].params["gain"] == 0.0
    assert isinstance(spec_zero.goals[0].params["gain"], float)

    spec_neg = plan_spec.parse_spec({"goals": [
        {"kind": "higher_vo2max", "gain": -1.5}]})
    assert spec_neg.goals[0].params["gain"] == -1.5
    assert isinstance(spec_neg.goals[0].params["gain"], float)
