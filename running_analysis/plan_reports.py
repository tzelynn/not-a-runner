"""Assemble the training-plan markdown report + companion CSVs (mirrors reports.py)."""
from __future__ import annotations

from datetime import date as date_cls
from pathlib import Path

import pandas as pd

from .config import DEFAULTS, AnalysisConfig
from .formatting import fmt_pace, fmt_time


def _prettify(kind: str) -> str:
    return kind.replace("_", " ").title()


_ALWAYS_CAVEATS: tuple[str, ...] = (
    "This plan is a decision aid, not a coach; pain, illness or injury overrides "
    "any prescription here.",
    "Paces and predictions come from your own recent data and published models; "
    "they are estimates with real uncertainty, not guarantees.",
    "Volume ramps are capped conservatively. Do not 'catch up' on missed weeks.",
    "Readiness personalization derives from factor attribution, which is "
    "predictive, not causal.",
)


def _pace_range(session) -> str:
    if session.pace_lo_s_per_km is None:
        return "by effort"
    return f"{fmt_pace(session.pace_lo_s_per_km)}-{fmt_pace(session.pace_hi_s_per_km)}"


def _hr_range(session) -> str:
    if session.hr_lo is None:
        return "-"
    return f"{session.hr_lo:.0f}-{session.hr_hi:.0f}"


def _long_run_m(week) -> float:
    longs = [d.session.distance_m for d in week.days
             if d.session is not None and d.session.kind == "long"]
    return max(longs) if longs else 0.0


def _fmt_km_label(distance_m: float) -> str:
    """A distance in km, without a spurious trailing '.0' for whole values.

    M15: used by BOTH the overview's "3.5K TT" mark and the Checkpoints
    table's "3.5 km" so the same underlying value can never render as two
    different-looking numbers in the two places that quote it.
    """
    km = distance_m / 1000.0
    return f"{km:.0f}" if abs(km - round(km)) < 0.05 else f"{km:.1f}"


def _fmt_fitness_cell(value) -> str:
    return "-" if value is None else f"{value:.1f} VDOT"


def _fmt_volume_cell(required, projected) -> str:
    # F: this is feasibility's fitness-only safe ceiling (min(requirement,
    # plan_peak_volume_cap_mult x current) -- NOT necessarily the peak the
    # plan actually reaches, which can be lower still once the declared time
    # budget is applied (see the time-budget check in cli.run_plan, D).
    # Labelled "ceiling" rather than "proj" so this column never reads as a
    # promise the Progression overview table might not keep.
    if required is None and projected is None:
        return "-"
    req = "-" if required is None else f"{required / 1000:.1f}"
    proj = "-" if projected is None else f"{projected / 1000:.1f}"
    return f"{req} → {proj} km/wk"


# I10: the emphasis vector spans 6 categories (easy/long/threshold/
# intervals/reps/marathon_pace) but week_builder only ever draws its
# QUALITY session slots from these three, ranked by weight -- easy and long
# volume instead follow Seiler's 80/20 split and the long-run fraction
# (never these weights), and marathon_pace never becomes its own scheduled
# session (only, sometimes, a tail segment of a long run). Rather than
# printing all 6 as if they were a literal volume-distribution table (which
# they are not), the header now shows only the ranking that genuinely
# drives placement, with an explicit note about the rest.
_QUALITY_ORDER: tuple[str, ...] = ("threshold", "intervals", "reps")


def _emphasis_section(emphasis: dict, lines):
    ranked = [k for k in sorted(_QUALITY_ORDER, key=lambda k: -emphasis.get(k, 0.0))
             if emphasis.get(k, 0.0) > 0]
    if ranked:
        order = " > ".join(_prettify(k) for k in ranked)
        lines.append(f"**Quality-session priority:** {order}")
    else:
        lines.append("**Quality-session priority:** none this plan "
                     "(the goal mix emphasizes easy/long volume only).")
    lines.append("")
    lines.append(
        "_This ranking is what actually decides which quality session(s) "
        "get scheduled each week. Easy and long volume follow Seiler's "
        "80/20 split and the long-run fraction, not these weights directly; "
        "marathon-pace work, when it appears, is a tail segment of some "
        "long runs, never a separate scheduled session._")
    lines.append("")


