from pathlib import Path

import numpy as np
import pandas as pd

from running_analysis import cli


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
