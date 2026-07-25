import json
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from running_analysis import cli
from running_analysis.plan_spec import PlanSpecError


def _make_data(data_dir: Path):
    (data_dir / "activity_streams").mkdir(parents=True)
    n = 300
    for aid, speed, temp in (("1", 3.0, 10.0), ("2", 3.2, 12.0)):
        t = np.arange(n)
        pd.DataFrame(
            {"elapsed_s": t, "distance_m": t * speed, "altitude_m": np.zeros(n), "hr": np.full(n, 150.0)}
        ).to_csv(data_dir / "activity_streams" / f"{aid}.csv", index=False)
    pd.DataFrame(
        {
            "activity_id": ["1", "2"],
            "start_time_local": ["2026-01-01 07:00:00", "2026-01-08 07:00:00"],
            "activity_type": ["running", "running"],
            "distance_m": [900.0, 960.0],
            "duration_s": [300.0, 300.0],
            "avg_speed_mps": [3.0, 3.2],
            "avg_hr": [150.0, 150.0],
            "max_hr": [180.0, 182.0],
            "temperature_c": [10.0, 12.0],
        }
    ).to_csv(data_dir / "activities.csv", index=False)
    pd.DataFrame(
        {"date": ["2026-01-01", "2026-01-08"], "resting_hr": [48.0, 49.0], "max_hr": [180.0, 178.0]}
    ).to_csv(data_dir / "wellness_daily.csv", index=False)


def test_run_analysis_writes_report_and_is_rerunnable(tmp_path):
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _make_data(data_dir)
    summary = cli.run_analysis(data_dir, out_dir, today="2026-01-15", logger=lambda *a: None)
    assert summary["runs"] == 2
    assert summary["perf_scored"] == 2
    assert summary["errors"] == 0
    assert Path(summary["report"]).exists()
    assert "Athlete Profile" in Path(summary["report"]).read_text()
    # rerun is safe
    summary2 = cli.run_analysis(data_dir, out_dir, today="2026-01-15", logger=lambda *a: None)
    assert summary2["runs"] == 2


def test_build_factor_feature_table_merges_on_date():
    # Regression guard for the critical bug: perf_table["start_time_local"]
    # and wellness["date"] must merge cleanly even though wellness["date"]
    # is datetime64 (as loaders.load_wellness produces), not a string.
    perf_table = pd.DataFrame(
        {
            "activity_id": ["1", "2"],
            "start_time_local": pd.to_datetime(["2026-01-01 07:00:00", "2026-01-08 07:00:00"]),
            "perf_index": [1.0, 1.2],
        }
    )
    wellness = pd.DataFrame(
        {
            "date": pd.to_datetime(["2026-01-01", "2026-01-08"]),
            "resting_hr": [48.0, 49.0],
            "max_hr": [180.0, 178.0],
        }
    )

    feat = cli._build_factor_feature_table(perf_table, wellness)

    assert "t" in feat.columns
    assert "perf_index" in feat.columns
    assert "resting_hr" in feat.columns
    # aligned by date: row 0 -> 2026-01-01 -> resting_hr 48.0
    aligned = feat.set_index("t")["resting_hr"]
    assert aligned.loc[pd.Timestamp("2026-01-01 07:00:00")] == 48.0
    assert aligned.loc[pd.Timestamp("2026-01-08 07:00:00")] == 49.0


def _make_pred_data(data_dir: Path):
    """Qualifying hard efforts (>=1500 m, >=0.85 HRR) across a few dates."""
    (data_dir / "activity_streams").mkdir(parents=True)
    pd.DataFrame(
        {
            "activity_id": ["1", "2", "3", "4"],
            "start_time_local": [
                "2026-06-20 07:00:00", "2026-06-30 07:00:00",
                "2026-07-08 07:00:00", "2026-07-15 07:00:00",
            ],
            "activity_type": ["running"] * 4,
            "distance_m": [5000.0, 5000.0, 8000.0, 5000.0],
            "duration_s": [1350.0, 1330.0, 2200.0, 1310.0],
            "avg_speed_mps": [3.70, 3.76, 3.64, 3.82],
            "avg_hr": [178.0, 179.0, 180.0, 181.0],
            "max_hr": [190.0, 190.0, 191.0, 192.0],
            "temperature_c": [12.0, 13.0, 14.0, 12.0],
        }
    ).to_csv(data_dir / "activities.csv", index=False)
    pd.DataFrame(
        {"date": ["2026-06-20", "2026-07-15"], "resting_hr": [45.0, 45.0],
         "max_hr": [190.0, 192.0]}
    ).to_csv(data_dir / "wellness_daily.csv", index=False)


def test_run_prediction_current_table(tmp_path):
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _make_pred_data(data_dir)
    summary = cli.run_prediction(data_dir, out_dir, today="2026-07-18",
                                 logger=lambda *a: None)
    assert summary["predictions"] == 4  # 4 standard distances
    assert summary["errors"] == 0
    text = Path(summary["report"]).read_text()
    assert "## Current race predictions" in text
    assert "5K" in text and "Marathon" in text
    assert (out_dir / "race_predictions.csv").exists()


