"""Inline-SVG chart primitives for the HTML report.

Charts are emitted as SVG markup that references CSS custom properties
(``--series-N``, ``--grid``, ``--muted``, …) defined by the report shell, so a
single stylesheet controls the light and dark rendering of every chart. Marks
follow one fixed spec: 2px lines, hairline solid gridlines, markers with a 2px
surface ring, columns capped at 24px with a 2px surface gap, and direct labels
only on the endpoint or the extreme.
"""

from __future__ import annotations

import html
import math
from dataclasses import dataclass, field

WIDTH = 760
HEIGHT = 280
PAD_LEFT = 56
PAD_RIGHT = 76
PAD_TOP = 18
PAD_BOTTOM = 38
MAX_BAR_W = 24.0
BAR_GAP = 2.0
MAX_HIT_TARGETS = 150  # hover targets per series; dense series are sampled


@dataclass
class Series:
    """One plotted series.

    Attributes:
        label: Legend/label text.
        x: X values in data space.
        y: Y values in data space (same length as ``x``).
        slot: Categorical palette slot (1-8).
        fill: Draw a 10%-opacity area wash under the line.
        tooltips: Per-point hover text; falls back to the raw values.
        end_label: Direct-label the last point.
        markers: Draw a marker on every point of a line.
        mode: ``line`` (default) or ``dots`` for a dense per-observation
            scatter, where the trend line is a separate series.
        ribbon: ``(lo, hi)`` bounds drawn as a shaded band behind the line,
            for a projection whose uncertainty must be as visible as its point
            estimate. Both must be the same length as ``y`` or it is ignored.
    """

    label: str
    x: list[float]
    y: list[float]
    slot: int = 1
    fill: bool = False
    tooltips: list[str] | None = None
    end_label: str | None = None
    markers: bool = False
    mode: str = 'line'
    ribbon: tuple[list[float], list[float]] | None = None


@dataclass
class Band:
    """A shaded reference band on the y axis (e.g. the ACWR sweet spot)."""

    lo: float
    hi: float
    label: str = ''


@dataclass
class Chart:
    """Rendered chart geometry, kept only so tests can assert on it."""

    svg: str
    y_min: float
    y_max: float
    ticks: list[float] = field(default_factory=list)


def _esc(text: object) -> str:
    return html.escape(str(text), quote=True)


def _nice_step(rough: float) -> float:
    if rough <= 0 or not math.isfinite(rough):
        return 1.0
    exp = math.floor(math.log10(rough))
    base = rough / (10**exp)
    for candidate in (1.0, 2.0, 2.5, 5.0, 10.0):
        if base <= candidate:
            return candidate * (10**exp)
    return 10.0 * (10**exp)


def nice_ticks(lo: float, hi: float, count: int = 4) -> list[float]:
    """Round tick values spanning ``lo``..``hi``.

    Args:
        lo: Lower data bound.
        hi: Upper data bound.
        count: Target number of intervals.

    Returns:
        Ascending tick values covering the range (at least two).
    """
    if not math.isfinite(lo) or not math.isfinite(hi):
        return [0.0, 1.0]
    if hi <= lo:
        hi = lo + 1.0
    step = _nice_step((hi - lo) / max(1, count))
    start = math.floor(lo / step) * step
    ticks = []
    value = start
    while value <= hi + step * 0.5:
        ticks.append(round(value, 10))
        value += step
    return ticks or [lo, hi]


def _ribbon(series: Series) -> tuple[list[float], list[float]] | None:
    """A series' ribbon bounds, or ``None`` if absent or the wrong length."""
    ribbon = getattr(series, 'ribbon', None)
    if not ribbon:
        return None
    lo_bound, hi_bound = ribbon
    if len(lo_bound) != len(series.y) or len(hi_bound) != len(series.y):
        return None
    return lo_bound, hi_bound


def _scale(value: float, lo: float, hi: float, out_lo: float, out_hi: float) -> float:
    if hi == lo:
        return (out_lo + out_hi) / 2.0
    return out_lo + (value - lo) / (hi - lo) * (out_hi - out_lo)


