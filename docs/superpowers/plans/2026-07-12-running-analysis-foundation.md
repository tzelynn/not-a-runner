# Running-Analysis Foundation + Analysis Layer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the `running_analysis/` package — a decoupled downstream layer that reads the `garmin_export/` CSVs and produces grounded, interpretable performance analysis for a single runner.

**Architecture:** Pure functions with injected I/O, a single CSV-read choke point (`loaders.py`), science defaults centralized in `config.py`, and a `run_analysis(...)` orchestrator that emits a markdown report + CSVs + PNG charts. Foundation modules (loaders → gap/environment/zones → load/efficiency → athlete → performance) feed three analysis modules (factors, trends, progression).

**Tech Stack:** Python 3.10+, pandas, numpy, scipy, scikit-learn, matplotlib (Agg backend); pytest.

## Global Constraints

- Python **3.10+** (uses `X | None` unions, `datetime.date`). Always invoke via `.venv/bin/python`.
- New runtime deps limited to exactly **numpy, scipy, scikit-learn, matplotlib** (pinned), added to `requirements.txt`. Existing runtime deps: `garminconnect`, `pandas`, `python-dotenv`.
- `running_analysis/` **never imports from `garmin_export/`**. The only contract is the four CSV files and their headers.
- **`loaders.py` is the only module that reads `data/*.csv`.** All impure inputs (paths, `today`, logger) are injected into `run_analysis`; only `main()` touches the real world.
- Science defaults live only in `config.py` as a frozen `AnalysisConfig`; every function takes `cfg: AnalysisConfig = DEFAULTS`.
- Tests: real file I/O via `tmp_path`, synthetic-data injection (no library mocking), output pristine. Run with `.venv/bin/python -m pytest tests/analysis -q` and `-W error::FutureWarning`.
- Commit style: conventional commits. Branch is `feat/running-analysis-foundation` (off the working branch); do not commit to `main`/`master`. Add the trailer `Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>` to commit messages.
- **CSV read contract:** the export writes every cell as a string, blanks for missing (never NaN). Read with `dtype=str, keep_default_na=False`, then coerce numerics with `pd.to_numeric(..., errors="coerce")` (blank `""` → `NaN`) and dates with `pd.to_datetime`.

## Shared signatures (defined across tasks; repeated here so tasks read in any order)

```
config.AnalysisConfig            # frozen dataclass, all science defaults; module const DEFAULTS
loaders.load_activities(data_dir: Path, running_only: bool = True) -> pd.DataFrame
loaders.load_splits(data_dir: Path) -> pd.DataFrame
loaders.load_wellness(data_dir: Path) -> pd.DataFrame
loaders.load_stream(data_dir: Path, activity_id: str) -> pd.DataFrame
loaders.iter_streams(data_dir: Path) -> Iterator[tuple[str, pd.DataFrame]]
gap.grade_adjust_factor(grade: float, cfg=DEFAULTS) -> float
gap.gap_pace(stream: pd.DataFrame, cfg=DEFAULTS) -> float | None      # flat-equiv sec/km
environment.temp_slowdown_pct(temp_c: float, cfg=DEFAULTS) -> float
environment.neutralize_pace_for_temp(pace_s_per_km: float, temp_c: float, cfg=DEFAULTS) -> float
zones.vdot_from_effort(dist_m: float, time_s: float) -> float
zones.velocity_at_vdot(vdot: float, time_s: float) -> float          # m/min
zones.hr_zones(hr_max: float, hr_rest: float) -> dict[str, tuple[float, float]]
zones.pace_zones(vdot: float) -> dict[str, tuple[float, float]]      # sec/km (lo=fast, hi=slow)
load.trimp_from_stream(stream, hr_max, hr_rest, cfg=DEFAULTS) -> float | None
load.daily_load_series(daily_trimp: dict[str, float]) -> pd.Series
load.acwr_series(daily_load: pd.Series, cfg=DEFAULTS) -> pd.DataFrame
load.fitness_fatigue(daily_load: pd.Series, cfg=DEFAULTS) -> pd.DataFrame
efficiency.efficiency_factor(stream, cfg=DEFAULTS) -> float | None
efficiency.decoupling_pct(stream, cfg=DEFAULTS) -> float | None
athlete.AthleteProfile                                               # frozen dataclass
athlete.derive_profile(activities, wellness, cfg=DEFAULTS) -> AthleteProfile
performance.performance_index(activity_row, stream, profile, cfg=DEFAULTS) -> float | None
performance.performance_table(activities, streams_by_id, profile, cfg=DEFAULTS) -> pd.DataFrame
trends.CriticalSpeedFit                                              # frozen dataclass
trends.fit_critical_speed(efforts: list[tuple[float, float]], cfg=DEFAULTS) -> CriticalSpeedFit
trends.pacing_strategy(stream: pd.DataFrame) -> str
factors.FactorResult                                                 # frozen dataclass
factors.attribute_factors(feature_table, target_col: str, time_col: str, cfg=DEFAULTS) -> FactorResult
progression.progression_metrics(perf_table, activities, cfg=DEFAULTS) -> dict[str, pd.DataFrame]
charts.save_line_chart(series_map, title, ylabel, out_path) -> Path
reports.write_report(results: dict, out_dir: Path) -> Path
cli.run_analysis(data_dir, out_dir, today, logger=print, cfg=DEFAULTS) -> dict
cli.main(argv: list[str] | None = None) -> int
```

---

### Task 1: Package scaffold + dependencies

**Files:**
- Create: `running_analysis/__init__.py`
- Create: `tests/analysis/__init__.py`
- Modify: `requirements.txt`

**Interfaces:**
- Consumes: nothing.
- Produces: the importable `running_analysis` package and the test package `tests/analysis`.

- [ ] **Step 1: Create the package markers**

`running_analysis/__init__.py`:
```python
"""Personal running-analysis layer: consumes garmin_export CSVs."""
```

`tests/analysis/__init__.py`:
```python
```
(empty file)

- [ ] **Step 2: Add dependencies to `requirements.txt`**

Append these lines (pin to the latest stable resolved at install time; the versions below are floors known to work with Python 3.10+):
```
numpy==2.1.3
scipy==1.14.1
scikit-learn==1.5.2
matplotlib==3.9.2
```

- [ ] **Step 3: Install and verify import**

Run: `.venv/bin/pip install -r requirements-dev.txt && .venv/bin/python -c "import numpy, scipy, sklearn, matplotlib, running_analysis; print('ok')"`
Expected: prints `ok`.

- [ ] **Step 4: Commit**

```bash
git add running_analysis/__init__.py tests/analysis/__init__.py requirements.txt
git commit -m "feat: scaffold running_analysis package and add analysis deps"
```

---

### Task 2: `config.py` — centralized science defaults

**Files:**
- Create: `running_analysis/config.py`
- Test: `tests/analysis/test_config.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `AnalysisConfig` (frozen dataclass) and `DEFAULTS = AnalysisConfig()`. Fields used by later tasks: `minetti_coeffs: tuple[float,...]` (c5,c4,c3,c2,c1,c0), `grade_clamp: float`, `altitude_smooth_window: int`, `temp_opt_c: float`, `temp_k_pct_per_c: float`, `trimp_a: float`, `trimp_b: float`, `acwr_lambda_acute: float`, `acwr_lambda_chronic: float`, `acwr_sweet_low: float`, `acwr_sweet_high: float`, `banister_tau_fitness: float`, `banister_tau_fatigue: float`, `banister_k1: float`, `banister_k2: float`, `decoupling_threshold_pct: float`, `cs_min_efforts: int`, `cs_min_dur_s: float`, `cs_max_dur_s: float`, `attr_max_predictors: int`, `attr_n_splits: int`, `attr_perm_repeats: int`, `attr_corr_threshold: float`, `hr_rest_percentile: float`, `sex: str`, `age: int | None`.

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_config.py`:
```python
from running_analysis.config import DEFAULTS, AnalysisConfig


def test_defaults_are_grounded():
    # Minetti level cost coefficient c0 = 3.6 J/kg/m (Minetti 2002)
    assert DEFAULTS.minetti_coeffs[-1] == 3.6
    assert DEFAULTS.grade_clamp == 0.45
    # Banister TRIMP male coefficients (Morton/Banister 1990)
    assert DEFAULTS.trimp_a == 0.64
    assert DEFAULTS.trimp_b == 1.92
    # ACWR EWMA smoothing (Gabbett/Murray 2017)
    assert DEFAULTS.acwr_lambda_acute == 0.25
    assert round(DEFAULTS.acwr_lambda_chronic, 3) == 0.069
    assert DEFAULTS.decoupling_threshold_pct == 5.0


def test_config_is_frozen_and_overridable():
    import dataclasses
    cfg = dataclasses.replace(DEFAULTS, temp_opt_c=8.0)
    assert cfg.temp_opt_c == 8.0
    assert DEFAULTS.temp_opt_c == 10.0  # original unchanged
    import pytest
    with pytest.raises(dataclasses.FrozenInstanceError):
        cfg.temp_opt_c = 5.0  # type: ignore[misc]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_config.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'running_analysis.config'`.

- [ ] **Step 3: Write minimal implementation**

