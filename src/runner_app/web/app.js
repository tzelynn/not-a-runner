/* The app's side of the page: requests, jobs, settings and the controls.
 *
 * Everything that talks to the server lives here, and only here; render.js
 * draws. That split is what lets an export inline render.js and never this
 * file — this is the one file that holds the session token.
 */
'use strict';

const TOKEN = '__SESSION_TOKEN__';
const $ = (id) => document.getElementById(id);
const WEEKDAYS = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

const app = {
  status: null,
  params: null,
  jobId: null,
  seen: 0,
  polling: null,
  lastState: null,
  breakDraft: [],
};

// --- plumbing ----------------------------------------------------------------

async function api(path, method, body) {
  const opts = { method: method || 'GET', headers: {} };
  if (method && method !== 'GET') {
    opts.headers['X-Session-Token'] = TOKEN;
    if (body !== undefined) {
      opts.headers['Content-Type'] = 'application/json';
      opts.body = JSON.stringify(body);
    }
  }
  const res = await fetch(path, opts);
  let payload = null;
  try { payload = await res.json(); } catch (err) { payload = null; }
  if (!res.ok) throw new Error((payload && payload.error) || `Request failed (${res.status})`);
  return payload;
}

let toastTimer = null;
function toast(message, bad) {
  const el = $('toast');
  el.textContent = message;
  el.classList.toggle('bad', !!bad);
  el.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { el.hidden = true; }, bad ? 9000 : 4000);
}

const panels = {
  today: $('panel-today'),
  runs: $('panel-runs'),
  trends: $('panel-trends'),
  progress: $('panel-progress'),
  race: $('panel-race'),
  details: $('panel-details'),
};

function showTab(tab) {
  NAR.showTab(tab);
  $('panel-settings').hidden = tab !== 'settings';
  $('onboarding').hidden = !(tab === 'today' && app.status && !app.status.data.activities.exists);
  window.scrollTo(0, 0);
}

$('nav').addEventListener('click', (event) => {
  const button = event.target.closest('[data-tab]');
  if (button) showTab(button.dataset.tab);
});

// --- the dashboards ----------------------------------------------------------

const actions = {
  showTab,
  editWeek: openWeek,
  resetWeek,
  editRunDays: openDays,
  editRace: openRace,
  editBreaks: openBreaks,
  addAway: (start, end) => postBreaks([...app.status.breaks, { start, end, retained: 0 }], 'Break added.'),
  removeAway: (gone) => postBreaks(app.status.breaks.filter((w) => w.start !== gone.start || w.end !== gone.end), 'Break removed.'),
};

async function loadDashboards() {
  let board = null;
  let race = null;
  try {
    [board, race] = await Promise.all([api('/api/dashboard'), api('/api/race/dashboard')]);
  } catch (err) {
    toast(err.message, true);
    return;
  }
  app.params = race.params;
  $('content').classList.toggle('refreshing', !!(board.refreshing && board.payload));
  if (board.payload) {
    $('sidebar-foot').textContent = `Data through ${board.payload.data_through || '—'}`;
  }
  NAR.render({ board: board.payload, race: race.payload, params: race.params, panels, actions });
  if (!board.payload && board.has_data) {
    panels.today.textContent = '';
    const p = document.createElement('p');
    p.className = 'empty';
    p.textContent = 'Reading your runs…';
    panels.today.appendChild(p);
  }
  if (board.refreshing || race.refreshing) startPolling();
}

// --- status and settings -----------------------------------------------------

async function refreshStatus() {
  const status = await api('/api/status');
  app.status = status;
  renderSettings(status);
  const hasData = status.data.activities.exists;
  $('onboarding').hidden = !(hasData === false && !$('panel-today').hidden);
  if (status.job) showJob(status.job, status.job.id !== app.jobId);
  return status;
}