def _legend(series: list[Series], y: float) -> str:
    """Legend row; always present for two or more series."""
    if len(series) < 2:
        return ''
    parts = []
    x = PAD_LEFT
    for s in series:
        if s.mode == 'dots':
            parts.append(
                f'<circle cx="{x + 7:.1f}" cy="{y:.1f}" r="3.2" '
                f'fill="var(--series-{s.slot})" />'
            )
        else:
            parts.append(
                f'<line x1="{x:.1f}" y1="{y:.1f}" x2="{x + 14:.1f}" y2="{y:.1f}" '
                f'stroke="var(--series-{s.slot})" stroke-width="2" '
                'stroke-linecap="round" />'
            )
        parts.append(
            f'<text x="{x + 20:.1f}" y="{y + 4:.1f}" class="ch-legend">'
            f'{_esc(s.label)}</text>'
        )
        x += 34 + 6.6 * len(s.label)
    return ''.join(parts)


def line_chart(
    series: list[Series],
    x_ticks: list[tuple[float, str]],
    *,
    y_fmt=None,
    y_invert: bool = False,
    bands: list[Band] | None = None,
    zero_line: bool = False,
    height: int = HEIGHT,
    y_min: float | None = None,
    y_max: float | None = None,
) -> str:
    """Render a multi-series line chart as inline SVG.

    Args:
        series: Series to plot; the first two get direct end labels.
        x_ticks: (x value, label) pairs for the x axis.
        y_fmt: Callable formatting a y value for ticks/labels.
        y_invert: Put low values at the top (for pace, where lower is better).
        bands: Optional shaded reference bands.
        zero_line: Draw an emphasised rule at y=0.
        height: SVG height in user units.
        y_min: Force the lower y bound.
        y_max: Force the upper y bound.

    Returns:
        SVG markup, or an empty-state note when there is nothing to plot.
    """
    series = [s for s in series if s.x and s.y]
    if not series:
        return '<p class="empty">Not enough data to plot.</p>'
    y_fmt = y_fmt or (lambda v: f'{v:,.0f}')
    legend_h = 22 if len(series) > 1 else 0
    plot_top = PAD_TOP + legend_h
    plot_bottom = height - PAD_BOTTOM
    plot_left, plot_right = PAD_LEFT, WIDTH - PAD_RIGHT

    xs = [v for s in series for v in s.x]
    ys = [v for s in series for v in s.y if math.isfinite(v)]
    for s in series:
        for bound in _ribbon(s) or ():
            ys += [v for v in bound if math.isfinite(v)]
    if bands:
        ys += [b.lo for b in bands] + [b.hi for b in bands]
    x_lo, x_hi = min(xs), max(xs)
    lo = y_min if y_min is not None else min(ys)
    hi = y_max if y_max is not None else max(ys)
    if lo == hi:
        lo, hi = lo - 1, hi + 1
    pad = (hi - lo) * 0.08
    non_negative = min(ys) >= 0
    lo, hi = lo - pad, hi + pad
    if non_negative and lo < 0:
        lo = 0.0
    ticks = nice_ticks(lo, hi)
    lo, hi = min(lo, ticks[0]), max(hi, ticks[-1])

    def px(value: float) -> float:
        return _scale(value, x_lo, x_hi, plot_left, plot_right)

    def py(value: float) -> float:
        return (
            _scale(value, lo, hi, plot_top, plot_bottom)
            if y_invert
            else _scale(value, lo, hi, plot_bottom, plot_top)
        )

    out = [
        f'<svg viewBox="0 0 {WIDTH} {height}" class="chart" '
        f'preserveAspectRatio="xMidYMid meet" role="img">'
    ]
    for band in bands or []:
        top, bottom = sorted((py(band.hi), py(band.lo)))
        out.append(
            f'<rect x="{plot_left:.1f}" y="{top:.1f}" '
            f'width="{plot_right - plot_left:.1f}" height="{bottom - top:.1f}" '
            'class="ch-band" />'
        )
        if band.label:
            out.append(
                f'<text x="{plot_left + 4:.1f}" y="{plot_top + 10:.1f}" '
                f'class="ch-tick">{_esc(band.label)}</text>'
            )
    for tick in ticks:
        y = py(tick)
        out.append(
            f'<line x1="{plot_left:.1f}" y1="{y:.1f}" x2="{plot_right:.1f}" '
            f'y2="{y:.1f}" class="ch-grid" />'
        )
        out.append(
            f'<text x="{plot_left - 8:.1f}" y="{y + 4:.1f}" class="ch-tick" '
            f'text-anchor="end">{_esc(y_fmt(tick))}</text>'
        )
    if zero_line and lo < 0 < hi:
        out.append(
            f'<line x1="{plot_left:.1f}" y1="{py(0):.1f}" x2="{plot_right:.1f}" '
            f'y2="{py(0):.1f}" class="ch-axis" />'
        )
    for value, label in x_ticks:
        x = px(value)
        out.append(
            f'<text x="{x:.1f}" y="{plot_bottom + 20:.1f}" class="ch-tick" '
            f'text-anchor="middle">{_esc(label)}</text>'
        )
    out.append(
        f'<line x1="{plot_left:.1f}" y1="{plot_bottom:.1f}" x2="{plot_right:.1f}" '
        f'y2="{plot_bottom:.1f}" class="ch-axis" />'
    )

    for s in series:
        points = [
            (px(x), py(y)) for x, y in zip(s.x, s.y, strict=False) if math.isfinite(y)
        ]
        if not points:
            continue
        ribbon = _ribbon(s)
        if ribbon is not None:
            lo_bound, hi_bound = ribbon
            top = [
                (px(x), py(v))
                for x, v in zip(s.x, hi_bound, strict=False)
                if math.isfinite(v)
            ]
            bottom = [
                (px(x), py(v))
                for x, v in zip(s.x, lo_bound, strict=False)
                if math.isfinite(v)
            ]
            if len(top) > 1 and len(bottom) > 1:
                area = ' '.join(
                    f'{"M" if i == 0 else "L"}{x:.1f},{y:.1f}'
                    for i, (x, y) in enumerate(top + bottom[::-1])
                )
                out.append(
                    f'<path d="{area} Z" fill="var(--series-{s.slot})" '
                    'fill-opacity="0.12" stroke="none" />'
                )
        if s.mode == 'dots':
            for cx, cy in points:
                out.append(
                    f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.2" '
                    f'fill="var(--series-{s.slot})" fill-opacity="0.85" />'
                )
        path = ' '.join(
            f'{"M" if i == 0 else "L"}{x:.1f},{y:.1f}'
            for i, (x, y) in enumerate(points)
        )
        if s.mode == 'dots':
            pass
        elif s.fill:
            area = (
                f'{path} L{points[-1][0]:.1f},{plot_bottom:.1f} '
                f'L{points[0][0]:.1f},{plot_bottom:.1f} Z'
            )
            out.append(
                f'<path d="{area}" fill="var(--series-{s.slot})" '
                'fill-opacity="0.10" stroke="none" />'
            )
        if s.mode != 'dots':
            out.append(
                f'<path d="{path}" fill="none" stroke="var(--series-{s.slot})" '
                'stroke-width="2" stroke-linejoin="round" stroke-linecap="round" />'
            )
        if s.markers:
            for cx, cy in points:
                out.append(
                    f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="4" '
                    f'fill="var(--series-{s.slot})" class="ch-marker" />'
                )
        # hover targets carry the values; the tables carry them too. Dense
        # series are thinned so the hit layer stays a sane share of the file.
        tips = s.tooltips or [f'{s.label}: {y_fmt(v)}' for v in s.y]
        step = max(1, math.ceil(len(points) / MAX_HIT_TARGETS))
        for i, ((cx, cy), tip) in enumerate(zip(points, tips, strict=False)):
            if i % step and i != len(points) - 1:
                continue
            out.append(
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="7" class="ch-hit">'
                f'<title>{_esc(tip)}</title></circle>'
            )
        last = points[-1]
        if s.mode != 'dots':
            out.append(
                f'<circle cx="{last[0]:.1f}" cy="{last[1]:.1f}" r="4.5" '
                f'fill="var(--series-{s.slot})" class="ch-marker" />'
            )
        if s.end_label:
            out.append(
                f'<text x="{last[0] + 10:.1f}" y="{last[1] + 4:.1f}" '
                f'class="ch-endlabel">{_esc(s.end_label)}</text>'
            )
    out.append(_legend(series, PAD_TOP - 4))
    out.append('</svg>')
    return ''.join(out)