`running_analysis/config.py`:
```python
"""Grounded, overridable default constants for the analysis layer.

Every value is a published default with a citation in
docs/superpowers/specs/2026-07-12-running-analysis-foundation-design.md.
Override with dataclasses.replace(DEFAULTS, field=value).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AnalysisConfig:
    # Grade-adjusted pace — Minetti 2002 polynomial (c5..c0) and clamp.
    minetti_coeffs: tuple[float, float, float, float, float, float] = (
        155.4, -30.4, -43.3, 46.3, 19.5, 3.6,
    )
    grade_clamp: float = 0.45
    altitude_smooth_window: int = 15  # samples (~seconds) for rolling-median smoothing

    # Temperature model — El Helou 2012 / Ely 2007 (local linear approximation).
    temp_opt_c: float = 10.0
    temp_k_pct_per_c: float = 0.7  # % slowdown per C above optimum (recreational)

    # TRIMP — Banister exponential (Morton/Banister 1990). Male defaults.
    trimp_a: float = 0.64
    trimp_b: float = 1.92

    # ACWR — EWMA (Gabbett/Murray 2017). Exploratory / contested.
    acwr_lambda_acute: float = 0.25       # 2/(7+1)
    acwr_lambda_chronic: float = 0.069    # 2/(28+1)
    acwr_sweet_low: float = 0.8
    acwr_sweet_high: float = 1.3

    # Banister fitness-fatigue (Busso 2003). Descriptive only.
    banister_tau_fitness: float = 42.0
    banister_tau_fatigue: float = 7.0
    banister_k1: float = 1.0
    banister_k2: float = 2.0

    # Efficiency / decoupling — Friel.
    decoupling_threshold_pct: float = 5.0

    # Critical speed fit bounds — efforts must be maximal, 2-20 min, distinct.
    cs_min_efforts: int = 2
    cs_min_dur_s: float = 120.0
    cs_max_dur_s: float = 1200.0

    # Statistical attribution — small-data guardrails.
    attr_max_predictors: int = 12
    attr_n_splits: int = 5
    attr_perm_repeats: int = 20
    attr_corr_threshold: float = 0.8  # Spearman |r| for collinearity clustering

    # Athlete profile.
    hr_rest_percentile: float = 5.0   # percentile of wellness resting_hr for HRrest
    sex: str = "M"                    # "M"/"F" for TRIMP coefficients
    age: int | None = None            # only used for Tanaka HRmax fallback


DEFAULTS = AnalysisConfig()
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_config.py -v`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/config.py tests/analysis/test_config.py
git commit -m "feat: add analysis config with grounded science defaults"
```

---

### Task 3: `loaders.py` — typed CSV readers

**Files:**
- Create: `running_analysis/loaders.py`
- Test: `tests/analysis/test_loaders.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `load_activities(data_dir, running_only=True) -> DataFrame`, `load_splits(data_dir) -> DataFrame`, `load_wellness(data_dir) -> DataFrame`, `load_stream(data_dir, activity_id) -> DataFrame`, `iter_streams(data_dir) -> Iterator[tuple[str, DataFrame]]`. Numeric columns are floats, blanks → `NaN`; `activities.start_time_local` and `wellness.date` are parsed to datetime. `load_activities` filters `activity_type` containing "running" when `running_only`.

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_loaders.py`:
```python
from pathlib import Path

import pandas as pd

from running_analysis import loaders