function renderSettings(status) {
  const s = status.settings;
  $('set-age').value = s.age === null ? '' : s.age;
  $('set-sex').value = s.sex;
  $('set-threshold-hr').value = s.threshold_hr === null ? '' : s.threshold_hr;
  $('set-data-dir').value = s.data_dir;
  $('settings-days').textContent = s.run_days
    ? `You run on ${s.run_days.join(', ')}${s.long_run_day ? `, long run on ${s.long_run_day}` : ''}.`
    : 'Your weeks are placed on the days you usually run, read from your history.';
  const own = status.week_days;
  $('settings-week-days').hidden = !own;
  $('settings-week-days').textContent = own ? `This week only: ${own.run_days.join(', ')}.` : '';
  const cred = status.credentials;
  const note = {
    keychain: `Signed in as ${cred.email}; the password is in your macOS keychain.`,
    environment: 'Using GARMIN_EMAIL from the environment. Saving it here moves the password into the keychain.',
    none: 'No Garmin account yet. Add it to sync.',
  }[cred.source] || '';
  $('credential-state').textContent = note + (cred.keychain ? '' : ' No keychain is available on this machine.');
  if (cred.email) $('cred-email').value = cred.email;
  const d = status.data;
  $('data-summary').textContent = d.activities.exists
    ? `${d.activities.rows.toLocaleString()} runs and ${d.wellness.rows.toLocaleString()} days of wellness in ${d.data_dir}, newest ${String(d.activities.latest || '').slice(0, 10)}.`
    : `Nothing exported yet. Data will go to ${d.data_dir}.`;
  $('sync-status').textContent = d.activities.latest ? `Latest run ${String(d.activities.latest).slice(0, 10)}` : '';
}

$('btn-settings-save').addEventListener('click', async () => {
  try {
    await api('/api/settings', 'POST', {
      age: $('set-age').value,
      sex: $('set-sex').value,
      threshold_hr: $('set-threshold-hr').value,
      data_dir: $('set-data-dir').value,
    });
    toast('Saved. The dashboard rebuilds with it.');
    await refreshStatus();
    await loadDashboards();
  } catch (err) { toast(err.message, true); }
});

$('btn-cred-save').addEventListener('click', async () => {
  try {
    await api('/api/credentials', 'POST', { email: $('cred-email').value, password: $('cred-password').value });
    $('cred-password').value = '';
    toast('Saved to your keychain.');
    await refreshStatus();
  } catch (err) { toast(err.message, true); }
});

$('btn-cred-forget').addEventListener('click', async () => {
  try {
    await api('/api/credentials', 'DELETE');
    toast('Forgotten.');
    await refreshStatus();
  } catch (err) { toast(err.message, true); }
});

$('btn-onboard').addEventListener('click', async () => {
  try {
    if ($('onb-email').value || $('onb-password').value) {
      await api('/api/credentials', 'POST', { email: $('onb-email').value, password: $('onb-password').value });
      $('onb-password').value = '';
    }
    await api('/api/settings', 'POST', { age: $('onb-age').value, sex: $('onb-sex').value, data_dir: app.status.settings.data_dir });
    await refreshStatus();
    await sync();
  } catch (err) { toast(err.message, true); }
});

$('btn-export').addEventListener('click', exportHtml);

async function exportHtml() {
  try {
    const out = await api('/api/export', 'POST', {});
    toast(`Saved ${out.name} to your Downloads folder.`);
  } catch (err) { toast(err.message, true); }
}

$('btn-erase').addEventListener('click', async () => {
  // eslint-disable-next-line no-alert
  if (!window.confirm('Erase every run, dashboard and setting this app holds on this Mac?')) return;
  try {
    const out = await api('/api/erase', 'POST', { forget_credentials: $('erase-forget').checked });
    toast(out.failed.length ? `Some things could not be removed: ${out.failed.join('; ')}` : 'Erased.', out.failed.length > 0);
    await refreshStatus();
    await loadDashboards();
  } catch (err) { toast(err.message, true); }
});

// --- run days ----------------------------------------------------------------
//
// Two sheets on purpose. The one on Today changes this week and nothing else;
// the usual days, which every other week follows, are changed from Settings or
// from the weeks ahead.

const RUNNING = ['long', 'quality', 'easy'];

function runningDays(schedule) {
  return (schedule || []).filter((d) => RUNNING.includes(d.kind)).map((d) => d.weekday);
}

// `days` is [{ day, date, checked, locked, tag }]; a locked day cannot be moved.
function fillDays(gridId, longId, days, longDay) {
  const grid = $(gridId);
  grid.textContent = '';
  for (const d of days) {
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.value = d.day;
    box.checked = d.checked;
    box.disabled = !!d.locked;
    box.addEventListener('change', () => fillLongDay(gridId, longId));
    const label = document.createElement('label');
    label.classList.toggle('locked', !!d.locked);
    label.append(box, document.createTextNode(d.day));
    for (const words of [d.date, d.tag]) {
      if (!words) continue;
      const small = document.createElement('span');
      small.className = 'muted';
      small.textContent = words;
      label.appendChild(small);
    }
    grid.appendChild(label);
  }
  fillLongDay(gridId, longId, longDay || '');
}