def test_run_prediction_projection_and_break(tmp_path):
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    proj = cli.run_prediction(data_dir, tmp_path / "p", today="2026-07-18",
                              distance_m=21097.5, target_date="2026-10-01",
                              logger=lambda *a: None)
    assert "## Projection" in Path(proj["report"]).read_text()
    brk = cli.run_prediction(data_dir, tmp_path / "b", today="2026-07-18",
                             distance_m=10000.0, break_days=14,
                             logger=lambda *a: None)
    assert "## Effect of a 14-day break" in Path(brk["report"]).read_text()


def test_current_race_table_capped_by_fitness_confidence():
    from running_analysis.race_fitness import CurrentFitness
    # ref effort at 5000 m makes the ensemble see 2 in-band models -> "moderate",
    # but low fitness confidence must cap the reported confidence at "low".
    fit = CurrentFitness(vdot=50.0, slope_per_week=0.0, n_efforts=1, confidence="low")
    preds = cli.current_race_table(fit, (5000.0, 1200.0), None, distances=[10000.0])
    assert preds[0].confidence == "low"


def test_snap_distance_maps_near_standard_to_canonical():
    assert cli._snap_distance(21100.0) == 21097.5   # 21.1 km -> half marathon
    assert cli._snap_distance(42200.0) == 42195.0    # 42.2 km -> marathon
    assert cli._snap_distance(5000.0) == 5000.0
    assert cli._snap_distance(15000.0) == 15000.0    # non-standard passes through


def test_run_prediction_insufficient_data_degrades(tmp_path):
    data_dir = tmp_path / "data"
    (data_dir / "activity_streams").mkdir(parents=True)
    # only easy short jogs -> no qualifying efforts
    pd.DataFrame(
        {"activity_id": ["1"], "start_time_local": ["2026-07-10 07:00:00"],
         "activity_type": ["running"], "distance_m": [800.0], "duration_s": [360.0],
         "avg_speed_mps": [2.2], "avg_hr": [110.0], "max_hr": [150.0],
         "temperature_c": [20.0]}
    ).to_csv(data_dir / "activities.csv", index=False)
    pd.DataFrame({"date": ["2026-07-10"], "resting_hr": [50.0], "max_hr": [150.0]}
                 ).to_csv(data_dir / "wellness_daily.csv", index=False)
    summary = cli.run_prediction(data_dir, tmp_path / "o", today="2026-07-18",
                                 logger=lambda *a: None)
    assert summary["predictions"] == 0
    assert summary["errors"] == 0
    assert "insufficient" in Path(summary["report"]).read_text().lower()


def _write_spec(data_dir, spec):
    path = data_dir / "plan_spec.json"
    path.write_text(json.dumps(spec))
    return path


def test_plan_end_to_end_writes_report_and_csvs(tmp_path):
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    out_dir = tmp_path / "analysis"
    spec = _write_spec(data_dir, {
        "target_date": "2026-12-05",
        "goals": [{"kind": "speed_target", "distance_m": 10000.0,
                   "target_time_s": 2700.0}],
        "constraints": {"days_per_week": 3,
                        "preferred_days": ["Tue", "Thu", "Sat"],
                        "minutes_available": {"Tue": 50, "Thu": 50, "Sat": 100}},
    })
    summary = cli.run_plan(data_dir, out_dir, spec, today="2026-07-27",
                           logger=lambda _m: None)
    assert summary["weeks"] > 0
    assert summary["errors"] == 0
    assert (out_dir / "plan.md").is_file()
    assert (out_dir / "plan_overview.csv").is_file()
    text = (out_dir / "plan.md").read_text()
    assert "## Progression overview" in text
    assert "## Caveats" in text


def test_plan_detail_horizon_is_bounded(tmp_path):
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    spec = _write_spec(data_dir, {"goals": [{"kind": "higher_vo2max"}]})
    cli.run_plan(data_dir, tmp_path / "out", spec, today="2026-07-27",
                 logger=lambda _m: None)
    import pandas as pd
    detail = pd.read_csv(tmp_path / "out" / "plan_detail.csv")
    dates = pd.to_datetime(detail["date"])
    assert (dates.max() - dates.min()).days <= 14


def test_plan_next_n_days_heading_matches_the_actual_day_count(tmp_path):
    # M13: "Next 14 days" used to render 15 distinct calendar days (inclusive
    # both ends). The heading count and the section's actual content must
    # agree.
    from running_analysis.config import DEFAULTS

    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    spec = _write_spec(data_dir, {"goals": [{"kind": "higher_vo2max"}]})
    out_dir = tmp_path / "out"
    cli.run_plan(data_dir, out_dir, spec, today="2026-07-27", logger=lambda _m: None)
    text = (out_dir / "plan.md").read_text()
    horizon = DEFAULTS.plan_detail_horizon_days
    assert f"## Next {horizon} days" in text
    detail = pd.read_csv(out_dir / "plan_detail.csv")
    assert detail["date"].nunique() == horizon


