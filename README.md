# Garmin Data Export

Pulls your Garmin Connect history into clean CSVs for building running-analysis
algorithms. Re-runnable and incremental: the first run backfills history, later
runs fetch only what's new.

## Setup

```bash
uv sync                   # creates .venv/ and installs pinned dependencies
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
