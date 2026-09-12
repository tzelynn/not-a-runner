"""Assemble the standalone HTML training report.

The page is one self-contained file: inline CSS, inline SVG charts, no external
requests. Charts and tables are twins — every value plotted is also readable in
a table below it — and every contested metric prints its confidence tier next
to the number.

``CSS``, ``card``, ``table``, ``tile`` and ``esc`` are public because
``race_html`` renders its own page with the same shell: one stylesheet, one
set of card and table markup, so the two reports cannot drift apart
visually.
"""

from __future__ import annotations

import html
from datetime import datetime
from pathlib import Path

import pandas as pd

from . import formatting as fmt
from . import glossary, norms
from . import insights as insights_mod
from . import readouts as readouts_mod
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
.ch-strip-outer { fill: var(--ordinal-1); fill-opacity: 0.5; }
.ch-strip-inner { fill: var(--ordinal-2); fill-opacity: 0.6; }
.ch-strip-median { stroke: var(--surface-1); stroke-width: 2; }
.ch-you { stroke: var(--series-2); stroke-width: 2; }
.ch-you-dot { fill: var(--series-2); stroke: var(--surface-1); stroke-width: 2; }
.ch-youlabel {
  fill: var(--series-2);
  font-size: 12px;
  font-weight: 620;
  font-variant-numeric: tabular-nums;
}
.term {
  border-bottom: 1px dotted var(--axis);
  cursor: help;
  text-decoration: none;
}
.bench { margin-bottom: 28px; }
.bench:last-child { margin-bottom: 0; }
.bench .head { display: flex; align-items: baseline; gap: 8px; flex-wrap: wrap; }
.bench h3 { margin: 0; color: var(--text-primary); font-size: 15px; }
.bench .summary { margin: 4px 0 0; color: var(--text-secondary); font-size: 14px; }
.bench .summary strong { color: var(--text-primary); font-weight: 620; }
.bench .src { color: var(--muted); font-size: 12px; margin: 8px 0 0; }
dl.glossary { margin: 0; }
dl.glossary dt { font-weight: 620; margin-top: 16px; }
dl.glossary dt:first-child { margin-top: 0; }
dl.glossary dd { margin: 4px 0 0; color: var(--text-secondary); font-size: 14px; }
dl.glossary dd.meta { color: var(--muted); font-size: 12px; margin-top: 5px; }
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
.runs td:last-child, .runs th:last-child { white-space: normal; text-align: left; }
.runs td:last-child { min-width: 260px; }
.runs .verdict { color: var(--text-primary); font-weight: 620; }
.runs .verdict::before {
  content: '';
  display: inline-block;
  width: 8px;
  height: 8px;
  border-radius: 50%;
  margin-right: 7px;
  background: var(--axis);
}
.runs .verdict.good::before { background: var(--good); }
.runs .verdict.warning::before { background: var(--warning); }
.runs .verdict.critical::before { background: var(--critical); }
.runs .why { color: var(--text-secondary); margin-top: 2px; }
.todo { list-style: none; margin: 18px 0 0; padding: 0; }
.todo li {
  border-left: 3px solid var(--axis);
  padding: 2px 0 2px 12px;
  margin-bottom: 12px;
  font-size: 14px;
  color: var(--text-secondary);
}
.todo li.good { border-left-color: var(--good); }
.todo li.warning { border-left-color: var(--warning); }
.todo li.critical { border-left-color: var(--critical); }
.todo strong { color: var(--text-primary); font-weight: 620; }
.todo .count { color: var(--muted); font-size: 12px; }
details.card > summary {
  cursor: pointer;
  list-style: none;
  display: flex;
  align-items: baseline;
  gap: 10px;
}
details.card > summary::-webkit-details-marker { display: none; }
details.card > summary::after {
  content: '+';
  margin-left: auto;
  color: var(--muted);
  font-size: 18px;
  line-height: 1;
}
details.card[open] > summary::after { content: '\2212'; }
details.card > summary h2 { margin: 0; }
details.card[open] > summary { margin-bottom: 4px; }
.stance {
  border-left: 3px solid var(--axis);
  padding: 2px 0 2px 14px;
  margin-bottom: 18px;
}
.stance.good { border-left-color: var(--good); }
.stance.warning { border-left-color: var(--warning); }
.stance.critical { border-left-color: var(--critical); }
.stance .headline {
  font-size: 24px;
  font-weight: 640;
  letter-spacing: -0.01em;
}
ul.why { margin: 8px 0 0; padding-left: 18px; color: var(--text-secondary); }
ul.why li { margin-bottom: 4px; font-size: 14px; }
.next {
  background: var(--surface-2);
  border-radius: 10px;
  padding: 14px 16px;
  margin-bottom: 18px;
}
.next .label {
  color: var(--muted);
  font-size: 12px;
  text-transform: uppercase;
  letter-spacing: 0.06em;
}
.next .value { font-size: 18px; font-weight: 620; margin-top: 3px; }
.next .sub { color: var(--text-secondary); font-size: 13px; margin-top: 4px; }
ul.sessions { list-style: none; margin: 8px 0 0; padding: 0; }
ul.sessions li {
  border-top: 1px solid var(--grid);
  padding: 12px 0;
}
ul.sessions li:last-child { border-bottom: 1px solid var(--grid); }
ul.sessions .head { display: flex; align-items: baseline; gap: 8px; }
ul.sessions .count { color: var(--muted); font-size: 12px; }
ul.sessions .what { font-size: 14px; margin-top: 2px; }
ul.sessions .why { color: var(--text-secondary); font-size: 13px; margin-top: 3px; }
details.raw { margin-top: 18px; }
details.raw summary {
  cursor: pointer;
  color: var(--text-secondary);
  font-size: 13px;
  padding: 4px 0;
}
.bench .verdict { margin: 2px 0 0; color: var(--text-primary); font-size: 14px; }
.howto {
  margin: 10px 0 0;
  font-size: 13px;
  color: var(--text-secondary);
  background: var(--surface-2);
  border-radius: 8px;
  padding: 10px 12px;
}
.howto strong { color: var(--text-primary); font-weight: 620; }
dl.glossary dd.howto { margin-top: 8px; }
.muted { color: var(--muted); }
.empty { color: var(--muted); font-size: 13px; margin: 4px 0; }
.notes { color: var(--text-secondary); font-size: 13px; }
.notes li { margin-bottom: 6px; }
footer { color: var(--muted); font-size: 12px; margin-top: 28px; }
"""


def esc(value: object) -> str:
    """HTML-escape a value for interpolation into markup.

    Args:
        value: Anything; stringified first.

    Returns:
        The escaped text, quotes included.
    """
    return html.escape(str(value), quote=True)


def _glossed(label: str, key: str | None) -> str:
    """Wrap a label in a hover explanation from the glossary, when it has one."""
    gloss = glossary.short(key) if key else ''
    if not gloss:
        return esc(label)
    return f'<span class="term" title="{esc(gloss)}">{esc(label)}</span>'


def table(
    headers: list[str],
    rows: list[list[str]],
    header_keys: list[str | None] | None = None,
) -> str:
    """A data table, horizontally scrollable when it is wider than the page.

    Every chart in these reports has one of these as its twin, so no value is
    reachable only by hovering.

    Args:
        headers: Column headings.
        rows: Already-escaped cell markup, one list per row.
        header_keys: Glossary key per column, for the hover gloss on the
            heading. ``None`` in a position leaves that heading unglossed.

    Returns:
        The table markup, or an empty-state note when there are no rows.
    """
    if not rows:
        return '<p class="empty">No data.</p>'
    keys = header_keys or [None] * len(headers)
    head = ''.join(
        f'<th>{_glossed(h, k)}</th>' for h, k in zip(headers, keys, strict=False)
    )
    body = ''.join(
        '<tr>' + ''.join(f'<td>{cell}</td>' for cell in row) + '</tr>' for row in rows
    )
    return (
        f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead>'
        f'<tbody>{body}</tbody></table></div>'
    )


def card(
    title: str,
    blurb: str,
    body: str,
    note: str | None = None,
    collapsed: bool = False,
    hint: str = '',
) -> str:
    """One report card, open by default or folded behind a disclosure.

    Args:
        title: The card heading.
        blurb: The lead paragraph; already-escaped HTML.
        body: The card contents; already-escaped HTML.
        note: Optional trailing caveat line.
        collapsed: Render as a closed ``<details>`` instead of a section, for
            the supporting evidence below the fold.
        hint: Short pill next to a collapsed card's title, saying what is in it.

    Returns:
        The card markup.
    """
    note_html = f'<p class="blurb" style="margin-top:14px">{note}</p>' if note else ''
    if collapsed:
        hint_html = f'<span class="pill">{esc(hint)}</span>' if hint else ''
        return (
            f'<details class="card"><summary><h2>{esc(title)}</h2>{hint_html}'
            f'</summary><p class="blurb">{blurb}</p>{body}{note_html}</details>'
        )
    return (
        f'<section class="card"><h2>{esc(title)}</h2>'
        f'<p class="blurb">{blurb}</p>{body}{note_html}</section>'
    )


def tile(label: str, value: str, sub: str = '', key: str | None = None) -> str:
    """One headline statistic in the status panel.

    Args:
        label: What the number is.
        value: The already-formatted number.
        sub: Optional sub-line under it.
        key: Glossary key, for the hover gloss on the label.

    Returns:
        The tile markup.
    """
    sub_html = f'<div class="sub">{sub}</div>' if sub else ''
    return (
        f'<div class="tile"><div class="label">{_glossed(label, key)}</div>'
        f'<div class="value">{value}</div>{sub_html}</div>'
    )


def _delta_html(delta_pct: float | None, unit: str = '%', digits: int = 1) -> str:
    if delta_pct is None:
        return ''
    cls = 'up' if delta_pct >= 0 else 'down'
    arrow = '▲' if delta_pct >= 0 else '▼'
    return f'<span class="{cls}">{arrow} {abs(delta_pct):.{digits}f}{unit}</span>'


def _insight_html(insight) -> str:
    glyph, tier_label, cls = _TIER_META.get(insight.tier, _TIER_META['neutral'])
    action = (
        f'<p class="action"><strong>Do:</strong> {esc(insight.action)}</p>'
        if insight.action
        else ''
    )
    confidence = (
        ''
        if insight.confidence == 'observed'
        else f'<span class="pill">{esc(insight.confidence)}</span>'
    )
    return (
        f'<article class="insight {cls}"><div class="head">'
        f'<span class="pill {cls}"><span class="glyph">{glyph}</span> '
        f'{tier_label}</span>'
        f'<h3>{esc(insight.title)}</h3>{confidence}</div>'
        f'<p>{esc(insight.detail)}</p>{action}</article>'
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
        f'<p>{esc(stats.get("runs", 0))} runs with streams · {span} · '
        f'generated {esc(generated)}</p></header>'
    )


def _plan_section(results: dict) -> str:
    """The lead: what to run over the coming week, and why that and not more."""
    week = results.get('plan')
    if week is None:
        return ''
    tier = week.tier if week.tier in _TIER_META else 'neutral'
    reasons = ''.join(f'<li>{esc(reason)}</li>' for reason in week.reasons)
    why = f'<ul class="why">{reasons}</ul>' if reasons else ''
    tiles = ''
    if week.volume_km is not None:
        tiles = (
            '<div class="tiles">'
            + tile('This week', f'{week.volume_km:,.0f} km', 'target distance')
            + tile(
                'Easy',
                f'{week.easy_km:,.0f} km',
                'run so it costs nothing',
                key='easy_share',
            )
            + tile('Quality', f'{week.quality_km:,.0f} km', 'the work that adapts')
            + '</div>'
        )
    sessions = ''
    if week.sessions:
        items = ''.join(
            f'<li><div class="head"><strong>{esc(session.name)}</strong>'
            f'<span class="count">×{session.count}</span></div>'
            f'<div class="what">{esc(session.detail)}</div>'
            f'<div class="why">{esc(session.note)}</div></li>'
            for session in week.sessions
        )
        sessions = f'<h3>The week\'s sessions</h3><ul class="sessions">{items}</ul>'
    body = (
        f'<div class="stance {tier}"><div class="headline">'
        f'{esc(week.headline)}</div>{why}</div>'
        f'<div class="next"><div class="label">Run next</div>'
        f'<div class="value">{esc(week.next_run)}</div>'
        f'<div class="sub">{esc(week.next_run_reason)}</div></div>'
        f'{tiles}'
        f'<p class="howto">{esc(week.volume_line)}</p>'
        f'<p class="howto">{esc(week.intensity_line)}</p>'
        f'{sessions}'
        f'{_todo_html(week.fixes)}'
    )
    return card(
        'Your week',
        'What the last four weeks of training say to run over the next seven '
        'days: how much, how hard, and what the next session should be. '
        'Everything below this card is the evidence for it.',
        body,
        note='Distances are targets, not prescriptions — a plan you can '
        'complete beats one you abandon. Pace zones are flat-ground targets; '
        'in heat or on hills, run the effort.',
    )


def _status_section(results: dict) -> str:
    """The four numbers the plan above was decided from, and the form trend."""
    stats = results.get('headline') or {}
    perf = stats.get('perf_index')
    delta = stats.get('perf_index_delta_pct')
    hero_value = fmt.fmt_num(perf, 2) if perf is not None else fmt.MISSING
    sub = 'grade- and heat-neutralised speed per unit of HR reserve'
    delta_html = _delta_html(delta)
    if delta_html:
        sub = f'{delta_html} vs the previous 10 runs · {sub}'
    easy = stats.get('easy_share')
    tiles = [
        tile(
            'Weekly volume',
            f'{fmt.fmt_num(stats.get("weekly_km"), 1)} km',
            'mean of the last 4 complete weeks',
        ),
        tile(
            'Easy share',
            fmt.fmt_pct(easy * 100.0 if easy is not None else None, 0),
            'of the last 28 days, target 80%',
            key='easy_share',
        ),
        tile(
            'ACWR',
            fmt.fmt_num(stats.get('acwr'), 2),
            'sweet spot 0.8–1.3',
            key='acwr',
        ),
        tile(
            'Form',
            fmt.fmt_num(stats.get('form'), 0),
            f'on fitness {fmt.fmt_num(stats.get("fitness"), 0)}',
            key='form',
        ),
    ]
    return (
        '<section class="card"><h2>Where you stand</h2>'
        '<p class="blurb">The numbers the plan above was decided from.</p>'
        '<div class="hero">'
        f'<div class="hero-figure"><div class="label">'
        f'{_glossed("Performance index", "perf_index")} (last 10 runs)</div>'
        f'<div class="value">{hero_value}</div><div class="sub">{sub}</div></div>'
        '</div>'
        f'<div class="tiles" style="margin-top:22px">{"".join(tiles)}</div>'
        '</section>'
    )


def _attention_section(results: dict) -> str:
    """The findings that argue for a change, above the fold; the rest folded."""
    items = results.get('insights') or []
    if not items:
        return ''
    urgent = [
        i for i in items if i.tier in (insights_mod.CRITICAL, insights_mod.WARNING)
    ]
    rest = [i for i in items if i not in urgent]
    out = ''
    if urgent:
        out += card(
            'What needs attention',
            'The findings that argue for a change to the plan above, most '
            'pressing first. Anything model-dependent carries its confidence '
            'tier.',
            f'<div class="insights">{"".join(_insight_html(i) for i in urgent)}</div>',
        )
    if rest:
        out += card(
            'Everything else the data found',
            'What is working, and the context behind the numbers. Nothing here '
            'asks for a change.',
            f'<div class="insights">{"".join(_insight_html(i) for i in rest)}</div>',
            collapsed=True,
            hint=f'{len(rest)} findings',
        )
    return out


def _performance_section(results: dict) -> str:
    prog = results.get('progression') or {}
    trend = prog.get('perf_trend')
    runner = (
        f'<p class="notes">Runner type: {esc(results.get("runner_type"))}.</p>'
        if results.get('runner_type')
        else ''
    )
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
        body += table(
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
        body += table(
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
    return card(
        'Performance over time',
        'The performance index divides grade- and temperature-neutralised speed '
        'by the fraction of heart-rate reserve it cost, so a hot, hilly run and '
        'a cool, flat one are comparable. Higher is better; the 5-run mean is '
        'the line to read.',
        body + _howto('perf_index') + runner,
        note='Best efforts are raw efforts within 10% of each standard '
        'distance, not race predictions.',
        collapsed=True,
        hint='trend and best efforts',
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
        body += table(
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
            header_keys=[None, None, None, None, 'trimp', 'easy_share'],
        )
    if not body:
        return ''
    return card(
        'Training load',
        'TRIMP weights every minute by heart-rate reserve, so intensity and '
        'duration land on one scale. Acute:chronic and the Banister model are '
        'directional at this data scale — read the shape, not the digits.',
        body,
        collapsed=True,
        hint='weekly volume, ACWR, fitness and fatigue',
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
        body += table(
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
    return card(
        'Intensity distribution',
        'Time is split across %HR-reserve zones and grouped the way the '
        'polarised-training literature does: easy below Z3, the grey zone at Z3, '
        'hard above it. The reference target is roughly 80% easy. Shares here '
        'cover every run with heart-rate data; the finding above looks at the '
        'last 28 days.',
        body,
        collapsed=True,
        hint='where your time actually goes',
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
    pace_table = table(
        ['Zone', 'Purpose', 'Pace'],
        [
            [zone, names.get(zone, ''), fmt.fmt_pace_range(lo, hi)]
            for zone, (lo, hi) in pace_zones.items()
        ],
        header_keys=['pace_zones', None, None],
    )
    hr_table = table(
        ['Zone', 'Heart rate', '% HR reserve'],
        [
            [zone, f'{lo:.0f}–{hi:.0f} bpm', f'{i * 10 + 50}–{i * 10 + 60}%']
            for i, (zone, (lo, hi)) in enumerate(hr_zones.items())
        ],
        header_keys=[None, None, 'hr_reserve'],
    )
    profile_tiles = ''.join(
        [
            tile(
                'HR max',
                fmt.fmt_num(athlete.get('hr_max'), 0),
                'observed maximum',
                key='hr_max',
            ),
            tile(
                'HR rest',
                fmt.fmt_num(athlete.get('hr_rest'), 0),
                '5th percentile of daily resting HR',
                key='hr_rest',
            ),
            tile(
                'VDOT',
                fmt.fmt_num(athlete.get('vdot'), 1),
                'Daniels–Gilbert',
                key='vdot',
            ),
        ]
    )
    vdot_howto = (
        _howto('vdot', 'VDOT is the number every pace zone below is cut from. ')
        if athlete.get('vdot') is not None
        else ''
    )
    body = (
        f'<div class="tiles">{profile_tiles}</div>{vdot_howto}'
        '<div class="zone-grid" style="margin-top:20px">'
        f'<div><h3 style="margin-top:0">Pace zones (min/km)</h3>{pace_table}</div>'
        f'<div><h3 style="margin-top:0">Heart-rate zones</h3>{hr_table}</div></div>'
    )
    return card(
        'Your paces and zones',
        'Pace zones come from the Daniels–Gilbert VDOT of your best effort; HR '
        'zones are percentages of heart-rate reserve. Pace zones are flat-ground '
        'targets — in heat or on hills, run the effort, not the number.',
        body,
    )


def _howto(key: str, lead: str = '') -> str:
    """The glossary's "how to move this" block for one term, if it has one."""
    term = glossary.term(key)
    if term is None or not term.improve:
        return ''
    label = glossary.improve_label(term.direction)
    return (
        f'<p class="howto">{lead}<strong>{esc(label)}:</strong> {esc(term.improve)}</p>'
    )


