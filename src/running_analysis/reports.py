"""Assemble the markdown report + companion CSVs from analysis outputs.

The markdown report is the plain-text twin of ``html_report``: same numbers,
same order, rendered as pipe tables so it stays readable in a terminal, a diff
or a git forge. Paces are formatted as min/km throughout.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from . import endurance as endurance_mod
from . import formatting as fmt
from . import glossary, norms
from . import readouts as readouts_mod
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


def _howto_lines(key: str, lead: str = '') -> list[str]:
    """The glossary's "how to move this" line for one term, if it has one."""
    term = glossary.term(key)
    if term is None or not term.improve:
        return []
    label = glossary.improve_label(term.direction)
    lines = [f'{lead}**{label}:** {term.improve}', '']
    if term.improve_source:
        lines += [f'_Guidance: {term.improve_source}_', '']
    return lines


def _athlete_lines(athlete: dict) -> list[str]:
    """The zones the plan's sessions are run in, and the profile behind them."""
    hr_max, hr_rest, vdot = (
        athlete.get('hr_max'),
        athlete.get('hr_rest'),
        athlete.get('vdot'),
    )
    hr_zones = athlete.get('hr_zones') or {}
    pace_zones = athlete.get('pace_zones') or {}
    if not any((hr_max, hr_rest, vdot, hr_zones, pace_zones)):
        return []
    lines = ['## Your Paces and Zones', '']
    rows = []
    if hr_max is not None:
        rows.append(['HR max', f'{fmt.fmt_num(hr_max, 0)} bpm'])
    if hr_rest is not None:
        rows.append(['HR rest', f'{fmt.fmt_num(hr_rest, 0)} bpm'])
    if vdot is not None:
        rows.append(['VDOT', fmt.fmt_num(vdot, 1)])
    lines += _md_table(['Metric', 'Value'], rows)
    lines.append('')
    if vdot is not None:
        lines += _howto_lines(
            'vdot', 'VDOT is the number every pace zone below is cut from. '
        )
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


def _benchmark_lines(results: dict) -> list[str]:
    """Render the reference-distribution comparisons as markdown."""
    comparisons = results.get('benchmarks') or []
    lines = ['## How You Compare', '']
    if not comparisons:
        lines += [
            'Reference distributions are matched to an age band and sex, and '
            'neither is in the Garmin export. Re-run with `--age` and `--sex` '
            '(e.g. `running-analysis analyze --age 38 --sex F`) to place your '
            'profile in the published distributions.',
            '',
        ]
        return lines
    for comparison in comparisons:
        norm = comparison.norm
        unit = f' {comparison.unit}' if comparison.unit else ''
        column = (
            f'{comparison.label} ({comparison.unit})'
            if comparison.unit
            else comparison.label
        )
        digits = 0 if comparison.unit == 'bpm' else 1
        lines.append(f'### {column}')
        lines.append('')
        lines.append(
            f'Your {fmt.fmt_inline_label(comparison.label)} of '
            f'{fmt.fmt_num(comparison.value, digits)}{unit} sits '
            f'{comparison.summary}.'
        )
        lines.append('')
        lines.append(
            f'**Which way is better:** {glossary.direction_phrase(norm.better)}. '
            f'{norms.placement_verdict(comparison)}'
        )
        lines.append('')
        rows = [
            [f'{int(pct)}th percentile', fmt.fmt_num(float(value), digits)]
            for pct, value in sorted(norm.percentiles.items())
        ]
        rows.append(
            [
                f'**You ({fmt.fmt_ordinal(comparison.percentile)})**',
                f'**{fmt.fmt_num(comparison.value, digits)}**',
            ]
        )
        lines += _md_table(['Reference point', column], rows)
        lines.append('')
        lines += _howto_lines(comparison.metric)
        modelled = (
            ' Percentiles are modelled from a published mean and SD.'
            if norm.modelled
            else ''
        )
        lines.append(f'_Cohort: {norm.cohort}.{modelled} {norm.caveat}_')
        lines.append('')
        lines.append(f'_Source: {norm.source}_')
        lines.append('')
    unbenchmarked = ', '.join(
        glossary.TERMS[key].name
        for key in norms.unbenchmarked_metrics()
        if key in glossary.TERMS
    )
    lines.append(
        f'_No published population distribution exists for {unbenchmarked}; '
        'those carry an interpretation range in the glossary instead._'
    )
    lines.append('')
    if not any(c.norm.age_banded for c in comparisons):
        lines.append(
            '_Only the sex-specific comparisons could be built — re-run with '
            '`--age` to add the age-banded ones._'
        )
        lines.append('')
    return lines


