# CLAUDE.md

Guidance for working in this repo. Read this before making changes.

## What this is

Two decoupled Python packages that form a running-analytics pipeline:

1. **`garmin_export/`** — a CLI that pulls a user's Garmin Connect history into
   stable-schema CSVs. Incremental, idempotent, and resilient to per-item
   failures.
2. **`running_analysis/`** — a CLI that consumes those CSVs and turns them into
   grounded, interpretable analysis of a single runner (athlete profile,
   training load, a calibrated performance index, factor attribution, trends,
   and progression), emitting a markdown report + companion CSVs + charts.

The contract between them is **the four CSV files and their headers, nothing
more** — `running_analysis/` never imports from `garmin_export/`.

Design specs / plans (under `docs/superpowers/`):
- Export: `specs/2026-07-12-garmin-data-export-design.md`,
  `plans/2026-07-12-garmin-data-export.md`
- Analysis: `specs/2026-07-12-running-analysis-foundation-design.md`,
  `plans/2026-07-12-running-analysis-foundation.md`

This branch (`feat/running-analysis-foundation`) builds the analysis layer's
**shared foundation + descriptive analysis subsystem**. Race/scenario
prediction and adaptive training-plan generation are separate downstream
projects that reuse this foundation (VDOT math, zones, critical-speed fit,
training-load series, performance index) unchanged.

## Environment

Dependencies live in a local virtualenv at `.venv/` (not global — PEP 668).
**Always invoke Python through it:**

```bash
.venv/bin/python -m pytest -q          # run the test suite
.venv/bin/python -m garmin_export pull # run the tool
```

Setup from scratch: `python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt`

Runtime deps (pinned in `requirements.txt`): `garminconnect`, `pandas`,
`python-dotenv` (export) plus `numpy`, `scipy`, `scikit-learn`, `matplotlib`
(analysis). `pytest` is dev-only. Keep the analysis additions limited to exactly
those four scientific libs — bespoke math is hand-written where a dependency
would be overkill. matplotlib uses the headless **Agg** backend (no display).

```bash
.venv/bin/python -m running_analysis analyze  # run the analysis layer
```

## Module map

### `garmin_export/`

| File | Responsibility |
|------|----------------|
| `auth.py` | Login: resume from token cache (`~/.garmin_export/`), else fresh login with MFA prompt. `garminconnect` import is **deferred** inside `_default_factory` so the module imports without the dep. |
| `client.py` | `call_with_retry(fn, ...)` — exponential backoff on HTTP 429/5xx. All network calls route through this. |
| `state.py` | Read/write `.sync_state.json` watermarks (`last_activity_start`, `last_wellness_date`). |
| `writers.py` | `append_rows(csv_path, rows, columns, key)` — the ONLY CSV writer. Stable schema + dedupe. |
| `activities.py` | Pure flatteners (`flatten_activity/_splits/_stream`) + column lists, and fetch functions (`fetch_activities` pagination, `fetch_splits_raw`, `fetch_stream_raw`). |
| `wellness.py` | Pure `flatten_wellness` + `WELLNESS_COLUMNS`, and fetch (`iter_dates`, `fetch_day`). |
| `cli.py` | `run_pull(...)` orchestration + `main()` argparse entrypoint. |
| `__main__.py` | `sys.exit(main())`. |

### `running_analysis/`

Focused, independently-testable modules; the data flow runs
load → profile → performance/load → analysis → report.

