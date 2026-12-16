# The Mac app: dashboards replace reports

Status: design. A full migration: once this lands, the app is the product and
the HTML/markdown reports, their writers and their tests are removed. It
replaces the "report as the product" half of `2026-09-13-local-app-design.md`.
That spec's security, credential and job-model findings stay as they are, and
it remains their citation source.

Parent specs:

- `2026-09-13-local-app-design.md` (loopback server, the four defences,
  credential custody, the MFA job model, erasure)
- `2026-09-03-report-and-insights-design.md` (palette, chart mark specs,
  insight tiers, glossary rules — carried over to the dashboards)
- `2026-09-06-personalised-race-prediction-design.md` and
  `2026-09-11-prediction-reliability-design.md` (what the race tab shows)

## The objective, as written

> Instead of the current format of generating HTML reports and having the
> website just to have the buttons to generate the HTML reports, I want to
> have a Mac app instead of a website.
>
> **Report changes** — many fields in the report go unread because they are
> too wordy or complex; the part read most is what the recent runs said.
> Compress and interpret the technical material into simple, digestible
> suggestions for the coming week. Include more graphs and interactive,
> visual elements.
>
> **UI changes** — redesign the UI for the Mac app. Keep the buttons to pull
> new data; reports should be generated automatically and should not be called
> reports at all — they are dashboards on the main screen. Race is a separate
> tab.

Decisions taken since (2026-12-14):

- **Full migration.** Nothing is kept for compatibility with the old report
  format or the old app shell. HTML export stays only because it is cheap
  (Finding 8).
- **Run days** come from the athlete's habits by default; the user can
  override them in Settings.
- **No background sync.**
- **Distribution:** the code may be published for others to run on their own
  Mac. The app itself is not shipped: no signed or notarised build, no update
  channel, no download page.

## The problem

Today the product is two files: `report.html` and `race_report.html`. The app
exists to press the buttons that write them and then open them in a browser
tab. Three things follow, and all three are what the objective complains
about:

1. **The app is a launcher, not the product.** The user does work (sync, then
   analyse, then open) to reach something they could simply have been shown.
2. **The report is written for completeness, not for reading.** Every metric
   is glossed, every chart has a table twin, every caveat is printed. The
   result is a long page whose one consistently-read section, the recent-runs
   table, sits about a third of the way down.
3. **A static page cannot be interactive.** `report.html` deliberately carries
   no `<script>`, so its charts are hover-only SVG. Filtering a date range,
   clicking a run to see its trace, or comparing weeks is impossible by
   construction.

## Finding 1: the window is cosmetic; the data contract is the real change