def _form_cell(read) -> str:
    """The "vs recent form" cell: a signed move against the athlete's median."""
    if read is None or read.form_direction is None:
        return f'<span class="muted">{fmt.MISSING}</span>'
    if read.form_direction == readouts_mod.FLAT:
        return '<span class="muted">in line</span>'
    return _delta_html(read.form_delta_pct, digits=0)


def _reading_cell(read) -> str:
    """The plain-language verdict cell: headline plus the reason behind it."""
    if read is None:
        return fmt.MISSING
    cls = read.tier if read.tier in _TIER_META else 'neutral'
    return (
        f'<div class="verdict {cls}">{esc(read.verdict)}</div>'
        f'<div class="why">{esc(read.detail)}</div>'
    )


def _todo_html(items) -> str:
    """The deduplicated "what to change" list under the recent-runs table."""
    if not items:
        return (
            '<p class="blurb" style="margin-top:16px">Nothing in this window '
            'needs changing — every run was executed the way its session type '
            'asks for.</p>'
        )
    rows = ''.join(
        f'<li class="{esc(item.tier)}"><strong>{esc(item.verdict)}</strong> '
        f'<span class="count">· {item.runs} of these runs</span><br>'
        f'{esc(item.advice)}</li>'
        for item in items
    )
    return f'<h3>What to change</h3><ul class="todo">{rows}</ul>'


