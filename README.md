# Garmin Running Analytics

A two-stage pipeline for analyzing your own running:

1. **`garmin_export`** pulls your Garmin Connect history into clean, stable-schema
   CSVs. Re-runnable and incremental: the first run backfills history, later runs
   fetch only what's new.
2. **`running_analysis`** reads those CSVs and produces a grounded analysis
   report — athlete profile, training load, a calibrated performance index,
   factor attribution, form trends, and progression over time — plus race
   predictions (`predict`) and adaptive training plans (`plan`).

The two are decoupled: the only contract between them is the CSV files. You can
run the export on its own, and re-run the analysis any time without touching
Garmin.

## Setup

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env      # then edit with your Garmin Connect email/password
```

> The dependencies are installed into a local virtualenv (`.venv/`). Run every
> command below through `.venv/bin/python`.

## Run

```bash
.venv/bin/python -m garmin_export pull
```

- **First run:** logs into Garmin Connect (enter the MFA code when prompted) and
  pulls your history. The session token is cached under `~/.garmin_export/`, so
  you enter the MFA code only once.
- **Later runs:** reuse the cached session and fetch only new activities and
  wellness days.

## Output (under `data/`)

| File | Grain | Contents |
|------|-------|----------|
| `activities.csv` | one row per run | distance, duration, pace, avg/max HR, cadence, elevation, calories, power, training effect, VO₂max, running dynamics |
| `activity_splits.csv` | one row per lap/split | per-split distance, pace, HR, cadence, elevation, power — for interval/pacing analysis |
| `activity_streams/<activity_id>.csv` | one row per sample | second-by-second HR, pace, cadence, altitude, GPS, power within a single run |
| `wellness_daily.csv` | one row per day | resting HR, sleep stages + score, stress, body battery, HRV, steps, VO₂max, weight |

Columns Garmin doesn't return for a given row are left blank, so the schema is
stable across runs and loads cleanly into pandas.

## Analyze your data

Once you've exported, turn the CSVs into an analysis report:

```bash
.venv/bin/python -m running_analysis analyze
# or point it at explicit locations:
.venv/bin/python -m running_analysis analyze --data-dir data --out-dir data/analysis
```

This reads the four CSVs (running activities only) and writes to `data/analysis/`:

- **`report.md`** — the headline report: your athlete profile (HR max/rest, VDOT,
  HR + pace training zones), a runner-type descriptor, ranked performance factors,
  progression metrics, and a training-load summary, with the science caveats spelled
  out.
- **companion CSVs** — `factor_importances.csv`, `progression_*.csv`,
  `training_load_*.csv` for your own plotting.
- **charts** — PNGs such as `perf_trend.png`, embedded in the report.

What it computes, all from published running-science formulas (each constant is
citeable and overridable in `running_analysis/config.py`):

| Metric | What it tells you |
|--------|-------------------|
| **Performance index** | One comparable number per run — grade- and temperature-adjusted pace relative to heart-rate cost, so runs across varied terrain and weather line up |
| **Training zones** | HR zones (Karvonen %HRR) and pace zones (Daniels E/M/T/I/R from VDOT) |
| **Training load** | Per-minute TRIMP from streams, plus ACWR and Banister fitness-fatigue |
| **Factor attribution** | Which wellness / load / environmental factors track with your performance (predictive, not causal) |
| **Trends & runner type** | Pacing strategy, HR drift, and a critical-speed–based endurance-vs-speed typing |
| **Progression** | Rolling VO₂max, performance-index trend, and a mean-max pace-duration curve |

**Honest about small data.** With ~150 runs there's enough to *calibrate* proven
formulas but not to *train* models. Contested or data-hungry methods (ACWR,
Banister fitness-fatigue) are shown but clearly labeled exploratory/descriptive,
attribution is always framed as predictive rather than causal, and metrics that
need enough data (factor attribution, runner typing) simply say so when there
isn't enough.

## Predictions

```bash
.venv/bin/python -m running_analysis predict                         # current race table (5K/10K/HM/marathon) + splits
.venv/bin/python -m running_analysis predict --distance 21.1         # one distance + optimized splits
.venv/bin/python -m running_analysis predict --distance 21.1 --date 2026-10-01   # projection if training continues
.venv/bin/python -m running_analysis predict --distance 10 --break-days 14       # effect of a 14-day break
```

Writes `data/analysis/predictions.md` plus `race_predictions.csv` and
`splits_<label>.csv`. Every prediction carries a range and a confidence label;
marathon, projection, and detraining estimates always render caveats.

## Training plans

```bash
# 1. create a goal file (writes a documented template)
.venv/bin/python -m running_analysis plan --init