def _write(path: Path, header: str, rows: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(header + "\n" + "\n".join(rows) + "\n")


def test_load_activities_coerces_and_filters(tmp_path):
    header = "activity_id,start_time_local,activity_type,distance_m,avg_hr"
    _write(
        tmp_path / "activities.csv",
        header,
        [
            "101,2026-01-01 07:00:00,running,5000,150",
            "102,2026-01-02 07:00:00,cycling,20000,",  # non-run + blank avg_hr
        ],
    )
    df = loaders.load_activities(tmp_path)
    assert list(df["activity_id"]) == ["101"]  # cycling filtered out
    assert df["distance_m"].iloc[0] == 5000.0
    assert pd.api.types.is_datetime64_any_dtype(df["start_time_local"])

    df_all = loaders.load_activities(tmp_path, running_only=False)
    assert len(df_all) == 2
    assert pd.isna(df_all["avg_hr"].iloc[1])  # blank coerced to NaN


def test_load_stream_reads_named_file(tmp_path):
    _write(
        tmp_path / "activity_streams" / "101.csv",
        "elapsed_s,distance_m,altitude_m,speed_mps,hr",
        ["0,0,100,0,120", "1,3,101,3.0,121"],
    )
    df = loaders.load_stream(tmp_path, "101")
    assert df["speed_mps"].iloc[1] == 3.0
    ids = dict(loaders.iter_streams(tmp_path))
    assert set(ids) == {"101"}
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_loaders.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'running_analysis.loaders'`.

- [ ] **Step 3: Write minimal implementation**

`running_analysis/loaders.py`:
```python
"""The only reader of the garmin_export CSVs. Inverse of writers.append_rows:
reads strings with blanks, coerces numerics to float (blank -> NaN) and parses
timestamps.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pandas as pd

# Non-numeric (string / datetime) columns per file; everything else -> float.
_ACTIVITY_STR = {"activity_id", "activity_name", "activity_type"}
_ACTIVITY_DT = {"start_time_local"}
_SPLIT_STR = {"activity_id", "split_type"}
_WELLNESS_STR = {"date", "hrv_status"}
_WELLNESS_DT = {"date"}
_STREAM_STR = {"timestamp"}


def _read_typed(path: Path, str_cols: set[str], dt_cols: set[str]) -> pd.DataFrame:
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    for col in df.columns:
        if col in dt_cols:
            df[col] = pd.to_datetime(df[col], errors="coerce")
        elif col not in str_cols:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        else:
            df[col] = df[col].replace("", pd.NA)
    return df


def load_activities(data_dir: Path, running_only: bool = True) -> pd.DataFrame:
    df = _read_typed(Path(data_dir) / "activities.csv", _ACTIVITY_STR, _ACTIVITY_DT)
    if running_only:
        mask = df["activity_type"].fillna("").str.contains("running", case=False)
        df = df[mask].reset_index(drop=True)
    return df


def load_splits(data_dir: Path) -> pd.DataFrame:
    return _read_typed(Path(data_dir) / "activity_splits.csv", _SPLIT_STR, set())


def load_wellness(data_dir: Path) -> pd.DataFrame:
    return _read_typed(Path(data_dir) / "wellness_daily.csv", _WELLNESS_STR, _WELLNESS_DT)


def load_stream(data_dir: Path, activity_id: str) -> pd.DataFrame:
    path = Path(data_dir) / "activity_streams" / f"{activity_id}.csv"
    return _read_typed(path, _STREAM_STR, set())


def iter_streams(data_dir: Path) -> Iterator[tuple[str, pd.DataFrame]]:
    stream_dir = Path(data_dir) / "activity_streams"
    if not stream_dir.is_dir():
        return
    for path in sorted(stream_dir.glob("*.csv")):
        yield path.stem, _read_typed(path, _STREAM_STR, set())
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_loaders.py -v`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/loaders.py tests/analysis/test_loaders.py
git commit -m "feat: add typed CSV loaders for the analysis layer"
```

---

### Task 4: `gap.py` — Minetti grade-adjusted pace

**Files:**
- Create: `running_analysis/gap.py`
- Test: `tests/analysis/test_gap.py`

**Interfaces:**
- Consumes: `config.DEFAULTS`.
- Produces: `grade_adjust_factor(grade, cfg=DEFAULTS) -> float` (Minetti Cr(i)/Cr(0), clamped ±`grade_clamp`); `gap_series(stream, cfg=DEFAULTS) -> pd.Series` (per-sample factor); `gap_pace(stream, cfg=DEFAULTS) -> float | None` (flat-equivalent sec/km via Σadj_dist/Σtime), needs `distance_m`, `altitude_m`, `elapsed_s`.

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_gap.py`:
```python
import pandas as pd
import pytest

from running_analysis import gap


def test_factor_is_one_on_flat():
    assert gap.grade_adjust_factor(0.0) == pytest.approx(1.0)


def test_factor_uphill_costs_more_and_clamps():
    assert gap.grade_adjust_factor(0.10) == pytest.approx(1.6578, abs=1e-3)
    # beyond clamp, factor equals the clamped-grade factor
    assert gap.grade_adjust_factor(0.99) == pytest.approx(gap.grade_adjust_factor(0.45))


def test_gap_pace_uphill_faster_than_raw():
    # 100 m over 60 s climbing 10 m: raw pace 600 s/km, GAP should be faster (smaller)
    stream = pd.DataFrame(
        {
            "elapsed_s": [0, 30, 60],
            "distance_m": [0, 50, 100],
            "altitude_m": [100, 105, 110],
        }
    )
    gp = gap.gap_pace(stream)
    raw = 600.0
    assert gp is not None and gp < raw
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_gap.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'running_analysis.gap'`.

- [ ] **Step 3: Write minimal implementation**

`running_analysis/gap.py`:
```python
"""Grade-adjusted pace from Minetti 2002 cost-of-running polynomial."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import DEFAULTS, AnalysisConfig


def _cr(grade: float, coeffs) -> float:
    c5, c4, c3, c2, c1, c0 = coeffs
    g = grade
    return c5 * g**5 + c4 * g**4 + c3 * g**3 + c2 * g**2 + c1 * g + c0


def grade_adjust_factor(grade: float, cfg: AnalysisConfig = DEFAULTS) -> float:
    g = max(-cfg.grade_clamp, min(cfg.grade_clamp, grade))
    return _cr(g, cfg.minetti_coeffs) / cfg.minetti_coeffs[-1]


def gap_series(stream: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS) -> pd.Series:
    dist = stream["distance_m"].to_numpy(dtype=float)
    alt = (
        stream["altitude_m"]
        .rolling(cfg.altitude_smooth_window, center=True, min_periods=1)
        .median()
        .to_numpy(dtype=float)
    )
    d_dist = np.diff(dist, prepend=dist[0])
    d_alt = np.diff(alt, prepend=alt[0])
    grade = np.divide(d_alt, d_dist, out=np.zeros_like(d_alt), where=d_dist > 0)
    grade = np.clip(grade, -cfg.grade_clamp, cfg.grade_clamp)
    factors = np.array([_cr(g, cfg.minetti_coeffs) for g in grade]) / cfg.minetti_coeffs[-1]
    return pd.Series(factors, index=stream.index)


def gap_pace(stream: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS) -> float | None:
    needed = {"distance_m", "altitude_m", "elapsed_s"}
    if not needed.issubset(stream.columns) or len(stream) < 2:
        return None
    dist = stream["distance_m"].to_numpy(dtype=float)
    alt = (
        stream["altitude_m"]
        .rolling(cfg.altitude_smooth_window, center=True, min_periods=1)
        .median()
        .to_numpy(dtype=float)
    )
    t = stream["elapsed_s"].to_numpy(dtype=float)
    d_dist = np.diff(dist)
    d_alt = np.diff(alt)
    d_t = np.diff(t)
    valid = (d_dist > 0) & (d_t > 0)
    if not valid.any():
        return None
    grade = np.clip(d_alt[valid] / d_dist[valid], -cfg.grade_clamp, cfg.grade_clamp)
    factors = np.array([_cr(g, cfg.minetti_coeffs) for g in grade]) / cfg.minetti_coeffs[-1]
    adj_dist = (d_dist[valid] * factors).sum()
    total_t = d_t[valid].sum()
    if adj_dist <= 0:
        return None
    return total_t / adj_dist * 1000.0  # sec per flat-equivalent km
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_gap.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/gap.py tests/analysis/test_gap.py
git commit -m "feat: add Minetti grade-adjusted pace"
```

---

### Task 5: `environment.py` — temperature adjustment

**Files:**
- Create: `running_analysis/environment.py`
- Test: `tests/analysis/test_environment.py`

**Interfaces:**
- Consumes: `config.DEFAULTS`.
- Produces: `temp_slowdown_pct(temp_c, cfg=DEFAULTS) -> float` (0 at/below `temp_opt_c`, linear above at `temp_k_pct_per_c`); `neutralize_pace_for_temp(pace_s_per_km, temp_c, cfg=DEFAULTS) -> float` (removes the heat penalty → reference-condition pace, faster/smaller).

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_environment.py`:
```python
import pytest

from running_analysis import environment as env


def test_no_penalty_at_or_below_optimum():
    assert env.temp_slowdown_pct(10.0) == 0.0
    assert env.temp_slowdown_pct(5.0) == 0.0


def test_linear_penalty_above_optimum():
    # 20C => 10C above opt * 0.7 %/C = 7%
    assert env.temp_slowdown_pct(20.0) == pytest.approx(7.0)


def test_neutralize_removes_penalty():
    # observed 407 s/km at 20C carried a 7% heat penalty -> ~380.4 neutral
    assert env.neutralize_pace_for_temp(407.0, 20.0) == pytest.approx(407.0 / 1.07, abs=0.1)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_environment.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Write minimal implementation**

`running_analysis/environment.py`:
```python
"""Temperature -> pace adjustment (El Helou 2012 / Ely 2007, local linear approx)."""
from __future__ import annotations

from .config import DEFAULTS, AnalysisConfig


def temp_slowdown_pct(temp_c: float, cfg: AnalysisConfig = DEFAULTS) -> float:
    if temp_c <= cfg.temp_opt_c:
        return 0.0
    return cfg.temp_k_pct_per_c * (temp_c - cfg.temp_opt_c)


def neutralize_pace_for_temp(
    pace_s_per_km: float, temp_c: float, cfg: AnalysisConfig = DEFAULTS
) -> float:
    factor = 1.0 + temp_slowdown_pct(temp_c, cfg) / 100.0
    return pace_s_per_km / factor
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_environment.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/environment.py tests/analysis/test_environment.py
git commit -m "feat: add temperature pace adjustment"
```

---

### Task 6: `zones.py` — VDOT math + HR/pace zones

**Files:**
- Create: `running_analysis/zones.py`
- Test: `tests/analysis/test_zones.py`

**Interfaces:**
- Consumes: nothing (pure math).
- Produces: `vo2_at_velocity(v_m_per_min) -> float`, `pct_vo2max_at_time(t_min) -> float`, `vdot_from_effort(dist_m, time_s) -> float`, `velocity_at_vdot(vdot, time_s) -> float` (m/min, numeric solve), `hr_zones(hr_max, hr_rest) -> dict[str,(lo,hi)]` (Karvonen %HRR, keys Z1..Z5), `pace_zones(vdot) -> dict[str,(lo,hi)]` (keys E,M,T,I,R; sec/km, lo=fast/hi=slow).

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_zones.py`:
```python
import pytest

from running_analysis import zones


def test_vdot_from_5k_in_20min_matches_daniels_table():
    # Daniels: 5000 m in 20:00 -> VDOT ~= 49.8
    assert zones.vdot_from_effort(5000.0, 1200.0) == pytest.approx(49.8, abs=0.6)


def test_velocity_at_vdot_inverts_vdot():
    vdot = zones.vdot_from_effort(5000.0, 1200.0)
    v = zones.velocity_at_vdot(vdot, 1200.0)  # m/min for a 20-min effort
    assert v * 20.0 == pytest.approx(5000.0, abs=25.0)  # back to ~5 km


def test_hr_zones_karvonen_bounds():
    z = zones.hr_zones(hr_max=190.0, hr_rest=50.0)
    # Z3 = 70-80% HRR -> 0.7*140+50=148 .. 0.8*140+50=162
    assert z["Z3"] == pytest.approx((148.0, 162.0))


def test_pace_zones_ordered_easy_slower_than_interval():
    pz = zones.pace_zones(50.0)
    # Easy pace (bigger sec/km) is slower than Interval pace
    assert min(pz["E"]) > min(pz["I"])
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_zones.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Write minimal implementation**

`running_analysis/zones.py`:
```python
"""VDOT (Daniels-Gilbert) primitives and HR/pace training zones.

Unit discipline: velocity in m/min, time in minutes.
"""
from __future__ import annotations

import math

from scipy.optimize import brentq

# Daniels %VO2max intensity fractions per zone (midpoints of Daniels' E/M/T/I/R).
_PACE_ZONE_PCT = {
    "E": (0.59, 0.74),
    "M": (0.75, 0.84),
    "T": (0.83, 0.88),
    "I": (0.95, 1.00),
    "R": (1.00, 1.10),
}
_HR_ZONE_PCT = {
    "Z1": (0.50, 0.60),
    "Z2": (0.60, 0.70),
    "Z3": (0.70, 0.80),
    "Z4": (0.80, 0.90),
    "Z5": (0.90, 1.00),
}


def vo2_at_velocity(v_m_per_min: float) -> float:
    return -4.60 + 0.182258 * v_m_per_min + 0.000104 * v_m_per_min**2


def pct_vo2max_at_time(t_min: float) -> float:
    return (
        0.8
        + 0.1894393 * math.exp(-0.012778 * t_min)
        + 0.2989558 * math.exp(-0.1932605 * t_min)
    )


def vdot_from_effort(dist_m: float, time_s: float) -> float:
    t_min = time_s / 60.0
    v = dist_m / t_min
    return vo2_at_velocity(v) / pct_vo2max_at_time(t_min)


def velocity_at_vdot(vdot: float, time_s: float) -> float:
    """Velocity (m/min) sustainable for time_s at the given VDOT."""
    t_min = time_s / 60.0
    target_vo2 = vdot * pct_vo2max_at_time(t_min)
    # solve vo2_at_velocity(v) = target_vo2 for v > 0
    return brentq(lambda v: vo2_at_velocity(v) - target_vo2, 1.0, 1000.0)


def hr_zones(hr_max: float, hr_rest: float) -> dict[str, tuple[float, float]]:
    reserve = hr_max - hr_rest
    return {
        name: (lo * reserve + hr_rest, hi * reserve + hr_rest)
        for name, (lo, hi) in _HR_ZONE_PCT.items()
    }


def pace_zones(vdot: float) -> dict[str, tuple[float, float]]:
    """Pace ranges per Daniels zone, in sec/km (lo=fast bound, hi=slow bound)."""
    # reference: velocity at vVO2max ~ velocity for a 6-min effort at this VDOT
    v_vo2max = velocity_at_vdot(vdot, 360.0) / pct_vo2max_at_time(6.0)  # ~100% VO2max vel
    out: dict[str, tuple[float, float]] = {}
    for name, (lo_pct, hi_pct) in _PACE_ZONE_PCT.items():
        v_fast = v_vo2max * hi_pct  # higher %VO2max -> faster
        v_slow = v_vo2max * lo_pct
        pace_fast = 1000.0 / (v_fast / 60.0)  # sec/km
        pace_slow = 1000.0 / (v_slow / 60.0)
        out[name] = (pace_fast, pace_slow)
    return out
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_zones.py -v`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/zones.py tests/analysis/test_zones.py
git commit -m "feat: add VDOT math and HR/pace training zones"
```

---

### Task 7: `load.py` — TRIMP, ACWR, fitness-fatigue

**Files:**
- Create: `running_analysis/load.py`
- Test: `tests/analysis/test_load.py`

**Interfaces:**
- Consumes: `config.DEFAULTS`.
- Produces: `trimp_from_stream(stream, hr_max, hr_rest, cfg=DEFAULTS) -> float | None` (per-minute Banister; needs `elapsed_s`, `hr`); `daily_load_series(daily_trimp: dict[str,float]) -> pd.Series` (date-indexed, gap-filled to daily 0); `acwr_series(daily_load, cfg=DEFAULTS) -> pd.DataFrame` (cols `acute`, `chronic`, `acwr`); `fitness_fatigue(daily_load, cfg=DEFAULTS) -> pd.DataFrame` (cols `fitness`, `fatigue`, `performance`). ACWR/F-F DataFrames carry `.attrs["confidence"]`.

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_load.py`:
```python
import numpy as np
import pandas as pd
import pytest

from running_analysis import load


def test_trimp_matches_hand_calc():
    # 30 min at constant HR giving HR-reserve 0.7, male: 30 * 0.7 * 0.64*e^(1.92*0.7)
    hr = 0.7 * (190 - 50) + 50  # = 148
    stream = pd.DataFrame({"elapsed_s": np.arange(0, 1801, 60), "hr": [hr] * 31})
    expected = 30 * 0.7 * 0.64 * np.exp(1.92 * 0.7)
    assert load.trimp_from_stream(stream, hr_max=190, hr_rest=50) == pytest.approx(
        expected, rel=0.02
    )


def test_daily_load_series_fills_gaps():
    s = load.daily_load_series({"2026-01-01": 50.0, "2026-01-03": 80.0})
    assert list(s.index.strftime("%Y-%m-%d")) == ["2026-01-01", "2026-01-02", "2026-01-03"]
    assert s.loc["2026-01-02"] == 0.0


def test_acwr_and_ff_are_labeled():
    s = load.daily_load_series({f"2026-01-{d:02d}": 50.0 for d in range(1, 31)})
    acwr = load.acwr_series(s)
    ff = load.fitness_fatigue(s)
    assert {"acute", "chronic", "acwr"} <= set(acwr.columns)
    assert {"fitness", "fatigue", "performance"} <= set(ff.columns)
    assert acwr.attrs["confidence"] == "exploratory"
    assert ff.attrs["confidence"] == "descriptive"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_load.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Write minimal implementation**

`running_analysis/load.py`:
```python
"""Training load: Banister TRIMP, ACWR (exploratory), fitness-fatigue (descriptive)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import DEFAULTS, AnalysisConfig


def trimp_from_stream(
    stream: pd.DataFrame, hr_max: float, hr_rest: float, cfg: AnalysisConfig = DEFAULTS
) -> float | None:
    if "hr" not in stream or "elapsed_s" not in stream or len(stream) < 2:
        return None
    hr = stream["hr"].to_numpy(dtype=float)
    t = stream["elapsed_s"].to_numpy(dtype=float)
    reserve = hr_max - hr_rest
    if reserve <= 0:
        return None
    x = np.clip((hr - hr_rest) / reserve, 0.0, 1.0)
    a = cfg.trimp_a if cfg.sex.upper() == "M" else 0.86
    b = cfg.trimp_b if cfg.sex.upper() == "M" else 1.67
    dt_min = np.diff(t) / 60.0
    x_mid = (x[:-1] + x[1:]) / 2.0
    valid = np.isfinite(x_mid) & (dt_min > 0)
    if not valid.any():
        return None
    return float(np.sum(dt_min[valid] * x_mid[valid] * a * np.exp(b * x_mid[valid])))


def daily_load_series(daily_trimp: dict[str, float]) -> pd.Series:
    if not daily_trimp:
        return pd.Series(dtype=float)
    idx = pd.to_datetime(sorted(daily_trimp))
    full = pd.date_range(idx.min(), idx.max(), freq="D")
    s = pd.Series({pd.to_datetime(k): v for k, v in daily_trimp.items()}, dtype=float)
    return s.reindex(full, fill_value=0.0)


def acwr_series(daily_load: pd.Series, cfg: AnalysisConfig = DEFAULTS) -> pd.DataFrame:
    acute = daily_load.ewm(alpha=cfg.acwr_lambda_acute, adjust=False).mean()
    chronic = daily_load.ewm(alpha=cfg.acwr_lambda_chronic, adjust=False).mean()
    acwr = acute / chronic.replace(0.0, np.nan)
    df = pd.DataFrame({"acute": acute, "chronic": chronic, "acwr": acwr})
    df.attrs["confidence"] = "exploratory"
    df.attrs["caveat"] = "ACWR is mathematically contested; unstable off a low base."
    return df


def fitness_fatigue(daily_load: pd.Series, cfg: AnalysisConfig = DEFAULTS) -> pd.DataFrame:
    n = len(daily_load)
    w = daily_load.to_numpy(dtype=float)
    fit = np.zeros(n)
    fat = np.zeros(n)
    for t in range(n):
        lags = t - np.arange(t + 1)
        fit[t] = np.sum(w[: t + 1] * np.exp(-lags / cfg.banister_tau_fitness))
        fat[t] = np.sum(w[: t + 1] * np.exp(-lags / cfg.banister_tau_fatigue))
    perf = cfg.banister_k1 * fit - cfg.banister_k2 * fat
    df = pd.DataFrame(
        {"fitness": fit, "fatigue": fat, "performance": perf}, index=daily_load.index
    )
    df.attrs["confidence"] = "descriptive"
    df.attrs["caveat"] = "Banister params are not identifiable at this data scale."
    return df
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_load.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/load.py tests/analysis/test_load.py
git commit -m "feat: add training-load models (TRIMP, ACWR, fitness-fatigue)"
```

---

### Task 8: `efficiency.py` — decoupling, efficiency factor, HR drift

**Files:**
- Create: `running_analysis/efficiency.py`
- Test: `tests/analysis/test_efficiency.py`

**Interfaces:**
- Consumes: `config.DEFAULTS`, `gap.gap_pace`.
- Produces: `efficiency_factor(stream, cfg=DEFAULTS) -> float | None` (flat-equiv speed / avg HR; needs `hr` + gap inputs); `decoupling_pct(stream, cfg=DEFAULTS) -> float | None` (first-half vs second-half EF, by elapsed time); `hr_drift(stream, cfg=DEFAULTS) -> float | None` (second-half mean HR / first-half mean HR − 1, %).

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_efficiency.py`:
```python
import numpy as np
import pandas as pd

from running_analysis import efficiency as eff


def _steady_stream(hr_first, hr_second, n=120):
    # constant speed 3 m/s, flat; HR steps up in second half -> positive decoupling
    t = np.arange(n, dtype=float)
    dist = t * 3.0
    hr = np.where(t < n / 2, hr_first, hr_second)
    return pd.DataFrame(
        {"elapsed_s": t, "distance_m": dist, "altitude_m": np.zeros(n), "hr": hr}
    )


def test_decoupling_positive_when_hr_rises():
    d = eff.decoupling_pct(_steady_stream(150, 165))
    assert d is not None and d > 0


def test_decoupling_near_zero_when_hr_flat():
    d = eff.decoupling_pct(_steady_stream(150, 150))
    assert d is not None and abs(d) < 1.0


def test_hr_drift_matches_ratio():
    dr = eff.hr_drift(_steady_stream(150, 165))
    assert dr is not None and abs(dr - (165 / 150 - 1) * 100) < 0.5
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_efficiency.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Write minimal implementation**

`running_analysis/efficiency.py`:
```python
"""Aerobic decoupling, efficiency factor, and HR drift (Friel / TrainingPeaks)."""
from __future__ import annotations

import pandas as pd

from .config import DEFAULTS, AnalysisConfig
from .gap import gap_pace


def efficiency_factor(stream: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS) -> float | None:
    if "hr" not in stream:
        return None
    gp = gap_pace(stream, cfg)
    avg_hr = stream["hr"].astype(float).mean()
    if gp is None or gp <= 0 or not avg_hr or avg_hr <= 0:
        return None
    speed_m_per_min = 1000.0 / gp * 60.0  # flat-equivalent m/min
    return speed_m_per_min / avg_hr


def _half(stream: pd.DataFrame, first: bool) -> pd.DataFrame:
    t = stream["elapsed_s"].astype(float)
    mid = (t.min() + t.max()) / 2.0
    return stream[t < mid] if first else stream[t >= mid]


def decoupling_pct(stream: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS) -> float | None:
    if "elapsed_s" not in stream or len(stream) < 4:
        return None
    ef1 = efficiency_factor(_half(stream, True), cfg)
    ef2 = efficiency_factor(_half(stream, False), cfg)
    if ef1 is None or ef2 is None or ef1 == 0:
        return None
    return (ef1 - ef2) / ef1 * 100.0


def hr_drift(stream: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS) -> float | None:
    if "hr" not in stream or "elapsed_s" not in stream or len(stream) < 4:
        return None
    h1 = _half(stream, True)["hr"].astype(float).mean()
    h2 = _half(stream, False)["hr"].astype(float).mean()
    if not h1 or h1 <= 0:
        return None
    return (h2 / h1 - 1.0) * 100.0
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_efficiency.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/efficiency.py tests/analysis/test_efficiency.py
git commit -m "feat: add aerobic decoupling, efficiency factor, HR drift"
```

---

### Task 9: `trends.py` — critical speed + pacing descriptors

**Files:**
- Create: `running_analysis/trends.py`
- Test: `tests/analysis/test_trends.py`

**Interfaces:**
- Consumes: `config.DEFAULTS`.
- Produces: frozen `CriticalSpeedFit(cs: float | None, d_prime: float | None, confidence: str, n_efforts: int)`; `fit_critical_speed(efforts: list[tuple[float,float]], cfg=DEFAULTS) -> CriticalSpeedFit` (efforts are `(dist_m, time_s)`; regress D on t; refuse <`cs_min_efforts` or non-distinct durations or durations outside `[cs_min_dur_s, cs_max_dur_s]`; `d_prime` confidence `"low"` when exactly 2 efforts); `pacing_strategy(stream) -> str` in {"negative","even","positive"} from first vs second-half pace.

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_trends.py`:
```python
import numpy as np
import pandas as pd

from running_analysis import trends


def test_fit_critical_speed_recovers_line():
    # D = 4.0*t + 100 ; efforts at 180s, 360s, 720s (all in 2-20 min window)
    efforts = [(4.0 * t + 100.0, float(t)) for t in (180, 360, 720)]
    fit = trends.fit_critical_speed(efforts)
    assert abs(fit.cs - 4.0) < 0.05
    assert abs(fit.d_prime - 100.0) < 5.0
    assert fit.confidence in {"ok", "moderate"}


def test_fit_refuses_too_few_efforts():
    fit = trends.fit_critical_speed([(1000.0, 240.0)])
    assert fit.cs is None and fit.confidence == "insufficient"


def test_fit_refuses_nondistinct_durations():
    fit = trends.fit_critical_speed([(1000.0, 240.0), (1005.0, 240.0)])
    assert fit.cs is None and fit.confidence == "insufficient"


def test_pacing_strategy_positive_split():
    # slows down in second half -> positive split
    t = np.arange(0, 100, dtype=float)
    speed = np.where(t < 50, 4.0, 3.0)
    dist = np.concatenate([[0], np.cumsum(speed[1:] * 1.0)])
    stream = pd.DataFrame({"elapsed_s": t, "distance_m": dist})
    assert trends.pacing_strategy(stream) == "positive"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_trends.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Write minimal implementation**

`running_analysis/trends.py`:
```python
"""Runner typing (critical speed) and per-run pacing descriptors."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import DEFAULTS, AnalysisConfig


@dataclass(frozen=True)
class CriticalSpeedFit:
    cs: float | None          # m/s
    d_prime: float | None     # m
    confidence: str           # "insufficient" | "low" | "moderate" | "ok"
    n_efforts: int


def fit_critical_speed(
    efforts: list[tuple[float, float]], cfg: AnalysisConfig = DEFAULTS
) -> CriticalSpeedFit:
    usable = [
        (d, t) for d, t in efforts if cfg.cs_min_dur_s <= t <= cfg.cs_max_dur_s
    ]
    times = {round(t, 1) for _, t in usable}
    if len(usable) < cfg.cs_min_efforts or len(times) < cfg.cs_min_efforts:
        return CriticalSpeedFit(None, None, "insufficient", len(usable))
    d = np.array([e[0] for e in usable], dtype=float)
    t = np.array([e[1] for e in usable], dtype=float)
    cs, d_prime = np.polyfit(t, d, 1)  # slope = CS, intercept = D'
    confidence = "low" if len(usable) == 2 else "moderate"
    return CriticalSpeedFit(float(cs), float(d_prime), confidence, len(usable))


def pacing_strategy(stream: pd.DataFrame) -> str:
    if "elapsed_s" not in stream or "distance_m" not in stream or len(stream) < 4:
        return "unknown"
    t = stream["elapsed_s"].to_numpy(dtype=float)
    dist = stream["distance_m"].to_numpy(dtype=float)
    mid = (t[0] + t[-1]) / 2.0
    i = int(np.searchsorted(t, mid))
    if i <= 0 or i >= len(t) - 1:
        return "unknown"
    v1 = (dist[i] - dist[0]) / (t[i] - t[0])
    v2 = (dist[-1] - dist[i]) / (t[-1] - t[i])
    ratio = v2 / v1 if v1 else 1.0
    if ratio > 1.03:
        return "negative"
    if ratio < 0.97:
        return "positive"
    return "even"
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_trends.py -v`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/trends.py tests/analysis/test_trends.py
git commit -m "feat: add critical-speed fit and pacing-strategy descriptors"
```

---

### Task 10: `athlete.py` — athlete profile

**Files:**
- Create: `running_analysis/athlete.py`
- Test: `tests/analysis/test_athlete.py`

**Interfaces:**
- Consumes: `config.DEFAULTS`, `zones.vdot_from_effort`.
- Produces: frozen `AthleteProfile(hr_max, hr_rest, vdot, hr_zones, pace_zones)` where zones are dicts; `derive_profile(activities, wellness, cfg=DEFAULTS) -> AthleteProfile`. `hr_max` = max of `activities.max_hr` and `wellness.max_hr` (Tanaka `208-0.7*age` fallback if both empty and `cfg.age` set); `hr_rest` = `cfg.hr_rest_percentile` percentile of `wellness.resting_hr`; `vdot` = best (max) VDOT over activities with distance ≥ 1500 m computed from `distance_m`,`duration_s`.

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_athlete.py`:
```python
import pandas as pd

from running_analysis import athlete


def test_derive_profile_basic():
    activities = pd.DataFrame(
        {
            "distance_m": [5000.0, 3000.0],
            "duration_s": [1200.0, 780.0],
            "max_hr": [188.0, 190.0],
        }
    )
    wellness = pd.DataFrame({"resting_hr": [48.0, 50.0, 52.0, 47.0], "max_hr": [185.0, 180.0, 170.0, 175.0]})
    p = athlete.derive_profile(activities, wellness)
    assert p.hr_max == 190.0                       # max across sources
    assert 45.0 <= p.hr_rest <= 49.0               # ~5th percentile of resting_hr
    assert p.vdot > 40.0                           # 5k in 20:00 -> ~49.8
    assert "Z3" in p.hr_zones and "E" in p.pace_zones
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_athlete.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Write minimal implementation**

`running_analysis/athlete.py`:
```python
"""Derive athlete-level parameters used across the analysis layer."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import DEFAULTS, AnalysisConfig
from . import zones


@dataclass(frozen=True)
class AthleteProfile:
    hr_max: float | None
    hr_rest: float | None
    vdot: float | None
    hr_zones: dict[str, tuple[float, float]]
    pace_zones: dict[str, tuple[float, float]]


def _max_hr(activities: pd.DataFrame, wellness: pd.DataFrame, cfg: AnalysisConfig) -> float | None:
    candidates = []
    for df, col in ((activities, "max_hr"), (wellness, "max_hr")):
        if col in df:
            m = df[col].astype(float).max()
            if pd.notna(m):
                candidates.append(float(m))
    if candidates:
        return max(candidates)
    if cfg.age is not None:
        return 208.0 - 0.7 * cfg.age
    return None


def derive_profile(
    activities: pd.DataFrame, wellness: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS
) -> AthleteProfile:
    hr_max = _max_hr(activities, wellness, cfg)
    hr_rest = None
    if "resting_hr" in wellness and wellness["resting_hr"].notna().any():
        hr_rest = float(np.nanpercentile(wellness["resting_hr"].astype(float), cfg.hr_rest_percentile))

    vdot = None
    if {"distance_m", "duration_s"} <= set(activities.columns):
        vdots = []
        for _, row in activities.iterrows():
            d, t = row["distance_m"], row["duration_s"]
            if pd.notna(d) and pd.notna(t) and d >= 1500.0 and t > 0:
                vdots.append(zones.vdot_from_effort(float(d), float(t)))
        if vdots:
            vdot = max(vdots)

    hrz = zones.hr_zones(hr_max, hr_rest) if hr_max and hr_rest else {}
    pz = zones.pace_zones(vdot) if vdot else {}
    return AthleteProfile(hr_max, hr_rest, vdot, hrz, pz)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_athlete.py -v`
Expected: PASS (1 test).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/athlete.py tests/analysis/test_athlete.py
git commit -m "feat: add athlete profile derivation"
```

---

### Task 11: `performance.py` — calibrated performance index

**Files:**
- Create: `running_analysis/performance.py`
- Test: `tests/analysis/test_performance.py`

**Interfaces:**
- Consumes: `config.DEFAULTS`, `gap.gap_pace`, `environment.neutralize_pace_for_temp`, `athlete.AthleteProfile`.
- Produces: `performance_index(activity_row, stream, profile, cfg=DEFAULTS) -> float | None` (neutralized flat-equiv speed / HR-reserve fraction; needs stream with gap inputs + `hr`, `activity_row["temperature_c"]`, `activity_row["avg_hr"]`, profile HR bounds); `performance_table(activities, streams_by_id, profile, cfg=DEFAULTS) -> pd.DataFrame` with columns `activity_id`, `start_time_local`, `perf_index` (rows with `None` index dropped).

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_performance.py`:
```python
import numpy as np
import pandas as pd

from running_analysis import performance
from running_analysis.athlete import AthleteProfile


def _profile():
    return AthleteProfile(hr_max=190.0, hr_rest=50.0, vdot=50.0, hr_zones={}, pace_zones={})


def _flat_stream(speed=3.0, n=120, hr=150.0):
    t = np.arange(n, dtype=float)
    return pd.DataFrame(
        {"elapsed_s": t, "distance_m": t * speed, "altitude_m": np.zeros(n), "hr": [hr] * n}
    )


def test_index_higher_when_faster_at_same_hr():
    prof = _profile()
    row = {"temperature_c": 10.0, "avg_hr": 150.0}
    slow = performance.performance_index(row, _flat_stream(3.0, hr=150.0), prof)
    fast = performance.performance_index(row, _flat_stream(3.5, hr=150.0), prof)
    assert fast > slow > 0


def test_index_higher_when_lower_hr_same_speed():
    prof = _profile()
    low = performance.performance_index({"temperature_c": 10.0, "avg_hr": 140.0}, _flat_stream(3.0, hr=140.0), prof)
    high = performance.performance_index({"temperature_c": 10.0, "avg_hr": 160.0}, _flat_stream(3.0, hr=160.0), prof)
    assert low > high


def test_performance_table_drops_unscorable(tmp_path):
    prof = _profile()
    activities = pd.DataFrame(
        {
            "activity_id": ["1", "2"],
            "start_time_local": pd.to_datetime(["2026-01-01", "2026-01-02"]),
            "temperature_c": [10.0, 10.0],
            "avg_hr": [150.0, np.nan],
        }
    )
    streams = {"1": _flat_stream(), "2": _flat_stream()}
    tbl = performance.performance_table(activities, streams, prof)
    assert list(tbl["activity_id"]) == ["1"]  # row 2 has no avg_hr
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_performance.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Write minimal implementation**

`running_analysis/performance.py`:
```python
"""Calibrated per-run performance index: grade+temp-neutralized speed per HR cost."""
from __future__ import annotations

import pandas as pd

from .config import DEFAULTS, AnalysisConfig
from .athlete import AthleteProfile
from .gap import gap_pace
from .environment import neutralize_pace_for_temp


def performance_index(
    activity_row, stream: pd.DataFrame, profile: AthleteProfile, cfg: AnalysisConfig = DEFAULTS
) -> float | None:
    if profile.hr_max is None or profile.hr_rest is None:
        return None
    avg_hr = activity_row.get("avg_hr") if hasattr(activity_row, "get") else activity_row["avg_hr"]
    if avg_hr is None or pd.isna(avg_hr):
        return None
    reserve = profile.hr_max - profile.hr_rest
    hr_frac = (float(avg_hr) - profile.hr_rest) / reserve
    if reserve <= 0 or hr_frac <= 0:
        return None
    gp = gap_pace(stream, cfg)
    if gp is None or gp <= 0:
        return None
    temp = activity_row.get("temperature_c") if hasattr(activity_row, "get") else activity_row["temperature_c"]
    if temp is not None and pd.notna(temp):
        gp = neutralize_pace_for_temp(gp, float(temp), cfg)
    v_ref = 1000.0 / gp  # m/s flat + temp-neutral
    return v_ref / hr_frac


def performance_table(
    activities: pd.DataFrame,
    streams_by_id: dict[str, pd.DataFrame],
    profile: AthleteProfile,
    cfg: AnalysisConfig = DEFAULTS,
) -> pd.DataFrame:
    rows = []
    for _, row in activities.iterrows():
        aid = str(row["activity_id"])
        stream = streams_by_id.get(aid)
        if stream is None:
            continue
        idx = performance_index(row, stream, profile, cfg)
        if idx is None:
            continue
        rows.append(
            {"activity_id": aid, "start_time_local": row.get("start_time_local"), "perf_index": idx}
        )
    return pd.DataFrame(rows, columns=["activity_id", "start_time_local", "perf_index"])
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_performance.py -v`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/performance.py tests/analysis/test_performance.py
git commit -m "feat: add calibrated performance index"
```

---

### Task 12: `factors.py` — feature-impact attribution

**Files:**
- Create: `running_analysis/factors.py`
- Test: `tests/analysis/test_factors.py`

**Interfaces:**
- Consumes: `config.DEFAULTS`.
- Produces: frozen `FactorResult(importances: pd.DataFrame, cv_r2_mean: float, cv_r2_std: float, dropped_collinear: list[str], caveat: str)` where `importances` has columns `feature`, `coef`, `perm_importance`, sorted by `perm_importance` desc; `attribute_factors(feature_table, target_col, time_col, cfg=DEFAULTS) -> FactorResult`. Pipeline: sort by `time_col`, drop rows with NaN target, cluster collinear features (Spearman |r|>`attr_corr_threshold`, keep first), cap to `attr_max_predictors`, standardize, elastic-net via `TimeSeriesSplit(attr_n_splits)`, permutation importance (`attr_perm_repeats`).

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_factors.py`:
```python
import numpy as np
import pandas as pd

from running_analysis import factors


def test_recovers_known_signal_and_clusters_collinear():
    rng = np.random.default_rng(0)
    n = 120
    x = rng.normal(size=n)
    noise = rng.normal(scale=0.1, size=n)
    df = pd.DataFrame(
        {
            "t": pd.date_range("2026-01-01", periods=n, freq="D"),
            "signal": x,
            "signal_copy": x + rng.normal(scale=1e-3, size=n),  # collinear duplicate
            "irrelevant": rng.normal(size=n),
            "target": 3.0 * x + noise,
        }
    )
    res = factors.attribute_factors(df, target_col="target", time_col="t")
    top = res.importances.iloc[0]["feature"]
    assert top in {"signal", "signal_copy"}
    # one of the collinear pair dropped
    assert "signal_copy" in res.dropped_collinear or "signal" in res.dropped_collinear
    assert res.cv_r2_mean > 0.5
    assert "causal" in res.caveat.lower()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_factors.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Write minimal implementation**

`running_analysis/factors.py`:
```python
"""Feature-impact attribution with small-data guardrails (elastic-net + permutation)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.inspection import permutation_importance
from sklearn.linear_model import ElasticNetCV
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from .config import DEFAULTS, AnalysisConfig

_CAVEAT = (
    "Predictive, NOT causal. n is small and wellness features are confounded "
    "(a hard workout both lowers next-day HRV and reflects fitness). "
    "Coefficients are shrunk; treat rankings as hypotheses."
)


@dataclass(frozen=True)
class FactorResult:
    importances: pd.DataFrame
    cv_r2_mean: float
    cv_r2_std: float
    dropped_collinear: list[str]
    caveat: str


def _cluster_collinear(x: pd.DataFrame, threshold: float) -> tuple[list[str], list[str]]:
    corr = x.corr(method="spearman").abs()
    keep: list[str] = []
    dropped: list[str] = []
    for col in x.columns:
        if any(corr.loc[col, k] > threshold for k in keep):
            dropped.append(col)
        else:
            keep.append(col)
    return keep, dropped


def attribute_factors(
    feature_table: pd.DataFrame,
    target_col: str,
    time_col: str,
    cfg: AnalysisConfig = DEFAULTS,
) -> FactorResult:
    df = feature_table.sort_values(time_col).dropna(subset=[target_col]).reset_index(drop=True)
    feat_cols = [c for c in df.columns if c not in {target_col, time_col}]
    x_all = df[feat_cols].apply(pd.to_numeric, errors="coerce").fillna(df[feat_cols].median(numeric_only=True))
    keep, dropped = _cluster_collinear(x_all, cfg.attr_corr_threshold)
    keep = keep[: cfg.attr_max_predictors]
    x = x_all[keep].to_numpy(dtype=float)
    y = df[target_col].to_numpy(dtype=float)

    n_splits = max(2, min(cfg.attr_n_splits, len(df) // 20))
    tscv = TimeSeriesSplit(n_splits=n_splits)
    model = Pipeline(
        [
            ("scale", StandardScaler()),
            ("enet", ElasticNetCV(l1_ratio=[0.1, 0.5, 0.9], cv=tscv, max_iter=10000)),
        ]
    )
    model.fit(x, y)

    r2s = []
    for tr, te in tscv.split(x):
        m = Pipeline(
            [("scale", StandardScaler()), ("enet", ElasticNetCV(l1_ratio=[0.1, 0.5, 0.9], cv=2, max_iter=10000))]
        )
        m.fit(x[tr], y[tr])
        r2s.append(m.score(x[te], y[te]))

    perm = permutation_importance(model, x, y, n_repeats=cfg.attr_perm_repeats, random_state=0)
    coefs = model.named_steps["enet"].coef_
    importances = (
        pd.DataFrame({"feature": keep, "coef": coefs, "perm_importance": perm.importances_mean})
        .sort_values("perm_importance", ascending=False)
        .reset_index(drop=True)
    )
    return FactorResult(importances, float(np.mean(r2s)), float(np.std(r2s)), dropped, _CAVEAT)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_factors.py -v`
Expected: PASS (1 test).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/factors.py tests/analysis/test_factors.py
git commit -m "feat: add feature-impact attribution with small-data guardrails"
```

---

### Task 13: `progression.py` — progression metrics

**Files:**
- Create: `running_analysis/progression.py`
- Test: `tests/analysis/test_progression.py`

**Interfaces:**
- Consumes: `config.DEFAULTS`.
- Produces: `progression_metrics(perf_table, activities, cfg=DEFAULTS) -> dict[str, pd.DataFrame]` with keys `perf_trend` (date-sorted perf_index with a rolling mean) and `pace_duration_curve` (best `avg_speed_mps` per distance bucket). `perf_table` is `performance.performance_table` output; `activities` supplies `distance_m`, `avg_speed_mps`.

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_progression.py`:
```python
import pandas as pd

from running_analysis import progression


def test_progression_metrics_keys_and_trend():
    perf = pd.DataFrame(
        {
            "activity_id": ["1", "2", "3"],
            "start_time_local": pd.to_datetime(["2026-01-01", "2026-01-08", "2026-01-15"]),
            "perf_index": [1.0, 1.1, 1.2],
        }
    )
    activities = pd.DataFrame(
        {"distance_m": [5000.0, 10000.0, 5000.0], "avg_speed_mps": [3.0, 2.8, 3.2]}
    )
    out = progression.progression_metrics(perf, activities)
    assert "perf_trend" in out and "pace_duration_curve" in out
    assert out["perf_trend"]["perf_index"].is_monotonic_increasing
    # best 5 km speed is the faster of the two 5 km runs
    curve = out["pace_duration_curve"].set_index("distance_bucket_m")["best_speed_mps"]
    assert curve.loc[5000] == 3.2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_progression.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Write minimal implementation**

`running_analysis/progression.py`:
```python
"""Progression metrics over time."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import DEFAULTS, AnalysisConfig

_BUCKETS = [1000, 3000, 5000, 10000, 21100, 42200]


def _bucket(distance_m: float) -> int | None:
    for b in _BUCKETS:
        if abs(distance_m - b) <= 0.1 * b:  # within 10% of a standard distance
            return b
    return None


def progression_metrics(
    perf_table: pd.DataFrame, activities: pd.DataFrame, cfg: AnalysisConfig = DEFAULTS
) -> dict[str, pd.DataFrame]:
    perf_trend = perf_table.sort_values("start_time_local").reset_index(drop=True)
    perf_trend["perf_index_roll"] = perf_trend["perf_index"].rolling(5, min_periods=1).mean()

    rows = []
    if {"distance_m", "avg_speed_mps"} <= set(activities.columns):
        tmp = activities.copy()
        tmp["distance_bucket_m"] = tmp["distance_m"].apply(
            lambda d: _bucket(float(d)) if pd.notna(d) else None
        )
        tmp = tmp.dropna(subset=["distance_bucket_m", "avg_speed_mps"])
        for bucket, grp in tmp.groupby("distance_bucket_m"):
            rows.append(
                {"distance_bucket_m": int(bucket), "best_speed_mps": float(grp["avg_speed_mps"].max())}
            )
    curve = pd.DataFrame(rows, columns=["distance_bucket_m", "best_speed_mps"]).sort_values(
        "distance_bucket_m"
    )
    return {"perf_trend": perf_trend, "pace_duration_curve": curve}
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_progression.py -v`
Expected: PASS (1 test).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/progression.py tests/analysis/test_progression.py
git commit -m "feat: add progression metrics (trend + pace-duration curve)"
```

---

### Task 14: `charts.py` — matplotlib chart output

**Files:**
- Create: `running_analysis/charts.py`
- Test: `tests/analysis/test_charts.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `save_line_chart(series_map: dict[str, pd.Series], title: str, ylabel: str, out_path: Path) -> Path` (writes a non-empty PNG using the Agg backend, one line per series). `matplotlib.use("Agg")` is set at import.

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_charts.py`:
```python
import pandas as pd

from running_analysis import charts


def test_save_line_chart_writes_png(tmp_path):
    s = pd.Series([1.0, 2.0, 3.0], index=pd.date_range("2026-01-01", periods=3))
    out = charts.save_line_chart({"perf": s}, "Progression", "index", tmp_path / "p.png")
    assert out.exists()
    assert out.stat().st_size > 0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_charts.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Write minimal implementation**

`running_analysis/charts.py`:
```python
"""Headless matplotlib chart generation (Agg backend -> PNG files)."""
from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import pandas as pd  # noqa: E402


def save_line_chart(
    series_map: dict[str, "pd.Series"], title: str, ylabel: str, out_path: Path
) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(8, 4.5))
    for label, series in series_map.items():
        ax.plot(series.index, series.to_numpy(dtype=float), label=label)
    ax.set_title(title)
    ax.set_ylabel(ylabel)
    ax.legend()
    fig.autofmt_xdate()
    fig.tight_layout()
    fig.savefig(out_path, dpi=100)
    plt.close(fig)
    return out_path
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_charts.py -v`
Expected: PASS (1 test).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/charts.py tests/analysis/test_charts.py
git commit -m "feat: add headless matplotlib chart output"
```

---

### Task 15: `reports.py` — markdown + CSV report assembly

**Files:**
- Create: `running_analysis/reports.py`
- Test: `tests/analysis/test_reports.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `write_report(results: dict, out_dir: Path) -> Path` — writes `report.md` (embedding a `## Factors`, `## Trends`, `## Progression` section and always a `## Caveats` section) plus companion CSVs for any DataFrame in `results`, and returns the report path. `results` keys used: `factors` (FactorResult or None), `progression` (dict of DataFrames), `runner_type` (str), `caveats` (list[str]), `chart_paths` (list[Path]).

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_reports.py`:
```python
import pandas as pd

from running_analysis import reports


def test_write_report_creates_md_and_csvs(tmp_path):
    results = {
        "factors": None,
        "progression": {"perf_trend": pd.DataFrame({"perf_index": [1.0, 1.1]})},
        "runner_type": "endurance-leaning",
        "caveats": ["ACWR is exploratory."],
        "chart_paths": [],
    }
    path = reports.write_report(results, tmp_path)
    assert path.name == "report.md"
    text = path.read_text()
    assert "## Progression" in text and "## Caveats" in text
    assert "endurance-leaning" in text
    assert (tmp_path / "progression_perf_trend.csv").exists()
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_reports.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Write minimal implementation**

`running_analysis/reports.py`:
```python
"""Assemble a markdown report + companion CSVs from analysis outputs."""
from __future__ import annotations

from pathlib import Path

import pandas as pd


def write_report(results: dict, out_dir: Path) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    lines: list[str] = ["# Running Analysis Report", ""]

    lines.append(f"**Runner type:** {results.get('runner_type', 'unknown')}")
    lines.append("")

    factors = results.get("factors")
    lines.append("## Factors")
    if factors is not None:
        lines.append(f"Cross-validated R^2: {factors.cv_r2_mean:.2f} (+/- {factors.cv_r2_std:.2f})")
        lines.append("")
        lines.append(factors.importances.to_markdown(index=False))
        factors.importances.to_csv(out_dir / "factor_importances.csv", index=False)
    else:
        lines.append("_Not enough data to attribute factors._")
    lines.append("")

    lines.append("## Progression")
    for name, df in (results.get("progression") or {}).items():
        lines.append(f"### {name}")
        lines.append(df.head(20).to_markdown(index=False))
        df.to_csv(out_dir / f"progression_{name}.csv", index=False)
        lines.append("")

    for chart in results.get("chart_paths") or []:
        lines.append(f"![{Path(chart).stem}]({Path(chart).name})")
    lines.append("")

    lines.append("## Caveats")
    for c in results.get("caveats") or []:
        lines.append(f"- {c}")
    lines.append("")

    report_path = out_dir / "report.md"
    report_path.write_text("\n".join(lines))
    return report_path
```

Note: `DataFrame.to_markdown` requires the `tabulate` package. If unavailable, replace the two `.to_markdown(...)` calls with `.to_string(index=False)` (no new dependency). Confirm during implementation and pick the no-dependency path if `tabulate` is not already installed.

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_reports.py -v`
Expected: PASS (1 test).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/reports.py tests/analysis/test_reports.py
git commit -m "feat: add markdown + CSV report assembly"
```

---

### Task 16: `cli.py` + `__main__.py` — orchestration

**Files:**
- Create: `running_analysis/cli.py`
- Create: `running_analysis/__main__.py`
- Test: `tests/analysis/test_cli.py`

**Interfaces:**
- Consumes: all prior modules.
- Produces: `run_analysis(data_dir, out_dir, today, logger=print, cfg=DEFAULTS) -> dict` (loads data, derives profile, builds perf table + load series, runs analysis modules, writes report; per-item try/except with error counting; returns summary dict `{"runs", "perf_scored", "errors", "report"}`); `main(argv=None) -> int`.

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_cli.py`:
```python
from pathlib import Path

import numpy as np
import pandas as pd

from running_analysis import cli


def _make_data(data_dir: Path):
    (data_dir / "activity_streams").mkdir(parents=True)
    n = 300
    for aid, speed, temp in (("1", 3.0, 10.0), ("2", 3.2, 12.0)):
        t = np.arange(n)
        pd.DataFrame(
            {"elapsed_s": t, "distance_m": t * speed, "altitude_m": np.zeros(n), "hr": np.full(n, 150.0)}
        ).to_csv(data_dir / "activity_streams" / f"{aid}.csv", index=False)
    pd.DataFrame(
        {
            "activity_id": ["1", "2"],
            "start_time_local": ["2026-01-01 07:00:00", "2026-01-08 07:00:00"],
            "activity_type": ["running", "running"],
            "distance_m": [900.0, 960.0],
            "duration_s": [300.0, 300.0],
            "avg_speed_mps": [3.0, 3.2],
            "avg_hr": [150.0, 150.0],
            "max_hr": [180.0, 182.0],
            "temperature_c": [10.0, 12.0],
        }
    ).to_csv(data_dir / "activities.csv", index=False)
    pd.DataFrame(
        {"date": ["2026-01-01", "2026-01-08"], "resting_hr": [48.0, 49.0], "max_hr": [180.0, 178.0]}
    ).to_csv(data_dir / "wellness_daily.csv", index=False)


def test_run_analysis_writes_report_and_is_rerunnable(tmp_path):
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _make_data(data_dir)
    summary = cli.run_analysis(data_dir, out_dir, today="2026-01-15", logger=lambda *a: None)
    assert summary["runs"] == 2
    assert Path(summary["report"]).exists()
    # rerun is safe
    summary2 = cli.run_analysis(data_dir, out_dir, today="2026-01-15", logger=lambda *a: None)
    assert summary2["runs"] == 2
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_cli.py -v`
Expected: FAIL — `ModuleNotFoundError`.

- [ ] **Step 3: Write minimal implementation**

`running_analysis/cli.py`:
```python
"""Orchestration: load -> profile -> performance/load -> analysis -> report."""
from __future__ import annotations

import argparse
import os
from pathlib import Path

from . import loaders, athlete, performance, load, trends, factors, progression, reports, charts
from .config import DEFAULTS, AnalysisConfig


def run_analysis(
    data_dir, out_dir, today: str, logger=print, cfg: AnalysisConfig = DEFAULTS
) -> dict:
    data_dir = Path(data_dir)
    out_dir = Path(out_dir)
    errors = 0

    activities = loaders.load_activities(data_dir)
    wellness = loaders.load_wellness(data_dir)
    streams_by_id: dict[str, "object"] = {}
    for aid, stream in loaders.iter_streams(data_dir):
        streams_by_id[aid] = stream

    profile = athlete.derive_profile(activities, wellness, cfg)
    perf_table = performance.performance_table(activities, streams_by_id, profile, cfg)

    # training load
    daily_trimp: dict[str, float] = {}
    for _, row in activities.iterrows():
        try:
            aid = str(row["activity_id"])
            stream = streams_by_id.get(aid)
            if stream is None or profile.hr_max is None or profile.hr_rest is None:
                continue
            tr = load.trimp_from_stream(stream, profile.hr_max, profile.hr_rest, cfg)
            if tr is not None and row.get("start_time_local") is not None:
                day = str(row["start_time_local"])[:10]
                daily_trimp[day] = daily_trimp.get(day, 0.0) + tr
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR load for activity: {exc}")
            errors += 1

    prog = progression.progression_metrics(perf_table, activities, cfg)

    # runner typing from critical-speed on best short efforts (best-effort; may be insufficient)
    runner_type = "unknown"
    try:
        efforts = [
            (float(r["distance_m"]), float(r["duration_s"]))
            for _, r in activities.iterrows()
            if r.get("distance_m") and r.get("duration_s")
        ]
        cs_fit = trends.fit_critical_speed(efforts, cfg)
        if cs_fit.cs:
            ratio = (cs_fit.d_prime or 0) / cs_fit.cs
            runner_type = "speed-leaning" if ratio > 40 else "endurance-leaning"
            runner_type += f" (CS={cs_fit.cs:.2f} m/s, confidence={cs_fit.confidence})"
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR critical speed: {exc}")
        errors += 1

    # factor attribution (best-effort; needs enough scored runs)
    factor_result = None
    if len(perf_table) >= 20:
        try:
            feat = perf_table.merge(
                wellness, left_on=perf_table["start_time_local"].astype(str).str[:10],
                right_on="date", how="left",
            )
            feat = feat.rename(columns={"start_time_local": "t"})
            factor_result = factors.attribute_factors(feat, "perf_index", "t", cfg)
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR attribution: {exc}")
            errors += 1

    chart_paths = []
    if not perf_table.empty:
        s = perf_table.set_index("start_time_local")["perf_index"]
        chart_paths.append(
            charts.save_line_chart({"perf_index": s}, "Performance trend", "index", out_dir / "perf_trend.png")
        )

    caveats = [
        "Performance factors are predictive, not causal (small n, confounded wellness).",
        "ACWR and Banister fitness-fatigue are exploratory/descriptive at this data scale.",
        "temperature_c, avg_stride_length_cm, split_type are provisional export fields.",
    ]
    results = {
        "factors": factor_result,
        "progression": prog,
        "runner_type": runner_type,
        "caveats": caveats,
        "chart_paths": chart_paths,
    }
    report = reports.write_report(results, out_dir)
    logger(f"{len(activities)} runs, {len(perf_table)} scored, {errors} errors")
    return {"runs": len(activities), "perf_scored": len(perf_table), "errors": errors, "report": str(report)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="running_analysis")
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("analyze", help="Run the full analysis and write a report.")
    p.add_argument("--data-dir", default="data")
    p.add_argument("--out-dir", default="data/analysis")
    args = parser.parse_args(argv)

    from datetime import date

    summary = run_analysis(args.data_dir, args.out_dir, today=date.today().isoformat())
    print(f"Report written to {summary['report']}")
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
```

`running_analysis/__main__.py`:
```python
import sys

from .cli import main

sys.exit(main())
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_cli.py -v`
Expected: PASS (1 test). Note: if the merge in `attribute_factors` path errors on this tiny 2-run dataset it is skipped (guarded by `len >= 20`), so the CLI test does not exercise it.

- [ ] **Step 5: Commit**

```bash
git add running_analysis/cli.py running_analysis/__main__.py tests/analysis/test_cli.py
git commit -m "feat: add analysis CLI orchestration and entrypoint"
```

---

### Task 17: Full-suite verification + end-to-end run

**Files:**
- Modify (if needed): any module surfaced by the real-data run.

**Interfaces:**
- Consumes: everything.
- Produces: a validated end-to-end analysis against the real export.

- [ ] **Step 1: Run the whole suite with warnings-as-errors**

Run: `.venv/bin/python -m pytest tests/analysis -q -W error::FutureWarning`
Expected: all tests pass, no warnings.

- [ ] **Step 2: Run the full existing suite (no regressions)**

Run: `.venv/bin/python -m pytest -q`
Expected: existing 36 tests still pass plus the new analysis tests.

- [ ] **Step 3: Run against the real export**

Run: `.venv/bin/python -m running_analysis analyze --data-dir data --out-dir data/analysis`
Expected: prints a report path; `data/analysis/report.md` and `data/analysis/perf_trend.png` exist.

- [ ] **Step 4: Sanity-check outputs**

Open `data/analysis/report.md`. Confirm: perf-index values are finite and ordered plausibly; the pace-duration curve speeds are in a believable m/s range; runner-type line renders with a confidence tag; the Caveats section is present. Spot-check one run's `gap_pace`/`perf_index` by hand against its stream file. Note any provisional-field surprises (`temperature_c` scale, `avg_stride_length_cm` unit, `split_type`) for a follow-up.

- [ ] **Step 5: Commit any fixes**

```bash
git add -A
git commit -m "fix: reconcile analysis layer with real export data"
```

---

## Self-Review Notes

- **Spec coverage:** loaders (Data source) → Task 3; gap/Minetti → Task 4; temperature → Task 5; VDOT/zones → Task 6; TRIMP/ACWR/Banister → Task 7; decoupling/EF/drift → Task 8; critical speed + pacing (trends analysis) → Task 9; athlete profile → Task 10; performance index → Task 11; factor attribution (analysis) → Task 12; progression (analysis) → Task 13; charts → Task 14; reports → Task 15; CLI → Task 16; config/defaults → Task 2; deps/scaffold → Task 1; end-to-end verification → Task 17. Prediction and training-plan generation are explicitly out of scope (deferred).
- **Deferred-but-reused primitives:** `zones.velocity_at_vdot`, `trends.fit_critical_speed`, `load.daily_load_series`, `performance.performance_index` are the hooks the prediction subsystem will consume — built here, unused endpoints not added (YAGNI).
- **Provisional fields:** `temperature_c` feeds `environment` and `performance`; if the live scale differs from °C, only `config.temp_*` and the neutralization need adjustment (isolated). Flagged in Task 17 and the report caveats.
- **`to_markdown` dependency:** Task 15 notes the `tabulate` fallback to `to_string` to avoid an unplanned dependency — resolve at implementation time.
- **Type consistency:** `AnalysisConfig`/`DEFAULTS`, `AthleteProfile`, `CriticalSpeedFit`, `FactorResult` field names and the function signatures in the "Shared signatures" block are used consistently across Tasks 2–16.