def column_chart(
    labels: list[str],
    values: list[float],
    *,
    x_tick_every: int = 1,
    y_fmt=None,
    tooltips: list[str] | None = None,
    slot: int = 1,
    highlight_slot: int | None = None,
    highlight_index: int | None = None,
    highlight_indices: list[int] | None = None,
    height: int = 240,
) -> str:
    """Render a single-series column chart as inline SVG.

    Args:
        labels: X labels, one per column.
        values: Column values.
        x_tick_every: Label every n-th column (avoids collisions).
        y_fmt: Callable formatting a y value.
        tooltips: Per-column hover text.
        slot: Categorical palette slot for the columns.
        highlight_slot: Palette slot for the highlighted column.
        highlight_index: Column to highlight (e.g. the latest week).
        highlight_indices: Several columns to highlight (e.g. the weeks of a
            block the athlete is away). Out-of-range entries are ignored.
        height: SVG height in user units.

    Returns:
        SVG markup, or an empty-state note when there is nothing to plot.
    """
    pairs = [
        (label, value)
        for label, value in zip(labels, values, strict=False)
        if math.isfinite(value)
    ]
    if not pairs:
        return '<p class="empty">Not enough data to plot.</p>'
    y_fmt = y_fmt or (lambda v: f'{v:,.0f}')
    plot_top, plot_bottom = PAD_TOP, height - PAD_BOTTOM
    plot_left, plot_right = PAD_LEFT, WIDTH - 16
    hi = max(v for _, v in pairs)
    ticks = nice_ticks(0.0, hi)
    hi = max(hi, ticks[-1])
    slot_w = (plot_right - plot_left) / len(pairs)
    bar_w = min(MAX_BAR_W, max(2.0, slot_w - BAR_GAP))

    out = [
        f'<svg viewBox="0 0 {WIDTH} {height}" class="chart" '
        f'preserveAspectRatio="xMidYMid meet" role="img">'
    ]
    for tick in ticks:
        y = _scale(tick, 0.0, hi, plot_bottom, plot_top)
        out.append(
            f'<line x1="{plot_left:.1f}" y1="{y:.1f}" x2="{plot_right:.1f}" '
            f'y2="{y:.1f}" class="ch-grid" />'
        )
        out.append(
            f'<text x="{plot_left - 8:.1f}" y="{y + 4:.1f}" class="ch-tick" '
            f'text-anchor="end">{_esc(y_fmt(tick))}</text>'
        )
    for i, (label, value) in enumerate(pairs):
        cx = plot_left + slot_w * (i + 0.5)
        y = _scale(value, 0.0, hi, plot_bottom, plot_top)
        marked = i == highlight_index or (
            highlight_indices is not None and i in highlight_indices
        )
        bar_slot = highlight_slot if highlight_slot is not None and marked else slot
        out.append(
            f'<rect x="{cx - bar_w / 2:.1f}" y="{y:.1f}" width="{bar_w:.1f}" '
            f'height="{max(0.0, plot_bottom - y):.1f}" rx="4" '
            f'fill="var(--series-{bar_slot})">'
            f'<title>{_esc(tooltips[i] if tooltips else f"{label}: {y_fmt(value)}")}'
            '</title></rect>'
        )
        if i % max(1, x_tick_every) == 0:
            out.append(
                f'<text x="{cx:.1f}" y="{plot_bottom + 20:.1f}" class="ch-tick" '
                f'text-anchor="middle">{_esc(label)}</text>'
            )
    out.append(
        f'<line x1="{plot_left:.1f}" y1="{plot_bottom:.1f}" x2="{plot_right:.1f}" '
        f'y2="{plot_bottom:.1f}" class="ch-axis" />'
    )
    out.append('</svg>')
    return ''.join(out)