def _goals_section(entries, lines):
    lines.append("## Goals and feasibility")
    lines.append("")
    # I9: VDOT points and metres/week used to share one unlabelled column
    # (e.g. "49.8" next to "100000.0"). Fitness and volume are now always
    # labelled with their unit, and a goal with a volume dimension (an
    # endurance_target, or a speed_target's distance-driven volume
    # requirement) gets its own column rather than overloading Required/
    # Projected with whichever unit that goal happens to use.
    lines.append("| Goal | Target | Verdict | Required | Projected | "
                 "Volume (req → safe ceiling) | Earliest |")
    lines.append("|---|---|---|---|---|---|---|")
    for entry in entries:
        target, feas = entry["target"], entry["feasibility"]
        if target.kind == "endurance_target":
            required, projected = "-", "-"
            volume_cell = _fmt_volume_cell(feas.required, feas.projected)
        else:
            required = _fmt_fitness_cell(feas.required)
            projected = _fmt_fitness_cell(feas.projected)
            volume_cell = _fmt_volume_cell(feas.required_volume_m, feas.projected_volume_m)
        lines.append(
            f"| {_prettify(target.kind)} | {target.description} | **{feas.verdict}** | "
            f"{required} | {projected} | {volume_cell} | {feas.earliest_date or '-'} |")
    lines.append("")
    for entry in entries:
        for note in entry["feasibility"].notes:
            lines.append(f"- {note}")
    lines.append("")


def _overview_section(weeks, checkpoints, out_dir, lines):
    marks: dict[int, str] = {}
    for checkpoint in checkpoints or []:
        label = "RACE" if checkpoint.is_goal_race else f"{_fmt_km_label(checkpoint.distance_m)}K TT"
        marks[checkpoint.week_index] = label

    rows = []
    lines.append("## Progression overview")
    lines.append("")
    lines.append("| Week | Phase | Volume | Quality | Long run | Checkpoint |")
    lines.append("|---|---|---|---|---|---|")
    for week in weeks:
        long_km = _long_run_m(week) / 1000.0
        mark = marks.get(week.index, "")
        lines.append(
            f"| {week.index} | {week.phase_name} | {week.volume_m / 1000:.1f} km | "
            f"{week.quality_count} | {long_km:.1f} km | {mark} |")
        rows.append({"week": week.index, "phase": week.phase_name,
                     "start_date": week.start_date,
                     "volume_km": round(week.volume_m / 1000.0, 2),
                     "quality": week.quality_count,
                     "long_run_km": round(long_km, 2),
                     "checkpoint": mark})
    lines.append("")
    pd.DataFrame(rows).to_csv(out_dir / "plan_overview.csv", index=False)


def _detail_section(detail, horizon_days, out_dir, lines):
    rows = []
    # NEW-12: a short-horizon plan (fewer total weeks than the configured
    # detail window) runs out of days before `horizon_days` is reached --
    # rendering the heading from the CONFIGURED number regardless produced
    # e.g. "## Next 14 days" above only 7 days of actual content. Derive it
    # from the calendar span `detail` actually covers instead.
    dates = sorted(date_cls.fromisoformat(d["date"]) for d in detail)
    actual_days = (dates[-1] - dates[0]).days + 1 if dates else horizon_days
    lines.append(f"## Next {actual_days} days")
    lines.append("")
    for day in detail:
        lines.append(f"**{day['date']} ({day['weekday']})**")
        lines.append("")
        for option in day["options"]:
            session = option.session
            mark = " — **recommended**" if option.recommended else ""
            if session.kind == "rest":
                lines.append(f"- _{option.letter}_ Rest{mark} — {option.rationale}")
            else:
                lines.append(
                    f"- _{option.letter}_ {session.label} @ {_pace_range(session)}/km "
                    f"(HR {_hr_range(session)}, {session.duration_s / 60:.0f} min)"
                    f"{mark} — {option.rationale}")
            rows.append({
                "date": day["date"], "weekday": day["weekday"],
                "option": option.letter, "kind": session.kind,
                "label": session.label,
                "distance_km": round(session.distance_m / 1000.0, 2),
                "duration_min": round(session.duration_s / 60.0, 1),
                "pace_lo_s_per_km": session.pace_lo_s_per_km,
                "pace_hi_s_per_km": session.pace_hi_s_per_km,
                "hr_lo": session.hr_lo, "hr_hi": session.hr_hi,
                "est_trimp": session.est_trimp,
                "recommended": bool(option.recommended),
            })
        lines.append("")
    pd.DataFrame(rows).to_csv(out_dir / "plan_detail.csv", index=False)


def _readiness_section(readiness, lines):
    lines.append("## Readiness today")
    lines.append("")
    score = "-" if readiness.score is None else f"{readiness.score:.2f}"
    lines.append(f"**{score}** ({readiness.band}) — weights: {readiness.weights_mode}")
    lines.append("")
    lines.append("| Component | Value | Baseline | Score | Weight |")
    lines.append("|---|---|---|---|---|")
    for component in readiness.components:
        value = "-" if component.value is None else f"{component.value:.1f}"
        baseline = "-" if component.baseline is None else f"{component.baseline:.1f}"
        lines.append(f"| {component.name} | {value} | {baseline} | "
                     f"{component.score:.2f} | {component.weight:.2f} |")
    lines.append("")
    for note in readiness.notes:
        lines.append(f"- {note}")
    # M17: reports.py already labels ACWR as contested/exploratory in its
    # caveats; plan.md's readiness table carries the same metric and must
    # not omit that label just because it lives in a different report.
    if any(c.name == "acwr" for c in readiness.components):
        lines.append(
            "- `acwr` (acute:chronic workload ratio) is a contested, "
            "exploratory measure (Gabbett/Murray 2017); used here as one "
            "bounded readiness input, never as a gate.")
    lines.append("")


