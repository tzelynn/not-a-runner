"""Orchestration: load -> profile -> performance/load -> analysis -> report."""
from __future__ import annotations

import argparse
from dataclasses import replace
from pathlib import Path

import pandas as pd

from . import (
    loaders, athlete, performance, load, trends, factors, progression,
    reports, charts, race_fitness, race_models, pacing, scenarios, predict_reports,
)
from .config import DEFAULTS, AnalysisConfig

STANDARD_DISTANCES = [5000.0, 10000.0, 21097.5, 42195.0]

_CONF_RANK = {"insufficient": 0, "low": 1, "moderate": 2}


def _cap_confidence(pred_conf, fitness_conf):
    """A race prediction is no more trustworthy than the fitness feeding it."""
    return pred_conf if _CONF_RANK[pred_conf] <= _CONF_RANK[fitness_conf] else fitness_conf


def _snap_distance(dist_m):
    """Snap a near-standard requested distance to its canonical value."""
    for c in STANDARD_DISTANCES:
        if abs(dist_m - c) <= 0.01 * c:  # within 1%
            return c
    return dist_m


def _predict_context(activities, profile, today, cfg):
    """Shared setup: current fitness, best-effort reference, and CS fit."""
    fitness, efforts = race_fitness.estimate_fitness(activities, profile, today, cfg)
    ref = race_fitness.best_recent_effort(efforts)
    cs_fit = None
    if not efforts.empty:
        try:
            eff_list = [(float(r.distance_m), float(r.duration_s))
                        for r in efforts.itertuples()]
            cs_fit = trends.fit_critical_speed(eff_list, cfg)
        except Exception:  # noqa: BLE001
            cs_fit = None
    return fitness, ref, cs_fit


def current_race_table(fitness, ref, cs_fit, cfg=DEFAULTS, distances=None):
    if fitness.vdot is None:
        return []
    dists = distances if distances is not None else STANDARD_DISTANCES
    out = []
    for d in dists:
        p = race_models.ensemble_race_time(fitness.vdot, d, cs_fit, ref, cfg)
        capped = _cap_confidence(p.confidence, fitness.confidence)
        out.append(p if capped == p.confidence else replace(p, confidence=capped))
    return out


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
    # `today` anchors the recency window for current-race-fitness estimation
    # (see `_predict_context`).
    data_dir = Path(data_dir)
    out_dir = Path(out_dir)
    errors = 0

    activities = loaders.load_activities(data_dir)
    wellness = loaders.load_wellness(data_dir)
    streams_by_id: dict[str, "object"] = {}
    for aid, stream in loaders.iter_streams(data_dir):
        streams_by_id[aid] = stream

    profile = athlete.derive_profile(activities, wellness, cfg)
    perf_table = performance.performance_table(activities, streams_by_id, profile, cfg)

    current_races = []
    try:
        fitness, ref, cs_fit = _predict_context(activities, profile, today, cfg)
        current_races = current_race_table(fitness, ref, cs_fit, cfg)
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR current-race prediction: {exc}")
        errors += 1

    # training load
    daily_trimp: dict[str, float] = {}
    for _, row in activities.iterrows():
        try:
            aid = str(row["activity_id"])
            stream = streams_by_id.get(aid)
            if stream is None or profile.hr_max is None or profile.hr_rest is None:
                continue
            tr = load.trimp_from_stream(stream, profile.hr_max, profile.hr_rest, cfg)
            if tr is not None and row.get("start_time_local") is not None:
                day = str(row["start_time_local"])[:10]
                daily_trimp[day] = daily_trimp.get(day, 0.0) + tr
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR load for activity: {exc}")
            errors += 1

    training_load = {}
    if daily_trimp:
        daily_load = load.daily_load_series(daily_trimp)
        training_load["daily_load"] = daily_load.rename("trimp").reset_index().rename(columns={"index": "date"})
        training_load["acwr"] = load.acwr_series(daily_load).reset_index().rename(columns={"index": "date"})
        training_load["fitness_fatigue"] = load.fitness_fatigue(daily_load).reset_index().rename(columns={"index": "date"})

    prog = progression.progression_metrics(perf_table, activities, cfg)

    # runner typing from critical-speed on best short efforts (best-effort; may be insufficient)
    runner_type = "unknown"
    try:
        efforts = [
            (float(r["distance_m"]), float(r["duration_s"]))
            for _, r in activities.iterrows()
            if r.get("distance_m") and r.get("duration_s")
        ]
        cs_fit = trends.fit_critical_speed(efforts, cfg)
        if cs_fit.cs:
            ratio = (cs_fit.d_prime or 0) / cs_fit.cs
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

    caveats = [
        "Performance factors are predictive, not causal (small n, confounded wellness).",
        "ACWR and Banister fitness-fatigue are exploratory/descriptive at this data scale.",
        "temperature_c, avg_stride_length_cm, split_type are provisional export fields.",
    ]
    results = {
        "factors": factor_result,
        "progression": prog,
        "training_load": training_load,
        "runner_type": runner_type,
        "caveats": caveats,
        "chart_paths": chart_paths,
        "current_races": current_races,
        "athlete": {
            "hr_max": profile.hr_max,
            "hr_rest": profile.hr_rest,
            "vdot": profile.vdot,
            "hr_zones": profile.hr_zones,
            "pace_zones": profile.pace_zones,
        },
    }
    report = reports.write_report(results, out_dir)
    logger(f"{len(activities)} runs, {len(perf_table)} scored, {errors} errors")
    return {"runs": len(activities), "perf_scored": len(perf_table), "errors": errors, "report": str(report)}


