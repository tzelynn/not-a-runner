# not-a-runner

One installable distribution, two packages:

| Package | Command | What it does |
|---------|---------|--------------|
| `garmin_export` | `garmin-export` | Pulls your Garmin Connect history into clean, stable-schema CSVs. Re-runnable and incremental: the first run backfills history, later runs fetch only what's new. |
| `running_analysis` | `running-analysis` | Reads those CSVs and produces a training-analysis report: athlete profile and zones, a calibrated per-run performance index, training load, progression, factor attribution, and charts. |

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

`analyze` accepts `--data-dir` (default `data`) and `--out-dir`
(default `data/analysis`).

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
| `report.md` | The report: runner type, athlete profile + zones, factor rankings, progression, training load, embedded chart, caveats |
| `factor_importances.csv` | Per-feature elastic-net coefficient and permutation importance |
| `progression_perf_trend.csv` | Per-run performance index over time, with a 5-run rolling mean |
| `progression_pace_duration_curve.csv` | Best speed at each standard distance (1k, 3k, 5k, 10k, HM, M) |
| `training_load_daily_load.csv` | Daily TRIMP, calendar-dense (rest days are zeros) |
| `training_load_acwr.csv` | EWMA acute and chronic load, and their ratio |
| `training_load_fitness_fatigue.csv` | Banister fitness, fatigue, and modelled performance |
| `perf_trend.png` | Performance index over time |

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
| Runner type | Critical speed / D' from a linear distance–time fit | Speed- vs. endurance-leaning |
| Factor attribution | Elastic net over time-series CV + permutation importance | Which wellness metrics track your good days |

Some metrics are also implemented and tested but not yet part of the generated
report: aerobic decoupling, efficiency factor, HR drift, and pacing strategy
(negative/even/positive splits).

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
uv run pytest -q            # test suite (88 tests)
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