def _checkpoints_section(checkpoints, out_dir, lines):
    lines.append("## Checkpoints")
    lines.append("")
    lines.append("| Date | Distance | Predicted | Range | Pace/km | Avg HR |")
    lines.append("|---|---|---|---|---|---|")
    rows = []
    for checkpoint in checkpoints:
        label = f"{_fmt_km_label(checkpoint.distance_m)} km"
        if checkpoint.is_goal_race:
            label += " (goal race)"
        hr = "-" if checkpoint.predicted_avg_hr is None else f"{checkpoint.predicted_avg_hr:.0f}"
        lines.append(
            f"| {checkpoint.date} | {label} | {fmt_time(checkpoint.predicted_time_s)} | "
            f"{fmt_time(checkpoint.low_time_s)}-{fmt_time(checkpoint.high_time_s)} | "
            f"{fmt_pace(checkpoint.predicted_pace_s_per_km)} | {hr} |")
        rows.append({
            "date": checkpoint.date, "week": checkpoint.week_index,
            "distance_m": checkpoint.distance_m,
            "predicted_time_s": round(checkpoint.predicted_time_s, 1),
            "predicted_pace_s_per_km": round(checkpoint.predicted_pace_s_per_km, 1),
            "predicted_avg_hr": checkpoint.predicted_avg_hr,
            "low_time_s": round(checkpoint.low_time_s, 1),
            "high_time_s": round(checkpoint.high_time_s, 1),
            "tolerance_s": round(checkpoint.tolerance_s, 1),
            "is_goal_race": bool(checkpoint.is_goal_race),
        })
    lines.append("")
    pd.DataFrame(rows).to_csv(out_dir / "plan_checkpoints.csv", index=False)


def _progress_section(progress: pd.DataFrame, out_dir, lines):
    """Trend for goals with no numeric target (bare lower_hr): EF and submax HR."""
    lines.append("## Progress on tracked metrics")
    lines.append("")
    lines.append("_Goals without a single numeric target are tracked as trends._")
    lines.append("")
    lines.append("| Date | Efficiency factor | Submax HR (frac of reserve) |")
    lines.append("|---|---|---|")
    for row in progress.itertuples():
        ef = "-" if pd.isna(row.efficiency_factor) else f"{row.efficiency_factor:.2f}"
        hr = "-" if pd.isna(row.submax_hr_frac) else f"{row.submax_hr_frac:.2f}"
        lines.append(f"| {row.date} | {ef} | {hr} |")
    lines.append("")
    progress.to_csv(out_dir / "plan_progress.csv", index=False)


def write_plan_report(results: dict, out_dir, cfg: AnalysisConfig = DEFAULTS) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    lines: list[str] = ["# Training Plan", ""]

    note = results.get("note")
    if note:
        lines.append(f"_{note}_")
        lines.append("")

    fitness = results.get("fitness")
    if fitness and fitness.get("vdot") is not None:
        lines.append(f"_Current fitness: VDOT ~{fitness['vdot']:.1f}, confidence "
                     f"{fitness['confidence']} ({fitness['n_efforts']} qualifying "
                     "efforts)._")
        lines.append("")
    if results.get("plan_weeks"):
        lines.append(f"_Plan length: {results['plan_weeks']} weeks. Paces from "
                     f"{results.get('pace_source', 'current fitness')}._")
        lines.append("")

    if results.get("goals"):
        _goals_section(results["goals"], lines)

    emphasis = results.get("emphasis")
    if emphasis:
        _emphasis_section(emphasis, lines)

    if results.get("weeks"):
        _overview_section(results["weeks"], results.get("checkpoints"), out_dir, lines)
    if results.get("detail"):
        _detail_section(results["detail"],
                        results.get("horizon_days", cfg.plan_detail_horizon_days),
                        out_dir, lines)
    if results.get("readiness") is not None:
        _readiness_section(results["readiness"], lines)
    if results.get("checkpoints"):
        _checkpoints_section(results["checkpoints"], out_dir, lines)
    progress = results.get("progress")
    if progress is not None and not progress.empty:
        _progress_section(progress, out_dir, lines)

    for path in results.get("chart_paths") or []:
        lines.append(f"![{Path(path).stem}]({Path(path).name})")
        lines.append("")

    warnings = results.get("warnings") or []
    if warnings:
        lines.append("## Warnings")
        for warning in warnings:
            lines.append(f"- {warning}")
        lines.append("")

    lines.append("## Caveats")
    for caveat in list(_ALWAYS_CAVEATS) + list(results.get("caveats") or []):
        lines.append(f"- {caveat}")
    lines.append("")

    path = out_dir / "plan.md"
    path.write_text("\n".join(lines))
    return path
