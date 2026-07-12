# Garmin Data Export Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a re-runnable Python CLI that pulls a user's full Garmin Connect history (activity summaries, per-lap splits, second-by-second streams, and daily wellness) into stable-schema CSV files.

**Architecture:** A small Python package `garmin_export/` with focused modules — pure logic (state watermarks, CSV writing, JSON→row flatteners) is unit-tested against fixtures; network layers (auth, endpoint client) are thin and mocked. A `cli.py` orchestrates an incremental, idempotent pull driven by watermarks in `.sync_state.json`.

**Tech Stack:** Python 3.10+, `garminconnect`, `pandas`, `python-dotenv`, `pytest` (dev).

## Global Constraints

- Python 3.10+ (uses `X | None` type unions and `datetime.date` throughout).
- Runtime dependencies limited to: `garminconnect`, `pandas`, `python-dotenv`. Dev-only: `pytest`.
- Output CSVs go under `data/` (gitignored). Credentials come from `.env` (gitignored). Token cache lives in `~/.garmin_export/`.
- **Stable-schema rule:** every CSV writer declares an explicit column order; columns absent from a given record are written **blank**, never dropped or reordered.
- **Incremental/idempotent rule:** re-running only adds new rows; dedupe activities on `activity_id`, splits on `(activity_id, split_index)`, wellness on `date`; stream files skipped if already present.
- All modules live in the `garmin_export/` package; tests mirror paths under `tests/`.

---

## Task 1: Project scaffolding & dependencies

**Files:**
- Create: `requirements.txt`
- Create: `requirements-dev.txt`
- Create: `.env.example`
- Create: `garmin_export/__init__.py`
- Create: `tests/__init__.py`
- Create: `pytest.ini`

**Interfaces:**
- Consumes: nothing.
- Produces: an importable `garmin_export` package and a runnable `pytest` suite.

- [ ] **Step 1: Create `requirements.txt`**

```
garminconnect==0.2.25
pandas==2.2.3
python-dotenv==1.0.1
```

- [ ] **Step 2: Create `requirements-dev.txt`**

```
-r requirements.txt
pytest==8.3.4
```

- [ ] **Step 3: Create `.env.example`**

```
GARMIN_EMAIL=you@example.com
GARMIN_PASSWORD=your-password
```

- [ ] **Step 4: Create empty package/test init files**

`garmin_export/__init__.py`:
```python
"""Garmin Connect data export pipeline."""
```

`tests/__init__.py`:
```python
```

- [ ] **Step 5: Create `pytest.ini`**

```ini
[pytest]
testpaths = tests
python_files = test_*.py
```

- [ ] **Step 6: Install and verify**

Run: `pip install -r requirements-dev.txt && python -c "import garmin_export, garminconnect, pandas, dotenv; print('ok')"`
Expected: prints `ok`

- [ ] **Step 7: Commit**

```bash
git add requirements.txt requirements-dev.txt .env.example garmin_export/__init__.py tests/__init__.py pytest.ini
git commit -m "chore: scaffold garmin_export package and deps"
```

---

## Task 2: Sync state watermarks (`state.py`)

**Files:**
- Create: `garmin_export/state.py`
- Test: `tests/test_state.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `load_state(path: str) -> dict` — returns `{}` if file missing, else parsed JSON.
  - `save_state(path: str, state: dict) -> None` — writes pretty JSON.
  - `get_last_activity_start(state: dict) -> str | None` — reads key `"last_activity_start"` (ISO datetime string) or None.
  - `get_last_wellness_date(state: dict) -> str | None` — reads key `"last_wellness_date"` (ISO date string) or None.
  - `set_last_activity_start(state: dict, value: str) -> None` — sets the key in place.
  - `set_last_wellness_date(state: dict, value: str) -> None` — sets the key in place.

- [ ] **Step 1: Write the failing tests**

`tests/test_state.py`:
```python
import os
from garmin_export import state


def test_load_missing_returns_empty(tmp_path):
    assert state.load_state(str(tmp_path / "nope.json")) == {}


def test_save_then_load_roundtrip(tmp_path):
    p = str(tmp_path / "s.json")
    state.save_state(p, {"last_wellness_date": "2026-01-01"})
    assert state.load_state(p) == {"last_wellness_date": "2026-01-01"}


def test_getters_default_none():
    assert state.get_last_activity_start({}) is None
    assert state.get_last_wellness_date({}) is None


def test_setters_and_getters():
    s = {}
    state.set_last_activity_start(s, "2026-01-02T06:00:00")
    state.set_last_wellness_date(s, "2026-01-02")
    assert state.get_last_activity_start(s) == "2026-01-02T06:00:00"
    assert state.get_last_wellness_date(s) == "2026-01-02"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_state.py -v`
Expected: FAIL with `ModuleNotFoundError` / `AttributeError` (no `state` module).

- [ ] **Step 3: Write minimal implementation**

`garmin_export/state.py`:
```python
"""Read/write incremental-sync watermarks in a JSON file."""
import json
import os

_ACTIVITY_KEY = "last_activity_start"
_WELLNESS_KEY = "last_wellness_date"


def load_state(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def save_state(path: str, state: dict) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, sort_keys=True)


def get_last_activity_start(state: dict) -> str | None:
    return state.get(_ACTIVITY_KEY)


def get_last_wellness_date(state: dict) -> str | None:
    return state.get(_WELLNESS_KEY)


def set_last_activity_start(state: dict, value: str) -> None:
    state[_ACTIVITY_KEY] = value


def set_last_wellness_date(state: dict, value: str) -> None:
    state[_WELLNESS_KEY] = value
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_state.py -v`
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add garmin_export/state.py tests/test_state.py
git commit -m "feat: add sync-state watermark storage"
```

---

## Task 3: Stable-schema CSV writer (`writers.py`)

**Files:**
- Create: `garmin_export/writers.py`
- Test: `tests/test_writers.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - `append_rows(csv_path: str, rows: list[dict], columns: list[str], key: str | tuple[str, ...]) -> int` — Ensures parent dir exists. Reads existing CSV (if present), concatenates `rows`, drops duplicates keeping the **last** occurrence keyed by `key` (a column name or tuple of names), reorders to exactly `columns` (missing columns filled blank, extra keys dropped), writes back. Returns the number of rows in the final file. All values coerced to string on write; blanks are empty string.

- [ ] **Step 1: Write the failing tests**

`tests/test_writers.py`:
```python
import csv
from garmin_export import writers


