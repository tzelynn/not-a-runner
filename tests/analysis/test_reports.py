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


def test_write_report_renders_athlete_profile_section(tmp_path):
    results = {
        "factors": None,
        "progression": {},
        "runner_type": "endurance-leaning",
        "caveats": [],
        "chart_paths": [],
        "athlete": {
            "hr_max": 185.0,
            "hr_rest": 48.0,
            "vdot": 45.5,
            "hr_zones": {"Z1": (100.0, 120.0), "Z2": (120.0, 140.0)},
            "pace_zones": {"E": (300.0, 340.0), "T": (250.0, 260.0)},
        },
    }
    path = reports.write_report(results, tmp_path)
    text = path.read_text()
    assert "## Athlete Profile" in text
    assert "HR max: 185.0" in text
    assert "HR rest: 48.0" in text
    assert "VDOT: 45.5" in text
    assert "Z1: 100.0-120.0 bpm" in text
    assert "E: 300.0-340.0 sec/km" in text
    # Athlete Profile must render before Factors.
    assert text.index("## Athlete Profile") < text.index("## Factors")


def test_write_report_without_athlete_key_renders_no_section(tmp_path):
    results = {
        "factors": None,
        "progression": {},
        "runner_type": "unknown",
        "caveats": [],
        "chart_paths": [],
    }
    path = reports.write_report(results, tmp_path)
    text = path.read_text()
    assert "## Athlete Profile" not in text


def test_write_report_renders_current_race_predictions(tmp_path):
    from running_analysis.race_models import RacePrediction
    results = {
        "factors": None,
        "progression": {},
        "runner_type": "unknown",
        "caveats": [],
        "chart_paths": [],
        "current_races": [
            RacePrediction(5000.0, 1200.0, 1180.0, 1220.0, 240.0,
                           {"vdot": 1200.0}, "moderate", ()),
        ],
    }
    path = reports.write_report(results, tmp_path)
    text = path.read_text()
    assert "## Current Race Predictions" in text
    assert "5K" in text


def test_write_report_folds_in_current_race_caveats(tmp_path):
    from running_analysis.race_models import RacePrediction
    results = {
        "factors": None,
        "progression": {},
        "runner_type": "unknown",
        "caveats": ["Base analysis caveat."],
        "chart_paths": [],
        "current_races": [
            RacePrediction(42195.0, 12600.0, 12400.0, 12800.0, 298.6,
                           {"vdot": 12600.0}, "low",
                           ("Marathon extrapolates beyond VDOT's validated range.",)),
        ],
    }
    text = reports.write_report(results, tmp_path).read_text()
    assert "Base analysis caveat." in text
    assert "Marathon extrapolates beyond VDOT's validated range." in text
