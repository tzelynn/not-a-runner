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
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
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
    checkpoints_df = pd.read_csv(out_dir / "plan_checkpoints.csv")
    assert not checkpoints_df["is_goal_race"].any()
    assert "2026-01-01" not in set(checkpoints_df["date"])


def test_plan_reconciles_a_checkpoint_day_with_its_detail_entry(tmp_path):
    # I5: a day that is both a scheduled checkpoint and inside the 14-day
    # detail window must show ONE session (the checkpoint), not the week's
    # ordinary quality session alongside a conflicting time-trial mention.
    import dataclasses
    from running_analysis.config import DEFAULTS

    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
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