def _read(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def test_creates_file_with_declared_columns(tmp_path):
    p = str(tmp_path / "out.csv")
    n = writers.append_rows(p, [{"id": "1", "a": "x"}], ["id", "a", "b"], "id")
    assert n == 1
    rows = _read(p)
    assert rows[0] == {"id": "1", "a": "x", "b": ""}


def test_missing_columns_blank_and_extra_dropped(tmp_path):
    p = str(tmp_path / "out.csv")
    writers.append_rows(p, [{"id": "1", "extra": "z"}], ["id", "a"], "id")
    rows = _read(p)
    assert rows[0] == {"id": "1", "a": ""}


def test_append_dedupes_keeping_last(tmp_path):
    p = str(tmp_path / "out.csv")
    writers.append_rows(p, [{"id": "1", "a": "old"}], ["id", "a"], "id")
    writers.append_rows(p, [{"id": "1", "a": "new"}, {"id": "2", "a": "b"}],
                        ["id", "a"], "id")
    rows = {r["id"]: r["a"] for r in _read(p)}
    assert rows == {"1": "new", "2": "b"}


def test_composite_key_dedupe(tmp_path):
    p = str(tmp_path / "out.csv")
    cols = ["aid", "idx", "v"]
    writers.append_rows(p, [{"aid": "1", "idx": "0", "v": "a"}], cols, ("aid", "idx"))
    writers.append_rows(p, [{"aid": "1", "idx": "0", "v": "b"},
                            {"aid": "1", "idx": "1", "v": "c"}], cols, ("aid", "idx"))
    rows = {(r["aid"], r["idx"]): r["v"] for r in _read(p)}
    assert rows == {("1", "0"): "b", ("1", "1"): "c"}
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_writers.py -v`
Expected: FAIL (no `writers` module).

- [ ] **Step 3: Write minimal implementation**

`garmin_export/writers.py`:
```python
"""Append rows to a stable-schema CSV with dedupe on a key."""
import os
import pandas as pd


def append_rows(csv_path: str, rows: list[dict], columns: list[str],
                key) -> int:
    key_cols = [key] if isinstance(key, str) else list(key)
    parent = os.path.dirname(csv_path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    frames = []
    if os.path.exists(csv_path):
        frames.append(pd.read_csv(csv_path, dtype=str, keep_default_na=False))
    if rows:
        frames.append(pd.DataFrame(rows))
    if not frames:
        combined = pd.DataFrame(columns=columns)
    else:
        combined = pd.concat(frames, ignore_index=True)

    # Enforce declared schema: add missing cols blank, keep only declared cols.
    for col in columns:
        if col not in combined.columns:
            combined[col] = ""
    combined = combined[columns]

    # Stringify and blank-fill, then dedupe keeping the last occurrence.
    combined = combined.fillna("").astype(str)
    combined = combined.drop_duplicates(subset=key_cols, keep="last")

    combined.to_csv(csv_path, index=False)
    return len(combined)
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_writers.py -v`
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add garmin_export/writers.py tests/test_writers.py
git commit -m "feat: add stable-schema CSV append/dedupe writer"
```

---

## Task 4: Endpoint client with retry/backoff (`client.py`)

**Files:**
- Create: `garmin_export/client.py`
- Test: `tests/test_client.py`

**Interfaces:**
- Consumes: a Garmin-like object exposing methods (`get_activities`, `get_activity_details`, `get_activity_splits`, wellness getters). Not imported directly — passed in.
- Produces:
  - `call_with_retry(fn, *args, max_retries: int = 4, base_delay: float = 1.0, sleep=time.sleep, **kwargs)` — calls `fn(*args, **kwargs)`; on exceptions whose `str()` contains `"429"`, `"500"`, `"502"`, `"503"`, or `"504"`, retries with exponential backoff (`base_delay * 2**attempt`) up to `max_retries` times, then re-raises. Non-matching exceptions re-raise immediately. `sleep` is injectable for tests.

- [ ] **Step 1: Write the failing tests**

`tests/test_client.py`:
```python
import pytest
from garmin_export import client


def test_returns_result_no_retry():
    calls = []
    assert client.call_with_retry(lambda: calls.append(1) or "ok") == "ok"
    assert calls == [1]


def test_retries_on_429_then_succeeds():
    attempts = {"n": 0}
    slept = []

    def flaky():
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise RuntimeError("HTTP 429 Too Many Requests")
        return "done"

    out = client.call_with_retry(flaky, base_delay=0.5, sleep=slept.append)
    assert out == "done"
    assert attempts["n"] == 3
    assert slept == [0.5, 1.0]  # base*2**0, base*2**1


def test_non_retryable_reraises_immediately():
    def boom():
        raise ValueError("bad input 400")

    with pytest.raises(ValueError):
        client.call_with_retry(boom, sleep=lambda s: None)


def test_gives_up_after_max_retries():
    def always429():
        raise RuntimeError("503 unavailable")

    with pytest.raises(RuntimeError):
        client.call_with_retry(always429, max_retries=2, sleep=lambda s: None)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_client.py -v`
Expected: FAIL (no `client` module).

- [ ] **Step 3: Write minimal implementation**

`garmin_export/client.py`:
```python
"""Retry/backoff wrapper for throttled Garmin endpoint calls."""
import time

_RETRYABLE = ("429", "500", "502", "503", "504")


def call_with_retry(fn, *args, max_retries: int = 4, base_delay: float = 1.0,
                    sleep=time.sleep, **kwargs):
    attempt = 0
    while True:
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - broad by design; re-raised below
            msg = str(exc)
            retryable = any(code in msg for code in _RETRYABLE)
            if not retryable or attempt >= max_retries:
                raise
            sleep(base_delay * (2 ** attempt))
            attempt += 1
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_client.py -v`
Expected: 4 passed.

- [ ] **Step 5: Commit**

```bash
git add garmin_export/client.py tests/test_client.py
git commit -m "feat: add retry/backoff wrapper for Garmin calls"
```

---

## Task 5: Activity summary & split flatteners (`activities.py` — pure part)

**Files:**
- Create: `garmin_export/activities.py`
- Test: `tests/test_activities.py`
- Create: `tests/fixtures/__init__.py` (empty)

**Interfaces:**
- Consumes: `writers.append_rows` (Task 3) — used later in Task 8, not here.
- Produces:
  - `ACTIVITY_COLUMNS: list[str]` — exact order from the spec's `activities.csv`.
  - `SPLIT_COLUMNS: list[str]` — exact order from the spec's `activity_splits.csv`.
  - `STREAM_COLUMNS: list[str]` — exact order from the spec's stream CSV.
  - `flatten_activity(a: dict) -> dict` — maps one Garmin activity-summary dict to a row keyed by `ACTIVITY_COLUMNS`.
  - `flatten_splits(activity_id, splits_payload: dict) -> list[dict]` — maps a Garmin splits payload (`{"lapDTOs": [...]}`) to rows keyed by `SPLIT_COLUMNS`.
  - `flatten_stream(activity_id, details_payload: dict) -> list[dict]` — maps a Garmin activity-details payload to per-sample rows keyed by `STREAM_COLUMNS`.

**Note on Garmin field names:** the flatteners read from documented `garminconnect` response shapes using `.get()` so missing fields become `None` (→ blank on write). The mappings below are the source of truth for this project.

- [ ] **Step 1: Write the failing tests**

`tests/test_activities.py`:
```python
from garmin_export import activities as A


def test_flatten_activity_maps_core_fields():
    raw = {
        "activityId": 123,
        "startTimeLocal": "2026-07-01 06:30:00",
        "activityName": "Morning Run",
        "activityType": {"typeKey": "running"},
        "distance": 10000.0,
        "duration": 3000.0,
        "movingDuration": 2950.0,
        "averageSpeed": 3.33,
        "maxSpeed": 4.1,
        "averageHR": 150,
        "maxHR": 170,
        "averageRunningCadenceInStepsPerMinute": 176,
        "maxRunningCadenceInStepsPerMinute": 190,
        "avgStrideLength": 105.0,
        "elevationGain": 50.0,
        "elevationLoss": 48.0,
        "calories": 600,
        "avgPower": 280,
        "aerobicTrainingEffect": 3.2,
        "anaerobicTrainingEffect": 1.1,
        "vO2MaxValue": 52.0,
        "avgGroundContactTime": 240.0,
        "avgVerticalOscillation": 8.5,
        "minTemperature": 18.0,
    }
    row = A.flatten_activity(raw)
    assert row["activity_id"] == 123
    assert row["activity_type"] == "running"
    assert row["distance_m"] == 10000.0
    assert row["avg_hr"] == 150
    assert row["vo2max"] == 52.0
    # avg_pace_s_per_km derived from averageSpeed (m/s): 1000/3.33 ~= 300.3
    assert abs(row["avg_pace_s_per_km"] - 300.3) < 0.5
    assert set(row.keys()) == set(A.ACTIVITY_COLUMNS)


def test_flatten_activity_missing_fields_are_none():
    row = A.flatten_activity({"activityId": 9})
    assert row["activity_id"] == 9
    assert row["avg_hr"] is None
    assert row["avg_pace_s_per_km"] is None
    assert set(row.keys()) == set(A.ACTIVITY_COLUMNS)


def test_flatten_splits_maps_laps():
    payload = {"lapDTOs": [
        {"distance": 1000.0, "duration": 300.0, "movingDuration": 298.0,
         "averageSpeed": 3.33, "maxSpeed": 3.6, "averageHR": 150, "maxHR": 158,
         "averageRunCadence": 176, "maxRunCadence": 182,
         "elevationGain": 5.0, "elevationLoss": 4.0, "averagePower": 280,
         "calories": 60},
        {"distance": 1000.0, "duration": 290.0},
    ]}
    rows = A.flatten_splits(123, payload)
    assert len(rows) == 2
    assert rows[0]["activity_id"] == 123
    assert rows[0]["split_index"] == 0
    assert rows[0]["avg_hr"] == 150
    assert rows[1]["split_index"] == 1
    assert rows[1]["avg_hr"] is None
    assert set(rows[0].keys()) == set(A.SPLIT_COLUMNS)


def test_flatten_splits_empty():
    assert A.flatten_splits(1, {}) == []


def test_flatten_stream_maps_samples():
    payload = {
        "metricDescriptors": [
            {"key": "directTimestamp", "metricsIndex": 0},
            {"key": "sumElapsedDuration", "metricsIndex": 1},
            {"key": "sumDistance", "metricsIndex": 2},
            {"key": "directLatitude", "metricsIndex": 3},
            {"key": "directLongitude", "metricsIndex": 4},
            {"key": "directElevation", "metricsIndex": 5},
            {"key": "directSpeed", "metricsIndex": 6},
            {"key": "directHeartRate", "metricsIndex": 7},
            {"key": "directRunCadence", "metricsIndex": 8},
            {"key": "directPower", "metricsIndex": 9},
            {"key": "directVerticalOscillation", "metricsIndex": 10},
            {"key": "directGroundContactTime", "metricsIndex": 11},
        ],
        "activityDetailMetrics": [
            {"metrics": [1719808200000, 0.0, 0.0, 1.3, 103.8, 15.0, 3.3, 150,
                         176, 280, 8.5, 240.0]},
            {"metrics": [1719808201000, 1.0, 3.3, 1.3, 103.8, 15.1, 3.4, 151,
                         177, 281, 8.6, 241.0]},
        ],
    }
    rows = A.flatten_stream(123, payload)
    assert len(rows) == 2
    assert rows[0]["hr"] == 150
    assert rows[0]["distance_m"] == 0.0
    assert rows[1]["elapsed_s"] == 1.0
    assert set(rows[0].keys()) == set(A.STREAM_COLUMNS)


def test_flatten_stream_empty():
    assert A.flatten_stream(1, {}) == []
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_activities.py -v`
Expected: FAIL (no `activities` module).

- [ ] **Step 3: Write minimal implementation**

Create `tests/fixtures/__init__.py` (empty file).

`garmin_export/activities.py`:
```python
"""Fetch and flatten Garmin activities: summaries, splits, and streams."""

ACTIVITY_COLUMNS = [
    "activity_id", "start_time_local", "activity_name", "activity_type",
    "distance_m", "duration_s", "moving_duration_s", "avg_pace_s_per_km",
    "avg_speed_mps", "max_speed_mps", "avg_hr", "max_hr", "avg_cadence",
    "max_cadence", "avg_stride_length_cm", "elevation_gain_m",
    "elevation_loss_m", "calories", "avg_power_w", "training_effect_aerobic",
    "training_effect_anaerobic", "vo2max", "avg_ground_contact_ms",
    "avg_vertical_oscillation_mm", "temperature_c",
]

SPLIT_COLUMNS = [
    "activity_id", "split_index", "split_type", "distance_m", "duration_s",
    "moving_duration_s", "avg_pace_s_per_km", "avg_speed_mps", "max_speed_mps",
    "avg_hr", "max_hr", "avg_cadence", "max_cadence", "elevation_gain_m",
    "elevation_loss_m", "avg_power_w", "calories",
]

STREAM_COLUMNS = [
    "timestamp", "elapsed_s", "distance_m", "lat", "lon", "altitude_m",
    "speed_mps", "pace_s_per_km", "hr", "cadence", "power_w",
    "vertical_oscillation_mm", "ground_contact_ms",
]


def _pace_from_speed(speed_mps):
    """Seconds per km from m/s; None if speed missing or zero."""
    if not speed_mps:
        return None
    return 1000.0 / speed_mps


def flatten_activity(a: dict) -> dict:
    speed = a.get("averageSpeed")
    atype = a.get("activityType") or {}
    return {
        "activity_id": a.get("activityId"),
        "start_time_local": a.get("startTimeLocal"),
        "activity_name": a.get("activityName"),
        "activity_type": atype.get("typeKey") if isinstance(atype, dict) else atype,
        "distance_m": a.get("distance"),
        "duration_s": a.get("duration"),
        "moving_duration_s": a.get("movingDuration"),
        "avg_pace_s_per_km": _pace_from_speed(speed),
        "avg_speed_mps": speed,
        "max_speed_mps": a.get("maxSpeed"),
        "avg_hr": a.get("averageHR"),
        "max_hr": a.get("maxHR"),
        "avg_cadence": a.get("averageRunningCadenceInStepsPerMinute"),
        "max_cadence": a.get("maxRunningCadenceInStepsPerMinute"),
        "avg_stride_length_cm": a.get("avgStrideLength"),
        "elevation_gain_m": a.get("elevationGain"),
        "elevation_loss_m": a.get("elevationLoss"),
        "calories": a.get("calories"),
        "avg_power_w": a.get("avgPower"),
        "training_effect_aerobic": a.get("aerobicTrainingEffect"),
        "training_effect_anaerobic": a.get("anaerobicTrainingEffect"),
        "vo2max": a.get("vO2MaxValue"),
        "avg_ground_contact_ms": a.get("avgGroundContactTime"),
        "avg_vertical_oscillation_mm": a.get("avgVerticalOscillation"),
        "temperature_c": a.get("minTemperature"),
    }


def flatten_splits(activity_id, splits_payload: dict) -> list[dict]:
    laps = (splits_payload or {}).get("lapDTOs") or []
    rows = []
    for idx, lap in enumerate(laps):
        speed = lap.get("averageSpeed")
        rows.append({
            "activity_id": activity_id,
            "split_index": idx,
            "split_type": lap.get("lapDurationType") or lap.get("intensityType"),
            "distance_m": lap.get("distance"),
            "duration_s": lap.get("duration"),
            "moving_duration_s": lap.get("movingDuration"),
            "avg_pace_s_per_km": _pace_from_speed(speed),
            "avg_speed_mps": speed,
            "max_speed_mps": lap.get("maxSpeed"),
            "avg_hr": lap.get("averageHR"),
            "max_hr": lap.get("maxHR"),
            "avg_cadence": lap.get("averageRunCadence"),
            "max_cadence": lap.get("maxRunCadence"),
            "elevation_gain_m": lap.get("elevationGain"),
            "elevation_loss_m": lap.get("elevationLoss"),
            "avg_power_w": lap.get("averagePower"),
            "calories": lap.get("calories"),
        })
    return rows


# Maps stream output column -> Garmin metricDescriptor key.
_STREAM_KEY_MAP = {
    "timestamp": "directTimestamp",
    "elapsed_s": "sumElapsedDuration",
    "distance_m": "sumDistance",
    "lat": "directLatitude",
    "lon": "directLongitude",
    "altitude_m": "directElevation",
    "speed_mps": "directSpeed",
    "hr": "directHeartRate",
    "cadence": "directRunCadence",
    "power_w": "directPower",
    "vertical_oscillation_mm": "directVerticalOscillation",
    "ground_contact_ms": "directGroundContactTime",
}


def flatten_stream(activity_id, details_payload: dict) -> list[dict]:
    payload = details_payload or {}
    descriptors = payload.get("metricDescriptors") or []
    samples = payload.get("activityDetailMetrics") or []
    if not descriptors or not samples:
        return []

    # key -> column index within each sample's "metrics" list.
    index_by_key = {d.get("key"): d.get("metricsIndex") for d in descriptors}

    rows = []
    for sample in samples:
        metrics = sample.get("metrics") or []

        def val(gkey):
            i = index_by_key.get(gkey)
            if i is None or i >= len(metrics):
                return None
            return metrics[i]

        row = {col: val(gkey) for col, gkey in _STREAM_KEY_MAP.items()}
        row["pace_s_per_km"] = _pace_from_speed(row.get("speed_mps"))
        rows.append(row)
    return rows
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_activities.py -v`
Expected: 6 passed.

- [ ] **Step 5: Commit**

```bash
git add garmin_export/activities.py tests/test_activities.py tests/fixtures/__init__.py
git commit -m "feat: add activity summary/split/stream flatteners"
```

---

## Task 6: Daily wellness flattener (`wellness.py` — pure part)

**Files:**
- Create: `garmin_export/wellness.py`
- Test: `tests/test_wellness.py`

**Interfaces:**
- Consumes: nothing pure (fetch part added in Task 8 uses `client` + a Garmin object).
- Produces:
  - `WELLNESS_COLUMNS: list[str]` — exact order from the spec's `wellness_daily.csv`.
  - `flatten_wellness(date_str: str, stats: dict, sleep: dict, hrv: dict) -> dict` — combines Garmin's daily stats, sleep, and HRV payloads for one `date_str` (ISO `YYYY-MM-DD`) into a single row keyed by `WELLNESS_COLUMNS`. Any of `stats`/`sleep`/`hrv` may be `{}` or `None`.

- [ ] **Step 1: Write the failing tests**

`tests/test_wellness.py`:
```python
from garmin_export import wellness as W


def test_flatten_wellness_combines_sources():
    stats = {
        "restingHeartRate": 48, "maxHeartRate": 185,
        "averageStressLevel": 32, "totalSteps": 12000,
        "floorsAscended": 10, "bodyBatteryHighestValue": 95,
        "bodyBatteryLowestValue": 20, "vO2MaxValue": 52.0,
        "weight": 70000,
    }
    sleep = {"dailySleepDTO": {
        "sleepTimeSeconds": 27000, "deepSleepSeconds": 6000,
        "lightSleepSeconds": 15000, "remSleepSeconds": 5000,
        "awakeSleepSeconds": 1000, "sleepScores": {"overall": {"value": 82}},
    }}
    hrv = {"hrvSummary": {"lastNightAvg": 65, "status": "BALANCED"}}
    row = W.flatten_wellness("2026-07-01", stats, sleep, hrv)
    assert row["date"] == "2026-07-01"
    assert row["resting_hr"] == 48
    assert row["sleep_duration_s"] == 27000
    assert row["deep_sleep_s"] == 6000
    assert row["sleep_score"] == 82
    assert row["hrv_avg_ms"] == 65
    assert row["hrv_status"] == "BALANCED"
    assert row["steps"] == 12000
    assert row["weight_kg"] == 70.0  # grams -> kg
    assert set(row.keys()) == set(W.WELLNESS_COLUMNS)


def test_flatten_wellness_all_missing():
    row = W.flatten_wellness("2026-07-02", None, None, None)
    assert row["date"] == "2026-07-02"
    assert row["resting_hr"] is None
    assert row["sleep_score"] is None
    assert row["hrv_avg_ms"] is None
    assert set(row.keys()) == set(W.WELLNESS_COLUMNS)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_wellness.py -v`
Expected: FAIL (no `wellness` module).

- [ ] **Step 3: Write minimal implementation**

`garmin_export/wellness.py`:
```python
"""Fetch and flatten Garmin daily wellness metrics."""

WELLNESS_COLUMNS = [
    "date", "resting_hr", "max_hr", "avg_stress", "sleep_duration_s",
    "deep_sleep_s", "light_sleep_s", "rem_sleep_s", "awake_s", "sleep_score",
    "body_battery_high", "body_battery_low", "hrv_avg_ms", "hrv_status",
    "steps", "floors", "vo2max_running", "weight_kg",
]


def _grams_to_kg(grams):
    if grams is None:
        return None
    return grams / 1000.0


def flatten_wellness(date_str: str, stats: dict, sleep: dict,
                     hrv: dict) -> dict:
    stats = stats or {}
    sleep_dto = (sleep or {}).get("dailySleepDTO") or {}
    scores = sleep_dto.get("sleepScores") or {}
    overall = scores.get("overall") or {}
    hrv_summary = (hrv or {}).get("hrvSummary") or {}

    return {
        "date": date_str,
        "resting_hr": stats.get("restingHeartRate"),
        "max_hr": stats.get("maxHeartRate"),
        "avg_stress": stats.get("averageStressLevel"),
        "sleep_duration_s": sleep_dto.get("sleepTimeSeconds"),
        "deep_sleep_s": sleep_dto.get("deepSleepSeconds"),
        "light_sleep_s": sleep_dto.get("lightSleepSeconds"),
        "rem_sleep_s": sleep_dto.get("remSleepSeconds"),
        "awake_s": sleep_dto.get("awakeSleepSeconds"),
        "sleep_score": overall.get("value"),
        "body_battery_high": stats.get("bodyBatteryHighestValue"),
        "body_battery_low": stats.get("bodyBatteryLowestValue"),
        "hrv_avg_ms": hrv_summary.get("lastNightAvg"),
        "hrv_status": hrv_summary.get("status"),
        "steps": stats.get("totalSteps"),
        "floors": stats.get("floorsAscended"),
        "vo2max_running": stats.get("vO2MaxValue"),
        "weight_kg": _grams_to_kg(stats.get("weight")),
    }
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_wellness.py -v`
Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add garmin_export/wellness.py tests/test_wellness.py
git commit -m "feat: add daily wellness flattener"
```

---

## Task 7: Authentication with token cache & MFA (`auth.py`)

**Files:**
- Create: `garmin_export/auth.py`
- Test: `tests/test_auth.py`

**Interfaces:**
- Consumes: `garminconnect.Garmin`, `dotenv.load_dotenv`, env vars `GARMIN_EMAIL`/`GARMIN_PASSWORD`.
- Produces:
  - `TOKEN_DIR: str` — `~/.garmin_export` expanded.
  - `get_client(token_dir: str = TOKEN_DIR, mfa_prompt=input, garmin_factory=None) -> Garmin` — Tries to resume a session from `token_dir`; on failure, reads credentials from env, logs in (supplying an MFA code from `mfa_prompt` when Garmin requests one), saves tokens to `token_dir`, and returns a logged-in client. `garmin_factory` is injectable for tests (defaults to real `garminconnect.Garmin`).

**Note:** `garminconnect==0.2.25` supports token resume via `Garmin(); garmin.login(tokenstore)` and MFA via the `Garmin(..., prompt_mfa=callable)` constructor arg / `return_on_mfa`. This task uses the `prompt_mfa` callable pattern so MFA is handled inside `login()`.

- [ ] **Step 1: Write the failing tests**

`tests/test_auth.py`:
```python
from garmin_export import auth


class FakeGarmin:
    instances = []

    def __init__(self, email=None, password=None, prompt_mfa=None):
        self.email = email
        self.password = password
        self.prompt_mfa = prompt_mfa
        self.resumed_from = None
        self.logged_in_with_token = None
        self.dumped_to = None
        FakeGarmin.instances.append(self)

    def login(self, tokenstore=None):
        # Simulate: resume attempt with a tokenstore that doesn't exist fails.
        if tokenstore is not None and self._token_missing:
            raise FileNotFoundError("no tokens")
        self.logged_in_with_token = tokenstore
        return True

    def garth_dump(self, path):
        self.dumped_to = path


def _factory(token_missing):
    def make(**kwargs):
        g = FakeGarmin(**kwargs)
        g._token_missing = token_missing
        return g
    return make


def test_resumes_from_existing_tokens(tmp_path, monkeypatch):
    FakeGarmin.instances.clear()
    client = auth.get_client(
        token_dir=str(tmp_path),
        garmin_factory=_factory(token_missing=False),
    )
    assert client.logged_in_with_token == str(tmp_path)
    assert client.dumped_to is None  # no fresh login needed


def test_fresh_login_when_no_tokens(tmp_path, monkeypatch):
    FakeGarmin.instances.clear()
    monkeypatch.setenv("GARMIN_EMAIL", "e@x.com")
    monkeypatch.setenv("GARMIN_PASSWORD", "pw")
    client = auth.get_client(
        token_dir=str(tmp_path),
        garmin_factory=_factory(token_missing=True),
        mfa_prompt=lambda _: "123456",
    )
    assert client.email == "e@x.com"
    assert client.password == "pw"
    assert client.dumped_to == str(tmp_path)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_auth.py -v`
Expected: FAIL (no `auth` module).

- [ ] **Step 3: Write minimal implementation**

`garmin_export/auth.py`:
```python
"""Garmin login with token-cache resume and interactive MFA."""
import os
from dotenv import load_dotenv

TOKEN_DIR = os.path.expanduser("~/.garmin_export")


def _default_factory(**kwargs):
    from garminconnect import Garmin
    return Garmin(**kwargs)


def get_client(token_dir: str = TOKEN_DIR, mfa_prompt=input,
               garmin_factory=None):
    factory = garmin_factory or _default_factory
    os.makedirs(token_dir, exist_ok=True)

    # 1. Try to resume an existing session from cached tokens.
    try:
        client = factory()
        client.login(tokenstore=token_dir)
        return client
    except Exception:  # noqa: BLE001 - any resume failure -> fresh login
        pass

    # 2. Fresh login using credentials, handling MFA via prompt callback.
    load_dotenv()
    email = os.environ["GARMIN_EMAIL"]
    password = os.environ["GARMIN_PASSWORD"]
    client = factory(email=email, password=password, prompt_mfa=mfa_prompt)
    client.login()
    client.garth_dump(token_dir)
    return client
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_auth.py -v`
Expected: 2 passed.

- [ ] **Step 5: Commit**

```bash
git add garmin_export/auth.py tests/test_auth.py
git commit -m "feat: add Garmin auth with token cache and MFA"
```

---

## Task 8: Fetch orchestration functions (`activities.py` + `wellness.py` fetch parts)

**Files:**
- Modify: `garmin_export/activities.py`
- Modify: `garmin_export/wellness.py`
- Test: `tests/test_fetch.py`

**Interfaces:**
- Consumes: `client.call_with_retry` (Task 4), the flatteners and column lists (Tasks 5/6), `writers.append_rows` (Task 3).
- Produces:
  - `activities.fetch_activities(garmin, since: str | None, page_size: int = 100, sleep=time.sleep) -> list[dict]` — pages through `garmin.get_activities(start, limit)` newest-first, stopping once `startTimeLocal <= since` (or exhausted); returns **raw** activity dicts strictly newer than `since`, oldest-first.
  - `activities.fetch_splits_raw(garmin, activity_id) -> dict` — `call_with_retry(garmin.get_activity_splits, activity_id)`.
  - `activities.fetch_stream_raw(garmin, activity_id) -> dict` — `call_with_retry(garmin.get_activity_details, activity_id, maxchart=..., maxpoly=...)` (details include metric samples).
  - `wellness.fetch_day(garmin, date_str) -> dict` — returns `{"stats":..., "sleep":..., "hrv":...}` raw payloads for one day, each via `call_with_retry`.
  - `wellness.iter_dates(since: str | None, today: str) -> list[str]` — inclusive list of ISO dates from `since`+1 day (or a default lookback if `since` is None) through `today`.

- [ ] **Step 1: Write the failing tests**

`tests/test_fetch.py`:
```python
from garmin_export import activities as A
from garmin_export import wellness as W


class FakeGarmin:
    def __init__(self, pages):
        self._pages = pages  # list of lists (per get_activities call)
        self.calls = []

    def get_activities(self, start, limit):
        self.calls.append((start, limit))
        idx = start // limit
        return self._pages[idx] if idx < len(self._pages) else []

    def get_activity_splits(self, aid):
        return {"aid": aid, "lapDTOs": []}

    def get_activity_details(self, aid, **kwargs):
        return {"aid": aid}

    def get_stats(self, d):
        return {"day": d, "restingHeartRate": 50}

    def get_sleep_data(self, d):
        return {"day": d}

    def get_hrv_data(self, d):
        return {"day": d}


def test_fetch_activities_stops_at_watermark():
    pages = [[
        {"activityId": 3, "startTimeLocal": "2026-07-03 06:00:00"},
        {"activityId": 2, "startTimeLocal": "2026-07-02 06:00:00"},
        {"activityId": 1, "startTimeLocal": "2026-07-01 06:00:00"},
    ]]
    g = FakeGarmin(pages)
    out = A.fetch_activities(g, since="2026-07-02 06:00:00", page_size=100,
                             sleep=lambda s: None)
    ids = [a["activityId"] for a in out]
    assert ids == [3]  # strictly newer than watermark, oldest-first


def test_fetch_activities_all_when_no_watermark():
    pages = [
        [{"activityId": 2, "startTimeLocal": "2026-07-02 06:00:00"}],
        [{"activityId": 1, "startTimeLocal": "2026-07-01 06:00:00"}],
        [],
    ]
    g = FakeGarmin(pages)
    out = A.fetch_activities(g, since=None, page_size=1, sleep=lambda s: None)
    ids = [a["activityId"] for a in out]
    assert ids == [1, 2]


def test_fetch_splits_and_stream_raw():
    g = FakeGarmin([])
    assert A.fetch_splits_raw(g, 5)["aid"] == 5
    assert A.fetch_stream_raw(g, 5)["aid"] == 5


def test_iter_dates_inclusive():
    out = W.iter_dates("2026-07-01", "2026-07-04")
    assert out == ["2026-07-02", "2026-07-03", "2026-07-04"]


def test_iter_dates_default_lookback_when_none():
    out = W.iter_dates(None, "2026-07-04")
    assert out[-1] == "2026-07-04"
    assert len(out) >= 1


def test_fetch_day_bundles_sources():
    g = FakeGarmin([])
    day = W.fetch_day(g, "2026-07-01")
    assert day["stats"]["restingHeartRate"] == 50
    assert day["sleep"]["day"] == "2026-07-01"
    assert day["hrv"]["day"] == "2026-07-01"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_fetch.py -v`
Expected: FAIL (functions not defined).

- [ ] **Step 3: Write minimal implementation**

Append to `garmin_export/activities.py`:
```python
import time
from datetime import datetime
from garmin_export.client import call_with_retry


def fetch_activities(garmin, since, page_size: int = 100,
                     sleep=time.sleep) -> list[dict]:
    """Page newest-first through activities, keeping those newer than `since`."""
    collected = []
    start = 0
    while True:
        batch = call_with_retry(garmin.get_activities, start, page_size)
        if not batch:
            break
        stop = False
        for act in batch:
            ts = act.get("startTimeLocal")
            if since is not None and ts is not None and ts <= since:
                stop = True
                break
            collected.append(act)
        if stop or len(batch) < page_size:
            break
        start += page_size
        sleep(1.0)
    collected.reverse()  # oldest-first
    return collected


def fetch_splits_raw(garmin, activity_id) -> dict:
    return call_with_retry(garmin.get_activity_splits, activity_id)


def fetch_stream_raw(garmin, activity_id) -> dict:
    return call_with_retry(garmin.get_activity_details, activity_id)
```

Append to `garmin_export/wellness.py`:
```python
import time
from datetime import date, timedelta
from garmin_export.client import call_with_retry

_DEFAULT_LOOKBACK_DAYS = 3650  # ~10 years on first run


def iter_dates(since, today: str) -> list[str]:
    end = date.fromisoformat(today)
    if since is None:
        start = end - timedelta(days=_DEFAULT_LOOKBACK_DAYS)
    else:
        start = date.fromisoformat(since[:10]) + timedelta(days=1)
    out = []
    cur = start
    while cur <= end:
        out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


def fetch_day(garmin, date_str: str) -> dict:
    return {
        "stats": call_with_retry(garmin.get_stats, date_str),
        "sleep": call_with_retry(garmin.get_sleep_data, date_str),
        "hrv": call_with_retry(garmin.get_hrv_data, date_str),
    }
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_fetch.py -v`
Expected: 6 passed.

- [ ] **Step 5: Commit**

```bash
git add garmin_export/activities.py garmin_export/wellness.py tests/test_fetch.py
git commit -m "feat: add fetch/pagination for activities and wellness"
```

---

## Task 9: CLI orchestration (`cli.py`)

**Files:**
- Create: `garmin_export/cli.py`
- Create: `garmin_export/__main__.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: everything from Tasks 2–8.
- Produces:
  - `run_pull(garmin, data_dir: str, state_path: str, today: str, logger=print, sleep=time.sleep) -> dict` — executes the full incremental pull and returns a summary dict `{"activities": int, "splits": int, "streams": int, "wellness_days": int, "errors": int}`. Writes CSVs under `data_dir`, updates watermarks in `state_path`, logs per-item errors via `logger`. Pure orchestration — the live `garmin` client and `today` are injected.
  - `main(argv=None) -> int` — parses the `pull` subcommand, builds paths (`data/`, `.sync_state.json`), computes `today` from the system clock, calls `auth.get_client()` and `run_pull`, prints the summary. Returns exit code.

- [ ] **Step 1: Write the failing test**

`tests/test_cli.py`:
```python
import os
from garmin_export import cli


class FakeGarmin:
    def get_activities(self, start, limit):
        if start > 0:
            return []
        return [
            {"activityId": 1, "startTimeLocal": "2026-07-01 06:00:00",
             "distance": 5000.0, "averageSpeed": 3.0,
             "activityType": {"typeKey": "running"}},
        ]

    def get_activity_splits(self, aid):
        return {"lapDTOs": [{"distance": 1000.0, "duration": 300.0,
                             "averageSpeed": 3.0}]}

    def get_activity_details(self, aid, **kw):
        return {
            "metricDescriptors": [
                {"key": "directTimestamp", "metricsIndex": 0},
                {"key": "directHeartRate", "metricsIndex": 1},
            ],
            "activityDetailMetrics": [{"metrics": [1719808200000, 150]}],
        }

    def get_stats(self, d):
        return {"restingHeartRate": 48, "totalSteps": 100}

    def get_sleep_data(self, d):
        return {"dailySleepDTO": {"sleepTimeSeconds": 27000}}

    def get_hrv_data(self, d):
        return {"hrvSummary": {"lastNightAvg": 60}}


def test_run_pull_writes_all_csvs_and_state(tmp_path):
    data_dir = str(tmp_path / "data")
    state_path = str(tmp_path / ".sync_state.json")
    summary = cli.run_pull(FakeGarmin(), data_dir, state_path,
                           today="2026-07-01", sleep=lambda s: None)

    assert summary["activities"] == 1
    assert summary["splits"] == 1
    assert summary["streams"] == 1
    assert summary["wellness_days"] == 1
    assert summary["errors"] == 0

    assert os.path.exists(os.path.join(data_dir, "activities.csv"))
    assert os.path.exists(os.path.join(data_dir, "activity_splits.csv"))
    assert os.path.exists(os.path.join(data_dir, "activity_streams", "1.csv"))
    assert os.path.exists(os.path.join(data_dir, "wellness_daily.csv"))
    assert os.path.exists(state_path)


def test_run_pull_is_idempotent_second_run_adds_nothing(tmp_path):
    data_dir = str(tmp_path / "data")
    state_path = str(tmp_path / ".sync_state.json")
    g = FakeGarmin()
    cli.run_pull(g, data_dir, state_path, today="2026-07-01",
                 sleep=lambda s: None)
    summary2 = cli.run_pull(g, data_dir, state_path, today="2026-07-01",
                            sleep=lambda s: None)
    # Watermark advanced past activity 1; second run finds nothing new.
    assert summary2["activities"] == 0


def test_run_pull_continues_on_item_error(tmp_path):
    data_dir = str(tmp_path / "data")
    state_path = str(tmp_path / ".sync_state.json")

    class BadStream(FakeGarmin):
        def get_activity_details(self, aid, **kw):
            raise RuntimeError("boom")

    summary = cli.run_pull(BadStream(), data_dir, state_path,
                           today="2026-07-01", sleep=lambda s: None,
                           logger=lambda *a: None)
    assert summary["errors"] >= 1
    assert summary["activities"] == 1  # summary still written
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/test_cli.py -v`
Expected: FAIL (no `cli` module).

- [ ] **Step 3: Write minimal implementation**

`garmin_export/cli.py`:
```python
"""Orchestrate an incremental Garmin -> CSV pull."""
import argparse
import os
import time
from datetime import date, timedelta

from garmin_export import activities as A
from garmin_export import wellness as W
from garmin_export import state as S
from garmin_export import auth
from garmin_export.writers import append_rows


def run_pull(garmin, data_dir: str, state_path: str, today: str,
             logger=print, sleep=time.sleep) -> dict:
    os.makedirs(data_dir, exist_ok=True)
    st = S.load_state(state_path)
    summary = {"activities": 0, "splits": 0, "streams": 0,
               "wellness_days": 0, "errors": 0}

    activities_csv = os.path.join(data_dir, "activities.csv")
    splits_csv = os.path.join(data_dir, "activity_splits.csv")
    streams_dir = os.path.join(data_dir, "activity_streams")

    # --- Activities, splits, streams ---
    since_act = S.get_last_activity_start(st)
    try:
        raw_acts = A.fetch_activities(garmin, since_act, sleep=sleep)
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR fetching activities: {exc}")
        raw_acts = []
        summary["errors"] += 1

    for act in raw_acts:
        aid = act.get("activityId")
        try:
            append_rows(activities_csv, [A.flatten_activity(act)],
                        A.ACTIVITY_COLUMNS, "activity_id")
            summary["activities"] += 1
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR activity {aid}: {exc}")
            summary["errors"] += 1
            continue

        try:
            splits = A.flatten_splits(aid, A.fetch_splits_raw(garmin, aid))
            if splits:
                append_rows(splits_csv, splits, A.SPLIT_COLUMNS,
                            ("activity_id", "split_index"))
                summary["splits"] += len(splits)
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR splits {aid}: {exc}")
            summary["errors"] += 1

        stream_path = os.path.join(streams_dir, f"{aid}.csv")
        if not os.path.exists(stream_path):
            try:
                stream = A.flatten_stream(aid, A.fetch_stream_raw(garmin, aid))
                if stream:
                    append_rows(stream_path, stream, A.STREAM_COLUMNS,
                                "timestamp")
                    summary["streams"] += 1
            except Exception as exc:  # noqa: BLE001
                logger(f"ERROR stream {aid}: {exc}")
                summary["errors"] += 1

        # Advance activity watermark only past a fully-processed activity.
        ts = act.get("startTimeLocal")
        if ts:
            S.set_last_activity_start(st, ts)
            S.save_state(state_path, st)
        sleep(1.0)

    # --- Daily wellness ---
    # First run backfills wellness from the earliest activity's date (so every
    # training day has matching recovery data); later runs resume from the
    # watermark. iter_dates starts at since+1 day, so we pass (earliest - 1 day)
    # to make the earliest activity's own day inclusive.
    wellness_csv = os.path.join(data_dir, "wellness_daily.csv")
    since_well = S.get_last_wellness_date(st)
    if since_well is None:
        earliest_ts = raw_acts[0].get("startTimeLocal") if raw_acts else None
        if earliest_ts:
            anchor = date.fromisoformat(earliest_ts[:10]) - timedelta(days=1)
        else:
            anchor = date.fromisoformat(today) - timedelta(days=1)
        since_well = anchor.isoformat()
    for day in W.iter_dates(since_well, today):
        try:
            payloads = W.fetch_day(garmin, day)
            row = W.flatten_wellness(day, payloads["stats"],
                                     payloads["sleep"], payloads["hrv"])
            append_rows(wellness_csv, [row], W.WELLNESS_COLUMNS, "date")
            summary["wellness_days"] += 1
            S.set_last_wellness_date(st, day)
            S.save_state(state_path, st)
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR wellness {day}: {exc}")
            summary["errors"] += 1
        sleep(1.0)

    return summary


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="garmin_export")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("pull", help="Pull new Garmin data into CSVs")
    args = parser.parse_args(argv)

    if args.command == "pull":
        data_dir = os.path.join(os.getcwd(), "data")
        state_path = os.path.join(os.getcwd(), ".sync_state.json")
        today = date.today().isoformat()
        client = auth.get_client()
        summary = run_pull(client, data_dir, state_path, today)
        print(
            f"Done: {summary['activities']} activities, "
            f"{summary['splits']} splits, {summary['streams']} streams, "
            f"{summary['wellness_days']} wellness days, "
            f"{summary['errors']} errors."
        )
        return 0
    return 1
```

`garmin_export/__main__.py`:
```python
import sys
from garmin_export.cli import main

if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_cli.py -v`
Expected: 3 passed.

- [ ] **Step 5: Run the full suite**

Run: `pytest -v`
Expected: all tests pass (state, writers, client, activities, wellness, fetch, auth, cli).

- [ ] **Step 6: Commit**

```bash
git add garmin_export/cli.py garmin_export/__main__.py tests/test_cli.py
git commit -m "feat: add CLI pull orchestration"
```

---

## Task 10: README & end-to-end manual verification

**Files:**
- Create: `README.md`

**Interfaces:**
- Consumes: the whole package.
- Produces: user-facing run instructions. No new code.

- [ ] **Step 1: Write `README.md`**

````markdown
# Garmin Data Export

Pulls your Garmin Connect history into CSVs for analysis.

## Setup

```bash
pip install -r requirements.txt
cp .env.example .env   # then edit with your Garmin email/password
```

## Run

```bash
python -m garmin_export pull
```

First run logs in (enter the MFA code when prompted) and pulls all history.
Later runs reuse the cached session and fetch only new data.

## Output (under `data/`)

- `activities.csv` — one row per run (distance, pace, HR, cadence, TE, VO2max…).
- `activity_splits.csv` — one row per lap/split.
- `activity_streams/<activity_id>.csv` — second-by-second samples per run.
- `wellness_daily.csv` — one row per day (resting HR, sleep, stress, HRV, steps…).

Watermarks are stored in `.sync_state.json`; delete it to force a full re-pull.
````

- [ ] **Step 2: Manual end-to-end verification**

With a real account and a populated `.env`:
Run: `python -m garmin_export pull`
Expected: login (MFA prompt on first run) succeeds; a summary line prints; `data/activities.csv`, `data/activity_splits.csv`, at least one file under `data/activity_streams/`, and `data/wellness_daily.csv` exist and open in pandas. Re-running prints `0 activities` for already-synced data.

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "docs: add usage README"
```

---

## Self-Review Notes

- **Spec coverage:** auth/token/MFA (Task 7); client retry/backoff (Task 4); state watermarks (Task 2); stable-schema CSV writer (Task 3); activities/splits/streams schemas + flatten + fetch (Tasks 5, 8); wellness schema + flatten + fetch (Tasks 6, 8); incremental/idempotent + per-item error handling + end summary (Task 9); dependencies + `.env.example` (Task 1); README (Task 10). All spec sections mapped.
- **Types consistent:** `ACTIVITY_COLUMNS`/`SPLIT_COLUMNS`/`STREAM_COLUMNS`/`WELLNESS_COLUMNS`, `flatten_*`, `fetch_*`, `append_rows(csv_path, rows, columns, key)`, `run_pull(...)` signatures match across tasks.
- **Deferred verification:** exact Garmin JSON field names in Tasks 5/6/8 are based on documented `garminconnect` shapes; Task 10's manual run is where any real-API field-name drift is caught and corrected.