| Option | What it costs | Verdict |
|---|---|---|
| Native SwiftUI app, Python as a subprocess | A second codebase and language; every view re-implemented; the scientific stack still bundled for the subprocess | Rejected — doubles the surface for a window frame |
| Electron / Tauri shell | A second runtime (Node or Rust) plus its packaging story | Rejected, as in the local-app spec |
| **`pywebview` window over the existing loopback server** | One dependency; the window is a `WKWebView` (Safari's engine) | **Chosen** |

`pywebview` opens a native macOS window (title bar, traffic lights, Dock icon,
menu bar, ⌘-shortcuts) around a page served by the existing loopback server.
The suite's real-HTTP tests keep testing the real thing.

What changes fundamentally is what the page is fed. Today the analysis hands
the app a file path. A dashboard needs **data** — the plan, the readouts, the
series behind every chart — as JSON, so the page can draw and redraw it. That
contract is the centre of this design (Finding 3).

**Kept, unchanged:** loopback-only binding and the non-loopback refusal; the
session token, `Host` allow-list, `X-Session-Token` header and CSP; the
keychain-or-nowhere password rule; one job at a time; the MFA gate and its
displacement rule; enumerable erasure. A native window changes none of the
threats those answer — any other process on the Mac can still reach
`127.0.0.1`, and anyone running the published code gets the same protection.

## Finding 2: what gets read is a verdict and an instruction, not a number

The recent-runs table is read because each row is already a *reading*: a
session type, a verdict and one change (`readouts.RunReadout`). The sections
that go unread present a measurement and leave the interpretation to the
reader — ACWR, fitness/fatigue, critical speed, factor attribution, percentile
strips, the glossary.

The analysis already produces the interpretation:

| Already computed | Where | In plain words |
|---|---|---|
| `WeekPlan.headline` / `stance` | `plan.py` | Build, hold or ease this week |
| `WeekPlan.volume_km`, `easy_km`, `quality_km` | `plan.py` | How far, and how much of it hard |
| `WeekPlan.next_run` + `next_run_reason` | `plan.py` | The single next session |
| `WeekPlan.sessions` | `plan.py` | The week's menu, priced in pace zones |
| `WeekPlan.fixes` (`advice_summary`) | `readouts.py` | What keeps going wrong, by frequency |
| `RunReadout.verdict` / `advice` | `readouts.py` | What each run said, what to change |
| `Insight.action` (warning/critical) | `insights.py` | Anything that changes a decision |

**Rule for the main screen: show the verdict and the action; put the number
one click behind it.** A technical metric appears there only as evidence under
a sentence ("Your load is climbing fast — 1.4× your usual"), never as a bare
tile. Everything else goes to *Details* (Finding 6).

**Copy rules**, enforced by tests on the payload rather than by review:

- Every sentence on the main screen is ≤ 25 words.
- No jargon labels on the main screen: ACWR, TRIMP, EF, decoupling, VDOT, D′
  and perf index never appear there. The idea is said in words ("training
  load", "aerobic efficiency", "fitness score"); the technical name lives in
  the hover gloss and in Details.
- At most **three** "things to change this week", merged from
  `WeekPlan.fixes` and warning/critical `Insight.action`s, de-duplicated,
  ranked by tier then frequency.
- Every suggestion is something to *do* on a run in the next seven days, not
  an observation.

Because there is no old report to stay compatible with, the producing
dataclasses are **reshaped, not extended**: `RunReadout`, `WeekPlan` and
`Insight` each get a short `summary` sentence as their primary text, written by
the same code that decides the verdict, and the long `detail`/`reasons` prose
is cut down to what Details actually shows. `runner_app` never truncates or
rewrites prose — that would be the app deciding what a run meant.

## Finding 3: the dashboard is a JSON view-model built in `running_analysis`

### New module: `running_analysis/dashboard.py`

- `build_dashboard(results, cfg) -> dict` takes the `results` dict that
  `run_analysis` assembles and returns a JSON-safe view-model.
- `build_race_dashboard(bundle, cfg) -> dict` does the same for the race
  `bundle`.

Why here and not in `runner_app`:

- `runner_app` must hold no threshold, unit or formatting decision. Choosing
  which three fixes to show, which runs count as recent, and rendering a pace
  as `4:52/km` are all of those.
- `formatting.py` and `glossary.py` live in `running_analysis`, and the
  dashboard uses them directly.

`run_analysis` and `run_race` **return** the payload and write it as
`dashboard.json` / `race_dashboard.json` in the output directory. These are the
only analysis outputs. Each carries `schema_version`, so a file written by an
older build is detected and rebuilt rather than mis-rendered.

Every displayed value is carried twice: raw (`s_per_km: 292.4`) for the chart
scale, and formatted (`label: '4:52/km'`) for the text. The page never formats
a number.

### Shape (abridged)

```json
{
  "schema_version": 1,
  "generated_at": "2026-12-14T07:02",
  "data_through": "2026-12-13",
  "week": {
    "stance": "hold", "tier": "neutral",
    "headline": "Hold this week",
    "summary": "Load jumped 30% last week; let it settle before adding more.",
    "volume": {"target_km": 38.0, "done_km": 12.4, "easy_km": 30.4, "quality_km": 7.6},
    "next_run": {"title": "Easy run, about 8 km", "pace": "5:40–6:10/km", "why": "..."},
    "sessions": [{"name": "Threshold session", "count": 1, "detail": "...", "zone": "T"}],
    "run_days": {"source": "habit", "days": ["Tue", "Thu", "Sat", "Sun"], "long_day": "Sun"},
    "schedule": [{"date": "2026-12-15", "weekday": "Tue", "session": "Easy",
                  "km": 8, "pace": "5:40–6:10/km", "done": null}],
    "changes": [{"text": "Slow your easy runs by ~20 s/km.", "tier": "warning",
                 "because": "4 of your last 6 easy runs drifted into zone 3",
                 "run_ids": ["..."]}]
  },
  "recent_runs": [{
    "activity_id": "...", "date": "2026-12-13", "name": "...",
    "session": "Easy", "tier": "good",
    "verdict": "Easy run done easy", "summary": "...", "advice": null,
    "form": {"direction": "better", "delta_pct": 2.1},
    "distance": {"km": 10.2, "label": "10.2 km"},
    "pace": {"s_per_km": 342, "label": "5:42/km"},
    "zones_s": [600, 2100, 300, 0, 0],
    "trace": {"t_s": [], "dist_m": [], "pace_s_per_km": [], "hr": []},
    "metrics": [{"term": "decoupling", "value": 3.1, "label": "3.1%"}]
  }],
  "trends": {
    "weekly": [{"week": "2026-11-30", "km": 34.1, "easy_km": 28.0, "moderate_km": 3.0, "hard_km": 3.1}],
    "fitness": [{"date": "...", "perf_index": 1.02, "rolling": 1.01}],
    "load": {"tier": "exploratory", "rows": [{"date": "...", "acute": 52, "chronic": 44, "ratio": 1.18}]},
    "recovery": [{"date": "...", "resting_hr": 48, "hrv_ms": 62, "sleep_h": 7.2}],
    "zones": {"pace": [], "hr": []}
  },
  "stand": [{"key": "fitness", "label": "Fitness", "trend": "up", "summary": "..."}],
  "details": {"insights": [], "comparisons": [], "factors": {}, "runner_type": {}},
  "glossary": {},
  "caveats": []
}
```

New rather than re-shaped:

- **`trace`** — per recent run, pace and HR downsampled to at most
  `cfg.dashboard_trace_points` (proposed 300) by time-bucketed means, read
  inside `runs.run_detail_table`'s existing stream pass. 15 runs × 300 points
  × 4 series is ~18k numbers.
- **`week.volume.done_km`** — kilometres run so far in the current plan week,
  so the target can be drawn as progress. Measured, not planned.
- **`week.run_days` / `week.schedule`** — Finding 4.
- **`trends.recovery`** — wellness is exported and loaded, but only resting HR
  reached the report. Resting HR, HRV and sleep are the three a runner can act
  on; plotted descriptively, no new science.
- **`glossary`** — only the `Term`s referenced somewhere in the payload, so
  every label carries its hover gloss and "which way is better".

The race payload mirrors `RacePlan`: the prediction with its range and tier,
the goal assessment, the fan chart's per-week `{date, mid, lo, hi}`, the block
weeks, every member with its `unavailable_reason`, and the components behind
"why this is not the calculator time" — all with their tiers, as the race-layer
conventions require.

### JSON-safety is enforced at the producer

`build_dashboard` converts every pandas/numpy value (Timestamps, `np.float64`,
NaN → `null`) before returning. A test round-trips every fixture through
`json.dumps(..., allow_nan=False)`. This moves the "a job's result must be
JSON-safe" gotcha upstream to where the frames are, and the `/api/job` result
can simply carry the payload.

## Finding 4: putting the week onto days

The current plan is a menu (*one threshold session, one long run, three easy,
38 km*), but a runner reads the week as days. Placing the menu on a calendar is
a real decision, so it belongs in `plan.py`, not the page.

### Which days: habit by default, the user's choice when they make one

`plan.week_schedule(plan, detail, today, run_days=None, cfg=DEFAULTS) ->
list[ScheduledDay]`.

- **`run_days=None` (the default): habit.** The athlete's own run days come
  from `raceplan.weekday_volume_shares` over `cfg.race_volume_window_weeks`
  (already measured; reused). The number of days taken is the plan's session
  count, choosing the weekdays with the highest share.
- **`run_days` given: the user's choice.** A set of weekdays, plus an optional
  long-run day, chosen in Settings. A user choice wins over habit. Distance is
  still split by habit where habit exists, and evenly otherwise.
- `run_days` is a **function argument, not an `AnalysisConfig` field**. It is
  the user's schedule, not a science constant — the same rule that keeps race
  dates out of config. It is stored in `settings.json` (already under
  `tasks.erase`) as `run_days: list[str] | null` and `long_run_day: str |
  null`. `null` means "use habit", and the payload's `run_days.source` says
  which one was used (`habit` or `chosen`), so the screen can say "Based on
  the days you usually run — change".
- If the user picks fewer days than the plan has sessions, the schedule does
  not silently drop sessions. It merges easy runs first, then reports the
  shortfall in a sentence ("4 sessions on 3 days: the two easy runs are
  combined").

### How sessions are placed

- **Long run** on `long_run_day` if chosen, else the day with the largest
  habitual volume share.
- **Quality sessions** are not placed on the day before or after the long run
  or another quality session (the hard/easy alternation principle). This needs
  a config field, `plan_min_hard_gap_days` = 2: never two hard days in a row,
  at least one easy or rest day between. Citation: Seiler, Haugen & Kuffel,
  *Autonomic recovery after exercise in trained athletes: intensity and
  duration effects*, Med Sci Sports Exerc 39(8):1366-73, 2007 (recovery is
  substantially delayed after sessions above the second ventilatory threshold
  compared with sessions below the first), and Daniels, *Daniels' Running
  Formula* (3rd ed., Human Kinetics, 2014), which separates quality days with
  easy days. The long run counts as a hard day for spacing. If the chosen days make the gap impossible,
  the closest legal placement is used and the conflict is stated, not hidden.
- **Easy runs** fill the remaining days.
- **Degrades to nothing:** with no user choice and less than
  `cfg.race_volume_window_weeks` of history, the schedule is empty and the page
  shows the session menu without days. Same "derived, never prescribed from
  thin air" rule as the rest of `plan.py`.

## Finding 5: generation is automatic, and the job model already allows it

There is no Analyse button. Two triggers replace it:

1. **After a sync.** The sync job's task becomes *pull → analyse → re-project
   the saved race (if any)*, logging each stage in the same job log. It is one
   job, so the one-job-at-a-time invariant holds and nothing can interleave
   between the pull and the analysis. The job keeps `kind == SYNC`, so the MFA
   gate and the displacement rule apply exactly as today. A failed pull still
   analyses what is on disk, and says so.
2. **When the dashboard is stale.** `GET /api/dashboard` compares the
   payload's `generated_at` against the newest CSV mtime, the `settings.json`
   mtime and the running build's `schema_version`. If any is newer, it starts
   an `analyze` job and returns the stale payload with `"refreshing": true`.
   The page shows it dimmed and swaps it in when the job finishes. First launch
   with data but no dashboard takes the same path, with a skeleton instead of
   stale data. Changing age, sex or run days in Settings therefore rebuilds the
   dashboard on its own.

**Race parameters persist.** The last-submitted race input is saved to
`~/.not-a-runner/race.json`, which is added to `tasks.erase` in the same
change. The race tab re-projects on new data without being asked; editing the
race is an explicit re-project.

**No background sync.** Nothing runs unless the app is open and the user
presses Sync (or ⌘R). No timer, no login item, no launch agent.

## Finding 6: the screens

### Window and navigation

One `pywebview` window, minimum 1100×720, with a macOS-style **sidebar**:

```
┌──────────────┬─────────────────────────────────────────────────────────┐
│ ● ● ●        │  Today                         Synced 07:02 · [⟳ Sync]  │
│              ├─────────────────────────────────────────────────────────┤
│ ◉ Today      │                                                         │
│ ○ Runs       │                    (main content)                       │
│ ○ Trends     │                                                         │
│ ○ Race       │                                                         │
│ ─────────    │                                                         │
│ ○ Details    │                                                         │
│ ○ Settings   │                                                         │
└──────────────┴─────────────────────────────────────────────────────────┘
```

- **Sync** is in the toolbar on every screen, also bound to ⌘R and *File ▸
  Sync from Garmin*. While running it becomes a progress pill naming the stage
  ("Fetching runs… 12 new", "Reading your runs…", "Updating race
  projection…"); clicking it opens the job log in a sheet. The MFA prompt is a
  modal sheet, gated on `job.kind === 'sync'` as today.
- **Settings** holds: data folder, age/sex, run days, Garmin account, export,
  archive and erase. The old *Files* and *Privacy* tabs are folded in.
- First launch with no data shows a single onboarding card: Garmin sign-in,
  age/sex, then Sync.

### Today (the main screen)

Top to bottom, it answers: *what should I do this week, what did my runs say,
what should I change.*

```
┌─────────────────────────────────────────────────────────────────────────┐
│  HOLD THIS WEEK                                  ◔ 12 / 38 km           │
│  Load jumped 30% last week; let it settle.      ▕████░░░░░░░░▏ easy 80% │
├─────────────────────────────────────────────────────────────────────────┤
│  Mon   Tue      Wed   Thu         Fri   Sat   Sun        your usual days│
│  rest  Easy 8   rest  Threshold   rest  Easy  Long 16          change › │
│        5:40/km        4:35/km x20′        6    5:50/km                  │
├──────────────────────────────┬──────────────────────────────────────────┤
│  NEXT RUN                    │  CHANGE THIS WEEK                        │
│  Easy run, about 8 km        │  1 Slow easy runs by ~20 s/km            │
│  5:40–6:10/km · HR < 148     │  2 Finish the long run, don't fade       │
│  Why: two hard days behind   │  3 Add strides to one easy run           │
├──────────────────────────────┴──────────────────────────────────────────┤
│  WHAT YOUR RECENT RUNS SAID                                    See all →│
│  ● Sat  Long easy 16.1 km   Long run held together        ↑ 2% form     │
│  ● Thu  Hard 9.8 km         Threshold went too hard       → slow rep 1  │
│  ● Tue  Easy 8.0 km         Easy run drifted to steady    → slow 15 s   │
│  ...                                                                    │
├─────────────────────────────────────────────────────────────────────────┤
│  WHERE YOU STAND   Fitness ↑   Load ↑ high   Recovery →   Easy share ↓  │
└─────────────────────────────────────────────────────────────────────────┘
```

- **Stance banner**, coloured by tier. The ring fills `done_km` against
  `target_km`; the bar is the easy/quality split target against what has been
  run this week so far.
- **Week strip** from `week.schedule`. Each day opens the session's full
  prescription and what it is for. Today is outlined; past days show what was
  actually run, with a tick or the run's tier colour. The strip's corner says
  where the days came from ("your usual days" / "your chosen days") and links
  to the run-day picker.
- **Next run** — the one thing to do next.
- **Change this week** — the ≤ 3 merged suggestions; each expands to its
  "because" line and links to the runs behind it.
- **Recent runs** — the most-read section, moved up and made visual: tier dot,
  session, distance, verdict, then the advice or the form arrow, and a
  miniature zone bar. Clicking a row opens the run in *Runs*.
- **Where you stand** — four plain-word chips (fitness trend, training load,
  recovery, easy share). Each shows a sentence on hover and links to its chart
  in *Trends*.

### Runs

List and detail side by side. Left: every run, filterable by session type and
tier. Right, for the selected run:

- the verdict, summary and advice;
- an **interactive pace + HR trace**: a shared x-axis (time or distance
  toggle), a crosshair with a readout at the cursor, and the pace-zone bands
  shaded behind the pace line so "drifted into steady" is visible;
- a zone-time bar;
- the metrics (GAP, EF, decoupling, HR drift, TRIMP), each with its glossary
  hover;
- a dot plot against the last N runs of the same session type.

### Trends

Interactive charts sharing one **range selector** (4 wk · 12 wk · 6 mo · 1 yr ·
All) and a linked hover: hovering a date highlights it in every chart.

| Chart | Data | Title |
|---|---|---|
| Weekly distance stacked easy/moderate/hard (ordinal blue ramp), current week's target as a ghost bar | `trends.weekly` | "How much, and how hard" |
| Fitness score with a 5-run rolling line | `trends.fitness` | "Are you getting fitter?" |
| Training load: acute vs chronic, safe ratio band shaded, tier badge | `trends.load` | "Is the load ramping safely?" |
| Resting HR, HRV, sleep as small multiples on one x-axis | `trends.recovery` | "Are you recovering?" |
| Pace zones as a horizontal ruler, recent runs' paces as dots | `trends.zones` | "Where your runs land" |

Each chart has a **Table** toggle that swaps it for its data, so no value is
reachable only by hovering. Contested metrics print their confidence tier in
the chart header.

### Race

- **Headline:** the predicted time large, its range as a bar beneath with the
  goal marked on it, and the tier as a badge. "On track / within reach / out
  of reach" in words from `GoalAssessment`.
- **Fan chart:** projected race time by week to race day with its band.
  Dragging the week marker shows that week's plan (volume, sessions, projected
  zones) in a side panel.
- **Block timeline:** plan weeks as a horizontal timeline, phases coloured,
  away windows hatched. Away windows are added by dragging across the
  timeline, not typed as date strings.
- **"Why not the calculator time":** a waterfall (calculator time → endurance
  index → durability → readiness → prediction), each step labelled with its
  sentence, with the "this is the app's own model, not a fitted one"
  disclaimer beside it.
- **Models:** the five members as a dot-and-whisker plot; unavailable members
  listed with their reason.
- The race inputs are a compact editable header ("Half marathon · 13 Dec ·
  goal 1:35:00 · ✎") instead of a form.

### Details

Everything the main screens leave out — moved here, not dropped: every insight
with tier and confidence; "How you compare" percentile strips with their
direction verdicts and cohort caveats; factor attribution with its caveat;
runner type / critical speed with its tier; the full glossary; all caveats.
Folded sections, searchable.

## Finding 7: charts without a charting library

The CSP is `default-src 'none'` with scripts from `'self'` only. A third-party
library would have to be vendored. More importantly, `svgcharts.py` already
encodes the mark specs, colour rules and edge cases (zero clamp, hit-target
thinning, `nice_ticks`), and those decisions should move rather than be
re-expressed in someone else's config.

**Decision:** port them to a hand-written SVG chart module, `charts.js` (~600
lines): `lineChart`, `stackedColumns`, `bandChart`, `zoneBar`, `fanChart`,
`waterfall`, `dotWhisker`, `percentileStrip`, with a shared crosshair and
tooltip. Same rules as before:

- colours only via CSS custom properties, so light/dark follows the system
  appearance;
- non-negative scales clamp at zero; ticks use the nice-number rule;
- ordinal ramps for ordered categories, categorical slots only for unordered
  ones.

`svgcharts.py` is then deleted (Finding 8); `charts.js` becomes the only
chart code. If hand-built charts prove too costly, the fallback is vendoring
uPlot (~50 KB, MIT, no dependencies) at `/vendor/uplot.js`, which fits the CSP
unchanged.

## Finding 8: what is deleted, and how export survives

### Deleted

With the app as the only consumer, the following go, together with their
tests:

| Removed | Was |
|---|---|
| `running_analysis/html_report.py` | `report.html` writer (CSS, cards, tables, tiles) |
| `running_analysis/race_html.py` | `race_report.html` writer |
| `running_analysis/reports.py` | `report.md` / `race_report.md` and the companion CSVs |
| `running_analysis/charts.py` | matplotlib PNG chart |
| `running_analysis/svgcharts.py` | server-side SVG (ported to `charts.js`) |
| `matplotlib` | runtime dependency, needed only by `charts.py` |
| `runner_app/ui.py` | page/style/script as Python strings (→ `web/`) |
| `/report/{which}`, `/download/{name}` routes | serving the old reports and CSVs |
| `test_race_cli`'s byte-identical `report.*` snapshot | protected an output that no longer exists |

The CLAUDE.md rules that existed for those files — "`report.html` stays
self-contained", the report section order, "every chart has a table twin" as
an HTML table, the markdown twin — are **rewritten for the dashboard**, not
kept. The rules that are about honesty rather than format carry over
unchanged: tiers travel with contested metrics, no prediction without its
range, every member says why it is unavailable, every printed metric has a
glossary term with a direction, and percentiles always come with their
direction.

### The CLIs

- `garmin-export` stays. It is independent of any report format and useful for
  debugging a sync.
- `running-analysis analyze` / `race` stay as developer tools that write
  `dashboard.json` / `race_dashboard.json` and print a one-line summary. They
  no longer produce anything meant for reading.
- The `app` optional extra is dissolved: the app is the product, so
  `fastapi`, `uvicorn`, `keyring` and `pywebview` move into `[project]
  dependencies`. The "keep the base list tight for script users" rationale no
  longer applies.

### HTML export, without a second renderer

Export is a **snapshot of the dashboard**, built from the same files the app
serves rather than by a separate writer:

`tasks.export_html(settings, which) -> Path` writes one self-contained file to
`~/Downloads` (via a save dialog in the window) containing:

- `app.css` inlined in `<style>`;
- `charts.js` and a read-only `render.js` inlined in `<script>`;
- the payload inlined in `<script type="application/json" id="payload">`.

Opened in any browser, it renders the same Today / Trends / Race / Details
views, interactive and offline, with the Sync and edit controls removed. This
works because the page's rendering is already a function of the payload. It
is not round-about: one function, ~40 lines, and no second set of layout code
to drift. The exported file is not served by the app, so the app's CSP does
not apply to it. It makes no network requests.

To keep this cheap, the page script is split in two: `render.js` (pure: payload
→ DOM, no `fetch`, no token) and `app.js` (fetching, polling, jobs, settings,
and wiring buttons). Only `render.js` goes into an export, so a session token
can never end up in an exported file. A test asserts this.

## Finding 9: the page as package data

The page, stylesheet and scripts move to `src/runner_app/web/`:
`index.html`, `app.css`, `charts.js`, `render.js`, `app.js`. They are read with
`importlib.resources` and served from cookie-gated routes. The session token is
substituted into `app.js` at serve time by replacing a single placeholder.
`uv_build` includes non-Python files under `module-root`; the packaging check
(`uv build` + installing the wheel into a throwaway venv) must confirm `web/`
is present.

## Finding 10: the window, and running it yourself

### The window

`runner_app/window.py`:

- starts uvicorn on a daemon thread (same `free_port`, same loopback refusal)
  and waits for it to accept connections;
- opens `webview.create_window(title='not a runner', url=<tokened URL>)` with
  a native menu: Sync (⌘R), Settings (⌘,), Export…, Quit (⌘Q);
- shuts the server down when the window closes;
- opens external links (Garmin, citations) in the default browser, never
  inside the window.

`not-a-runner` opens the window. `not-a-runner --browser` serves and prints the
URL with no window — for development, for non-Mac platforms, and for the test
suite.

### Publishing the code

The code may be published for others to run on their own machines. The app is
not shipped. That means:

- **The supported way to run it is from source:** clone, `uv sync`,
  `uv run not-a-runner`. That gives a real window on macOS (and a working
  `--browser` mode anywhere else) without any bundle.
- **Optional self-built `.app`:** `scripts/build_mac_app.sh` runs PyInstaller
  (`--windowed`) on the user's own machine and puts `Not a Runner.app` in
  `dist/`. Because the bundle is built locally, it is not quarantined and
  Gatekeeper does not block it. PyInstaller is a dev-group dependency. No
  signing, no notarisation, no release artefacts, no auto-update. Bundle
  identifier: `io.github.not-a-runner` — generic, no personal name.
- **Risk to check first:** `requires-python >= 3.14`. PyInstaller and
  `pywebview`'s pyobjc wheels must support 3.14 when this is built. Test that
  before the bundle step is scheduled; running from source does not depend on
  it.
- **Before the repository goes public** (a checklist, not code):
  - add a `README.md` (what it does, the privacy model in two paragraphs,
    setup, the Garmin-terms caveat) and a `LICENSE`;
  - confirm `data/`, `.env`, `.sync_state.json` and `~/.garmin_export` never
    appear in history (`git log --all -- data .env`);
  - say plainly that it relies on the unofficial `garminconnect` library and
    may break when Garmin changes its sign-in.
- The no-hosted-mode rule is unchanged and is the reason this model works:
  everyone who runs it keeps their own password and health data on their own
  machine.

## What changes where

| Package | Change |
|---|---|
| `running_analysis` | **New** `dashboard.py`. **Reshaped** `RunReadout`, `WeekPlan`, `Insight` (primary `summary` field; trimmed long prose). **New** `plan.week_schedule` + `ScheduledDay` (with a `run_days` argument). **New** config fields: `dashboard_trace_points`, `dashboard_max_changes` (3), `plan_min_hard_gap_days` (cited). `runs.run_detail_table` returns downsampled traces. `cli.run_analysis` / `run_race` return the payload and write the JSON. **Deleted:** `html_report.py`, `race_html.py`, `reports.py`, `charts.py`, `svgcharts.py`. |
| `runner_app` | `tasks.py`: sync chains analyse + race; `dashboard()` / `race_dashboard()` readers with the staleness check; `export_html`; race params persisted; `erase` gains `race.json`. `paths.Settings` gains `run_days` / `long_run_day`. `server.py`: `GET /api/dashboard`, `GET /api/race/dashboard`, `POST /api/export`, static routes for `web/`; `/api/analyze` kept for the staleness trigger only; report/download routes removed. `ui.py` → `web/`. **New** `window.py`. `cli.py`: window by default, `--browser`. |
| `garmin_export` | None. |
| `pyproject.toml` | `matplotlib` removed; `fastapi`, `uvicorn`, `keyring`, `pywebview` move to base dependencies; `app` extra removed; PyInstaller in the dev group. |
| Repo | `README.md`, `LICENSE`, `scripts/build_mac_app.sh`; `CLAUDE.md` rewritten for the new module maps and conventions. |

## Tests

- **Payload:** built from the existing analysis fixtures. Schema keys present;
  `json.dumps(allow_nan=False)` succeeds; every contested metric carries its
  tier; no main-screen sentence exceeds 25 words; no banned jargon in `week.*`
  or `recent_runs[*].verdict/summary/advice`; `changes` has ≤ 3 entries and no
  duplicates.
- **`week_schedule`:**
  - habit: long run on the highest-share day; no two quality days adjacent;
    total ≈ `volume_km`; empty on thin history;
  - chosen: only chosen days used; `long_run_day` honoured; too few days merges
    easy runs and states it; `run_days.source` reflects which was used.
- **Auto-generation:** a sync runs pull → analyse → race as one job; a stale
  dashboard triggers an `analyze` job from `GET /api/dashboard` and a fresh one
  does not; changing run days marks the dashboard stale; a failed pull still
  analyses.
- **Export:** the file parses as HTML, contains the payload and `render.js`,
  and contains neither `app.js` nor the session token nor any `http(s)://`
  `src`/`href` pointing off the file.
- **Page ↔ payload contract:** extend `test_ui.py`. Every `$('id')` exists in
  `index.html` (as today), *and* every payload key path that `render.js` reads
  exists in a fixture payload. This stands in for having no browser in the
  suite.
- **Window:** `window.py` is not exercised under pytest (no display). The
  server it starts is the same `create_app` that the real-HTTP suite covers,
  launched with `--browser`.
- **Unchanged:** all security tests, all export tests, all metric/plan/race
  science tests.
- **Deleted with their modules:** `test_html_report`, `test_reports`,
  `test_charts`, `test_race_report`, `test_svgcharts` (ported tick cases move to
  a `nice_ticks` table checked by the payload tests), and the report snapshot
  in `test_race_cli`.

## Delivery plan

Each phase leaves the app working.

1. **Data contract.** `dashboard.py`, the reshaped dataclasses, traces, JSON
   outputs. The old reports still exist during this phase only so the payload
   can be checked against them on real data.
2. **New UI in the browser shell.** `web/`, sidebar, Today, Runs, Trends, Race,
   Details, Settings, `charts.js` / `render.js` / `app.js`.
3. **Auto-generation and settings.** Sync chain, staleness check, persisted
   race params, run-day picker. The Analyse button disappears.
4. **Migration cut-over.** Delete the report writers, `svgcharts.py`,
   `charts.py`, matplotlib, the old routes and their tests; add `export_html`;
   dissolve the `app` extra; rewrite `CLAUDE.md`.
5. **Week schedule.** `plan.week_schedule` once `plan_min_hard_gap_days` has
   its citation; the week strip on Today. Before then, Today shows the session
   menu without days.
6. **Window.** `pywebview`, native menu, `--browser`.
7. **Publishing readiness.** README, LICENSE, history check, optional
   `build_mac_app.sh` after the Python 3.14 check.

## Out of scope

- Background or scheduled sync of any kind.
- Signed, notarised or distributed builds; auto-update.
- Any hosted, shared or multi-user mode.
- Non-Mac windowing. `--browser` works everywhere; a native window elsewhere is
  whatever `pywebview` gives for free, untested.

## What this design must not do

- Move any interpretation, threshold or formatting into `runner_app`.
- Weaken any of the four loopback defences because "it's a native window now".
- Drop a caveat, tier or unavailable-reason from the data. The main screen may
  *place* it behind a click; it may never omit it.
- Put a session token, or anything else from `app.js`, into an exported file.
