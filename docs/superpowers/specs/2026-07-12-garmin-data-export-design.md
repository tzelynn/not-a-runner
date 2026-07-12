# Garmin Data Export — Design

**Date:** 2026-07-12
**Status:** Approved

## Goal

Build a re-runnable Python pipeline that pulls a user's full Garmin Connect
history into clean CSV files. These CSVs are the data foundation for a future
"running coach" application that analyzes performance across three lenses:

- **Wellness / readiness** — resting HR, sleep, stress, body battery, HRV, VO2max.
- **Training trends** — per-run summaries over time.
- **Individual run performance** — second-by-second streams within each run.

This spec covers only the data-export pipeline, not the coaching/analysis layer.
That is a separate downstream project consuming these CSVs.

## Data source & authentication

- **Source:** Garmin Connect, via the community `garminconnect` Python library
  (built on `garth`). The official Garmin developer API is rejected — it requires
  a business application and approval, unsuitable for personal use.
- **Credentials:** `GARMIN_EMAIL` and `GARMIN_PASSWORD` read from a local `.env`
  file (never committed).
- **Session:** Token cache stored in `~/.garmin_export/`. Fresh login prompts for
  an MFA code interactively (once); subsequent runs reuse the cached session.

## Architecture

A small Python CLI package with focused, independently-testable modules:

```
garmin_export/
  __init__.py
  auth.py        # login + token cache (garth), MFA handling
  client.py      # thin wrapper over garminconnect endpoints, with retry/backoff
  state.py       # read/write .sync_state.json watermarks
  writers.py     # DataFrame -> CSV, append + dedupe logic
  activities.py  # activity summaries + per-activity time series
  wellness.py    # daily wellness metrics
  cli.py         # orchestration entrypoint: `python -m garmin_export pull`
data/                       # output CSVs (gitignored)
  activities.csv
  activity_splits.csv
  activity_streams/<activity_id>.csv
  wellness_daily.csv
.sync_state.json            # last-pulled watermarks
requirements.txt
.env.example
```

### Module responsibilities

- **auth.py** — `get_client() -> Garmin`. Loads cached token; on miss, logs in
  with credentials and handles the MFA prompt. Depends on `garminconnect`,
  `python-dotenv`.
- **client.py** — Wraps raw endpoint calls with exponential backoff on HTTP
  429/5xx and a small inter-request sleep. Single place where rate limiting lives.
- **state.py** — Loads/saves `.sync_state.json`: `{ "last_activity_start": ..., "last_wellness_date": ... }`. Pure I/O over one JSON file.
- **writers.py** — `append_rows(csv_path, rows, key)`: writes a stable-schema
  CSV, appending new rows and deduping on `key` (activity_id / date). Ensures
  missing columns are blank, not dropped.
- **activities.py** — Fetches activity summaries newer than the watermark,
  flattens each to one row. For each *new* activity it also fetches (a) the
  per-lap splits, appended to `activity_splits.csv`, and (b) the second-by-second
  stream, written to `activity_streams/<id>.csv` (skips if file already exists).
- **wellness.py** — For each day since the watermark, fetches wellness metrics
  and produces one row per day.
- **cli.py** — Orchestrates the full pull, updates watermarks, prints a summary.

## Data flow

1. `auth` loads cached token or performs fresh login (MFA prompt once).
2. `cli` reads `.sync_state.json` to determine resume points.
3. **Activity summaries** → fetch activities newer than watermark → flatten to
   one row each → append to `activities.csv`.
4. **Per-activity splits** → for each new activity, pull per-lap splits → append
   rows to `activity_splits.csv`.
5. **Per-activity streams** → for each new activity, pull the time series →
   write `activity_streams/<id>.csv` (skip if file exists).
6. **Daily wellness** → for each day since watermark, pull metrics → append rows
   to `wellness_daily.csv`.
7. Update watermarks in `.sync_state.json`.

## CSV schemas

Columns Garmin does not return for a given row are left **blank**, not dropped,
so the schema is stable across runs.

### `activities.csv` — one row per run

```
activity_id, start_time_local, activity_name, activity_type, distance_m,
duration_s, moving_duration_s, avg_pace_s_per_km, avg_speed_mps, max_speed_mps,
avg_hr, max_hr, avg_cadence, max_cadence, avg_stride_length_cm,
elevation_gain_m, elevation_loss_m, calories, avg_power_w,
training_effect_aerobic, training_effect_anaerobic, vo2max,
avg_ground_contact_ms, avg_vertical_oscillation_mm, temperature_c
```

### `activity_splits.csv` — one row per lap/split within a run

```
activity_id, split_index, split_type, distance_m, duration_s, moving_duration_s,
avg_pace_s_per_km, avg_speed_mps, max_speed_mps, avg_hr, max_hr, avg_cadence,
max_cadence, elevation_gain_m, elevation_loss_m, avg_power_w, calories
```

Deduped on `(activity_id, split_index)`.

### `activity_streams/<activity_id>.csv` — one row per sample within a run

```
timestamp, elapsed_s, distance_m, lat, lon, altitude_m, speed_mps,
pace_s_per_km, hr, cadence, power_w, vertical_oscillation_mm, ground_contact_ms
```

### `wellness_daily.csv` — one row per day

```
date, resting_hr, max_hr, avg_stress, sleep_duration_s, deep_sleep_s,
light_sleep_s, rem_sleep_s, awake_s, sleep_score, body_battery_high,
body_battery_low, hrv_avg_ms, hrv_status, steps, floors, vo2max_running,
weight_kg
```

## Incremental behavior

- **Watermarks** in `.sync_state.json` record the last activity start time and
  last wellness date pulled.
- **First run** pulls all history; **later runs** fetch only new
  activities/days.
- **Idempotent**: dedupe on activity_id (activities) and date (wellness); stream
  files skipped if already present. Safe to run daily.

## Error handling

- **Per-item resilience**: each activity and each day is fetched in its own
  try/except. On failure, log to `errors.log` and continue — one bad item never
  aborts the whole pull.
- **Backoff**: exponential retry on HTTP 429/5xx inside `client.py`.
- **End summary**: print `N activities, M days pulled, K errors` at completion.
- Watermarks advance only past items that succeeded, so failed items are retried
  on the next run.

## Dependencies

Pinned in `requirements.txt`: `garminconnect`, `pandas`, `python-dotenv`.

## Out of scope

- The coaching / analysis algorithms (separate downstream project).
- Any GUI or web interface.
- Official Garmin developer API integration.
- Storing data in a database (CSV only for now).

## Testing approach

- Unit-test pure logic with no network: `writers.append_rows` (dedupe, stable
  schema, blank-column handling), `state` read/write, and the flatten functions
  in `activities`/`wellness` against captured sample JSON fixtures.
- Mock the `garminconnect` client for `client.py` retry/backoff behavior.
- Auth and live endpoints are exercised manually against a real account (not in
  the automated suite).