def _raw_runs_table(recent) -> str:
    """The technical twin of the recent-runs table, kept behind a disclosure."""
    rows = [
        [
            fmt.fmt_date(row.start_time_local),
            fmt.fmt_pace(row.gap_pace_s_per_km),
            fmt.fmt_num(row.avg_hr, 0),
            fmt.fmt_num(row.perf_index, 2),
            fmt.fmt_num(row.ef, 3),
            fmt.fmt_pct(row.decoupling_pct, 1),
            esc(row.pacing if isinstance(row.pacing, str) else fmt.MISSING),
            fmt.fmt_num(row.trimp, 0),
        ]
        for row in recent.itertuples()
    ]
    markup = table(
        ['Date', 'GAP', 'Avg HR', 'Perf index', 'EF', 'Decoupling', 'Pacing', 'TRIMP'],
        rows,
        header_keys=[
            None,
            'gap',
            None,
            'perf_index',
            'ef',
            'decoupling',
            'pacing',
            'trimp',
        ],
    )
    return (
        '<details class="raw"><summary>Show the underlying numbers for these '
        f'runs</summary>{markup}</details>'
    )


def _runs_section(results: dict) -> str:
    detail = results.get('detail')
    if detail is None or detail.empty:
        return ''
    recent = detail.tail(int(results.get('recent_runs', 15))).iloc[::-1]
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
                esc(read.session) if read else fmt.MISSING,
                _form_cell(read),
                _reading_cell(read),
            ]
        )
    markup = table(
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
        header_keys=[None, None, None, None, 'easy_share', 'perf_index', None],
    )
    body = f'<div class="runs">{markup}</div>{_raw_runs_table(recent)}'
    return card(
        'What your recent runs said',
        'Each run read against the kind of session it was: whether it was '
        'executed the way that session asks for, and how it compares with your '
        'own recent form for the effort it cost. The changes these runs argue '
        'for are in the plan at the top; the numbers behind each reading are '
        'under the table.',
        body,
    )


