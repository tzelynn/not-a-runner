import pandas as pd

from running_analysis import reports


def test_write_report_creates_md_and_csvs(tmp_path):
    results = {
        "factors": None,
        "progression": {"perf_trend": pd.DataFrame({"perf_index": [1.0, 1.1]})},
        "runner_type": "endurance-leaning",
        "caveats": ["ACWR is exploratory."],
        "chart_paths": [],
    }
    path = reports.write_report(results, tmp_path)
    assert path.name == "report.md"
    text = path.read_text()
    assert "## Progression" in text and "## Caveats" in text
    assert "endurance-leaning" in text
    assert (tmp_path / "progression_perf_trend.csv").exists()
