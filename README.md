# not-a-runner

One installable distribution, three packages:

| Package | Command | What it does |
|---------|---------|--------------|
| `runner_app` | `not-a-runner` | **The app.** A private, local-first front end for the other two: one page that syncs, analyses, projects a race and opens the reports. It listens on `127.0.0.1` only — nothing is uploaded, and your Garmin password goes to your operating system's keychain rather than a file. Start here unless you like flags. |
| `garmin_export` | `garmin-export` | Pulls your Garmin Connect history into clean, stable-schema CSVs. Re-runnable and incremental: the first run backfills history, later runs fetch only what's new. |
| `running_analysis` | `running-analysis` | Reads those CSVs and produces a training-analysis report that opens with the week to run — a build/hold/ease stance, volume and intensity targets, the session menu in your own pace zones and the next run — then the evidence for it: ranked insights with actions, athlete profile and zones, a calibrated per-run performance index, training load, progression, factor attribution, comparisons against published population distributions, and charts. It writes a standalone `report.html` plus a plain-text `report.md` twin. A second subcommand, `race`, projects a finish time for a race you have on the calendar and builds the training block to it. |

## Setup

The project is managed with [uv](https://docs.astral.sh/uv/). Install it first
(`brew install uv`, or `curl -LsSf https://astral.sh/uv/install.sh | sh`), then
from a checkout:

```bash
uv sync --extra app       # creates .venv/ (Python 3.14) and installs everything
```

`uv sync` installs the pinned dependencies from `uv.lock` plus the project
itself in editable mode, and fetches Python 3.14 if you don't have it. All three
console scripts land in `.venv/bin/`.

`--extra app` adds the app's own dependencies (`fastapi`, `uvicorn`,
`keyring`). Leave it off if you only want the two command-line tools and would
rather not install a web server — but the test suite needs it.

If you use the command-line tools rather than the app, put your credentials in a
`.env` file (`cp .env.example .env`, then edit). The app doesn't need one: it
asks for the password once and stores it in your OS keychain.

Add or change dependencies with `uv add <pkg>` / `uv add --optional app <pkg>` /
`uv add --dev <pkg>` — never by hand-editing `uv.lock`.

To install it as a tool rather than work on it:

```bash
uv tool install .                 # from a checkout
uv tool install not-a-runner      # from a built wheel or an index
```

## Run

`uv run` executes inside the project environment, syncing it first if it's stale:

```bash
uv run not-a-runner              # open the app — everything below, with buttons

uv run garmin-export pull        # export your Garmin history to CSVs
uv run running-analysis analyze  # build the training report from those CSVs

# and, if you have a race on the calendar:
uv run running-analysis race --race-date 2026-12-13 --race-distance half
```

The packages also run as modules (`uv run python -m garmin_export pull`,
`uv run python -m running_analysis analyze`), and the console scripts work
straight off the venv if you'd rather skip `uv run`:
`.venv/bin/garmin-export pull`.

- **First run:** logs into Garmin Connect (enter the MFA code when prompted) and
  pulls your history. The session token is cached under `~/.garmin_export/`, so
  you enter the MFA code only once.
- **Later runs:** reuse the cached session and fetch only new activities and
  wellness days.

## The app

```bash
uv run not-a-runner
```

It prints an address and opens your browser at it:

```
not a runner is running on this machine only.
  http://127.0.0.1:8765/?token=EXAMPLE-one-off-key-regenerated-every-start
The address carries a one-off key; it changes every time you start.
Press Ctrl-C to stop.
```

Five tabs: **Dashboard** (what you have, and the two buttons that sync it and
read it), **Race** (the race form, including periods you already know you'll be
away), **Files** (every CSV the analysis wrote), **Settings** (age, sex, data
directory, Garmin sign-in) and **Privacy** (where your data goes, a zip of all
of it, and a button that erases the lot).