| File | Responsibility |
|------|----------------|
| `config.py` | Grounded default constants as frozen dataclasses (`AnalysisConfig`, exported as `DEFAULTS`): Minetti coefficients, temperature model, TRIMP/ACWR/Banister params, decoupling threshold, attribution params. Every value is citeable and overridable. |
| `loaders.py` | The **ONLY** module that reads `data/*.csv` (inverse of `writers.append_rows`). Reads strings, coerces per a dtype map, parses dates, blank→NaN/None; defaults to filtering activities to running. `load_stream`/`iter_streams` for per-run streams. |
| `athlete.py` | `derive_profile(activities, wellness, cfg) -> AthleteProfile` (frozen): HRmax/HRrest, threshold HR/pace, VDOT, HR + pace zones. One profile threads through the layer. |
| `gap.py` | Minetti grade-adjusted pace from streams (`grade_adjust_factor`, `gap_series`, `gap_pace`). Grade clamped to ±0.45. |
| `environment.py` | Temperature → pace adjustment (`temp_slowdown_pct`, `neutralize_pace_for_temp`). |
| `zones.py` | VDOT primitives (Daniels–Gilbert), Karvonen %HRR HR zones, Daniels E/M/T/I/R pace zones. VDOT math lives here and is reused by future prediction. |
| `load.py` | `trimp_from_stream` (per-minute Banister), `edwards_trimp`, `daily_load_series`, `acwr_series` (**exploratory**), `fitness_fatigue` (Banister, **descriptive**). |
| `efficiency.py` | `decoupling_pct`, `efficiency_factor`, `hr_drift`. Return `None`/flag on non-steady efforts. |
| `performance.py` | The calibrated per-run **performance index** (GAP → temp-neutralized speed ÷ HR-reserve fraction) + batch `performance_table`. Target for `factors`, trend line for `progression`. |
| `factors.py` | ANALYSIS: feature-impact attribution (standardize → cluster collinear wellness features → elastic-net w/ nested `TimeSeriesSplit` CV → permutation importance). **Predictive, not causal.** |
| `trends.py` | ANALYSIS: pacing/form trends + `fit_critical_speed` for runner typing (refuses too-few / non-distinct-duration efforts). |
| `progression.py` | ANALYSIS: rolling VO2max / perf-index / EF trends + mean-max pace-duration curve. |
| `race_fitness.py` | Current-fitness estimate: EWMA of recent *qualifying* effort VDOTs (hard + long + recent) + trend slope. Feeds prediction. |
| `race_models.py` | Race-time models: VDOT (primary), Critical-Speed, Riegel + ensemble → central time & range (`RacePrediction`). |
| `pacing.py` | Optimized per-km splits (even + slight-negative ≤HM; small marathon fade). Total preserved exactly. |
| `scenarios.py` | Future-date projection (capped trend + widening band) and break/detraining effect (pace + submaximal HR rise). |
| `predict_reports.py` | Prediction markdown report + companion CSVs (mirrors `reports.py`). |
| `charts.py` | matplotlib Agg headless PNGs; one function per chart. |
| `reports.py` | `write_report(results, out_dir)` — markdown report + companion CSVs, embedded chart links, always renders science caveats. |
| `cli.py` | `run_analysis(data_dir, out_dir, today, logger=print, cfg=DEFAULTS) -> dict` (impure inputs injected) + `main()` argparse. Subcommand `analyze` with `--data-dir` / `--out-dir`; `run_prediction(...)` + `predict` subcommand. |
| `__main__.py` | `sys.exit(main())`. |

Tests mirror modules under `tests/` and `tests/analysis/`. Pure logic is
unit-tested against fixtures / synthetic data; network is exercised via injected
fakes (no real API in the suite).

## Conventions (follow these)

- **CSV schema is defined by the `*_COLUMNS` lists.** Each flattener returns a
  dict whose keys are exactly its column list; missing fields are `None`, which
  the writer renders as blank. Never drop or reorder columns. Tests assert
  `set(row.keys()) == set(COLUMNS)` — keep that invariant.
- **All network calls go through `client.call_with_retry`.**
- **Incremental + idempotent:** dedupe activities on `activity_id`, splits on
  `(activity_id, split_index)`, wellness on `date`; stream files skipped if the
  file already exists. Re-running only adds new data.
- **Per-item resilience:** each activity and each wellness day is fetched in its
  own `try/except`; failures are logged via `logger` and counted, never
  aborting the whole pull. The broad `except Exception  # noqa: BLE001` blocks
  are intentional — do not "fix" them into narrow catches.
- Tests must verify real behavior (real file I/O, real control flow), not mock
  echoes. Keep test output pristine — warnings are treated as failures via
  `.venv/bin/python -m pytest -W error::FutureWarning`.