def _glossary_lines() -> list[str]:
    """Render the full glossary of technical terms as markdown."""
    lines = [
        '## What the Terms Mean',
        '',
        'What each metric measures, which way is the better way for it to move, '
        'and what actually moves it.',
        '',
    ]
    for term in glossary.entries():
        unit = f' ({term.unit})' if term.unit else ''
        direction = glossary.direction_phrase(term.direction)
        lines.append(f'**{term.name}{unit}** _({direction})_ — {term.definition}')
        if term.improve:
            lines.append('')
            lines.append(f'_{glossary.improve_label(term.direction)}:_ {term.improve}')
        if term.improve_source:
            lines.append('')
            lines.append(f'_Guidance: {term.improve_source}_')
        if term.reference:
            lines.append('')
            lines.append(f'_Reference: {term.reference}_')
        if term.source:
            lines.append('')
            lines.append(f'_Source: {term.source}_')
        lines.append('')
    return lines


def _insight_block(items: list, heading: str, blurb: str) -> list[str]:
    """One group of findings under its own heading."""
    if not items:
        return []
    lines = [f'## {heading}', '', blurb, '']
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


def _insight_lines(results: dict) -> list[str]:
    """Findings that argue for a change first, the rest of them after."""
    items = results.get('insights') or []
    if not items:
        return []
    urgent = [i for i in items if i.tier in ('critical', 'warning')]
    rest = [i for i in items if i not in urgent]
    return _insight_block(
        urgent,
        'What Needs Attention',
        'The findings that argue for a change to the plan above, most pressing '
        'first. Anything model-dependent carries its confidence tier.',
    ) + _insight_block(
        rest,
        'Everything Else the Data Found',
        'What is working, and the context behind the numbers. Nothing here asks '
        'for a change.',
    )


def _plan_lines(results: dict) -> list[str]:
    """The lead section: what to run over the coming week, and why."""
    week = results.get('plan')
    if week is None:
        return []
    lines = [
        '## Your Week',
        '',
        'What the last four weeks of training say to run over the next seven '
        'days. Everything below this section is the evidence for it.',
        '',
        f'### {week.headline}',
        '',
    ]
    lines += [f'- {reason}' for reason in week.reasons]
    lines.append('')
    lines += [f'**Run next:** {week.next_run}', '', week.next_run_reason, '']
    lines += [f'**Volume:** {week.volume_line}', '']
    lines += [f'**Intensity:** {week.intensity_line}', '']
    if week.sessions:
        lines += ["### The Week's Sessions", '']
        lines += _md_table(
            ['Session', 'How many', 'What to run', 'What it is for'],
            [[s.name, f'x{s.count}', s.detail, s.note] for s in week.sessions],
        )
        lines.append('')
    lines += ['### What to Change', '']
    if week.fixes:
        lines += [
            f'- **{item.verdict}** ({item.runs} of your recent runs) — {item.advice}'
            for item in week.fixes
        ]
    else:
        lines.append(
            '_Nothing in the recent window needs changing — every run was '
            'executed the way its session type asks for._'
        )
    lines += [
        '',
        '_Distances are targets, not prescriptions. Pace zones are flat-ground '
        'targets; in heat or on hills, run the effort._',
        '',
    ]
    return lines


