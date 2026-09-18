"""The single page the app serves, and the stylesheet and script behind it.

Held as three strings rather than a template directory so the app has no
runtime file dependencies beyond the Python package itself, and so the
stylesheet and script can be served from their own routes -- which is what
lets the content-security policy forbid inline script outright.

The palette is deliberately the one in ``running_analysis.html_report``: the
shell and the report it opens are one product, and one set of custom
properties drives the light and dark rendering of both.
"""

PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="referrer" content="no-referrer">
<title>not a runner</title>
<link rel="stylesheet" href="/app.css">
</head>
<body>
<div class="wrap">

<header class="masthead">
  <h1>not a runner</h1>
  <p>Your Garmin history, read on this machine and nowhere else.</p>
</header>

<nav class="tabs" id="tabs">
  <button class="tab" data-tab="dashboard" aria-selected="true">Dashboard</button>
  <button class="tab" data-tab="race" aria-selected="false">Race</button>
  <button class="tab" data-tab="files" aria-selected="false">Files</button>
  <button class="tab" data-tab="settings" aria-selected="false">Settings</button>
  <button class="tab" data-tab="privacy" aria-selected="false">Privacy</button>
</nav>

<section class="panel" id="panel-dashboard">
  <div class="tiles" id="tiles"></div>

  <div class="card">
    <h2>Get up to date</h2>
    <p class="blurb">Pull anything new from Garmin, then read it. Both steps
      run here; nothing is uploaded.</p>
    <div class="actions">
      <button class="primary" id="btn-sync">Sync from Garmin</button>
      <button class="primary" id="btn-analyze">Analyse and write the report</button>
    </div>
    <p class="note" id="credential-note"></p>
  </div>

  <div class="card" id="report-card">
    <h2>Your report</h2>
    <div id="report-links"></div>
  </div>
</section>

<section class="panel" id="panel-race" hidden>
  <div class="card">
    <h2>Project a race</h2>
    <p class="blurb">A predicted time with its range and its confidence tier,
      the block that gets you there, and an honest account of why it is not
      the time a VDOT calculator gives.</p>
    <form id="race-form">
      <div class="grid">
        <label>Race date
          <input type="date" name="race_date" id="race-date" required>
        </label>
        <label>Distance
          <select name="distance" id="race-distance">
            <option value="5k">5 km</option>
            <option value="10k">10 km</option>
            <option value="half" selected>Half marathon</option>
            <option value="marathon">Marathon</option>
          </select>
        </label>
        <label>Goal time <span class="hint">h:mm:ss, optional</span>
          <input type="text" name="goal_time" id="goal-time" placeholder="1:35:00">
        </label>
        <label>Goal pace <span class="hint">m:ss per km, optional</span>
          <input type="text" name="goal_pace" id="goal-pace" placeholder="4:30">
        </label>
        <label>Race-day temperature <span class="hint">&deg;C, optional</span>
          <input type="number" name="temp_c" id="race-temp" step="0.5">
        </label>
      </div>
      <h3>Time away</h3>
      <p class="blurb">Periods you already know you will not be training
        normally. The block reflows around them.</p>
      <div id="windows"></div>
      <button type="button" class="secondary" id="btn-add-window">Add a period</button>
      <div class="actions">
        <button type="submit" class="primary">Project this race</button>
      </div>
    </form>
  </div>
</section>

<section class="panel" id="panel-files" hidden>
  <div class="card">
    <h2>What has been written</h2>
    <p class="blurb">Every file the analysis produced, in your data directory.
      Each chart in the report has one of these as its table twin.</p>
    <div id="file-list"></div>
  </div>
</section>