def _factors_section(results: dict) -> str:
    factors = results.get('factors')
    if factors is None or getattr(factors, 'importances', None) is None:
        return card(
            'Wellness factor attribution',
            'Not enough scored runs joined to wellness days to fit the model '
            '(20 minimum).',
            '',
            collapsed=True,
            hint='not enough data',
        )
    imp = factors.importances
    rows = [
        [
            esc(row.feature),
            fmt.fmt_num(row.coef, 3),
            fmt.fmt_num(row.perm_importance, 3),
        ]
        for row in imp.itertuples()
    ]
    body = table(
        ['Feature', 'Elastic-net coefficient', 'Permutation importance'],
        rows,
        header_keys=[None, None, 'perm_importance'],
    )
    caveat = getattr(factors, 'caveat', None)
    return card(
        'Wellness factor attribution',
        f'Elastic net over daily wellness features, cross-validated on time-'
        f'ordered splits: R² = {factors.cv_r2_mean:.2f} (± {factors.cv_r2_std:.2f}). '
        'Predictive, not causal.',
        body,
        note=esc(caveat) if caveat else None,
        collapsed=True,
        hint='what predicts your performance index',
    )


def _benchmark_html(comparison) -> str:
    """One reference-distribution block: strip chart, table twin, and caveat."""
    norm = comparison.norm
    unit = f' {comparison.unit}' if comparison.unit else ''
    column = (
        f'{comparison.label} ({comparison.unit})'
        if comparison.unit
        else (comparison.label)
    )
    digits = 0 if comparison.unit == 'bpm' else 1
    value_text = f'{fmt.fmt_num(comparison.value, digits)}{unit}'
    levels = sorted(norm.percentiles.items())
    modelled = (
        '<span class="pill">modelled from a published mean and SD</span>'
        if norm.modelled
        else ''
    )
    direction = (
        f'<span class="pill">{esc(glossary.direction_phrase(norm.better))}</span>'
    )
    strip = sc.percentile_strip(
        [(int(p), float(v)) for p, v in levels],
        float(comparison.value),
        value_label=f'you · {fmt.fmt_num(comparison.value, digits)}',
        tick_fmt=lambda v: fmt.fmt_num(v, digits),
        band_label=norm.cohort,
    )
    rows = [
        [f'{int(p)}th percentile', fmt.fmt_num(float(v), digits)] for p, v in levels
    ]
    rows.append(
        [
            f'<strong>You ({esc(fmt.fmt_ordinal(comparison.percentile))})</strong>',
            f'<strong>{fmt.fmt_num(comparison.value, digits)}</strong>',
        ]
    )
    markup = table(
        ['Reference point', column],
        rows,
        header_keys=[None, comparison.metric],
    )
    return (
        '<div class="bench"><div class="head">'
        f'<h3>{_glossed(column, comparison.metric)}</h3>{direction}{modelled}</div>'
        f'<p class="summary">Your {esc(fmt.fmt_inline_label(comparison.label))} '
        f'of <strong>{esc(value_text)}</strong> sits '
        f'{esc(comparison.summary)}.</p>'
        f'<p class="verdict">{esc(norms.placement_verdict(comparison))}</p>'
        f'{strip}{markup}{_howto(comparison.metric)}'
        f'<p class="src">{esc(norm.caveat)} Source: {esc(norm.source)}</p></div>'
    )


