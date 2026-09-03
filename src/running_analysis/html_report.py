"""Assemble the standalone HTML training report.

The page is one self-contained file: inline CSS, inline SVG charts, no external
requests. Charts and tables are twins — every value plotted is also readable in
a table below it — and every contested metric prints its confidence tier next
to the number.
"""

from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path

import pandas as pd

from . import formatting as fmt
from . import insights as insights_mod
from . import svgcharts as sc

_TIER_META = {
    'good': ('✓', 'on track', 'good'),
    'warning': ('!', 'worth attention', 'warning'),
    'critical': ('✕', 'act now', 'critical'),
    'neutral': ('•', 'context', 'neutral'),
}

CSS = """
:root {
  color-scheme: light;
  --page: #f9f9f7;
  --surface-1: #fcfcfb;
  --surface-2: #f4f3f0;
  --text-primary: #0b0b0b;
  --text-secondary: #52514e;
  --muted: #898781;
  --grid: #e1e0d9;
  --axis: #c3c2b7;
  --border: rgba(11, 11, 11, 0.10);
  --series-1: #2a78d6;
  --series-2: #eb6834;
  --series-3: #1baf7a;
  --series-4: #eda100;
  --ordinal-1: #86b6ef;
  --ordinal-2: #2a78d6;
  --ordinal-3: #104281;
  --good: #0ca30c;
  --warning: #fab219;
  --critical: #d03b3b;
  --good-ink: #006300;
}
@media (prefers-color-scheme: dark) {
  :root {
    color-scheme: dark;
    --page: #0d0d0d;
    --surface-1: #1a1a19;
    --surface-2: #222220;
    --text-primary: #ffffff;
    --text-secondary: #c3c2b7;
    --muted: #898781;
    --grid: #2c2c2a;
    --axis: #383835;
    --border: rgba(255, 255, 255, 0.10);
    --series-1: #3987e5;
    --series-2: #d95926;
    --series-3: #199e70;
    --series-4: #c98500;
    --ordinal-1: #9ec5f4;
    --ordinal-2: #3987e5;
    --ordinal-3: #184f95;
    --good-ink: #0ca30c;
  }
}
* { box-sizing: border-box; }
body {
  margin: 0;
  background: var(--page);
  color: var(--text-primary);
  font: 15px/1.55 system-ui, -apple-system, 'Segoe UI', sans-serif;
}
.wrap { max-width: 980px; margin: 0 auto; padding: 40px 20px 72px; }
header.masthead { margin-bottom: 28px; }
header.masthead h1 {
  font-size: 28px;
  font-weight: 650;
  margin: 0 0 6px;
  letter-spacing: -0.01em;
}
header.masthead p { margin: 0; color: var(--text-secondary); }
h2 { font-size: 18px; font-weight: 620; margin: 0 0 4px; letter-spacing: -0.005em; }
h3 {
  font-size: 14px;
  font-weight: 600;
  margin: 22px 0 8px;
  color: var(--text-secondary);
}
.blurb { margin: 0 0 16px; color: var(--text-secondary); font-size: 14px; }
.card {
  background: var(--surface-1);
  border: 1px solid var(--border);
  border-radius: 14px;
  padding: 22px 24px;
  margin: 0 0 20px;
}
.hero {
  display: flex;
  flex-wrap: wrap;
  gap: 28px;
  align-items: flex-end;
  justify-content: space-between;
}
.hero-figure .label { color: var(--muted); font-size: 13px; }
.hero-figure .value {
  font-size: 54px;
  font-weight: 640;
  line-height: 1.05;
  letter-spacing: -0.02em;
}
.hero-figure .sub { color: var(--text-secondary); font-size: 13px; }
.tiles {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(148px, 1fr));
  gap: 14px;
}
.tile { background: var(--surface-2); border-radius: 10px; padding: 12px 14px; }
.tile .label { color: var(--muted); font-size: 12px; }
.tile .value { font-size: 22px; font-weight: 600; margin-top: 2px; }
.tile .sub { color: var(--text-secondary); font-size: 12px; margin-top: 2px; }
.up { color: var(--good-ink); }
.down { color: var(--critical); }
.insights { display: grid; gap: 12px; }
.insight {
  background: var(--surface-1);
  border: 1px solid var(--border);
  border-left: 3px solid var(--axis);
  border-radius: 10px;
  padding: 14px 18px;
}
.insight.good { border-left-color: var(--good); }
.insight.warning { border-left-color: var(--warning); }
.insight.critical { border-left-color: var(--critical); }
.insight .head { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
.insight h3 {
  margin: 0;
  font-size: 15px;
  color: var(--text-primary);
  font-weight: 620;
}
.pill {
  font-size: 11px;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--surface-2);
  color: var(--text-secondary);
  white-space: nowrap;
}
.pill .glyph { font-weight: 700; }
.pill.good .glyph { color: var(--good-ink); }
.pill.warning .glyph { color: var(--warning); }
.pill.critical .glyph { color: var(--critical); }
.insight p { margin: 8px 0 0; color: var(--text-secondary); font-size: 14px; }
.insight p.action { color: var(--text-primary); }
.insight p.action strong { font-weight: 620; }
.chart { width: 100%; height: auto; display: block; }
.ch-grid { stroke: var(--grid); stroke-width: 1; }
.ch-axis { stroke: var(--axis); stroke-width: 1; }
.ch-band { fill: var(--series-3); fill-opacity: 0.10; }
.ch-tick { fill: var(--muted); font-size: 11px; font-variant-numeric: tabular-nums; }
.ch-legend { fill: var(--text-secondary); font-size: 12px; }
.ch-endlabel {
  fill: var(--text-secondary);
  font-size: 11px;
  font-variant-numeric: tabular-nums;
}
.ch-marker { stroke: var(--surface-1); stroke-width: 2; }
.ch-hit { fill: transparent; }
.ch-hit:hover { fill: var(--text-primary); fill-opacity: 0.08; }
.table-wrap { overflow-x: auto; margin-top: 8px; }
table { border-collapse: collapse; width: 100%; font-size: 13px; }
th, td {
  padding: 7px 10px;
  text-align: right;
  white-space: nowrap;
  font-variant-numeric: tabular-nums;
}
th:first-child, td:first-child { text-align: left; }
th {
  color: var(--muted);
  font-weight: 600;
  font-size: 12px;
  border-bottom: 1px solid var(--axis);
}
td { border-bottom: 1px solid var(--grid); color: var(--text-secondary); }
td:first-child { color: var(--text-primary); }
tbody tr:hover td { background: var(--surface-2); }
.share-bar {
  display: flex;
  gap: 2px;
  height: 22px;
  border-radius: 4px;
  overflow: hidden;
  margin: 6px 0 12px;
}
.share-seg { display: block; height: 100%; }
.share-legend {
  list-style: none;
  display: flex;
  flex-wrap: wrap;
  gap: 18px;
  margin: 0;
  padding: 0;
  font-size: 13px;
  color: var(--text-secondary);
}
.share-legend .dot {
  display: inline-block;
  width: 9px;
  height: 9px;
  border-radius: 50%;
  margin-right: 6px;
}
.zone-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(210px, 1fr));
  gap: 24px;
}
.empty { color: var(--muted); font-size: 13px; margin: 4px 0; }
.notes { color: var(--text-secondary); font-size: 13px; }
.notes li { margin-bottom: 6px; }
footer { color: var(--muted); font-size: 12px; margin-top: 28px; }
"""