def share_bar(segments: list[tuple[str, float, str]]) -> str:
    """Render a 100% stacked share bar with a labelled legend.

    Args:
        segments: (label, share 0-1, CSS colour) in stacking order. An ordered
            scale should pass an ordinal ramp rather than categorical slots.

    Returns:
        HTML markup (a bar plus its legend), or an empty-state note.
    """
    segments = [(label, share, color) for label, share, color in segments if share > 0]
    if not segments:
        return '<p class="empty">No heart-rate zone data.</p>'
    total = sum(share for _, share, _ in segments)
    parts = ['<div class="share-bar">']
    for label, share, color in segments:
        pct = share / total * 100.0
        parts.append(
            f'<span class="share-seg" style="width:{pct:.2f}%;'
            f'background:{color}" title="{_esc(label)}: {pct:.0f}%">'
            '</span>'
        )
    parts.append('</div><ul class="share-legend">')
    for label, share, color in segments:
        parts.append(
            f'<li><span class="dot" style="background:{color}"></span>'
            f'{_esc(label)} <strong>{share / total * 100:.0f}%</strong></li>'
        )
    parts.append('</ul>')
    return ''.join(parts)


def percentile_strip(
    levels: list[tuple[int, float]],
    value: float,
    *,
    value_label: str,
    tick_fmt,
    band_label: str = 'reference range',
    height: int = 112,
) -> str:
    """Render a reference distribution as a strip with the athlete marked on it.

    The published percentiles are drawn on a value axis: the outer band spans
    the extreme pair, the inner band the interquartile pair, a rule marks the
    median, and the athlete's own value is marked and labelled above.

    Args:
        levels: ``(percentile, value)`` pairs, at least two, any order.
        value: The athlete's value, placed on the same axis.
        value_label: Text for the athlete's marker, e.g. ``'you · 47.2'``.
        tick_fmt: Formatter applied to each axis tick value.
        band_label: Hover text for the outer band.
        height: SVG height in pixels.

    Returns:
        SVG markup, or an empty-state note when there is nothing to draw.
    """
    points = sorted(levels)
    if len(points) < 2:
        return '<p class="empty">No reference distribution.</p>'
    values = [v for _, v in points]
    lo_v, hi_v = min(values + [value]), max(values + [value])
    pad = (hi_v - lo_v) * 0.08 or 1.0
    lo_v, hi_v = lo_v - pad, hi_v + pad

    left, right = float(PAD_LEFT), float(WIDTH - PAD_RIGHT)
    # leaves room below the bar for the value tick and its percentile label
    bar_y, bar_h = height - 54.0, 20.0

    def x_of(v: float) -> float:
        return _scale(v, lo_v, hi_v, left, right)

    out = [
        f'<svg viewBox="0 0 {WIDTH} {height}" class="chart" '
        f'role="img" preserveAspectRatio="xMidYMid meet">'
    ]
    outer_lo, outer_hi = points[0], points[-1]
    out.append(
        f'<rect x="{x_of(outer_lo[1]):.1f}" y="{bar_y:.1f}" '
        f'width="{max(1.0, x_of(outer_hi[1]) - x_of(outer_lo[1])):.1f}" '
        f'height="{bar_h:.1f}" rx="3" class="ch-strip-outer">'
        f'<title>{_esc(band_label)}: {outer_lo[0]}th–{outer_hi[0]}th percentile'
        f'</title></rect>'
    )
    inner = [p for p in points if outer_lo[0] < p[0] < outer_hi[0]]
    if len(inner) >= 2:
        i_lo, i_hi = inner[0], inner[-1]
        out.append(
            f'<rect x="{x_of(i_lo[1]):.1f}" y="{bar_y:.1f}" '
            f'width="{max(1.0, x_of(i_hi[1]) - x_of(i_lo[1])):.1f}" '
            f'height="{bar_h:.1f}" rx="3" class="ch-strip-inner">'
            f'<title>middle half: {i_lo[0]}th–{i_hi[0]}th percentile</title></rect>'
        )
    median = next((v for p, v in points if p == 50), None)
    if median is not None:
        out.append(
            f'<line x1="{x_of(median):.1f}" y1="{bar_y:.1f}" '
            f'x2="{x_of(median):.1f}" y2="{bar_y + bar_h:.1f}" '
            f'class="ch-strip-median"><title>median (50th): '
            f'{_esc(tick_fmt(median))}</title></line>'
        )
    for pct, v in points:
        cx = x_of(v)
        out.append(
            f'<text x="{cx:.1f}" y="{bar_y + bar_h + 15:.1f}" class="ch-tick" '
            f'text-anchor="middle">{_esc(tick_fmt(v))}</text>'
        )
        out.append(
            f'<text x="{cx:.1f}" y="{bar_y + bar_h + 28:.1f}" class="ch-tick" '
            f'text-anchor="middle" opacity="0.7">{pct}th</text>'
        )
    mx = x_of(value)
    out.append(
        f'<line x1="{mx:.1f}" y1="{bar_y - 12:.1f}" x2="{mx:.1f}" '
        f'y2="{bar_y + bar_h + 2:.1f}" class="ch-you" />'
    )
    out.append(
        f'<circle cx="{mx:.1f}" cy="{bar_y + bar_h / 2:.1f}" r="5" '
        f'class="ch-you-dot"><title>{_esc(value_label)}</title></circle>'
    )
    anchor = 'start' if mx < left + 60 else ('end' if mx > right - 60 else 'middle')
    out.append(
        f'<text x="{mx:.1f}" y="{bar_y - 18:.1f}" class="ch-youlabel" '
        f'text-anchor="{anchor}">{_esc(value_label)}</text>'
    )
    out.append('</svg>')
    return ''.join(out)