def _benchmarks_section(results: dict) -> str:
    comparisons = results.get('benchmarks') or []
    if not comparisons:
        return card(
            'How you compare',
            'Reference distributions are matched to an age band and sex, and '
            'neither is recorded in the Garmin export. Re-run with '
            '<code>--age</code> and <code>--sex</code> (for example '
            '<code>running-analysis analyze --age 38 --sex F</code>) to place '
            'your profile in the published distributions for runners of your '
            'age and sex.',
            '',
            collapsed=True,
            hint='needs --age and --sex',
        )
    blocks = ''.join(_benchmark_html(c) for c in comparisons)
    unbenchmarked = ', '.join(
        glossary.TERMS[k].name
        for k in norms.unbenchmarked_metrics()
        if k in glossary.TERMS
    )
    hint = (
        ''
        if any(c.norm.age_banded for c in comparisons)
        else (
            'Only the sex-specific comparisons could be built — re-run with '
            '<code>--age</code> to add the age-banded ones. '
        )
    )
    return card(
        'How you compare',
        'Where your value sits in a published distribution for your age band '
        'and sex. The wide bar spans the 10th to 90th percentile of the '
        'reference group, the darker bar its middle half, and the orange mark '
        'is you. A percentile on its own is ambiguous — a low resting heart '
        'rate is good news and a low VO₂max is not — so each comparison says '
        'which direction is the better one and what moves it.',
        blocks,
        note=(
            hint
            + 'No published population distribution exists for '
            + esc(unbenchmarked)
            + ', so those are reported against their interpretation range in '
            'the glossary instead of a percentile. Each cohort above is a '
            'general population, not a matched group of runners — read the '
            'caveat with the number.'
        ),
        collapsed=True,
        hint='against published distributions',
    )


