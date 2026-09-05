"""Orchestration: load -> profile -> performance/load -> analysis -> report."""
from __future__ import annotations

import argparse
from datetime import datetime
from pathlib import Path

import pandas as pd

from . import loaders, athlete, load, trends, factors, progression, reports, charts
from . import runs, insights, html_report, norms, readouts, plan
from .config import DEFAULTS, AnalysisConfig


def _build_factor_feature_table(perf_table: pd.DataFrame, wellness: pd.DataFrame) -> pd.DataFrame:
    """Join per-run perf_index with the wellness of each run's day; returns a
    frame with a 't' datetime column, numeric wellness feature columns, and
    'perf_index'. Non-feature/id/string columns are dropped.

    Joins on a string ``date_key`` derived from both sides rather than merging
    ``perf_table``'s datetime column directly against ``wellness["date"]``,
    because the two can carry incompatible dtypes depending on how each frame
    was constructed (e.g. ``wellness`` loaded via ``loaders.load_wellness``
    parses ``date`` as ``datetime64[ns]``) and a raw dtype-mismatched merge
    raises ``ValueError``.
    """
    pt = perf_table.copy()
    pt["date_key"] = pd.to_datetime(pt["start_time_local"]).dt.strftime("%Y-%m-%d")
    wl = wellness.copy()
    wl["date_key"] = pd.to_datetime(wl["date"]).dt.strftime("%Y-%m-%d")
    merged = pt.merge(wl, on="date_key", how="left")
    feat = merged.drop(columns=[c for c in ("activity_id", "date", "date_key", "hrv_status") if c in merged.columns])
    feat = feat.rename(columns={"start_time_local": "t"})
    return feat