function pickedDays(gridId) {
  return Array.from($(gridId).querySelectorAll('input:checked')).map((b) => b.value);
}

function fillLongDay(gridId, longId, preferred) {
  const select = $(longId);
  const keep = preferred === undefined ? select.value : preferred;
  select.textContent = '';
  for (const [value, words] of [['', 'wherever it fits best'], ...pickedDays(gridId).map((d) => [d, d])]) {
    const o = document.createElement('option');
    o.value = value;
    o.textContent = words;
    o.selected = value === keep;
    select.appendChild(o);
  }
}

function openSheet(id) {
  app.sheetOpener = document.activeElement;
  $(id).hidden = false;
  const first = $(id).querySelector('input:not(:disabled), button');
  if (first) first.focus();
}

function closeSheet(id) {
  $(id).hidden = true;
  if (app.sheetOpener && app.sheetOpener.isConnected) app.sheetOpener.focus();
}

function usualDays() {
  const s = app.status.settings;
  return s.run_days ? s.run_days.join(', ') : 'the days you usually run';
}

function openWeek() {
  // a dashboard still being rebuilt may be showing last week
  if ($('content').classList.contains('refreshing')) { toast('Still updating your week. Try again in a moment.'); return; }
  const week = NAR.state.board.week;
  const tag = (d) => {
    if (d.done) return 'ran';
    if (d.kind === 'race' || d.kind === 'away') return d.kind;
    return d.past ? 'passed' : '';
  };
  // What has happened stays put. A missed day is let go, so its session can
  // move to one of the days that are left.
  fillDays('week-grid', 'week-long', week.schedule.map((d) => ({
    day: d.weekday,
    date: String(Number(d.date.slice(8))),
    checked: !!d.done || (!d.past && RUNNING.includes(d.kind)),
    locked: !!tag(d),
    tag: tag(d),
  })), week.run_days.long_day);
  $('week-lead').textContent = `Only this week changes. From Monday it is back to ${usualDays()}.`;
  $('btn-week-reset').hidden = !app.status.week_days;
  openSheet('week-sheet');
}

function openDays() {
  const s = app.status.settings;
  const week = (NAR.state.board && NAR.state.board.week) || null;
  const own = app.status.week_days;
  // with days of its own, this week says nothing about the usual ones
  const next = week && week.month.weeks[0] ? week.month.weeks[0].schedule : [];
  const shown = (own ? next : week && week.schedule) || [];
  const chosen = s.run_days || runningDays(shown);
  const long = shown.find((d) => d.kind === 'long');
  fillDays('days-grid', 'days-long', WEEKDAYS.map((day) => ({ day, checked: chosen.includes(day) })),
    s.run_days ? s.long_run_day : long && long.weekday);
  $('days-lead').textContent = own
    ? `Every week from the next one is planned on these days. This week keeps the days you picked for it: ${own.run_days.join(', ')}.`
    : 'Every week, this one included, is planned on these days, with the hard ones kept apart.';
  openSheet('days-sheet');
}

async function changeDays(sheet, message, ...request) {
  try {
    await api(...request);
    if (!$(sheet).hidden) closeSheet(sheet);
    toast(message);
    await refreshStatus();
    await loadDashboards();
  } catch (err) { toast(err.message, true); }
}

function resetWeek() {
  changeDays('week-sheet', 'This week is back on your usual days.', '/api/week-days', 'DELETE');
}

function saveUsual(runDays, longDay) {
  changeDays('days-sheet', 'Your usual days are saved.', '/api/settings', 'POST', { run_days: runDays, long_run_day: longDay });
}

$('btn-week-cancel').addEventListener('click', () => closeSheet('week-sheet'));
$('btn-week-reset').addEventListener('click', resetWeek);
$('btn-week-every').addEventListener('click', () => { closeSheet('week-sheet'); openDays(); });
$('btn-week-save').addEventListener('click', () => {
  const days = pickedDays('week-grid');
  if (!days.length) { toast('Pick at least one day.', true); return; }
  changeDays('week-sheet', 'This week is changed. Other weeks stay as they were.',
    '/api/week-days', 'POST', { run_days: days, long_run_day: $('week-long').value || null });
});