def _glossary_section(results: dict) -> str:
    entries = glossary.entries()
    if not entries:
        return ''
    parts = []
    for term in entries:
        unit = f' <span class="pill">{esc(term.unit)}</span>' if term.unit else ''
        direction = (
            f' <span class="pill">{esc(glossary.direction_phrase(term.direction))}'
            '</span>'
        )
        parts.append(f'<dt>{esc(term.name)}{unit}{direction}</dt>')
        parts.append(f'<dd>{esc(term.definition)}</dd>')
        if term.improve:
            label = glossary.improve_label(term.direction)
            parts.append(
                f'<dd class="howto"><strong>{esc(label)}:</strong> '
                f'{esc(term.improve)}</dd>'
            )
        if term.improve_source:
            parts.append(f'<dd class="meta">Guidance: {esc(term.improve_source)}</dd>')
        if term.reference:
            parts.append(
                f'<dd class="meta"><strong>Reference:</strong> '
                f'{esc(term.reference)}</dd>'
            )
        if term.source:
            parts.append(f'<dd class="meta">Source: {esc(term.source)}</dd>')
    return card(
        'What the terms mean',
        'Every metric this report prints, in plain language: what it measures, '
        'which way is the better way for it to move, and what actually moves '
        'it. Dotted labels elsewhere on the page show the short version on '
        'hover.',
        f'<dl class="glossary">{"".join(parts)}</dl>',
        collapsed=True,
        hint=f'{len(entries)} terms',
    )