def _esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def _table(headers: list[str], rows: list[list[str]]) -> str:
    if not rows:
        return '<p class="empty">No data.</p>'
    head = ''.join(f'<th>{_esc(h)}</th>' for h in headers)
    body = ''.join(
        '<tr>' + ''.join(f'<td>{cell}</td>' for cell in row) + '</tr>' for row in rows
    )
    return (
        f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead>'
        f'<tbody>{body}</tbody></table></div>'
    )


def _card(title: str, blurb: str, body: str, note: str | None = None) -> str:
    note_html = f'<p class="blurb" style="margin-top:14px">{note}</p>' if note else ''
    return (
        f'<section class="card"><h2>{_esc(title)}</h2>'
        f'<p class="blurb">{blurb}</p>{body}{note_html}</section>'
    )


def _tile(label: str, value: str, sub: str = '') -> str:
    sub_html = f'<div class="sub">{sub}</div>' if sub else ''
    return (
        f'<div class="tile"><div class="label">{_esc(label)}</div>'
        f'<div class="value">{value}</div>{sub_html}</div>'
    )


def _delta_html(delta_pct: float | None, unit: str = '%') -> str:
    if delta_pct is None:
        return ''
    cls = 'up' if delta_pct >= 0 else 'down'
    arrow = '▲' if delta_pct >= 0 else '▼'
    return f'<span class="{cls}">{arrow} {abs(delta_pct):.1f}{unit}</span>'


