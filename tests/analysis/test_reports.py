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


def test_write_report_renders_training_load_section(tmp_path):
    results = {
        "factors": None,
        "progression": {},
        "training_load": {
            "acwr": pd.DataFrame({"acute": [1.0], "chronic": [1.0], "acwr": [1.0]}),
            "daily_load": pd.DataFrame({"date": ["2026-01-01"], "trimp": [50.0]}),
        },
        "runner_type": "unknown",
        "caveats": [],
        "chart_paths": [],
    }
    path = reports.write_report(results, tmp_path)
    text = path.read_text()
    assert "## Training Load" in text
    assert "### acwr" in text and "### daily_load" in text
    assert (tmp_path / "training_load_acwr.csv").exists()
    assert (tmp_path / "training_load_daily_load.csv").exists()
    # Training Load must appear after Progression and before Caveats.
    assert text.index("## Progression") < text.index("## Training Load") < text.index("## Caveats")