def _method_section(results: dict) -> str:
    caveats = results.get('caveats') or []
    items = ''.join(f'<li>{esc(c)}</li>' for c in caveats)
    return card(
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
        results: The analysis result bundle. Recognised keys: ``plan``,
            ``headline``, ``runner_type``, ``insights``, ``athlete``,
            ``detail``, ``weekly``,
            ``intensity``, ``zone_seconds``, ``progression``, ``best_efforts``,
            ``training_load``, ``factors``, ``benchmarks``, ``readouts``,
            ``caveats``, ``generated_at``, ``recent_runs``. Every section
            renders only if its data is present.

    Returns:
        A complete HTML document.
    """
    sections = [
        _masthead(results),
        # the decision first, then the evidence for it, in the order an athlete
        # needs it: what to run, how that was decided, what the last runs said,
        # the paces to run at — and only then the supporting analysis
        _plan_section(results),
        _status_section(results),
        _attention_section(results),
        _runs_section(results),
        _zones_section(results),
        _performance_section(results),
        _load_section(results),
        _intensity_section(results),
        _benchmarks_section(results),
        _factors_section(results),
        _glossary_section(results),
        _method_section(results),
    ]
    stats = results.get('headline') or {}
    title = f'Running analysis · {fmt.fmt_date(stats.get("last_run"))}'
    return (
        '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<title>{esc(title)}</title>\n<style>{CSS}</style>\n</head>\n<body>\n'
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