$('btn-days-open').addEventListener('click', openDays);
$('btn-days-cancel').addEventListener('click', () => closeSheet('days-sheet'));
$('btn-days-habit').addEventListener('click', () => saveUsual(null, null));
$('btn-days-save').addEventListener('click', () => {
  const days = pickedDays('days-grid');
  if (!days.length) { toast('Pick at least one day.', true); return; }
  saveUsual(days, $('days-long').value || null);
});

document.addEventListener('keydown', (event) => {
  if (event.key !== 'Escape') return;
  for (const id of ['week-sheet', 'days-sheet', 'break-sheet']) if (!$(id).hidden) closeSheet(id);
});

// --- breaks ------------------------------------------------------------------

const KEPT = [[0, 'No running'], [0.25, 'A quarter of usual'], [0.5, 'Half of usual'], [0.75, 'Most of usual']];

function openBreaks() {
  app.breakDraft = app.status.breaks.map((w) => ({ ...w }));
  if (!app.breakDraft.length) app.breakDraft.push({ start: '', end: '', retained: 0 });
  drawBreaks();
  openSheet('break-sheet');
}

function drawBreaks() {
  const box = $('break-rows');
  box.textContent = '';
  app.breakDraft.forEach((w, i) => {
    const row = document.createElement('div');
    row.className = 'away-row';
    const field = (words, input) => {
      const label = document.createElement('label');
      label.append(document.createTextNode(words), input);
      return label;
    };
    const day = (key) => {
      const input = document.createElement('input');
      input.type = 'date';
      input.value = w[key] || '';
      input.addEventListener('change', () => { w[key] = input.value; });
      return input;
    };
    const kept = document.createElement('select');
    // a share set elsewhere is kept as it is
    const known = KEPT.some(([v]) => v === Number(w.retained));
    for (const [v, words] of known ? KEPT : [...KEPT, [Number(w.retained), `${Math.round(w.retained * 100)}% of usual`]]) {
      const o = document.createElement('option');
      o.value = v;
      o.textContent = words;
      o.selected = v === Number(w.retained);
      kept.appendChild(o);
    }
    kept.addEventListener('change', () => { w.retained = Number(kept.value); });
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'link';
    remove.textContent = 'Remove';
    remove.addEventListener('click', () => { app.breakDraft.splice(i, 1); drawBreaks(); });
    row.append(field('First day off', day('start')), field('Last day off', day('end')), field('Running', kept), remove);
    box.appendChild(row);
  });
}

async function postBreaks(breaks, message) {
  try {
    await api('/api/breaks', 'POST', { breaks });
    if (!$('break-sheet').hidden) closeSheet('break-sheet');
    toast(message);
    await refreshStatus();
    await loadDashboards();
  } catch (err) { toast(err.message, true); }
}

$('btn-break-add').addEventListener('click', () => { app.breakDraft.push({ start: '', end: '', retained: 0 }); drawBreaks(); });
$('btn-break-cancel').addEventListener('click', () => closeSheet('break-sheet'));
$('btn-break-save').addEventListener('click', () => postBreaks(app.breakDraft.filter((w) => w.start), 'Saved. Your plan is adjusting around it.'));

// --- the race ----------------------------------------------------------------

function openRace(params) {
  const p = params && Object.keys(params).length ? params : (app.params || {});
  $('race-distance').value = p.distance || 'half';
  $('race-date').value = p.race_date || '';
  $('race-goal-time').value = p.goal_time || '';
  $('race-goal-pace').value = p.goal_pace || '';
  $('race-temp').value = p.temp_c === null || p.temp_c === undefined ? '' : p.temp_c;
  $('btn-race-forget').hidden = !app.params;
  $('race-sheet').hidden = false;
}

$('btn-race-cancel').addEventListener('click', () => { $('race-sheet').hidden = true; });
$('btn-race-save').addEventListener('click', () => submitRace({
  distance: $('race-distance').value,
  race_date: $('race-date').value,
  goal_time: $('race-goal-time').value,
  goal_pace: $('race-goal-pace').value,
  temp_c: $('race-temp').value,
}));
$('btn-race-forget').addEventListener('click', async () => {
  try {
    await api('/api/race', 'DELETE');
    $('race-sheet').hidden = true;
    await loadDashboards();
  } catch (err) { toast(err.message, true); }
});

async function submitRace(params) {
  try {
    const job = await api('/api/race', 'POST', params);
    $('race-sheet').hidden = true;
    app.params = params;
    showJob(job, true);
    startPolling();
  } catch (err) { toast(err.message, true); }
}

// --- jobs: the sync pill, the log sheet and the code prompt ------------------