def test_plan_short_horizon_heading_reflects_the_plans_actual_length(tmp_path):
    # NEW-12: a short-horizon plan (fewer total weeks than the configured
    # detail window) runs out of days before the configured horizon is
    # reached -- the heading must show what the plan actually rendered
    # (e.g. "## Next 7 days" for a 1-week plan), not the configured 14.
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    spec = _write_spec(data_dir, {
        "target_date": "2026-08-01",  # 5 days out -> rounds to a single week
        "goals": [{"kind": "higher_vo2max", "gain": 2.0}],
    })
    out_dir = tmp_path / "out"
    summary = cli.run_plan(data_dir, out_dir, spec, today="2026-07-27",
                           logger=lambda _m: None)
    assert summary["weeks"] == 1
    text = (out_dir / "plan.md").read_text()
    detail = pd.read_csv(out_dir / "plan_detail.csv")
    actual_days = detail["date"].nunique()
    assert actual_days < 14
    assert f"## Next {actual_days} days" in text
    assert "## Next 14 days" not in text


def test_plan_warns_when_the_goal_race_falls_beyond_the_plans_own_weeks(tmp_path):
    # NEW-14: a short-horizon plan can round DOWN to fewer weeks than the
    # goal race's own target_date needs (a 9-day-out target_date rounds to
    # one 7-day week) -- the race still appears in the Checkpoints table and
    # overview (as the plan's forecast), but no week actually covers that
    # calendar day. The plan must say so plainly rather than leave a
    # dangling reference.
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    spec = _write_spec(data_dir, {
        "target_date": "2026-08-05",  # 9 days out; plan's 1 week ends 08-02
        "goals": [{"kind": "speed_target", "distance_m": 5000.0,
                  "target_time_s": 1200.0}],
    })
    out_dir = tmp_path / "out"
    summary = cli.run_plan(data_dir, out_dir, spec, today="2026-07-27",
                           logger=lambda _m: None)
    assert summary["errors"] == 0
    checkpoints_df = pd.read_csv(out_dir / "plan_checkpoints.csv")
    race_row = checkpoints_df[checkpoints_df["is_goal_race"]]
    assert not race_row.empty
    detail = pd.read_csv(out_dir / "plan_detail.csv")
    assert race_row.iloc[0]["date"] not in set(detail["date"])
    text = (out_dir / "plan.md").read_text()
    assert "falls" in text and "beyond this plan's last day" in text


def test_plan_missing_spec_raises_with_guidance(tmp_path):
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    with pytest.raises(PlanSpecError, match="--init"):
        cli.run_plan(data_dir, tmp_path / "out", data_dir / "absent.json",
                     today="2026-07-27", logger=lambda _m: None)


def test_plan_invalid_spec_raises_naming_the_rule(tmp_path):
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    spec = _write_spec(data_dir, {"goals": [{"kind": "speed_target",
                                            "target_time_s": 1200}]})
    with pytest.raises(PlanSpecError, match="needs distance_m"):
        cli.run_plan(data_dir, tmp_path / "out", spec, today="2026-07-27",
                     logger=lambda _m: None)


def test_plan_non_numeric_goal_param_raises_plan_spec_error_not_value_error(tmp_path):
    # Regression: a hand-edit typo ("abc" for a distance) must surface as a
    # clear PlanSpecError from spec validation, not a raw ValueError traceback
    # from goals.speed_target_pair() deep inside plan generation.
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    spec = _write_spec(data_dir, {"goals": [
        {"kind": "speed_target", "distance_m": "abc", "target_time_s": 2700.0}]})
    with pytest.raises(PlanSpecError, match="distance_m must be a number"):
        cli.run_plan(data_dir, tmp_path / "out", spec, today="2026-07-27",
                     logger=lambda _m: None)


def test_plan_degrades_gracefully_on_thin_data(tmp_path):
    # no runs at all: no fitness estimate, no volume to ramp from
    data_dir = tmp_path / "data"
    (data_dir / "activity_streams").mkdir(parents=True)
    pd.DataFrame(columns=["activity_id", "start_time_local", "activity_type",
                          "distance_m", "duration_s", "avg_hr"]).to_csv(
        data_dir / "activities.csv", index=False)
    pd.DataFrame(columns=["date", "resting_hr", "max_hr"]).to_csv(
        data_dir / "wellness_daily.csv", index=False)
    spec = _write_spec(data_dir, {"goals": [{"kind": "higher_vo2max"}]})
    summary = cli.run_plan(data_dir, tmp_path / "out", spec, today="2026-07-27",
                           logger=lambda _m: None)
    text = (tmp_path / "out" / "plan.md").read_text()
    assert summary["errors"] == 0   # thin data degrades, it does not error
    assert "duration and effort only" in text  # no-pace fallback is labelled


def test_plan_reports_efficiency_trend_for_a_lower_hr_goal(tmp_path):
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    spec = _write_spec(data_dir, {"goals": [{"kind": "lower_hr"}]})
    cli.run_plan(data_dir, tmp_path / "out", spec, today="2026-07-27",
                 logger=lambda _m: None)
    text = (tmp_path / "out" / "plan.md").read_text()
    # a lower_hr goal has no numeric VDOT target, so progress is a tracked trend
    assert "## Progress on tracked metrics" in text


