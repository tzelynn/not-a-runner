# not-a-runner

One installable distribution, two packages:

| Package | Command | What it does |
|---------|---------|--------------|
| `garmin_export` | `garmin-export` | Pulls your Garmin Connect history into clean, stable-schema CSVs. Re-runnable and incremental: the first run backfills history, later runs fetch only what's new. |
| `running_analysis` | `running-analysis` | Reads those CSVs and produces a training-analysis report that opens with the week to run — a build/hold/ease stance, volume and intensity targets, the session menu in your own pace zones and the next run — then the evidence for it: ranked insights with actions, athlete profile and zones, a calibrated per-run performance index, training load, progression, factor attribution, comparisons against published population distributions, and charts. It writes a standalone `report.html` plus a plain-text `report.md` twin. |

## Setup

The project is managed with [uv](https://docs.astral.sh/uv/). Install it first
(`brew install uv`, or `curl -LsSf https://astral.sh/uv/install.sh | sh`), then
from a checkout:

```bash
uv sync                   # creates .venv/ (Python 3.14) and installs everything
cp .env.example .env      # then edit with your Garmin Connect email/password
```

`uv sync` installs the pinned dependencies from `uv.lock` plus the project
itself in editable mode, and fetches Python 3.14 if you don't have it. Both
console scripts land in `.venv/bin/`.

Add or change dependencies with `uv add <pkg>` / `uv add --dev <pkg>` — never by
hand-editing `uv.lock`.

To install it as a tool rather than work on it:

```bash
uv tool install .                 # from a checkout
uv tool install not-a-runner      # from a built wheel or an index
```

## Run

`uv run` executes inside the project environment, syncing it first if it's stale:

```bash
uv run garmin-export pull        # export your Garmin history to CSVs
uv run running-analysis analyze  # build the report from those CSVs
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

Recent runs are read rather than tabulated. Each one is named by session type
(easy, long easy, steady, hard), judged against what that kind of session asks
for, placed against your own recent form for the effort it cost, and given the
one change that would improve the next one — with the underlying GAP, EF,
decoupling, performance index and TRIMP kept one click away rather than in
front of you. A run whose stream can't support the reading says so instead of
receiving a verdict.

Implemented and tested but not yet wired into the report: per-lap split
analysis (`load_splits`), the per-sample grade-adjustment series
(`gap.gap_series`, `gap.grade_adjust_factor`), and `zones.velocity_at_vdot`.
Splits are exported but nothing reads them yet.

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
- `temperature_c`, `avg_stride_length_cm` and `split_type` are provisional
  export fields, not yet validated against a real account.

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

Analysis, by contrast, is stateless: it re-reads everything and rewrites
`data/analysis/` on each run.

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
`N runs, M scored, K errors` when it finishes.

## Layout

```
src/garmin_export/      # export pipeline  -> garmin-export
src/running_analysis/   # analysis layer   -> running-analysis
tests/                  # mirrors garmin_export
tests/analysis/         # mirrors running_analysis
docs/superpowers/       # design specs and implementation plans
```

The two packages share no code — `running_analysis` reads the CSVs rather than
importing `garmin_export`, so the CSV schema is the only interface between them.

## Development

```bash
uv run pytest -q            # test suite (236 tests: 36 export + 200 analysis)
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
