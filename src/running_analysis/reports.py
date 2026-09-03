"""Assemble the markdown report + companion CSVs from analysis outputs.

The markdown report is the plain-text twin of ``html_report``: same numbers,
same order, rendered as pipe tables so it stays readable in a terminal, a diff
or a git forge. Paces are formatted as min/km throughout.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from . import formatting as fmt
from .config import DEFAULTS, AnalysisConfig

_PACE_ZONE_PURPOSE = {
    'E': 'Easy / long run',
    'M': 'Marathon',
    'T': 'Threshold / tempo',
    'I': 'Interval (vVO2max)',
    'R': 'Repetition / speed',
}


def _md_table(headers: list[str], rows: list[list[str]]) -> list[str]:
    """Render a markdown pipe table; empty rows render as a placeholder line."""
    if not rows:
        return ['_No data._']
    out = [
        '| ' + ' | '.join(headers) + ' |',
        '| ' + ' | '.join('---' for _ in headers) + ' |',
    ]
    out += ['| ' + ' | '.join(row) + ' |' for row in rows]
    return out


def _frame_table(df: pd.DataFrame, max_rows: int) -> list[str]:
    """Render a frame as a markdown table, rounding floats and capping rows."""
    if df is None or df.empty:
        return ['_No data._']
    view = df.head(max_rows)
    rows = []
    for row in view.itertuples(index=False):
        cells = []
        for value in row:
            if isinstance(value, float):
                cells.append(f'{value:,.3f}')
            elif isinstance(value, pd.Timestamp):
                cells.append(value.strftime('%Y-%m-%d'))
            else:
                cells.append(str(value))
        rows.append(cells)
    out = _md_table([str(c) for c in view.columns], rows)
    if len(df) > max_rows:
        out.append('')
        out.append(f'_Showing {max_rows} of {len(df)} rows; full data in the CSV._')
    return out


def _athlete_lines(athlete: dict) -> list[str]:
    hr_max, hr_rest, vdot = (
        athlete.get('hr_max'),
        athlete.get('hr_rest'),
        athlete.get('vdot'),
    )
    hr_zones = athlete.get('hr_zones') or {}
    pace_zones = athlete.get('pace_zones') or {}
    if not any((hr_max, hr_rest, vdot, hr_zones, pace_zones)):
        return []
    lines = ['## Athlete Profile', '']
    rows = []
    if hr_max is not None:
        rows.append(['HR max', f'{fmt.fmt_num(hr_max, 0)} bpm'])
    if hr_rest is not None:
        rows.append(['HR rest', f'{fmt.fmt_num(hr_rest, 0)} bpm'])
    if vdot is not None:
        rows.append(['VDOT', fmt.fmt_num(vdot, 1)])
    lines += _md_table(['Metric', 'Value'], rows)
    lines.append('')
    if pace_zones:
        lines += ['### Pace zones (min/km)', '']
        lines += _md_table(
            ['Zone', 'Purpose', 'Pace'],
            [
                [zone, _PACE_ZONE_PURPOSE.get(zone, ''), fmt.fmt_pace_range(lo, hi)]
                for zone, (lo, hi) in pace_zones.items()
            ],
        )
        lines.append('')
    if hr_zones:
        lines += ['### Heart-rate zones', '']
        lines += _md_table(
            ['Zone', 'Heart rate'],
            [[zone, f'{lo:.0f}-{hi:.0f} bpm'] for zone, (lo, hi) in hr_zones.items()],
        )
        lines.append('')
    return lines


def _insight_lines(results: dict) -> list[str]:
    items = results.get('insights') or []
    if not items:
        return []
    lines = ['## Key Insights', '']
    for insight in items:
        tier = insight.tier.upper()
        suffix = (
            '' if insight.confidence == 'observed' else f' _({insight.confidence})_'
        )
        lines.append(f'### [{tier}] {insight.title}{suffix}')
        lines.append(insight.detail)
        if insight.action:
            lines.append('')
            lines.append(f'**Do:** {insight.action}')
        lines.append('')
    return lines


def _recent_runs_lines(results: dict, cfg: AnalysisConfig) -> list[str]:
    detail = results.get('detail')
    if detail is None or detail.empty:
        return []
    recent = detail.tail(cfg.report_recent_runs).iloc[::-1]
    rows = [
        [
            fmt.fmt_date(row.start_time_local),
            f'{fmt.fmt_km(row.distance_m)} km',
            fmt.fmt_duration(row.duration_s),
            fmt.fmt_pace(row.avg_pace_s_per_km),
            fmt.fmt_pace(row.gap_pace_s_per_km),
            fmt.fmt_num(row.avg_hr, 0),
            fmt.fmt_num(row.perf_index, 2),
            fmt.fmt_num(row.ef, 3),
            fmt.fmt_pct(row.decoupling_pct, 1),
            str(row.pacing) if isinstance(row.pacing, str) else fmt.MISSING,
            fmt.fmt_num(row.trimp, 0),
        ]
        for row in recent.itertuples()
    ]
    return [
        '## Recent Runs',
        '',
        *_md_table(
            [
                'Date',
                'Distance',
                'Time',
                'Pace',
                'GAP',
                'Avg HR',
                'Perf index',
                'EF',
                'Decoupling',
                'Pacing',
                'TRIMP',
            ],
            rows,
        ),
        '',
    ]


def write_report(results: dict, out_dir: Path, cfg: AnalysisConfig = DEFAULTS) -> Path:
    """Write ``report.md`` and the companion CSVs.

    Args:
        results: The analysis result bundle (see ``cli.run_analysis``).
        out_dir: Output directory; created if missing.
        cfg: Analysis configuration (row caps for the tables).

    Returns:
        The path of the markdown report.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    lines: list[str] = ['# Running Analysis Report', '']
    lines.append(f'**Runner type:** {results.get("runner_type", "unknown")}')
    lines.append('')

    lines += _insight_lines(results)
    lines += _athlete_lines(results.get('athlete') or {})

    lines.append('## Factors')
    lines.append('')
    factors = results.get('factors')
    if factors is not None:
        lines.append(
            f'Cross-validated R^2: {factors.cv_r2_mean:.2f} '
            f'(+/- {factors.cv_r2_std:.2f})'
        )
        lines.append('')
        lines += _frame_table(factors.importances, cfg.report_table_rows)
        factors.importances.to_csv(out_dir / 'factor_importances.csv', index=False)
    else:
        lines.append('_Not enough data to attribute factors._')
    lines.append('')

    lines.append('## Progression')
    lines.append('')
    for name, df in (results.get('progression') or {}).items():
        lines.append(f'### {name}')
        lines.append('')
        lines += _frame_table(df, cfg.report_table_rows)
        df.to_csv(out_dir / f'progression_{name}.csv', index=False)
        lines.append('')

    lines.append('## Training Load')
    lines.append('')
    for name, df in (results.get('training_load') or {}).items():
        lines.append(f'### {name}')
        lines.append('')
        lines += _frame_table(df, cfg.report_table_rows)
        df.to_csv(out_dir / f'training_load_{name}.csv', index=False)
        lines.append('')

    weekly = results.get('weekly')
    if weekly is not None and not weekly.empty:
        lines += ['## Weekly Summary', '']
        lines += _md_table(
            ['Week of', 'Runs', 'Distance', 'Time', 'TRIMP', 'Easy share'],
            [
                [
                    fmt.fmt_date(row.week_start),
                    str(int(row.runs)),
                    f'{row.distance_km:.1f} km',
                    fmt.fmt_duration(row.duration_s),
                    f'{row.trimp:,.0f}',
                    fmt.fmt_pct(
                        row.easy_share * 100.0 if pd.notna(row.easy_share) else None
                    ),
                ]
                for row in weekly.tail(cfg.report_table_rows).itertuples()
            ],
        )
        weekly.to_csv(out_dir / 'weekly_summary.csv', index=False)
        lines.append('')

    lines += _recent_runs_lines(results, cfg)
    detail = results.get('detail')
    if detail is not None and not detail.empty:
        detail.to_csv(out_dir / 'run_detail.csv', index=False)

    for chart in results.get('chart_paths') or []:
        lines.append(f'![{Path(chart).stem}]({Path(chart).name})')
    lines.append('')

    html_path = results.get('html_report')
    if html_path:
        lines.append(
            f'Full interactive report: [{Path(html_path).name}]({Path(html_path).name})'
        )
        lines.append('')

    lines.append('## Caveats')
    lines.append('')
    for c in results.get('caveats') or []:
        lines.append(f'- {c}')
    lines.append('')

    report_path = out_dir / 'report.md'
    report_path.write_text('\n'.join(lines))
    return report_path