def test_plan_degrades_when_loading_data_raises(tmp_path):
    # I11: loaders/derive_profile/_predict_context used to sit outside any
    # resilience block (unlike run_analysis's identical _predict_context
    # wrap); a real load failure -- no activities.csv at all -- must degrade
    # to the no-pace fallback and still produce a report, not propagate.
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True)
    spec = _write_spec(data_dir, {"goals": [{"kind": "higher_vo2max"}]})
    out_dir = tmp_path / "out"
    summary = cli.run_plan(data_dir, out_dir, spec, today="2026-07-27",
                           logger=lambda _m: None)
    assert summary["errors"] == 1
    text = Path(summary["report"]).read_text()
    assert "duration and effort only" in text


# --- NEW-10: de-duplication after the week-prefix was added was a dead
# no-op (every repeat is unique by construction with the prefix on) ---

def test_dedupe_warnings_collapses_a_repeated_cause_across_weeks():
    warnings = [
        "Week 1: threshold shrunk from 12.0 km to 9.3 km to fit the 60-minute time budget.",
        "Week 2: threshold shrunk from 12.0 km to 9.3 km to fit the 60-minute time budget.",
        "Week 3: threshold shrunk from 12.0 km to 9.3 km to fit the 60-minute time budget.",
        "A goal-conflict warning with no week prefix.",
        "A goal-conflict warning with no week prefix.",
    ]
    out = cli._dedupe_warnings(warnings)
    # the repeated per-week cause collapses into ONE line naming every week
    assert len(out) == 2
    collapsed = next(w for w in out if "shrunk" in w)
    assert collapsed.startswith("Weeks 1, 2, 3: ")
    assert out.count("A goal-conflict warning with no week prefix.") == 1


def test_dedupe_warnings_keeps_a_single_week_singular():
    out = cli._dedupe_warnings(["Week 5: a one-off warning."])
    assert out == ["Week 5: a one-off warning."]


def test_dedupe_warnings_does_not_merge_different_causes_in_the_same_week():
    warnings = ["Week 1: cause A.", "Week 1: cause B.", "Week 2: cause A."]
    out = cli._dedupe_warnings(warnings)
    assert len(out) == 2
    assert any(w.startswith("Weeks 1, 2: cause A.") for w in out)
    assert any(w == "Week 1: cause B." for w in out)


def test_dedupe_warnings_collapses_a_long_contiguous_run_into_a_range():
    # J: "Weeks 1, 2, 3, ..., 52: ..." is a ~250-character wall of numbers
    # for one shared cause across a whole plan -- collapse a long contiguous
    # run into a compact range instead of enumerating every week.
    warnings = [f"Week {n}: shrunk to fit the time budget." for n in range(1, 53)]
    out = cli._dedupe_warnings(warnings)
    assert out == ["Weeks 1-52: shrunk to fit the time budget."]


def test_dedupe_warnings_collapses_long_non_contiguous_runs_per_range():
    warnings = ([f"Week {n}: cause." for n in range(1, 4)]
               + [f"Week {n}: cause." for n in range(10, 20)])
    out = cli._dedupe_warnings(warnings)
    assert out == ["Weeks 1-3, 10-19: cause."]


def test_plan_per_week_warnings_are_attributed_and_deduplicated(tmp_path):
    # M14: per-week warnings used to be flattened into one list with no week
    # number, printing the identical string repeatedly. A tight-time-budget
    # spec recreates the same shrink warning across many weeks; each
    # occurrence must now name its week, and any exact-duplicate string must
    # not survive the final de-dup pass.
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    spec = _write_spec(data_dir, {
        "goals": [{"kind": "speed_target", "distance_m": 10000.0, "target_time_s": 2400.0}],
        "constraints": {"days_per_week": 3,
                        "preferred_days": ["Tue", "Thu", "Sat"],
                        "minutes_available": {"Tue": 25, "Thu": 25, "Sat": 30}},
    })
    out_dir = tmp_path / "out"
    cli.run_plan(data_dir, out_dir, spec, today="2026-07-27", logger=lambda _m: None)
    text = (out_dir / "plan.md").read_text()
    warnings_block = text.split("## Warnings")[1].split("## Caveats")[0]
    lines = [w for w in warnings_block.splitlines() if w.startswith("- ")]
    assert any(w.startswith("- Week ") for w in lines)
    assert len(lines) == len(set(lines))  # no exact-duplicate warning survives


def test_plan_past_target_date_warns_and_skips_the_goal_race(tmp_path):
    # I3: a past target_date is treated as absent, with a warning, and must
    # not schedule the goal race months in the past.
    #
    # K (test repair): the original fixture here (`_make_pred_data`) put
    # current_weekly_m in the sub-8-km/week regime where NEW-7's long-run
    # safety guard honestly refuses to schedule ANY checkpoint at all --
    # so this test's `if checkpoints_path.exists()` branch was NEVER taken,
    # and both of that branch's assertions (the ones actually specific to
    # this test's claim -- no goal race, no 2026-01-01 date) were dead code.
    # `_make_higher_volume_pred_data` gives the plan real weekly volume so a
    # checkpoint genuinely gets scheduled and that branch is exercised.
    data_dir = tmp_path / "data"
    _make_higher_volume_pred_data(data_dir)
    spec = _write_spec(data_dir, {
        "target_date": "2026-01-01",
        "goals": [{"kind": "speed_target", "distance_m": 10000.0, "target_time_s": 2700.0}],
    })
    out_dir = tmp_path / "out"
    summary = cli.run_plan(data_dir, out_dir, spec, today="2026-07-27",
                           logger=lambda _m: None)
    assert summary["errors"] == 0
    text = (out_dir / "plan.md").read_text()
    assert "2026-01-01" in text and "past" in text.lower()
    checkpoints_path = out_dir / "plan_checkpoints.csv"
    assert checkpoints_path.exists(), (
        "expected the higher-volume fixture to produce at least one "
        "checkpoint, so this test actually exercises the assertions below")
    checkpoints_df = pd.read_csv(checkpoints_path)
    assert not checkpoints_df.empty
    assert not checkpoints_df["is_goal_race"].any()
    assert "2026-01-01" not in set(checkpoints_df["date"])


