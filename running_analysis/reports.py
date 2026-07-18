"""Assemble a markdown report + companion CSVs from analysis outputs."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from . import predict_reports


def write_report(results: dict, out_dir: Path) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    lines: list[str] = ["# Running Analysis Report", ""]

    lines.append(f"**Runner type:** {results.get('runner_type', 'unknown')}")
    lines.append("")

    athlete = results.get("athlete") or {}
    hr_max = athlete.get("hr_max")
    hr_rest = athlete.get("hr_rest")
    vdot = athlete.get("vdot")
    hr_zones = athlete.get("hr_zones") or {}
    pace_zones = athlete.get("pace_zones") or {}
    if any(v is not None for v in (hr_max, hr_rest, vdot)) or hr_zones or pace_zones:
        lines.append("## Athlete Profile")
        if hr_max is not None:
            lines.append(f"- HR max: {hr_max:.1f}")
        if hr_rest is not None:
            lines.append(f"- HR rest: {hr_rest:.1f}")
        if vdot is not None:
            lines.append(f"- VDOT: {vdot:.1f}")
        if hr_zones:
            lines.append("- HR zones:")
            for name, (lo, hi) in hr_zones.items():
                lines.append(f"  - {name}: {lo:.1f}-{hi:.1f} bpm")
        if pace_zones:
            lines.append("- Pace zones:")
            for name, (lo, hi) in pace_zones.items():
                lines.append(f"  - {name}: {lo:.1f}-{hi:.1f} sec/km")
        lines.append("")

    current_races = results.get("current_races")
    if current_races:
        lines.append("## Current Race Predictions")
        lines += predict_reports.render_current_race_table(current_races)
        lines.append("")

    factors = results.get("factors")
    lines.append("## Factors")
    if factors is not None:
        lines.append(f"Cross-validated R^2: {factors.cv_r2_mean:.2f} (+/- {factors.cv_r2_std:.2f})")
        lines.append("")
        lines.append(factors.importances.to_string(index=False))
        factors.importances.to_csv(out_dir / "factor_importances.csv", index=False)
    else:
        lines.append("_Not enough data to attribute factors._")
    lines.append("")

    lines.append("## Progression")
    for name, df in (results.get("progression") or {}).items():
        lines.append(f"### {name}")
        lines.append(df.head(20).to_string(index=False))
        df.to_csv(out_dir / f"progression_{name}.csv", index=False)
        lines.append("")

    lines.append("## Training Load")
    for name, df in (results.get("training_load") or {}).items():
        lines.append(f"### {name}")
        lines.append(df.head(20).to_string(index=False))
        df.to_csv(out_dir / f"training_load_{name}.csv", index=False)
        lines.append("")

    for chart in results.get("chart_paths") or []:
        lines.append(f"![{Path(chart).stem}]({Path(chart).name})")
    lines.append("")

    lines.append("## Caveats")
    caveats_out = list(results.get("caveats") or [])
    for p in results.get("current_races") or []:
        for c in p.caveats:
            if c not in caveats_out:
                caveats_out.append(c)
    for c in caveats_out:
        lines.append(f"- {c}")
    lines.append("")

    report_path = out_dir / "report.md"
    report_path.write_text("\n".join(lines))
    return report_path
