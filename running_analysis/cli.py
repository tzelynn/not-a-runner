"""Orchestration: load -> profile -> performance/load -> analysis -> report."""
from __future__ import annotations

import argparse
import re
from dataclasses import replace
from datetime import date
from pathlib import Path

import pandas as pd

from . import (
    loaders, athlete, performance, load, trends, factors, progression,
    reports, charts, race_fitness, race_models, pacing, scenarios, predict_reports,
    plan_spec, goals as goals_mod, feasibility, periodization,
    week_builder, readiness, day_options, checkpoints, plan_reports, efficiency,
    sessions as sessions_mod,
)
from .config import DEFAULTS, STANDARD_DISTANCES, AnalysisConfig

_CONF_RANK = {"insufficient": 0, "low": 1, "moderate": 2}

_WEEK_WARNING_RE = re.compile(r"^Week (\d+): (.*)$", re.DOTALL)

# J: below this many affected weeks, list them individually ("Weeks 1, 2, 3")
# -- readable, and matches established behaviour/tests for a handful of
# weeks. At or above it, collapse contiguous runs into ranges ("Weeks
# 4-52") instead, since a 52-week plan sharing one cause otherwise renders
# as a ~250-character wall of comma-separated week numbers.
_WEEK_LIST_MAX_ITEMS = 4


def _format_weeks_label(weeks: list[int]) -> str:
    if len(weeks) == 1:
        return f"Week {weeks[0]}"
    if len(weeks) <= _WEEK_LIST_MAX_ITEMS:
        return "Weeks " + ", ".join(str(w) for w in weeks)
    ranges: list[tuple[int, int]] = []
    start = prev = weeks[0]
    for week_n in weeks[1:]:
        if week_n == prev + 1:
            prev = week_n
            continue
        ranges.append((start, prev))
        start = prev = week_n
    ranges.append((start, prev))
    parts = [str(a) if a == b else f"{a}-{b}" for a, b in ranges]
    return "Weeks " + ", ".join(parts)


def _dedupe_warnings(warnings: list[str]) -> list[str]:
    """Collapse repeated per-week warnings into one line naming every
    affected week, instead of restating the identical cause once per week.

    NEW-10: warnings used to be de-duplicated AFTER each was prefixed with
    its week number ("Week N: ..."), which makes every repeat unique by
    construction and silently defeats the whole point of de-duplication --
    measured at 876 warning lines across 30 plans, 451 collapsible, 0
    actually removed. Group by the message BODY (the part after "Week N: ")
    and list the affected weeks together instead, e.g. "Weeks 3, 7, 11: ...".
    The week attribution itself was a genuine improvement and is kept --
    just collapsed across weeks instead of repeated once per week. Warnings
    with no week prefix (phase/volume/goal-conflict/checkpoint warnings)
    are still de-duplicated by exact match, preserving first-seen order.
    """
    order: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    weeks_by_body: dict[str, list[int]] = {}
    for warning in warnings:
        match = _WEEK_WARNING_RE.match(warning)
        key = ("plain", warning) if match is None else ("week", match.group(2))
        if key not in seen:
            seen.add(key)
            order.append(key)
        if match is not None:
            bucket = weeks_by_body.setdefault(match.group(2), [])
            week_n = int(match.group(1))
            if week_n not in bucket:
                bucket.append(week_n)

    out: list[str] = []
    for kind, payload in order:
        if kind == "plain":
            out.append(payload)
            continue
        weeks = sorted(weeks_by_body[payload])
        out.append(f"{_format_weeks_label(weeks)}: {payload}")
    return out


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