def test_plan_flat_slope_goal_does_not_drop_the_goals_section(tmp_path, monkeypatch):
    # E: a slope_per_week this close to zero (e.g. a plateaued effort series
    # can genuinely produce 1e-15) used to raise OverflowError deep inside
    # feasibility._earliest_vdot_date's `timedelta` construction. cli.
    # run_plan's deliberate broad except around the goal loop then caught
    # it -- but silently dropped the ENTIRE goal, which (pre-fix) meant the
    # ENTIRE "## Goals and feasibility" section, every checkpoint, and the
    # goal-derived volume floor vanished from the report with nothing but a
    # log line to explain why. Confirm the goal survives, AND that a goal
    # that genuinely fails to assess is surfaced as a warning in the report
    # itself, not just a log line.
    import dataclasses
    from running_analysis import race_fitness

    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    spec = _write_spec(data_dir, {
        "goals": [{"kind": "speed_target", "distance_m": 10000.0, "target_time_s": 2000.0}],
    })
    out_dir = tmp_path / "out"

    real_estimate = race_fitness.estimate_fitness

    def tiny_positive_slope(activities, profile, today, cfg):
        fitness, efforts = real_estimate(activities, profile, today, cfg)
        if fitness.vdot is not None:
            fitness = dataclasses.replace(fitness, slope_per_week=1e-15)
        return fitness, efforts

    monkeypatch.setattr(race_fitness, "estimate_fitness", tiny_positive_slope)

    summary = cli.run_plan(data_dir, out_dir, spec, today="2026-07-27",
                           logger=lambda _m: None)
    assert summary["errors"] == 0
    text = (out_dir / "plan.md").read_text()
    assert "## Goals and feasibility" in text
    assert "not reached on the present trajectory" in text


def test_dropped_goal_is_surfaced_as_a_warning_not_only_a_log_line(tmp_path, monkeypatch):
    # E (second half): a goal that fails to assess (for ANY reason -- this
    # test forces it directly, rather than relying on one specific trigger)
    # must not be silent in the report: it must show up as a warning, not
    # only a log() line the runner never sees. A second, healthy goal
    # confirms the rest of the plan still renders around the dropped one.
    from running_analysis import goals as goals_mod

    logged = []
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    spec = _write_spec(data_dir, {
        "goals": [{"kind": "higher_vo2max"}, {"kind": "lower_hr"}],
    })
    out_dir = tmp_path / "out"

    real_required_fitness = goals_mod.required_fitness

    def flaky(goal, current_vdot, profile, cfg):
        if goal.kind == "higher_vo2max":
            raise ValueError("synthetic failure for this test")
        return real_required_fitness(goal, current_vdot, profile, cfg)

    monkeypatch.setattr(goals_mod, "required_fitness", flaky)

    summary = cli.run_plan(data_dir, out_dir, spec, today="2026-07-27",
                           logger=logged.append)
    assert summary["errors"] >= 1
    assert any("higher_vo2max" in m and "synthetic failure" in m for m in logged)
    text = (out_dir / "plan.md").read_text()
    assert "## Warnings" in text
    assert any("higher_vo2max" in w and "dropped" in w for w in text.splitlines())


def _make_higher_volume_pred_data(data_dir: Path):
    """Like `_make_pred_data`, but with real weekly volume (~28 km/week for
    8 weeks) behind the qualifying hard efforts.

    NEW-4/NEW-7: `_make_pred_data`'s bare qualifying efforts (no easy volume
    around them) put current_weekly_m in the sub-8-km/week regime, where
    NEW-7's long-run safety guard now honestly refuses to schedule ANY
    checkpoint (every week's long run is too short to support even the
    smallest configured checkpoint distance) -- correct, but it defeats a
    test that specifically wants to exercise checkpoint/detail reconciliation
    (I5). This fixture adds ordinary easy volume around the same qualifying
    efforts so the plan's long runs are big enough for a checkpoint to
    actually be scheduled.
    """
    from datetime import date, timedelta

    (data_dir / "activity_streams").mkdir(parents=True)
    rows = []
    aid = 1
    start = date(2026, 5, 25)
    for week in range(9):
        wk_start = start + timedelta(days=7 * week)
        for offset in (0, 3):
            rows.append({
                "activity_id": str(aid),
                "start_time_local": f"{wk_start + timedelta(days=offset)} 07:00:00",
                "activity_type": "running", "distance_m": 12000.0,
                "duration_s": 12000.0 / 3.0, "avg_speed_mps": 3.0,
                "avg_hr": 150.0, "max_hr": 190.0, "temperature_c": 15.0,
            })
            aid += 1
        # the qualifying hard effort (>=1500 m, >=0.85 HRR), as in _make_pred_data
        rows.append({
            "activity_id": str(aid),
            "start_time_local": f"{wk_start + timedelta(days=5)} 07:00:00",
            "activity_type": "running", "distance_m": 5000.0, "duration_s": 1350.0,
            "avg_speed_mps": 3.70, "avg_hr": 178.0, "max_hr": 190.0,
            "temperature_c": 12.0,
        })
        aid += 1
    pd.DataFrame(rows).to_csv(data_dir / "activities.csv", index=False)
    pd.DataFrame(
        {"date": ["2026-05-25", "2026-07-27"], "resting_hr": [45.0, 45.0],
         "max_hr": [190.0, 192.0]}
    ).to_csv(data_dir / "wellness_daily.csv", index=False)


