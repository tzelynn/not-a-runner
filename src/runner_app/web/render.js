/* The dashboards, drawn from their payloads.
 *
 * Pure: payload in, DOM out. No fetch, no session token, no timers — which is
 * what lets an export inline this file and render the same screens offline.
 * Anything that changes data on disk (choosing run days, editing the race) is
 * an `actions` callback supplied by app.js; without one the control is not
 * drawn, so an export shows no buttons that cannot work.
 *
 * Every string from the payload is placed with textContent, never parsed as markup:
 * run names come from Garmin and are not ours to trust.
 */
'use strict';

(function (root) {
  const C = root.Charts;

  // --- DOM helpers ---------------------------------------------------------

  function h(tag, attrs, ...kids) {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === null || v === undefined || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k === 'text') el.textContent = v;
      else if (k === 'on') for (const [ev, fn] of Object.entries(v)) el.addEventListener(ev, fn);
      else if (k === 'data') for (const [dk, dv] of Object.entries(v)) el.dataset[dk] = dv;
      else if (k === 'hidden') el.hidden = true;
      // WKWebView never shows a native title tooltip, so every title becomes the
      // page's own popover (see installTips) and stays readable to assistive tech.
      else if (k === 'title') { el.dataset.tip = v; el.setAttribute('aria-label', v); }
      else el.setAttribute(k, v === true ? '' : String(v));
    }
    for (const kid of kids.flat(Infinity)) {
      if (kid === null || kid === undefined || kid === false) continue;
      el.appendChild(typeof kid === 'string' || typeof kid === 'number' ? document.createTextNode(String(kid)) : kid);
    }
    return el;
  }

  // Element.append writes null as the text "null"; this skips it, as h() does.
  function put(el, ...kids) {
    el.append(...kids.flat(Infinity).filter((k) => k !== null && k !== undefined && k !== false));
    return el;
  }

  function clear(el) {
    el.textContent = '';
    return el;
  }

  const TIER_WORD = { good: 'on track', warning: 'worth attention', critical: 'act now', neutral: 'context' };
  const ZONE_COLOURS = ['var(--ordinal-1)', 'var(--ordinal-1)', 'var(--ordinal-2)', 'var(--ordinal-3)', 'var(--ordinal-3)'];
  const INTENSITY = [
    { label: 'Easy', colour: 'var(--ordinal-1)' },
    { label: 'Moderate', colour: 'var(--ordinal-2)' },
    { label: 'Hard', colour: 'var(--ordinal-3)' },
    { label: 'No heart rate', colour: 'var(--grid)' },
  ];

  const PHASE_COLOURS = { base: 'var(--ordinal-1)', build: 'var(--ordinal-2)', peak: 'var(--ordinal-3)', taper: 'var(--series-3)' };

  function dot(tier) {
    return h('span', { class: `tier-dot tier-${tier || 'neutral'}`, title: TIER_WORD[tier] || '' });
  }

  function badge(tier, title) {
    return tier ? h('span', { class: 'badge', title: title || 'How far this number can be trusted', text: tier }) : null;
  }

  function card(title, opts, ...body) {
    opts = opts || {};
    const head = h('div', { class: 'card-head' }, h('h2', { text: title }), opts.badge || null, opts.aside || null);
    return h('section', { class: `card ${opts.cls || ''}`, id: opts.id || null }, head, ...body);
  }

  // A metric name with its gloss on hover, focus or click: what it is and which
  // way is better. A key the passed glossary lacks is looked up in both payloads'
  // glossaries before giving up, so a link is never drawn without its popover.
  function lookupTerm(glossary, key) {
    if (!key) return null;
    return (glossary || {})[key]
      || ((state.board && state.board.glossary) || {})[key]
      || ((state.race && state.race.glossary) || {})[key]
      || null;
  }

  function term(glossary, key, label) {
    const t = lookupTerm(glossary, key);
    const text = label || (t && t.name) || key;
    if (!t) return h('span', { text });
    return h('span', {
      class: 'term', tabindex: '0', role: 'button',
      'aria-label': `${text}: ${t.short}`,
      data: { tip: t.short, tipTitle: t.name, tipMeta: t.direction_phrase || '' },
      text,
    });
  }

  // --- popovers ----------------------------------------------------------------

  // One popover for the whole page, anchored under whatever carries `data-tip`:
  // shown on hover and on keyboard focus, and pinned by a click so it also works
  // without a pointer. Event delegation, so redrawn screens need no rewiring.
  let tipEl = null;
  let tipFor = null;
  let tipPinned = false;

  function tipTarget(node) {
    return node && node.closest ? node.closest('[data-tip]') : null;
  }

  function showPop(target) {
    if (!target || !target.dataset.tip) return;
    if (!tipEl) {
      tipEl = h('div', { class: 'tip-pop', role: 'tooltip', hidden: true });
      document.body.appendChild(tipEl);
    }
    clear(tipEl);
    put(tipEl,
      target.dataset.tipTitle ? h('div', { class: 'tip-pop-title', text: target.dataset.tipTitle }) : null,
      h('div', { text: target.dataset.tip }),
      target.dataset.tipMeta ? h('div', { class: 'tip-pop-meta', text: target.dataset.tipMeta }) : null);
    tipEl.hidden = false;
    tipFor = target;
    const r = target.getBoundingClientRect();
    const w = tipEl.offsetWidth;
    const ht = tipEl.offsetHeight;
    let x = Math.min(Math.max(8, r.left), window.innerWidth - w - 8);
    let y = r.bottom + 6;
    if (y + ht > window.innerHeight - 8) y = r.top - ht - 6;
    tipEl.style.left = `${x}px`;
    tipEl.style.top = `${Math.max(8, y)}px`;
  }

  function hidePop() {
    if (tipEl) tipEl.hidden = true;
    tipFor = null;
    tipPinned = false;
  }

  function installTips() {
    if (installTips.done) return;
    installTips.done = true;
    document.addEventListener('pointerover', (e) => {
      const t = tipTarget(e.target);
      if (t && t !== tipFor) { tipPinned = false; showPop(t); }
    });
    document.addEventListener('pointerout', (e) => {
      const t = tipTarget(e.target);
      if (t && t === tipFor && !tipPinned && !t.contains(e.relatedTarget)) hidePop();
    });
    document.addEventListener('focusin', (e) => { const t = tipTarget(e.target); if (t) showPop(t); });
    document.addEventListener('focusout', (e) => { if (tipTarget(e.target) === tipFor && !tipPinned) hidePop(); });
    document.addEventListener('click', (e) => {
      const t = tipTarget(e.target);
      if (t && t.classList.contains('term')) {
        if (tipFor === t && tipPinned) { hidePop(); return; }
        showPop(t);
        tipPinned = true;
      } else if (tipPinned) hidePop();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') hidePop();
      else if ((e.key === 'Enter' || e.key === ' ') && tipTarget(e.target) && e.target.classList.contains('term')) {
        e.preventDefault();
        showPop(e.target);
        tipPinned = true;
      }
    });
    document.addEventListener('scroll', () => hidePop(), true);
  }

  function pace(s) {
    if (!Number.isFinite(s) || s <= 0) return '—';
    const r = Math.round(s);
    return `${Math.floor(r / 60)}:${String(r % 60).padStart(2, '0')}`;
  }

  function hms(s) {
    if (!Number.isFinite(s)) return '—';
    const r = Math.round(Math.abs(s));
    const hh = Math.floor(r / 3600);
    const mm = Math.floor((r % 3600) / 60);
    const ss = r % 60;
    const core = hh ? `${hh}:${String(mm).padStart(2, '0')}:${String(ss).padStart(2, '0')}` : `${mm}:${String(ss).padStart(2, '0')}`;
    return s < 0 ? `−${core}` : core;
  }

  const num = (d) => (v) => (Number.isFinite(v) ? v.toFixed(d) : '—');

  function table(head, rows) {
    return h('div', { class: 'table-wrap' },
      h('table', {},
        h('thead', {}, h('tr', {}, head.map((c) => h('th', { text: c })))),
        h('tbody', {}, rows.map((r) => h('tr', {}, r.map((c) => h('td', {}, c ?? '—')))))));
  }

  // A chart with a "Table" toggle beside it, so no value is reachable only by
  // hovering.
  function chartCard(title, opts, draw, tableFn) {
    const body = h('div', { class: 'chart' });
    const tbl = h('div', { class: 'chart-table', hidden: true });
    const toggle = h('button', { class: 'link small', type: 'button', text: 'Table' });
    toggle.addEventListener('click', () => {
      const showing = !tbl.hidden;
      tbl.hidden = showing;
      body.hidden = !showing;
      toggle.textContent = showing ? 'Table' : 'Chart';
      if (!showing) { clear(tbl).appendChild(tableFn()); }
    });
    const el = card(title, { ...opts, aside: h('div', { class: 'card-aside' }, opts.aside || null, toggle) }, opts.answer || null, opts.lead ? h('p', { class: 'lead', text: opts.lead }) : null, opts.intro || null, body, tbl, opts.foot || null);
    requestAnimationFrame(() => draw(body));
    return el;
  }

  // What a chart says, before the chart: the reading the payload already made.
  function answer(tier, words, confidence, caveat) {
    return h('p', { class: 'answer' }, dot(tier), h('span', { text: words }), confidence && confidence !== 'observed' ? badge(confidence, caveat) : null);
  }

  // --- state -----------------------------------------------------------------

  const state = {
    board: null,
    race: null,
    params: null,
    actions: null,
    range: '12w',
    compare: null,
    runId: null,
    revealRun: false,
    runFilter: { session: '', tier: '' },
    traceX: 'time',
    raceWeek: null,
    selectedDay: null,
    monthOpen: false,
    entered: false,
    day: null,
    detailsQuery: '',
    tab: 'today',
    panels: {},
  };

  // What the toolbar says: the screen's name, and on Today the date.
  function title(tab, day) {
    if (tab !== 'today') return tab[0].toUpperCase() + tab.slice(1);
    return day.toLocaleDateString('en-GB', { weekday: 'long', day: 'numeric', month: 'long' });
  }

  function goTo(tab, after) {
    if (state.actions && state.actions.showTab) state.actions.showTab(tab);
    else showTab(tab);
    if (after) requestAnimationFrame(after);
  }

  function showTab(tab) {
    state.tab = tab;
    for (const [name, panel] of Object.entries(state.panels)) panel.hidden = name !== tab;
    const heading = document.getElementById('toolbar-title');
    if (heading) heading.textContent = title(tab, state.day || new Date());
    for (const b of document.querySelectorAll('[data-tab]')) b.setAttribute('aria-current', b.dataset.tab === tab ? 'page' : 'false');
    // charts measure their container, so a newly shown tab is redrawn
    if (tab === 'trends') drawTrends();
    if (tab === 'progress') drawProgress();
    if (tab === 'runs') drawRuns();
    if (tab === 'race') drawRace();
  }

  function openRun(id) {
    state.runId = id;
    state.revealRun = true;
    goTo('runs');
  }

  // --- Today -----------------------------------------------------------------

  // A screen section with no box around it: spacing does the grouping.
  function section(title, aside, ...body) {
    return h('section', { class: 'sect' }, h('div', { class: 'sect-head' }, h('h2', { text: title }), aside || null), ...body);
  }

  const SVG_NS = 'http://www.w3.org/2000/svg';
  function svg(tag, attrs, words) {
    const el = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
    if (words) el.textContent = words;
    return el;
  }

  // The app icon drawn as the week: one lap is the target, the dot is you.
  // Laps run clockwise from the middle of the top straight.
  function track(vol) {
    const done = vol.done ? vol.done.km : 0;
    const frac = Math.max(0, Math.min(1, done / vol.target.km));
    const [cx, cy, half, radius] = [200, 105, 95, 91];
    const lap = (inset) => {
      const q = radius - inset;
      return `M${cx} ${cy - q} H${cx + half} A${q} ${q} 0 0 1 ${cx + half} ${cy + q} H${cx - half} A${q} ${q} 0 0 1 ${cx - half} ${cy - q} Z`;
    };
    const bend = Math.PI * radius;
    const length = 4 * half + 2 * bend;
    const at = (d) => {
      if (d <= half) return [cx + d, cy - radius];
      d -= half;
      if (d <= bend) return [cx + half + radius * Math.sin(d / radius), cy - radius * Math.cos(d / radius)];
      d -= bend;
      if (d <= 2 * half) return [cx + half - d, cy + radius];
      d -= 2 * half;
      if (d <= bend) return [cx - half - radius * Math.sin(d / radius), cy + radius * Math.cos(d / radius)];
      return [cx - half + d - bend, cy - radius];
    };
    const [x, y] = at(length * frac);
    const label = vol.done ? vol.done.label : '0 km';
    const el = svg('svg', { viewBox: '0 0 400 210', class: 'track', role: 'img', 'aria-label': `${label} of ${vol.target.label} this week` });
    return put(el,
      svg('path', { d: lap(36), class: 'track-infield' }),
      svg('path', { d: lap(22), class: 'track-line' }),
      svg('path', { d: lap(0), class: 'track-lane' }),
      frac ? svg('path', { d: lap(0), class: 'track-run', 'stroke-dasharray': `${length * frac} ${length}` }) : null,
      svg('circle', { cx: x, cy: y, r: 14, class: 'track-you' }),
      svg('text', { x: cx, y: 113, class: 'track-done' }, label.replace(' km', '')),
      svg('text', { x: cx, y: 137, class: 'track-of' }, `of ${vol.target.label} this week`));
  }

  // What to do next, why the week is shaped that way, and how far round it is.
  function hero(week) {
    const n = week.next_run || {};
    const vol = week.volume || {};
    const easy = vol.easy_share;
    return h('section', { class: 'hero' },
      h('div', { class: 'hero-main' },
        h('p', { class: 'hero-stance' }, dot(week.tier), h('strong', { text: ` ${week.headline}. ` }), week.summary),
        h('div', { class: 'hero-label', text: n.when ? `Next run · ${n.when}` : 'Next run' }),
        h('h1', { text: n.title }),
        n.pace ? h('div', { class: 'hero-pace num', text: n.pace.label }) : null,
        h('p', { class: 'hero-why' }, n.planned ? h('strong', { text: 'Changed. ' }) : null, n.why),
        week.readiness ? h('p', { class: 'hero-ready' }, dot(week.readiness.tier), ` ${week.readiness.text}`) : null),
      h('div', { class: 'hero-side' },
        vol.target
          ? [track(vol),
            easy ? h('p', { class: 'hero-easy' }, dot(easy.tier), ` ${easy.text}`) : null,
            h('p', { class: 'hero-aim', text: `Aim for ${easy ? `${easy.target_label} easy: ` : ''}about ${vol.easy ? vol.easy.label : '—'} easy and ${vol.quality ? vol.quality.label : '—'} hard.` })]
          : h('p', { class: 'hero-aim', text: 'No weekly target yet — log a full week first.' })));
  }

  // The share of a day's distance in each intensity, over every run that day.
  function dayShares(done) {
    const runs = (state.board.runs || []).filter((r) => done.activity_ids.includes(r.activity_id) && r.shares && r.distance);
    const total = runs.reduce((sum, r) => sum + r.distance.km, 0);
    if (!total) return null;
    return ['easy', 'moderate', 'hard'].map((k) => runs.reduce((sum, r) => sum + r.shares[k] * r.distance.km, 0) / total);
  }

  // The week as a skyline: a bar per day, as tall as the run is long. Solid is
  // run, outlined is planned.
  function skyline(week) {
    const days = week.schedule || [];
    const src = week.run_days || {};
    const button = (action, text, cls) => (state.actions && state.actions[action]
      ? h('button', { class: cls, type: 'button', text, on: { click: () => state.actions[action]() } })
      : null);
    if (!days.length) {
      return section('The week', h('div', { class: 'card-aside' }, button('editBreaks', 'Plan a break', 'link small'), button('editRunDays', 'Choose your run days', 'small')),
        h('p', { class: 'muted', text: 'Not enough history yet to know which days you run. Here is the week as a menu.' }),
        menu(week.sessions),
        monthAhead(week));
    }
    const distance = (d) => (d.done ? d.done.distance : d.distance);
    const longest = Math.max(1, ...days.map((d) => (distance(d) ? distance(d).km : 0)));
    const detail = h('div', { class: 'day-detail', hidden: true });
    const show = (d) => {
      clear(detail).hidden = !d;
      if (d) put(detail, dayDetail(d));
      for (const cell of row.children) {
        const on = !!d && cell.dataset.date === d.date;
        cell.classList.toggle('on', on);
        cell.setAttribute('aria-expanded', String(on));
      }
    };
    const bar = (d) => {
      const height = `height:${(distance(d).km / longest) * 72}px`;
      if (!d.done) return h('span', { class: `sky-bar planned ${d.kind}`, style: height });
      const shares = dayShares(d.done);
      return h('span', { class: 'sky-bar', style: height }, shares
        ? shares.map((s, i) => (s ? h('i', { style: `height:${s * 100}%;background:${INTENSITY[i].colour}` }) : null))
        : h('i', { style: `height:100%;background:${INTENSITY[3].colour}` }));
    };
    const row = h('div', { class: 'sky' }, days.map((d) => h('button', {
      type: 'button',
      class: `sky-day kind-${d.kind}${d.is_today ? ' today' : ''}${d.past && !d.done ? ' past' : ''}`,
      data: { date: d.date },
      on: { click: () => { state.selectedDay = state.selectedDay === d.date ? null : d.date; show(state.selectedDay ? d : null); } },
    },
    h('span', { class: 'sky-plot' }, distance(d)
      ? [h('span', { class: 'sky-km num', text: distance(d).label.replace(' km', '') }), bar(d)]
      : null),
    h('span', { class: 'sky-name', text: d.is_today ? 'Today' : d.weekday }),
    h('span', { class: 'sky-what' }, d.done ? [dot(d.done.tier), ' done'] : sessionName(d)))));
    show(days.find((d) => d.date === state.selectedDay) || null);
    const own = src.source === 'this_week';
    return section('The week', h('div', { class: 'card-aside' },
      h('span', { class: 'muted small', text: `km · outlined is planned${own ? '' : ' · your usual days'}` }),
      own ? h('span', { class: 'badge', text: 'This week only' }) : null,
      own ? button('resetWeek', 'Back to usual days', 'link small') : null,
      button('editBreaks', 'Plan a break', 'link small'),
      button('editWeek', 'Change this week’s days', 'small')),
      row, (src.notes || []).map((n) => h('p', { class: 'note', text: n })), detail, monthAhead(week));
  }

  // The road to the race: days left, the phases on the way, and the projection
  // with the range and tier it must never be printed without.
  function road(race) {
    const pr = state.race && state.race.prediction && state.race.race && state.race.race.date === race.date ? state.race.prediction : null;
    const phases = race.phases || [];
    return h('section', { class: 'card road' },
      h('div', {},
        h('div', { class: 'huge num', text: race.days_label }),
        race.days_unit ? h('div', { class: 'muted small', text: race.days_unit }) : null),
      h('div', { class: 'road-main' },
        h('div', { class: 'road-head' },
          h('strong', { text: race.label }),
          h('span', { class: 'muted small', text: race.date_label }),
          h('button', { class: 'link small', type: 'button', text: 'Race plan →', on: { click: () => goTo('race') } })),
        phases.length ? h('div', { class: 'road-phases' },
          phases.map((p, i) => h('div', { class: `road-phase${i ? '' : ' now'}`, style: `flex-grow:${p.weeks}` },
            h('b', { style: `background:${PHASE_COLOURS[p.phase]}` }),
            p.label,
            h('span', { class: 'muted', text: p.weeks_label }))),
          h('span', { class: 'road-you' })) : null),
      pr ? h('div', { class: 'road-end' },
        h('div', { class: 'muted small' }, 'projected ', badge(pr.tier)),
        h('div', { class: 'num road-time', text: pr.time.label }),
        h('div', { class: 'muted small', text: `${pr.lo.label} to ${pr.hi.label}` })) : null);
  }

  function menu(sessions) {
    return h('div', { class: 'menu' }, (sessions || []).map((s) => h('div', { class: 'menu-item' },
      h('div', { class: 'menu-name', text: `${s.count > 1 ? `${s.count} × ` : ''}${s.name}` }),
      h('div', { text: s.detail }),
      h('div', { class: 'muted small', text: s.note }))));
  }

  // One day spelled out.
  function dayDetail(d) {
    if (d.kind === 'rest' && !d.done) return [h('p', { class: 'muted', text: `${d.weekday}: rest, or an easy walk.` })];
    return [
      h('div', { class: 'day-detail-head' }, h('strong', { text: `${d.weekday} · ${d.session}` }), d.pace ? h('span', { class: 'muted', text: d.pace.label }) : null),
      d.detail ? h('p', { text: d.detail }) : null,
      h('p', { class: 'muted', text: d.note }),
      d.done ? h('p', {}, dot(d.done.tier), ` Ran ${d.done.distance.label}${d.done.verdict ? ` — ${d.done.verdict}` : ''} `,
        h('button', { class: 'link small', type: 'button', text: 'open run', on: { click: () => openRun(d.done.activity_ids[d.done.activity_ids.length - 1]) } })) : null,
    ];
  }

  // A week further out: seven days, each opening underneath on a click.
  function dayStrip(days, notes) {
    const detail = h('div', { class: 'day-detail', hidden: true });
    const showDay = (d) => {
      clear(detail).hidden = false;
      put(detail, dayDetail(d));
      for (const cell of strip.children) cell.classList.toggle('on', cell.dataset.date === d.date);
    };
    const strip = h('div', { class: 'strip' }, days.map((d) => h('button', {
      type: 'button',
      class: `day kind-${d.kind}`,
      data: { date: d.date },
      on: { click: () => showDay(d) },
    },
    h('div', { class: 'day-name', text: d.weekday }),
    h('div', { class: 'day-session', text: shortSession(d) }),
    d.pace ? h('div', { class: 'day-pace muted', text: d.pace.label }) : null)));
    return [strip, ...(notes || []), detail];
  }

  // The weeks after this one, folded away until asked for.
  function monthAhead(week) {
    const weeks = (week.month && week.month.weeks) || [];
    if (!weeks.length) return null;
    const body = h('div', { class: 'month', hidden: !state.monthOpen },
      h('p', { class: 'muted small' }, week.month.summary, ' ', state.actions && state.actions.editRunDays
        ? h('button', { class: 'link small', type: 'button', text: 'Change usual days', on: { click: () => state.actions.editRunDays() } })
        : null),
      weeks.map((w) => h('div', { class: 'month-week' },
        h('div', { class: 'month-head' },
          h('strong', { text: w.dates_label }),
          w.phase_label ? h('span', { class: 'badge', text: w.phase_label }) : null,
          h('span', { class: 'muted', text: w.volume ? w.volume.label : '' })),
        w.note ? h('p', { class: 'muted small', text: w.note }) : null,
        w.schedule.length ? dayStrip(w.schedule, w.schedule_notes.map((n) => h('p', { class: 'note', text: n }))) : menu(w.sessions))));
    const words = () => (state.monthOpen ? 'Hide the weeks ahead ▴' : 'Show the next month ▾');
    const toggle = h('button', { class: 'link', type: 'button', 'aria-expanded': String(!!state.monthOpen), text: words() });
    toggle.addEventListener('click', () => {
      state.monthOpen = !state.monthOpen;
      body.hidden = !state.monthOpen;
      toggle.textContent = words();
      toggle.setAttribute('aria-expanded', String(state.monthOpen));
    });
    return h('div', { class: 'month-wrap' }, toggle, body);
  }

  function sessionName(d) {
    if (d.kind === 'rest' || d.kind === 'away') return d.kind;
    if (d.kind === 'race') return 'Race day';
    return { long: 'Long', quality: d.zone === 'I' ? 'Intervals' : 'Threshold', easy: 'Easy' }[d.kind] || d.session;
  }

  function shortSession(d) {
    const sized = d.distance && ['long', 'quality', 'easy'].includes(d.kind);
    return sized ? `${sessionName(d)} ${d.distance.label.replace(' km', '')}` : sessionName(d);
  }

  function changes(week) {
    const list = week.changes || [];
    if (!list.length) {
      return section('Change this week', null, h('p', { class: 'muted', text: 'Nothing to change: your recent runs did what they were for. Keep going.' }));
    }
    return section('Change this week', null,
      h('ol', { class: 'changes' }, list.map((c) => {
        const more = h('div', { class: 'change-more', hidden: true },
          h('p', { class: 'muted', text: c.because }),
          c.run_ids && c.run_ids.length ? h('div', { class: 'run-links' }, 'Runs: ', c.run_ids.slice(-6).map((id) => {
            const run = (state.board.runs || []).find((r) => r.activity_id === id);
            return h('button', { class: 'link small', type: 'button', text: run ? run.date_label : id, on: { click: () => openRun(id) } });
          })) : null);
        const item = h('li', { class: `change tier-${c.tier}` },
          h('button', { type: 'button', class: 'change-text', on: { click: () => { more.hidden = !more.hidden; item.classList.toggle('open', !more.hidden); } } }, dot(c.tier), ' ', c.text),
          more);
        return item;
      })));
  }

  function zonesBar(run, height) {
    const s = run.shares;
    if (!s) return h('div', { class: 'zonebar zonebar-empty', title: 'No heart-rate data' });
    return C.zoneBar(null, { height, parts: [
      { label: 'Easy', value: s.easy, colour: INTENSITY[0].colour },
      { label: 'Moderate', value: s.moderate, colour: INTENSITY[1].colour },
      { label: 'Hard', value: s.hard, colour: INTENSITY[2].colour },
    ] });
  }

  // One run: its verdict, and a bar as long as the run was, split by effort.
  function runRow(run, longest) {
    const width = run.distance ? (run.distance.km / longest) * 100 : 0;
    return h('button', { type: 'button', class: 'run-row', title: run.advice || run.summary || null, on: { click: () => openRun(run.activity_id) } },
      dot(run.tier),
      h('span', { class: 'run-day', text: run.date_label }),
      h('span', { class: 'run-km num', text: run.distance ? run.distance.label.replace(' km', '') : '—' }),
      h('span', { class: 'run-what', text: run.session || 'Run' }),
      h('span', { class: 'run-verdict', text: run.verdict || '' }),
      h('span', { class: 'run-zones' }, h('span', { style: `width:${width}%` }, zonesBar(run, 10))));
  }

  function recent(board) {
    const runs = (board.recent_runs || []).slice(0, 8);
    const longest = Math.max(1, ...runs.map((r) => (r.distance ? r.distance.km : 0)));
    return section('What your recent runs said',
      h('div', { class: 'card-aside' },
        h('span', { class: 'muted small', text: 'km, and how hard' }),
        h('button', { class: 'link small', type: 'button', text: 'See all →', on: { click: () => goTo('runs') } })),
      runs.length ? h('div', { class: 'run-list' }, runs.map((r) => runRow(r, longest))) : h('p', { class: 'muted', text: 'No runs yet.' }));
  }

  function stand(board) {
    const chips = board.stand || [];
    return section('Where you stand', null,
      h('div', { class: 'chips' }, chips.map((c) => h('button', {
        type: 'button',
        class: 'chip',
        on: { click: () => goTo('trends', () => { const el = document.getElementById(`chart-${c.chart}`); if (el) el.scrollIntoView({ behavior: 'smooth' }); }) },
      },
      dot(c.tier),
      h('span', { class: 'chip-label', text: c.label }),
      h('span', { class: 'chip-summary' }, c.summary, c.confidence !== 'observed' ? [' ', badge(c.confidence)] : null)))));
  }

  function renderToday(panel) {
    clear(panel);
    const board = state.board;
    if (!board) return;
    const week = board.week;
    if (week) {
      put(panel, hero(week), skyline(week));
    } else {
      put(panel, card('This week', {}, h('p', { class: 'muted', text: 'There are no runs with heart-rate streams to plan from yet. Sync, and the week appears here.' })));
    }
    put(panel,
      board.race ? road(board.race) : null,
      h('div', { class: 'two' }, week ? changes(week) : null, stand(board)),
      recent(board));
    // the entrance plays once: not again on every refresh or change of screen
    if (!state.entered && week) {
      state.entered = true;
      panel.classList.add('enter');
      panel.addEventListener('animationend', (e) => { if (e.animationName === (panel.querySelector('.track') ? 'appear' : 'rise')) panel.classList.remove('enter'); });
    }
  }

  // --- Runs ------------------------------------------------------------------

  function renderRuns(panel) {
    // the list is rebuilt on every draw, so its scroll position is carried over
    const before = panel.querySelector('.runs-scroll');
    const scrolled = before ? before.scrollTop : 0;
    clear(panel);
    const board = state.board;
    if (!board) return;
    const runs = board.runs || [];
    if (!runs.length) { put(panel, card('Runs', {}, h('p', { class: 'muted', text: 'No runs yet.' }))); return; }
    if (!state.runId || !runs.some((r) => r.activity_id === state.runId)) state.runId = runs[0].activity_id;
    const sessions = Array.from(new Set(runs.map((r) => r.session).filter(Boolean)));
    const sel = (key, values, words) => h('select', { on: { change: (e) => {
      state.runFilter[key] = e.target.value;
      panel.querySelector('.runs-scroll').scrollTop = 0; // a new list starts at its top
      drawRuns();
    } } },
      h('option', { value: '', text: words }), values.map((v) => {
        const o = h('option', { value: v, text: v });
        if (state.runFilter[key] === v) o.selected = true;
        return o;
      }));
    const shown = runs.filter((r) => (!state.runFilter.session || r.session === state.runFilter.session) && (!state.runFilter.tier || r.tier === state.runFilter.tier));
    const list = h('div', { class: 'runs-list' },
      h('div', { class: 'filters' }, sel('session', sessions, 'Every session'), sel('tier', ['good', 'warning', 'critical', 'neutral'], 'Every verdict')),
      h('div', { class: 'runs-scroll' }, shown.length
        ? shown.map((r, i) => [
          i && shown[i - 1].month_label === r.month_label ? null : h('div', { class: 'runs-month', text: r.month_label }),
          h('button', {
            type: 'button',
            class: `runs-item${r.activity_id === state.runId ? ' on' : ''}`,
            'aria-pressed': String(r.activity_id === state.runId),
            on: { click: () => { state.runId = r.activity_id; drawRuns(); } },
          },
          dot(r.tier),
          h('span', { class: 'runs-item-main' },
            h('span', {}, h('strong', { text: r.session || 'Run' }), h('span', { class: 'muted small', text: ` ${r.date_label}` })),
            h('span', { class: 'muted small', text: r.verdict || '' })),
          h('span', { class: 'runs-item-km num', text: r.distance ? r.distance.label.replace(' km', '') : '—' }))])
        : h('p', { class: 'empty', text: 'No runs match both filters.' })));
    const run = runs.find((r) => r.activity_id === state.runId);
    const full = (board.recent_runs || []).find((r) => r.activity_id === state.runId) || run;
    put(panel, h('div', { class: 'runs' }, list, runDetail(full, board)));
    const scroller = list.querySelector('.runs-scroll');
    scroller.scrollTop = scrolled;
    // a run opened from elsewhere may be far down the list
    const on = state.revealRun && scroller.querySelector('.on');
    if (on) scroller.scrollTop = on.offsetTop - scroller.offsetTop - 60;
    state.revealRun = false;
  }

  function runDetail(run, board) {
    const g = board.glossary;
    const split = (label, unit) => {
      const at = label.endsWith(unit) ? label.length - unit.length : label.length;
      return [label.slice(0, at), h('small', { text: label.slice(at) })];
    };
    const facts = h('div', { class: 'facts' },
      [['Distance', run.distance, ' km'], ['Time', run.duration, ''], ['Pace', run.pace, '/km'], ['Heart rate', run.avg_hr, ' bpm']]
        .map(([k, v, unit]) => h('div', { class: 'fact' }, h('div', { class: 'fact-value num' }, v ? split(v.label, unit) : '—'), h('div', { class: 'muted small', text: k }))));
    const when = [run.session, `${run.date_label} ${String(run.date || '').slice(0, 4)}`, run.time, run.name].filter(Boolean).join(' · ');
    const parts = [h('section', { class: 'card run-head' },
      h('div', { class: 'muted', text: when }),
      h('h1', {}, dot(run.tier), ` ${run.verdict || 'Run'}`),
      run.summary ? h('p', { class: 'lead', text: run.summary }) : null,
      facts,
      zonesBar(run, 12),
      run.shares
        ? h('div', { class: 'legend' }, INTENSITY.slice(0, 3).map((k, i) => h('span', {}, h('span', { class: 'ch-swatch', style: `background:${k.colour}` }), ` ${k.label} ${Math.round(run.shares[['easy', 'moderate', 'hard'][i]] * 100)}%`)))
        : h('p', { class: 'muted small', text: 'No heart-rate data, so there is no effort split.' }),
      run.advice ? h('p', { class: 'next-time' }, h('strong', { text: 'Next time ' }), run.advice) : null)];

    const trace = run.trace;
    if (trace && trace.t_s && trace.t_s.length) {
      const toggle = h('div', { class: 'seg' }, ['time', 'distance'].map((k) => h('button', {
        type: 'button', class: state.traceX === k ? 'on' : '', text: k === 'time' ? 'Time' : 'Distance',
        on: { click: () => { state.traceX = k; drawRuns(); } },
      })));
      parts.push(chartCard('How it unfolded', { aside: toggle, lead: 'Pace over its zones, then heart rate. Pace is smoothed; the table has the raw figures too.' },
        (el) => traceChart(el, run, board), () => traceTable(run)));
    } else if (!trace) {
      parts.push(h('p', { class: 'muted small', text: `Pace and heart-rate charts are kept for your ${(board.recent_runs || []).length} most recent runs.` }));
    }
    if (run.metrics && run.metrics.length) {
      parts.push(card('The numbers', {},
        h('div', { class: 'metrics' }, run.metrics.map((m) => h('div', { class: 'metric' }, term(g, m.term, m.name), h('strong', { text: m.label })))),
        run.detail ? h('p', { class: 'muted', text: run.detail }) : null));
    }
    const same = (board.runs || []).filter((r) => r.session === run.session && r.pace).slice(0, 20).reverse();
    if (same.length > 2) {
      parts.push(chartCard(`Against your last ${same.length} ${String(run.session).toLowerCase()} runs`, { lead: 'Pace of each run of this kind; the selected run is the larger dot.' },
        (el) => C.lineChart(el, {
          height: 170, x: 'time', invert: true, yFmt: pace,
          series: [
            { label: 'Pace', colour: 'var(--series-1)', dots: true, fmt: (v) => `${pace(v)}/km`, points: same.map((r) => ({ x: C.parseDate(r.date), y: r.pace.s_per_km })) },
            { label: 'This run', colour: 'var(--series-2)', dots: true, r: 6, fmt: (v) => `${pace(v)}/km`, points: [{ x: C.parseDate(run.date), y: run.pace ? run.pace.s_per_km : null }] },
          ],
          onPick: (vx) => { const hit = same.find((r) => C.parseDate(r.date) === vx); if (hit) openRun(hit.activity_id); },
        }),
        () => table(['Date', 'Pace', 'Verdict'], same.map((r) => [r.date_label, r.pace.label, r.verdict || '']))));
    }
    return h('div', { class: 'run-detail' }, parts);
  }

  function traceChart(el, run, board) {
    const t = run.trace;
    const xs = state.traceX === 'time' ? t.t_s.map((v) => v / 60) : t.dist_m.map((v) => (v === null ? null : v / 1000));
    const zones = (board.trends && board.trends.zones && board.trends.zones.pace) || [];
    const ramp = ['var(--ordinal-1)', 'var(--ordinal-1)', 'var(--ordinal-2)', 'var(--ordinal-2)', 'var(--ordinal-3)'];
    const vals = t.pace_smooth.filter(Number.isFinite).sort((a, b) => a - b);
    const lo = vals[Math.floor(vals.length * 0.02)];
    const hi = vals[Math.floor(vals.length * 0.98)];
    const room = Math.max(20, (hi - lo) * 0.3);
    const byTime = state.traceX === 'time';
    const points = (ys) => xs.map((x, i) => ({ x, y: ys[i] }));
    const pacing = { label: 'Pace', colour: 'var(--series-1)', width: 2.5, fmt: (v) => `${pace(v)}/km`, points: points(t.pace_smooth) };
    const heart = { label: 'Heart rate', colour: 'var(--series-2)', fmt: (v) => `${Math.round(v)} bpm`, points: points(t.hr) };
    const shared = {
      x: 'number', group: 'trace', padRight: 74, legend: false,
      xDomain: [Math.min(...xs.filter(Number.isFinite)), Math.max(...xs.filter(Number.isFinite))],
      xFmt: byTime ? (v) => `${Math.round(v)} min` : (v) => `${v.toFixed(1)} km`,
    };
    C.resetGroup('trace');
    const boxes = [h('div', { class: 'small-multiple' }), h('div', { class: 'small-multiple' })];
    put(el, boxes);
    const hasPace = vals.length > 0;
    const hasHeart = t.hr.some(Number.isFinite);
    if (hasPace) {
      C.lineChart(boxes[0], {
        ...shared, label: 'Pace', height: 230, invert: true, yFmt: pace, yDomain: [lo - room, hi + room], bandLabels: 'margin', also: [heart],
        bands: zones.map((z, i) => ({ y0: z.fast_s, y1: z.slow_s, colour: ramp[i % ramp.length], label: z.name })),
        series: [pacing],
      });
    }
    if (hasHeart) {
      put(boxes[1], h('div', { class: 'muted small', text: 'Heart rate, bpm' }), h('div'));
      C.lineChart(boxes[1].lastChild, { ...shared, label: 'Heart rate', height: 130, yFmt: (v) => String(Math.round(v)), also: hasPace ? [pacing] : [], series: [heart] });
    }
  }

  function traceTable(run) {
    const t = run.trace;
    const step = Math.max(1, Math.floor(t.t_s.length / 40));
    const rows = [];
    for (let i = 0; i < t.t_s.length; i += step) {
      rows.push([hms(t.t_s[i]), t.dist_m[i] === null ? '—' : `${(t.dist_m[i] / 1000).toFixed(2)} km`, pace(t.pace_smooth[i]), pace(t.pace_s_per_km[i]), t.hr[i] === null ? '—' : `${Math.round(t.hr[i])} bpm`]);
    }
    return table(['Time', 'Distance', 'Pace, /km', 'Raw pace', 'Heart rate'], rows);
  }

  // --- Trends ----------------------------------------------------------------

  const RANGES = [['4w', '4 wk', 28], ['12w', '12 wk', 84], ['6m', '6 mo', 183], ['1y', '1 yr', 365], ['all', 'All', null]];

  function rangeStart(board) {
    const days = (RANGES.find((r) => r[0] === state.range) || RANGES[1])[2];
    if (!days) return -Infinity;
    const end = C.parseDate(board.data_through || board.today);
    return end - days * 86400000;
  }

  function renderTrends(panel) {
    clear(panel);
    const board = state.board;
    if (!board) return;
    C.resetGroup('trends');
    const tr = board.trends || {};
    const from = rangeStart(board);
    const end = C.parseDate(board.today);
    const inRange = (rows, key) => (rows || []).filter((r) => C.parseDate(r[key || 'date']) >= from);
    const domain = [Math.max(from, Math.min(...(tr.weekly || []).map((w) => C.parseDate(w.week)))), end];
    const selector = h('div', { class: 'seg' }, RANGES.map(([k, label]) => h('button', {
      type: 'button', class: state.range === k ? 'on' : '', text: label,
      on: { click: () => { state.range = k; drawTrends(); } },
    })));
    put(panel, h('div', { class: 'toolbar-row' }, h('span', { class: 'muted', text: 'Range' }), selector, h('span', { class: 'muted small', text: 'Hover a date to see it in every chart.' })));

    const says = (key, caveat) => {
      const chip = (board.stand || []).find((c) => c.key === key);
      return chip ? answer(chip.tier, chip.summary, chip.confidence, caveat) : null;
    };

    const weekly = inRange(tr.weekly, 'week');
    const week = board.week;
    put(panel, chartCard('How much, and how hard', { id: 'chart-weekly', answer: says('easy_share'), lead: 'Weekly distance, split by the heart-rate zone it was run in. The outline is this week’s target.', foot: h('div', { class: 'legend' }, INTENSITY.slice(0, weekly.some((w) => w.unknown_km > 0) ? 4 : 3).map((k) => h('span', {}, h('span', { class: 'ch-swatch', style: `background:${k.colour}` }), ` ${k.label}`))) },
      (el) => C.stackedColumns(el, {
        group: 'trends', yFmt: (v) => `${v}`, valueFmt: (v) => `${v.toFixed(1)} km`,
        keys: INTENSITY,
        rows: weekly.map((w) => ({ x: C.parseDate(w.week), label: w.label, parts: [w.easy_km, w.moderate_km, w.hard_km, w.unknown_km] })),
        ghost: week && week.volume && week.volume.target ? { x: C.parseDate(week.volume.week_start), value: week.volume.target.km } : null,
      }),
      () => table(['Week', 'Runs', 'Distance', 'Easy', 'Moderate', 'Hard'], weekly.map((w) => [w.week_label, String(w.runs), w.label, `${w.easy_km.toFixed(1)} km`, `${w.moderate_km.toFixed(1)} km`, `${w.hard_km.toFixed(1)} km`]))));

    const fit = inRange(tr.fitness);
    put(panel, chartCard('Are you getting fitter?', { id: 'chart-fitness', answer: says('fitness'), lead: 'Your fitness score on each run — speed for the heart rate it cost, corrected for hills and heat — and its five-run average.', aside: term(board.glossary, 'perf_index', 'what is this?') },
      (el) => C.lineChart(el, {
        group: 'trends', x: 'time', xDomain: domain, yFmt: num(2), height: 220,
        series: [
          { label: 'Run', colour: 'var(--series-1)', dots: true, r: 2.5, fmt: num(3), points: fit.map((r) => ({ x: C.parseDate(r.date), y: r.value })) },
          { label: '5-run average', colour: 'var(--series-1)', width: 2.5, fmt: num(3), points: fit.map((r) => ({ x: C.parseDate(r.date), y: r.rolling })) },
        ],
        empty: 'No scored runs in this range.',
      }),
      () => table(['Date', 'Score', '5-run average'], fit.map((r) => [r.date_label, num(3)(r.value), num(3)(r.rolling)]))));

    const load = tr.load;
    if (load) {
      const rows = inRange(load.rows);
      put(panel, chartCard('Is the load ramping safely?', {
        id: 'chart-load',
        answer: says('load', load.caveat),
        lead: `This week’s training load as a multiple of your usual, then the two it is made of. The shaded band (${load.band[0]}–${load.band[1]}×) is the range usually read as safe.`,
        aside: term(board.glossary, 'acwr', 'what is this?'),
        foot: load.caveat ? h('p', { class: 'note', text: load.caveat }) : null,
      },
      (el) => {
        const points = (key) => rows.map((r) => ({ x: C.parseDate(r.date), y: r[key] }));
        const whole = (v) => String(Math.round(v));
        const ratio = [{ label: 'This week over usual', colour: 'var(--series-1)', width: 2.4, fmt: (v) => `${v.toFixed(2)}×`, points: points('ratio') }];
        const parts = [
          { label: 'This week', colour: 'var(--series-1)', width: 2, fmt: whole, points: points('acute') },
          { label: 'Usual', colour: 'var(--muted)', dashed: true, width: 1.8, fmt: whole, points: points('chronic') },
        ];
        const shared = { group: 'trends', x: 'time', xDomain: domain, empty: 'No training load in this range.' };
        const boxes = [h('div'), h('div')];
        put(el, h('div', { class: 'small-multiple' }, h('div', { class: 'muted small', text: 'Times your usual' }), boxes[0]),
          h('div', { class: 'small-multiple' }, h('div', { class: 'muted small', text: 'Load per day, averaged' }), boxes[1]));
        C.lineChart(boxes[0], { ...shared, label: 'Load ratio', height: 190, yFmt: num(1), bands: [{ y0: load.band[0], y1: load.band[1], colour: 'var(--good)' }], series: ratio, also: parts });
        C.lineChart(boxes[1], { ...shared, label: 'This week and usual load', height: 140, yFmt: whole, zero: true, series: parts, also: ratio });
      },
      () => table(['Date', 'Ratio', 'This week', 'Usual'], rows.map((r) => [r.date_label, num(2)(r.ratio), num(0)(r.acute), num(0)(r.chronic)]))));
    }

    const rec = inRange(tr.recovery);
    const reading = tr.recovery_reading;
    const lines = {
      resting_hr: { name: 'Resting heart rate', colour: 'var(--series-2)', fmt: (v) => `${v.toFixed(1)} bpm`, side: 'hi', line: 'strained above this line' },
      hrv_ms: { name: 'Heart-rate variability', colour: 'var(--series-1)', fmt: (v) => `${v.toFixed(1)} ms`, side: 'lo', line: 'strained below this line' },
      sleep_h: { name: 'Sleep', colour: 'var(--series-3)', fmt: (v) => `${v.toFixed(1)} h`, side: 'lo', line: 'too little below this line' },
    };
    const shown = Object.entries(lines).filter(([k]) => rec.some((r) => r[k] !== null));
    put(panel, chartCard('Are you recovering?', {
      id: 'chart-recovery',
      answer: reading ? answer(reading.tier, reading.title) : says('recovery'),
      lead: 'Dots are single nights; the solid line is your seven-day average. When it crosses into the shaded side, you are not recovering fully.',
      intro: reading ? h('div', { class: 'recovery' },
        h('p', { text: reading.action }),
        h('div', { class: 'signals' }, reading.signals.map((g) => h('div', { class: 'signal' },
          h('div', {}, dot(g.tier), h('strong', { text: ` ${g.label}` }), h('span', { class: 'muted small', text: ` ${g.better}` })),
          h('div', { class: 'small', text: g.text }))))) : null,
      foot: reading ? h('p', { class: 'muted small', text: reading.source }) : null,
    },
    (el) => {
      if (!shown.length) { put(el, h('p', { class: 'empty', text: 'No recovery data in this range.' })); return; }
      for (const [k, spec] of shown) {
        const box = h('div');
        put(el, h('div', { class: 'small-multiple' }, h('div', { class: 'muted small', text: spec.name }), box));
        const pts = (key) => rec.map((r) => ({ x: C.parseDate(r.date), y: r[key] }));
        const limit = pts(`${k}_${spec.side}`);
        const all = rec.flatMap((r) => [r[k], r[`${k}_${spec.side}`]]).filter(Number.isFinite);
        const edge = spec.side === 'hi' ? Math.max(...all) : Math.min(...all);
        C.lineChart(box, {
          group: 'trends', x: 'time', xDomain: domain, height: 150, yFmt: (v) => String(Math.round(v * 10) / 10),
          ribbon: { colour: 'var(--warning)', points: limit.map((p) => ({ x: p.x, lo: Number.isFinite(p.y) ? Math.min(p.y, edge) : null, hi: Number.isFinite(p.y) ? Math.max(p.y, edge) : null })) },
          series: [
            { label: 'night', colour: 'var(--muted)', dots: true, r: 1.8, fmt: spec.fmt, points: pts(k) },
            { label: '7-day average', colour: spec.colour, width: 2.4, fmt: spec.fmt, points: pts(`${k}_avg`) },
            { label: spec.line, colour: 'var(--warning)', dashed: true, width: 1.6, fmt: spec.fmt, points: limit },
          ],
        });
      }
    },
    () => table(['Date'].concat(shown.flatMap(([, spec]) => [spec.name, '7-day average', 'Line'])),
      rec.map((r) => [r.date_label].concat(shown.flatMap(([k, spec]) => [r[k], r[`${k}_avg`], r[`${k}_${spec.side}`]].map((v) => (v === null ? '—' : spec.fmt(v)))))))));

    const zones = tr.zones || {};
    const match = () => table(['Zone', 'Pace', 'Heart rate to aim for', 'Your usual heart rate at that pace'],
      (zones.pace || []).map((z) => [`${z.name} (${z.zone})`, z.label, z.hr_target.zones ? `${z.hr_target.zones}, ${z.hr_target.label}` : '—', z.usual_hr.label]));
    put(panel, chartCard('Where your runs land', { id: 'chart-zones', lead: 'Your pace zones, slow to fast, with your recent runs’ average paces as dots. On easy days go by heart rate; on fast ones, by pace.', aside: term(board.glossary, 'pace_zones', 'what are these?') },
      (el) => {
        C.paceRuler(el, { zones: zones.pace || [], dots: (zones.runs || []).map((r) => ({ s: r.pace.s_per_km, label: r.pace.label, title: `${r.date_label} · ${r.session || ''}`, colour: `var(--${r.tier === 'neutral' ? 'muted' : r.tier})` })), empty: 'No pace zones yet: they need one hard effort of 1500 m or more.' });
        if ((zones.pace || []).length) put(el, match());
        if ((zones.hr || []).length) {
          put(el, h('div', { class: 'hr-zones' }, zones.hr.map((z, i) => h('span', { class: 'hr-zone' }, h('span', { class: 'ch-swatch', style: `background:${ZONE_COLOURS[i]}` }), ` ${z.zone} ${z.label}`))));
        }
        put(el, h('p', { class: 'muted small', text: [zones.source, zones.easy_source].filter(Boolean).join(' ') }));
      },
      () => h('div', {}, match(), table(['Heart-rate zone', 'Range'], (zones.hr || []).map((z) => [z.zone, z.label])))));
  }

  // --- Progress --------------------------------------------------------------

  // Pace runs slow to fast, left to right: x is minus the band's centre pace.
  function paceChart(el, bands, then, opts) {
    const at = (key, field) => bands.map((b) => {
      const c = b.windows[key];
      return { x: -b.centre_s, y: c ? c[field] : null };
    });
    const ribbon = opts.ribbon ? {
      colour: NOW_COLOUR,
      points: bands.map((b) => {
        const c = b.windows.now;
        return { x: -b.centre_s, lo: c ? c.lo : null, hi: c ? c.hi : null };
      }),
    } : null;
    return C.lineChart(el, {
      group: 'progress', x: 'number', height: opts.height || 220,
      xTicks: bands.map((b) => -b.centre_s), xFmt: (v) => pace(-v), yFmt: opts.yFmt || String,
      ribbon,
      series: [
        { label: then.label, colour: THEN_COLOUR, dashed: true, dots: true, line: true, r: 3, width: 1.8, fmt: opts.fmt, points: at(then.key, 'value') },
        { label: 'Last 8 weeks', colour: NOW_COLOUR, dots: true, line: true, r: 3.5, width: 2.4, fmt: opts.fmt, points: at('now', 'value') },
      ],
      legend: opts.legend,
      empty: opts.empty || 'No pace was run often enough in either period.',
    });
  }

  function cellLabel(cell) { return cell ? cell.label : '—'; }

  // The two periods keep one colour each across every Progress chart, table
  // and tile: the earlier period first, then the last 8 weeks, then the change.
  const THEN_COLOUR = 'var(--series-2)';
  const NOW_COLOUR = 'var(--series-1)';

  function swatch(colour, label, hollow) {
    return h('span', { class: 'legend-item' },
      h('span', { class: hollow ? 'ch-swatch round hollow' : 'ch-swatch round', style: hollow ? `border-color: ${colour}` : `background: ${colour}` }),
      ` ${label}`);
  }

  function shortWindow(w) {
    return w.key === 'now' ? 'Now' : w.label.replace(' months ago', ' mo ago');
  }

  function changeChip(ch) {
    return ch ? h('span', { class: `delta tier-${ch.tier || 'neutral'}`, text: ch.label }) : h('span', { class: 'muted', text: '—' });
  }

  function renderProgress(panel) {
    clear(panel);
    const board = state.board;
    if (!board) return;
    const pr = board.progress;
    if (!pr) { put(panel, card('Progress', {}, h('p', { class: 'empty', text: 'No runs yet to compare.' }))); return; }
    C.resetGroup('progress');
    const wins = pr.windows;
    if (!wins.some((w) => w.key === state.compare)) state.compare = pr.default;
    const now = wins[0];
    const then = wins.find((w) => w.key === state.compare) || wins[1];
    const selector = h('div', { class: 'seg' }, wins.slice(1).map((w) => h('button', {
      type: 'button', class: w.key === then.key ? 'on' : '', text: w.label,
      on: { click: () => { state.compare = w.key; drawProgress(); } },
    })));
    put(panel, h('div', { class: 'toolbar-row' },
      h('span', { class: 'muted', text: 'Compare the last 8 weeks with' }), selector,
      h('span', { class: 'legend' }, swatch(THEN_COLOUR, `${then.label} · ${then.range_label} · ${then.runs} runs`), swatch(NOW_COLOUR, `Last 8 weeks · ${now.range_label} · ${now.runs} runs`))));

    // heart rate at each pace
    const heart = pr.heart;
    const hc = heart.changes[then.key];
    const hBands = heart.bands;
    const bpm = (v) => `${Math.round(v)} bpm`;
    const hTerm = lookupTerm(board.glossary, 'hr_at_pace');
    const stat = (value, label, cls) => h('div', { class: `stat ${cls || ''}` }, h('span', { class: 'stat-value num', text: value }), h('span', { class: 'stat-label', text: label }));
    put(panel, chartCard('Does the same pace cost less heart rate?', {
      id: 'chart-progress-heart',
      answer: heart.unavailable_reason ? answer('neutral', heart.unavailable_reason) : answer(hc.tier, hc.summary, heart.confidence, heart.caveat),
      lead: `Heart rate on steady, flat minutes at each pace${hTerm ? ` — ${hTerm.direction_phrase}` : ''}. Shading: likely range now.`,
      aside: term(board.glossary, 'hr_at_pace', 'how is this worked out?'),
      intro: hc && hc.value !== null ? h('div', { class: 'stat-row' },
        stat(hc.label, `vs ${then.name}`, `stat-${hc.tier}`),
        stat(hc.range_label, 'likely range'),
        stat(String(hc.bands), 'paces compared')) : null,
      foot: h('details', { class: 'how' },
        h('summary', { text: 'What was accounted for' }),
        heart.reference ? h('p', { class: 'small', text: heart.reference }) : null,
        heart.conditions.length ? h('ul', { class: 'conditions-list' }, heart.conditions.map((c) => h('li', { class: c.verdict === 'kept' ? 'kept' : 'muted' },
          h('strong', { text: c.name }), h('span', { text: ` — ${c.effect_label || c.text}` })))) : null,
        heart.fit_label ? h('p', { class: 'muted small', text: heart.fit_label }) : null,
        heart.caveat ? h('p', { class: 'note', text: heart.caveat }) : null),
    },
    (el) => paceChart(el, hBands, then, { ribbon: true, fmt: bpm, yFmt: (v) => String(Math.round(v)) }),
    () => table(['Pace', then.label, 'Likely range', 'Minutes', 'Last 8 weeks', 'Likely range', 'Minutes'], hBands.map((b) => {
      const a = b.windows.now;
      const t = b.windows[then.key];
      return [b.label, cellLabel(t), t ? `${bpm(t.lo)}–${bpm(t.hi)}` : '—', t ? String(t.minutes) : '—',
        cellLabel(a), a ? `${bpm(a.lo)}–${bpm(a.hi)}` : '—', a ? String(a.minutes) : '—'];
    }))));

    // form at each pace
    const form = pr.form;
    const fc = form.changes[then.key];
    const speed = (k) => (form.speed_up[k] ? form.speed_up[k].label : 'not enough range of paces to tell');
    put(panel, chartCard('How is your stride changing?', {
      id: 'chart-progress-form',
      answer: form.unavailable_reason ? answer('neutral', form.unavailable_reason) : answer(fc.tier, fc.summary),
      lead: 'The same steady minutes. At any one pace, cadence and stride length are two sides of one number: more steps means shorter ones.',
      aside: term(board.glossary, 'cadence', 'what is cadence?'),
      intro: h('div', { class: 'small' },
        h('p', {}, h('strong', { text: 'How you speed up. ' }), h('span', { text: `${then.label}: ${speed(then.key)}. Last 8 weeks: ${speed('now')}.` }))),
    },
    (el) => {
      form.metrics.forEach((m, i) => {
        const box = h('div');
        const change = m.changes[then.key];
        put(el, h('div', { class: 'small-multiple' },
          h('div', { class: 'muted small' }, term(board.glossary, m.term, m.name), change ? ` · ${change.label}` : null), box));
        paceChart(box, m.bands, then, { height: 140, legend: i === 0, fmt: (v) => `${v} ${m.unit}`, yFmt: (v) => String(Math.round(v * 10) / 10) });
      });
    },
    () => table(['Pace'].concat(form.metrics.flatMap((m) => [`${m.name} (${then.label})`, `${m.name} (last 8 wk)`])),
      (form.metrics[0] ? form.metrics[0].bands : []).map((b, i) => [b.label].concat(form.metrics.flatMap((m) => {
        const row = m.bands.find((x) => x.band_s === b.band_s) || m.bands[i];
        return row ? [cellLabel(row.windows[then.key]), cellLabel(row.windows.now)] : ['—', '—'];
      }))))));

    // best times: one row per distance, the earlier period's best joined to this one's
    const bestPoint = (c, period) => (c && c.pace ? {
      value: c.pace.s_per_km,
      label: `${c.label} · ${c.pace.label} · ${c.date_label}`,
      hollow: !c.maximal,
      note: c.note ? `${period}: ${c.note}` : null,
    } : null);
    const bestCell = (c) => (c ? h('div', {}, h('span', { class: 'num', text: c.label }), h('span', { class: 'muted small', text: ` ${c.pace ? c.pace.label : ''} · ${c.date_label}` }),
      c.note ? h('div', { class: 'muted small', text: c.note }) : null) : h('span', { class: 'muted', text: 'none run' }));
    put(panel, chartCard('Your best times, then and now', {
      id: 'progress-bests',
      aside: term(board.glossary, 'best_effort', 'how are these found?'),
      lead: 'The fastest stretch over each distance, found anywhere inside a run, as pace per km — further right is faster. A hollow dot was not all-out.',
      foot: h('div', { class: 'legend' }, swatch(THEN_COLOUR, then.label), swatch(NOW_COLOUR, 'Last 8 weeks'), swatch('var(--muted)', 'not all-out', true)),
    },
    (el) => C.dumbbell(el, {
      rows: pr.bests.rows.map((r) => ({
        label: r.label,
        from: bestPoint(r.windows[then.key], then.label),
        to: bestPoint(r.windows.now, 'Last 8 weeks'),
        change: r.changes[then.key],
      })),
      fromLabel: then.label, toLabel: 'Last 8 weeks', fromColour: THEN_COLOUR, toColour: NOW_COLOUR,
      invert: true, clock: true, xFmt: (v) => `${pace(v)}/km`,
      emptyRow: 'not run in either period', empty: 'No best efforts in either period yet.',
    }),
    () => h('div', { class: 'table-wrap' }, h('table', {},
      h('thead', {}, h('tr', {}, ['Distance', then.label, 'Last 8 weeks', 'Change'].map((c) => h('th', { text: c })))),
      h('tbody', {}, pr.bests.rows.map((r) => {
        const ch = r.changes[then.key];
        return h('tr', {}, h('td', { text: r.label }), h('td', {}, bestCell(r.windows[then.key])), h('td', {}, bestCell(r.windows.now)),
          h('td', {}, ch ? h('span', {}, changeChip(ch), h('span', { class: 'muted small', text: ch.note ? ` ${ch.note}` : '' })) : h('span', { class: 'muted', text: '—' })));
      }))))));

    // everything else: a tile per measure, all four periods in time order
    const timeline = wins.slice().reverse();
    put(panel, chartCard('The rest of your running', {
      id: 'progress-others',
      lead: 'How much you ran and how it held up. Volume is the dose, not a result, so its change carries no verdict.',
    },
    (el) => put(el, h('div', { class: 'tiles' }, pr.others.rows.map((r) => {
      const ch = r.changes[then.key];
      const box = h('div', { class: 'tile-chart' });
      const tile = h('div', { class: `tile tile-${(ch && ch.tier) || 'neutral'}` },
        h('div', { class: 'tile-head' }, term(board.glossary, r.term, r.name), changeChip(ch)),
        h('div', { class: 'tile-figures' },
          h('span', { class: 'tile-then num', text: cellLabel(r.windows[then.key]) }),
          h('span', { class: 'tile-arrow', text: '→' }),
          h('span', { class: 'tile-now num', text: cellLabel(r.windows.now) })),
        box);
      requestAnimationFrame(() => C.miniColumns(box, {
        bars: timeline.map((w) => {
          const cell = r.windows[w.key];
          const role = w.key === 'now' ? NOW_COLOUR : w.key === then.key ? THEN_COLOUR : 'var(--muted)';
          return { label: shortWindow(w), value: cell ? cell.value : null, valueLabel: cellLabel(cell), colour: role, faded: role === 'var(--muted)', title: `${r.name} · ${w.label}` };
        }),
        empty: 'Not measured in these periods.',
      }));
      return tile;
    }))),
    () => table(['', then.label, 'Last 8 weeks', 'Change'], pr.others.rows.map((r) => {
      const ch = r.changes[then.key];
      return [term(board.glossary, r.term, r.name), cellLabel(r.windows[then.key]), cellLabel(r.windows.now), changeChip(ch)];
    }))));
  }

  // --- Race ------------------------------------------------------------------

  function editRace(params) {
    return state.actions && state.actions.editRace
      ? h('button', { class: 'link', type: 'button', title: 'Edit the race', text: '✎ edit', on: { click: () => state.actions.editRace(params) } })
      : null;
  }

  // The race's name and date when there is no projection to lead with.
  function raceHeader(race, params) {
    const p = params || (race && race.inputs) || {};
    const bits = [p.distance, p.race_date ? C.fmtDateLong(C.parseDate(p.race_date)) : null];
    return h('div', { class: 'race-inputs' }, h('span', { text: bits.filter(Boolean).join(' · ') }), editRace(p));
  }

  // The prediction, never without its range: the range as a bar, the goal on it.
  function raceHero(race, params) {
    const pr = race.prediction;
    const goal = race.goal;
    const lo = pr.lo.s;
    const hi = pr.hi.s;
    const pad = (hi - lo) * 0.25 || 60;
    const min = Math.min(lo - pad, goal ? goal.time.s - pad : Infinity);
    const max = Math.max(hi + pad, goal ? goal.time.s + pad : -Infinity);
    const pos = (v) => `${((v - min) / (max - min)) * 100}%`;
    const back = (v) => `${((max - v) / (max - min)) * 100}%`;
    return h('section', { class: 'hero' },
      h('div', { class: 'hero-main' },
        h('p', { class: 'hero-stance' }, h('strong', { text: race.race.title }), ` ${race.race.date_label} `, editRace(params || race.inputs || {})),
        h('div', { class: 'hero-label', text: 'Predicted time' }),
        h('div', { class: 'hero-time num', text: pr.time.label }),
        h('div', { class: 'hero-pace num', text: pr.pace.label }),
        h('div', { class: 'hero-badges' },
          badge(pr.tier && `models: ${pr.tier}`, 'How far the five models agree, and how many could be used'),
          badge(pr.trajectory_tier && `fitness: ${pr.trajectory_tier}`, race.trajectory ? `How the fitness trajectory was projected: ${race.trajectory.words}` : ''))),
      h('div', { class: 'race-side' },
        h('div', { class: `range-bar${goal ? ' with-goal' : ''}` },
          h('span', { class: 'range-fill', style: `left:${pos(lo)};right:${back(hi)}` }),
          goal ? h('span', { class: 'range-goal', style: `left:${pos(goal.time.s)}` }, h('span', { text: `goal ${goal.time.label}` })) : null,
          h('span', { class: 'range-mid', style: `left:${pos(pr.time.s)}` })),
        h('div', { class: 'range-ends num' },
          h('span', { style: `left:${pos(lo)}`, text: pr.lo.label }),
          h('span', { style: `right:${back(hi)}`, text: pr.hi.label })),
        h('p', { class: 'hero-aim', text: `${pr.interval_pct}% of outcomes should fall in this range.` }),
        goal ? h('div', { class: 'race-goal' },
          h('div', { class: 'big' }, dot(goal.tier), ` ${goal.words}`),
          h('p', {}, `Goal ${goal.time.label}: `, term(race.glossary, 'goal_probability', `${goal.probability_label} chance`), `. This block delivers about ${goal.achievable.label}.`)) : null,
        pr.caveat ? h('p', { class: 'hero-aim', text: pr.caveat }) : null));
  }

  function renderRace(panel) {
    clear(panel);
    const race = state.race;
    if (!race && !state.params) {
      put(panel, card('Your race', {},
        h('p', { class: 'muted', text: 'Name a race and the app projects it from your own runs, builds the block to it, and re-projects it after every sync.' }),
        state.actions && state.actions.editRace ? h('button', { class: 'primary', type: 'button', text: 'Set up a race', on: { click: () => state.actions.editRace({}) } }) : null));
      return;
    }
    if (!race || !race.prediction) put(panel, raceHeader(race, state.params));
    if (!race) { put(panel, card('Your race', {}, h('p', { class: 'muted', text: 'Projecting…' }))); return; }
    if (!race.prediction) {
      put(panel, card('Your race', {}, h('p', { class: 'muted', text: 'No projection was made, and none was guessed.' }), h('p', { text: race.refusal || 'There is not enough training history to project this race.' })));
      caveatCard(panel, race.caveats);
      return;
    }
    const pr = race.prediction;
    const goal = race.goal;
    put(panel, raceHero(race, state.params));

    const weeks = race.weeks || [];
    if (state.raceWeek === null || state.raceWeek >= weeks.length) state.raceWeek = 0;
    const side = h('div', { class: 'week-panel' });
    const showWeek = (i) => {
      state.raceWeek = i;
      const w = weeks[i];
      put(clear(side), 
        h('div', { class: 'muted small', text: `${w.dates_label} · ${w.phase_label}${w.inactive ? ' · away' : ''}` }),
        h('div', { class: 'week-time num', text: w.mid ? w.mid.label : '—' }),
        h('p', { class: 'muted small', text: w.lo && w.hi ? `${w.lo.label} to ${w.hi.label}` : '' }),
        h('p', { text: `${w.volume ? w.volume.label : '—'}: ${w.easy ? w.easy.label : '—'} easy, ${w.quality ? w.quality.label : '—'} quality` }),
        w.note ? h('p', { class: 'note', text: w.note }) : null,
        h('ul', { class: 'sessions' }, (w.sessions || []).map((s) => h('li', {}, h('strong', { text: `${s.count > 1 ? `${s.count} × ` : ''}${s.name}` }), h('div', { text: s.detail })))));
    };
    const fanPts = weeks.map((w) => ({ x: C.parseDate(w.week_start), mid: w.mid ? w.mid.s : null, lo: w.lo ? w.lo.s : null, hi: w.hi ? w.hi.s : null }));
    const fan = h('div', { class: 'chart' });
    put(panel, card('The road to race day', { lead: null, aside: term(race.glossary, 'projection_band', 'about the band') },
      h('p', { class: 'lead', text: 'Projected race time week by week, with its range. Drag across the chart to see any week’s plan.' }),
      h('div', { class: 'fan' }, fan, side)));
    requestAnimationFrame(() => {
      C.lineChart(fan, {
        x: 'time', invert: true, yFmt: hms, clock: true, height: 270,
        ribbon: { points: fanPts, colour: 'var(--series-1)', label: 'range', fmt: (r) => `${hms(r.lo)}–${hms(r.hi)}` },
        series: [{ label: 'Projected', colour: 'var(--series-1)', width: 2.4, fmt: hms, points: fanPts.map((p) => ({ x: p.x, y: p.mid })) }]
          .concat(goal ? [{ label: 'Goal', colour: 'var(--series-2)', dashed: true, width: 1.4, fmt: hms, points: fanPts.map((p) => ({ x: p.x, y: goal.time.s })) }] : []),
        drag: { x: fanPts[state.raceWeek] ? fanPts[state.raceWeek].x : fanPts[0].x, onMove: (vx) => { const i = fanPts.findIndex((p) => p.x === vx); if (i >= 0) showWeek(i); } },
      });
    });
    showWeek(state.raceWeek);

    const tl = h('div', { class: 'chart' });
    put(panel, card('The block', {
      aside: h('div', { class: 'legend' }, Object.entries(PHASE_COLOURS).map(([k, c]) => h('span', {}, h('span', { class: 'ch-swatch', style: `background:${c}` }), ` ${k[0].toUpperCase()}${k.slice(1)}`)), h('span', {}, h('span', { class: 'ch-swatch hatch' }), ' Away')),
    },
    h('p', { class: 'lead', text: state.actions && state.actions.addAway ? 'Click a week to see it. Drag across days you will not run to plan a break.' : 'Each week of the block, coloured by phase.' }),
    tl,
    awayList()));
    requestAnimationFrame(() => C.timeline(tl, {
      phases: PHASE_COLOURS,
      selected: state.raceWeek,
      weeks: weeks.map((w) => ({ start: C.parseDate(w.week_start), phase: w.phase, inactive: w.inactive, label: w.volume ? w.volume.label.replace(' km', '') : '', title: `${w.dates_label} · ${w.phase_label}`, tip: [['volume', w.volume ? w.volume.label : '—', null], ['projected', w.mid ? w.mid.label : '—', null]] })),
      onSelect: (i) => { showWeek(i); drawRace(); },
      onRange: state.actions && state.actions.addAway ? (a, b) => state.actions.addAway(new Date(a).toISOString().slice(0, 10), new Date(b).toISOString().slice(0, 10)) : null,
    }));

    const wf = race.waterfall || [];
    const wfBox = h('div', { class: 'chart' });
    put(panel, card('Why this is not the calculator time', { aside: term(race.glossary, 'endurance_index', 'about this') },
      wfBox,
      h('div', { class: 'steps-why' }, wf.filter((s) => s.sentence).map((s) => h('div', { class: 'step-why' },
        h('strong', { text: s.label }), h('span', { class: 'num', text: s.delta_label || (s.value ? s.value.label : '') }), h('span', { text: s.sentence })))),
      h('p', { class: 'note', text: race.waterfall_disclaimer || '' })));
    requestAnimationFrame(() => C.waterfall(wfBox, {
      yFmt: hms, clock: true, height: 260,
      steps: wf.map((s) => (s.value ? { label: s.label, total: s.value.s, valueLabel: s.value.label, sentence: s.sentence } : { label: s.label, delta: s.delta_s, valueLabel: s.delta_label, sentence: s.sentence })),
    }));

    const members = race.members || [];
    const mBox = h('div', { class: 'chart' });
    put(panel, chartCard('The models behind it', { lead: 'Each model’s prediction with its own error. Two re-price one estimate, so they count as one vote; a model reaching far from its evidence is trusted less.' },
      (el) => C.dotWhisker(put(el, mBox) && mBox, {
        xFmt: hms, clock: true,
        reference: { value: pr.time.s, label: 'combined' },
        rows: members.map((m) => ({ label: m.name, value: m.time ? m.time.s : null, lo: m.time && m.sigma ? m.time.s - m.sigma.s : null, hi: m.time && m.sigma ? m.time.s + m.sigma.s : null, valueLabel: m.time ? `${m.time.label} ± ${m.sigma ? m.sigma.label : '—'}` : '', note: m.time ? m.reach : m.unavailable_reason, muted: !m.time })),
      }),
      () => table(['Model', 'Predicts', 'Its own error', 'Reach', 'Source'], members.map((m) => [m.name, m.time ? m.time.label : m.unavailable_reason, m.sigma ? `±${m.sigma.label}` : '—', m.time ? m.reach : '—', m.source])),
    ));
    if (goal && (goal.gaps.length || goal.suggestions.length)) {
      put(panel, card('What would change it', {},
        goal.gaps.length ? h('ul', {}, goal.gaps.map((g) => h('li', { text: g }))) : null,
        goal.suggestions.length ? h('ul', { class: 'suggestions' }, goal.suggestions.map((s) => h('li', { text: s }))) : null));
    }
    caveatCard(panel, race.caveats);
  }

  function awayList() {
    const windows = (state.race && state.race.break_inputs) || [];
    if (!windows.length) return null;
    return h('div', { class: 'away-list' }, 'Breaks: ', windows.map((w) => h('span', { class: 'pill' },
      `${C.fmtDateLong(C.parseDate(w.start))}${w.end && w.end !== w.start ? ` – ${C.fmtDateLong(C.parseDate(w.end))}` : ''}`,
      state.actions && state.actions.removeAway ? h('button', { class: 'link small', type: 'button', title: 'Remove', text: '×', on: { click: () => state.actions.removeAway(w) } }) : null)));
  }

  function caveatCard(panel, caveats) {
    if (!caveats || !caveats.length) return;
    const d = h('details', { class: 'card folded' }, h('summary', { text: `Caveats (${caveats.length})` }), h('ul', {}, caveats.map((c) => h('li', { text: c }))));
    put(panel, d);
  }

  // --- Details ---------------------------------------------------------------

  function fold(title, hint, ...body) {
    return h('details', { class: 'card folded', data: { search: title.toLowerCase() } },
      h('summary', {}, h('span', { text: title }), hint ? h('span', { class: 'muted small', text: hint }) : null), ...body);
  }

  function renderDetails(panel) {
    clear(panel);
    const board = state.board;
    if (!board) return;
    const d = board.details || {};
    const g = { ...(state.race && state.race.glossary), ...board.glossary };
    const search = h('input', { type: 'search', placeholder: 'Search the details', value: state.detailsQuery, class: 'search' });
    const sections = [];
    const week = board.week;
    if (week) {
      sections.push(fold('Why this week', week.headline,
        h('ul', {}, (week.reasons || []).map((r) => h('li', { text: r }))),
        h('p', { text: week.volume_line }), h('p', { text: week.intensity_line })));
    }
    sections.push(fold('Every finding', `${(d.insights || []).length}`,
      (d.insights || []).map((i) => h('div', { class: `finding tier-${i.tier}` },
        h('div', { class: 'finding-head' }, dot(i.tier), h('strong', { text: i.title }), badge(i.confidence !== 'observed' ? i.confidence : null)),
        h('p', { text: i.detail }), i.action ? h('p', { class: 'advice', text: i.action }) : null))));
    const comps = d.comparisons || [];
    sections.push(fold('How you compare', comps.length ? `${comps.length} published distributions` : 'add age and sex in Settings',
      comps.length ? comps.map((c) => {
        const box = h('div', { class: 'chart' });
        requestAnimationFrame(() => C.percentileStrip(box, { percentiles: c.percentiles, value: c.value, valueLabel: c.value_label, better: c.better }));
        return h('div', { class: 'comparison' },
          h('div', { class: 'finding-head' }, term(g, c.metric, c.label), h('strong', { text: ` ${c.value_label} · ${c.percentile_label} percentile` }), h('span', { class: 'muted small', text: ` (${c.direction_phrase})` })),
          box, h('p', { text: c.verdict }), h('p', { class: 'muted small', text: `${c.cohort}. ${c.caveat}${c.extrapolated ? ' The placement is an extrapolation beyond the published range.' : ''}` }),
          h('p', { class: 'muted small', text: c.source }));
      }) : h('p', { class: 'muted', text: 'No comparison is possible without your sex (and, for most, your age). Add them under Settings.' })));
    const f = d.factors;
    sections.push(fold('What tracks your performance', f ? 'exploratory' : 'needs 20 scored runs',
      f ? [badge(f.tier), h('p', { class: 'note', text: f.caveat }), h('p', { class: 'muted', text: `Cross-validated R² ${f.cv_r2_mean} ± ${f.cv_r2_std}.` }),
        table(['Feature', 'Importance', 'Direction'], f.rows.map((r) => [r.feature, String(r.importance), r.coef > 0 ? 'higher is better' : r.coef < 0 ? 'lower is better' : '—']))]
        : h('p', { class: 'muted', text: 'Not enough scored runs to attribute anything yet.' })));
    const rt = d.runner_type || {};
    sections.push(fold('Runner type', rt.confidence || '',
      h('p', {}, term(g, 'critical_speed', 'Critical speed'), `: ${rt.cs_pace ? rt.cs_pace.label : '—'}`, ' · ', term(g, 'd_prime', 'D′'), `: ${rt.d_prime_m === null || rt.d_prime_m === undefined ? '—' : `${rt.d_prime_m} m`}`),
      h('p', { text: rt.text || 'Not fitted.' }), badge(rt.confidence)));
    const form = d.form;
    if (form) {
      const box = h('div', { class: 'chart' });
      requestAnimationFrame(() => C.lineChart(box, { x: 'time', height: 200, yFmt: (v) => String(Math.round(v)), series: [
        { label: 'Fitness', colour: 'var(--series-1)', fmt: (v) => String(Math.round(v)), points: form.rows.map((r) => ({ x: C.parseDate(r.date), y: r.fitness })) },
        { label: 'Fatigue', colour: 'var(--series-2)', fmt: (v) => String(Math.round(v)), points: form.rows.map((r) => ({ x: C.parseDate(r.date), y: r.fatigue })) },
        { label: 'Form', colour: 'var(--series-3)', fmt: (v) => String(Math.round(v)), points: form.rows.map((r) => ({ x: C.parseDate(r.date), y: r.form })) },
      ] }));
      const last = form.rows.slice(-12);
      sections.push(fold('Fitness and fatigue', form.tier, badge(form.tier, form.caveat), h('p', { class: 'note', text: form.caveat }), box,
        table(['Date', 'Fitness', 'Fatigue', 'Form'], last.map((r) => [r.date_label, num(0)(r.fitness), num(0)(r.fatigue), num(0)(r.form)]))));
    }
    const best = d.best_efforts || [];
    sections.push(fold('Best efforts', `${best.length}`, best.length ? table(['Distance', 'Time', 'Pace', 'Date'], best.map((b) => [b.distance.label, b.duration ? b.duration.label : '—', b.pace ? b.pace.label : '—', b.date_label])) : h('p', { class: 'muted', text: 'None yet.' })));
    const a = d.athlete || {};
    sections.push(fold('Your profile', '', h('div', { class: 'metrics' },
      h('div', { class: 'metric' }, term(g, 'hr_max', 'Max heart rate'), h('strong', { text: a.hr_max ? `${a.hr_max} bpm` : '—' })),
      h('div', { class: 'metric' }, term(g, 'hr_rest', 'Resting heart rate'), h('strong', { text: a.hr_rest ? `${a.hr_rest} bpm` : '—' })),
      a.hr_threshold ? h('div', { class: 'metric' }, h('span', { text: 'Threshold heart rate' }), h('strong', { text: `${a.hr_threshold} bpm` })) : null,
      h('div', { class: 'metric' }, term(g, 'vdot', 'VDOT, best ever'), h('strong', { text: a.vdot ? String(a.vdot) : '—' })),
      h('div', { class: 'metric' }, term(g, 'pace_zones', 'VDOT behind your paces'), h('strong', { text: a.training_vdot ? String(a.training_vdot) : '—' })))));
    const terms = Object.entries(g).sort((x, y) => x[1].name.localeCompare(y[1].name));
    sections.push(fold('What the terms mean', `${terms.length} terms`, terms.map(([key, t]) => h('div', { class: 'gloss', data: { search: `${t.name} ${t.definition}`.toLowerCase() } },
      h('h3', {}, t.name, t.unit ? h('span', { class: 'muted small', text: ` (${t.unit})` }) : null, h('span', { class: 'muted small', text: ` — ${t.direction_phrase}` })),
      h('p', { text: t.definition }),
      t.improve ? h('p', {}, h('strong', { text: `${t.improve_label}: ` }), t.improve) : null,
      t.reference ? h('p', { class: 'muted small', text: `Reference: ${t.reference}` }) : null,
      h('p', { class: 'muted small', text: [t.source, t.improve_source].filter(Boolean).join(' ') }),
      h('span', { hidden: true, text: key })))));
    sections.push(fold('Caveats', `${(board.caveats || []).length}`, h('ul', {}, (board.caveats || []).map((c) => h('li', { text: c })))));
    const apply = () => {
      const q = state.detailsQuery.trim().toLowerCase();
      for (const s of sections) {
        const hit = !q || s.textContent.toLowerCase().includes(q);
        s.hidden = !hit;
        if (q && hit) s.open = true;
      }
    };
    search.addEventListener('input', () => { state.detailsQuery = search.value; apply(); });
    put(panel, h('div', { class: 'toolbar-row' }, search), ...sections);
    apply();
  }

  // --- drawing ---------------------------------------------------------------

  function drawRuns() { if (state.panels.runs && state.tab === 'runs') renderRuns(state.panels.runs); }
  function drawTrends() { if (state.panels.trends && state.tab === 'trends') renderTrends(state.panels.trends); }
  function drawProgress() { if (state.panels.progress && state.tab === 'progress') renderProgress(state.panels.progress); }
  function drawRace() { if (state.panels.race && state.tab === 'race') renderRace(state.panels.race); }

  /**
   * Draw every screen.
   *
   * @param {object} opts {board, race, params, panels: {today, runs, trends,
   *   progress, race, details}, actions, refreshing}
   */
  function render(opts) {
    installTips();
    if ('board' in opts) state.board = opts.board;
    if ('race' in opts) state.race = opts.race;
    if ('params' in opts) state.params = opts.params;
    if (opts.actions !== undefined) state.actions = opts.actions;
    if (opts.panels) state.panels = opts.panels;
    const p = state.panels;
    if (p.today) renderToday(p.today);
    if (p.details) renderDetails(p.details);
    drawRuns();
    drawTrends();
    drawProgress();
    drawRace();
  }

  let resizeTimer = null;
  window.addEventListener('resize', () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => { drawRuns(); drawTrends(); drawProgress(); drawRace(); }, 150);
  });

  /** Entry point for an exported file: the payloads are inlined beside us. */
  function mountExport() {
    const read = (id) => {
      const el = document.getElementById(id);
      try { return el ? JSON.parse(el.textContent) : null; } catch (err) { return null; }
    };
    const board = read('payload');
    const race = read('race-payload');
    const app = document.getElementById('app');
    const tabs = [['today', 'Today'], ['runs', 'Runs'], ['trends', 'Trends'], ['progress', 'Progress'], ['race', 'Race'], ['details', 'Details']];
    const nav = h('nav', { class: 'sidebar' },
      h('div', { class: 'brand', text: 'not a runner' }),
      tabs.map(([k, label]) => h('button', { type: 'button', class: 'nav', data: { tab: k }, text: label, on: { click: () => showTab(k) } })),
      h('p', { class: 'muted small sidebar-foot', text: `Snapshot of ${board ? board.generated_at.replace('T', ' ') : ''}. Data through ${board ? board.data_through : ''}.` }));
    state.day = board ? new Date(board.generated_at) : null; // a snapshot keeps its own date
    const panels = {};
    const main = h('main', { class: 'content' });
    for (const [k] of tabs) { panels[k] = h('div', { class: 'panel', id: `panel-${k}` }); put(main, panels[k]); }
    app.className = 'shell';
    put(app, nav, h('div', { class: 'main' }, h('header', { class: 'toolbar' }, h('h1', { class: 'toolbar-title', id: 'toolbar-title' })), main));
    render({ board, race, params: race ? race.inputs : null, panels, actions: null });
    showTab('today');
  }

  root.NAR = { render, showTab, mountExport, openRun, state };
})(window);