def _insight_html(insight) -> str:
    glyph, tier_label, cls = _TIER_META.get(insight.tier, _TIER_META['neutral'])
    action = (
        f'<p class="action"><strong>Do:</strong> {_esc(insight.action)}</p>'
        if insight.action
        else ''
    )
    confidence = (
        ''
        if insight.confidence == 'observed'
        else f'<span class="pill">{_esc(insight.confidence)}</span>'
    )
    return (
        f'<article class="insight {cls}"><div class="head">'
        f'<span class="pill {cls}"><span class="glyph">{glyph}</span> '
        f'{tier_label}</span>'
        f'<h3>{_esc(insight.title)}</h3>{confidence}</div>'
        f'<p>{_esc(insight.detail)}</p>{action}</article>'
    )


def _epoch(times: pd.Series) -> list[float]:
    return [float(t.timestamp()) for t in pd.to_datetime(times)]


def _date_ticks(times: pd.Series, count: int = 5) -> list[tuple[float, str]]:
    t = pd.to_datetime(pd.Series(times)).dropna().sort_values()
    if t.empty:
        return []
    lo, hi = t.iloc[0], t.iloc[-1]
    span = (hi - lo) / max(1, count - 1)
    ticks: list[tuple[float, str]] = []
    for i in range(count):
        stamp = lo + span * i
        label = stamp.strftime('%b %Y')
        if not ticks or ticks[-1][1] != label:
            ticks.append((float(stamp.timestamp()), label))
    return ticks


# --- sections ---------------------------------------------------------------


def _masthead(results: dict) -> str:
    stats = results.get('headline') or {}
    first, last = stats.get('first_run'), stats.get('last_run')
    span = (
        f'{fmt.fmt_date(first)} → {fmt.fmt_date(last)}'
        if first is not None and last is not None
        else 'no dated runs'
    )
    generated = results.get('generated_at') or datetime.now().strftime('%Y-%m-%d %H:%M')
    return (
        '<header class="masthead"><h1>Running analysis</h1>'
        f'<p>{_esc(stats.get("runs", 0))} runs with streams · {span} · '
        f'generated {_esc(generated)}</p></header>'
    )