<section class="panel" id="panel-settings" hidden>
  <div class="card">
    <h2>About you</h2>
    <p class="blurb">Age unlocks the age-banded reference distributions and the
      Tanaka maximum-heart-rate fallback. Sex selects the TRIMP coefficients.
      Neither leaves this machine.</p>
    <form id="settings-form">
      <div class="grid">
        <label>Age <span class="hint">years, optional</span>
          <input type="number" name="age" id="set-age" min="10" max="100">
        </label>
        <label>Sex
          <select name="sex" id="set-sex">
            <option value="F">Female</option>
            <option value="M">Male</option>
          </select>
        </label>
      </div>
      <label>Data directory
        <input type="text" name="data_dir" id="set-data-dir">
      </label>
      <div class="actions">
        <button type="submit" class="primary">Save</button>
      </div>
    </form>
  </div>

  <div class="card">
    <h2>Garmin sign-in</h2>
    <p class="blurb">Garmin Connect has no way to authorise an app without your
      password, so the password is what it takes. It goes straight to your
      operating system's keychain and is read back only to sign in.</p>
    <p class="note" id="credential-state"></p>
    <form id="credential-form">
      <div class="grid">
        <label>E-mail
          <input type="email" name="email" id="cred-email" autocomplete="username">
        </label>
        <label>Password
          <input type="password" name="password" id="cred-password"
                 autocomplete="current-password">
        </label>
      </div>
      <div class="actions">
        <button type="submit" class="primary">Save to keychain</button>
        <button type="button" class="danger" id="btn-forget">
          Forget the password
        </button>
      </div>
    </form>
  </div>
</section>

<section class="panel" id="panel-privacy" hidden>
  <div class="card">
    <h2>Where your data goes</h2>
    <p class="blurb">The short version: to Garmin and back, and then nowhere.</p>
    <ul class="prose">
      <li><strong>This app is not a website.</strong> It listens on
        127.0.0.1 only. Nothing outside this machine can reach it, and the
        address carries a one-off token that is regenerated every start.</li>
      <li><strong>One outbound destination.</strong> The only network requests
        made are to Garmin Connect, to fetch your own history. There is no
        analytics, no error reporting, no update check, no third-party
        anything.</li>
      <li><strong>The report never phones home.</strong> It is a single HTML
        file with the stylesheet and every chart inline. The content-security
        policy served with it forbids loading from off the machine at all.</li>
      <li><strong>Your password lives in the OS keychain</strong>, not in a
        file this app controls, and the Garmin session tokens are cached in
        <code>~/.garmin_export</code> so it is needed as rarely as
        possible.</li>
      <li><strong>Health data is the sensitive kind.</strong> Heart rate,
        heart-rate variability, sleep, stress and GPS traces are
        special-category data under the GDPR and Singapore's PDPA. Keeping
        them on the device you already trust is the reason this is a local
        app rather than a hosted one.</li>
    </ul>
  </div>

  <div class="card">
    <h2>Take it with you</h2>
    <p class="blurb">A zip of the export, the reports and the companion CSVs.</p>
    <div class="actions">
      <a class="button primary" href="/api/archive">Download everything</a>
    </div>
  </div>

  <div class="card danger-card">
    <h2>Erase everything</h2>
    <p class="blurb">Deletes the export, the reports, the sync watermarks and
      the cached Garmin tokens, and optionally the keychain entry. It cannot
      be undone, and a fresh sync starts again from your earliest activity.</p>
    <label class="check">
      <input type="checkbox" id="erase-creds" checked>
      Forget the Garmin password too
    </label>
    <div class="actions">
      <button class="danger" id="btn-erase">Erase all local data</button>
    </div>
  </div>
</section>

<aside class="job" id="job" hidden>
  <div class="job-head">
    <span class="dot" id="job-dot"></span>
    <strong id="job-title">Working</strong>
    <span class="muted" id="job-time"></span>
    <button class="secondary tiny" id="btn-job-close" hidden>Dismiss</button>
  </div>
  <div class="mfa" id="mfa" hidden>
    <label>Garmin sent a multi-factor code. Enter it to continue the sync, or
      cancel &mdash; reading your report needs no Garmin sign-in.
      <input type="text" id="mfa-code" inputmode="numeric" autocomplete="one-time-code">
    </label>
    <button class="primary" id="btn-mfa">Submit</button>
    <button id="btn-mfa-cancel">Cancel</button>
  </div>
  <pre class="log" id="job-log"></pre>
</aside>

<div class="toast" id="toast" hidden></div>

</div>
<script src="/app.js"></script>
</body>
</html>
"""

STYLE = """
:root {
  color-scheme: light;
  --page: #f9f9f7;
  --surface-1: #fcfcfb;
  --surface-2: #f4f3f0;
  --text-primary: #0b0b0b;
  --text-secondary: #52514e;
  --muted: #898781;
  --border: rgba(11, 11, 11, 0.10);
  --accent: #2a78d6;
  --good: #0ca30c;
  --warning: #fab219;
  --critical: #d03b3b;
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
    --border: rgba(255, 255, 255, 0.10);
    --accent: #3987e5;
  }
}
* { box-sizing: border-box; }
/* The script hides things with the `hidden` property, and an author rule that
   sets `display` beats the browser's own `[hidden]` rule whatever its
   specificity. `.mfa` is `display: flex`, so without this the Garmin code box
   was on screen for every job -- including a race projection, which signs in
   to nothing. Any element toggled with `.hidden` needs this to stay true. */
