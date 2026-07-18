"""Assemble the prediction markdown report + companion CSVs (mirrors reports.py)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

_DIST_LABELS = {5000.0: "5K", 10000.0: "10K", 21097.5: "HM", 42195.0: "Marathon"}


def label_for(dist_m: float) -> str:
    return _DIST_LABELS.get(round(dist_m, 1), f"{dist_m / 1000:.1f}K")


def _fmt_time(seconds) -> str:
    seconds = int(round(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def render_current_race_table(predictions) -> list[str]:
    lines = [
        "| Distance | Predicted | Range | Pace (/km) | Confidence |",
        "|---|---|---|---|---|",
    ]
    for p in predictions:
        lines.append(
            f"| {label_for(p.distance_m)} | {_fmt_time(p.central_time_s)} | "
            f"{_fmt_time(p.low_s)}–{_fmt_time(p.high_s)} | "
            f"{_fmt_time(p.pace_s_per_km)} | {p.confidence} |"
        )
    return lines


def write_prediction_report(results: dict, out_dir) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    lines: list[str] = ["# Race Predictions", ""]
    caveats: set[str] = set()

    note = results.get("note")
    if note:
        lines.append(f"_{note}_")
        lines.append("")

    fitness = results.get("fitness")
    if fitness:
        lines.append(
            f"_Current fitness: VDOT ~{fitness['vdot']:.1f}, "
            f"confidence {fitness['confidence']} "
            f"({fitness['n_efforts']} qualifying efforts)._"
        )
        lines.append("")

    current = results.get("current_races")
    if current:
        lines.append("## Current race predictions")
        lines += render_current_race_table(current)
        lines.append("")
        pd.DataFrame([
            {"distance_m": p.distance_m, "central_time_s": p.central_time_s,
             "low_s": p.low_s, "high_s": p.high_s,
             "pace_s_per_km": p.pace_s_per_km, "confidence": p.confidence}
            for p in current
        ]).to_csv(out_dir / "race_predictions.csv", index=False)
        for p in current:
            caveats.update(p.caveats)

    for label, splits in (results.get("splits") or {}).items():
        lines.append(f"## Optimized splits — {label}")
        rationale = splits.attrs.get("rationale", "")
        if rationale:
            lines.append(f"_{rationale}_")
        lines.append("")
        lines.append(splits.to_string(index=False))
        lines.append("")
        splits.to_csv(out_dir / f"splits_{label}.csv", index=False)

    proj = results.get("projection")
    if proj is not None:
        lines.append(f"## Projection — {label_for(proj.distance_m)} on {proj.target_date}")
        lines.append(
            f"- Predicted: {_fmt_time(proj.mid.central_time_s)} "
            f"({_fmt_time(proj.low_time_s)}–{_fmt_time(proj.high_time_s)})"
        )
        lines.append(f"- Horizon: {proj.weeks:.1f} weeks")
        lines.append("")
        caveats.update(proj.assumptions)

    det = results.get("detrain")
    if det is not None:
        lines.append(f"## Effect of a {det.break_days}-day break — {label_for(det.distance_m)}")
        lines.append(f"- Before: {_fmt_time(det.time_before_s)}")
        lines.append(
            f"- After: {_fmt_time(det.time_after_s)} "
            f"(+{_fmt_time(det.time_after_s - det.time_before_s)})"
        )
        lines.append(f"- Pace change: +{det.pace_delta_s_per_km:.1f} s/km")
        if det.hr_rise_bpm is not None:
            lines.append(f"- Est. submaximal HR rise at a given pace: +{det.hr_rise_bpm:.0f} bpm")
        lines.append("")
        caveats.update(det.caveats)

    if caveats:
        lines.append("## Caveats")
        for c in sorted(caveats):
            lines.append(f"- {c}")
        lines.append("")

    path = out_dir / "predictions.md"
    path.write_text("\n".join(lines))
    return path