def _hero(results: dict) -> str:
    stats = results.get('headline') or {}
    perf = stats.get('perf_index')
    delta = stats.get('perf_index_delta_pct')
    hero_value = fmt.fmt_num(perf, 2) if perf is not None else fmt.MISSING
    sub = 'grade- and heat-neutralised speed per unit of HR reserve'
    delta_html = _delta_html(delta)
    if delta_html:
        sub = f'{delta_html} vs the previous 10 runs · {sub}'
    tiles = [
        _tile(
            'Weekly volume',
            f'{fmt.fmt_num(stats.get("weekly_km"), 1)} km',
            'mean of the last 4 complete weeks',
        ),
        _tile(
            'Total distance', f'{fmt.fmt_num(stats.get("total_km"), 0)} km', 'all runs'
        ),
        _tile('VDOT', fmt.fmt_num(stats.get('vdot'), 1), 'best effort ≥ 1500 m'),
        _tile(
            'Efficiency factor',
            fmt.fmt_num(stats.get('ef'), 3),
            'flat-equivalent m/min per bpm',
        ),
        _tile('ACWR', fmt.fmt_num(stats.get('acwr'), 2), 'sweet spot 0.8–1.3'),
        _tile(
            'Form',
            fmt.fmt_num(stats.get('form'), 0),
            f'on fitness {fmt.fmt_num(stats.get("fitness"), 0)}',
        ),
    ]
    return (
        '<section class="card"><div class="hero">'
        f'<div class="hero-figure"><div class="label">Performance index '
        '(last 10 runs)</div>'
        f'<div class="value">{hero_value}</div><div class="sub">{sub}</div></div>'
        '<div class="hero-aside"><div class="label">Runner type</div>'
        f'<div>{_esc(results.get("runner_type", "unknown"))}</div></div>'
        '</div>'
        f'<div class="tiles" style="margin-top:22px">{"".join(tiles)}</div>'
        '</section>'
    )


def _insights_section(results: dict) -> str:
    items = results.get('insights') or []
    if not items:
        return ''
    cards = ''.join(_insight_html(i) for i in items)
    return _card(
        'What the data says',
        'Findings are ordered by how much they should change what you do next. '
        'Anything model-dependent carries its confidence tier.',
        f'<div class="insights">{cards}</div>',
    )


