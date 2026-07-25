"""Orchestration: load -> profile -> performance/load -> analysis -> report."""
from __future__ import annotations

import argparse
from dataclasses import replace
from datetime import date
from pathlib import Path

import pandas as pd

from . import (
    loaders, athlete, performance, load, trends, factors, progression,
    reports, charts, race_fitness, race_models, pacing, scenarios, predict_reports,
    plan_spec, goals as goals_mod, feasibility, periodization, sessions,
    week_builder, readiness, day_options, checkpoints, plan_reports, efficiency,
)
from .config import DEFAULTS, STANDARD_DISTANCES, AnalysisConfig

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


def _plan_weekly_load(activities, streams_by_id, profile, cfg):
    """Daily TRIMP series for the readiness ACWR component; empty on thin data."""
    daily: dict[str, float] = {}
    if profile.hr_max is None or profile.hr_rest is None:
        return pd.Series(dtype=float)
    for _, row in activities.iterrows():
        stream = streams_by_id.get(str(row.get("activity_id")))
        if stream is None or row.get("start_time_local") is None:
            continue
        trimp = load.trimp_from_stream(stream, profile.hr_max, profile.hr_rest, cfg)
        if trimp is None:
            continue
        day = str(row["start_time_local"])[:10]
        daily[day] = daily.get(day, 0.0) + trimp
    return load.daily_load_series(daily) if daily else pd.Series(dtype=float)


def _plan_attribution(activities, wellness, streams_by_id, profile, cfg, logger):
    """Factor attribution for readiness personalization; None when unavailable."""
    try:
        perf_table = performance.performance_table(activities, streams_by_id, profile, cfg)
        if len(perf_table) < 20:
            return None
        feat = _build_factor_feature_table(perf_table, wellness)
        return factors.attribute_factors(feat, "perf_index", "t", cfg)
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR attribution for readiness: {exc}")
        return None


def _progress_trend(activities, streams_by_id, profile, cfg):
    """EF + submaximal HR fraction per run, for goals with no numeric target."""
    if profile.hr_max is None or profile.hr_rest is None:
        return pd.DataFrame(columns=["date", "efficiency_factor", "submax_hr_frac"])
    reserve = profile.hr_max - profile.hr_rest
    rows = []
    for _, row in activities.iterrows():
        if row.get("start_time_local") is None:
            continue
        # EF needs a stream; the submaximal-HR fraction does not, so a run with
        # no stream still contributes the HR half of the trend.
        stream = streams_by_id.get(str(row.get("activity_id")))
        ef = None if stream is None else efficiency.efficiency_factor(stream, cfg)
        avg_hr = row.get("avg_hr")
        frac = (None if avg_hr is None or pd.isna(avg_hr) or reserve <= 0
                else (float(avg_hr) - profile.hr_rest) / reserve)
        if ef is None and frac is None:
            continue
        rows.append({"date": str(row["start_time_local"])[:10],
                     "efficiency_factor": ef, "submax_hr_frac": frac})
    frame = pd.DataFrame(rows, columns=["date", "efficiency_factor", "submax_hr_frac"])
    return frame.sort_values("date").reset_index(drop=True)