def test_plan_reconciles_a_checkpoint_day_with_its_detail_entry(tmp_path):
    # I5: a day that is both a scheduled checkpoint and inside the 14-day
    # detail window must show ONE session (the checkpoint), not the week's
    # ordinary quality session alongside a conflicting time-trial mention.
    import dataclasses
    from running_analysis.config import DEFAULTS

    data_dir = tmp_path / "data"
    _make_higher_volume_pred_data(data_dir)
    spec = _write_spec(data_dir, {
        "target_date": "2026-12-05",
        "goals": [{"kind": "speed_target", "distance_m": 10000.0, "target_time_s": 2700.0}],
        "constraints": {"days_per_week": 4,
                        "preferred_days": ["Tue", "Thu", "Sat", "Sun"],
                        "minutes_available": {"Tue": 60, "Thu": 60, "Sat": 150, "Sun": 90}},
    })
    out_dir = tmp_path / "out"
    # Widened so the confirmed week-3 checkpoint (2026-08-11, day offset 15
    # from today) for this fixture/today combination falls just inside the
    # detail window (today .. today+horizon_days-1, inclusive -- M13).
    cfg = dataclasses.replace(DEFAULTS, plan_detail_horizon_days=16)
    cli.run_plan(data_dir, out_dir, spec, today="2026-07-27",
                 logger=lambda _m: None, cfg=cfg)
    checkpoints_df = pd.read_csv(out_dir / "plan_checkpoints.csv")
    detail_df = pd.read_csv(out_dir / "plan_detail.csv")
    common = set(checkpoints_df["date"]) & set(detail_df["date"])
    assert common, "expected fixture to produce a checkpoint inside the detail window"
    for cp_date in common:
        rows = detail_df[detail_df["date"] == cp_date]
        assert len(rows) == 1
        assert rows.iloc[0]["kind"] == "checkpoint"
        assert bool(rows.iloc[0]["recommended"])