def run_analysis(
    data_dir, out_dir, today: str, logger=print, cfg: AnalysisConfig = DEFAULTS
) -> dict:
    # `today` is part of the documented interface; reserved for future
    # date-bounding of the analysis window (not yet used).
    data_dir = Path(data_dir)
    out_dir = Path(out_dir)
    errors = 0

    activities = loaders.load_activities(data_dir)
    wellness = loaders.load_wellness(data_dir)
    streams_by_id: dict[str, "object"] = {}
    for aid, stream in loaders.iter_streams(data_dir):
        streams_by_id[aid] = stream

    profile = athlete.derive_profile(activities, wellness, cfg)

    # one pass over the streams feeds every per-run metric
    detail = runs.run_detail_table(activities, streams_by_id, profile, cfg)
    perf_table = runs.perf_table_from_details(detail)

    # training load (best-effort; needs HR bounds and streams)
    training_load = {}
    try:
        daily_trimp = runs.daily_trimp_from_details(detail)
        if daily_trimp:
            daily_load = load.daily_load_series(daily_trimp)
            training_load["daily_load"] = daily_load.rename("trimp").reset_index().rename(columns={"index": "date"})
            training_load["acwr"] = load.acwr_series(daily_load).reset_index().rename(columns={"index": "date"})
            training_load["fitness_fatigue"] = load.fitness_fatigue(daily_load).reset_index().rename(columns={"index": "date"})
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR training load: {exc}")
        errors += 1

    prog = progression.progression_metrics(perf_table, activities, cfg)
    best_efforts = progression.best_efforts(activities, cfg)

    # runner typing from critical-speed on best short efforts (best-effort; may be insufficient)
    runner_type = "unknown"
    cs_fit = None
    try:
        efforts = [
            (float(r["distance_m"]), float(r["duration_s"]))
            for _, r in activities.iterrows()
            if r.get("distance_m") and r.get("duration_s")
        ]
        cs_fit = trends.fit_critical_speed(efforts, cfg)
        if cs_fit.cs:
            d_prime = cs_fit.d_prime or 0
            ratio = d_prime / cs_fit.cs
            if d_prime <= 0:
                # a negative intercept means the fitted efforts were not maximal,
                # so the speed/endurance split it implies is not supported
                runner_type = (
                    f"unclassified (CS={cs_fit.cs:.2f} m/s, D' negative "
                    "— efforts were not maximal)"
                )
            else:
                runner_type = "speed-leaning" if ratio > 40 else "endurance-leaning"
                runner_type += f" (CS={cs_fit.cs:.2f} m/s, confidence={cs_fit.confidence})"
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR critical speed: {exc}")
        errors += 1

    # factor attribution (best-effort; needs enough scored runs)
    factor_result = None
    if len(perf_table) >= 20:
        try:
            feat = _build_factor_feature_table(perf_table, wellness)
            factor_result = factors.attribute_factors(feat, "perf_index", "t", cfg)
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR attribution: {exc}")
            errors += 1

    chart_paths = []
    if not perf_table.empty:
        trend = prog["perf_trend"]
        s = trend.set_index("start_time_local")["perf_index"]
        chart_paths.append(
            charts.save_line_chart({"perf_index": s}, "Performance trend", "index", out_dir / "perf_trend.png")
        )

    # narrative layer (best-effort; each finding is independently optional)
    found = []
    headline = {}
    try:
        found = insights.derive_insights(
            detail, training_load, profile, wellness, cs_fit, factor_result, cfg
        )
        headline = insights.headline_stats(detail, training_load, profile, cfg)
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR insights: {exc}")
        errors += 1

    # plain-language reading of each run (never raises: pure frame arithmetic)
    run_reads = readouts.run_readouts(detail, profile, cfg)

    # the coming week, derived from everything above (best-effort: the report
    # still leads with the status panel if the plan cannot be built)
    week_plan = None
    try:
        week_plan = plan.build_week_plan(detail, training_load, profile, run_reads, cfg)
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR week plan: {exc}")
        errors += 1

    # population comparisons (only where a published distribution exists for
    # the configured age band and sex; omitted entirely otherwise)
    benchmarks = norms.profile_comparisons(profile, cfg)

    caveats = [
        "Performance factors are predictive, not causal (small n, confounded wellness).",
        "ACWR and Banister fitness-fatigue are exploratory/descriptive at this data scale.",
        "temperature_c, avg_stride_length_cm, split_type are provisional export fields.",
        "Pace zones are flat-ground targets; in heat or on hills, run the effort.",
    ]
    if benchmarks:
        caveats.append(
            "Reference distributions describe general populations, not matched "
            "cohorts of runners; each comparison carries its own caveat."
        )
    if norms.age_band(cfg.age) is None:
        caveats.append(
            "No age-banded comparison: pass --age (20-79) to place your fitness "
            "in the published distribution for your age group."
        )
    if norms.normalize_sex(cfg.sex) is None:
        caveats.append(
            "No sex-specific comparison: pass --sex M or --sex F."
        )
    results = {
        "factors": factor_result,
        "progression": prog,
        "best_efforts": best_efforts,
        "training_load": training_load,
        "runner_type": runner_type,
        "benchmarks": benchmarks,
        "caveats": caveats,
        "chart_paths": chart_paths,
        "detail": detail,
        "insights": found,
        "readouts": run_reads,
        "plan": week_plan,
        "headline": headline,
        "recent_runs": cfg.report_recent_runs,
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "athlete": {
            "hr_max": profile.hr_max,
            "hr_rest": profile.hr_rest,
            "vdot": profile.vdot,
            "hr_zones": profile.hr_zones,
            "pace_zones": profile.pace_zones,
        },
        **html_report.build_results_extras(detail),
    }
    html_path = html_report.write_html_report(results, out_dir)
    results["html_report"] = str(html_path)
    report = reports.write_report(results, out_dir, cfg)
    logger(f"{len(activities)} runs, {len(perf_table)} scored, {errors} errors")
    return {
        "runs": len(activities),
        "perf_scored": len(perf_table),
        "errors": errors,
        "report": str(report),
        "report_html": str(html_path),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="running_analysis")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("analyze", help="Run the full analysis and write a report.")
    p.add_argument("--data-dir", default="data")
    p.add_argument("--out-dir", default="data/analysis")
    p.add_argument(
        "--age",
        type=int,
        default=None,
        help="Age in years; unlocks the age-banded reference distributions.",
    )
    p.add_argument(
        "--sex",
        choices=["M", "F", "m", "f"],
        default=DEFAULTS.sex,
        help="Sex; selects the TRIMP coefficients and the reference distributions.",
    )
    args = parser.parse_args(argv)

    from dataclasses import replace
    from datetime import date

    cfg = replace(DEFAULTS, age=args.age, sex=args.sex.upper())
    summary = run_analysis(
        args.data_dir, args.out_dir, today=date.today().isoformat(), cfg=cfg
    )
    print(f"HTML report written to {summary['report_html']}")
    print(f"Markdown report written to {summary['report']}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