def _status_lines(results: dict) -> list[str]:
    """The handful of numbers the plan was decided from."""
    stats = results.get('headline') or {}
    if not stats:
        return []
    easy = stats.get('easy_share')
    rows = [
        [
            'Performance index (last 10 runs)',
            fmt.fmt_num(stats.get('perf_index'), 2),
            'grade- and heat-neutralised speed per unit of HR reserve',
        ],
        [
            'Weekly volume',
            f'{fmt.fmt_num(stats.get("weekly_km"), 1)} km',
            'mean of the last 4 complete weeks',
        ],
        [
            'Easy share',
            fmt.fmt_pct(easy * 100.0 if easy is not None else None, 0),
            'of the last 28 days, target 80%',
        ],
        ['ACWR', fmt.fmt_num(stats.get('acwr'), 2), 'sweet spot 0.8-1.3'],
        [
            'Form',
            fmt.fmt_num(stats.get('form'), 0),
            f'on fitness {fmt.fmt_num(stats.get("fitness"), 0)}',
        ],
    ]
    delta = stats.get('perf_index_delta_pct')
    lines = ['## Where You Stand', '']
    if delta is not None:
        lines += [
            f'Performance index is {fmt.fmt_signed(delta, 1, "%")} against the '
            'previous 10 runs.',
            '',
        ]
    lines += _md_table(['Metric', 'Value', 'What it is'], rows)
    lines.append('')
    return lines


def _form_cell(read) -> str:
    """The "vs recent form" cell: a signed move against the athlete's median."""
    if read is None or read.form_direction is None:
        return fmt.MISSING
    if read.form_direction == readouts_mod.FLAT:
        return 'in line'
    return fmt.fmt_signed(read.form_delta_pct, 0, '%')


def _recent_runs_lines(results: dict, cfg: AnalysisConfig) -> list[str]:
    """Recent runs as a plain-language reading, then the numbers behind it."""
    detail = results.get('detail')
    if detail is None or detail.empty:
        return []
    recent = detail.tail(cfg.report_recent_runs).iloc[::-1]
    reads = {r.activity_id: r for r in (results.get('readouts') or [])}
    rows = []
    for row in recent.itertuples():
        read = reads.get(str(row.activity_id))
        rows.append(
            [
                fmt.fmt_date(row.start_time_local),
                f'{fmt.fmt_km(row.distance_m)} km',
                fmt.fmt_duration(row.duration_s),
                fmt.fmt_pace(row.avg_pace_s_per_km),
                read.session if read else fmt.MISSING,
                _form_cell(read),
                f'**{read.verdict}** — {read.detail}' if read else fmt.MISSING,
            ]
        )
    lines = [
        '## What Your Recent Runs Said',
        '',
        'Each run read against the kind of session it was: whether it was '
        'executed the way that session asks for, and how it compares with your '
        'own recent form for the effort it cost. The changes these runs argue '
        'for are in the plan at the top.',
        '',
        *_md_table(
            [
                'Date',
                'Distance',
                'Time',
                'Pace',
                'Session',
                'vs recent form',
                'What it says',
            ],
            rows,
        ),
        '',
    ]
    lines += ['### The Numbers Behind Them', '']
    lines += _md_table(
        ['Date', 'GAP', 'Avg HR', 'Perf index', 'EF', 'Decoupling', 'Pacing', 'TRIMP'],
        [
            [
                fmt.fmt_date(row.start_time_local),
                fmt.fmt_pace(row.gap_pace_s_per_km),
                fmt.fmt_num(row.avg_hr, 0),
                fmt.fmt_num(row.perf_index, 2),
                fmt.fmt_num(row.ef, 3),
                fmt.fmt_pct(row.decoupling_pct, 1),
                str(row.pacing) if isinstance(row.pacing, str) else fmt.MISSING,
                fmt.fmt_num(row.trimp, 0),
            ]
            for row in recent.itertuples()
        ],
    )
    lines.append('')
    return lines


