# CLAUDE.md

Guidance for working in this repo. Read this before making changes.

## What this is

A Python CLI (`garmin_export/`) that pulls a user's Garmin Connect history into
stable-schema CSVs for downstream running-analysis / coaching algorithms. It is
incremental, idempotent, and resilient to per-item failures. The analysis layer
is a separate future project that consumes these CSVs.

Design spec: `docs/superpowers/specs/2026-07-12-garmin-data-export-design.md`
Implementation plan: `docs/superpowers/plans/2026-07-12-garmin-data-export.md`

## Environment

Dependencies live in a local virtualenv at `.venv/` (not global — PEP 668).
**Always invoke Python through it:**

```bash
.venv/bin/python -m pytest -q          # run the test suite
.venv/bin/python -m garmin_export pull # run the tool
```

Setup from scratch: `uv sync` (creates `.venv/` from `pyproject.toml` +
`uv.lock`). Add deps with `uv add <pkg>` / `uv add --dev <pkg>`, never by
hand-editing the lock.

Runtime deps are limited to `garminconnect`, `pandas`, `python-dotenv`, pinned
exactly in `pyproject.toml`'s `[project] dependencies`; `pytest` and `ruff` are
in the `dev` dependency group. Keep it that way — the analysis layer that
consumes these CSVs is a separate project and can carry its own heavier deps.

## Formatting and linting

Ruff is configured in `pyproject.toml` and is the only formatter/linter:

```bash
.venv/bin/ruff format .   # format (single quotes, 88 cols)
.venv/bin/ruff check .    # lint; --fix to autofix
```

Style is whatever `ruff format` produces — don't hand-tune it. Strings use
single quotes; docstrings keep double quotes. Docstrings are Google-style and
required on every public module and function outside `tests/`. `docs/` is
excluded, because ruff also reformats Python blocks inside Markdown and the
design/plan records there should stay verbatim.

`BLE` is in the lint selection so the deliberate broad `except Exception`
blocks must keep their `# noqa: BLE001` comment — that comment is what marks
them as intentional. Don't drop it.

## Module map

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

Tests mirror modules under `tests/`. Pure logic is unit-tested against fixtures;
network is exercised via injected fakes (no real API in the suite).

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
- **It enforces the schema with `.reindex(columns=columns)`**, not by assigning
  missing columns in a loop. The frame still shares blocks with what it was
  concatenated from, so per-column assignment trips pandas'
  `ChainedAssignmentError` FutureWarning (a real failure under
  `-W error::FutureWarning`). One `reindex` both adds and drops columns.
- **First-run wellness backfills from the earliest activity's date** (product
  decision — every training day gets matching recovery data). If the activities
  fetch fails on a first run, `run_pull` skips the wellness backfill so the
  watermark isn't poisoned; a later successful run backfills correctly.
- **Today's wellness is fetched but not marked synced** (`if day < today`), so
  the still-finalizing current day is re-fetched and overwritten next run.

## Output (under `data/`, gitignored)

`activities.csv` (per run), `activity_splits.csv` (per lap),
`activity_streams/<activity_id>.csv` (per sample), `wellness_daily.csv` (per day).

## Status / known follow-ups

- Fully unit-tested (36 tests). **Not yet run against a real Garmin account** —
  the flattener field names are based on documented `garminconnect` shapes and
  should be validated on the first authenticated run. Candidates to confirm
  then: `split_type` (`lapDurationType`/`intensityType`), `temperature_c` unit,
  `avg_stride_length_cm` unit.

## Git

Commit style: conventional commits (`feat:`, `fix:`, `chore:`, `docs:`).
Branch off `master`; don't commit directly to it.