[hidden] { display: none !important; }
body {
  margin: 0;
  background: var(--page);
  color: var(--text-primary);
  font: 15px/1.55 system-ui, -apple-system, 'Segoe UI', sans-serif;
}
.wrap { max-width: 900px; margin: 0 auto; padding: 40px 20px 140px; }
header.masthead { margin-bottom: 24px; }
header.masthead h1 {
  font-size: 28px; font-weight: 650; margin: 0 0 6px; letter-spacing: -0.01em;
}
header.masthead p { margin: 0; color: var(--text-secondary); }
h2 { font-size: 17px; font-weight: 620; margin: 0 0 4px; }
h3 { font-size: 13px; font-weight: 600; margin: 20px 0 6px;
     color: var(--text-secondary); text-transform: uppercase;
     letter-spacing: 0.04em; }
.blurb { margin: 0 0 14px; color: var(--text-secondary); font-size: 14px; }
.note { margin: 12px 0 0; font-size: 13px; color: var(--text-secondary); }
code { font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.92em; }

.tabs { display: flex; flex-wrap: wrap; gap: 4px; margin-bottom: 20px;
        border-bottom: 1px solid var(--border); }
.tab { appearance: none; background: none; border: 0; cursor: pointer;
       border-bottom: 2px solid transparent; color: var(--text-secondary);
       font: inherit; font-size: 14px; padding: 8px 12px; }
.tab[aria-selected="true"] { color: var(--text-primary);
                             border-bottom-color: var(--accent); }

.card { background: var(--surface-1); border: 1px solid var(--border);
        border-radius: 10px; padding: 20px; margin-bottom: 16px; }
.danger-card { border-color: color-mix(in srgb, var(--critical) 40%, var(--border)); }

.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr));
         gap: 10px; margin-bottom: 16px; }
.tile { background: var(--surface-1); border: 1px solid var(--border);
        border-radius: 10px; padding: 14px 16px; }
.tile .value { font-size: 22px; font-weight: 640; letter-spacing: -0.01em; }
.tile .label { font-size: 12px; color: var(--muted); text-transform: uppercase;
               letter-spacing: 0.04em; margin-top: 2px; }
.tile .sub { font-size: 12px; color: var(--text-secondary); margin-top: 4px; }

.actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 14px;
           align-items: center; }
button, .button { appearance: none; font: inherit; font-size: 14px; border-radius: 7px;
                  padding: 8px 14px; cursor: pointer; border: 1px solid var(--border);
                  background: var(--surface-2); color: var(--text-primary);
                  text-decoration: none; display: inline-block; }
button.primary, .button.primary { background: var(--accent); color: #fff;
                                  border-color: var(--accent); }
button.danger { background: var(--critical); color: #fff;
                border-color: var(--critical); }
button.tiny { padding: 3px 9px; font-size: 12px; }
button[disabled] { opacity: 0.5; cursor: not-allowed; }

form label { display: block; font-size: 13px; color: var(--text-secondary);
             margin-bottom: 12px; }
.hint { color: var(--muted); font-weight: 400; }
input, select { display: block; width: 100%; margin-top: 4px; font: inherit;
                font-size: 14px; padding: 7px 10px; border-radius: 7px;
                border: 1px solid var(--border); background: var(--surface-2);
                color: var(--text-primary); }
.grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr));
        gap: 0 14px; }
label.check { display: flex; align-items: center; gap: 8px; font-size: 14px;
              color: var(--text-primary); }
label.check input { width: auto; margin: 0; }

.window-row { display: grid; grid-template-columns: 1fr 1fr 1fr auto; gap: 10px;
              align-items: end; margin-bottom: 8px; }

table { border-collapse: collapse; width: 100%; font-size: 13px; }
th, td { text-align: left; padding: 6px 10px 6px 0;
         border-bottom: 1px solid var(--border); }