Analysis layer (mirrors the export's discipline):

- **`loaders.py` is the single read choke point** — the only module that reads
  `data/*.csv`, mirroring `writers.append_rows` as the only writer. It reads
  with `dtype=str, keep_default_na=False` and coerces itself (the export writes
  strings-with-blanks, never NaN sentinels).
- **Science defaults live in `config.py` as frozen dataclasses**, all
  overridable. Every constant is a published, citeable default — keep it
  auditable, don't bury magic numbers in code.
- **Small data drives every modeling choice.** ~150 runs is enough to
  *calibrate* published formulas, not *train* ML. Methods are labeled
  safe-to-build / fit-with-caution / descriptive-only, and low-confidence
  outputs (ACWR, Banister fitness-fatigue) must stay explicitly labeled
  exploratory. Never present a fragile fit as fact.
- **Pure functions with injected I/O**, like the export: `run_analysis` takes
  paths/clock/logger as arguments; `main()` is the only place touching the real
  world.
- **Per-item resilience mirrors the export:** a single unparseable run/stream is
  caught, logged, counted, and skipped — the broad `except Exception
  # noqa: BLE001` blocks in `cli.py` are intentional.

## Non-obvious gotchas (learned the hard way)

- **Token save is `client.garth.dump(dir)`**, NOT `client.garth_dump(...)` (the
  latter does not exist on `garminconnect==0.2.25`). `tests/test_auth.py` has a
  drift-guard test that instantiates the real `Garmin()` and asserts the methods
  `auth` relies on exist — keep it; it's what catches mock/reality drift.
- **`fetch_stream_raw` passes `maxchart`/`maxpoly=1_000_000`.** The library
  defaults (`maxchart=2000`) silently truncate runs longer than ~33 min. Don't
  remove these kwargs.
- **`writers.append_rows` uses `pd.DataFrame(rows, dtype=object)` and
  `.where(notna, "")`** (not `.fillna`). This prevents pandas from coercing
  integer IDs to `"123.0"` and avoids a downcast FutureWarning. Don't revert.
- **First-run wellness backfills from the earliest activity's date** (product
  decision — every training day gets matching recovery data). If the activities
  fetch fails on a first run, `run_pull` skips the wellness backfill so the
  watermark isn't poisoned; a later successful run backfills correctly.
- **Today's wellness is fetched but not marked synced** (`if day < today`), so
  the still-finalizing current day is re-fetched and overwritten next run.
- **`cli._build_factor_feature_table` joins on a string `date_key`**, not by
  merging `perf_table`'s datetime column against `wellness["date"]` directly —
  the two frames can carry incompatible dtypes and a raw merge raises
  `ValueError`. Don't "simplify" it back to a datetime merge.
- **`gap_pace` returns `None` (not NaN) when altitude is all-NaN** (treadmill
  runs), so downstream code can filter on `is None`.
- **Factor attribution only runs with ≥20 scored runs**; runner typing only when
  the critical-speed fit succeeds. Both are best-effort and degrade gracefully
  (report says "not enough data") rather than erroring.

## Output

Export, under `data/` (gitignored): `activities.csv` (per run),
`activity_splits.csv` (per lap), `activity_streams/<activity_id>.csv` (per
sample), `wellness_daily.csv` (per day).

Analysis, under `data/analysis/` (gitignored): `report.md` plus companion CSVs
(`factor_importances.csv`, `progression_*.csv`, `training_load_*.csv`) and chart
PNGs (`perf_trend.png`).

## Status / known follow-ups

- Fully unit-tested (126 tests: 36 export + 90 analysis). **Not yet run against a
  real Garmin account / the actual export** — the export flattener field names
  are based on documented `garminconnect` shapes, and the analysis layer treats
  the provisional export fields defensively. Validate on the first authenticated
  end-to-end run: `split_type` (`lapDurationType`/`intensityType`),
  `temperature_c` unit/semantics, `avg_stride_length_cm` unit.
- Prediction subsystem (`predict` subcommand) is built and unit-tested; the
  race/scenario predictions reuse the foundation's VDOT + critical-speed math
  unchanged. Not yet validated against a real Garmin export.
- Training-plan generation remains a future cycle; it will consume
  `race_fitness`, `race_models`, and `scenarios`.

## Git

Commit style: conventional commits (`feat:`, `fix:`, `chore:`, `docs:`).
Branch off `main`; don't commit directly to it.