def _checkpoint_options(checkpoint, vdot, profile, cfg, minutes, band):
    """Present a scheduled checkpoint as that day's session (I5): a runner
    must never see the week's ordinary quality session AND an unrelated
    time-trial prescription for the very same date.

    NEW-6: built through `week_builder._fit_to_budget`, the same as every
    other session in the plan -- calling `sessions.build_session` directly
    let a checkpoint (e.g. a half marathon) get prescribed at its full
    distance regardless of how little time that day's `minutes_available`
    declares, which is exactly the kind of overrun every other session in
    the plan is already protected against.

    NEW-15: a red-readiness day must not leave "race a time trial" as the
    runner's only instruction -- offer an easier/defer alternative too,
    consistent with how `day_options.options_for` treats a red band.

    C: the session's pace band is derived from THIS checkpoint's own
    `predicted_pace_s_per_km` (+/- a pace tolerance converted from
    `tolerance_s` over the checkpoint's own distance), not a Daniels zone --
    otherwise the same page can prescribe a band the checkpoint's own
    forecast guarantees a "miss" against.

    A/B: the goal race is never routed through the day's time-budget shrink,
    and never demoted with `recommended=False` -- unlike an ordinary
    checkpoint, its date is fixed and there is no "fresher day" to move a
    race to.
    """
    label = "Goal race" if checkpoint.is_goal_race else "Scheduled checkpoint"
    rationale = (f"{label}: time trial at {checkpoint.distance_m / 1000:.1f} km, "
                "the plan's forecast for this date.")
    pace_tolerance_s_per_km = (
        checkpoint.tolerance_s / (checkpoint.distance_m / 1000.0)
        if checkpoint.distance_m else None)

    if checkpoint.is_goal_race:
        # A: a race is not a training day -- it is not shortened to fit
        # whatever `minutes_available` happens to be declared for its date.
        session = sessions_mod.build_session(
            "checkpoint", checkpoint.distance_m, vdot, profile, cfg,
            predicted_pace_s_per_km=checkpoint.predicted_pace_s_per_km,
            pace_tolerance_s_per_km=pace_tolerance_s_per_km)
        warning = None
        if minutes and session.duration_s > minutes * 60.0:
            warning = (
                f"Goal race on {checkpoint.date} ({checkpoint.distance_m / 1000:.1f} km, "
                f"predicted {session.duration_s / 60:.0f} min) exceeds the "
                f"{minutes:.0f}-minute budget declared for this day; a race is "
                "never shortened to fit a training day's time budget -- clear "
                "the time for it, or correct minutes_available for this date.")
        # B: readiness never un-recommends the goal race, and a red band gets
        # an expectations note instead of the "run easy / defer" alternative
        # offered to an ordinary checkpoint (there is no fresher day to move
        # a fixed-date race to).
        if band == "red":
            rationale += (
                " Readiness is low today; if that holds on race morning, "
                "adjust expectations toward the slower end of the predicted "
                "range rather than skipping the race.")
        return [day_options.SessionOption("A", session, rationale, True)], warning

    session, warning = week_builder._fit_to_budget(
        "checkpoint", checkpoint.distance_m, minutes, vdot, profile, cfg,
        predicted_pace_s_per_km=checkpoint.predicted_pace_s_per_km,
        pace_tolerance_s_per_km=pace_tolerance_s_per_km)
    recommended = band != "red"
    options = [day_options.SessionOption("A", session, rationale, recommended)]
    if band == "red":
        easier_target = checkpoint.distance_m * cfg.plan_easier_volume_frac
        easier_session, easier_warning = week_builder._fit_to_budget(
            "easy", easier_target, minutes, vdot, profile, cfg)
        options.append(day_options.SessionOption(
            "B", easier_session,
            "Readiness is low; a max-effort time trial is not a good idea "
            "today. Run this easy instead and treat the checkpoint as "
            "unverified this week, or move the time trial to a fresher day.",
            True))
        warning = warning or easier_warning
    return options, warning