th { color: var(--muted); font-weight: 600; font-size: 12px; text-transform: uppercase;
     letter-spacing: 0.04em; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
a { color: var(--accent); }
ul.prose { margin: 0; padding-left: 20px; color: var(--text-secondary);
           font-size: 14px; }
ul.prose li { margin-bottom: 8px; }
ul.prose strong { color: var(--text-primary); }

.job { position: fixed; left: 0; right: 0; bottom: 0; background: var(--surface-1);
       border-top: 1px solid var(--border); padding: 12px 20px 14px; }
.job-head { display: flex; align-items: center; gap: 8px; max-width: 900px;
            margin: 0 auto 8px; font-size: 14px; }
.job-head .muted { color: var(--muted); font-size: 12px; }
.job-head button { margin-left: auto; }
.dot { width: 8px; height: 8px; border-radius: 50%; background: var(--accent);
       flex: none; }
.dot.done { background: var(--good); }
.dot.error { background: var(--critical); }
.dot.waiting { background: var(--warning); }
.log { max-width: 900px; margin: 0 auto; max-height: 150px; overflow-y: auto;
       font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px;
       line-height: 1.5; color: var(--text-secondary); background: var(--surface-2);
       border-radius: 7px; padding: 10px 12px; white-space: pre-wrap; }
.mfa { max-width: 900px; margin: 0 auto 10px; display: flex; gap: 10px;
       align-items: end; }
.mfa label { flex: 1; margin: 0; }

.toast { position: fixed; top: 16px; left: 50%; transform: translateX(-50%);
         background: var(--surface-1); border: 1px solid var(--border);
         border-radius: 8px; padding: 10px 16px; font-size: 14px;
         box-shadow: 0 6px 20px rgba(0, 0, 0, 0.14); max-width: 560px; }
.toast.bad { border-color: var(--critical); color: var(--critical); }
.empty { color: var(--muted); font-size: 14px; }
"""

SCRIPT = """
'use strict';

const $ = (id) => document.getElementById(id);
let seen = 0;          // log lines already rendered
let jobId = null;      // job the panel is currently showing
let polling = null;    // interval handle while a job runs

// --- plumbing --------------------------------------------------------------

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
  if (!res.ok) {
    throw new Error((payload && payload.error) || `Request failed (${res.status})`);
  }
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

function plural(n, one, many) {
  return `${n.toLocaleString()} ${n === 1 ? one : many}`;
}

function bytes(n) {
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

// --- tabs ------------------------------------------------------------------

$('tabs').addEventListener('click', (event) => {
  const button = event.target.closest('.tab');
  if (!button) return;
  for (const tab of document.querySelectorAll('.tab')) {
    const on = tab === button;
    tab.setAttribute('aria-selected', on ? 'true' : 'false');
    $(`panel-${tab.dataset.tab}`).hidden = !on;
  }
});

// --- dashboard -------------------------------------------------------------

function renderTiles(data) {
  const acts = data.activities;
  const well = data.wellness;
  const tiles = [
    { value: acts.rows, label: 'runs exported',
      sub: acts.latest ? `latest ${acts.latest.slice(0, 10)}` : 'nothing yet' },
    { value: well.rows, label: 'wellness days',
      sub: well.latest ? `through ${well.latest.slice(0, 10)}` : 'nothing yet' },
    { value: data.streams, label: 'stream files',
      sub: 'one per run, sample by sample' },
  ];
  $('tiles').innerHTML = tiles.map((t) => `
    <div class="tile">
      <div class="value">${t.value.toLocaleString()}</div>
      <div class="label">${t.label}</div>
      <div class="sub">${t.sub}</div>
    </div>`).join('');
}

function renderReports(data) {
  const rows = [
    ['analysis', 'Training report', 'analysis'],
    ['race', 'Race report', 'race'],
  ];
  const parts = [];
  for (const [key, title, slug] of rows) {
    const report = data.reports[key];
    if (!report.html) continue;
    const markdown = report.markdown
      ? ` &middot; <a href="/download/${report.markdown.name}">markdown</a>`
      : '';
    parts.push(`
      <p class="note"><strong>${title}</strong> &mdash; written
      ${report.html.modified}.
      <a href="/report/${slug}" target="_blank" rel="noopener">Open</a>${markdown}
      </p>`);
  }
  $('report-links').innerHTML = parts.length
    ? parts.join('')
    : '<p class="empty">No report yet. Sync, then analyse.</p>';
}

function renderCredentials(state) {
  const note = {
    keychain: `Signed in as ${state.email}; the password is in your OS keychain.`,
    environment: `Using GARMIN_EMAIL from the environment. Saving it to the `
      + `keychain under Settings keeps it out of a plaintext file.`,
    none: 'No Garmin credentials yet. Add them under Settings to sync.',
  }[state.source];
  $('credential-note').textContent = note;
  $('credential-state').textContent = note
    + (state.keychain ? '' : ' No OS keychain is available on this machine.');
  if (state.email) $('cred-email').value = state.email;
}

function renderFiles(data) {
  if (!data.files.length) {
    $('file-list').innerHTML = '<p class="empty">Nothing written yet.</p>';
    return;
  }
  const rows = data.files.map((f) => `
    <tr>
      <td><a href="/download/${encodeURIComponent(f.name)}">${f.name}</a></td>
      <td class="num">${bytes(f.bytes)}</td>
      <td class="num">${f.modified}</td>
    </tr>`).join('');
  $('file-list').innerHTML = `
    <table><thead><tr><th>File</th><th class="num">Size</th>
    <th class="num">Written</th></tr></thead><tbody>${rows}</tbody></table>
    <p class="note">All of these live in <code>${data.out_dir}</code>.</p>`;
}

function renderSettings(settings) {
  $('set-age').value = settings.age === null ? '' : settings.age;
  $('set-sex').value = settings.sex;
  $('set-data-dir').value = settings.data_dir;
}

async function refresh() {
  const status = await api('/api/status');
  renderTiles(status.data);
  renderReports(status.data);
  renderFiles(status.data);
  renderSettings(status.settings);
  renderCredentials(status.credentials);
  setBusy(status.job ? status.job.state === 'running' : status.busy);
  if (status.job && status.job.id !== jobId) showJob(status.job, true);
  return status;
}

function setBusy(busy) {
  for (const id of ['btn-sync', 'btn-analyze']) $(id).disabled = busy;
}

// --- the job panel ---------------------------------------------------------

function showJob(job, replace) {
  if (replace || job.id !== jobId) {
    jobId = job.id;
    seen = 0;
    $('job-log').textContent = '';
  }
  const titles = { sync: 'Syncing from Garmin', analyze: 'Analysing your runs',
                   race: 'Projecting your race' };
  $('job').hidden = false;
  $('job-title').textContent = titles[job.kind] || job.kind;
  $('job-time').textContent = job.finished_at
    ? `${job.started_at} \\u2013 ${job.finished_at}`
    : `started ${job.started_at}`;
  const dot = $('job-dot');
  dot.className = 'dot'
    + (job.state === 'done' ? ' done'
      : job.state === 'error' ? ' error'
      : job.state === 'awaiting_mfa' ? ' waiting' : '');
  // Only a sync signs in to Garmin, so the code box belongs to a sync and to
  // no other job. Anything else displaces the prompt rather than inheriting
  // it, and the box goes with the run that raised it.
  const waiting = job.kind === 'sync' && job.state === 'awaiting_mfa';
  $('mfa').hidden = !waiting;
  if (waiting) $('mfa-code').focus();
  $('btn-job-close').hidden = job.state === 'running' || waiting;
  // A parked prompt is not work in progress: the buttons that need no Garmin
  // stay live, and pressing one cancels the prompt.
  setBusy(job.state === 'running');
  if (job.lines.length) {
    const log = $('job-log');
    log.textContent += job.lines.join('\\n') + '\\n';
    log.scrollTop = log.scrollHeight;
  }
  seen = job.next_line;
}

async function poll() {
  let job;
  try {
    job = await api(`/api/job?since=${seen}`);
  } catch (err) {
    return;
  }
  if (!job) return;
  showJob(job, false);
  if (job.state === 'done' || job.state === 'error') {
    clearInterval(polling);
    polling = null;
    setBusy(false);
    if (job.state === 'error') toast(job.error, true);
    else toast(finishedMessage(job));
    refresh().catch(() => {});
  }
}

function finishedMessage(job) {
  const r = job.result || {};
  if (job.kind === 'sync') {
    return `Synced ${plural(r.activities || 0, 'new run', 'new runs')} and `
      + `${plural(r.wellness_days || 0, 'wellness day', 'wellness days')}.`;
  }
  if (job.kind === 'analyze') {
    return `Report written from ${plural(r.runs || 0, 'run', 'runs')}.`;
  }
  if (job.kind === 'race') {
    return r.refused ? r.refused : 'Race report written.';
  }
  return 'Done.';
}

async function start(kind, path, body) {
  setBusy(true);
  try {
    const job = await api(path, 'POST', body || {});
    showJob(job, true);
    if (!polling) polling = setInterval(poll, 900);
  } catch (err) {
    setBusy(false);
    toast(err.message, true);
  }
}

$('btn-sync').addEventListener('click', () => start('sync', '/api/sync'));
$('btn-analyze').addEventListener('click', () => start('analyze', '/api/analyze'));
$('btn-job-close').addEventListener('click', () => { $('job').hidden = true; });

$('btn-mfa').addEventListener('click', async () => {
  const code = $('mfa-code').value.trim();
  if (!code) return;
  try {
    await api('/api/mfa', 'POST', { code });
    $('mfa-code').value = '';
    $('mfa').hidden = true;
  } catch (err) {
    toast(err.message, true);
  }
});

$('btn-mfa-cancel').addEventListener('click', async () => {
  try {
    await api('/api/mfa', 'DELETE');
    $('mfa-code').value = '';
    $('mfa').hidden = true;
  } catch (err) {
    toast(err.message, true);
  }
});

// --- race form -------------------------------------------------------------

$('btn-add-window').addEventListener('click', () => {
  const row = document.createElement('div');
  row.className = 'window-row';
  row.innerHTML = `
    <label>From<input type="date" class="w-start"></label>
    <label>To<input type="date" class="w-end"></label>
    <label>Volume kept <span class="hint">0&ndash;1</span>
      <input type="number" class="w-retained" step="0.1" min="0" max="1" value="0">
    </label>
    <button type="button" class="secondary">Remove</button>`;
  row.querySelector('button').addEventListener('click', () => row.remove());
  $('windows').appendChild(row);
});

$('race-form').addEventListener('submit', (event) => {
  event.preventDefault();
  const unavailable = [...document.querySelectorAll('.window-row')].map((row) => ({
    start: row.querySelector('.w-start').value,
    end: row.querySelector('.w-end').value,
    retained: row.querySelector('.w-retained').value,
  }));
  start('race', '/api/race', {
    race_date: $('race-date').value,
    distance: $('race-distance').value,
    goal_time: $('goal-time').value,
    goal_pace: $('goal-pace').value,
    temp_c: $('race-temp').value,
    unavailable,
  });
});

// --- settings --------------------------------------------------------------

$('settings-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  try {
    await api('/api/settings', 'POST', {
      age: $('set-age').value,
      sex: $('set-sex').value,
      data_dir: $('set-data-dir').value,
    });
    toast('Saved.');
    refresh();
  } catch (err) {
    toast(err.message, true);
  }
});

