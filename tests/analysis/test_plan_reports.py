import dataclasses

import pandas as pd
import pytest

from running_analysis import goals, plan_reports, sessions
from running_analysis.athlete import AthleteProfile
from running_analysis.checkpoints import Checkpoint
from running_analysis.config import DEFAULTS
from running_analysis.day_options import SessionOption
from running_analysis.feasibility import Feasibility
from running_analysis.periodization import Phase, build_phases
from running_analysis.plan_spec import Constraints, Goal
from running_analysis.readiness import Component, Readiness
from running_analysis.week_builder import build_week, week_start_for

_VDOT = 45.0


def _profile():
    return AthleteProfile(hr_max=190.0, hr_rest=50.0, vdot=None,
                          hr_zones={}, pace_zones={})


def _weeks(count=6):
    phases, _ = build_phases(count)
    emphasis = {"easy": 0.40, "long": 0.20, "threshold": 0.20,
                "intervals": 0.15, "reps": 0.03, "marathon_pace": 0.02}
    constraints = Constraints(days_per_week=3, preferred_days=("Tue", "Thu", "Sat"),
                              minutes_available={"Tue": 60.0, "Thu": 60.0, "Sat": 120.0})
    from datetime import timedelta
    out, start, index = [], week_start_for("2026-07-27"), 1
    for phase in phases:
        for _ in range(phase.weeks):
            out.append(build_week(index, phase, 35000.0, emphasis, constraints,
                                  _VDOT, _profile(), start, frozenset()))
            start += timedelta(days=7)
            index += 1
    return out


def _results(**overrides):
    goal = Goal("speed_target", {"distance_m": 10000.0, "target_time_s": 2700.0})
    target = goals.required_fitness(goal, _VDOT, _profile())
    session = sessions.build_session("intervals", 10000.0, _VDOT, _profile())
    base = {
        "fitness": {"vdot": _VDOT, "confidence": "moderate", "n_efforts": 5},
        "goals": [{"goal": goal, "target": target, "feasibility": Feasibility(
            "speed_target", "ambitious", 50.0, 47.0, 46.0, 48.0,
            "2027-01-10", 12.0, ("retune the date",))}],
        "weeks": _weeks(),
        "detail": [{"date": "2026-07-28", "weekday": "Tue", "options": [
            SessionOption("A", session, "As planned.", True),
            SessionOption("B", sessions.build_session("easy", 8000.0, _VDOT, _profile()),
                          "Easier.", False),
        ]}],
        "readiness": Readiness(0.71, "green", (
            Component("sleep", 78.0, 74.0, 0.62, 0.20),
            Component("acwr", 1.18, 1.05, 1.0, 0.15),
        ), "personalized", ("Wellness weights rescaled by your own attribution.",)),
        "checkpoints": [Checkpoint("2026-08-15", 3, 5000.0, 1320.0, 264.0, 172.0,
                                   1290.0, 1350.0, 30.0, False, ("time trial",))],
        "emphasis": {"easy": 0.40, "long": 0.20, "threshold": 0.20,
                     "intervals": 0.15, "reps": 0.03, "marathon_pace": 0.02},
        "warnings": ["Peak volume capped."],
        "caveats": ["This is a decision aid, not a coach."],
        "plan_weeks": 6,
        "pace_source": "current fitness (VDOT 45.0)",
    }
    base.update(overrides)
    return base


def test_writes_report_and_all_three_csvs(tmp_path):
    path = plan_reports.write_plan_report(_results(), tmp_path)
    assert path.name == "plan.md"
    assert path.is_file()
    for name in ("plan_overview.csv", "plan_detail.csv", "plan_checkpoints.csv"):
        assert (tmp_path / name).is_file(), name


def test_report_renders_every_section(tmp_path):
    text = plan_reports.write_plan_report(_results(), tmp_path).read_text()
    for heading in ("# Training Plan", "## Goals", "## Progression overview",
                    "## Next", "## Readiness", "## Checkpoints", "## Caveats"):
        assert heading in text, heading


def test_overview_covers_every_week(tmp_path):
    results = _results()
    plan_reports.write_plan_report(results, tmp_path)
    overview = pd.read_csv(tmp_path / "plan_overview.csv")
    assert len(overview) == len(results["weeks"])
    assert {"week", "phase", "volume_km", "quality", "long_run_km"} <= set(overview.columns)


