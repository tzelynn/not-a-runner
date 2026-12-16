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
  awayDraft: [],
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

const TITLES = { today: 'Today', runs: 'Runs', trends: 'Trends', race: 'Race', details: 'Details', settings: 'Settings' };
const panels = {
  today: $('panel-today'),
  runs: $('panel-runs'),
  trends: $('panel-trends'),
  race: $('panel-race'),
  details: $('panel-details'),
};

function showTab(tab) {
  NAR.showTab(tab);
  $('panel-settings').hidden = tab !== 'settings';
  $('toolbar-title').textContent = TITLES[tab] || tab;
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
  editRunDays: openDays,
  editRace: openRace,
  addAway: (start, end) => {
    const params = { ...(app.params || {}) };
    params.unavailable = [...(params.unavailable || []), { start, end, retained: 0 }];
    submitRace(params);
  },
  removeAway: (i) => {
    const params = { ...(app.params || {}) };
    params.unavailable = (params.unavailable || []).filter((_, j) => j !== i);
    submitRace(params);
  },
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
    p.textContent = 'Reading your runs for the first time…';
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
  $('set-data-dir').value = s.data_dir;
  $('settings-days').textContent = s.run_days
    ? `You run on ${s.run_days.join(', ')}${s.long_run_day ? `, long run on ${s.long_run_day}` : ''}.`
    : 'The week is placed on the days you usually run, read from your history.';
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

function openDays() {
  const s = app.status.settings;
  const usual = (NAR.state.board && NAR.state.board.week && NAR.state.board.week.run_days.days) || [];
  const chosen = new Set(s.run_days || usual);
  const grid = $('days-grid');
  grid.textContent = '';
  for (const d of WEEKDAYS) {
    const box = document.createElement('input');
    box.type = 'checkbox';
    box.value = d;
    box.checked = chosen.has(d);
    box.addEventListener('change', fillLongDay);
    const label = document.createElement('label');
    label.append(box, document.createTextNode(d));
    grid.appendChild(label);
  }
  fillLongDay(s.long_run_day || (NAR.state.board && NAR.state.board.week && NAR.state.board.week.run_days.long_day));
  $('days-sheet').hidden = false;
}

function pickedDays() {
  return Array.from($('days-grid').querySelectorAll('input:checked')).map((b) => b.value);
}

function fillLongDay(preferred) {
  const select = $('days-long');
  const keep = typeof preferred === 'string' ? preferred : select.value;
  select.textContent = '';
  const none = document.createElement('option');
  none.value = '';
  none.textContent = 'wherever it fits best';
  select.appendChild(none);
  for (const d of pickedDays()) {
    const o = document.createElement('option');
    o.value = d;
    o.textContent = d;
    if (d === keep) o.selected = true;
    select.appendChild(o);
  }
}

async function saveDays(runDays, longDay) {
  try {
    await api('/api/settings', 'POST', { run_days: runDays, long_run_day: longDay });
    $('days-sheet').hidden = true;
    await refreshStatus();
    await loadDashboards();
  } catch (err) { toast(err.message, true); }
}

$('btn-days-open').addEventListener('click', openDays);
$('btn-days-cancel').addEventListener('click', () => { $('days-sheet').hidden = true; });
$('btn-days-habit').addEventListener('click', () => saveDays(null, null));
$('btn-days-save').addEventListener('click', () => {
  const days = pickedDays();
  if (!days.length) { toast('Pick at least one day.', true); return; }
  saveDays(days, $('days-long').value || null);
});

// --- the race ----------------------------------------------------------------

function openRace(params) {
  const p = params && Object.keys(params).length ? params : (app.params || {});
  $('race-distance').value = p.distance || 'half';
  $('race-date').value = p.race_date || '';
  $('race-goal-time').value = p.goal_time || '';
  $('race-goal-pace').value = p.goal_pace || '';
  $('race-temp').value = p.temp_c === null || p.temp_c === undefined ? '' : p.temp_c;
  app.awayDraft = (p.unavailable || []).map((w) => ({ ...w }));
  drawAway();
  $('btn-race-forget').hidden = !app.params;
  $('race-sheet').hidden = false;
}

function drawAway() {
  const box = $('race-away');
  box.textContent = '';
  app.awayDraft.forEach((w, i) => {
    const row = document.createElement('div');
    row.className = 'away-row';
    const field = (label, key, type) => {
      const l = document.createElement('label');
      const input = document.createElement('input');
      input.type = type;
      input.value = w[key] === null || w[key] === undefined ? '' : w[key];
      if (type === 'number') { input.min = '0'; input.max = '1'; input.step = '0.1'; }
      input.addEventListener('change', () => { w[key] = input.value; });
      l.append(document.createTextNode(label), input);
      return l;
    };
    const remove = document.createElement('button');
    remove.type = 'button';
    remove.className = 'link';
    remove.textContent = 'Remove';
    remove.addEventListener('click', () => { app.awayDraft.splice(i, 1); drawAway(); });
    row.append(field('From', 'start', 'date'), field('To', 'end', 'date'), field('Share of normal running kept', 'retained', 'number'), remove);
    box.appendChild(row);
  });
}

$('btn-race-add-away').addEventListener('click', () => { app.awayDraft.push({ start: '', end: '', retained: 0 }); drawAway(); });
$('btn-race-cancel').addEventListener('click', () => { $('race-sheet').hidden = true; });
$('btn-race-save').addEventListener('click', () => submitRace({
  distance: $('race-distance').value,
  race_date: $('race-date').value,
  goal_time: $('race-goal-time').value,
  goal_pace: $('race-goal-pace').value,
  temp_c: $('race-temp').value,
  unavailable: app.awayDraft.filter((w) => w.start),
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
  app.polling = setInterval(poll, 700);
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
