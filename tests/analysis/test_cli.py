import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pandas as pd

from running_analysis import cli
from running_analysis.config import DEFAULTS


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


def _analyse(tmp_path, cfg=None, data=None):
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    if data is None:
        _make_data(data_dir)
    kwargs = {"cfg": cfg} if cfg is not None else {}
    payload = cli.run_analysis(
        data_dir, out_dir, today="2026-01-15", logger=lambda *a: None, **kwargs
    )
    return payload, out_dir


def _comparisons(payload):
    return payload["details"]["comparisons"]


def test_run_analysis_writes_the_dashboard_and_is_rerunnable(tmp_path):
    payload, out_dir = _analyse(tmp_path)
    assert payload["summary"] == {"runs": 2, "scored": 2, "errors": 0}
    written = json.loads((out_dir / "dashboard.json").read_text())
    assert written == payload
    # the dashboard is the only output: no report, no companion files
    assert sorted(p.name for p in out_dir.iterdir()) == ["dashboard.json"]
    again = cli.run_analysis(
        tmp_path / "data", out_dir, today="2026-01-15", logger=lambda *a: None
    )
    assert again["summary"]["runs"] == 2


def test_every_run_carries_its_metrics_and_a_trace(tmp_path):
    payload, _ = _analyse(tmp_path)
    assert len(payload["runs"]) == 2
    newest = payload["recent_runs"][0]
    assert newest["date"] == "2026-01-08"  # newest first
    terms = {m["term"] for m in newest["metrics"]}
    assert {"ef", "decoupling", "hr_drift", "gap"} <= terms
    trace = newest["trace"]
    assert len(trace["t_s"]) == len(trace["pace_s_per_km"]) == len(trace["hr"]) > 10
    assert trace["hr"][0] == 150.0


def test_run_analysis_reports_a_negative_d_prime_as_unclassified(tmp_path):
    # Sub-maximal efforts fit a distance-time line with a negative intercept,
    # which is not a physiological D'; the runner type must not be asserted.
    data_dir = tmp_path / "data"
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

    payload, _ = _analyse(tmp_path, data=data_dir)
    text = json.dumps(payload)
    assert "unclassified" in payload["details"]["runner_type"]["text"]
    assert "D' negative" in payload["details"]["runner_type"]["text"]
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

    cfg = dataclasses.replace(DEFAULTS, age=42, sex="F")
    payload, _ = _analyse(tmp_path, cfg=cfg)
    comparisons = _comparisons(payload)
    cohorts = " ".join(c["cohort"] for c in comparisons)
    sources = " ".join(c["source"] for c in comparisons)
    # the fixture has no effort over 1500 m, so there is no VDOT to place; the
    # age- and sex-keyed heart-rate distributions are still built
    assert "adults aged 42" in cohorts
    assert "women of all ages" in cohorts
    assert "Tanaka" in sources and "Quer" in sources  # citations travel along
    for comp in comparisons:
        # a percentile never ships without its direction
        assert comp["verdict"] and comp["direction_phrase"] and comp["caveat"]
    assert any("not matched cohorts of runners" in c for c in payload["caveats"])


def test_run_analysis_places_a_vdot_against_its_age_band(tmp_path):
    import dataclasses

    from running_analysis.config import DEFAULTS

    data_dir = tmp_path / "data"
    _make_data(data_dir)
    # a 5 km effort gives derive_profile something to compute a VDOT from
    activities = pd.read_csv(data_dir / "activities.csv")
    activities.loc[0, "distance_m"] = 5000.0
    activities.loc[0, "duration_s"] = 1500.0
    activities.to_csv(data_dir / "activities.csv", index=False)
    cfg = dataclasses.replace(DEFAULTS, age=42, sex="F")
    payload, _ = _analyse(tmp_path, cfg=cfg, data=data_dir)
    vdot = next(c for c in _comparisons(payload) if c["metric"] == "vdot")
    assert "women aged 40–49" in vdot["cohort"]
    assert "Kaminsky" in vdot["source"]
    assert vdot["percentiles"]["50"] == 26.7


def test_run_analysis_names_what_is_missing_without_an_age(tmp_path):
    payload, _ = _analyse(tmp_path)
    cohorts = [c["cohort"] for c in _comparisons(payload)]
    # the sex-only distribution still renders; the age-banded ones cannot
    assert any("men of all ages" in c for c in cohorts)
    assert not any("aged" in c for c in cohorts)
    assert any("pass --age (20-79)" in c for c in payload["caveats"])


def test_run_analysis_omits_comparisons_entirely_when_sex_is_unreadable(tmp_path):
    import dataclasses

    from running_analysis.config import DEFAULTS

    cfg = dataclasses.replace(DEFAULTS, age=None, sex="unspecified")
    payload, _ = _analyse(tmp_path, cfg=cfg)
    assert _comparisons(payload) == []
    assert any("pass --sex M or --sex F" in c for c in payload["caveats"])


def test_main_accepts_age_and_sex_flags(tmp_path, capsys):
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
    payload = json.loads((out_dir / "dashboard.json").read_text())
    cohorts = " ".join(c["cohort"] for c in _comparisons(payload))
    assert "adults aged 38" in cohorts
    assert "women of all ages" in cohorts
    # one line, naming the file
    out = capsys.readouterr().out.strip().splitlines()
    assert len(out) == 1 and "dashboard.json" in out[0]


def test_every_term_the_payload_uses_is_glossed_with_a_direction(tmp_path):
    from running_analysis import glossary

    payload, _ = _analyse(tmp_path)
    used = {m["term"] for r in payload["runs"] for m in r["metrics"]}
    assert used
    for key in used:
        entry = payload["glossary"][key]
        term = glossary.term(key)
        assert entry["definition"] == term.definition
        assert entry["direction_phrase"] == glossary.direction_phrase(term.direction)
        assert entry["improve"] == term.improve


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
    payload, _ = _analyse(tmp_path)
    # both fixture runs sit in Z3 throughout, so both read as grey-zone runs
    verdicts = [r["verdict"] for r in payload["recent_runs"]]
    assert verdicts == ["Stuck in the moderate middle"] * 2
    for run in payload["recent_runs"]:
        assert run["summary"] and run["advice"]
    # the repeated advice is collapsed into one change, linked to both runs
    change = next(c for c in payload["week"]["changes"] if c["key"] == "intensity")
    assert change["because"].startswith("2 of your last 2 runs")
    assert sorted(change["run_ids"]) == ["1", "2"]


def test_run_analysis_carries_the_zones_and_the_vdot_gloss(tmp_path):
    data_dir = tmp_path / "data"
    _make_data(data_dir)
    _add_long_run(data_dir)
    payload, _ = _analyse(tmp_path, data=data_dir)
    zones = payload["trends"]["zones"]
    assert {z["zone"] for z in zones["pace"]} >= {"E", "T", "I"}
    for zone in zones["pace"]:
        assert zone["fast_s"] < zone["slow_s"] and "/km" in zone["label"]
    vdot = payload["glossary"]["vdot"]
    assert "threshold pace" in vdot["improve"]
    assert "Daniels" in vdot["definition"] + vdot["source"]


def test_a_threshold_that_cannot_be_used_is_reported(tmp_path):
    payload, _ = _analyse(tmp_path, cfg=replace(DEFAULTS, hr_threshold=219.0))
    assert any('219 bpm was not used' in c for c in payload['caveats'])
    assert payload['details']['athlete']['hr_threshold'] is None
