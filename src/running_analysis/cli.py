"""Orchestration: load -> profile -> performance/load -> analysis -> dashboard."""
from __future__ import annotations

import argparse
import json
import re
import threading
from collections import defaultdict
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd

from . import loaders, athlete, load, trends, factors, progression
from . import runs, insights, norms, readouts, plan
from . import block, breaks, daily, dashboard, efforts, progress, raceplan
from . import heartpace, recovery
from .config import DEFAULTS, AnalysisConfig

#: The two analysis outputs, and the only files `analyze` and `race` write.
DASHBOARD_NAME = "dashboard.json"
RACE_DASHBOARD_NAME = "race_dashboard.json"


def write_payload(payload: dict, path: Path) -> Path:
    """Write a dashboard payload as JSON, atomically.

    The app reads these files while a job may be writing them, so the payload
    goes to a sibling temporary file first and is renamed into place.

    Args:
        payload: A JSON-safe mapping from `dashboard.build_*`.
        path: Destination file.

    Returns:
        The written path.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, allow_nan=False), encoding="utf-8")
    tmp.replace(path)
    return path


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


# What the slow stages last produced, one slot per stage. A sync runs the
# analysis and then the race projection off the same export, and choosing other
# run days re-plans a week without changing a single run, so most rebuilds would
# otherwise redo work whose inputs have not moved.
_KEPT: dict[str, tuple] = {}
_KEPT_LOCKS: defaultdict[str, threading.Lock] = defaultdict(threading.Lock)


def _once(stage: str, key: tuple, build):
    """`build()`, or what it returned last time if `key` has not changed.

    A second caller waits for the first instead of repeating its work, so an
    analysis can pick up what `preload` has started. A stage that raises keeps
    nothing. Callers must not modify what they get back.
    """
    with _KEPT_LOCKS[stage]:
        kept = _KEPT.get(stage)
        if kept is None or kept[0] != key:
            kept = (key, build())
            _KEPT[stage] = kept
        return kept[1]


def _export_key(data_dir: Path, cfg: AnalysisConfig) -> tuple:
    """Everything the export-only stages read: each file's stamp, and `cfg`.

    Taken before the files are read, so one that changes meanwhile leaves a key
    that no longer matches and is read again.
    """
    files = [
        data_dir / "activities.csv",
        data_dir / "wellness_daily.csv",
        *sorted((data_dir / "activity_streams").glob("*.csv")),
    ]
    stamps = []
    for path in files:
        try:
            stat = path.stat()
        except FileNotFoundError:
            continue
        stamps.append((path.name, stat.st_mtime_ns, stat.st_size))
    return str(data_dir.resolve()), tuple(stamps), cfg


def _attribution(key: tuple, perf_table: pd.DataFrame, wellness: pd.DataFrame, cfg):
    """The factor ranking, computed once per state of the export."""
    return _once(
        "factors",
        key,
        lambda: factors.attribute_factors(
            _build_factor_feature_table(perf_table, wellness), "perf_index", "t", cfg
        ),
    )


def _progress(key: tuple, context: tuple, cfg: AnalysisConfig):
    """The Progress tab's comparison, computed once per state of the export.

    It reads the profile's heart-rate bounds and never its pace zones, which
    are the one part of the profile that moves with the day and the race.
    """
    activities, wellness, streams_by_id, profile, detail = context
    return _once(
        "progress",
        key,
        lambda: progress.build_progress(
            detail, activities, wellness, streams_by_id, profile, cfg
        ),
    )


def preload(data_dir, cfg: AnalysisConfig = DEFAULTS) -> None:
    """Do the slow, day-independent part of an analysis ahead of time.

    Writes nothing and reports nothing. Whatever fails here fails again, and is
    reported, in the analysis that needed it.

    Args:
        data_dir: Directory holding the export CSVs.
        cfg: The configuration the analysis will be run with.
    """
    try:
        data_dir = Path(data_dir)
        key = _export_key(data_dir, cfg)
        context = _load_context(data_dir, cfg)
        _progress(key, context, cfg)
        perf_table = runs.perf_table_from_details(context[-1])
        if len(perf_table) >= 20:
            _attribution(key, perf_table, context[1], cfg)
    except Exception:  # noqa: BLE001
        return


def _load_context(data_dir, cfg: AnalysisConfig = DEFAULTS):
    """Load the CSVs and derive everything both subcommands need.

    One load path and one pass over the streams, shared by `analyze` and
    `race`, so the two can never disagree about the athlete.

    Args:
        data_dir: Directory holding the garmin_export CSVs.
        cfg: Analysis configuration.

    Returns:
        `(activities, wellness, streams_by_id, profile, detail)`.
    """
    data_dir = Path(data_dir)

    def build():
        activities = loaders.load_activities(data_dir)
        wellness = loaders.load_wellness(data_dir)
        streams_by_id = dict(loaders.iter_streams(data_dir))
        profile = athlete.derive_profile(activities, wellness, cfg)
        detail = runs.run_detail_table(activities, streams_by_id, profile, cfg)
        return activities, wellness, profile, detail

    kept = _once("context", _export_key(data_dir, cfg), build)
    activities, wellness, profile, detail = kept
    # the loader keeps the parsed streams, so asking again is only a copy
    streams_by_id = dict(loaders.iter_streams(data_dir))
    return activities.copy(), wellness.copy(), streams_by_id, profile, detail.copy()


def _training_vdots(
    context, race, windows, today_date: date, cfg: AnalysisConfig
) -> list:
    """This week's training fitness, and each week's to the race if there is one."""
    activities, wellness, streams_by_id, profile, detail = context
    curve = efforts.mean_maximal_curve(streams_by_id, activities, profile, cfg)
    return raceplan.training_vdots(
        detail,
        profile,
        today_date,
        curve=curve,
        activities=activities,
        wellness=wellness,
        race_date=race.date if race else None,
        windows=windows,
        cfg=cfg,
    )


def run_analysis(
    data_dir,
    out_dir,
    today: str,
    logger=print,
    cfg: AnalysisConfig = DEFAULTS,
    run_days: list[str] | None = None,
    long_run_day: str | None = None,
    race: block.RaceTarget | None = None,
    race_inputs: dict | None = None,
    this_week: block.OneWeek | None = None,
    week_inputs: dict | None = None,
    windows=(),
    break_inputs: list | None = None,
) -> dict:
    """Run the whole analysis and write `dashboard.json`.

    Args:
        data_dir: Directory holding the export CSVs.
        out_dir: Directory to write the dashboard payload into.
        today: The day the week schedule is built around, `YYYY-MM-DD`.
        logger: Where progress and errors go.
        cfg: Analysis configuration.
        run_days: The user's chosen run weekdays, or `None` to use habit.
            The user's schedule, not a science constant, so an argument.
        long_run_day: The user's chosen long-run weekday, or `None`.
        race: The race to build the week and the month towards, or `None`
            to plan from recent training alone. One already past is ignored.
        race_inputs: The saved race exactly as the caller stores it, echoed
            into the payload so the caller can tell when it has changed.
        this_week: Run days for the current week alone, or `None`. The weeks
            after it keep `run_days`.
        week_inputs: The one-week choice exactly as the caller stores it,
            echoed into the payload for the same reason as `race_inputs`.
        windows: Declared breaks from running, as `breaks.Window`s. They
            shape the weeks with or without a race.
        break_inputs: Those breaks exactly as the caller stores them, echoed
            into the payload for the same reason as `race_inputs`.

    Returns:
        The dashboard payload, exactly as written.
    """
    data_dir = Path(data_dir)
    out_dir = Path(out_dir)
    errors = 0

    today_date = date.fromisoformat(today)
    if race is not None and race.date < today_date:
        race = None

    key = _export_key(data_dir, cfg)
    context = _load_context(data_dir, cfg)
    activities, wellness, streams_by_id, profile, detail = context
    perf_table = runs.perf_table_from_details(detail)
    declared = [*windows, *(race.windows if race is not None else ())]
    time_off = tuple(
        breaks.current_breaks(declared, detail, wellness, today_date, cfg)
    )

    # Training paces come from fitness now, not from the best effort ever run,
    # and are settled first because the verdicts and the week both read them.
    week_vdots = []
    easy_fast_s = None
    steady = None
    try:
        steady = heartpace.recent_minutes(detail, streams_by_id, today_date, cfg)
        easy_fast_s = heartpace.easy_fast_pace(steady, profile, cfg)
        week_vdots = _training_vdots(
            context, race, list(time_off), today_date, cfg
        )
        if week_vdots:
            priced = raceplan.training_zones(week_vdots[:1], easy_fast_s)
            profile = replace(profile, pace_zones=priced[0])
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR training paces: {exc}")
        errors += 1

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
            factor_result = _attribution(key, perf_table, wellness, cfg)
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR attribution: {exc}")
            errors += 1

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
    normal_km = None
    # the week's target is read once, as at its Monday, so it holds still while
    # each day is adjusted on its own
    recovered = recovery.read_recovery(wellness, cfg)
    began = recovery.read_recovery(wellness, cfg, breaks.monday(today_date))
    try:
        week_plan = plan.build_week_plan(
            detail, training_load, profile, run_reads, cfg, began, today_date
        )
        if race is None:
            week_plan, normal_km = block.break_week_plan(
                week_plan, detail, profile, time_off, today_date, run_days, cfg
            )
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR week plan: {exc}")
        errors += 1

    # with a race saved, the week's place in the block decides it instead
    race_block = []
    if race is not None and week_plan is not None:
        try:
            def block_on(days):
                return raceplan.block_weeks(
                    detail,
                    profile,
                    race.distance_m,
                    race.date,
                    today=today_date,
                    windows=list(time_off),
                    run_days=[plan.WEEKDAYS.index(d) for d in days] if days else None,
                    week_vdots=week_vdots or None,
                    easy_fast_s=easy_fast_s,
                    cfg=cfg,
                )

            race_block = block_on(run_days)
            if race_block and this_week is not None:
                # the same distance, cut into as many runs as this week has days
                race_block = [block_on(this_week.run_days)[0], *race_block[1:]]
            if race_block:
                week_plan = block.race_week_plan(
                    week_plan, race_block[0], race, detail, training_load,
                    profile, run_reads, today_date, cfg, began,
                )
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR race block: {exc}")
            errors += 1
            race_block = []

    # this week and the month after it, on days: the user's chosen days win,
    # habit otherwise
    ahead = []
    try:
        ahead = block.weeks_ahead(
            week_plan, detail, profile, today_date, race, race_block,
            run_days, long_run_day, cfg, this_week, time_off, normal_km,
        )
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR week schedule: {exc}")
        errors += 1

    # today, adjusted to last night and to what has been run (best-effort: the
    # week stands as planned without it)
    today_plan = None
    try:
        readiness = daily.read_readiness(
            recovered,
            today_date,
            rested_yesterday=not daily.ran_on(detail, today_date - timedelta(days=1)),
            cfg=cfg,
        )
        today_plan = daily.adapt_week(
            ahead[0].schedule if ahead else None,
            readiness, detail, run_reads, today_date, cfg,
        )
        if ahead and today_plan.schedule is not None:
            ahead[0] = replace(ahead[0], schedule=today_plan.schedule)
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR today: {exc}")
        errors += 1

    # pace and heart-rate traces for the runs the dashboard lists, read from
    # the streams already in memory
    recent_ids = (
        [str(a) for a in detail["activity_id"].iloc[-cfg.report_recent_runs :]]
        if not detail.empty
        else []
    )
    traces = {aid: runs.run_trace(streams_by_id.get(aid), cfg) for aid in recent_ids}

    # now against 3/6/12 months ago (best-effort: the rest of the dashboard
    # does not depend on it)
    progress_view = None
    try:
        progress_view = _progress(key, context, cfg)
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR progress: {exc}")
        errors += 1

    # population comparisons (only where a published distribution exists for
    # the configured age band and sex; omitted entirely otherwise)
    benchmarks = norms.profile_comparisons(profile, cfg)

    caveats = [
        "Performance factors are predictive, not causal (small n, confounded wellness).",
        "ACWR and Banister fitness-fatigue are exploratory/descriptive at this data scale.",
        "temperature_c, avg_stride_length_cm, split_type are provisional export fields.",
        "Pace zones are flat-ground targets for your usual weather; on hills or in "
        "unusual heat, run the effort.",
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
    if cfg.hr_threshold is not None and profile.hr_threshold is None:
        caveats.append(
            f"Your threshold heart rate of {cfg.hr_threshold:.0f} bpm was not used: "
            f"it is not below the highest on file ({profile.hr_max:.0f} bpm)."
        )
    results = {
        "factors": factor_result,
        "progression": prog,
        "best_efforts": best_efforts,
        "training_load": training_load,
        "runner_type": runner_type,
        "benchmarks": benchmarks,
        "caveats": caveats,
        "detail": detail,
        "insights": found,
        "readouts": run_reads,
        "plan": week_plan,
        "schedule": ahead[0].schedule if ahead else None,
        "ahead": ahead,
        "race": race,
        "race_block": race_block,
        "race_inputs": race_inputs,
        "week_inputs": week_inputs,
        "break_inputs": break_inputs,
        "breaks": time_off,
        "today_plan": today_plan,
        "recovery": recovered,
        "traces": traces,
        "progress": progress_view,
        "wellness": wellness,
        "cs_fit": cs_fit,
        "headline": headline,
        "today": today_date,
        "n_runs": len(activities),
        "n_scored": len(perf_table),
        "errors": errors,
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M"),
        "athlete": {
            "hr_max": profile.hr_max,
            "hr_rest": profile.hr_rest,
            "vdot": profile.vdot,
            "training_vdot": week_vdots[0] if week_vdots else None,
            "hr_zones": profile.hr_zones,
            "pace_zones": profile.pace_zones,
            "hr_threshold": profile.hr_threshold,
            "easy_measured": easy_fast_s is not None,
            "usual_hr": {
                zone: heartpace.usual_hr(steady, band, cfg)
                for zone, band in profile.pace_zones.items()
            },
        },
    }
    payload = dashboard.build_dashboard(results, cfg)
    write_payload(payload, out_dir / DASHBOARD_NAME)
    logger(f"{len(activities)} runs, {len(perf_table)} scored, {errors} errors")
    return payload


# --- the race subcommand ---------------------------------------------------

_DISTANCE_ALIASES = {
    "5k": (5000.0, "5 km"),
    "10k": (10000.0, "10 km"),
    "half": (21097.5, "half marathon"),
    "hm": (21097.5, "half marathon"),
    "marathon": (42195.0, "marathon"),
    "full": (42195.0, "marathon"),
}


def _parse_distance(text: str) -> tuple[float, str]:
    """Parse a race distance: an alias, or an explicit `<n>km` / `<n>m`.

    Args:
        text: e.g. `half`, `10k`, `15km`, `15000m`.

    Returns:
        `(metres, display_label)`.

    Raises:
        argparse.ArgumentTypeError: If the distance cannot be read.
    """
    raw = (text or "").strip().lower()
    if raw in _DISTANCE_ALIASES:
        return _DISTANCE_ALIASES[raw]
    match = re.fullmatch(r"(\d+(?:\.\d+)?)\s*(km|m|k)", raw)
    if match:
        value = float(match.group(1))
        metres = value if match.group(2) == "m" else value * 1000.0
        if metres > 0:
            return metres, f"{metres / 1000.0:g} km"
    raise argparse.ArgumentTypeError(
        f"Unreadable race distance {text!r}. Use 5k, 10k, half, marathon, "
        "or an explicit distance like 15km or 15000m."
    )


def _parse_duration(text: str) -> float:
    """Parse `h:mm:ss` or `mm:ss` into seconds.

    Raises:
        argparse.ArgumentTypeError: If the time cannot be read.
    """
    parts = (text or "").strip().split(":")
    if len(parts) in (2, 3) and all(p.isdigit() for p in parts):
        values = [int(p) for p in parts]
        if len(values) == 2:
            hours, minutes, seconds = 0, values[0], values[1]
        else:
            hours, minutes, seconds = values
        if seconds < 60 and (len(values) == 2 or minutes < 60):
            total = hours * 3600 + minutes * 60 + seconds
            if total > 0:
                return float(total)
    raise argparse.ArgumentTypeError(
        f"Unreadable time {text!r}. Use h:mm:ss (1:45:00) or mm:ss (45:00)."
    )


def _parse_window(text: str) -> raceplan.Window:
    """Parse `START[:END][:retained]` into an inactivity window.

    Args:
        text: e.g. `2026-11-10`, `2026-11-10:2026-11-24`,
            `2026-11-10:2026-11-24:0.4`.

    Returns:
        The window. `retained` defaults to 0.0, a complete break.

    Raises:
        argparse.ArgumentTypeError: If any part cannot be read.
    """
    parts = (text or "").strip().split(":")
    if not 1 <= len(parts) <= 3:
        raise argparse.ArgumentTypeError(
            f"Unreadable unavailable window {text!r}. Use START, START:END, "
            "or START:END:retained-fraction."
        )
    try:
        start = date.fromisoformat(parts[0])
        end = date.fromisoformat(parts[1]) if len(parts) > 1 else start
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"Unreadable date in {text!r}: {exc}. Use YYYY-MM-DD."
        ) from exc
    retained = 0.0
    if len(parts) == 3:
        try:
            retained = float(parts[2])
        except ValueError as exc:
            raise argparse.ArgumentTypeError(
                f"Unreadable retained fraction in {text!r}. Use 0.0 to 1.0."
            ) from exc
    if end < start:
        raise argparse.ArgumentTypeError(
            f"Unavailable window {text!r} ends before it starts."
        )
    if not 0.0 <= retained <= 1.0:
        raise argparse.ArgumentTypeError(
            f"Retained fraction in {text!r} must be between 0.0 and 1.0."
        )
    return raceplan.Window(start=start, end=end, retained=retained)


def run_race(
    data_dir,
    out_dir,
    *,
    race_date,
    distance_m: float,
    distance_label: str = "",
    goal_s: float | None = None,
    temp_c: float | None = None,
    windows=(),
    today: str,
    logger=print,
    cfg: AnalysisConfig = DEFAULTS,
    inputs: dict | None = None,
    break_inputs: list | None = None,
) -> dict:
    """Project a race, build the block to it, and write `race_dashboard.json`.

    Shares its load path with `run_analysis` and leaves that command's output
    untouched. Every stage is best-effort: a failed ensemble member or a failed
    plan still writes a payload saying what could not be done.

    Args:
        data_dir: Directory holding the export CSVs.
        out_dir: Directory to write the reports into.
        race_date: Race day, as a `datetime.date`.
        distance_m: Race distance in metres.
        distance_label: How to print that distance.
        goal_s: Target finish time in seconds, if any.
        temp_c: Expected race-day temperature, if known.
        windows: Declared periods of inactivity.
        today: The day to plan from, `YYYY-MM-DD`.
        logger: Where progress and errors go.
        cfg: Analysis configuration.
        inputs: The race inputs as the user gave them, echoed into the
            payload so the Race tab can show and edit them. Built from the
            arguments above when omitted.
        break_inputs: The breaks as the caller stores them, echoed so the
            caller can tell when they have changed.

    Returns:
        The race payload, exactly as written. Its `summary` carries `weeks`,
        `predicted_s`, `confidence`, `goal_verdict`, `refused` and `errors`.
    """
    out_dir = Path(out_dir)
    errors = 0
    today_date = date.fromisoformat(today)

    activities, wellness, streams_by_id, profile, detail = _load_context(data_dir, cfg)

    refusal = _race_refusal(profile, detail, race_date, today_date)
    plan = None
    curve = None
    if refusal is None:
        curve, cs_fit = _race_efforts(
            streams_by_id, activities, profile, cfg, logger
        )
        try:
            plan = raceplan.build_race_plan(
                detail,
                profile,
                distance_m,
                race_date,
                today=today_date,
                windows=breaks.current_breaks(
                    windows, detail, wellness, today_date, cfg
                ),
                goal_s=goal_s,
                temp_c=temp_c,
                curve=curve,
                cs_fit=cs_fit,
                activities=activities,
                wellness=wellness,
                distance_label=distance_label,
                easy_fast_s=heartpace.easy_fast_pace(
                    heartpace.recent_minutes(detail, streams_by_id, today_date, cfg),
                    profile,
                    cfg,
                ),
                cfg=cfg,
            )
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR race plan: {exc}")
            errors += 1
        if plan is None and refusal is None:
            refusal = (
                "There is not enough training history to project this race. "
                "The block needs several weeks of recorded runs with heart rate."
            )

    if inputs is None:
        inputs = {
            "race_date": race_date.isoformat(),
            "distance_m": distance_m,
            "distance_label": distance_label,
            "goal_s": goal_s,
            "temp_c": temp_c,
            "windows": [
                {"start": w.start.isoformat(), "end": w.end.isoformat(),
                 "retained": w.retained}
                for w in windows
            ],
        }
    bundle = {
        "race": plan,
        "refusal": refusal,
        "inputs": inputs,
        "break_inputs": break_inputs,
        "generated_at": datetime.now().strftime("%Y-%m-%dT%H:%M"),
        "caveats": _race_caveats(curve, cfg),
    }
    payload = dashboard.build_race_dashboard(bundle, cfg)
    prediction = plan.prediction if plan else None
    payload["summary"] = dashboard.to_json_safe(
        {
            "weeks": 0 if plan is None else len(plan.weeks),
            "predicted_s": prediction.time_s if prediction else None,
            "confidence": plan.confidence if plan else None,
            "goal_verdict": plan.goal.verdict if plan and plan.goal else None,
            "refused": refusal,
            "errors": errors,
        }
    )
    write_payload(payload, out_dir / RACE_DASHBOARD_NAME)
    logger(
        f"{len(detail)} runs read, "
        f"{0 if plan is None else len(plan.weeks)} weeks planned, {errors} errors"
    )
    return payload


def _race_refusal(profile, detail, race_date, today_date) -> str | None:
    """Why this race cannot be projected, or `None` if it can."""
    if race_date < today_date:
        return (
            f"{race_date} is in the past. Pass a race date at least a week "
            "from today."
        )
    if (race_date - today_date).days < 7:
        return (
            f"{race_date} is less than a week away. There is no block left to "
            "plan and no fitness change left to project."
        )
    if profile.hr_max is None or profile.hr_rest is None:
        return (
            "No maximum or resting heart rate could be derived, so there is no "
            "heart-rate reserve, no fitness estimate and no honest projection. "
            "Record a hard effort, or pass --age for the Tanaka fallback."
        )
    if profile.vdot is None:
        return (
            "No effort of 1500 m or more in the history, so there is no VDOT "
            "to project from."
        )
    if detail is None or detail.empty:
        return "No runs with usable streams, so nothing to plan from."
    return None


def _race_efforts(streams_by_id, activities, profile, cfg, logger):
    """The mean-maximal curve and the critical-speed fit it supports."""
    curve = None
    cs_fit = None
    try:
        curve = efforts.mean_maximal_curve(streams_by_id, activities, profile, cfg)
        maximal = efforts.maximal_efforts(curve, cfg, activities, profile)
        if maximal:
            cs_fit = trends.fit_critical_speed(maximal, cfg)
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR best-effort curve: {exc}")
    return curve, cs_fit


def _race_caveats(curve, cfg: AnalysisConfig) -> list:
    """Caveats that belong to the export rather than to the plan."""
    out = [
        "temperature_c is a provisional export field, and it feeds both the "
        "fitness estimate and the race-day adjustment.",
    ]
    if curve is None or curve.empty:
        out.append(
            "No best-effort curve could be built from the streams, so the "
            "prediction rests on fewer models than it could."
        )
    return out


def _add_threshold_hr(parser: argparse.ArgumentParser) -> None:
    """The tested threshold heart rate, which both subcommands cut zones from."""
    parser.add_argument(
        "--threshold-hr",
        type=float,
        default=None,
        help="Tested threshold heart rate: the average of the last 20 minutes "
        "of a 30-minute time trial. Heart-rate zones are cut from it.",
    )


def _add_unavailable(parser: argparse.ArgumentParser) -> None:
    """The time-off flag, which both subcommands plan around."""
    parser.add_argument(
        "--unavailable",
        action="extend",
        nargs="+",
        type=_parse_window,
        default=None,
        metavar="START[:END][:RETAINED]",
        help="A period you will not be training normally. Repeatable, and "
        "takes several periods at once. RETAINED is the fraction of normal "
        "volume still run, 0 by default. Where declared periods overlap, the "
        "most restrictive one applies.",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="running_analysis")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser(
        "analyze", help="Run the full analysis and write dashboard.json."
    )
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
    _add_threshold_hr(p)
    _add_unavailable(p)
    r = sub.add_parser(
        "race",
        help="Project a race, build the block to it, and write race_dashboard.json.",
    )
    r.add_argument("--data-dir", default="data")
    r.add_argument("--out-dir", default="data/analysis")
    r.add_argument(
        "--race-date",
        required=True,
        type=date.fromisoformat,
        help="Race day, YYYY-MM-DD.",
    )
    r.add_argument(
        "--race-distance",
        required=True,
        type=_parse_distance,
        help="5k, 10k, half, marathon, or an explicit distance like 15km.",
    )
    goal = r.add_mutually_exclusive_group()
    goal.add_argument(
        "--goal-time",
        type=_parse_duration,
        default=None,
        help="Target finish time, h:mm:ss or mm:ss.",
    )
    goal.add_argument(
        "--goal-pace",
        type=_parse_duration,
        default=None,
        help="Target pace per kilometre, m:ss.",
    )
    r.add_argument(
        "--race-temp-c",
        type=float,
        default=None,
        help="Expected race-day temperature; without it the prediction is "
        "stated as temperate.",
    )
    _add_threshold_hr(r)
    _add_unavailable(r)
    r.add_argument(
        "--age",
        type=int,
        default=None,
        help="Age in years; unlocks the Tanaka HRmax fallback.",
    )
    r.add_argument(
        "--sex",
        choices=["M", "F", "m", "f"],
        default=DEFAULTS.sex,
        help="Sex; selects the TRIMP coefficients.",
    )
    args = parser.parse_args(argv)

    from dataclasses import replace

    cfg = replace(
        DEFAULTS,
        age=args.age,
        sex=args.sex.upper(),
        hr_threshold=args.threshold_hr,
    )
    today = date.today().isoformat()

    def errors_only(message: str) -> None:
        # the summary line says the rest; a developer still needs the errors
        if str(message).startswith("ERROR"):
            print(message)

    if args.command == "race":
        goal_s = args.goal_time
        if args.goal_pace is not None:
            goal_s = args.goal_pace * (args.race_distance[0] / 1000.0)
        summary = run_race(
            args.data_dir,
            args.out_dir,
            race_date=args.race_date,
            distance_m=args.race_distance[0],
            distance_label=args.race_distance[1],
            goal_s=goal_s,
            temp_c=args.race_temp_c,
            windows=args.unavailable or [],
            today=today,
            logger=errors_only,
            cfg=cfg,
        )
        facts = summary["summary"]
        if facts["refused"]:
            print(facts["refused"])
        prediction = summary.get("prediction")
        head = (
            f"{prediction['time']['label']} ({prediction['lo']['label']}–"
            f"{prediction['hi']['label']}, {prediction['tier']})"
            if prediction
            else "no prediction"
        )
        print(
            f"Race: {head}; {facts['weeks']} weeks planned. "
            f"Written to {Path(args.out_dir) / RACE_DASHBOARD_NAME}"
        )
        return 0

    payload = run_analysis(
        args.data_dir, args.out_dir, today=today, logger=errors_only, cfg=cfg,
        windows=args.unavailable or [],
    )
    week = payload.get("week")
    stance = week["headline"] if week else "no plan"
    print(
        f"{payload['summary']['runs']} runs, {payload['summary']['scored']} scored: "
        f"{stance}. Written to {Path(args.out_dir) / DASHBOARD_NAME}"
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