def test_checkpoint_pace_band_brackets_its_own_predicted_pace_after_a_blackout(tmp_path):
    # C (was NEW-18, now updated to assert the CORRECTED intent): a
    # checkpoint's prescribed pace band must derive from its OWN
    # predicted_pace_s_per_km (+/- a pace tolerance converted from
    # tolerance_s over its own distance) -- never a Daniels "T" zone, which
    # the previous wave of this test pinned by mistake (the design spec's
    # session table calls the checkpoint kind's intensity "race effort", and
    # a runner following the T-zone band was guaranteed to "miss" the very
    # prediction the checkpoint exists to verify, by 8-15%).
    #
    # H: this also confirms the prediction (and therefore the band) survives
    # a preceding qualifying blackout using the SAME re-anchored VDOT the
    # rest of that week's sessions use, rather than assuming unbroken
    # training straight through it.
    import dataclasses
    from running_analysis.config import DEFAULTS
    from running_analysis import scenarios, zones, athlete, loaders, checkpoints as checkpoints_mod

    data_dir = tmp_path / "data"
    _make_higher_volume_pred_data(data_dir)
    spec = _write_spec(data_dir, {
        "target_date": "2026-12-05",
        "goals": [{"kind": "speed_target", "distance_m": 10000.0, "target_time_s": 2700.0}],
        "constraints": {"days_per_week": 4,
                        "preferred_days": ["Tue", "Thu", "Sat", "Sun"],
                        "minutes_available": {"Tue": 60, "Thu": 60, "Sat": 150, "Sun": 90},
                        # A qualifying-length blackout in week 1, well before
                        # the week-3 checkpoint, so that week's VDOT is
                        # re-anchored (and, post-NEW-9, still mid-recovery).
                        "blackouts": [{"from": "2026-07-28", "to": "2026-08-05"}]},
    })
    out_dir = tmp_path / "out"
    cfg = dataclasses.replace(DEFAULTS, plan_detail_horizon_days=16)
    cli.run_plan(data_dir, out_dir, spec, today="2026-07-27",
                 logger=lambda _m: None, cfg=cfg)
    checkpoints_df = pd.read_csv(out_dir / "plan_checkpoints.csv")
    detail_df = pd.read_csv(out_dir / "plan_detail.csv")
    common = set(checkpoints_df["date"]) & set(detail_df["date"])
    assert common, "expected a checkpoint inside the detail window"
    cp_date = next(iter(common))
    detail_row = detail_df[(detail_df["date"] == cp_date)
                          & (detail_df["kind"] == "checkpoint")].iloc[0]
    cp_row = checkpoints_df[checkpoints_df["date"] == cp_date].iloc[0]

    predicted_pace = cp_row["predicted_pace_s_per_km"]
    pace_tolerance = cp_row["tolerance_s"] / (cp_row["distance_m"] / 1000.0)
    expected_lo = predicted_pace - pace_tolerance
    expected_hi = predicted_pace + pace_tolerance
    assert detail_row["pace_lo_s_per_km"] == pytest.approx(expected_lo, abs=0.5)
    assert detail_row["pace_hi_s_per_km"] == pytest.approx(expected_hi, abs=0.5)
    # the band must bracket the very prediction the checkpoint exists to test
    assert detail_row["pace_lo_s_per_km"] <= predicted_pace <= detail_row["pace_hi_s_per_km"]

    # And confirm the fix actually matters here: the OLD (T-zone) band at
    # this checkpoint's own re-anchored VDOT would have been a meaningfully
    # different, and WRONG, bracket.
    activities = loaders.load_activities(data_dir)
    wellness = loaders.load_wellness(data_dir)
    profile = athlete.derive_profile(activities, wellness, cfg)
    fitness, ref, cs_fit = cli._predict_context(activities, profile, "2026-07-27", cfg)
    from running_analysis import plan_spec as plan_spec_mod
    loaded_spec = plan_spec_mod.load_plan_spec(spec)
    blackouts = plan_spec_mod.blackout_dates(loaded_spec.constraints)
    reanchored = checkpoints_mod.reanchor_fitness_for_date(fitness, cp_date, blackouts, cfg)
    checkpoint_vdot, _, _ = scenarios.project_vdot(reanchored, "2026-07-27", cp_date, cfg)
    old_t_lo, old_t_hi = zones.pace_zones(checkpoint_vdot)["T"]
    assert (old_t_lo, old_t_hi) != pytest.approx((expected_lo, expected_hi))


def test_plan_re_anchors_vdot_after_a_qualifying_blackout(tmp_path):
    # I6: a blackout long enough to detrain must lower the VDOT used to
    # prescribe sessions in subsequent weeks, and the plan must say so.
    from datetime import date, timedelta

    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    from running_analysis.config import DEFAULTS
    blackout_from = date(2026, 8, 3)
    blackout_to = blackout_from + timedelta(days=DEFAULTS.plan_blackout_detrain_days - 1)
    spec = _write_spec(data_dir, {
        "goals": [{"kind": "higher_vo2max"}],
        "constraints": {"days_per_week": 3,
                        "preferred_days": ["Tue", "Thu", "Sat"],
                        "minutes_available": {"Tue": 50, "Thu": 50, "Sat": 100},
                        "blackouts": [{"from": blackout_from.isoformat(),
                                      "to": blackout_to.isoformat()}]},
    })
    out_dir = tmp_path / "out"
    summary = cli.run_plan(data_dir, out_dir, spec, today="2026-07-27",
                           logger=lambda _m: None)
    assert summary["errors"] == 0
    text = (out_dir / "plan.md").read_text()
    assert "re-anchored" in text
    assert "detrained" in text


def test_time_budget_check_warns_when_declared_minutes_cannot_support_the_safe_ceiling(tmp_path):
    # D: feasibility's volume verdict and its "safe ceiling" note are scored
    # against a peak capped only by FITNESS (plan_peak_volume_cap_mult) --
    # not against the declared time budget, which week_builder actually
    # enforces. A tight 3-days-a-week/~25-30-min budget can only ever
    # support a small fraction of that fitness-only ceiling; the report must
    # say so explicitly rather than let the Goals table and the Progression
    # overview silently contradict each other.
    import dataclasses

    data_dir = tmp_path / "data"
    _make_higher_volume_pred_data(data_dir)
    spec = _write_spec(data_dir, {
        "target_date": "2027-07-27",
        "goals": [{"kind": "speed_target", "distance_m": 42195.0, "target_time_s": 10800.0}],
        "constraints": {"days_per_week": 3,
                        "preferred_days": ["Tue", "Thu", "Sat"],
                        "minutes_available": {"Tue": 25, "Thu": 25, "Sat": 30}},
    })
    out_dir = tmp_path / "out"
    summary = cli.run_plan(data_dir, out_dir, spec, today="2026-07-27",
                           logger=lambda _m: None)
    assert summary["errors"] == 0
    text = (out_dir / "plan.md").read_text()
    assert "Time-budget check" in text
    assert "the time budget, not fitness, is the binding constraint" in text

    overview = pd.read_csv(out_dir / "plan_overview.csv")
    realized_peak_km = overview["volume_km"].max()

    # the warning must name the SAME realized peak the overview table shows
    # -- not some other, disagreeing number
    assert f"{realized_peak_km:.1f} km/week" in text


