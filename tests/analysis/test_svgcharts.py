import re

from running_analysis import svgcharts as sc


def _series(label='a', slot=1, **kwargs):
    return sc.Series(label, [0.0, 1.0, 2.0], [1.0, 3.0, 2.0], slot=slot, **kwargs)


def test_nice_ticks_are_round_and_span_the_range():
    ticks = sc.nice_ticks(0.0, 97.0)
    assert ticks[0] <= 0.0 and ticks[-1] >= 97.0
    assert all(abs(t % 25.0) < 1e-9 for t in ticks)


def test_nice_ticks_handles_a_flat_range():
    assert len(sc.nice_ticks(5.0, 5.0)) >= 2


def test_line_chart_emits_svg_with_axes_and_hover_titles():
    svg = sc.line_chart([_series()], [(0.0, 'Jan'), (2.0, 'Feb')])
    assert svg.startswith('<svg viewBox="0 0 760')
    assert 'class="ch-grid"' in svg and 'class="ch-axis"' in svg
    assert svg.count('<title>') == 3  # one hover target per point
    assert 'stroke-width="2"' in svg


def test_line_chart_legend_only_for_multiple_series():
    single = sc.line_chart([_series()], [(0.0, 'Jan')])
    assert 'ch-legend' not in single
    double = sc.line_chart([_series('a'), _series('b', slot=2)], [(0.0, 'Jan')])
    assert double.count('ch-legend') == 2


def test_line_chart_empty_state():
    assert 'Not enough data' in sc.line_chart([], [])
    assert 'Not enough data' in sc.line_chart([sc.Series('a', [], [])], [])


def test_line_chart_does_not_pad_a_non_negative_scale_below_zero():
    series = sc.Series('a', [0.0, 1.0], [0.0, 100.0])
    svg = sc.line_chart([series], [(0.0, 'x')], y_fmt=lambda v: f'{v:.0f}')
    labels = re.findall(r'text-anchor="end">(-?\d+)</text>', svg)
    assert labels and all(int(v) >= 0 for v in labels)


def test_line_chart_keeps_a_negative_scale_when_the_data_is_negative():
    series = sc.Series('a', [0.0, 1.0], [-50.0, 100.0])
    svg = sc.line_chart([series], [(0.0, 'x')], y_fmt=lambda v: f'{v:.0f}')
    assert any(int(v) < 0 for v in re.findall(r'text-anchor="end">(-?\d+)</text>', svg))


def test_line_chart_dots_mode_draws_no_path():
    svg = sc.line_chart([_series(mode='dots')], [(0.0, 'Jan')])
    assert '<path' not in svg
    assert svg.count('<circle') >= 3


def test_line_chart_end_label_and_band():
    svg = sc.line_chart(
        [_series(end_label='2.0')],
        [(0.0, 'Jan')],
        bands=[sc.Band(0.8, 1.3, 'sweet spot')],
    )
    assert 'ch-endlabel' in svg and '2.0' in svg
    assert 'ch-band' in svg and 'sweet spot' in svg


def test_line_chart_thins_hover_targets_on_dense_series():
    n = 1000
    dense = sc.Series(
        'a', [float(i) for i in range(n)], [float(i % 7) for i in range(n)]
    )
    svg = sc.line_chart([dense], [(0.0, 'Jan')])
    assert svg.count('<title>') <= sc.MAX_HIT_TARGETS + 1


def test_line_chart_escapes_tooltip_text():
    series = sc.Series('a', [0.0], [1.0], tooltips=['<script>&"'])
    svg = sc.line_chart([series], [(0.0, 'x')])
    assert '<script>' not in svg
    assert '&lt;script&gt;' in svg


def test_column_chart_caps_bar_width_and_rounds_the_cap():
    svg = sc.column_chart(['a', 'b'], [1.0, 2.0])
    widths = [float(w) for w in re.findall(r'<rect[^>]*width="([\d.]+)"', svg)]
    assert widths and max(widths) <= sc.MAX_BAR_W
    assert 'rx="4"' in svg


def test_column_chart_highlight_uses_a_second_slot():
    svg = sc.column_chart(
        ['a', 'b'], [1.0, 2.0], slot=1, highlight_slot=2, highlight_index=1
    )
    assert 'var(--series-2)' in svg and 'var(--series-1)' in svg


def test_column_chart_labels_every_nth_column():
    svg = sc.column_chart([str(i) for i in range(10)], [1.0] * 10, x_tick_every=5)
    assert svg.count('text-anchor="middle"') == 2


def test_column_chart_empty_state():
    assert 'Not enough data' in sc.column_chart([], [])


def test_share_bar_normalises_and_labels_every_segment():
    html = sc.share_bar(
        [('Easy', 0.6, 'var(--ordinal-1)'), ('Hard', 0.2, 'var(--ordinal-3)')]
    )
    assert 'width:75.00%' in html and 'width:25.00%' in html
    assert '<strong>75%</strong>' in html and 'Easy' in html


def test_share_bar_drops_empty_segments_and_empty_state():
    html = sc.share_bar([('Easy', 1.0, 'var(--ordinal-1)'), ('Hard', 0.0, 'x')])
    assert 'Hard' not in html
    assert 'No heart-rate zone data' in sc.share_bar([])


def _levels():
    return [(10, 26.8), (25, 31.9), (50, 37.8), (75, 45.0), (90, 52.1)]