# 2. edit data/plan_spec.json — set your goals, days, and time available

# 3. generate the plan; re-run any time to adapt it to new data
.venv/bin/python -m running_analysis plan
# or point it at explicit locations:
.venv/bin/python -m running_analysis plan --spec data/plan_spec.json --out-dir data/analysis
```

**Goals** (`goals[].kind`; list more than one and the first is primary):

| Goal | Parameters |
|------|-----------|
| `lower_hr` | optional `avg_hr` + `at_pace_s_per_km` (+ `distance_m`) |
| `higher_vo2max` | optional `target_vdot` **or** `gain` (VDOT points) |
| `endurance_target` | exactly one of `distance_m` / `duration_s` — held without stopping |
| `speed_target` | `avg_speed_mps` **or** `target_time_s`; a time also needs `distance_m` |

**Optional constraints:** `target_date` (else a 12-week horizon),
`days_per_week`, `preferred_days`, `minutes_available` per weekday, and
`blackouts` (inclusive date ranges with no running).

`data/analysis/plan.md` contains:

- **goals and feasibility** — required vs projected fitness with an honest
  verdict (comfortable / realistic / ambitious / out of reach) and, when a goal
  is out of reach by its date, the earliest date that is realistic;
- **progression overview** — every week to the horizon with phase
  (base/build/peak/taper), volume, quality-session count, long run, and
  checkpoints;
- **the next 14 days** — 2–3 options per training day (harder / as planned /
  easier), each with run type, pace band, distance or duration and expected HR,
  exactly one recommended by today's readiness, so you can pick by how you
  actually feel;
- **readiness today** — a composite of wellness z-scores, ACWR and days since
  the last hard day, with the wellness weights personalized from your own factor
  attribution when there's enough data;
- **checkpoints** — time trials with time, pace and HR predicted for the
  checkpoint's *own future date*, so you can verify the plan is working;
- **warnings and caveats** — anything the plan had to compromise (shrunk
  sessions, volume shortfalls, conflicting goals, or a time budget rather than
  fitness being the binding constraint).

Companion files: `plan_overview.csv`, `plan_detail.csv`,
`plan_checkpoints.csv`, `plan_progress.csv` (only when a goal has no numeric
target to score against, e.g. a bare `lower_hr`), plus a `plan_volume.png`
chart.

The plan is regenerated from scratch on every run against your latest activities
and wellness data — the spec file is the only stored state, so editing goals,
days or blackouts at any time is how the plan adapts. Paces come from your
*current* fitness estimate, not an all-time best.

## Incremental behavior

- Watermarks are stored in `.sync_state.json` (last activity + last wellness day
  pulled).
- **Activities** always pull full history on the first run.
- **Wellness** on the first run backfills from the date of your earliest
  activity through today, so every training day has matching recovery data.
- Re-running only adds new data: activities dedupe on `activity_id`, splits on
  `(activity_id, split_index)`, wellness on `date`, and per-activity stream files
  are skipped if already present.

## Rate limiting & errors

Garmin throttles bulk pulls, so requests use exponential backoff on HTTP
429/5xx and a short pause between calls. A large first pull can take a while.

Each activity and each day is fetched independently: if one fails, it's logged
and the pull continues, then a summary prints (`N activities, M splits, …,
K errors`).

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

## Development

```bash
.venv/bin/python -m pytest -q
```