def _performance_section(results: dict) -> str:
    prog = results.get('progression') or {}
    trend = prog.get('perf_trend')
    body = ''
    if trend is not None and not trend.empty:
        times = pd.to_datetime(trend['start_time_local'])
        x = _epoch(times)
        raw = sc.Series(
            'Per run',
            x,
            [float(v) for v in trend['perf_index']],
            slot=3,
            mode='dots',
            tooltips=[
                f'{stamp:%Y-%m-%d}: {value:.2f}'
                for stamp, value in zip(times, trend['perf_index'], strict=False)
            ],
        )
        roll = sc.Series(
            '5-run mean',
            x,
            [float(v) for v in trend['perf_index_roll']],
            slot=1,
            end_label=f'{float(trend["perf_index_roll"].iloc[-1]):.2f}',
            tooltips=[
                f'{stamp:%Y-%m-%d}: {value:.2f}'
                for stamp, value in zip(times, trend['perf_index_roll'], strict=False)
            ],
        )
        body += sc.line_chart(
            [raw, roll], _date_ticks(times), y_fmt=lambda v: f'{v:.1f}'
        )
    curve = prog.get('pace_duration_curve')
    best = results.get('best_efforts')
    if best is not None and not best.empty:
        body += '<h3>Best effort at each standard distance</h3>'
        x = [float(v) for v in best['distance_bucket_m']]
        series = sc.Series(
            'Best pace',
            x,
            [float(v) for v in best['pace_s_per_km']],
            slot=1,
            markers=True,
            tooltips=[
                f'{int(row.distance_bucket_m / 1000)} km: '
                f'{fmt.fmt_pace(row.pace_s_per_km)} '
                f'({fmt.fmt_date(row.start_time_local)})'
                for row in best.itertuples()
            ],
        )
        body += sc.line_chart(
            [series],
            [(v, f'{v / 1000:g} km') for v in x],
            y_fmt=lambda v: fmt.fmt_pace(v, unit=False),
            y_invert=True,
            height=220,
        )
        body += _table(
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
    elif curve is not None and not curve.empty:
        body += _table(
            ['Distance', 'Best pace'],
            [
                [
                    f'{int(row.distance_bucket_m / 1000)} km',
                    fmt.fmt_pace(1000.0 / row.best_speed_mps),
                ]
                for row in curve.itertuples()
            ],
        )
    if not body:
        return ''
    return _card(
        'Performance over time',
        'The performance index divides grade- and temperature-neutralised speed '
        'by the fraction of heart-rate reserve it cost, so a hot, hilly run and '
        'a cool, flat one are comparable. Higher is better; the 5-run mean is '
        'the line to read.',
        body,
        note='Best efforts are raw efforts within 10% of each standard '
        'distance, not race predictions.',
    )


def _load_section(results: dict) -> str:
    tl = results.get('training_load') or {}
    weekly = results.get('weekly')
    body = ''
    if weekly is not None and len(weekly) > 1:
        complete = weekly.iloc[:-1]
        labels = [stamp.strftime('%d %b') for stamp in complete['week_start']]
        values = [float(v) for v in complete['distance_km']]
        tooltips = [
            f'week of {stamp:%Y-%m-%d}: {km:.1f} km, {runs} runs, {trimp:,.0f} TRIMP'
            for stamp, km, runs, trimp in zip(
                complete['week_start'],
                complete['distance_km'],
                complete['runs'],
                complete['trimp'],
                strict=False,
            )
        ]
        body += '<h3>Weekly volume (km)</h3>'
        body += sc.column_chart(
            labels,
            values,
            x_tick_every=max(1, len(labels) // 10),
            y_fmt=lambda v: f'{v:,.0f}',
            tooltips=tooltips,
            slot=1,
            highlight_slot=2,
            highlight_index=len(values) - 1,
        )
    acwr = tl.get('acwr')
    if acwr is not None and not acwr.empty and 'date' in acwr:
        times = pd.to_datetime(acwr['date'])
        x = _epoch(times)
        acute = sc.Series(
            'Acute (7-day EWMA)', x, [float(v) for v in acwr['acute']], slot=2
        )
        chronic = sc.Series(
            'Chronic (28-day EWMA)',
            x,
            [float(v) for v in acwr['chronic']],
            slot=1,
            fill=True,
        )
        body += '<h3>Acute vs chronic load (TRIMP/day equivalent)</h3>'
        body += sc.line_chart(
            [chronic, acute], _date_ticks(times), y_fmt=lambda v: f'{v:,.0f}'
        )
        ratio = sc.Series(
            'ACWR',
            x,
            [float(v) if pd.notna(v) else float('nan') for v in acwr['acwr']],
            slot=1,
            end_label=fmt.fmt_num(
                pd.to_numeric(acwr['acwr'], errors='coerce').dropna().iloc[-1], 2
            ),
        )
        body += (
            '<h3>Acute:chronic workload ratio '
            '<span class="pill">exploratory</span></h3>'
        )
        body += sc.line_chart(
            [ratio],
            _date_ticks(times),
            y_fmt=lambda v: f'{v:.1f}',
            bands=[sc.Band(0.8, 1.3, 'sweet spot 0.8–1.3')],
            height=220,
        )
    ff = tl.get('fitness_fatigue')
    if ff is not None and not ff.empty and 'date' in ff:
        times = pd.to_datetime(ff['date'])
        x = _epoch(times)
        body += (
            '<h3>Banister fitness, fatigue and form '
            '<span class="pill">descriptive</span></h3>'
        )
        body += sc.line_chart(
            [
                sc.Series('Fitness', x, [float(v) for v in ff['fitness']], slot=1),
                sc.Series('Fatigue', x, [float(v) for v in ff['fatigue']], slot=2),
                sc.Series('Form', x, [float(v) for v in ff['performance']], slot=3),
            ],
            _date_ticks(times),
            y_fmt=lambda v: f'{v:,.0f}',
            zero_line=True,
        )
    if weekly is not None and not weekly.empty:
        body += '<h3>Recent weeks</h3>'
        body += _table(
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
                for row in weekly.tail(8).itertuples()
            ],
        )
    if not body:
        return ''
    return _card(
        'Training load',
        'TRIMP weights every minute by heart-rate reserve, so intensity and '
        'duration land on one scale. Acute:chronic and the Banister model are '
        'directional at this data scale — read the shape, not the digits.',
        body,
    )


def _intensity_section(results: dict) -> str:
    shares = results.get('intensity') or {}
    zone_seconds = results.get('zone_seconds') or {}
    if not shares and not zone_seconds:
        return ''
    body = sc.share_bar(
        [
            ('Easy (Z1–Z2)', shares.get('easy', 0.0), 'var(--ordinal-1)'),
            ('Moderate (Z3)', shares.get('moderate', 0.0), 'var(--ordinal-2)'),
            ('Hard (Z4–Z5)', shares.get('hard', 0.0), 'var(--ordinal-3)'),
        ]
    )
    if zone_seconds:
        total = sum(zone_seconds.values())
        hr_zones = (results.get('athlete') or {}).get('hr_zones') or {}
        body += _table(
            ['Zone', 'Heart rate', 'Time', 'Share'],
            [
                [
                    zone,
                    f'{hr_zones[zone][0]:.0f}–{hr_zones[zone][1]:.0f} bpm'
                    if zone in hr_zones
                    else fmt.MISSING,
                    fmt.fmt_duration(seconds),
                    fmt.fmt_pct(seconds / total * 100.0),
                ]
                for zone, seconds in zone_seconds.items()
            ],
        )
    return _card(
        'Intensity distribution',
        'Time is split across %HR-reserve zones and grouped the way the '
        'polarised-training literature does: easy below Z3, the grey zone at Z3, '
        'hard above it. The reference target is roughly 80% easy. Shares here '
        'cover every run with heart-rate data; the finding above looks at the '
        'last 28 days.',
        body,
    )


def _zones_section(results: dict) -> str:
    athlete = results.get('athlete') or {}
    pace_zones = athlete.get('pace_zones') or {}
    hr_zones = athlete.get('hr_zones') or {}
    if not pace_zones and not hr_zones:
        return ''
    names = {
        'E': 'Easy / long run',
        'M': 'Marathon',
        'T': 'Threshold / tempo',
        'I': 'Interval (vVO₂max)',
        'R': 'Repetition / speed',
    }
    pace_table = _table(
        ['Zone', 'Purpose', 'Pace'],
        [
            [zone, names.get(zone, ''), fmt.fmt_pace_range(lo, hi)]
            for zone, (lo, hi) in pace_zones.items()
        ],
    )
    hr_table = _table(
        ['Zone', 'Heart rate', '% HR reserve'],
        [
            [zone, f'{lo:.0f}–{hi:.0f} bpm', f'{i * 10 + 50}–{i * 10 + 60}%']
            for i, (zone, (lo, hi)) in enumerate(hr_zones.items())
        ],
    )
    profile_tiles = ''.join(
        [
            _tile('HR max', fmt.fmt_num(athlete.get('hr_max'), 0), 'observed maximum'),
            _tile(
                'HR rest',
                fmt.fmt_num(athlete.get('hr_rest'), 0),
                '5th percentile of daily resting HR',
            ),
            _tile('VDOT', fmt.fmt_num(athlete.get('vdot'), 1), 'Daniels–Gilbert'),
        ]
    )
    body = (
        f'<div class="tiles">{profile_tiles}</div>'
        '<div class="zone-grid" style="margin-top:20px">'
        f'<div><h3 style="margin-top:0">Pace zones (min/km)</h3>{pace_table}</div>'
        f'<div><h3 style="margin-top:0">Heart-rate zones</h3>{hr_table}</div></div>'
    )
    return _card(
        'Athlete profile and zones',
        'Pace zones come from the Daniels–Gilbert VDOT of your best effort; HR '
        'zones are percentages of heart-rate reserve. Pace zones are flat-ground '
        'targets — in heat or on hills, run the effort, not the number.',
        body,
    )


def _runs_section(results: dict) -> str:
    detail = results.get('detail')
    if detail is None or detail.empty:
        return ''
    recent = detail.tail(int(results.get('recent_runs', 15))).iloc[::-1]
    rows = []
    for row in recent.itertuples():
        rows.append(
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
                _esc(row.pacing if isinstance(row.pacing, str) else fmt.MISSING),
                fmt.fmt_num(row.trimp, 0),
            ]
        )
    body = _table(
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
    )
    return _card(
        'Recent runs',
        'GAP is grade-adjusted pace; EF is flat-equivalent metres per minute per '
        'heartbeat; decoupling compares first- and second-half efficiency (under '
        '5% is a well-paced aerobic run).',
        body,
    )