def run_plan(data_dir, out_dir, spec_path, today, logger=print,
             cfg: AnalysisConfig = DEFAULTS) -> dict:
    """Generate a training plan. Raises PlanSpecError for a bad/missing spec."""
    from datetime import timedelta

    data_dir = Path(data_dir)
    out_dir = Path(out_dir)
    errors = 0

    spec = plan_spec.load_plan_spec(spec_path)   # deliberately not caught
    blackouts = plan_spec.blackout_dates(spec.constraints)

    activities = loaders.load_activities(data_dir)
    wellness = loaders.load_wellness(data_dir)
    streams_by_id = dict(loaders.iter_streams(data_dir))
    profile = athlete.derive_profile(activities, wellness, cfg)

    fitness, ref, cs_fit = _predict_context(activities, profile, today, cfg)
    vdot = fitness.vdot
    pace_source = f"current fitness (VDOT {vdot:.1f})" if vdot is not None else None
    if vdot is None and profile.vdot is not None:
        vdot = profile.vdot
        pace_source = f"all-time best VDOT {vdot:.1f} (no recent qualifying efforts)"
    if vdot is None:
        pace_source = "duration and effort only (no fitness estimate)"

    results: dict = {
        "fitness": {"vdot": fitness.vdot, "confidence": fitness.confidence,
                    "n_efforts": fitness.n_efforts},
        "pace_source": pace_source,
        "horizon_days": cfg.plan_detail_horizon_days,
    }
    warnings: list[str] = []

    current_weekly_m = periodization.recent_weekly_m(activities, today, cfg)

    # Goals -> emphasis + feasibility
    emphasis, conflict_warnings = goals_mod.blend_emphasis(list(spec.goals), cfg)
    warnings.extend(conflict_warnings)
    results["emphasis"] = emphasis

    goal_entries = []
    peak_target_m = None
    for goal in spec.goals:
        try:
            target = goals_mod.required_fitness(goal, fitness.vdot, profile, cfg)
            verdict = feasibility.assess(target, fitness, today, spec.target_date,
                                         current_weekly_m, cfg)
            goal_entries.append({"goal": goal, "target": target,
                                 "feasibility": verdict})
            if target.required_peak_weekly_m:
                peak_target_m = max(peak_target_m or 0.0, target.required_peak_weekly_m)
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR goal {goal.kind}: {exc}")
            errors += 1
    results["goals"] = goal_entries

    # Phases and volume
    horizon = feasibility.horizon_weeks(today, spec.target_date, cfg)
    phases, phase_warnings = periodization.build_phases(horizon, cfg)
    warnings.extend(phase_warnings)
    volumes, volume_warnings = periodization.weekly_volumes(
        current_weekly_m, peak_target_m, phases, cfg)
    warnings.extend(volume_warnings)

    # Weeks
    primary_long_race = any(
        e["target"].kind == "speed_target" and (e["target"].distance_m or 0) > 21097.5
        for e in goal_entries)
    weeks = []
    start = week_builder.week_start_for(today)
    index = 1
    week_volumes = iter(volumes)
    for phase in phases:
        for _ in range(phase.weeks):
            volume_m = next(week_volumes, volumes[-1] if volumes else 0.0)
            try:
                week = week_builder.build_week(
                    index, phase, volume_m, emphasis, spec.constraints, vdot,
                    profile, start, blackouts, cfg, mp_tail=primary_long_race)
                weeks.append(week)
                warnings.extend(week.warnings)
            except Exception as exc:  # noqa: BLE001
                logger(f"ERROR building week {index}: {exc}")
                errors += 1
            start = start + timedelta(days=7)
            index += 1
    results["weeks"] = weeks
    results["plan_weeks"] = len(weeks)

    # Readiness
    try:
        daily_load = _plan_weekly_load(activities, streams_by_id, profile, cfg)
        attribution = _plan_attribution(activities, wellness, streams_by_id,
                                        profile, cfg, logger)
        results["readiness"] = readiness.readiness_score(
            wellness, daily_load, today, activities=activities, profile=profile,
            attribution=attribution, cfg=cfg)
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR readiness: {exc}")
        errors += 1
        results["readiness"] = None

    # Detail for the next N days
    horizon_end = date.fromisoformat(str(today)) + timedelta(
        days=cfg.plan_detail_horizon_days)
    detail = []
    ready = results.get("readiness") or readiness.Readiness(None, "unknown", (),
                                                           "default", ())
    for week in weeks:
        for day in week.days:
            day_date = date.fromisoformat(day.date)
            if not (date.fromisoformat(str(today)) <= day_date <= horizon_end):
                continue
            try:
                options = day_options.options_for(day, ready, vdot, profile, cfg)
            except Exception as exc:  # noqa: BLE001
                logger(f"ERROR options for {day.date}: {exc}")
                errors += 1
                continue
            detail.append({"date": day.date, "weekday": day.weekday,
                           "options": options})
    results["detail"] = detail

    # Checkpoints, against the primary goal
    if goal_entries:
        try:
            results["checkpoints"] = checkpoints.schedule_checkpoints(
                weeks, goal_entries[0]["target"], fitness, today, profile,
                spec.target_date, cs_fit, ref, cfg)
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR checkpoints: {exc}")
            errors += 1

    # Volume chart
    chart_paths = []
    if weeks:
        try:
            series = pd.Series({w.index: w.volume_m / 1000.0 for w in weeks})
            chart_paths.append(str(charts.save_line_chart(
                {"weekly_km": series}, "Planned weekly volume", "km",
                out_dir / "plan_volume.png")))
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR volume chart: {exc}")
            errors += 1
    results["chart_paths"] = chart_paths

    # Tracked-metric trend for any goal with no numeric target to score against.
    if any(e["feasibility"].verdict == "not_applicable" for e in goal_entries):
        try:
            results["progress"] = _progress_trend(activities, streams_by_id,
                                                  profile, cfg)
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR progress trend: {exc}")
            errors += 1

    results["warnings"] = warnings
    if not weeks:
        results["note"] = "insufficient data or constraints to build a plan"

    report = plan_reports.write_plan_report(results, out_dir, cfg)
    logger(f"plan: {len(weeks)} weeks, {len(detail)} detailed days, {errors} errors")
    return {"weeks": len(weeks), "report": str(report), "errors": errors}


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

    pl = sub.add_parser("plan", help="Generate an adaptive training plan.")
    pl.add_argument("--data-dir", default="data")
    pl.add_argument("--out-dir", default="data/analysis")
    pl.add_argument("--spec", default="data/plan_spec.json",
                    help="Path to the goal/constraints JSON spec.")
    pl.add_argument("--init", action="store_true",
                    help="Write a commented template spec and exit.")

    args = parser.parse_args(argv)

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

    if args.command == "plan":
        if args.init:
            try:
                path = plan_spec.write_template(args.spec)
            except plan_spec.PlanSpecError as exc:
                print(str(exc))
                return 1
            print(f"Template spec written to {path}; edit it, then re-run `plan`.")
            return 0
        try:
            summary = run_plan(args.data_dir, args.out_dir, args.spec,
                               today=date.today().isoformat())
        except plan_spec.PlanSpecError as exc:
            print(f"Invalid plan spec: {exc}")
            return 1
        print(f"Plan written to {summary['report']}")
        return 0

    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