$('credential-form').addEventListener('submit', async (event) => {
  event.preventDefault();
  try {
    await api('/api/credentials', 'POST', {
      email: $('cred-email').value,
      password: $('cred-password').value,
    });
    $('cred-password').value = '';
    toast('Password stored in your OS keychain.');
    refresh();
  } catch (err) {
    toast(err.message, true);
  }
});

$('btn-forget').addEventListener('click', async () => {
  if (!confirm('Remove the Garmin password from your OS keychain?')) return;
  try {
    const out = await api('/api/credentials', 'DELETE');
    toast(out.removed ? 'Removed from the keychain.' : 'There was nothing stored.');
    refresh();
  } catch (err) {
    toast(err.message, true);
  }
});

$('btn-erase').addEventListener('click', async () => {
  const also = $('erase-creds').checked;
  const warning = 'Delete every exported file, every report, the sync '
    + 'watermarks and the cached Garmin tokens'
    + (also ? ', and forget the password' : '') + '? This cannot be undone.';
  if (!confirm(warning)) return;
  try {
    const out = await api('/api/erase', 'POST', { forget_credentials: also });
    toast(out.removed.length
      ? `Erased ${plural(out.removed.length, 'item', 'items')}.`
      : 'There was nothing to erase.');
    refresh();
  } catch (err) {
    toast(err.message, true);
  }
});

// --- start -----------------------------------------------------------------

refresh().then((status) => {
  if (status.busy && !polling) polling = setInterval(poll, 900);
}).catch((err) => toast(err.message, true));
"""