def _factors_section(results: dict) -> str:
    factors = results.get('factors')
    if factors is None or getattr(factors, 'importances', None) is None:
        return _card(
            'Wellness factor attribution',
            'Not enough scored runs joined to wellness days to fit the model '
            '(20 minimum).',
            '',
        )
    imp = factors.importances
    rows = [
        [
            _esc(row.feature),
            fmt.fmt_num(row.coef, 3),
            fmt.fmt_num(row.perm_importance, 3),
        ]
        for row in imp.itertuples()
    ]
    body = _table(
        ['Feature', 'Elastic-net coefficient', 'Permutation importance'], rows
    )
    caveat = getattr(factors, 'caveat', None)
    return _card(
        'Wellness factor attribution',
        f'Elastic net over daily wellness features, cross-validated on time-'
        f'ordered splits: R² = {factors.cv_r2_mean:.2f} (± {factors.cv_r2_std:.2f}). '
        'Predictive, not causal.',
        body,
        note=_esc(caveat) if caveat else None,
    )


def _method_section(results: dict) -> str:
    caveats = results.get('caveats') or []
    items = ''.join(f'<li>{_esc(c)}</li>' for c in caveats)
    return _card(
        'Caveats and method',
        'What this report can and cannot tell you.',
        f'<ul class="notes">{items}</ul>'
        '<p class="notes">Grade adjustment uses the Minetti 2002 cost-of-running '
        'polynomial; the heat correction is a local linear approximation of El '
        "Helou 2012 / Ely 2007 above 10°C; TRIMP is Banister's exponential "
        'weighting; zones follow Daniels–Gilbert (pace) and %HR reserve (heart '
        'rate). Runs without heart rate, altitude or a usable stream are skipped '
        'per metric rather than estimated.</p>',
    )