def test_percentile_strip_draws_the_bands_the_median_and_the_athlete():
    svg = sc.percentile_strip(
        _levels(), 45.0, value_label='you · 45.0', tick_fmt=lambda v: f'{v:.1f}'
    )
    assert svg.startswith('<svg viewBox="0 0 760')
    assert 'class="ch-strip-outer"' in svg
    assert 'class="ch-strip-inner"' in svg
    assert 'class="ch-strip-median"' in svg
    assert 'class="ch-you-dot"' in svg
    assert 'you · 45.0' in svg
    # every published percentile is labelled, in value and in rank
    for pct, value in _levels():
        assert f'{value:.1f}' in svg
        assert f'>{pct}th<' in svg


def test_percentile_strip_stays_inside_its_viewbox():
    svg = sc.percentile_strip(
        _levels(), 60.0, value_label='you · 60.0', tick_fmt=lambda v: f'{v:.0f}'
    )
    height = int(re.search(r'<svg viewBox="0 0 760 (\d+)"', svg).group(1))
    ys = [float(y) for y in re.findall(r'y[12]?="([0-9.]+)"', svg)]
    assert max(ys) <= height
    assert min(ys) >= 0


def test_percentile_strip_places_an_out_of_range_value_on_the_axis():
    low = sc.percentile_strip(
        _levels(), 10.0, value_label='you', tick_fmt=lambda v: f'{v:.0f}'
    )
    marker = float(re.search(r'<circle cx="([0-9.]+)"', low).group(1))
    band_x = float(re.search(r'class="ch-strip-outer"', low) and
                   re.search(r'<rect x="([0-9.]+)"', low).group(1))
    assert marker < band_x  # drawn left of the published range, not clipped onto it


def test_percentile_strip_needs_at_least_two_points():
    assert 'No reference distribution' in sc.percentile_strip(
        [(50, 30.0)], 30.0, value_label='you', tick_fmt=str
    )


def _coords(svg, tag_prefix):
    """Every (x, y) pair inside the path data of the given element."""
    import re

    out = []
    for match in re.finditer(r'<path d="([^"]+)"', svg):
        for x, y in re.findall(r'([-\d.]+),([-\d.]+)', match.group(1)):
            out.append((float(x), float(y)))
    return out


def test_a_ribbon_renders_between_its_bounds():
    series = sc.Series(
        'Projected',
        x=[0.0, 1.0, 2.0, 3.0],
        y=[50.0, 51.0, 52.0, 53.0],
        ribbon=([48.0, 48.5, 49.0, 49.5], [52.0, 53.5, 55.0, 56.5]),
    )
    svg = sc.line_chart([series], [(0.0, 'now'), (3.0, 'race')])

    assert 'fill-opacity="0.12"' in svg
    # the band must be behind the line it belongs to
    assert svg.index('fill-opacity="0.12"') < svg.index('stroke-width="2"')


def test_a_ribbon_stays_inside_the_viewbox():
    # Geometry outside the viewBox does not error, it silently vanishes — the
    # same trap the percentile strip has a bounds test for.
    height = 260
    series = sc.Series(
        'Projected',
        x=list(range(12)),
        y=[50.0 + i * 0.3 for i in range(12)],
        ribbon=(
            [44.0 + i * 0.2 for i in range(12)],
            [56.0 + i * 0.4 for i in range(12)],
        ),
    )
    svg = sc.line_chart([series], [(0.0, 'now')], height=height)

    for x, y in _coords(svg, 'path'):
        assert 0.0 <= x <= sc.WIDTH
        assert 0.0 <= y <= height


def test_a_ribbon_widens_the_y_scale_to_contain_it():
    narrow = sc.line_chart(
        [sc.Series('a', [0.0, 1.0], [50.0, 51.0])], [(0.0, 'x')]
    )
    wide = sc.line_chart(
        [
            sc.Series(
                'a', [0.0, 1.0], [50.0, 51.0], ribbon=([20.0, 20.0], [80.0, 80.0])
            )
        ],
        [(0.0, 'x')],
    )
    # the ribbon's extremes must be inside the axis, so the tick labels differ
    assert narrow != wide
    assert '80' in wide or '75' in wide


def test_a_mismatched_ribbon_is_ignored_rather_than_raising():
    series = sc.Series(
        'a', [0.0, 1.0, 2.0], [50.0, 51.0, 52.0], ribbon=([49.0], [53.0, 54.0])
    )
    svg = sc.line_chart([series], [(0.0, 'x')])

    assert svg.startswith('<svg')
    assert 'fill-opacity="0.12"' not in svg


def test_a_chart_without_a_ribbon_is_unchanged():
    plain = sc.Series('a', [0.0, 1.0], [50.0, 51.0])
    assert 'fill-opacity="0.12"' not in sc.line_chart([plain], [(0.0, 'x')])


def test_highlight_indices_colour_exactly_the_named_bars():
    svg = sc.column_chart(
        ['a', 'b', 'c', 'd'],
        [1.0, 2.0, 3.0, 4.0],
        slot=1,
        highlight_slot=2,
        highlight_indices=[1, 3],
    )
    assert svg.count('var(--series-2)') == 2
    assert svg.count('var(--series-1)') == 2


def test_the_original_single_highlight_still_works():
    svg = sc.column_chart(
        ['a', 'b', 'c'], [1.0, 2.0, 3.0], slot=1, highlight_slot=2, highlight_index=2
    )
    assert svg.count('var(--series-2)') == 1


def test_highlight_indices_ignores_out_of_range_entries():
    svg = sc.column_chart(
        ['a', 'b'], [1.0, 2.0], slot=1, highlight_slot=2, highlight_indices=[5, -1, 0]
    )
    assert svg.count('var(--series-2)') == 1