Flags: `--port` (default 8765; the next free one is used if that's busy),
`--no-browser` to print the address instead of opening it, and `--host`, which
accepts loopback addresses and refuses anything else.

### Why it's an app you run, not a website you visit

Garmin Connect has no way to authorise a third party — no OAuth, no scoped
token you could grant and revoke. `garminconnect` signs in the way a browser
does: your e-mail, your password, and an MFA code. A hosted version of this
would therefore have to hold **your actual Garmin password**, next to your
heart rate, HRV, sleep, stress and the GPS trace of every run — which, over a
month of morning runs, is your home address. That's special-category data under
the GDPR and notifiable under Singapore's PDPA, and no amount of care makes a
shared server the right place for it.

So there isn't one. The app runs on your machine, talks to Garmin as you, and
writes to your disk.

What that means concretely:

- **It listens on the loopback interface only.** Nothing outside your machine
  can reach it. Passing a routable `--host` is refused rather than obeyed.
- **The address carries a one-off key**, regenerated every start, which moves
  into a `HttpOnly`, `SameSite=strict` cookie and out of the address bar. Other
  programs on your machine can't drive the app just by guessing the port.
- **A hostile web page can't reach it either.** Requests must name a loopback
  host — which is what defeats DNS rebinding — and anything that changes state
  must carry the session key in a header, which a cross-site form cannot set.
- **One outbound destination: Garmin.** No analytics, no error reporting, no
  update check, no fonts or scripts from a CDN. The pages are served with
  `default-src 'none'`, so they cannot make a request off your machine even by
  accident.
- **Your password goes to your OS keychain** (Keychain Access, Secret Service,
  Credential Locker), never to a file the app controls. If there's no keychain
  available it refuses to store it rather than writing plaintext. The Garmin
  session token is cached in `~/.garmin_export/`, so the password is read as
  rarely as possible.
- **You can take it all with you, or destroy it.** "Download everything" is a
  zip of the export and every report. "Erase all local data" deletes the
  export, the reports, the sync watermarks, the cached Garmin tokens and — if
  you tick the box — the keychain entry. There's no copy anywhere else, because
  there's nowhere else.

The app stores its settings in `~/.not-a-runner/` (or `$NOT_A_RUNNER_HOME`).
The data directory is configurable; in a checkout that already has `data/`, it
adopts it, so the app and the command-line tools read the same history.

### `analyze` — the training report

`analyze` accepts:

| Flag | Default | Purpose |
|------|---------|---------|
| `--data-dir` | `data` | Where the export CSVs live |
| `--out-dir` | `data/analysis` | Where the report and companion CSVs are written |
| `--age` | unset | Age in years (20-79); unlocks the age-banded reference distributions |
| `--sex` | `M` | Selects the TRIMP coefficients and the sex-specific reference distributions |

`--age` and `--sex` aren't in the Garmin export, so without them the "How you
compare" section renders an empty state naming the flags, and the report adds a
caveat saying which half is missing. `--sex` alone still gets you the resting-HR
comparison, which is sex-specific only.

### `race` — project a race and build the block to it

```bash
uv run running-analysis race \
  --race-date 2026-12-13 --race-distance half \
  --goal-time 1:35:00 \
  --unavailable 2026-11-10:2026-11-24 2026-12-24:2027-01-02:0.4 \
  --age 34 --sex F
```

| Flag | Default | Purpose |
|------|---------|---------|
| `--race-date` | *required* | Race day, `YYYY-MM-DD`. Must be at least a week out |
| `--race-distance` | *required* | `5k`, `10k`, `half`, `marathon`, or an explicit distance like `15km` / `15000m` |
| `--goal-time` | unset | Target finish time, `h:mm:ss` or `mm:ss` |
| `--goal-pace` | unset | Target pace per kilometre, `m:ss`. Mutually exclusive with `--goal-time` |
| `--unavailable` | none | `START[:END][:RETAINED]` — a stretch you won't be training normally. Takes several at once, and is repeatable. `RETAINED` is the fraction of normal volume you'll still run (`0` by default, a complete break) |
| `--race-temp-c` | unset | Expected race-day temperature. Without it the prediction is stated as temperate |
| `--data-dir` | `data` | Where the export CSVs live |
| `--out-dir` | `data/analysis` | Where the race report is written |
| `--age` / `--sex` | unset / `M` | As for `analyze` |

`--unavailable` takes a single date, a range, or a range with a retained
fraction — so `--unavailable 2026-12-24:2027-01-02:0.4` means "over Christmas
I'll manage about 40% of normal volume".

Declare as many periods as you need, either after one flag or across repeated
ones — these are the same block:

```bash
--unavailable 2026-10-12:2026-10-18 2026-11-23:2026-11-29:0.5
--unavailable 2026-10-12:2026-10-18 --unavailable 2026-11-23:2026-11-29:0.5
```

The block reflows around every window, the week after each one is capped rather
than resuming at full volume, and the projection accounts for the fitness every
break costs. Where declared periods overlap, the most restrictive one applies —
a fortnight at 40% containing a week you run nothing empties that week — so the
order you list them in never changes the plan.

A period with a retained fraction is training, and is planned as training: the
week keeps a session menu at its reduced volume (held to one quality session),
and it is charged only the days you are not running rather than a full week of
detraining. A complete break gets no sessions and the full cost.

`race` writes only its own four files — `race_report.html`, `race_report.md`
and two companion CSVs. `analyze`'s output is left exactly as it was, so a
runner with no race on the calendar sees nothing new.

## Export output (under `data/`)

| File | Grain | Contents |
|------|-------|----------|
| `activities.csv` | one row per run | distance, duration, pace, avg/max HR, cadence, elevation, calories, power, training effect, VO₂max, running dynamics |
| `activity_splits.csv` | one row per lap/split | per-split distance, pace, HR, cadence, elevation, power — for interval/pacing analysis |
| `activity_streams/<activity_id>.csv` | one row per sample | second-by-second HR, pace, cadence, altitude, GPS, power within a single run |
| `wellness_daily.csv` | one row per day | resting HR, sleep stages + score, stress, body battery, HRV, steps, VO₂max, weight |

Columns Garmin doesn't return for a given row are left blank, so the schema is
stable across runs and loads cleanly into pandas.

## Analysis output (under `data/analysis/`)

| File | Contents |
|------|----------|
| `report.html` | **The report to read.** Self-contained, and ordered the way you need it: the week to run, the numbers that decided it, the findings that ask for a change, your recent runs read in plain language, and the paces to run them at — then, folded away, performance/load/intensity charts (inline SVG, light + dark), how you compare to published distributions (each with its favourable direction and what moves it), factor rankings, a glossary of every term, and caveats |
| `report.md` | The plain-text twin — the same content and order as pipe tables, linking to the HTML |
| `run_detail.csv` | One row per run: GAP, performance index, TRIMP, efficiency factor, decoupling, HR drift, pacing strategy, seconds in each HR zone |
| `weekly_summary.csv` | Per week: runs, distance, time, TRIMP, and intensity mix |
| `factor_importances.csv` | Per-feature elastic-net coefficient and permutation importance |
| `progression_perf_trend.csv` | Per-run performance index over time, with a 5-run rolling mean |
| `progression_pace_duration_curve.csv` | Best speed at each standard distance (1k, 3k, 5k, 10k, HM, M) |
| `training_load_daily_load.csv` | Daily TRIMP, calendar-dense (rest days are zeros) |
| `training_load_acwr.csv` | EWMA acute and chronic load, and their ratio |
| `training_load_fitness_fatigue.csv` | Banister fitness, fatigue, and modelled performance |
| `perf_trend.png` | Performance index over time (used by the markdown report) |

Written by `race` only, alongside the above:

| File | Contents |
|------|----------|
| `race_report.html` | **The race report.** Predicted finish time with its range, why it is not the time a VDOT calculator gives — your endurance index against the one the tables assume, your measured durability, and what your volume and longest run support — whether your goal is on and what would change it, the week-by-week route to race day with a projection fan chart — then, folded away, the block week by week with paces, the five models behind the prediction with how far each had to extrapolate, the glossary and the caveats |
| `race_report.md` | The plain-text twin |
| `race_projection.csv` | Per week: phase, volume, easy/quality split, planned TRIMP, projected fitness with its band, and the predicted time with its range |
| `race_block.csv` | Per week: every session, how many, and what to run it at |

`report.html` makes no external requests — the CSS and every chart are inline,
so it opens straight off disk and can be mailed as a single file. Every chart
has a table twin: no value is reachable only by hovering.

### What the analysis computes

Every metric is a published method, and every constant is a cited default in
`running_analysis/config.py` — overridable via
`dataclasses.replace(DEFAULTS, field=value)`.

| Area | Method | Notes |
|------|--------|-------|
| Grade-adjusted pace | Minetti 2002 cost-of-running polynomial | Altitude is rolling-median smoothed; grade clamped to ±45% |
| Temperature | El Helou 2012 / Ely 2007, local linear approximation | Slowdown accrues only above ~10 °C |
| Fitness (VDOT) | Daniels–Gilbert | From your best effort ≥ 1500 m |
| Zones | %HR-reserve Z1–Z5, plus Daniels E/M/T/I/R paces | Needs both HRmax and HRrest |
| Performance index | Grade- and temperature-neutralized speed per fraction of HR reserve | The headline per-run number: same effort, faster ⇒ higher |
| Training load | Banister TRIMP from the HR stream | Sex-specific exponential coefficients |
| Load balance | ACWR (EWMA) and Banister fitness-fatigue | See confidence tiers below |
| Runner type | Critical speed / D' from a linear distance–time fit | Speed- vs. endurance-leaning, or `unclassified` when the fitted efforts weren't maximal |
| Factor attribution | Elastic net over time-series CV + permutation importance | Which wellness metrics track your good days |
| Durability | Aerobic decoupling and HR drift | First vs. second half of a run, split by elapsed time |
| Economy | Efficiency factor (flat-equivalent m/min per bpm) | Trends better than it compares between people |
| Pacing | Negative / even / positive splits | Per run, from the stream |
| Population comparison | Kaminsky 2015 (FRIEND) VO₂max, Tanaka 2001 HRmax, Quer 2020 resting HR | Percentiles for your age band and sex — the only place you're compared to anyone else |
| Best-effort curve | Fastest rolling effort at each of a set of durations, found inside the streams | A 5×1000 m session holds five near-maximal reps that vanish when the run is averaged whole |
| Fitness trajectory | %HR-reserve ≈ %VO₂-reserve (Swain & Leutholtz 1997), through Daniels' oxygen-cost curve | Turns nearly every HR-equipped run into one VDOT observation, anchored to your best maximal effort |
| Race projection | Banister impulse-response fitted to your own history, rolled forward over the planned block | Validated out-of-sample; falls back to a damped trend, then to holding flat |
| Detraining | Mujika & Padilla 2000, two-phase | 4–7% of VO₂max over two to three weeks off; caps every projection tier |
| Race time | Ensemble of Daniels–Gilbert VDOT, an individualised Riegel exponent, critical speed, and Tanda 2011 for the marathon | Combined by confidence; disagreement between them widens the reported range |
| Taper | Bosquet 2007 meta-analysis | Two weeks, volume down 41–60%, intensity and frequency unchanged |

The report leads with a plan rather than a dashboard. `plan.py` collapses the
metrics into one decision for the coming week — whether to build, hold or ease
off and why, a volume target and its 80/20 easy/quality split, a session menu
sized from how often you actually run and priced in your own pace zones, the
single next run, and the changes your recent runs asked for. It measures
nothing new and invents nothing: a stance the numbers can't decide is `hold`, a
week with no complete history gets no target, and sessions print without paces
rather than fabricating zones. Everything after it is the evidence for it.

Everything the report prints in numbers, it also explains in words. The
insights layer turns the metrics into ranked findings — each with a title, a
detail, an action, a status tier (`good` / `warning` / `critical` / `neutral`)
and a confidence — covering form, ACWR, performance trend, volume, intensity
distribution, easy-pace discipline, durability, efficiency, pacing, heat
response, resting HR, runner type and the factor ranking. A finding the data
can't support is omitted rather than softened.

Every metric the report prints also has a glossary entry: units, a hover gloss
at the point of use, a full definition, which way is the better way for the
number to move, what actually moves it, the published reference range where the
literature has one, and a citation. `reference` being absent means the
literature publishes no threshold — not that one was forgotten. Direction is
four-state, so a metric with a target range (ACWR, easy share) is never
labelled "higher is better", and a metric that is a dose, a position or plain
individual variation (TRIMP, percentile, max heart rate) says there is nothing
to chase.

A race projection is a projection *of a plan*, not of a vague trajectory.
`race` builds the block first — phases counted back from race day, weekly
volume ramping no faster than the 10% rule against the highest week so far, a
two-week taper — then converts those planned kilometres into planned training
load using *your own* measured cost per kilometre, and rolls the fitness model
forward over it. Change the plan and the predicted time changes. Sessions are
priced in the pace zones of the fitness each week is projected to have, not the
fitness you have today.

The predicted time itself comes from five published models rather than one,
because no single one is trustworthy across the range: Daniels' VDOT tables,
the same answer re-priced with your own fall-off with duration, a Riegel
extrapolation off your best maximal effort with the exponent fitted to your own
fade, a critical-speed fit where the distance is short enough for one, and —
for the marathon — Tanda's regression on training volume and pace. They're
combined by how confident each is, and how much they disagree widens the
reported range. A model asked to reach a long way past the effort it stands on
is trusted less than one that isn't, and each says how far it reached. Every
model that couldn't be used says why, in the report, rather than quietly
vanishing.

Then the report answers the question a calculator can't: **why this is not the
time the calculator gave you.** A VDOT table is a one-parameter model — one
number fixes your predicted time at every distance, through a fall-off with
duration that is a population average. The published spread in that fall-off is
wide (−4.07 to −9.96 %MAS per e-fold of duration, mean −6.40), and over the
distance from a seven-minute effort to a half marathon it is worth around 9% of
race pace. So the report fits *your* fall-off to *your* best-effort curve,
controlling for how hard each of those efforts was run, and says where it puts
you against the table's assumption.

Two more things no pace model can see are measured the same way. **Durability**
— after two hours of running, measured VO₂peak falls about 7% and threshold
speed about 7%, but the individual range is 0 to 16% — is read off the
heart-rate decoupling of your own long runs, and only your *departure* from
typical is priced in, because the race-fitted models already contain the typical
decline. **Readiness** prices weekly volume and longest run against the
distance, because training volume predicts race time over and above any
pace-based model. Both are reported with their components and their arithmetic,
never as a single unexplained adjustment, and the report says plainly that the
coefficients converting them into race pace are its own model rather than a
fitted one.

Recent runs are read rather than tabulated. Each one is named by session type
(easy, long easy, steady, hard), judged against what that kind of session asks
for, placed against your own recent form for the effort it cost, and given the
one change that would improve the next one — with the underlying GAP, EF,
decoupling, performance index and TRIMP kept one click away rather than in
front of you. A run whose stream can't support the reading says so instead of
receiving a verdict.

Implemented and tested but not yet wired into either report: per-lap split
analysis (`load_splits`) and the per-sample grade-adjustment series
(`gap.gap_series`, `gap.grade_adjust_factor`). Splits are exported but nothing
reads them yet.

### Confidence tiers — read these before acting on the numbers

The report ends with a caveats section, and the contested metrics carry their
tier alongside the data:

- **Factor attribution is predictive, not causal.** The sample is small and
  wellness features are confounded (a hard workout both lowers next-day HRV and
  reflects fitness). Coefficients are shrunk; treat the ranking as hypotheses.
  It's skipped entirely below 20 scored runs.
- **ACWR is exploratory.** The ratio is mathematically contested and unstable
  off a low training base.
- **Banister fitness-fatigue is descriptive only.** Its parameters are not
  identifiable at one athlete's data scale — read the shape, not the values.
- **Critical speed** reports its own confidence (`insufficient` / `low` /
  `moderate`), which depends on how many distinct maximal 2–20 min efforts your
  history contains.
- **Population comparisons describe general adults, not runners.** The
  reference cohorts are lab-tested or tracker-measured general populations, so
  each percentile carries its own cohort caveat and citation. Percentiles clamp
  to 1-99 and are flagged as extrapolated outside the published 10th-90th range,
  and max heart rate is placed positionally only — it's individual variation,
  not fitness, so its comparison makes no fitness claim in either direction. Metrics with no published distribution (performance index,
  efficiency factor, TRIMP, ACWR, decoupling) get the glossary's interpretation
  range instead of an invented percentile.
- **The race projection carries its own tier.** `modelled` means the
  impulse-response model was fitted to your history and beat predicting the
  mean out-of-sample; `trend` means it didn't, so the projection is a damped
  extrapolation of your recent form; `insufficient` means fitness is held flat.
  The tier is printed with the number, and no predicted time is ever shown
  without its range.
- **A predicted race time gets no percentile.** Age-graded tables exist, but
  none is shipped here, so it gets the glossary's interpretation instead of an
  invented placement.
- **Your endurance index carries its own tier.** `fitted` means it came from
  your own efforts; `weak` means there were barely enough of them and it is
  mostly the published average; `prior` means there were none long enough and
  the published average is all you get, in which case the endurance-corrected
  model reports itself unavailable rather than repeating Daniels' answer under a
  different name.
- **Durability and readiness are this report's own model.** The magnitudes they
  are sized against are published — Zanini 2025 and Nuuttila 2024 for the
  late-race decline, van Poppel et al. and Vickers & Vertosick 2016 for volume —
  but the coefficients turning them into a percentage of race pace are a
  modelling choice, not a fitted one. The report says so every time it prints
  them, and the total is capped at 12% either way.
- **Durability is not measured without long runs.** Fewer than three runs of an
  hour or more with a usable decoupling reading and no durability adjustment is
  made at all — which the caveats name, because over a long race that is the
  adjustment that matters most.
- **Race predictions assume a flat course in temperate conditions.** Course
  profile isn't in the export and isn't modelled; `--race-temp-c` adjusts for
  heat if you know it.
- **Predictions are only as good as your hardest effort.** Every model needs
  something maximal to anchor on. Without one the report says so explicitly and
  the range widens — a time trial or a race makes every number here firmer.
- `temperature_c`, `avg_stride_length_cm` and `split_type` are provisional
  export fields, not yet validated against a real account — and `temperature_c`
  now feeds the fitness estimate and the race-day adjustment as well as the
  performance index.

Metrics degrade rather than guess: a treadmill run with no altitude, a run with
no HR, or a profile with no observable HRmax yields `None` and that run is
skipped, instead of a fabricated number propagating through the report.

## Incremental behavior

- Watermarks are stored in `.sync_state.json` (last activity + last wellness day
  pulled).
- **Activities** always pull full history on the first run.
- **Wellness** on the first run backfills from the date of your earliest
  activity through today, so every training day has matching recovery data.
- Re-running only adds new data: activities dedupe on `activity_id`, splits on
  `(activity_id, split_index)`, wellness on `date`, and per-activity stream files
  are skipped if already present.

Analysis, by contrast, is stateless: both `analyze` and `race` re-read
everything and rewrite their own outputs on each run.

## Rate limiting & errors

Garmin throttles bulk pulls, so requests use exponential backoff on HTTP
429/5xx and a short pause between calls. A large first pull can take a while.

Each activity and each day is fetched independently: if one fails, it's logged
and the pull continues, then a summary prints (`Done: N activities, M splits,
S streams, W wellness days, K errors.`).

**Recovering detail for activities that errored.** The activity watermark
advances once a run's summary row is written, so a transient splits/stream
failure is *not* retried automatically on the next incremental run. To backfill
that missing detail, delete `.sync_state.json` and re-run — the pull is
idempotent (summaries/splits dedupe, existing stream files are skipped), so it
re-fetches only what's missing.

To force a complete re-pull from scratch, delete both `.sync_state.json` and the
`data/` directory.

**Stream resolution.** Streams are fetched at full resolution. If you ran an
earlier version that truncated long runs, delete the affected files under
`data/activity_streams/` and re-run to re-fetch them at full resolution.

The analysis pipeline is resilient the same way: training load, runner typing
and factor attribution each fail independently, are logged and counted, and the
report is still written. `analyze` prints
`N runs, M scored, K errors` when it finishes; `race` prints
`N runs read, W weeks planned, K errors`, and writes a report naming the reason
even when it can't project at all — a race in the past, or no heart-rate
reserve to derive fitness from.

## Layout

```
src/garmin_export/      # export pipeline  -> garmin-export
src/running_analysis/   # analysis layer   -> running-analysis
src/runner_app/         # the local app    -> not-a-runner
tests/                  # mirrors garmin_export
tests/analysis/         # mirrors running_analysis
tests/app/              # mirrors runner_app
docs/superpowers/       # design specs and implementation plans
```

The two CLI packages share no code — `running_analysis` reads the CSVs rather
than importing `garmin_export`, so the CSV schema is the only interface between
them. `runner_app` sits on top and calls both, but only through their public
orchestration functions: it decides nothing, so the reports it writes are
identical to the ones the commands write.

## Development

```bash
uv run pytest -q            # test suite (736: 36 export + 610 analysis + 90 app)
uv run ruff format .        # format
uv run ruff check .         # lint
uv build                    # build sdist + wheel into dist/
```

Verify a packaging change against the built wheel in a throwaway environment,
not just with `uv sync`:

```bash
uv build
uv run --isolated --no-project --with dist/not_a_runner-*.whl garmin-export --help
```
