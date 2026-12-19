/* Hand-built SVG charts for the dashboards.
 *
 * Ported from the report's svgcharts.py, so the same rules hold:
 *  - colours only through CSS custom properties, so light and dark follow the
 *    system appearance;
 *  - a non-negative scale clamps at zero instead of padding below it;
 *  - ticks use the nice-number rule;
 *  - ordered categories get an ordinal ramp, unordered ones categorical slots.
 *
 * Pure drawing: every function takes a container element and plain data, and
 * nothing here fetches, formats a payload value, or knows about the app.
 * Labels arrive already formatted; the only numbers formatted here are axis
 * ticks.
 */
'use strict';

(function (root) {
  const NS = 'http://www.w3.org/2000/svg';
  const PAD = { top: 14, right: 16, bottom: 28, left: 48 };

  // --- small helpers --------------------------------------------------------

  function svgEl(tag, attrs, style) {
    const el = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v !== null && v !== undefined) el.setAttribute(k, String(v));
    }
    for (const [k, v] of Object.entries(style || {})) el.style.setProperty(k, v);
    return el;
  }

  function text(parent, x, y, content, cls, anchor) {
    const t = svgEl('text', { x, y, class: cls || 'ch-tick', 'text-anchor': anchor || 'middle' });
    t.textContent = content;
    parent.appendChild(t);
    return t;
  }

  function finite(v) {
    return typeof v === 'number' && Number.isFinite(v);
  }

  function niceStep(rough) {
    if (!(rough > 0)) return 1;
    const exp = Math.floor(Math.log10(rough));
    const frac = rough / 10 ** exp;
    const nice = frac <= 1 ? 1 : frac <= 2 ? 2 : frac <= 5 ? 5 : 10;
    return nice * 10 ** exp;
  }

  /** Round, human tick values covering [lo, hi] (the svgcharts.nice_ticks rule). */
  function niceTicks(lo, hi, count) {
    count = count || 4;
    if (!finite(lo) || !finite(hi)) return [];
    if (hi === lo) {
      const pad = Math.abs(lo) * 0.1 || 1;
      lo -= pad;
      hi += pad;
    }
    const step = niceStep((hi - lo) / count);
    const start = Math.ceil(lo / step - 1e-9) * step;
    const out = [];
    for (let v = start; v <= hi + step * 1e-9; v += step) {
      out.push(Math.abs(v) < step * 1e-9 ? 0 : Number(v.toPrecision(12)));
    }
    return out;
  }

  const CLOCK_STEPS = [5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600, 7200, 18000];

  /** Ticks for a scale in seconds: round minutes, not round hundreds. */
  function clockTicks(lo, hi, count) {
    const rough = (hi - lo) / (count || 4);
    const step = CLOCK_STEPS.find((s) => s >= rough) || CLOCK_STEPS[CLOCK_STEPS.length - 1];
    const out = [];
    for (let v = Math.ceil(lo / step) * step; v <= hi; v += step) out.push(v);
    return out;
  }

  function extent(values, opts) {
    let lo = Infinity;
    let hi = -Infinity;
    for (const v of values) {
      if (!finite(v)) continue;
      if (v < lo) lo = v;
      if (v > hi) hi = v;
    }
    if (lo === Infinity) return null;
    if (opts && opts.robust && values.length > 20) {
      const sorted = values.filter(finite).sort((a, b) => a - b);
      const at = (q) => sorted[Math.min(sorted.length - 1, Math.max(0, Math.round(q * (sorted.length - 1))))];
      lo = at(0.02);
      hi = at(0.98);
    }
    const span = hi - lo || Math.abs(hi) * 0.1 || 1;
    lo -= span * 0.08;
    hi += span * 0.08;
    if (opts && opts.zero && lo < 0 && Math.min(...values.filter(finite)) >= 0) lo = 0;
    return [lo, hi];
  }

  function scale(d0, d1, r0, r1) {
    const k = d1 === d0 ? 0 : (r1 - r0) / (d1 - d0);
    const f = (v) => r0 + (v - d0) * k;
    f.invert = (p) => (k === 0 ? d0 : d0 + (p - r0) / k);
    return f;
  }

  const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

  function parseDate(iso) {
    if (!iso) return NaN;
    const [y, m, d] = String(iso).slice(0, 10).split('-').map(Number);
    return Date.UTC(y, m - 1, d);
  }

  function fmtDay(ms) {
    const d = new Date(ms);
    return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
  }

  function fmtDateLong(ms) {
    const d = new Date(ms);
    return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`;
  }

  /** Tick dates across [lo, hi]: month starts for long spans, weeks for short. */
  function timeTicks(lo, hi, maxTicks) {
    maxTicks = maxTicks || 6;
    const days = (hi - lo) / 86400000;
    const out = [];
    if (days > 75) {
      const d = new Date(lo);
      let y = d.getUTCFullYear();
      let m = d.getUTCMonth() + 1;
      const months = [];
      for (;;) {
        if (m > 11) { m = 0; y += 1; }
        const t = Date.UTC(y, m, 1);
        if (t > hi) break;
        months.push(t);
        m += 1;
      }
      const step = Math.max(1, Math.ceil(months.length / maxTicks));
      months.forEach((t, i) => { if (i % step === 0) out.push(t); });
      const multiYear = new Date(lo).getUTCFullYear() !== new Date(hi).getUTCFullYear();
      return out.map((t) => ({
        v: t,
        label: multiYear && new Date(t).getUTCMonth() === 0
          ? String(new Date(t).getUTCFullYear())
          : MONTHS[new Date(t).getUTCMonth()],
      }));
    }
    const stepDays = niceStep(days / maxTicks) >= 7 ? Math.ceil(days / maxTicks / 7) * 7 : Math.max(1, Math.ceil(days / maxTicks));
    for (let t = Math.ceil(lo / 86400000) * 86400000; t <= hi; t += stepDays * 86400000) {
      out.push({ v: t, label: fmtDay(t) });
    }
    return out;
  }

  // --- tooltip, crosshair and linked hover ---------------------------------

  let tip = null;
  function tooltip() {
    if (!tip) {
      tip = document.createElement('div');
      tip.className = 'ch-tip';
      tip.hidden = true;
      document.body.appendChild(tip);
    }
    return tip;
  }

  /** Show the tooltip near the pointer. `rows` are [label, value, colour?]. */
  function showTip(event, title, rows) {
    const el = tooltip();
    el.textContent = '';
    if (title) {
      const h = document.createElement('div');
      h.className = 'ch-tip-title';
      h.textContent = title;
      el.appendChild(h);
    }
    for (const [label, value, colour] of rows) {
      const row = document.createElement('div');
      row.className = 'ch-tip-row';
      if (colour) {
        const sw = document.createElement('span');
        sw.className = 'ch-swatch';
        sw.style.background = colour;
        row.appendChild(sw);
      }
      const l = document.createElement('span');
      l.textContent = label;
      const v = document.createElement('strong');
      v.textContent = value;
      row.append(l, v);
      el.appendChild(row);
    }
    el.hidden = false;
    const pad = 14;
    const w = el.offsetWidth;
    const h = el.offsetHeight;
    let x = event.clientX + pad;
    let y = event.clientY + pad;
    if (x + w > window.innerWidth - 8) x = event.clientX - w - pad;
    if (y + h > window.innerHeight - 8) y = event.clientY - h - pad;
    el.style.left = `${x}px`;
    el.style.top = `${y}px`;
  }

  function hideTip() {
    if (tip) tip.hidden = true;
  }

  // Charts in one group share a hover: pointing at a date in one marks it in
  // all of them.
  const groups = new Map();
  function joinGroup(name, handler) {
    if (!name) return () => {};
    if (!groups.has(name)) groups.set(name, new Set());
    groups.get(name).add(handler);
    return (x) => { for (const h of groups.get(name)) h(x); };
  }
  function resetGroup(name) {
    groups.delete(name);
  }

  function frame(container, height, opts) {
    container.textContent = '';
    const width = Math.max(240, container.clientWidth || 640);
    const svg = svgEl('svg', {
      viewBox: `0 0 ${width} ${height}`,
      width: '100%',
      height,
      class: 'ch',
      role: 'img',
      'aria-label': (opts && opts.label) || 'chart',
    });
    container.appendChild(svg);
    return { svg, width, height };
  }

  function yAxis(svg, ticks, y, x0, x1, fmt) {
    for (const t of ticks) {
      const py = y(t);
      svg.appendChild(svgEl('line', { x1: x0, x2: x1, y1: py, y2: py, class: 'ch-grid' }));
      text(svg, x0 - 6, py + 4, fmt(t), 'ch-tick', 'end');
    }
  }

  function empty(container, message) {
    container.textContent = '';
    const p = document.createElement('p');
    p.className = 'empty';
    p.textContent = message || 'Nothing to chart yet.';
    container.appendChild(p);
  }

  // --- line chart -----------------------------------------------------------

  /**
   * Multi-series line chart.
   *
   * opts.series: [{label, colour, points:[{x, y}], dots, dashed,
   *                fmt (y → string for the tooltip), width}]
   * opts.x: 'time' (x in ms) | 'number'; opts.xFmt for number axes.
   * opts.xTicks: explicit tick positions for a number axis.
   * series[].line with series[].dots: draw the line as well as the dots.
   * opts.bands: [{y0, y1, colour, label}] shaded across the plot.
   * opts.ribbon: {points:[{x, lo, hi}], colour} uncertainty band.
   * opts.invert: lower values at the top (paces).
   * opts.zero: clamp a non-negative left axis at zero.
   * opts.yFmt: tick formatter; opts.clock: the axis is in seconds.  opts.group: linked hover name.
   * opts.markers: [{x, label}] vertical rules.  opts.robust: trim outliers.
   * opts.onPick(x): called on click with the nearest x.
   * opts.padRight: right margin, so stacked charts can line up.
   * opts.bandLabels: 'margin' puts band names beside the plot, not over it.
   * opts.also: series named in the tooltip but drawn elsewhere.
   * opts.drag: {x, onMove(x)} a draggable vertical marker.
   */
  // A key for a chart with more than one series: colour and dash, named.
  function legend(container, series) {
    const box = document.createElement('div');
    box.className = 'legend';
    for (const s of series) {
      const item = document.createElement('span');
      const sw = document.createElement('span');
      sw.className = `ch-swatch${s.dashed ? ' dashed' : s.dots ? ' round' : ' line'}`;
      sw.style.setProperty(s.dashed ? 'border-color' : 'background', s.colour);
      item.append(sw, document.createTextNode(` ${s.label}`));
      box.appendChild(item);
    }
    container.appendChild(box);
  }

  function lineChart(container, opts) {
    const series = (opts.series || []).filter((s) => s.points && s.points.some((p) => finite(p.y)));
    if (!series.length) return empty(container, opts.empty);
    const height = opts.height || 220;
    const pad = { ...PAD, right: opts.padRight || PAD.right };
    const { svg, width } = frame(container, height, opts);
    if (series.length > 1 && opts.legend !== false) legend(container, series);

    const xs = series.flatMap((s) => s.points.map((p) => p.x)).filter(finite);
    if (opts.ribbon) xs.push(...opts.ribbon.points.map((p) => p.x).filter(finite));
    let x0 = Math.min(...xs);
    let x1 = Math.max(...xs);
    if (opts.xDomain) [x0, x1] = opts.xDomain;
    if (x0 === x1) { x0 -= 1; x1 += 1; }
    // room for a whole dot at either end, rather than half of one
    const inset = !opts.xDomain && series.some((s) => s.dots) ? ((x1 - x0) * 10) / width : 0;
    x0 -= inset;
    x1 += inset;
    const x = scale(x0, x1, pad.left, width - pad.right);

    const leftVals = series.flatMap((s) => s.points.map((p) => p.y));
    if (opts.ribbon) opts.ribbon.points.forEach((p) => leftVals.push(p.lo, p.hi));
    if (opts.bands && opts.fitBands) opts.bands.forEach((b) => leftVals.push(b.y0, b.y1));
    let ly = opts.yDomain || extent(leftVals, { zero: opts.zero, robust: opts.robust });
    if (!ly) ly = [0, 1];
    const yTop = pad.top;
    const yBot = height - pad.bottom;
    const y = opts.invert ? scale(ly[0], ly[1], yTop, yBot) : scale(ly[0], ly[1], yBot, yTop);

    const clipId = `clip${Math.random().toString(36).slice(2)}`;
    const defs = svgEl('defs');
    const clip = svgEl('clipPath', { id: clipId });
    clip.appendChild(svgEl('rect', { x: pad.left, y: yTop, width: width - pad.left - pad.right, height: yBot - yTop }));
    defs.appendChild(clip);
    svg.appendChild(defs);
    const plot = svgEl('g', { 'clip-path': `url(#${clipId})` });

    for (const b of opts.bands || []) {
      // clamped to the axis at both ends, so a band off the scale has no height
      const within = (v) => Math.max(Math.min(...ly), Math.min(Math.max(...ly), v));
      const a = y(within(b.y0));
      const c = y(within(b.y1));
      if (a === c) continue;
      plot.appendChild(svgEl('rect', {
        x: pad.left, width: width - pad.left - pad.right, y: Math.min(a, c), height: Math.abs(c - a), class: 'ch-band',
      }, { fill: b.colour || 'var(--series-3)' }));
      if (b.label && opts.bandLabels === 'margin') {
        if (Math.abs(c - a) >= 12) text(svg, width - pad.right + 8, (a + c) / 2 + 4, b.label, 'ch-band-label', 'start');
      } else if (b.label) text(plot, width - pad.right - 4, Math.min(a, c) + 11, b.label, 'ch-band-label', 'end');
    }

    yAxis(svg, (opts.clock ? clockTicks : niceTicks)(Math.min(...ly), Math.max(...ly), 4), y, pad.left, width - pad.right, opts.yFmt || String);
    const xticks = opts.x === 'time' ? timeTicks(x0, x1) : (opts.xTicks || niceTicks(x0, x1, 5)).map((v) => ({ v, label: (opts.xFmt || String)(v) }));
    for (const t of xticks) {
      if (t.v < x0 || t.v > x1) continue;
      text(svg, x(t.v), height - 8, t.label);
    }
    svg.appendChild(svgEl('line', { x1: pad.left, x2: width - pad.right, y1: yBot, y2: yBot, class: 'ch-axis' }));

    if (opts.ribbon) {
      const pts = opts.ribbon.points.filter((p) => finite(p.lo) && finite(p.hi));
      if (pts.length > 1) {
        const d = pts.map((p, i) => `${i ? 'L' : 'M'}${x(p.x).toFixed(1)},${y(p.hi).toFixed(1)}`).join('')
          + pts.slice().reverse().map((p) => `L${x(p.x).toFixed(1)},${y(p.lo).toFixed(1)}`).join('') + 'Z';
        plot.appendChild(svgEl('path', { d, class: 'ch-ribbon' }, { fill: opts.ribbon.colour || 'var(--series-1)' }));
      }
    }

    for (const s of series) {
      if (!s.dots || s.line) {
        let d = '';
        let pen = false;
        for (const p of s.points) {
          if (!finite(p.y) || !finite(p.x)) { pen = false; continue; }
          d += `${pen ? 'L' : 'M'}${x(p.x).toFixed(1)},${y(p.y).toFixed(1)}`;
          pen = true;
        }
        plot.appendChild(svgEl('path', {
          d, class: 'ch-line', 'stroke-dasharray': s.dashed ? '5 4' : null,
        }, { stroke: s.colour, 'stroke-width': `${s.width || 2}px` }));
      }
      if (s.dots) {
        // dots mode thins nothing visually, but hit targets are shared below
        for (const p of s.points) {
          if (!finite(p.y)) continue;
          plot.appendChild(svgEl('circle', { cx: x(p.x), cy: y(p.y), r: s.r || 3, class: 'ch-dot' }, { fill: s.colour }));
        }
      }
    }
    svg.appendChild(plot);

    for (const m of opts.markers || []) {
      if (!finite(m.x) || m.x < x0 || m.x > x1) continue;
      svg.appendChild(svgEl('line', { x1: x(m.x), x2: x(m.x), y1: yTop, y2: yBot, class: 'ch-marker' }));
      if (m.label) text(svg, x(m.x) + 4, yTop + 10, m.label, 'ch-marker-label', 'start');
    }

    // crosshair + linked hover
    const cross = svgEl('line', { y1: yTop, y2: yBot, class: 'ch-cross', visibility: 'hidden' });
    svg.appendChild(cross);
    const allX = Array.from(new Set(series.flatMap((s) => s.points.map((p) => p.x)).filter(finite))).sort((a, b) => a - b);
    const nearest = (vx) => {
      let lo = 0;
      let hi = allX.length - 1;
      while (hi - lo > 1) {
        const mid = (lo + hi) >> 1;
        if (allX[mid] < vx) lo = mid; else hi = mid;
      }
      return Math.abs(allX[lo] - vx) <= Math.abs(allX[hi] - vx) ? allX[lo] : allX[hi];
    };
    const showAt = (vx) => {
      if (vx === null || !finite(vx) || vx < x0 || vx > x1) { cross.setAttribute('visibility', 'hidden'); return; }
      cross.setAttribute('x1', x(vx));
      cross.setAttribute('x2', x(vx));
      cross.setAttribute('visibility', 'visible');
    };
    const broadcast = joinGroup(opts.group, showAt);

    let drag = null;
    if (opts.drag && finite(opts.drag.x)) {
      drag = svgEl('g', { class: 'ch-drag' });
      const line = svgEl('line', { y1: yTop, y2: yBot });
      const knob = svgEl('circle', { cy: yTop + 2, r: 6 });
      drag.append(line, knob);
      const place = (vx) => {
        line.setAttribute('x1', x(vx)); line.setAttribute('x2', x(vx)); knob.setAttribute('cx', x(vx));
      };
      place(opts.drag.x);
      svg.appendChild(drag);
      drag.place = place;
    }

    const hit = svgEl('rect', { x: pad.left, y: yTop, width: width - pad.left - pad.right, height: yBot - yTop, class: 'ch-hit' });
    svg.appendChild(hit);
    const toData = (event) => {
      const box = svg.getBoundingClientRect();
      const px = ((event.clientX - box.left) / box.width) * width;
      return nearest(x.invert(px));
    };
    let dragging = false;
    hit.addEventListener('pointermove', (event) => {
      if (!allX.length) return;
      const vx = toData(event);
      broadcast(vx);
      if (dragging && drag) { drag.place(vx); opts.drag.onMove(vx); }
      const rows = [];
      for (const s of series.concat(opts.also || [])) {
        const p = s.points.find((q) => q.x === vx);
        if (p && finite(p.y)) rows.push([s.label, (s.fmt || String)(p.y), s.colour]);
      }
      if (opts.ribbon) {
        const r = opts.ribbon.points.find((q) => q.x === vx);
        if (r && opts.ribbon.fmt) rows.push([opts.ribbon.label || 'range', opts.ribbon.fmt(r), null]);
      }
      const title = opts.x === 'time' ? fmtDateLong(vx) : (opts.xFmt || String)(vx);
      showTip(event, title, rows);
    });
    hit.addEventListener('pointerleave', () => { broadcast(null); hideTip(); dragging = false; });
    if (drag) {
      hit.addEventListener('pointerdown', (event) => {
        dragging = true;
        const vx = toData(event);
        drag.place(vx);
        opts.drag.onMove(vx);
      });
      hit.addEventListener('pointerup', () => { dragging = false; });
    }
    if (opts.onPick) hit.addEventListener('click', (event) => opts.onPick(toData(event)));
    hit.style.cursor = drag ? 'ew-resize' : opts.onPick ? 'pointer' : 'crosshair';
    return svg;
  }

  // --- stacked columns ------------------------------------------------------

  /**
   * opts.rows: [{x (ms), label, parts:[number], title}]
   * opts.keys: [{label, colour}] in stack order (bottom first).
   * opts.ghost: {x, value, label} an outline column (a target).
   * opts.yFmt, opts.valueFmt, opts.group, opts.highlight: Set of x values.
   */
  function stackedColumns(container, opts) {
    const rows = opts.rows || [];
    if (!rows.length) return empty(container, opts.empty);
    const height = opts.height || 220;
    const { svg, width } = frame(container, height, opts);
    const xs = rows.map((r) => r.x);
    if (opts.ghost) xs.push(opts.ghost.x);
    const step = 7 * 86400000;
    const x0 = Math.min(...xs) - step / 2;
    const x1 = Math.max(...xs) + step / 2;
    const x = scale(x0, x1, PAD.left, width - PAD.right);
    const totals = rows.map((r) => r.parts.reduce((a, b) => a + (b || 0), 0));
    if (opts.ghost) totals.push(opts.ghost.value || 0);
    const top = Math.max(...totals, 1) * 1.08;
    const yBot = height - PAD.bottom;
    const y = scale(0, top, yBot, PAD.top);
    yAxis(svg, niceTicks(0, top, 4), y, PAD.left, width - PAD.right, opts.yFmt || String);
    for (const t of timeTicks(x0, x1)) text(svg, x(t.v), height - 8, t.label);
    const barW = Math.max(2, Math.min(24, (x(x0 + step) - x(x0)) * 0.72));
    const cross = svgEl('rect', { y: PAD.top, height: yBot - PAD.top, width: barW + 6, class: 'ch-colhover', visibility: 'hidden' });
    svg.appendChild(cross);
    const showAt = (vx) => {
      if (vx === null || !finite(vx)) { cross.setAttribute('visibility', 'hidden'); return; }
      const near = rows.reduce((a, r) => (Math.abs(r.x - vx) < Math.abs(a.x - vx) ? r : a), rows[0]);
      if (Math.abs(near.x - vx) > step) { cross.setAttribute('visibility', 'hidden'); return; }
      cross.setAttribute('x', x(near.x) - barW / 2 - 3);
      cross.setAttribute('visibility', 'visible');
    };
    const broadcast = joinGroup(opts.group, showAt);
    if (opts.ghost && finite(opts.ghost.value)) {
      const gy = y(opts.ghost.value);
      svg.appendChild(svgEl('rect', { x: x(opts.ghost.x) - barW / 2, y: gy, width: barW, height: yBot - gy, class: 'ch-ghost' }));
    }
    rows.forEach((r) => {
      let base = 0;
      const g = svgEl('g', { class: 'ch-col' });
      r.parts.forEach((v, i) => {
        if (!(v > 0)) return;
        const a = y(base);
        const b = y(base + v);
        g.appendChild(svgEl('rect', { x: x(r.x) - barW / 2, y: b, width: barW, height: Math.max(0.5, a - b) }, { fill: opts.keys[i].colour }));
        base += v;
      });
      if (opts.highlight && opts.highlight.has(r.x)) g.classList.add('ch-col-highlight');
      const hit = svgEl('rect', { x: x(r.x) - barW / 2 - 2, y: PAD.top, width: barW + 4, height: yBot - PAD.top, class: 'ch-hit' });
      hit.addEventListener('pointermove', (event) => {
        broadcast(r.x);
        const rowsTip = r.parts.map((v, i) => [opts.keys[i].label, (opts.valueFmt || String)(v || 0), opts.keys[i].colour]).filter((t, i) => r.parts[i] > 0);
        showTip(event, r.title || fmtDateLong(r.x), [...rowsTip, ['Total', r.label || '', null]]);
      });
      hit.addEventListener('pointerleave', () => { broadcast(null); hideTip(); });
      g.appendChild(hit);
      svg.appendChild(g);
    });
    svg.appendChild(svgEl('line', { x1: PAD.left, x2: width - PAD.right, y1: yBot, y2: yBot, class: 'ch-axis' }));
    return svg;
  }

  // --- a single horizontal stacked bar --------------------------------------

  /** opts.parts: [{label, value, colour}]; opts.height. Returns the element. */
  function zoneBar(container, opts) {
    const parts = (opts.parts || []).filter((p) => p.value > 0);
    const total = parts.reduce((a, p) => a + p.value, 0);
    const bar = document.createElement('div');
    bar.className = 'zonebar';
    if (opts.height) bar.style.height = `${opts.height}px`;
    if (!total) {
      bar.classList.add('zonebar-empty');
    }
    for (const p of parts) {
      const seg = document.createElement('span');
      seg.style.width = `${(p.value / total) * 100}%`;
      seg.style.background = p.colour;
      seg.addEventListener('pointermove', (event) => showTip(event, null, [[p.label, p.title || `${Math.round((p.value / total) * 100)}%`, p.colour]]));
      seg.addEventListener('pointerleave', hideTip);
      bar.appendChild(seg);
    }
    if (container) {
      container.textContent = '';
      container.appendChild(bar);
    }
    return bar;
  }

  // --- waterfall ------------------------------------------------------------

  /**
   * opts.steps: [{label, total (s) | delta (s), valueLabel, sentence}]: the
   * first and last carry a total, the ones between a signed delta.
   */
  function waterfall(container, opts) {
    const steps = opts.steps || [];
    if (steps.length < 2) return empty(container, opts.empty);
    const height = opts.height || 230;
    const { svg, width } = frame(container, height, opts);
    let run = 0;
    const bars = steps.map((s) => {
      if (finite(s.total)) { run = s.total; return { ...s, a: 0, b: s.total, kind: 'total' }; }
      const a = run;
      run += s.delta || 0;
      return { ...s, a, b: run, kind: (s.delta || 0) > 0 ? 'up' : 'down' };
    });
    const levels = bars.filter((b) => b.kind !== 'total').flatMap((b) => [b.a, b.b]).concat(bars.filter((b) => b.kind === 'total').map((b) => b.b));
    let lo = Math.min(...levels);
    let hi = Math.max(...levels);
    const span = hi - lo || hi * 0.05 || 60;
    lo -= span * 0.6;
    hi += span * 0.35;
    const yBot = height - PAD.bottom - 12;
    const y = scale(lo, hi, yBot, PAD.top);
    const slot = (width - PAD.left - PAD.right) / bars.length;
    yAxis(svg, (opts.clock ? clockTicks : niceTicks)(lo, hi, 4), y, PAD.left, width - PAD.right, opts.yFmt || String);
    bars.forEach((b, i) => {
      const cx = PAD.left + slot * (i + 0.5);
      const w = Math.min(64, slot * 0.6);
      const top = b.kind === 'total' ? y(b.b) : y(Math.max(b.a, b.b));
      const bottom = b.kind === 'total' ? yBot : y(Math.min(b.a, b.b));
      const colour = b.kind === 'total' ? 'var(--ordinal-2)' : b.kind === 'up' ? 'var(--critical)' : 'var(--good)';
      const rect = svgEl('rect', { x: cx - w / 2, y: top, width: w, height: Math.max(1, bottom - top), class: 'ch-wf' }, { fill: colour });
      rect.addEventListener('pointermove', (event) => showTip(event, b.label, [['', b.valueLabel || '', colour]].concat(b.sentence ? [[b.sentence, '', null]] : [])));
      rect.addEventListener('pointerleave', hideTip);
      svg.appendChild(rect);
      if (i < bars.length - 1) {
        const ly = y(b.b);
        svg.appendChild(svgEl('line', { x1: cx + w / 2, x2: cx + slot - w / 2, y1: ly, y2: ly, class: 'ch-wf-link' }));
      }
      text(svg, cx, top - 5, b.valueLabel || '', 'ch-wf-value');
      const words = String(b.label).split(' ');
      const half = Math.ceil(words.length / 2);
      text(svg, cx, height - 22, words.slice(0, words.length > 2 ? half : words.length).join(' '), 'ch-tick');
      if (words.length > 2) text(svg, cx, height - 9, words.slice(half).join(' '), 'ch-tick');
    });
    return svg;
  }

  // --- dot and whisker ------------------------------------------------------

  /** opts.rows: [{label, value, lo, hi, valueLabel, note, muted}] */
  function dotWhisker(container, opts) {
    const rows = opts.rows || [];
    const usable = rows.filter((r) => finite(r.value));
    if (!usable.length) return empty(container, opts.empty);
    const rowH = 30;
    const height = PAD.top + rows.length * rowH + PAD.bottom;
    const { svg, width } = frame(container, height, opts);
    const left = Math.min(200, width * 0.32);
    const vals = usable.flatMap((r) => [r.value, r.lo, r.hi]).filter(finite);
    if (opts.reference && finite(opts.reference.value)) vals.push(opts.reference.value);
    const ext = extent(vals);
    const x = scale(ext[0], ext[1], left, width - PAD.right);
    for (const t of (opts.clock ? clockTicks : niceTicks)(ext[0], ext[1], 4)) {
      svg.appendChild(svgEl('line', { x1: x(t), x2: x(t), y1: PAD.top, y2: height - PAD.bottom, class: 'ch-grid' }));
      text(svg, x(t), height - 8, (opts.xFmt || String)(t));
    }
    if (opts.reference && finite(opts.reference.value)) {
      const rx = x(opts.reference.value);
      svg.appendChild(svgEl('line', { x1: rx, x2: rx, y1: PAD.top - 4, y2: height - PAD.bottom, class: 'ch-marker' }));
      text(svg, rx + 4, PAD.top + 4, opts.reference.label || '', 'ch-marker-label', 'start');
    }
    rows.forEach((r, i) => {
      const cy = PAD.top + rowH * (i + 0.5);
      text(svg, left - 10, cy + 4, r.label, r.muted ? 'ch-label ch-muted' : 'ch-label', 'end');
      if (!finite(r.value)) {
        text(svg, left, cy + 4, r.note || 'not available', 'ch-muted', 'start');
        return;
      }
      if (finite(r.lo) && finite(r.hi)) svg.appendChild(svgEl('line', { x1: x(r.lo), x2: x(r.hi), y1: cy, y2: cy, class: 'ch-whisker' }));
      const dot = svgEl('circle', { cx: x(r.value), cy, r: 5, class: 'ch-dot' }, { fill: r.colour || 'var(--series-1)' });
      dot.addEventListener('pointermove', (event) => showTip(event, r.label, [['', r.valueLabel || '', null]].concat(r.note ? [[r.note, '', null]] : [])));
      dot.addEventListener('pointerleave', hideTip);
      svg.appendChild(dot);
    });
    return svg;
  }

  // --- dumbbell -------------------------------------------------------------

  /**
   * One row per category, a dot for each of two periods joined by a line.
   * opts.rows: [{label, from: {value, label, hollow, note}, to: {...},
   *              change: {label, tier}}]; opts.fromLabel / opts.toLabel name the
   * periods; opts.fromColour / opts.toColour colour them; opts.invert puts the
   * smallest value on the right (a pace axis, where right is faster);
   * opts.clock uses minute ticks. A hollow dot is a figure with a caveat (an
   * effort that was not all-out); a row with only one period draws one dot.
   */
  function dumbbell(container, opts) {
    const rows = opts.rows || [];
    const vals = rows.flatMap((r) => [r.from && r.from.value, r.to && r.to.value]).filter(finite);
    if (!vals.length) return empty(container, opts.empty);
    const rowH = 38;
    const height = PAD.top + rows.length * rowH + PAD.bottom;
    const { svg, width } = frame(container, height, opts);
    const left = Math.min(90, width * 0.18);
    const right = width - Math.min(150, width * 0.24);
    const ext = extent(vals);
    const x = opts.invert ? scale(ext[1], ext[0], left, right) : scale(ext[0], ext[1], left, right);
    for (const t of (opts.clock ? clockTicks : niceTicks)(ext[0], ext[1], 5)) {
      svg.appendChild(svgEl('line', { x1: x(t), x2: x(t), y1: PAD.top, y2: height - PAD.bottom, class: 'ch-grid' }));
      text(svg, x(t), height - 8, (opts.xFmt || String)(t));
    }
    const fromColour = opts.fromColour || 'var(--series-2)';
    const toColour = opts.toColour || 'var(--series-1)';
    rows.forEach((r, i) => {
      const cy = PAD.top + rowH * (i + 0.5);
      text(svg, left - 12, cy + 4, r.label, 'ch-label', 'end');
      const a = r.from && finite(r.from.value) ? r.from : null;
      const b = r.to && finite(r.to.value) ? r.to : null;
      if (!a && !b) {
        text(svg, left, cy + 4, opts.emptyRow || 'not run in either period', 'ch-muted', 'start');
        return;
      }
      if (a && b) {
        const tier = (r.change && r.change.tier) || 'neutral';
        svg.appendChild(svgEl('line', { x1: x(a.value), x2: x(b.value), y1: cy, y2: cy, class: `ch-db-link tier-${tier}` }));
      }
      const tipRows = [
        [opts.fromLabel || 'then', a ? a.label : '—', fromColour],
        [opts.toLabel || 'now', b ? b.label : '—', toColour],
      ];
      if (r.change && r.change.label) tipRows.push(['change', r.change.label, null]);
      for (const n of [a && a.note, b && b.note]) if (n) tipRows.push([n, '', null]);
      for (const [p, colour] of [[a, fromColour], [b, toColour]]) {
        if (!p) continue;
        const dot = svgEl('circle', { cx: x(p.value), cy, r: 6.5, class: p.hollow ? 'ch-db-dot hollow' : 'ch-db-dot' },
          p.hollow ? { stroke: colour } : { fill: colour });
        dot.addEventListener('pointermove', (event) => showTip(event, r.label, tipRows));
        dot.addEventListener('pointerleave', hideTip);
        svg.appendChild(dot);
      }
      if (r.change && r.change.label) {
        text(svg, right + 18, cy + 4, r.change.label, `ch-db-change tier-${r.change.tier || 'neutral'}`, 'start');
      }
    });
    return svg;
  }

  // --- mini columns -----------------------------------------------------------

  /**
   * A small zero-based column chart for a stat tile.
   * opts.bars: [{label, value, valueLabel, colour, faded, title}].
   */
  function miniColumns(container, opts) {
    const bars = opts.bars || [];
    const vals = bars.map((b) => b.value).filter(finite);
    if (!vals.length) return empty(container, opts.empty);
    const height = opts.height || 96;
    const { svg, width } = frame(container, height, opts);
    const top = 16;
    const bottom = height - 18;
    const hi = Math.max(...vals.map(Math.abs)) || 1;
    const y = scale(0, hi, bottom, top);
    const slot = width / bars.length;
    const w = Math.min(34, slot * 0.62);
    svg.appendChild(svgEl('line', { x1: 0, x2: width, y1: bottom, y2: bottom, class: 'ch-axis' }));
    bars.forEach((b, i) => {
      const cx = slot * (i + 0.5);
      text(svg, cx, height - 4, b.label, 'ch-tick');
      if (!finite(b.value)) {
        text(svg, cx, bottom - 4, '—', 'ch-muted');
        return;
      }
      const py = y(Math.max(0, b.value));
      const rect = svgEl('rect', { x: cx - w / 2, y: py, width: w, height: Math.max(1, bottom - py), rx: 3, class: b.faded ? 'ch-mini faded' : 'ch-mini' },
        { fill: b.colour || 'var(--series-1)' });
      rect.addEventListener('pointermove', (event) => showTip(event, b.title || b.label, [['', b.valueLabel || '', b.colour || null]]));
      rect.addEventListener('pointerleave', hideTip);
      svg.appendChild(rect);
      text(svg, cx, py - 4, b.valueLabel || '', b.faded ? 'ch-mini-value faded' : 'ch-mini-value');
    });
    return svg;
  }

  // --- percentile strip -----------------------------------------------------

  /**
   * opts.percentiles: {"10": v, "25": v, ...}; opts.value; opts.valueLabel;
   * opts.better: 'higher' | 'lower' | 'neither'; opts.percentileLabel.
   */
  function percentileStrip(container, opts) {
    const entries = Object.entries(opts.percentiles || {}).map(([p, v]) => [Number(p), v]).sort((a, b) => a[1] - b[1]);
    if (entries.length < 2 || !finite(opts.value)) return empty(container, opts.empty);
    const height = 70;
    const { svg, width } = frame(container, height, opts);
    const vals = entries.map((e) => e[1]).concat([opts.value]);
    const lo = Math.min(...vals);
    const hi = Math.max(...vals);
    const span = hi - lo || 1;
    const x = scale(lo - span * 0.05, hi + span * 0.05, 16, width - 16);
    const barY = 22;
    const ramp = opts.better === 'neither'
      ? ['var(--ordinal-1)', 'var(--ordinal-1)']
      : ['var(--ordinal-1)', 'var(--ordinal-3)'];
    for (let i = 0; i < entries.length - 1; i += 1) {
      const a = x(entries[i][1]);
      const b = x(entries[i + 1][1]);
      const shade = opts.better === 'neither' ? ramp[0] : (i % 2 ? ramp[1] : 'var(--ordinal-2)');
      svg.appendChild(svgEl('rect', { x: Math.min(a, b), y: barY, width: Math.abs(b - a), height: 10, class: 'ch-strip' }, { fill: shade }));
    }
    for (const [p, v] of entries) text(svg, x(v), barY + 26, `${p}th`, 'ch-tick');
    const vx = x(opts.value);
    svg.appendChild(svgEl('line', { x1: vx, x2: vx, y1: barY - 10, y2: barY + 14, class: 'ch-value-tick' }));
    text(svg, vx, barY - 13, opts.valueLabel || String(opts.value), 'ch-value-label');
    return svg;
  }

  // --- pace-zone ruler ------------------------------------------------------

  /**
   * opts.zones: [{zone, name, fast_s, slow_s, label}]; opts.dots: [{s, colour,
   * title, label}]. Faster is to the right.
   */
  function paceRuler(container, opts) {
    const zones = opts.zones || [];
    if (!zones.length) return empty(container, opts.empty);
    const height = 92;
    const { svg, width } = frame(container, height, opts);
    const vals = zones.flatMap((z) => [z.fast_s, z.slow_s]).concat((opts.dots || []).map((d) => d.s)).filter(finite);
    const lo = Math.min(...vals);
    const hi = Math.max(...vals);
    const span = hi - lo || 30;
    const x = scale(hi + span * 0.04, lo - span * 0.04, 16, width - 16);
    const ramp = ['var(--ordinal-1)', 'var(--ordinal-2)', 'var(--ordinal-3)', 'var(--series-2)', 'var(--critical)'];
    zones.forEach((z, i) => {
      const a = x(z.slow_s);
      const b = x(z.fast_s);
      const rect = svgEl('rect', { x: a, y: 30, width: Math.max(2, b - a), height: 16, class: 'ch-zone' }, { fill: ramp[i % ramp.length] });
      rect.addEventListener('pointermove', (event) => showTip(event, `${z.name} (${z.zone})`, [['pace', z.label, ramp[i % ramp.length]]]));
      rect.addEventListener('pointerleave', hideTip);
      svg.appendChild(rect);
      text(svg, (a + b) / 2, 62, z.zone, 'ch-tick');
    });
    for (const d of opts.dots || []) {
      if (!finite(d.s)) continue;
      const dot = svgEl('circle', { cx: x(d.s), cy: 18, r: 4, class: 'ch-dot' }, { fill: d.colour || 'var(--text-secondary)' });
      dot.addEventListener('pointermove', (event) => showTip(event, d.title || '', [['pace', d.label || '', d.colour]]));
      dot.addEventListener('pointerleave', hideTip);
      svg.appendChild(dot);
    }
    text(svg, 16, height - 6, 'slower', 'ch-muted', 'start');
    text(svg, width - 16, height - 6, 'faster', 'ch-muted', 'end');
    return svg;
  }

  // --- timeline -------------------------------------------------------------

  /**
   * opts.weeks: [{start (ms), phase, inactive, label, title}]; opts.phases:
   * {phase: colour}; opts.onSelect(i); opts.selected; opts.onRange(startMs,
   * endMs) when the user drags across it.
   */
  function timeline(container, opts) {
    const weeks = opts.weeks || [];
    if (!weeks.length) return empty(container, opts.empty);
    const height = 64;
    const { svg, width } = frame(container, height, opts);
    const day = 86400000;
    const x0 = weeks[0].start;
    const x1 = weeks[weeks.length - 1].start + 7 * day;
    const x = scale(x0, x1, 8, width - 8);
    weeks.forEach((w, i) => {
      const a = x(w.start);
      const b = x(w.start + 7 * day);
      const rect = svgEl('rect', { x: a + 1, y: 10, width: Math.max(1, b - a - 2), height: 26, rx: 4, class: `ch-week${w.inactive ? ' ch-week-away' : ''}${i === opts.selected ? ' ch-week-on' : ''}` }, { fill: (opts.phases || {})[w.phase] || 'var(--ordinal-1)' });
      rect.addEventListener('pointermove', (event) => showTip(event, w.title || '', w.tip || []));
      rect.addEventListener('pointerleave', hideTip);
      svg.appendChild(rect);
      if (w.inactive) {
        svg.appendChild(svgEl('rect', { x: a + 1, y: 10, width: Math.max(1, b - a - 2), height: 26, rx: 4, class: 'ch-hatch' }));
      }
      if (b - a > 26) text(svg, (a + b) / 2, 54, w.label || '', 'ch-tick');
    });
    // too many weeks to label each: say where the months fall instead
    if (x(x0 + 7 * day) - x(x0) <= 26) for (const t of timeTicks(x0, x1)) text(svg, x(t.v), 54, t.label);
    // drag across the timeline to mark days away
    let start = null;
    const band = svgEl('rect', { y: 6, height: 34, class: 'ch-select', visibility: 'hidden' });
    svg.appendChild(band);
    const toMs = (event) => {
      const box = svg.getBoundingClientRect();
      const px = ((event.clientX - box.left) / box.width) * width;
      return Math.floor(x.invert(px) / day) * day;
    };
    svg.addEventListener('pointerdown', (event) => { start = toMs(event); svg.setPointerCapture(event.pointerId); });
    svg.addEventListener('pointermove', (event) => {
      if (start === null) return;
      const now = toMs(event);
      band.setAttribute('x', x(Math.min(start, now)));
      band.setAttribute('width', Math.abs(x(now) - x(start)) + 2);
      band.setAttribute('visibility', 'visible');
    });
    svg.addEventListener('pointerup', (event) => {
      if (start === null) return;
      const end = toMs(event);
      const a = Math.min(start, end);
      const b = Math.max(start, end);
      start = null;
      band.setAttribute('visibility', 'hidden');
      if (b - a >= day && opts.onRange) opts.onRange(a, b);
      else if (opts.onSelect) {
        const i = weeks.findIndex((w) => a >= w.start && a < w.start + 7 * day);
        if (i >= 0) opts.onSelect(i);
      }
    });
    return svg;
  }

  root.Charts = {
    niceTicks, timeTicks, parseDate, fmtDay, fmtDateLong, lineChart, stackedColumns, zoneBar,
    waterfall, dotWhisker, dumbbell, miniColumns, percentileStrip, paceRuler, timeline, showTip, hideTip, resetGroup,
  };
})(window);