def _progression_lines(results: dict, out_dir: Path, cfg: AnalysisConfig) -> list[str]:
    """Best efforts and the progression frames, kept short; the CSVs hold the rest."""
    lines = ['## Performance and Progression', '']
    best = results.get('best_efforts')
    if best is not None and not best.empty:
        lines += ['### Best effort at each standard distance', '']
        lines += _md_table(
            ['Distance', 'Best pace', 'Time', 'Actual distance', 'Date'],
            [
                [
                    f'{int(row.distance_bucket_m / 1000)} km',
                    fmt.fmt_pace(row.pace_s_per_km),
                    fmt.fmt_duration(row.duration_s),
                    f'{fmt.fmt_km(row.distance_m)} km',
                    fmt.fmt_date(row.start_time_local),
                ]
                for row in best.itertuples()
            ],
        )
        lines.append('')
    written = []
    for name, df in (results.get('progression') or {}).items():
        df.to_csv(out_dir / f'progression_{name}.csv', index=False)
        written.append(f'progression_{name}.csv')
    if 'pace_duration_curve' in (results.get('progression') or {}):
        curve = results['progression']['pace_duration_curve']
        if curve is not None and not curve.empty:
            lines += ['### Pace-duration curve', '']
            lines += _frame_table(curve, cfg.report_table_rows)
            lines.append('')
    if written:
        lines += [
            '_Per-run progression data: ' + ', '.join(f'`{n}`' for n in written) + '._',
            '',
        ]
    return lines


def _training_load_lines(
    results: dict, out_dir: Path, cfg: AnalysisConfig
) -> list[str]:
    """The week-by-week table and the load state; the daily series stay in CSV."""
    lines = ['## Training Load', '']
    written = []
    for name, df in (results.get('training_load') or {}).items():
        df.to_csv(out_dir / f'training_load_{name}.csv', index=False)
        written.append(f'training_load_{name}.csv')
    weekly = results.get('weekly')
    if not written and (weekly is None or weekly.empty):
        lines += ['_Not enough heart-rate data to model training load._', '']
        return lines
    lines += [
        'TRIMP weights every minute by heart-rate reserve, so intensity and '
        'duration land on one scale. Acute:chronic and the Banister model are '
        'directional at this data scale — read the shape, not the digits.',
        '',
    ]
    if weekly is not None and not weekly.empty:
        lines += ['### Recent weeks', '']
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
    if written:
        lines += ['_Daily series: ' + ', '.join(f'`{n}`' for n in written) + '._', '']
    return lines


def _factor_lines(results: dict, out_dir: Path, cfg: AnalysisConfig) -> list[str]:
    """Which wellness features track the performance index, with the caveat."""
    lines = ['## What Predicts Your Performance', '']
    factors = results.get('factors')
    if factors is None:
        lines += [
            '_Not enough scored runs joined to wellness days to fit the '
            'model (20 minimum)._',
            '',
        ]
        return lines
    lines += [
        f'Elastic net over daily wellness features, cross-validated on '
        f'time-ordered splits: R^2 = {factors.cv_r2_mean:.2f} '
        f'(+/- {factors.cv_r2_std:.2f}). Predictive, not causal.',
        '',
    ]
    lines += _frame_table(factors.importances, cfg.report_table_rows)
    factors.importances.to_csv(out_dir / 'factor_importances.csv', index=False)
    lines.append('')
    caveat = getattr(factors, 'caveat', None)
    if caveat:
        lines += [f'_{caveat}_', '']
    return lines