def test_plan_init_writes_a_template_and_refuses_to_overwrite(tmp_path, capsys):
    target = tmp_path / "plan_spec.json"
    assert cli.main(["plan", "--init", "--spec", str(target)]) == 0
    assert target.is_file()
    assert "goals" in json.loads(target.read_text())
    assert cli.main(["plan", "--init", "--spec", str(target)]) == 1
    assert "already exists" in capsys.readouterr().out


def test_plan_subcommand_runs_from_main(tmp_path):
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    spec = _write_spec(data_dir, {"goals": [{"kind": "higher_vo2max"}]})
    out_dir = tmp_path / "out"
    assert cli.main(["plan", "--data-dir", str(data_dir), "--out-dir", str(out_dir),
                     "--spec", str(spec)]) == 0
    assert (out_dir / "plan.md").is_file()


# --- NEW-6/NEW-15: checkpoint options must respect the day's time budget and
# offer a readiness-appropriate alternative on a red day ---

def _profile():
    from running_analysis.athlete import AthleteProfile
    return AthleteProfile(hr_max=190.0, hr_rest=50.0, vdot=None, hr_zones={}, pace_zones={})


def _fake_checkpoint(distance_m=21097.5, is_goal_race=False):
    from running_analysis import checkpoints as checkpoints_mod
    return checkpoints_mod.Checkpoint(
        date="2026-08-01", week_index=3, distance_m=distance_m,
        predicted_time_s=6000.0, predicted_pace_s_per_km=6000.0 / (distance_m / 1000.0),
        predicted_avg_hr=None, low_time_s=5800.0, high_time_s=6200.0,
        tolerance_s=200.0, is_goal_race=is_goal_race, notes=())


def test_checkpoint_options_shrink_to_fit_the_days_time_budget():
    # NEW-6: cli._checkpoint_options used to call sessions.build_session
    # directly, bypassing week_builder._fit_to_budget -- prescribing a full
    # half marathon (21.1 km, ~94 min at an easy VDOT) on a day whose
    # declared minutes_available is only 60.
    checkpoint = _fake_checkpoint(distance_m=21097.5)
    options, warning = cli._checkpoint_options(
        checkpoint, 45.0, _profile(), cli.DEFAULTS, minutes=60.0, band="green")
    assert options[0].session.duration_s <= 60.0 * 60.0 + 1.0
    assert warning is not None and "shrunk" in warning


def test_checkpoint_options_offer_an_easier_alternative_on_red_readiness():
    # NEW-15: a red-readiness day must not leave "race a time trial" as the
    # runner's only option -- an easier/defer alternative must be offered,
    # and the time trial itself must not be the recommended choice.
    checkpoint = _fake_checkpoint(distance_m=10000.0)
    options, _ = cli._checkpoint_options(
        checkpoint, 45.0, _profile(), cli.DEFAULTS, minutes=90.0, band="red")
    assert len(options) >= 2
    assert not options[0].recommended
    assert any(o.recommended for o in options)
    assert any(o.session.kind != "checkpoint" for o in options)


def test_checkpoint_options_never_shrinks_the_goal_race():
    # A: unlike an ordinary checkpoint, the goal race is never routed through
    # week_builder._fit_to_budget -- a marathon on a day whose declared
    # minutes_available is small must still be prescribed at its full
    # distance, with a warning naming the conflict instead of a shortened
    # race.
    checkpoint = _fake_checkpoint(distance_m=21097.5, is_goal_race=True)
    options, warning = cli._checkpoint_options(
        checkpoint, 45.0, _profile(), cli.DEFAULTS, minutes=75.0, band="green")
    assert len(options) == 1
    assert options[0].session.distance_m == pytest.approx(21097.5)
    assert options[0].recommended
    assert warning is not None
    assert "shrunk" not in warning
    assert "75" in warning or "budget" in warning.lower()


def test_checkpoint_options_goal_race_stays_recommended_on_red_readiness():
    # B: readiness never un-recommends the goal race, and a red band must not
    # suggest skipping it or moving it to "a fresher day" -- there is no
    # fresher day for a fixed-date race.
    checkpoint = _fake_checkpoint(distance_m=10000.0, is_goal_race=True)
    options, warning = cli._checkpoint_options(
        checkpoint, 45.0, _profile(), cli.DEFAULTS, minutes=120.0, band="red")
    assert len(options) == 1
    assert options[0].recommended
    assert options[0].session.kind == "checkpoint"
    # the old (wrong) wording told the runner to treat the race as
    # unverified or move it to "a fresher day" -- nonsense for a fixed-date
    # event; the new wording only ever advises adjusting expectations
    assert "fresher day" not in options[0].rationale.lower()
    assert "unverified" not in options[0].rationale.lower()
    assert "adjust" in options[0].rationale.lower()


def test_checkpoint_options_on_green_readiness_recommend_the_time_trial():
    checkpoint = _fake_checkpoint(distance_m=10000.0)
    options, _ = cli._checkpoint_options(
        checkpoint, 45.0, _profile(), cli.DEFAULTS, minutes=90.0, band="green")
    assert len(options) == 1
    assert options[0].recommended
    assert options[0].session.kind == "checkpoint"