def test_feasibility_verdict_and_earliest_date_are_surfaced(tmp_path):
    text = plan_reports.write_plan_report(_results(), tmp_path).read_text()
    assert "ambitious" in text
    assert "2027-01-10" in text


def test_detail_marks_the_recommended_option(tmp_path):
    text = plan_reports.write_plan_report(_results(), tmp_path).read_text()
    assert "recommended" in text.lower()
    detail = pd.read_csv(tmp_path / "plan_detail.csv")
    assert detail["recommended"].sum() == 1
    assert {"date", "option", "kind", "distance_km", "recommended"} <= set(detail.columns)


def test_readiness_section_states_the_weights_mode(tmp_path):
    text = plan_reports.write_plan_report(_results(), tmp_path).read_text()
    assert "personalized" in text
    assert "0.71" in text


def test_progress_section_renders_a_tracked_trend(tmp_path):
    progress = pd.DataFrame({
        "date": ["2026-07-01", "2026-07-15"],
        "efficiency_factor": [1.82, 1.91],
        "submax_hr_frac": [0.78, 0.74],
    })
    text = plan_reports.write_plan_report(_results(progress=progress), tmp_path).read_text()
    assert "## Progress on tracked metrics" in text
    assert "1.91" in text
    assert (tmp_path / "plan_progress.csv").is_file()


def test_progress_section_is_omitted_when_absent(tmp_path):
    text = plan_reports.write_plan_report(_results(), tmp_path).read_text()
    assert "## Progress on tracked metrics" not in text


def test_checkpoints_csv_carries_predictions(tmp_path):
    plan_reports.write_plan_report(_results(), tmp_path)
    frame = pd.read_csv(tmp_path / "plan_checkpoints.csv")
    assert frame.loc[0, "distance_m"] == 5000.0
    assert frame.loc[0, "predicted_avg_hr"] == 172.0


def test_caveats_are_always_rendered_even_when_empty(tmp_path):
    text = plan_reports.write_plan_report(_results(caveats=[]), tmp_path).read_text()
    assert "## Caveats" in text
    assert "decision aid" in text  # the always-on caveat


def test_warnings_are_surfaced(tmp_path):
    text = plan_reports.write_plan_report(_results(), tmp_path).read_text()
    assert "Peak volume capped." in text


def test_no_pace_fallback_is_labelled(tmp_path):
    results = _results(pace_source="duration and effort only (no fitness estimate)")
    text = plan_reports.write_plan_report(results, tmp_path).read_text()
    assert "duration and effort only" in text


def test_degrades_to_a_note_when_there_is_no_plan(tmp_path):
    path = plan_reports.write_plan_report(
        {"note": "insufficient data to build a plan"}, tmp_path)
    text = path.read_text()
    assert "insufficient data" in text
    assert "## Caveats" in text


def test_detail_horizon_honours_config_override(tmp_path):
    # NEW-12: the heading must reflect what `detail` actually spans, not
    # blindly echo the configured number regardless of content (that was
    # the bug: a short plan showing "## Next 14 days" over just 7 days of
    # real content).
    #
    # K (test repair): the original version of this test built `detail`
    # spanning EXACTLY as many days as the overridden config value (21 and
    # 21) -- so "honour the config" and "honour the actual span" produced
    # the identical heading, and a reverted/mutant implementation that
    # blindly echoes `cfg.plan_detail_horizon_days` (the pre-NEW-12 bug)
    # would have passed this test too. Making the detail span (10 real
    # days) differ from BOTH the override (21) and the untouched default
    # (14) is what makes only the correct, span-driven behaviour pass.
    from datetime import date, timedelta

    cfg = dataclasses.replace(DEFAULTS, plan_detail_horizon_days=21)
    detail = [{"date": str(date(2026, 7, 27) + timedelta(days=i)),
              "weekday": "Mon", "options": []} for i in range(10)]
    results = _results(detail=detail)
    assert "horizon_days" not in results
    text = plan_reports.write_plan_report(results, tmp_path, cfg=cfg).read_text()
    assert "## Next 10 days" in text
    assert "## Next 21 days" not in text
    assert "## Next 14 days" not in text