def run_prediction(data_dir, out_dir, today, distance_m=None, target_date=None,
                   break_days=None, logger=print, cfg: AnalysisConfig = DEFAULTS) -> dict:
    data_dir = Path(data_dir)
    out_dir = Path(out_dir)
    errors = 0

    activities = loaders.load_activities(data_dir)
    wellness = loaders.load_wellness(data_dir)
    profile = athlete.derive_profile(activities, wellness, cfg)
    fitness, ref, cs_fit = _predict_context(activities, profile, today, cfg)

    results: dict = {}
    if fitness.vdot is None:
        logger("Not enough qualifying efforts to predict.")
        results["note"] = "insufficient data: no qualifying efforts to estimate current fitness"
        report = predict_reports.write_prediction_report(results, out_dir)
        return {"predictions": 0, "report": str(report), "errors": errors}

    results["fitness"] = {
        "vdot": fitness.vdot,
        "confidence": fitness.confidence,
        "n_efforts": fitness.n_efforts,
    }

    targets = [distance_m] if distance_m else list(STANDARD_DISTANCES)
    try:
        results["current_races"] = current_race_table(fitness, ref, cs_fit, cfg, targets)
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR current races: {exc}")
        errors += 1
        results["current_races"] = []

    splits = {}
    for p in results.get("current_races", []):
        try:
            splits[predict_reports.label_for(p.distance_m)] = pacing.optimized_splits(
                p.distance_m, p.central_time_s, cfg)
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR splits: {exc}")
            errors += 1
    results["splits"] = splits

    if distance_m and target_date:
        try:
            results["projection"] = scenarios.project_to_date(
                fitness, today, target_date, distance_m, cfg, cs_fit, ref)
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR projection: {exc}")
            errors += 1

    if distance_m and break_days:
        try:
            results["detrain"] = scenarios.detrain(
                fitness.vdot, break_days, distance_m, profile, cfg, cs_fit, ref)
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR detrain: {exc}")
            errors += 1

    report = predict_reports.write_prediction_report(results, out_dir)
    n = len(results.get("current_races", []))
    logger(f"predicted {n} distances, {errors} errors")
    return {"predictions": n, "report": str(report), "errors": errors}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="running_analysis")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("analyze", help="Run the full analysis and write a report.")
    p.add_argument("--data-dir", default="data")
    p.add_argument("--out-dir", default="data/analysis")

    pp = sub.add_parser("predict", help="Predict race times / projections / break effects.")
    pp.add_argument("--data-dir", default="data")
    pp.add_argument("--out-dir", default="data/analysis")
    pp.add_argument("--distance", type=float, default=None,
                    help="Target distance in km (e.g. 5, 10, 21.1, 42.2).")
    pp.add_argument("--date", default=None, help="Target date (YYYY-MM-DD) for a projection.")
    pp.add_argument("--break-days", type=int, default=None,
                    help="Days off running, for a detraining estimate.")

    args = parser.parse_args(argv)

    from datetime import date

    if args.command == "analyze":
        summary = run_analysis(args.data_dir, args.out_dir, today=date.today().isoformat())
        print(f"Report written to {summary['report']}")
        return 0

    if args.command == "predict":
        if (args.date or args.break_days) and args.distance is None:
            parser.error("--date and --break-days require --distance")
        dist_m = _snap_distance(args.distance * 1000.0) if args.distance is not None else None
        summary = run_prediction(
            args.data_dir, args.out_dir, today=date.today().isoformat(),
            distance_m=dist_m, target_date=args.date, break_days=args.break_days)
        print(f"Predictions written to {summary['report']}")
        return 0

    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