const JOB_TITLES = { sync: 'Syncing from Garmin', analyze: 'Reading your runs', race: 'Projecting your race' };

async function sync() {
  try {
    const job = await api('/api/sync', 'POST');
    showJob(job, true);
    startPolling();
  } catch (err) { toast(err.message, true); }
}

$('btn-sync').addEventListener('click', () => {
  const job = app.lastJob;
  if (job && (job.state === 'running' || job.state === 'awaiting_mfa')) { $('job-sheet').hidden = false; return; }
  sync();
});

document.addEventListener('keydown', (event) => {
  if (!(event.metaKey || event.ctrlKey)) return;
  if (event.key === 'r') { event.preventDefault(); sync(); }
  if (event.key === ',') { event.preventDefault(); showTab('settings'); }
});

function setPill(job) {
  const running = job && (job.state === 'running' || job.state === 'awaiting_mfa');
  $('btn-sync').classList.toggle('running', !!running);
  $('sync-label').textContent = running
    ? (job.state === 'awaiting_mfa' ? 'Waiting for a code…' : (job.stage || `${JOB_TITLES[job.kind] || 'Working'}…`))
    : 'Sync';
}

function showJob(job, replace) {
  if (replace || job.id !== app.jobId) {
    app.jobId = job.id;
    app.seen = 0;
    $('job-log').textContent = '';
  }
  app.lastJob = job;
  $('job-title').textContent = JOB_TITLES[job.kind] || job.kind;
  $('job-time').textContent = job.finished_at ? `${job.started_at} – ${job.finished_at}` : `started ${job.started_at}`;
  $('job-dot').className = `dot${job.state === 'done' ? ' done' : job.state === 'error' ? ' error' : job.state === 'awaiting_mfa' ? ' waiting' : ''}`;
  // Only a sync signs in to Garmin, so the code box belongs to a sync and to
  // no other job.
  const waiting = job.kind === 'sync' && job.state === 'awaiting_mfa';
  if (waiting && $('mfa').hidden) { $('mfa').hidden = false; $('mfa-code').focus(); }
  if (!waiting) $('mfa').hidden = true;
  $('btn-job-close').hidden = job.state === 'running' || waiting;
  if (job.lines.length) {
    const log = $('job-log');
    log.textContent += `${job.lines.join('\n')}\n`;
    log.scrollTop = log.scrollHeight;
  }
  app.seen = job.next_line;
  setPill(job);
}

function startPolling() {
  if (app.polling) return;
  app.polling = setInterval(poll, 250);
}

async function poll() {
  let job;
  try { job = await api(`/api/job?since=${app.seen}`); } catch (err) { return; }
  if (!job) { clearInterval(app.polling); app.polling = null; return; }
  const before = app.lastState;
  showJob(job, job.id !== app.jobId);
  app.lastState = `${job.id}:${job.state}`;
  if (job.state === 'done' || job.state === 'error') {
    clearInterval(app.polling);
    app.polling = null;
    if (before !== app.lastState) {
      if (job.state === 'error') { toast(job.error || 'That did not work.', true); $('job-sheet').hidden = false; }
      else if (job.result && job.result.pull_error) toast(`Garmin sync failed; showing the data already on disk. ${job.result.pull_error}`, true);
      else if (job.kind === 'sync') toast('Up to date.');
      await refreshStatus();
      await loadDashboards();
    }
  }
}

$('btn-job-close').addEventListener('click', () => { $('job-sheet').hidden = true; });
$('btn-mfa-submit').addEventListener('click', async () => {
  try {
    await api('/api/mfa', 'POST', { code: $('mfa-code').value });
    $('mfa-code').value = '';
    $('mfa').hidden = true;
  } catch (err) { toast(err.message, true); }
});
$('mfa-code').addEventListener('keydown', (event) => { if (event.key === 'Enter') $('btn-mfa-submit').click(); });
$('btn-mfa-cancel').addEventListener('click', async () => {
  try {
    await api('/api/mfa', 'DELETE');
    $('mfa').hidden = true;
  } catch (err) { toast(err.message, true); }
});

// The native menu (window.py) reaches the page through these.
window.NARApp = { sync, showTab, exportHtml };

// --- start -------------------------------------------------------------------

(async function start() {
  try {
    const status = await refreshStatus();
    if (status.job && (status.job.state === 'running' || status.job.state === 'awaiting_mfa')) startPolling();
    await loadDashboards();
    showTab('today');
  } catch (err) {
    toast(err.message, true);
  }
}());
