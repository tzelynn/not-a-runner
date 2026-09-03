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


def test_run_analysis_writes_the_html_report(tmp_path):
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _make_data(data_dir)
    summary = cli.run_analysis(
        data_dir, out_dir, today="2026-01-15", logger=lambda *a: None
    )
    html_path = Path(summary["report_html"])
    assert html_path.name == "report.html"
    page = html_path.read_text()
    assert page.startswith("<!doctype html>")
    assert "<h2>Recent runs</h2>" in page
    assert "<h2>Athlete profile and zones</h2>" in page
    # the markdown twin links to it
    assert "report.html" in Path(summary["report"]).read_text()


def test_run_analysis_writes_the_per_run_detail_csv(tmp_path):
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _make_data(data_dir)
    cli.run_analysis(
        data_dir, out_dir, today="2026-01-15", logger=lambda *a: None
    )
    detail = pd.read_csv(out_dir / "run_detail.csv")
    assert len(detail) == 2
    # the previously unwired efficiency + pacing metrics now reach the report
    columns = ("ef", "decoupling_pct", "hr_drift_pct", "pacing", "gap_pace_s_per_km")
    for column in columns:
        assert column in detail.columns
    assert detail["ef"].notna().all()


def test_run_analysis_reports_a_negative_d_prime_as_unclassified(tmp_path):
    # Sub-maximal efforts fit a distance-time line with a negative intercept,
    # which is not a physiological D'; the runner type must not be asserted.
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _make_data(data_dir)
    pd.DataFrame(
        {
            "activity_id": ["1", "2"],
            "start_time_local": ["2026-01-01 07:00:00", "2026-01-08 07:00:00"],
            "activity_type": ["running", "running"],
            "distance_m": [1000.0, 3000.0],  # slope 10 m/s, intercept -1000 m
            "duration_s": [200.0, 400.0],
            "avg_speed_mps": [5.0, 7.5],
            "avg_hr": [150.0, 150.0],
            "max_hr": [180.0, 182.0],
            "temperature_c": [10.0, 12.0],
        }
    ).to_csv(data_dir / "activities.csv", index=False)

    summary = cli.run_analysis(
        data_dir, out_dir, today="2026-01-15", logger=lambda *a: None
    )
    text = Path(summary["report"]).read_text()
    assert "unclassified" in text
    assert "D' negative" in text
    assert "endurance-leaning" not in text and "speed-leaning" not in text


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