def render_html_report(results: dict) -> str:
    """Render the full report page.

    Args:
        results: The analysis result bundle. Recognised keys: ``headline``,
            ``runner_type``, ``insights``, ``athlete``, ``detail``, ``weekly``,
            ``intensity``, ``zone_seconds``, ``progression``, ``best_efforts``,
            ``training_load``, ``factors``, ``caveats``, ``generated_at``,
            ``recent_runs``. Every section renders only if its data is present.

    Returns:
        A complete HTML document.
    """
    sections = [
        _masthead(results),
        _hero(results),
        _insights_section(results),
        _performance_section(results),
        _load_section(results),
        _intensity_section(results),
        _zones_section(results),
        _runs_section(results),
        _factors_section(results),
        _method_section(results),
    ]
    stats = results.get('headline') or {}
    title = f'Running analysis · {fmt.fmt_date(stats.get("last_run"))}'
    return (
        '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<title>{_esc(title)}</title>\n<style>{CSS}</style>\n</head>\n<body>\n'
        f'<main class="wrap">\n{"".join(s for s in sections if s)}\n'
        '<footer>Generated by running-analysis. Charts are inline SVG; hover a '
        'point for its value. Every plotted value also appears in a table.'
        '</footer>\n</main>\n</body>\n</html>\n'
    )


def write_html_report(results: dict, out_dir: Path) -> Path:
    """Write ``report.html`` into ``out_dir``.

    Args:
        results: The analysis result bundle (see ``render_html_report``).
        out_dir: Output directory; created if missing.

    Returns:
        The path written.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / 'report.html'
    path.write_text(render_html_report(results))
    return path


def build_results_extras(detail: pd.DataFrame) -> dict:
    """Derive the presentation aggregates the page needs from the run detail.

    Args:
        detail: Per-run detail frame.

    Returns:
        ``weekly``, ``intensity`` and ``zone_seconds`` entries.
    """
    return {
        'weekly': insights_mod.weekly_summary(detail),
        'intensity': insights_mod.intensity_shares(detail),
        'zone_seconds': insights_mod.zone_totals(detail),
    }
