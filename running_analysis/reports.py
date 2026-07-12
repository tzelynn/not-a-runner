"""Assemble a markdown report + companion CSVs from analysis outputs."""
from __future__ import annotations

from pathlib import Path

import pandas as pd


def write_report(results: dict, out_dir: Path) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    lines: list[str] = ["# Running Analysis Report", ""]

    lines.append(f"**Runner type:** {results.get('runner_type', 'unknown')}")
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
    for c in results.get("caveats") or []:
        lines.append(f"- {c}")
    lines.append("")

    report_path = out_dir / "report.md"
    report_path.write_text("\n".join(lines))
    return report_path