def test_detail_heading_matches_a_short_plans_actual_day_span(tmp_path):
    # NEW-12: a short-horizon plan that runs out of weeks before the
    # configured detail window completes must show the ACTUAL day count,
    # not the configured one.
    from datetime import date, timedelta

    detail = [{"date": str(date(2026, 7, 27) + timedelta(days=i)),
              "weekday": "Mon", "options": []} for i in range(7)]
    results = _results(detail=detail)
    text = plan_reports.write_plan_report(
        results, tmp_path, cfg=dataclasses.replace(
            DEFAULTS, plan_detail_horizon_days=14)).read_text()
    assert "## Next 7 days" in text
    assert "## Next 14 days" not in text


def test_time_and_pace_formatting():
    assert plan_reports.fmt_time(1320) == "22:00"
    assert plan_reports.fmt_time(3725) == "1:02:05"
    assert plan_reports.fmt_pace(264.0) == "4:24"


# --- I9: goals table must label VDOT vs volume, not share one column ---

def test_goals_table_labels_fitness_and_volume_units_separately(tmp_path):
    goal = Goal("speed_target", {"distance_m": 10000.0, "target_time_s": 2700.0})
    target = goals.required_fitness(goal, _VDOT, _profile())
    feas = Feasibility(
        "speed_target", "out_of_reach", 49.8, 47.0, 46.0, 48.0, None, 12.0, (),
        required_volume_m=33333.0, projected_volume_m=4500.0, volume_verdict="out_of_reach")
    text = plan_reports.write_plan_report(
        _results(goals=[{"goal": goal, "target": target, "feasibility": feas}]),
        tmp_path).read_text()
    assert "49.8 VDOT" in text
    assert "33.3" in text and "km/wk" in text
    # the raw unlabelled numbers must not appear side by side unlabelled
    assert "| 49.8 | 100000.0 |" not in text


def test_endurance_goal_shows_volume_not_a_vdot_placeholder(tmp_path):
    goal = Goal("endurance_target", {"distance_m": 21097.5})
    target = goals.required_fitness(goal, _VDOT, _profile())
    feas = Feasibility("endurance_target", "realistic", 30000.0, 25000.0,
                       None, None, "2026-12-01", 12.0, ())
    text = plan_reports.write_plan_report(
        _results(goals=[{"goal": goal, "target": target, "feasibility": feas}]),
        tmp_path).read_text()
    assert "30.0" in text and "km/wk" in text
    assert "VDOT" not in text.split("## Progression")[0].split("Goals and feasibility")[1]


# --- I10: the emphasis header must not overstate what's scheduled ---

def test_emphasis_header_only_ranks_schedulable_quality_kinds(tmp_path):
    text = plan_reports.write_plan_report(_results(), tmp_path).read_text()
    assert "Quality-session priority" in text
    assert "Training emphasis:" not in text  # old, overstating header is gone
    assert "marathon-pace work" in text.lower()


def test_emphasis_header_handles_an_easy_long_only_goal(tmp_path):
    text = plan_reports.write_plan_report(
        _results(emphasis={"easy": 0.7, "long": 0.3, "threshold": 0.0,
                           "intervals": 0.0, "reps": 0.0, "marathon_pace": 0.0}),
        tmp_path).read_text()
    assert "none this plan" in text


# --- M15: checkpoint distance must render identically in both places ---

def test_checkpoint_distance_matches_between_overview_and_table(tmp_path):
    checkpoint = Checkpoint("2026-08-15", 3, 3500.0, 900.0, 257.0, 165.0,
                            880.0, 920.0, 20.0, False, ("time trial",))
    text = plan_reports.write_plan_report(
        _results(checkpoints=[checkpoint]), tmp_path).read_text()
    assert "3.5K TT" in text
    assert "3.5 km" in text
    assert "3K TT" not in text
    assert "4K TT" not in text


# --- M17: acwr must be labelled contested/exploratory in plan.md too ---

def test_acwr_is_labelled_contested_in_the_readiness_section(tmp_path):
    text = plan_reports.write_plan_report(_results(), tmp_path).read_text()
    assert "contested" in text.lower()
    assert "exploratory" in text.lower()
