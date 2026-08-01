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
   and progression), race/scenario predictions, and adaptive training plans,
   emitting markdown reports + companion CSVs + charts.

The contract between them is **the four CSV files and their headers, nothing
more** — `running_analysis/` never imports from `garmin_export/`.

The user-written requirements this repo implements are in
`docs/written/personal-analysis-specs.md`. Design specs / plans (under
`docs/superpowers/`):
- Export: `specs/2026-07-12-garmin-data-export-design.md`,
  `plans/2026-07-12-garmin-data-export.md`
- Analysis foundation: `specs/2026-07-12-running-analysis-foundation-design.md`,
  `plans/2026-07-12-running-analysis-foundation.md`
- Prediction: `specs/2026-07-18-running-prediction-engine-design.md`,
  `plans/2026-07-18-running-prediction-engine.md`
- Training plans: `specs/2026-07-25-training-plan-generation-design.md`,
  `plans/2026-07-25-training-plan-generation.md`

All three analysis subsystems are built: the **shared foundation + descriptive
analysis** (`analyze`), **race/scenario prediction** (`predict`), and
**adaptive training-plan generation** (`plan`). Prediction and planning reuse
the foundation (VDOT math, zones, critical-speed fit, training-load series,
performance index, factor attribution) unchanged rather than re-deriving it.
None of it has been validated against a real Garmin export yet — see
[Status](#status--known-follow-ups).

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
| `formatting.py` | `fmt_time` / `fmt_pace` shared string formatting, used by both `predict_reports.py` and `plan_reports.py`. |
| `predict_reports.py` | Prediction markdown report + companion CSVs (mirrors `reports.py`). |
| `plan_spec.py` | Training-plan goal/constraint model + JSON load/validation (`PlanSpecError`) and the `--init` template. **The only stored plan state** — editing the file is how a plan adapts. |
| `goals.py` | Goal → required fitness (VDOT or peak weekly volume) + session emphasis profile; primary-weighted blending; conflict detection. |
| `feasibility.py` | Verdict ladder (comfortable/realistic/ambitious/out-of-reach/not-applicable) + earliest realistic date. Always plans anyway. |
| `periodization.py` | Trailing weekly volume, phase sequence (base/build/peak/taper), capped volume ramp with down-weeks. |
| `sessions.py` | Session catalogue (easy/long/T/I/R/MP/recovery/checkpoint) with paces, expected HR, estimated TRIMP. Memoizes `zones.pace_zones`. |
| `week_builder.py` | Places a week's sessions onto available days within per-day time budgets, honouring hard-day spacing. |
| `readiness.py` | Composite readiness (wellness z-scores + ACWR + days-since-hard); wellness weights personalized by `factors` when available. |
| `day_options.py` | 2–3 session variants per day (harder/as-planned/easier), exactly one recommended by the readiness band. |
| `checkpoints.py` | Checkpoint time trials with time/pace/HR predicted **at the checkpoint's own future date**. |
| `plan_reports.py` | `plan.md` + `plan_overview.csv` / `plan_detail.csv` / `plan_checkpoints.csv` / `plan_progress.csv` (the last only when a tracked-metric trend applies, e.g. a bare `lower_hr` goal with no numeric target). |
| `charts.py` | matplotlib Agg headless PNGs; one function per chart. |
| `reports.py` | `write_report(results, out_dir)` — markdown report + companion CSVs, embedded chart links, always renders science caveats. |
| `cli.py` | `run_analysis(data_dir, out_dir, today, logger=print, cfg=DEFAULTS) -> dict`, `run_prediction(...)`, `run_plan(...)` (impure inputs injected) + `main()` argparse. Subcommands `analyze`, `predict`, `plan` (`--data-dir`, `--out-dir`, plus `--spec`/`--init` for `plan`). |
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
- **Plan paces come from *current* fitness VDOT, never `profile.vdot`.**
  `athlete.derive_profile` takes a `max()` over all history, so `profile.vdot` is
  an all-time best that would prescribe paces the runner cannot hold today. It is
  only a labelled fallback when no recent qualifying effort exists.
- **The training plan is stateless.** `data/plan_spec.json` is the only stored
  state; every `plan` run re-derives the whole plan from it plus the current CSVs.
  There is no plan state file and no adherence log — actual training is read back
  from `activities.csv`. Never add in-place plan mutation.
- **The volume ramp resumes from the pre-down-week value.** A recovery week dips
  to `plan_down_week_frac`, but the ramp reference is *not* updated to that dip —
  the following week's target is computed from the value the ramp had reached
  before the down-week, so training resumes the pre-dip trend. Updating the
  reference on a down-week would make every deload permanently cost volume.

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
- **`STANDARD_DISTANCES` lives in `config.py`, not `cli.py`.** `checkpoints.py`
  needs it, and importing `cli` from a module that `cli` imports is a cycle.
- **`readiness` never personalizes the training-state weights** (`acwr`,
  `days_since_hard`) — only the five wellness weights, blended 50/50 with the
  defaults via `ready_personalize_blend` so a noisy small-n attribution cannot
  take over. The report always states `weights_mode`.
- **Goal-conflict detection uses total-variation distance, not cosine.** Every
  emphasis profile is easy-dominant, so cosine distance spans only ~0.03–0.24
  across all goal pairs and no threshold can separate conflicts from compatible
  pairs. Total variation spreads them over 0.13–0.38.
- **`AnalysisConfig` is no longer hashable** — `ready_weights` and
  `plan_emphasis_profiles` are `MappingProxyType` fields. Nothing hashes a config,
  but don't add an `lru_cache` keyed on `cfg` without converting them to tuples.
- **Interval sessions land near, not exactly on, their target distance.** Rep
  lengths are quantized by duration, so `Session.distance_m` is derived from the
  segments rather than forced to the request. Don't "fix" this.
- **The 80/20 easy-volume rule is measured on `work` segments, not whole
  sessions.** `week_builder` computes hard volume as the `work`-role segments of
  quality sessions only, because a quality session's warmup, recovery jogs and
  cooldown are run at easy pace and ARE easy volume. Counting whole sessions as
  hard caps quality at 20% of the week, which produced absurd 3–4 km "workouts",
  dumped half the weekly volume onto one day, and left weeks 22% short of
  target. Don't "simplify" it back to whole-session accounting.
- **`sessions.est_trimp` is segment-weighted.** Planned session load sums each
  segment's own HR band over its own time contribution. Charging the work-zone
  HR across the whole session duration (including warmup and recovery) inflated
  interval sessions by ~40%.
- **A checkpoint day's session is prescribed from the checkpoint's own
  re-anchored VDOT**, via `checkpoints.reanchor_fitness_for_date` +
  `scenarios.project_vdot` — the same pipeline `checkpoints._predict` uses
  internally — never from the week's `day_vdot`. Using `day_vdot` let the
  checkpoint table and that day's prescription disagree after a blackout
  re-anchor. A checkpoint day also replaces `day_options` entirely, so a runner
  never gets two prescriptions for one calendar date.
- **`feasibility` scores volume against a fitness-only ceiling; `week_builder`
  is the only thing that knows the time budget.** `run_plan` therefore
  cross-checks the plan's realized peak week against that ceiling and, when the
  declared days/`minutes_available` fall short by more than
  `plan_time_budget_gap_frac`, downgrades the verdict and says the time budget
  (not fitness) is binding. Don't drop the cross-check — the two sections
  otherwise contradict each other.

## Output

Export, under `data/` (gitignored): `activities.csv` (per run),
`activity_splits.csv` (per lap), `activity_streams/<activity_id>.csv` (per
sample), `wellness_daily.csv` (per day).

Analysis, under `data/analysis/` (gitignored): `report.md`, `predictions.md`,
`plan.md` plus companion CSVs (`factor_importances.csv`, `progression_*.csv`,
`training_load_*.csv`, `race_predictions.csv`, `splits_*.csv`,
`plan_overview.csv`, `plan_detail.csv`, `plan_checkpoints.csv`,
`plan_progress.csv`) and chart PNGs
(`perf_trend.png`, `plan_volume.png`). The plan reads `data/plan_spec.json`,
which the user owns and edits (`plan --init` writes a template).

## Status / known follow-ups

- Fully unit-tested (407 tests: 36 export + 371 analysis). **Not yet run against a
  real Garmin account / the actual export** — the export flattener field names
  are based on documented `garminconnect` shapes, and the analysis layer treats
  the provisional export fields defensively. Validate on the first authenticated
  end-to-end run: `split_type` (`lapDurationType`/`intensityType`),
  `temperature_c` unit/semantics, `avg_stride_length_cm` unit.
- Prediction subsystem (`predict` subcommand) is built and unit-tested; the
  race/scenario predictions reuse the foundation's VDOT + critical-speed math
  unchanged. Not yet validated against a real Garmin export.
- Training-plan generation (`plan` subcommand) is **complete** against
  `docs/written/personal-analysis-specs.md`: all four goal kinds (`lower_hr`,
  `higher_vo2max`, `endurance_target`, `speed_target`) with their optional
  parameters, optional target date, preferred training days + per-day minutes,
  blackout ranges, goal/constraint edits picked up on the next run (the spec
  file is the only state), periodized phases and volume ramp, a full-horizon
  progression overview, 2–3 readiness-modulated options per training day
  carrying type + pace + distance/duration + expected HR, and checkpoint time
  trials predicted at their own future dates. Like the rest of the layer it has
  **not** been validated against a real Garmin export yet.
  - Task checkboxes in `plans/2026-07-25-training-plan-generation.md` were never
    ticked off during execution — the code, tests and docs for all 14 tasks are
    in place, so treat the file as historical rather than as a live worklist.

## Git

Commit style: conventional commits (`feat:`, `fix:`, `chore:`, `docs:`).
Branch off `main`; don't commit directly to it.