def write_report(results: dict, out_dir: Path, cfg: AnalysisConfig = DEFAULTS) -> Path:
    """Write ``report.md`` and the companion CSVs.

    The order is the HTML report's order: the decision for the coming week
    first, then the evidence behind it, and the reference material last. Long
    per-day and per-run series are written as CSVs and pointed at rather than
    dumped into the prose.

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

    lines += _plan_lines(results)
    lines += _status_lines(results)
    lines += _insight_lines(results)
    lines += _recent_runs_lines(results, cfg)
    lines += _athlete_lines(results.get('athlete') or {})
    lines += _progression_lines(results, out_dir, cfg)
    lines += _training_load_lines(results, out_dir, cfg)
    lines += _benchmark_lines(results)
    lines += _factor_lines(results, out_dir, cfg)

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

    lines += _glossary_lines()

    lines.append('## Caveats')
    lines.append('')
    lines.append(f'**Runner type:** {results.get("runner_type", "unknown")}')
    lines.append('')
    for c in results.get('caveats') or []:
        lines.append(f'- {c}')
    lines.append('')

    report_path = out_dir / 'report.md'
    report_path.write_text('\n'.join(lines))
    return report_path


def _race_headline_lines(plan) -> list[str]:
    """The prediction, its range and the tier that produced it."""
    prediction = plan.prediction
    lines = [f'# Your {plan.distance_label} on {plan.race_date}', '']
    if prediction is None:
        lines += ['_No prediction could be computed._', '']
        return lines
    pace = prediction.time_s / (plan.distance_m / 1000.0)
    lines += _md_table(
        ['What', 'Value'],
        [
            ['Predicted time', fmt.fmt_duration(prediction.time_s)],
            [
                f'{prediction.interval_pct:.0f}% range',
                f'{fmt.fmt_duration(prediction.lo_s)} – '
                f'{fmt.fmt_duration(prediction.hi_s)}',
            ],
            ['Race pace', fmt.fmt_pace(pace)],
            ['Projected fitness (VDOT)', fmt.fmt_num(prediction.vdot, 1)],
            ['Weeks of training', str(len(plan.weeks))],
            ['Confidence', plan.confidence],
        ],
    )
    lines.append('')
    if prediction.caveat:
        lines += [prediction.caveat, '']
    return lines


def _race_goal_lines(plan) -> list[str]:
    """The goal verdict, what it would require, and what the block delivers."""
    goal = plan.goal
    if goal is None:
        return []
    lines = ['## Can You Hit Your Target', '']
    rows = [
        ['Your target', fmt.fmt_duration(goal.goal_s)],
        ['Target pace', fmt.fmt_pace(goal.goal_pace_s_per_km)],
        ['Chance of hitting it', fmt.fmt_pct(goal.probability * 100.0)],
        ['Verdict', goal.verdict],
        ['This block delivers', fmt.fmt_duration(goal.achievable_time_s)],
    ]
    if goal.required_gain_per_week is not None:
        rows.append(
            [
                'Fitness gain the goal needs',
                f'{goal.required_gain_per_week:.2f} VDOT a week',
            ]
        )
        rows.append(
            [
                'Fastest rate the literature supports',
                f'{goal.max_plausible_gain_per_week:.2f} VDOT a week',
            ]
        )
    if goal.achievable_date is not None:
        rows.append(['Date this would be reachable', str(goal.achievable_date)])
    lines += _md_table(['What', 'Value'], rows)
    lines.append('')
    if goal.gaps:
        lines += ['### Where the Time Goes', '']
        lines += [f'- {g}' for g in goal.gaps]
        lines.append('')
    if goal.suggestions:
        lines += ['### What Would Change It', '']
        lines += [f'- {s}' for s in goal.suggestions]
        lines.append('')
    return lines


def _race_week_lines(plan, out_dir: Path) -> list[str]:
    """The week-by-week projection, with the long frames left to the CSVs."""
    lines = ['## Week by Week to Race Day', '']
    rows = [
        [
            str(week.week_start.date()),
            week.phase,
            fmt.fmt_planned_volume(week.volume_km, week.inactive, 'away'),
            fmt.fmt_num(week.vdot, 1),
            fmt.fmt_duration(week.predicted_s),
            f'{fmt.fmt_duration(week.lo_s)} – {fmt.fmt_duration(week.hi_s)}',
        ]
        for week in plan.weeks
    ]
    lines += _md_table(
        ['Week', 'Phase', 'Volume (km)', 'Fitness', 'Predicted', 'Range'], rows
    )
    lines.append('')
    # The HTML twin carries these in the weekly-volume table's Note column. A
    # week marked away needs the sentence saying whether the training stops or
    # only shrinks, or the volume beside it cannot be read.
    away = [w for w in plan.weeks if w.inactive and w.note]
    if away:
        lines += [f'- **{w.week_start.date()}** — {w.note}' for w in away]
        lines.append('')
    pd.DataFrame(
        [
            {
                'week_start': week.week_start,
                'weeks_to_race': week.weeks_to_race,
                'phase': week.phase,
                'volume_km': week.volume_km,
                'easy_km': week.easy_km,
                'quality_km': week.quality_km,
                'trimp': week.trimp,
                'vdot': week.vdot,
                'vdot_lo': week.vdot_lo,
                'vdot_hi': week.vdot_hi,
                'predicted_s': week.predicted_s,
                'lo_s': week.lo_s,
                'hi_s': week.hi_s,
                'inactive': week.inactive,
                'note': week.note,
            }
            for week in plan.weeks
        ]
    ).to_csv(out_dir / 'race_projection.csv', index=False)
    lines += ['_Full weekly series: `race_projection.csv`._', '']
    return lines


def _race_block_lines(plan, out_dir: Path) -> list[str]:
    """Every week's sessions, priced in that week's projected zones."""
    lines = ['## The Block', '']
    rows = []
    for week in plan.weeks:
        for session in week.sessions:
            rows.append(
                [
                    str(week.week_start.date()),
                    week.phase,
                    session.name,
                    str(session.count),
                    session.detail,
                ]
            )
    lines += _md_table(['Week', 'Phase', 'Session', 'How many', 'What to run'], rows)
    lines.append('')
    pd.DataFrame(
        rows, columns=['week_start', 'phase', 'session', 'count', 'detail']
    ).to_csv(out_dir / 'race_block.csv', index=False)
    lines += ['_Full block: `race_block.csv`._', '']
    return lines


def _race_profile_lines(plan) -> list[str]:
    """The three personalised adjustments, and what each one moved.

    The markdown twin of ``race_html._why_not_calculator``, in the same place
    in the order: directly after the headline, because it is what changes the
    decision.
    """
    prediction = plan.prediction
    if prediction is None:
        return []
    derate = prediction.derate
    endurance = plan.endurance
    moved_s = (
        prediction.time_s - prediction.raw_time_s
        if prediction.raw_time_s is not None
        else None
    )

    rows = [
        [
            'Your endurance index',
            fmt.fmt_num(endurance.ei, 1) if endurance else fmt.MISSING,
            f'the tables assume {fmt.fmt_num(prediction.daniels_ei, 1)}',
        ],
        [
            'Long-run durability',
            fmt.fmt_pct(plan.durability.decoupling_pct, 1)
            if plan.durability and plan.durability.decoupling_pct is not None
            else fmt.MISSING,
            'decoupling; under 5% is good',
        ],
        [
            'Durability adjustment',
            f'{derate.durability_pct:+.1f}%' if derate else fmt.MISSING,
            'deviation from typical, not the whole decline',
        ],
        [
            'Readiness adjustment',
            f'{derate.readiness_pct:+.1f}%' if derate else fmt.MISSING,
            'from weekly volume and longest run',
        ],
        [
            'Total adjustment',
            fmt.fmt_duration(abs(moved_s)) if moved_s is not None else fmt.MISSING,
            _moved_word(moved_s),
        ],
    ]

    lines = [
        '## Why This Is Not The Calculator Time',
        '',
        'What your own data says that a one-number model cannot.',
        '',
        *_md_table(['What was measured', 'Value', 'Against what'], rows),
        '',
    ]
    if endurance is not None:
        lines += [
            endurance_mod.endurance_verdict(endurance, prediction.daniels_ei),
            '',
        ]
    if derate is not None and derate.reasons:
        lines += [f'- {r}' for r in derate.reasons]
        lines.append('')
    lines += [
        "The magnitudes these are sized against are published; the "
        "coefficients turning them into a percentage of race pace are this "
        "report's own model, not a fitted one.",
        '',
    ]
    return lines


def _moved_word(moved_s: float | None) -> str:
    if moved_s is None or abs(moved_s) < 1.0:
        return 'nothing to adjust'
    return 'added to the prediction' if moved_s > 0 else 'taken off the prediction'


def _member_reach(member) -> str:
    """How far a member had to extrapolate, in words."""
    if not member.anchor_s:
        return 'fitted at this distance'
    anchor = fmt.fmt_duration(member.anchor_s)
    if member.extrapolation is None:
        return anchor
    return f'{anchor} ({member.extrapolation:.1f}x out, log scale)'


def _race_model_lines(plan) -> list[str]:
    """Every ensemble member, used or not, with its citation."""
    prediction = plan.prediction
    if prediction is None:
        return []
    rows = []
    for member in prediction.members:
        if member.time_s is None:
            rows.append(
                [
                    member.name,
                    f'_{member.unavailable_reason}_',
                    fmt.MISSING,
                    fmt.MISSING,
                    member.source,
                ]
            )
        else:
            rows.append(
                [
                    member.name,
                    fmt.fmt_duration(member.time_s),
                    f'±{fmt.fmt_duration(member.sigma_s)}',
                    _member_reach(member),
                    member.source,
                ]
            )
    return [
        '## How This Was Predicted',
        '',
        'Five published models, each computed where it applies. They are '
        'combined by how confident each one is, and a model asked to reach a '
        'long way past the effort it stands on is trusted less than one that '
        'is not. Two of them re-price the same estimate rather than offering a '
        'second opinion, so they are pooled into one vote first. Only the '
        'disagreement their own error bars do not already account for widens '
        'the range.',
        '',
        *_md_table(
            ['Model', 'Predicts', 'Its own error', 'Extrapolates from', 'Source'],
            rows,
        ),
        '',
    ]


def write_race_report(
    bundle: dict, out_dir: Path, cfg: AnalysisConfig = DEFAULTS
) -> Path:
    """Write ``race_report.md`` and its companion CSVs.

    The plain-text twin of ``race_html``: same numbers, same order, rendered as
    pipe tables, with the long per-week frames written out and pointed at rather
    than dumped into the prose.

    Args:
        bundle: ``race`` (a ``raceplan.RacePlan`` or ``None``), ``caveats``, and
            ``refusal`` when there is no plan.
        out_dir: Directory to write into; created if missing.
        cfg: Analysis configuration.

    Returns:
        The path written.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    plan = bundle.get('race')

    if plan is None:
        reason = bundle.get('refusal') or (
            'There is not enough in the training history to project a race time.'
        )
        lines = ['# Your Race', '', reason, '']
    else:
        lines = _race_headline_lines(plan)
        lines += _race_profile_lines(plan)
        lines += _race_goal_lines(plan)
        lines += _race_week_lines(plan, out_dir)
        lines += _race_block_lines(plan, out_dir)
        lines += _race_model_lines(plan)
        lines += _glossary_lines()
        caveats = list(plan.caveats) + [
            c for c in (bundle.get('caveats') or []) if c not in plan.caveats
        ]
        if caveats:
            lines += ['## What This Cannot Tell You', '']
            lines += [f'- {c}' for c in caveats]
            lines.append('')

    lines += [
        'Full interactive report: [race_report.html](race_report.html)',
        '',
    ]
    path = out_dir / 'race_report.md'
    path.write_text('\n'.join(lines))
    return path