def run_plan(data_dir, out_dir, spec_path, today, logger=print,
             cfg: AnalysisConfig = DEFAULTS) -> dict:
    """Generate a training plan. Raises PlanSpecError for a bad/missing spec."""
    from datetime import timedelta

    data_dir = Path(data_dir)
    out_dir = Path(out_dir)
    errors = 0

    spec = plan_spec.load_plan_spec(spec_path)   # deliberately not caught
    blackouts = plan_spec.blackout_dates(spec.constraints)

    # I11: unlike run_analysis (which wraps the identical _predict_context
    # call), this whole load -> profile -> fitness chain used to sit outside
    # any resilience block, so one bad CSV or a fitness-estimation failure
    # produced no report at all. Degrade to the no-pace fallback instead.
    try:
        activities = loaders.load_activities(data_dir)
        wellness = loaders.load_wellness(data_dir)
        streams_by_id = dict(loaders.iter_streams(data_dir))
        profile = athlete.derive_profile(activities, wellness, cfg)
        fitness, ref, cs_fit = _predict_context(activities, profile, today, cfg)
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR loading data / estimating fitness: {exc}")
        errors += 1
        activities = pd.DataFrame()
        wellness = pd.DataFrame()
        streams_by_id = {}
        profile = athlete.AthleteProfile(hr_max=None, hr_rest=None, vdot=None,
                                         hr_zones={}, pace_zones={})
        fitness = race_fitness.CurrentFitness(
            vdot=None, slope_per_week=0.0, n_efforts=0, confidence="insufficient")
        ref = None
        cs_fit = None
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

    # I3: a target_date in the past (or today) is treated as absent, with an
    # explicit warning -- computed once here so every downstream consumer
    # (feasibility, phase horizon, checkpoints) sees the same effective date
    # rather than each silently re-deriving its own fallback.
    target_date = spec.target_date
    if target_date is not None:
        days_out = (date.fromisoformat(str(target_date))
                   - date.fromisoformat(str(today))).days
        if days_out <= 0:
            warnings.append(
                f"target_date {target_date} is in the past (or today); treated "
                f"as absent, using a default {cfg.plan_default_weeks}-week horizon.")
            target_date = None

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
            verdict = feasibility.assess(target, fitness, today, target_date,
                                         current_weekly_m, cfg)
            goal_entries.append({"goal": goal, "target": target,
                                 "feasibility": verdict})
            if target.required_peak_weekly_m is not None:
                peak_target_m = max(peak_target_m or 0.0, target.required_peak_weekly_m)
        except Exception as exc:  # noqa: BLE001
            # E: this used to be a log-only line -- with the flat-slope
            # OverflowError this except block was built to catch (see
            # feasibility.py), a dropped goal silently deleted the entire
            # Goals section, every checkpoint, and the goal-derived volume
            # floor from the report, leaving nothing but this log line to
            # explain why. Surface it in the report itself so a dropped goal
            # is never silent.
            logger(f"ERROR goal {goal.kind}: {exc}")
            warnings.append(
                f"Goal '{goal.kind}' could not be assessed and was dropped "
                f"from this plan: {exc}")
            errors += 1
    results["goals"] = goal_entries

    # Phases and volume
    horizon = feasibility.horizon_weeks(today, target_date, cfg)
    phases, phase_warnings = periodization.build_phases(horizon, cfg)
    warnings.extend(phase_warnings)
    volumes, volume_warnings = periodization.weekly_volumes(
        current_weekly_m, peak_target_m, phases, cfg)
    warnings.extend(volume_warnings)

    # Weeks. Each week's session-generating VDOT is independently re-anchored
    # (I6) when a sufficiently long blackout in THIS plan's own horizon ended
    # before it started -- the runner detrained during it, so sessions after
    # it should not assume unbroken training.
    primary_long_race = any(
        e["target"].kind == "speed_target" and (e["target"].distance_m or 0) > 21097.5
        for e in goal_entries)
    weeks = []
    week_vdots: dict[int, float | None] = {}
    start = week_builder.week_start_for(today)
    index = 1
    week_volumes = iter(volumes)
    last_reanchor_note = None
    for phase in phases:
        for _ in range(phase.weeks):
            volume_m = next(week_volumes, volumes[-1] if volumes else 0.0)
            week_vdot, reanchor_note = week_builder.vdot_for_week(
                start, vdot, blackouts, cfg)
            week_vdots[index] = week_vdot
            if reanchor_note is not None and reanchor_note != last_reanchor_note:
                warnings.append(f"Week {index}: {reanchor_note}.")
                last_reanchor_note = reanchor_note
            try:
                week = week_builder.build_week(
                    index, phase, volume_m, emphasis, spec.constraints, week_vdot,
                    profile, start, blackouts, cfg, mp_tail=primary_long_race)
                weeks.append(week)
                # M14: attribute each week's warnings to that week -- without
                # this, an identical shrink/spacing warning recurring every
                # week (a common case) rendered as the same unattributed
                # string repeated up to 7x with no way to tell which week(s).
                warnings.extend(f"Week {index}: {w}" for w in week.warnings)
            except Exception as exc:  # noqa: BLE001
                logger(f"ERROR building week {index}: {exc}")
                errors += 1
            start = start + timedelta(days=7)
            index += 1
    results["weeks"] = weeks
    results["plan_weeks"] = len(weeks)

    # D: feasibility's volume verdict (and its "safe ceiling" note) is scored
    # against a peak capped only by FITNESS (plan_peak_volume_cap_mult) -- it
    # has no idea whether the runner's declared days/minutes_available can
    # actually support that volume. week_builder DOES enforce the time
    # budget, so the plan's own realized peak week can land far below what
    # feasibility just told the runner the plan "will actually build to".
    # Cross-check the two and say so loudly rather than let one section of
    # the report contradict another.
    if weeks:
        realized_peak_m = max(w.volume_m for w in weeks)
        for entry in goal_entries:
            feas = entry["feasibility"]
            ceiling = (feas.projected if feas.kind == "endurance_target"
                      else feas.projected_volume_m)
            if not ceiling or ceiling <= 0:
                continue
            gap_frac = (ceiling - realized_peak_m) / ceiling
            if gap_frac <= cfg.plan_time_budget_gap_frac:
                continue
            goal_desc = entry["target"].description
            note = (
                f"Time-budget check for '{goal_desc}': the declared days/"
                f"minutes_available support at most {realized_peak_m / 1000:.1f} "
                f"km/week in this plan, well below the {ceiling / 1000:.1f} "
                "km/week safe ceiling above -- the time budget, not fitness, is "
                "the binding constraint here. Add training days or "
                "minutes_available to reach the higher volume.")
            warnings.append(note)
            new_verdict = feasibility.worse_verdict(feas.verdict, "ambitious")
            entry["feasibility"] = replace(
                feas, verdict=new_verdict, notes=feas.notes + (note,))

    # Checkpoints, against the primary goal. Computed before the day-by-day
    # detail below so a checkpoint's date can be reconciled with that day's
    # options (I5) instead of the two sections silently disagreeing.
    checkpoints_list = []
    if goal_entries:
        try:
            checkpoints_list, checkpoint_warnings = checkpoints.schedule_checkpoints(
                weeks, goal_entries[0]["target"], fitness, today, profile,
                target_date, cs_fit, ref, cfg, blackouts)
            warnings.extend(checkpoint_warnings)
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR checkpoints: {exc}")
            errors += 1
    results["checkpoints"] = checkpoints_list

    # NEW-14: a short-horizon plan can round DOWN to fewer weeks than the
    # goal race's own target_date needs (e.g. a 9-day-out target_date rounds
    # to a single 7-day "sharpening" week) -- the race still gets scheduled
    # against the literal date and shows up in the Checkpoints table and the
    # overview, but with no detail row, since no week actually covers that
    # calendar day. State that plainly rather than leaving it unexplained.
    if weeks:
        plan_last_day = (date.fromisoformat(weeks[-1].start_date)
                         + timedelta(days=6))
        for checkpoint in checkpoints_list:
            if not checkpoint.is_goal_race:
                continue
            race_day = date.fromisoformat(checkpoint.date)
            if race_day > plan_last_day:
                warnings.append(
                    f"The goal race on {checkpoint.date} falls "
                    f"{(race_day - plan_last_day).days} day(s) beyond this "
                    f"plan's last day ({plan_last_day}); the plan's "
                    f"{len(weeks)}-week horizon does not extend week-by-week "
                    "coverage to the race date itself, only the forecast.")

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

    # Detail for the next N days. A day that coincides with a scheduled
    # checkpoint presents the time trial as that day's session (I5) instead
    # of day_options describing an unrelated planned workout for the same
    # date -- a runner must never be handed two different prescriptions for
    # one calendar day.
    # M13: inclusive-both-ends over `plan_detail_horizon_days` days from today
    # renders horizon_days + 1 days (an off-by-one against the "Next N days"
    # heading); subtracting one from the offset makes today..horizon_end
    # cover exactly `plan_detail_horizon_days` calendar days.
    horizon_end = date.fromisoformat(str(today)) + timedelta(
        days=cfg.plan_detail_horizon_days - 1)
    checkpoint_by_date = {c.date: c for c in checkpoints_list}
    detail = []
    ready = results.get("readiness") or readiness.Readiness(None, "unknown", (),
                                                           "default", ())
    for week in weeks:
        for day in week.days:
            day_date = date.fromisoformat(day.date)
            if not (date.fromisoformat(str(today)) <= day_date <= horizon_end):
                continue
            day_vdot = week_vdots.get(week.index, vdot)
            checkpoint = checkpoint_by_date.get(day.date)
            try:
                if checkpoint is not None:
                    # NEW-18/H: the pace/HR this checkpoint was PREDICTED at
                    # (checkpoints.schedule_checkpoints) comes from `fitness`
                    # projected to the checkpoint's own date -- re-anchored
                    # the same way for a blackout (H) -- never from a week's
                    # possibly differently re-anchored `day_vdot`. Prescribing
                    # the session from `day_vdot` instead let the two
                    # disagree after a blackout re-anchor. Use the exact same
                    # reanchor-then-project pipeline `checkpoints._predict`
                    # uses internally for both.
                    checkpoint_fitness = checkpoints.reanchor_fitness_for_date(
                        fitness, checkpoint.date, blackouts, cfg)
                    checkpoint_vdot, _, _ = scenarios.project_vdot(
                        checkpoint_fitness, today, checkpoint.date, cfg)
                    minutes = spec.constraints.minutes_available.get(
                        day.weekday, cfg.plan_default_session_min)
                    options, checkpoint_warning = _checkpoint_options(
                        checkpoint, checkpoint_vdot, profile, cfg, minutes,
                        ready.band)
                    if checkpoint_warning:
                        warnings.append(f"Week {week.index}: {checkpoint_warning}")
                else:
                    options = day_options.options_for(day, ready, day_vdot, profile, cfg)
            except Exception as exc:  # noqa: BLE001
                logger(f"ERROR options for {day.date}: {exc}")
                errors += 1
                continue
            detail.append({"date": day.date, "weekday": day.weekday,
                           "options": options})
    results["detail"] = detail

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

    # NEW-10 (was M14): collapse repeated per-week warnings into one line
    # naming every affected week, rather than de-duplicating AFTER the week
    # prefix is added (which makes every repeat unique by construction and
    # removes nothing).
    results["warnings"] = _dedupe_warnings(warnings)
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
