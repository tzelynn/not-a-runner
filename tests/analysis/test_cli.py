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
    assert "Your Paces and Zones" in Path(summary["report"]).read_text()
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
    assert "<h2>Your week</h2>" in page
    assert "<h2>What your recent runs said</h2>" in page
    assert "<h2>Your paces and zones</h2>" in page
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


def test_run_analysis_benchmarks_the_profile_when_age_and_sex_are_known(tmp_path):
    import dataclasses

    from running_analysis.config import DEFAULTS

    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _make_data(data_dir)
    cfg = dataclasses.replace(DEFAULTS, age=42, sex="F")
    cli.run_analysis(
        data_dir, out_dir, today="2026-01-15", logger=lambda *a: None, cfg=cfg
    )
    md = (out_dir / "report.md").read_text()
    page = (out_dir / "report.html").read_text()
    assert "## How You Compare" in md and "How you compare" in page
    # the fixture has no effort over 1500 m, so there is no VDOT to place; the
    # age- and sex-keyed heart-rate distributions are still built
    assert "adults aged 42" in md and "adults aged 42" in page
    assert "women of all ages" in md and "women of all ages" in page
    assert 'class="ch-strip-outer"' in page
    assert "Tanaka" in md and "Quer" in md  # citations travel with the numbers
    assert "not matched cohorts of runners" in md


def test_run_analysis_places_a_vdot_against_its_age_band(tmp_path):
    import dataclasses

    from running_analysis.config import DEFAULTS

    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _make_data(data_dir)
    # a 5 km effort gives derive_profile something to compute a VDOT from
    activities = pd.read_csv(data_dir / "activities.csv")
    activities.loc[0, "distance_m"] = 5000.0
    activities.loc[0, "duration_s"] = 1500.0
    activities.to_csv(data_dir / "activities.csv", index=False)
    cfg = dataclasses.replace(DEFAULTS, age=42, sex="F")
    cli.run_analysis(
        data_dir, out_dir, today="2026-01-15", logger=lambda *a: None, cfg=cfg
    )
    md = (out_dir / "report.md").read_text()
    assert "women aged 40–49" in md
    assert "Kaminsky" in md
    assert "| 50th percentile | 26.7 |" in md


def test_run_analysis_names_what_is_missing_without_an_age(tmp_path):
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _make_data(data_dir)
    cli.run_analysis(data_dir, out_dir, today="2026-01-15", logger=lambda *a: None)
    md = (out_dir / "report.md").read_text()
    # the sex-only distribution still renders; the age-banded ones cannot
    assert "men of all ages" in md
    assert "aged" not in md.split("## What the Terms Mean")[0]
    assert "pass --age (20-79)" in md
    assert "re-run with `--age`" in md


def test_run_analysis_omits_the_section_entirely_when_sex_is_unreadable(tmp_path):
    import dataclasses

    from running_analysis.config import DEFAULTS

    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _make_data(data_dir)
    cfg = dataclasses.replace(DEFAULTS, age=None, sex="unspecified")
    cli.run_analysis(
        data_dir, out_dir, today="2026-01-15", logger=lambda *a: None, cfg=cfg
    )
    md = (out_dir / "report.md").read_text()
    assert "percentile" not in md.split("## What the Terms Mean")[0]
    assert "pass --sex M or --sex F" in md


def test_main_accepts_age_and_sex_flags(tmp_path):
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _make_data(data_dir)
    code = cli.main(
        [
            "analyze",
            "--data-dir",
            str(data_dir),
            "--out-dir",
            str(out_dir),
            "--age",
            "38",
            "--sex",
            "f",
        ]
    )
    assert code == 0
    md = (out_dir / "report.md").read_text()
    assert "adults aged 38" in md
    assert "women of all ages" in md


def test_run_analysis_still_writes_a_glossary_for_every_term(tmp_path):
    from running_analysis import glossary

    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _make_data(data_dir)
    cli.run_analysis(data_dir, out_dir, today="2026-01-15", logger=lambda *a: None)
    md = (out_dir / "report.md").read_text()
    for term in glossary.entries():
        assert term.definition in md


def _add_long_run(data_dir: Path):
    """Append a 3 km effort, which is long enough to score a VDOT."""
    n = 900
    t = np.arange(n)
    pd.DataFrame(
        {
            "elapsed_s": t,
            "distance_m": t * 3.3,
            "altitude_m": np.zeros(n),
            "hr": np.full(n, 165.0),
        }
    ).to_csv(data_dir / "activity_streams" / "3.csv", index=False)
    activities = pd.read_csv(data_dir / "activities.csv")
    activities.loc[len(activities)] = {
        "activity_id": "3",
        "start_time_local": "2026-01-12 07:00:00",
        "activity_type": "running",
        "distance_m": 2970.0,
        "duration_s": 900.0,
        "avg_speed_mps": 3.3,
        "avg_hr": 165.0,
        "max_hr": 184.0,
        "temperature_c": 11.0,
    }
    activities.to_csv(data_dir / "activities.csv", index=False)


def test_run_analysis_reads_every_run_in_plain_language(tmp_path):
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _make_data(data_dir)
    cli.run_analysis(data_dir, out_dir, today="2026-01-15", logger=lambda *a: None)
    md = (out_dir / "report.md").read_text()
    html = (out_dir / "report.html").read_text()
    # the reading table replaces the raw one, which moves behind its own heading
    assert "| Session | vs recent form | What it says |" in md
    assert "### What to Change" in md
    assert "### The Numbers Behind Them" in md
    assert "Show the underlying numbers for these runs" in html
    # both fixture runs sit in Z3 throughout, so both read as grey-zone runs
    table = md.split("## What Your Recent Runs Said")[1].split(
        "### The Numbers Behind Them"
    )[0]
    assert table.count("**Stuck in the moderate middle**") == 2
    # and the repeated advice is collapsed into one line, in the plan at the top
    assert "- **Stuck in the moderate middle** (2 of your recent runs) —" in md
    assert md.index("### What to Change") < md.index("## What Your Recent Runs Said")


def test_run_analysis_tells_the_athlete_how_to_raise_vdot(tmp_path):
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _make_data(data_dir)
    _add_long_run(data_dir)
    cli.run_analysis(data_dir, out_dir, today="2026-01-15", logger=lambda *a: None)
    for name in ("report.md", "report.html"):
        text = (out_dir / name).read_text()
        assert "VDOT is the number every pace zone below is cut from." in text
        assert "threshold pace" in text
        assert "Daniels" in text


def test_run_analysis_says_which_way_is_better_for_every_glossary_term(tmp_path):
    from running_analysis import glossary

    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _make_data(data_dir)
    cli.run_analysis(data_dir, out_dir, today="2026-01-15", logger=lambda *a: None)
    md = (out_dir / "report.md").read_text()
    for term in glossary.entries():
        assert f"_({glossary.direction_phrase(term.direction)})_" in md
        assert term.improve in md, term.key
