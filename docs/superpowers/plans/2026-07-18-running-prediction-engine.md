# Running Prediction Engine Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a race-prediction subsystem to `running_analysis/` — current race times at 5K/10K/HM/marathon with optimized splits, a future-date projection, and a break/detraining estimate — exposed via a new `predict` CLI subcommand.

**Architecture:** New flat, pure modules (`race_fitness`, `race_models`, `pacing`, `scenarios`, `predict_reports`) that reuse the analysis foundation's VDOT math (`zones.py`) and critical-speed fit (`trends.py`) unchanged, read data only through `loaders.py`, and are orchestrated by `cli.run_prediction`. `cli.main()` is the only impure entry point.

**Tech Stack:** Python 3, pandas, numpy, scipy (`brentq`), pytest. No new dependencies.

## Global Constraints

- **No new runtime dependencies** — only `numpy`, `scipy`, `scikit-learn`, `matplotlib`, `pandas` (already pinned). Bespoke math is hand-written.
- **Units:** distance metres, time seconds, pace sec/km; velocity internally m/min (matches `zones.py`).
- **All science constants live in `config.py`** as frozen-dataclass fields with citeable defaults, overridable via `dataclasses.replace`. No magic numbers in module code.
- **Pure functions with injected I/O:** `run_prediction` takes paths/clock/logger as arguments; only `main()` touches the real world.
- **Small-data guardrails & graceful degradation:** thin/absent data returns `None`/empty + a confidence label and a "not enough data" report section — never raises. Per-scenario broad `except Exception  # noqa: BLE001`, logged and counted (mirrors `cli.run_analysis`).
- **Honest uncertainty:** every prediction carries a range + confidence; marathon, projection, and detraining always render explicit caveats.
- **Tests verify real behavior** (real file I/O, real control flow), no mock echoes. Suite must stay warning-clean under `.venv/bin/python -m pytest -W error::FutureWarning`.
- **Run everything through the venv:** `.venv/bin/python -m pytest -q`.
- **Commit style:** conventional commits; end messages with the `Co-Authored-By` trailer.

---

### Task 1: Config constants for prediction

**Files:**
- Modify: `running_analysis/config.py` (add fields to `AnalysisConfig`)
- Test: `tests/analysis/test_config.py` (add one test)

**Interfaces:**
- Consumes: nothing.
- Produces: new `AnalysisConfig` fields (all with defaults):
  `pred_min_effort_dist_m: float`, `pred_effort_hrr_floor: float`,
  `pred_effort_hrr_floor_relaxed: float`, `pred_recency_window_days: float`,
  `pred_fitness_halflife_days: float`, `pred_min_effort_efforts: int`,
  `pred_min_trend_efforts: int`, `riegel_exponent: float`,
  `split_negative_frac: float`, `split_marathon_fade_frac: float`,
  `proj_max_vdot_gain_per_week: float`, `proj_vdot_uncertainty_base: float`,
  `proj_vdot_uncertainty_per_week: float`, `detrain_tau_days: float`,
  `detrain_floor_frac: float`, `detrain_submax_hr_rise_frac: float`.

- [ ] **Step 1: Write the failing test**

Add to `tests/analysis/test_config.py`:

```python
def test_prediction_defaults_present_and_sane():
    from running_analysis.config import DEFAULTS
    assert DEFAULTS.pred_min_effort_dist_m == 1500.0
    assert 0.0 < DEFAULTS.pred_effort_hrr_floor <= 1.0
    assert DEFAULTS.pred_effort_hrr_floor_relaxed < DEFAULTS.pred_effort_hrr_floor
    assert DEFAULTS.pred_fitness_halflife_days > 0
    assert DEFAULTS.riegel_exponent == 1.06
    assert 0.0 < DEFAULTS.split_negative_frac < 0.1
    assert 0.0 < DEFAULTS.split_marathon_fade_frac < 0.1
    assert DEFAULTS.proj_max_vdot_gain_per_week > 0
    assert 0.0 < DEFAULTS.detrain_floor_frac < 1.0
    assert 0.0 < DEFAULTS.detrain_submax_hr_rise_frac < 1.0
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_config.py::test_prediction_defaults_present_and_sane -v`
Expected: FAIL with `AttributeError: ... 'pred_min_effort_dist_m'`.

- [ ] **Step 3: Add the fields**

In `running_analysis/config.py`, insert this block inside the `AnalysisConfig`
dataclass, immediately before the `# Athlete profile.` section:

```python
    # --- Race prediction: current fitness (EWMA of qualifying-effort VDOTs) ---
    pred_min_effort_dist_m: float = 1500.0
    pred_effort_hrr_floor: float = 0.85         # only >= threshold-effort runs define VDOT
    pred_effort_hrr_floor_relaxed: float = 0.75  # one-step widen if no qualifying efforts
    pred_recency_window_days: float = 180.0
    pred_fitness_halflife_days: float = 18.0
    pred_min_effort_efforts: int = 3            # >= this -> 'moderate' confidence
    pred_min_trend_efforts: int = 4             # >= this -> compute a trend slope

    # --- Race models ---
    riegel_exponent: float = 1.06               # Riegel 1981 endurance exponent

    # --- Optimized splits ---
    split_negative_frac: float = 0.01           # last third ~1% faster (<= HM)
    split_marathon_fade_frac: float = 0.02      # marathon final quarter ~2% slower

    # --- Future-date projection ---
    proj_max_vdot_gain_per_week: float = 0.5    # physiological upside cap
    proj_vdot_uncertainty_base: float = 0.5
    proj_vdot_uncertainty_per_week: float = 0.15

    # --- Detraining (Mujika & Padilla 2000; Coyle 1984) ---
    detrain_tau_days: float = 20.0
    detrain_floor_frac: float = 0.70            # VDOT asymptote as frac of current
    detrain_submax_hr_rise_frac: float = 0.10   # max fractional submax-HR rise at full detrain
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_config.py -v`
Expected: PASS (all config tests).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/config.py tests/analysis/test_config.py
git commit -m "feat: add prediction config constants

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 2: Race-time models + ensemble

**Files:**
- Create: `running_analysis/race_models.py`
- Test: `tests/analysis/test_race_models.py`

**Interfaces:**
- Consumes: `zones.velocity_at_vdot`, `zones.vdot_from_effort`, `AnalysisConfig`.
- Produces:
  - `RacePrediction` (frozen dataclass): `distance_m: float`,
    `central_time_s: float`, `low_s: float`, `high_s: float`,
    `pace_s_per_km: float`, `per_model: dict`, `confidence: str`,
    `caveats: tuple[str, ...]`.
  - `vdot_race_time(vdot: float, dist_m: float) -> float`
  - `riegel_time(ref_dist_m, ref_time_s, target_dist_m, exp=None, cfg=DEFAULTS) -> float`
  - `cs_race_time(cs, d_prime, dist_m) -> float | None`
  - `ensemble_race_time(vdot, dist_m, cs_fit=None, ref_effort=None, cfg=DEFAULTS) -> RacePrediction`
    (`cs_fit` is a `trends.CriticalSpeedFit` or None; `ref_effort` is a
    `(dist_m, time_s)` tuple or None.)

- [ ] **Step 1: Write the failing test**

Create `tests/analysis/test_race_models.py`:

```python
import math

import pytest

from running_analysis import race_models, zones
from running_analysis.trends import CriticalSpeedFit

_MARATHON = 42195.0


def test_vdot_race_time_round_trips_vdot_from_effort():
    # time predicted at a VDOT, fed back through vdot_from_effort, recovers it
    for vdot in (40.0, 50.0, 60.0):
        for dist in (5000.0, 10000.0, 21097.5):
            t = race_models.vdot_race_time(vdot, dist)
            assert t > 0
            recovered = zones.vdot_from_effort(dist, t)
            assert recovered == pytest.approx(vdot, abs=0.2)


def test_vdot_race_time_monotonic_in_distance():
    v = 50.0
    assert race_models.vdot_race_time(v, 5000.0) < race_models.vdot_race_time(v, 10000.0)


def test_riegel_time_matches_power_law():
    t = race_models.riegel_time(5000.0, 1200.0, 10000.0)
    assert t == pytest.approx(1200.0 * 2.0 ** 1.06, rel=1e-9)


def test_cs_race_time_linear_and_guards_below_d_prime():
    assert race_models.cs_race_time(5.0, 200.0, 5000.0) == pytest.approx((5000.0 - 200.0) / 5.0)
    assert race_models.cs_race_time(5.0, 200.0, 100.0) is None
    assert race_models.cs_race_time(0.0, 200.0, 5000.0) is None


def test_ensemble_central_is_vdot_and_range_brackets_models():
    cs_fit = CriticalSpeedFit(cs=5.0, d_prime=200.0, confidence="moderate", n_efforts=3)
    pred = race_models.ensemble_race_time(50.0, 10000.0, cs_fit=cs_fit, ref_effort=(5000.0, 1200.0))
    assert pred.per_model["vdot"] == pytest.approx(pred.central_time_s)
    assert pred.low_s <= pred.central_time_s <= pred.high_s
    assert pred.confidence == "moderate"  # >= 2 models
    assert pred.pace_s_per_km == pytest.approx(pred.central_time_s / 10.0)


def test_ensemble_vdot_only_collapses_range_and_lowers_confidence():
    pred = race_models.ensemble_race_time(50.0, 10000.0)
    assert pred.low_s == pytest.approx(pred.central_time_s)
    assert pred.high_s == pytest.approx(pred.central_time_s)
    assert pred.confidence == "low"


def test_marathon_carries_endurance_caveat():
    pred = race_models.ensemble_race_time(50.0, _MARATHON)
    assert any("Marathon" in c for c in pred.caveats)
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_race_models.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'running_analysis.race_models'`.

- [ ] **Step 3: Write the implementation**

Create `running_analysis/race_models.py`:

```python
"""Race-time prediction models (VDOT, Critical Speed, Riegel) and ensemble.

Units: distance metres, time seconds, pace sec/km; velocity internally m/min
(foundation convention in zones.py).
"""
from __future__ import annotations

from dataclasses import dataclass

from scipy.optimize import brentq

from .config import DEFAULTS, AnalysisConfig
from . import zones

_MARATHON_M = 42195.0
_SANITY_HI = 1.5   # cross-check models may widen the band only within +/- these
_SANITY_LO = 0.67  # multiples of the VDOT central estimate


@dataclass(frozen=True)
class RacePrediction:
    distance_m: float
    central_time_s: float
    low_s: float
    high_s: float
    pace_s_per_km: float
    per_model: dict
    confidence: str
    caveats: tuple[str, ...] = ()


def vdot_race_time(vdot: float, dist_m: float) -> float:
    """Time (s) to cover dist_m at the given VDOT.

    Inverse of zones.velocity_at_vdot: solve for t_min such that
    velocity_at_vdot(vdot, t_min*60) * t_min == dist_m. Total distance is
    monotonic increasing in time, so brentq brackets cleanly over 0.05..600 min.
    """
    def gap(t_min: float) -> float:
        v = zones.velocity_at_vdot(vdot, t_min * 60.0)  # m/min
        return v * t_min - dist_m
    t_min = brentq(gap, 0.05, 600.0)
    return t_min * 60.0


def riegel_time(ref_dist_m: float, ref_time_s: float, target_dist_m: float,
                exp: float | None = None, cfg: AnalysisConfig = DEFAULTS) -> float:
    e = cfg.riegel_exponent if exp is None else exp
    return ref_time_s * (target_dist_m / ref_dist_m) ** e


def cs_race_time(cs, d_prime, dist_m: float):
    """Time (s) for dist_m from CS (m/s) + D' (m): t = (dist - D')/cs."""
    if not cs or cs <= 0:
        return None
    t = (dist_m - (d_prime or 0.0)) / cs
    return t if t > 0 else None


def ensemble_race_time(vdot, dist_m, cs_fit=None, ref_effort=None,
                       cfg: AnalysisConfig = DEFAULTS) -> RacePrediction:
    central = vdot_race_time(vdot, dist_m)
    per_model = {"vdot": central}

    cs_t = None
    if cs_fit is not None and getattr(cs_fit, "cs", None):
        cs_t = cs_race_time(cs_fit.cs, getattr(cs_fit, "d_prime", None), dist_m)
    per_model["cs"] = cs_t

    rg_t = None
    if ref_effort is not None:
        rd, rt = ref_effort
        if rd and rt and rd > 0:
            rg_t = riegel_time(rd, rt, dist_m, cfg=cfg)
    per_model["riegel"] = rg_t

    times = [central]
    lo_bound, hi_bound = central * _SANITY_LO, central * _SANITY_HI
    for t in (cs_t, rg_t):
        if t is not None and lo_bound <= t <= hi_bound:
            times.append(t)

    caveats = []
    if abs(dist_m - _MARATHON_M) < 1.0:
        caveats.append(
            "Marathon extrapolates beyond VDOT's validated range and assumes "
            "adequate long-run endurance / fueling."
        )

    n_models = sum(1 for t in per_model.values() if t is not None)
    confidence = "moderate" if n_models >= 2 else "low"
    return RacePrediction(
        distance_m=dist_m,
        central_time_s=central,
        low_s=min(times),
        high_s=max(times),
        pace_s_per_km=central / (dist_m / 1000.0),
        per_model=per_model,
        confidence=confidence,
        caveats=tuple(caveats),
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_race_models.py -v`
Expected: PASS (7 tests).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/race_models.py tests/analysis/test_race_models.py
git commit -m "feat: add VDOT/CS/Riegel race-time models and ensemble

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 3: Current-fitness estimate

**Files:**
- Create: `running_analysis/race_fitness.py`
- Test: `tests/analysis/test_race_fitness.py`

**Interfaces:**
- Consumes: `zones.vdot_from_effort`, `athlete.AthleteProfile`, `AnalysisConfig`.
- Produces:
  - `CurrentFitness` (frozen dataclass): `vdot: float | None`,
    `slope_per_week: float`, `n_efforts: int`, `confidence: str`.
  - `effort_vdots(activities, profile, today, cfg=DEFAULTS, hrr_floor=None) -> pd.DataFrame`
    (columns: `start_time_local` datetime, `vdot`, `distance_m`, `duration_s`).
  - `current_vdot(efforts, today, profile, cfg=DEFAULTS) -> CurrentFitness`
  - `estimate_fitness(activities, profile, today, cfg=DEFAULTS) -> tuple[CurrentFitness, pd.DataFrame]`
  - `best_recent_effort(efforts) -> tuple[float, float] | None`

- [ ] **Step 1: Write the failing test**

Create `tests/analysis/test_race_fitness.py`:

```python
import numpy as np
import pandas as pd
import pytest

from running_analysis import race_fitness
from running_analysis.athlete import AthleteProfile

_TODAY = "2026-07-18"


def _profile(hr_max=190.0, hr_rest=50.0):
    return AthleteProfile(hr_max=hr_max, hr_rest=hr_rest, vdot=None, hr_zones={}, pace_zones={})


def _activities(rows):
    return pd.DataFrame(rows)


def test_effort_filter_excludes_easy_and_short_and_stale():
    prof = _profile()
    acts = _activities([
        # hard 5k, recent -> qualifies (frac = (175-50)/140 = 0.89)
        {"distance_m": 5000.0, "duration_s": 1300.0, "avg_hr": 175.0,
         "start_time_local": pd.Timestamp("2026-07-10")},
        # easy jog, recent -> excluded (frac 0.5)
        {"distance_m": 5000.0, "duration_s": 1800.0, "avg_hr": 120.0,
         "start_time_local": pd.Timestamp("2026-07-11")},
        # hard but too short -> excluded
        {"distance_m": 800.0, "duration_s": 200.0, "avg_hr": 180.0,
         "start_time_local": pd.Timestamp("2026-07-12")},
        # hard but stale (> 180 days) -> excluded
        {"distance_m": 5000.0, "duration_s": 1300.0, "avg_hr": 178.0,
         "start_time_local": pd.Timestamp("2025-01-01")},
    ])
    eff = race_fitness.effort_vdots(acts, prof, _TODAY)
    assert len(eff) == 1
    assert eff.iloc[0]["distance_m"] == 5000.0


def test_current_vdot_weights_recent_efforts_more():
    prof = _profile()
    # two qualifying hard efforts: old slow (low vdot), recent fast (high vdot)
    acts = _activities([
        {"distance_m": 5000.0, "duration_s": 1500.0, "avg_hr": 180.0,
         "start_time_local": pd.Timestamp("2026-05-01")},
        {"distance_m": 5000.0, "duration_s": 1200.0, "avg_hr": 180.0,
         "start_time_local": pd.Timestamp("2026-07-15")},
    ])
    eff = race_fitness.effort_vdots(acts, prof, _TODAY)
    fit = race_fitness.current_vdot(eff, _TODAY, prof)
    slow_vdot = eff.sort_values("start_time_local").iloc[0]["vdot"]
    fast_vdot = eff.sort_values("start_time_local").iloc[1]["vdot"]
    # EWMA sits between the two but nearer the recent (faster) one
    assert slow_vdot < fit.vdot <= fast_vdot
    assert fit.vdot > (slow_vdot + fast_vdot) / 2.0


def test_confidence_ladder_and_insufficient():
    prof = _profile()
    empty = race_fitness.effort_vdots(_activities([]), prof, _TODAY) \
        if False else race_fitness.effort_vdots(
            pd.DataFrame(columns=["distance_m", "duration_s", "avg_hr", "start_time_local"]),
            prof, _TODAY)
    fit = race_fitness.current_vdot(empty, _TODAY, prof)
    assert fit.vdot is None and fit.confidence == "insufficient"


def test_estimate_fitness_relaxes_floor_when_empty():
    prof = _profile()
    # only a moderate-intensity effort (frac 0.78): excluded at 0.85, kept at 0.75
    acts = _activities([
        {"distance_m": 6000.0, "duration_s": 1800.0, "avg_hr": 159.0,
         "start_time_local": pd.Timestamp("2026-07-10")},
    ])
    fit, eff = race_fitness.estimate_fitness(acts, prof, _TODAY)
    assert fit.vdot is not None
    assert fit.confidence == "low"  # widened floor caps confidence
    assert len(eff) == 1


def test_best_recent_effort_returns_highest_vdot_pair():
    prof = _profile()
    acts = _activities([
        {"distance_m": 5000.0, "duration_s": 1500.0, "avg_hr": 180.0,
         "start_time_local": pd.Timestamp("2026-07-01")},
        {"distance_m": 5000.0, "duration_s": 1200.0, "avg_hr": 180.0,
         "start_time_local": pd.Timestamp("2026-07-10")},
    ])
    eff = race_fitness.effort_vdots(acts, prof, _TODAY)
    ref = race_fitness.best_recent_effort(eff)
    assert ref == (5000.0, 1200.0)  # faster effort has higher vdot


def test_hr_missing_profile_falls_back_to_distance_recency_only():
    prof = _profile(hr_max=None, hr_rest=None)
    acts = _activities([
        {"distance_m": 5000.0, "duration_s": 1300.0, "avg_hr": 120.0,
         "start_time_local": pd.Timestamp("2026-07-10")},
    ])
    eff = race_fitness.effort_vdots(acts, prof, _TODAY)
    assert len(eff) == 1  # no intensity filter applied
    fit = race_fitness.current_vdot(eff, _TODAY, prof)
    assert fit.confidence == "low"  # HR unavailable caps confidence
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_race_fitness.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'running_analysis.race_fitness'`.

- [ ] **Step 3: Write the implementation**

Create `running_analysis/race_fitness.py`:

```python
"""Current race-fitness estimate: EWMA of recent qualifying-effort VDOTs.

A VDOT derived from one run is only meaningful for a near-maximal effort, so we
filter to 'qualifying efforts' (long enough, hard enough, recent enough) before
weighting. Works off activities columns only (distance_m, duration_s, avg_hr) --
no stream dependency.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import DEFAULTS, AnalysisConfig
from .athlete import AthleteProfile
from . import zones

_EFFORT_COLS = ["start_time_local", "vdot", "distance_m", "duration_s"]


@dataclass(frozen=True)
class CurrentFitness:
    vdot: float | None
    slope_per_week: float
    n_efforts: int
    confidence: str  # "insufficient" | "low" | "moderate"


def _hr_fraction(avg_hr, profile: AthleteProfile):
    if profile.hr_max is None or profile.hr_rest is None:
        return None
    reserve = profile.hr_max - profile.hr_rest
    if reserve <= 0:
        return None
    return (float(avg_hr) - profile.hr_rest) / reserve


def effort_vdots(activities, profile: AthleteProfile, today,
                 cfg: AnalysisConfig = DEFAULTS, hrr_floor=None) -> pd.DataFrame:
    floor = cfg.pred_effort_hrr_floor if hrr_floor is None else hrr_floor
    hr_available = profile.hr_max is not None and profile.hr_rest is not None
    cutoff = pd.Timestamp(today) - pd.Timedelta(days=cfg.pred_recency_window_days)
    rows = []
    for _, r in activities.iterrows():
        d, t, st = r.get("distance_m"), r.get("duration_s"), r.get("start_time_local")
        if d is None or t is None or pd.isna(d) or pd.isna(t):
            continue
        if float(d) < cfg.pred_min_effort_dist_m or float(t) <= 0:
            continue
        if st is None or pd.isna(st):
            continue
        ts = pd.Timestamp(st)
        if ts < cutoff:
            continue
        if hr_available:
            avg_hr = r.get("avg_hr")
            if avg_hr is None or pd.isna(avg_hr):
                continue
            frac = _hr_fraction(avg_hr, profile)
            if frac is None or frac < floor:
                continue
        rows.append({
            "start_time_local": ts,
            "vdot": zones.vdot_from_effort(float(d), float(t)),
            "distance_m": float(d),
            "duration_s": float(t),
        })
    return pd.DataFrame(rows, columns=_EFFORT_COLS)


def current_vdot(efforts: pd.DataFrame, today, profile: AthleteProfile,
                 cfg: AnalysisConfig = DEFAULTS) -> CurrentFitness:
    if efforts.empty:
        return CurrentFitness(None, 0.0, 0, "insufficient")
    hr_available = profile.hr_max is not None and profile.hr_rest is not None
    ages_days = (pd.Timestamp(today) - efforts["start_time_local"]).dt.total_seconds() / 86400.0
    ages = ages_days.to_numpy(dtype=float)
    v = efforts["vdot"].to_numpy(dtype=float)
    w = 0.5 ** (ages / cfg.pred_fitness_halflife_days)
    vdot = float(np.sum(w * v) / np.sum(w))

    n = len(efforts)
    slope = 0.0
    if n >= cfg.pred_min_trend_efforts and np.ptp(ages) > 0:
        weeks = -ages / 7.0  # more recent -> larger (closer to 0)
        slope = float(np.polyfit(weeks, v, 1)[0])

    confidence = "moderate" if (n >= cfg.pred_min_effort_efforts and hr_available) else "low"
    return CurrentFitness(vdot, slope, n, confidence)


def estimate_fitness(activities, profile: AthleteProfile, today,
                     cfg: AnalysisConfig = DEFAULTS):
    efforts = effort_vdots(activities, profile, today, cfg)
    widened = False
    if efforts.empty:
        efforts = effort_vdots(activities, profile, today, cfg,
                               hrr_floor=cfg.pred_effort_hrr_floor_relaxed)
        widened = True
    fitness = current_vdot(efforts, today, profile, cfg)
    if widened and fitness.vdot is not None:
        fitness = CurrentFitness(fitness.vdot, fitness.slope_per_week,
                                 fitness.n_efforts, "low")
    return fitness, efforts


def best_recent_effort(efforts: pd.DataFrame):
    """(dist_m, time_s) of the highest-VDOT qualifying effort, or None.

    Used as the Riegel cross-check reference.
    """
    if efforts.empty:
        return None
    row = efforts.loc[efforts["vdot"].idxmax()]
    return (float(row["distance_m"]), float(row["duration_s"]))
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_race_fitness.py -v`
Expected: PASS (6 tests).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/race_fitness.py tests/analysis/test_race_fitness.py
git commit -m "feat: add EWMA current-fitness estimate from qualifying efforts

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 4: Optimized per-km splits

**Files:**
- Create: `running_analysis/pacing.py`
- Test: `tests/analysis/test_pacing.py`

**Interfaces:**
- Consumes: `AnalysisConfig`.
- Produces: `optimized_splits(dist_m, total_time_s, cfg=DEFAULTS) -> pd.DataFrame`
  with columns `km` (1-indexed int), `segment_m`, `target_pace_s_per_km`,
  `cum_time_s`, and `df.attrs["rationale"]` (str). Final row is the partial km
  for 21.1/42.2 distances.

- [ ] **Step 1: Write the failing test**

Create `tests/analysis/test_pacing.py`:

```python
import pytest

from running_analysis import pacing

_HM = 21097.5
_MARATHON = 42195.0


def test_splits_sum_exactly_to_total():
    df = pacing.optimized_splits(10000.0, 2400.0)
    assert df["cum_time_s"].iloc[-1] == pytest.approx(2400.0, abs=1e-6)
    assert (df["segment_m"].sum()) == pytest.approx(10000.0, abs=1e-6)


def test_row_count_and_partial_final_km():
    df = pacing.optimized_splits(_HM, 5400.0)
    assert len(df) == 22           # 21 full km + partial
    assert df["segment_m"].iloc[-1] == pytest.approx(97.5, abs=1e-3)
    assert list(df["km"]) == list(range(1, 23))


def test_sub_hm_has_slight_negative_split():
    df = pacing.optimized_splits(10000.0, 2400.0)
    # a later km is faster (smaller pace) than an early km
    assert df["target_pace_s_per_km"].iloc[-1] < df["target_pace_s_per_km"].iloc[0]
    assert "negative split" in df.attrs["rationale"]


def test_marathon_has_late_fade():
    df = pacing.optimized_splits(_MARATHON, 12600.0)
    # final km slower (larger pace) than an early km
    assert df["target_pace_s_per_km"].iloc[-1] > df["target_pace_s_per_km"].iloc[0]
    assert "fade" in df.attrs["rationale"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_pacing.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'running_analysis.pacing'`.

- [ ] **Step 3: Write the implementation**

Create `running_analysis/pacing.py`:

```python
"""Optimized per-km race splits: even effort with a distance-aware bias.

<= HM: prescribe a slight negative split (final third a touch faster).
Marathon: even until three-quarters, then a small realistic late fade.
Segment paces are renormalized so cumulative time equals the target exactly.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import DEFAULTS, AnalysisConfig

_HM_M = 21097.5


def optimized_splits(dist_m: float, total_time_s: float,
                     cfg: AnalysisConfig = DEFAULTS) -> pd.DataFrame:
    even_pace = total_time_s / dist_m  # s per m

    n_full = int(dist_m // 1000)
    seg_lengths = [1000.0] * n_full
    rem = dist_m - n_full * 1000.0
    if rem > 1e-6:
        seg_lengths.append(rem)
    seg_lengths = np.array(seg_lengths, dtype=float)
    cum_dist = np.cumsum(seg_lengths)
    mid_frac = (cum_dist - seg_lengths / 2.0) / dist_m

    mult = np.ones(len(seg_lengths))
    if dist_m > _HM_M:
        mult[mid_frac >= 0.75] = 1.0 + cfg.split_marathon_fade_frac
        rationale = "Even effort with a realistic late-race fade (marathon)."
    else:
        mult[mid_frac >= (2.0 / 3.0)] = 1.0 - cfg.split_negative_frac
        rationale = "Even effort with a slight negative split (last third faster)."

    seg_time = seg_lengths * even_pace * mult
    seg_time *= total_time_s / seg_time.sum()  # renormalize to preserve total
    pace_per_km = seg_time / (seg_lengths / 1000.0)

    df = pd.DataFrame({
        "km": np.arange(1, len(seg_lengths) + 1),
        "segment_m": seg_lengths,
        "target_pace_s_per_km": pace_per_km,
        "cum_time_s": np.cumsum(seg_time),
    })
    df.attrs["rationale"] = rationale
    return df
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_pacing.py -v`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/pacing.py tests/analysis/test_pacing.py
git commit -m "feat: add distance-aware optimized split planner

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 5: Scenarios — projection & detraining

**Files:**
- Create: `running_analysis/scenarios.py`
- Test: `tests/analysis/test_scenarios.py`

**Interfaces:**
- Consumes: `race_models.ensemble_race_time`, `race_models.vdot_race_time`,
  `race_fitness.CurrentFitness`, `athlete.AthleteProfile`, `AnalysisConfig`.
- Produces:
  - `ProjectedRace` (frozen dataclass): `target_date: str`, `distance_m: float`,
    `weeks: float`, `mid: race_models.RacePrediction`, `low_time_s: float`,
    `high_time_s: float`, `assumptions: tuple[str, ...]`.
  - `DetrainEffect` (frozen dataclass): `break_days: int`, `distance_m: float`,
    `vdot_before: float`, `vdot_after: float`, `time_before_s: float`,
    `time_after_s: float`, `pace_delta_s_per_km: float`,
    `hr_rise_bpm: float | None`, `caveats: tuple[str, ...]`.
  - `project_to_date(fitness, today, target_date, dist_m, cfg=DEFAULTS, cs_fit=None, ref_effort=None) -> ProjectedRace`
  - `detrain(current_vdot, break_days, dist_m, profile, cfg=DEFAULTS, cs_fit=None, ref_effort=None) -> DetrainEffect`

- [ ] **Step 1: Write the failing test**

Create `tests/analysis/test_scenarios.py`:

```python
import pytest

from running_analysis import scenarios
from running_analysis.athlete import AthleteProfile
from running_analysis.race_fitness import CurrentFitness

_TODAY = "2026-07-18"


def _fitness(vdot=50.0, slope=0.2):
    return CurrentFitness(vdot=vdot, slope_per_week=slope, n_efforts=6, confidence="moderate")


def _profile(hr_max=190.0, hr_rest=50.0):
    return AthleteProfile(hr_max=hr_max, hr_rest=hr_rest, vdot=None, hr_zones={}, pace_zones={})


def test_projection_caps_improvement_rate():
    fast = _fitness(slope=5.0)  # absurd; must be capped
    proj = scenarios.project_to_date(fast, _TODAY, "2026-08-15", 10000.0)
    weeks = proj.weeks
    # projected vdot rise cannot exceed cap * weeks
    from running_analysis import zones
    projected_vdot = zones.vdot_from_effort(10000.0, proj.mid.central_time_s)
    assert projected_vdot <= 50.0 + 0.5 * weeks + 1e-6


def test_projection_band_widens_with_horizon():
    fit = _fitness(slope=0.0)
    near = scenarios.project_to_date(fit, _TODAY, "2026-08-01", 10000.0)
    far = scenarios.project_to_date(fit, _TODAY, "2026-12-01", 10000.0)
    near_spread = near.high_time_s - near.low_time_s
    far_spread = far.high_time_s - far.low_time_s
    assert far_spread > near_spread


def test_projection_preserves_negative_slope():
    declining = _fitness(slope=-0.3)
    proj = scenarios.project_to_date(declining, _TODAY, "2026-09-01", 10000.0)
    baseline = scenarios.project_to_date(_fitness(slope=0.0), _TODAY, "2026-09-01", 10000.0)
    # declining fitness -> slower central time than a flat projection
    assert proj.mid.central_time_s > baseline.mid.central_time_s


def test_detrain_zero_break_is_noop():
    prof = _profile()
    d = scenarios.detrain(50.0, 0, 10000.0, prof)
    assert d.vdot_after == pytest.approx(50.0)
    assert d.time_after_s == pytest.approx(d.time_before_s)
    assert d.hr_rise_bpm == pytest.approx(0.0)


def test_detrain_monotonic_and_bounded_by_floor():
    prof = _profile()
    short = scenarios.detrain(50.0, 10, 10000.0, prof)
    long = scenarios.detrain(50.0, 60, 10000.0, prof)
    assert long.vdot_after < short.vdot_after
    assert long.time_after_s > short.time_after_s
    assert long.vdot_after >= 50.0 * 0.70 - 1e-6  # floor
    assert long.hr_rise_bpm > short.hr_rise_bpm > 0


def test_detrain_hr_none_when_profile_missing_hr():
    prof = _profile(hr_max=None, hr_rest=None)
    d = scenarios.detrain(50.0, 30, 10000.0, prof)
    assert d.hr_rise_bpm is None
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_scenarios.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'running_analysis.scenarios'`.

- [ ] **Step 3: Write the implementation**

Create `running_analysis/scenarios.py`:

```python
"""What-if scenarios: future-date projection and detraining after a break."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import DEFAULTS, AnalysisConfig
from .athlete import AthleteProfile
from .race_fitness import CurrentFitness
from . import race_models


@dataclass(frozen=True)
class ProjectedRace:
    target_date: str
    distance_m: float
    weeks: float
    mid: race_models.RacePrediction
    low_time_s: float
    high_time_s: float
    assumptions: tuple[str, ...]


@dataclass(frozen=True)
class DetrainEffect:
    break_days: int
    distance_m: float
    vdot_before: float
    vdot_after: float
    time_before_s: float
    time_after_s: float
    pace_delta_s_per_km: float
    hr_rise_bpm: float | None
    caveats: tuple[str, ...]


def project_to_date(fitness: CurrentFitness, today, target_date, dist_m,
                    cfg: AnalysisConfig = DEFAULTS, cs_fit=None, ref_effort=None) -> ProjectedRace:
    days = (pd.Timestamp(target_date) - pd.Timestamp(today)).days
    weeks = max(0.0, days / 7.0)
    slope = min(fitness.slope_per_week, cfg.proj_max_vdot_gain_per_week)  # cap upside only
    vdot_mid = fitness.vdot + slope * weeks
    band = cfg.proj_vdot_uncertainty_base + cfg.proj_vdot_uncertainty_per_week * weeks

    mid = race_models.ensemble_race_time(vdot_mid, dist_m, cs_fit, ref_effort, cfg)
    # higher VDOT -> faster -> shorter time; lower VDOT -> longer time
    low_time = race_models.vdot_race_time(vdot_mid + band, dist_m)
    high_time = race_models.vdot_race_time(max(vdot_mid - band, 1.0), dist_m)
    assumptions = (
        "Assumes recent training load is sustained.",
        "Projection capped at physiological gain rate; band widens with horizon.",
    )
    return ProjectedRace(str(target_date), dist_m, weeks, mid, low_time, high_time, assumptions)


def detrain(current_vdot, break_days, dist_m, profile: AthleteProfile,
            cfg: AnalysisConfig = DEFAULTS, cs_fit=None, ref_effort=None) -> DetrainEffect:
    floor = current_vdot * cfg.detrain_floor_frac
    vdot_after = floor + (current_vdot - floor) * np.exp(-break_days / cfg.detrain_tau_days)

    before = race_models.ensemble_race_time(current_vdot, dist_m, cs_fit, ref_effort, cfg)
    after = race_models.ensemble_race_time(vdot_after, dist_m, cs_fit, ref_effort, cfg)
    pace_delta = (after.central_time_s - before.central_time_s) / (dist_m / 1000.0)

    hr_rise = None
    if profile.hr_max is not None and profile.hr_rest is not None:
        denom = 1.0 - cfg.detrain_floor_frac
        lost_frac = 1.0 - vdot_after / current_vdot
        hr_rise_frac = cfg.detrain_submax_hr_rise_frac * (lost_frac / denom) if denom > 0 else 0.0
        hr_rise = float(hr_rise_frac * (profile.hr_max - profile.hr_rest))

    caveats = (
        "Detraining estimate; individual response varies (Mujika & Padilla 2000; Coyle 1984).",
    )
    return DetrainEffect(
        break_days=int(break_days),
        distance_m=dist_m,
        vdot_before=float(current_vdot),
        vdot_after=float(vdot_after),
        time_before_s=before.central_time_s,
        time_after_s=after.central_time_s,
        pace_delta_s_per_km=float(pace_delta),
        hr_rise_bpm=hr_rise,
        caveats=caveats,
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_scenarios.py -v`
Expected: PASS (6 tests).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/scenarios.py tests/analysis/test_scenarios.py
git commit -m "feat: add future-date projection and detraining scenarios

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 6: Prediction report assembly

**Files:**
- Create: `running_analysis/predict_reports.py`
- Test: `tests/analysis/test_predict_reports.py`

**Interfaces:**
- Consumes: `race_models.RacePrediction`, `scenarios.ProjectedRace`,
  `scenarios.DetrainEffect`, pandas split frames (`df.attrs["rationale"]`).
- Produces:
  - `write_prediction_report(results: dict, out_dir) -> Path` — writes
    `predictions.md` + CSVs (`race_predictions.csv`, `splits_<label>.csv`).
    `results` keys (all optional): `current_races: list[RacePrediction]`,
    `splits: dict[str, pd.DataFrame]`, `projection: ProjectedRace`,
    `detrain: DetrainEffect`, `note: str`.
  - `render_current_race_table(predictions: list[RacePrediction]) -> list[str]`
  - `label_for(dist_m: float) -> str`

- [ ] **Step 1: Write the failing test**

Create `tests/analysis/test_predict_reports.py`:

```python
from running_analysis import predict_reports, pacing
from running_analysis.race_models import RacePrediction


def _pred(dist, t, conf="moderate", caveats=()):
    return RacePrediction(dist, t, t * 0.98, t * 1.02, t / (dist / 1000.0),
                          {"vdot": t}, conf, caveats)


def test_label_for_standard_distances():
    assert predict_reports.label_for(5000.0) == "5K"
    assert predict_reports.label_for(42195.0) == "Marathon"
    assert predict_reports.label_for(3000.0) == "3.0K"


def test_render_current_race_table_has_rows():
    lines = predict_reports.render_current_race_table([_pred(5000.0, 1200.0)])
    text = "\n".join(lines)
    assert "5K" in text
    assert "Distance" in text  # header


def test_write_report_writes_md_and_csvs(tmp_path):
    results = {
        "current_races": [_pred(5000.0, 1200.0), _pred(42195.0, 12600.0,
                          caveats=("Marathon extrapolates ...",))],
        "splits": {"5K": pacing.optimized_splits(5000.0, 1200.0)},
    }
    path = predict_reports.write_prediction_report(results, tmp_path)
    assert path.name == "predictions.md"
    text = path.read_text()
    assert "## Current race predictions" in text
    assert "## Optimized splits — 5K" in text
    assert "## Caveats" in text and "Marathon" in text
    assert (tmp_path / "race_predictions.csv").exists()
    assert (tmp_path / "splits_5K.csv").exists()


def test_write_report_renders_projection_and_detrain(tmp_path):
    from running_analysis import scenarios
    from running_analysis.athlete import AthleteProfile
    from running_analysis.race_fitness import CurrentFitness
    fit = CurrentFitness(50.0, 0.1, 6, "moderate")
    prof = AthleteProfile(190.0, 50.0, None, {}, {})
    results = {
        "projection": scenarios.project_to_date(fit, "2026-07-18", "2026-09-01", 21097.5),
        "detrain": scenarios.detrain(50.0, 21, 10000.0, prof),
    }
    path = predict_reports.write_prediction_report(results, tmp_path)
    text = path.read_text()
    assert "## Projection" in text
    assert "## Effect of a 21-day break" in text
    assert "HR rise" in text


def test_write_report_handles_insufficient_note(tmp_path):
    path = predict_reports.write_prediction_report({"note": "insufficient data"}, tmp_path)
    text = path.read_text()
    assert "insufficient data" in text
```

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_predict_reports.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'running_analysis.predict_reports'`.

- [ ] **Step 3: Write the implementation**

Create `running_analysis/predict_reports.py`:

```python
"""Assemble the prediction markdown report + companion CSVs (mirrors reports.py)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

_DIST_LABELS = {5000.0: "5K", 10000.0: "10K", 21097.5: "HM", 42195.0: "Marathon"}


def label_for(dist_m: float) -> str:
    return _DIST_LABELS.get(round(dist_m, 1), f"{dist_m / 1000:.1f}K")


def _fmt_time(seconds) -> str:
    seconds = int(round(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def render_current_race_table(predictions) -> list[str]:
    lines = [
        "| Distance | Predicted | Range | Pace (/km) | Confidence |",
        "|---|---|---|---|---|",
    ]
    for p in predictions:
        lines.append(
            f"| {label_for(p.distance_m)} | {_fmt_time(p.central_time_s)} | "
            f"{_fmt_time(p.low_s)}–{_fmt_time(p.high_s)} | "
            f"{_fmt_time(p.pace_s_per_km)} | {p.confidence} |"
        )
    return lines


def write_prediction_report(results: dict, out_dir) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    lines: list[str] = ["# Race Predictions", ""]
    caveats: set[str] = set()

    note = results.get("note")
    if note:
        lines.append(f"_{note}_")
        lines.append("")

    current = results.get("current_races")
    if current:
        lines.append("## Current race predictions")
        lines += render_current_race_table(current)
        lines.append("")
        pd.DataFrame([
            {"distance_m": p.distance_m, "central_time_s": p.central_time_s,
             "low_s": p.low_s, "high_s": p.high_s,
             "pace_s_per_km": p.pace_s_per_km, "confidence": p.confidence}
            for p in current
        ]).to_csv(out_dir / "race_predictions.csv", index=False)
        for p in current:
            caveats.update(p.caveats)

    for label, splits in (results.get("splits") or {}).items():
        lines.append(f"## Optimized splits — {label}")
        rationale = splits.attrs.get("rationale", "")
        if rationale:
            lines.append(f"_{rationale}_")
        lines.append("")
        lines.append(splits.to_string(index=False))
        lines.append("")
        splits.to_csv(out_dir / f"splits_{label}.csv", index=False)

    proj = results.get("projection")
    if proj is not None:
        lines.append(f"## Projection — {label_for(proj.distance_m)} on {proj.target_date}")
        lines.append(
            f"- Predicted: {_fmt_time(proj.mid.central_time_s)} "
            f"({_fmt_time(proj.low_time_s)}–{_fmt_time(proj.high_time_s)})"
        )
        lines.append(f"- Horizon: {proj.weeks:.1f} weeks")
        lines.append("")
        caveats.update(proj.assumptions)

    det = results.get("detrain")
    if det is not None:
        lines.append(f"## Effect of a {det.break_days}-day break — {label_for(det.distance_m)}")
        lines.append(f"- Before: {_fmt_time(det.time_before_s)}")
        lines.append(
            f"- After: {_fmt_time(det.time_after_s)} "
            f"(+{_fmt_time(det.time_after_s - det.time_before_s)})"
        )
        lines.append(f"- Pace change: +{det.pace_delta_s_per_km:.1f} s/km")
        if det.hr_rise_bpm is not None:
            lines.append(f"- Est. submaximal HR rise at a given pace: +{det.hr_rise_bpm:.0f} bpm")
        lines.append("")
        caveats.update(det.caveats)

    if caveats:
        lines.append("## Caveats")
        for c in sorted(caveats):
            lines.append(f"- {c}")
        lines.append("")

    path = out_dir / "predictions.md"
    path.write_text("\n".join(lines))
    return path
```

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_predict_reports.py -v`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/predict_reports.py tests/analysis/test_predict_reports.py
git commit -m "feat: add prediction report assembly

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 7: CLI orchestration + `predict` subcommand + analyze embed

**Files:**
- Modify: `running_analysis/cli.py`
- Modify: `running_analysis/reports.py` (embed current race table)
- Test: `tests/analysis/test_cli.py` (add tests), `tests/analysis/test_reports.py` (add one test)

**Interfaces:**
- Consumes: `race_fitness.estimate_fitness/best_recent_effort`,
  `race_models.ensemble_race_time`, `pacing.optimized_splits`,
  `scenarios.project_to_date/detrain`, `predict_reports.*`,
  `trends.fit_critical_speed`.
- Produces (in `cli.py`):
  - `STANDARD_DISTANCES = [5000.0, 10000.0, 21097.5, 42195.0]`
  - `_predict_context(activities, profile, today, cfg) -> tuple[CurrentFitness, ref, cs_fit]`
  - `current_race_table(fitness, ref, cs_fit, cfg=DEFAULTS, distances=STANDARD_DISTANCES) -> list[RacePrediction]`
  - `run_prediction(data_dir, out_dir, today, distance_m=None, target_date=None, break_days=None, logger=print, cfg=DEFAULTS) -> dict`
    returning `{"predictions": int, "report": str, "errors": int}`.
- Produces (in `reports.py`): renders a `## Current Race Predictions` section
  when `results["current_races"]` is a non-empty list.

- [ ] **Step 1: Write the failing tests**

Add to `tests/analysis/test_cli.py`:

```python
def _make_pred_data(data_dir: Path):
    """Qualifying hard efforts (>=1500 m, >=0.85 HRR) across a few dates."""
    (data_dir / "activity_streams").mkdir(parents=True)
    pd.DataFrame(
        {
            "activity_id": ["1", "2", "3", "4"],
            "start_time_local": [
                "2026-06-20 07:00:00", "2026-06-30 07:00:00",
                "2026-07-08 07:00:00", "2026-07-15 07:00:00",
            ],
            "activity_type": ["running"] * 4,
            "distance_m": [5000.0, 5000.0, 8000.0, 5000.0],
            "duration_s": [1350.0, 1330.0, 2200.0, 1310.0],
            "avg_speed_mps": [3.70, 3.76, 3.64, 3.82],
            "avg_hr": [178.0, 179.0, 180.0, 181.0],
            "max_hr": [190.0, 190.0, 191.0, 192.0],
            "temperature_c": [12.0, 13.0, 14.0, 12.0],
        }
    ).to_csv(data_dir / "activities.csv", index=False)
    pd.DataFrame(
        {"date": ["2026-06-20", "2026-07-15"], "resting_hr": [45.0, 45.0],
         "max_hr": [190.0, 192.0]}
    ).to_csv(data_dir / "wellness_daily.csv", index=False)


def test_run_prediction_current_table(tmp_path):
    data_dir = tmp_path / "data"
    out_dir = tmp_path / "out"
    _make_pred_data(data_dir)
    summary = cli.run_prediction(data_dir, out_dir, today="2026-07-18",
                                 logger=lambda *a: None)
    assert summary["predictions"] == 4  # 4 standard distances
    assert summary["errors"] == 0
    text = Path(summary["report"]).read_text()
    assert "## Current race predictions" in text
    assert "5K" in text and "Marathon" in text
    assert (out_dir / "race_predictions.csv").exists()


def test_run_prediction_projection_and_break(tmp_path):
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    proj = cli.run_prediction(data_dir, tmp_path / "p", today="2026-07-18",
                              distance_m=21097.5, target_date="2026-10-01",
                              logger=lambda *a: None)
    assert "## Projection" in Path(proj["report"]).read_text()
    brk = cli.run_prediction(data_dir, tmp_path / "b", today="2026-07-18",
                             distance_m=10000.0, break_days=14,
                             logger=lambda *a: None)
    assert "## Effect of a 14-day break" in Path(brk["report"]).read_text()


def test_run_prediction_insufficient_data_degrades(tmp_path):
    data_dir = tmp_path / "data"
    (data_dir / "activity_streams").mkdir(parents=True)
    # only easy short jogs -> no qualifying efforts
    pd.DataFrame(
        {"activity_id": ["1"], "start_time_local": ["2026-07-10 07:00:00"],
         "activity_type": ["running"], "distance_m": [800.0], "duration_s": [360.0],
         "avg_speed_mps": [2.2], "avg_hr": [110.0], "max_hr": [150.0],
         "temperature_c": [20.0]}
    ).to_csv(data_dir / "activities.csv", index=False)
    pd.DataFrame({"date": ["2026-07-10"], "resting_hr": [50.0], "max_hr": [150.0]}
                 ).to_csv(data_dir / "wellness_daily.csv", index=False)
    summary = cli.run_prediction(data_dir, tmp_path / "o", today="2026-07-18",
                                 logger=lambda *a: None)
    assert summary["predictions"] == 0
    assert summary["errors"] == 0
    assert "insufficient" in Path(summary["report"]).read_text().lower()
```

Add to `tests/analysis/test_reports.py`:

```python
def test_write_report_renders_current_race_predictions(tmp_path):
    from running_analysis.race_models import RacePrediction
    results = {
        "factors": None,
        "progression": {},
        "runner_type": "unknown",
        "caveats": [],
        "chart_paths": [],
        "current_races": [
            RacePrediction(5000.0, 1200.0, 1180.0, 1220.0, 240.0,
                           {"vdot": 1200.0}, "moderate", ()),
        ],
    }
    path = reports.write_report(results, tmp_path)
    text = path.read_text()
    assert "## Current Race Predictions" in text
    assert "5K" in text
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/analysis/test_cli.py -k prediction tests/analysis/test_reports.py::test_write_report_renders_current_race_predictions -v`
Expected: FAIL (`AttributeError: module 'running_analysis.cli' has no attribute 'run_prediction'`; report test missing section).

- [ ] **Step 3a: Add prediction orchestration to `cli.py`**

Update the import line at the top of `running_analysis/cli.py` to add the new
modules:

```python
from . import (
    loaders, athlete, performance, load, trends, factors, progression,
    reports, charts, race_fitness, race_models, pacing, scenarios, predict_reports,
)
```

Add near the top of the module (after imports):

```python
STANDARD_DISTANCES = [5000.0, 10000.0, 21097.5, 42195.0]


def _predict_context(activities, profile, today, cfg):
    """Shared setup: current fitness, best-effort reference, and CS fit."""
    fitness, efforts = race_fitness.estimate_fitness(activities, profile, today, cfg)
    ref = race_fitness.best_recent_effort(efforts)
    cs_fit = None
    if not efforts.empty:
        try:
            eff_list = [(float(r.distance_m), float(r.duration_s))
                        for r in efforts.itertuples()]
            cs_fit = trends.fit_critical_speed(eff_list, cfg)
        except Exception:  # noqa: BLE001
            cs_fit = None
    return fitness, ref, cs_fit


def current_race_table(fitness, ref, cs_fit, cfg=DEFAULTS, distances=None):
    if fitness.vdot is None:
        return []
    dists = distances if distances is not None else STANDARD_DISTANCES
    return [race_models.ensemble_race_time(fitness.vdot, d, cs_fit, ref, cfg)
            for d in dists]
```

- [ ] **Step 3b: Embed the current race table in `run_analysis`**

In `run_analysis`, after `profile = athlete.derive_profile(...)` and before the
`results = {...}` assembly, add:

```python
    current_races = []
    try:
        fitness, ref, cs_fit = _predict_context(activities, profile, today, cfg)
        current_races = current_race_table(fitness, ref, cs_fit, cfg)
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR current-race prediction: {exc}")
        errors += 1
```

Then add `"current_races": current_races,` as a key in the `results` dict.

- [ ] **Step 3c: Add `run_prediction`**

Add to `running_analysis/cli.py`:

```python
def run_prediction(data_dir, out_dir, today, distance_m=None, target_date=None,
                   break_days=None, logger=print, cfg: AnalysisConfig = DEFAULTS) -> dict:
    data_dir = Path(data_dir)
    out_dir = Path(out_dir)
    errors = 0

    activities = loaders.load_activities(data_dir)
    wellness = loaders.load_wellness(data_dir)
    profile = athlete.derive_profile(activities, wellness, cfg)
    fitness, ref, cs_fit = _predict_context(activities, profile, today, cfg)

    results: dict = {}
    if fitness.vdot is None:
        logger("Not enough qualifying efforts to predict.")
        results["note"] = "insufficient data: no qualifying efforts to estimate current fitness"
        report = predict_reports.write_prediction_report(results, out_dir)
        return {"predictions": 0, "report": str(report), "errors": errors}

    targets = [distance_m] if distance_m else list(STANDARD_DISTANCES)
    try:
        results["current_races"] = current_race_table(fitness, ref, cs_fit, cfg, targets)
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR current races: {exc}")
        errors += 1
        results["current_races"] = []

    splits = {}
    for p in results.get("current_races", []):
        try:
            splits[predict_reports.label_for(p.distance_m)] = pacing.optimized_splits(
                p.distance_m, p.central_time_s, cfg)
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR splits: {exc}")
            errors += 1
    results["splits"] = splits

    if distance_m and target_date:
        try:
            results["projection"] = scenarios.project_to_date(
                fitness, today, target_date, distance_m, cfg, cs_fit, ref)
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR projection: {exc}")
            errors += 1

    if distance_m and break_days:
        try:
            results["detrain"] = scenarios.detrain(
                fitness.vdot, break_days, distance_m, profile, cfg, cs_fit, ref)
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR detrain: {exc}")
            errors += 1

    report = predict_reports.write_prediction_report(results, out_dir)
    n = len(results.get("current_races", []))
    logger(f"predicted {n} distances, {errors} errors")
    return {"predictions": n, "report": str(report), "errors": errors}
```

- [ ] **Step 3d: Render the section in `reports.py`**

In `running_analysis/reports.py`, import at the top:

```python
from . import predict_reports
```

Then, immediately after the Athlete Profile block and before the
`factors = results.get("factors")` line, add:

```python
    current_races = results.get("current_races")
    if current_races:
        lines.append("## Current Race Predictions")
        lines += predict_reports.render_current_race_table(current_races)
        lines.append("")
```

- [ ] **Step 3e: Add the `predict` subparser to `main()`**

In `running_analysis/cli.py`, inside `main()`, after the existing `analyze`
subparser block and before `args = parser.parse_args(argv)`, add:

```python
    pp = sub.add_parser("predict", help="Predict race times / projections / break effects.")
    pp.add_argument("--data-dir", default="data")
    pp.add_argument("--out-dir", default="data/analysis")
    pp.add_argument("--distance", type=float, default=None,
                    help="Target distance in km (e.g. 5, 10, 21.1, 42.2).")
    pp.add_argument("--date", default=None, help="Target date (YYYY-MM-DD) for a projection.")
    pp.add_argument("--break-days", type=int, default=None,
                    help="Days off running, for a detraining estimate.")
```

Then replace the body after `args = parser.parse_args(argv)` with a command
dispatch:

```python
    from datetime import date

    if args.command == "analyze":
        summary = run_analysis(args.data_dir, args.out_dir, today=date.today().isoformat())
        print(f"Report written to {summary['report']}")
        return 0

    if args.command == "predict":
        if (args.date or args.break_days) and args.distance is None:
            parser.error("--date and --break-days require --distance")
        dist_m = args.distance * 1000.0 if args.distance is not None else None
        summary = run_prediction(
            args.data_dir, args.out_dir, today=date.today().isoformat(),
            distance_m=dist_m, target_date=args.date, break_days=args.break_days)
        print(f"Predictions written to {summary['report']}")
        return 0

    return 0
```

- [ ] **Step 4: Run the tests to verify they pass**

Run: `.venv/bin/python -m pytest tests/analysis/test_cli.py tests/analysis/test_reports.py -v`
Expected: PASS (existing + new tests).

- [ ] **Step 5: Run the full suite warning-clean**

Run: `.venv/bin/python -m pytest -q -W error::FutureWarning`
Expected: PASS (all export + analysis tests, no warnings).

- [ ] **Step 6: Smoke-test the CLI wiring (argparse only, no real data needed)**

Run: `.venv/bin/python -m running_analysis predict --help`
Expected: usage text listing `--distance`, `--date`, `--break-days`.

- [ ] **Step 7: Commit**

```bash
git add running_analysis/cli.py running_analysis/reports.py \
        tests/analysis/test_cli.py tests/analysis/test_reports.py
git commit -m "feat: wire predict subcommand and embed race table in analyze report

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

### Task 8: Docs — CLAUDE.md module map + README

**Files:**
- Modify: `CLAUDE.md` (module map table, status section)
- Modify: `README.md` (predict usage + outputs)

**Interfaces:**
- Consumes: nothing. Documentation only.
- Produces: nothing consumed by code.

- [ ] **Step 1: Update `CLAUDE.md`**

In the `running_analysis/` module-map table, add rows (keep existing style):

```markdown
| `race_fitness.py` | Current-fitness estimate: EWMA of recent *qualifying* effort VDOTs (hard + long + recent) + trend slope. Feeds prediction. |
| `race_models.py` | Race-time models: VDOT (primary), Critical-Speed, Riegel + ensemble → central time & range (`RacePrediction`). |
| `pacing.py` | Optimized per-km splits (even + slight-negative ≤HM; small marathon fade). Total preserved exactly. |
| `scenarios.py` | Future-date projection (capped trend + widening band) and break/detraining effect (pace + submaximal HR rise). |
| `predict_reports.py` | Prediction markdown report + companion CSVs (mirrors `reports.py`). |
```

In the `cli.py` row, append: "; `run_prediction(...)` + `predict` subcommand."

Under "Status / known follow-ups", replace the last bullet about the CLI
selector flags with:

```markdown
- Prediction subsystem (`predict` subcommand) is built and unit-tested; the
  race/scenario predictions reuse the foundation's VDOT + critical-speed math
  unchanged. Not yet validated against a real Garmin export.
- Training-plan generation remains a future cycle; it will consume
  `race_fitness`, `race_models`, and `scenarios`.
```

- [ ] **Step 2: Update `README.md`**

Add a usage block near the existing analysis usage:

```markdown
### Predictions

```bash
.venv/bin/python -m running_analysis predict                         # current race table (5K/10K/HM/marathon) + splits
.venv/bin/python -m running_analysis predict --distance 21.1         # one distance + optimized splits
.venv/bin/python -m running_analysis predict --distance 21.1 --date 2026-10-01   # projection if training continues
.venv/bin/python -m running_analysis predict --distance 10 --break-days 14       # effect of a 14-day break
```

Writes `data/analysis/predictions.md` plus `race_predictions.csv` and
`splits_<label>.csv`. Every prediction carries a range and a confidence label;
marathon, projection, and detraining estimates always render caveats.
```

- [ ] **Step 3: Verify docs match code**

Run: `.venv/bin/python -m running_analysis predict --help`
Expected: flags match what the README documents.

- [ ] **Step 4: Commit**

```bash
git add CLAUDE.md README.md
git commit -m "docs: document prediction subsystem and predict subcommand

Co-Authored-By: Claude Opus 4.8 (1M context) <noreply@anthropic.com>"
```

---

## Self-Review

**Spec coverage:**
- Current race time at 5K/10K/HM/marathon → Task 2 (models) + Task 7 (`STANDARD_DISTANCES`, `run_prediction`). ✓
- Optimized per-km splits → Task 4. ✓
- Ensemble (VDOT primary + CS + Riegel) → Task 2. ✓
- EWMA current fitness from qualifying efforts → Task 3. ✓
- Future-date projection (capped trend + widening band) → Task 5 `project_to_date`. ✓
- Break/detraining effect on pace + HR → Task 5 `detrain`. ✓
- `predict` subcommand + stdout + `predictions.md`/CSVs → Task 7. ✓
- Current race table folded into `analyze` report → Task 7 (steps 3b, 3d) + Task 6. ✓
- Config constants → Task 1. ✓
- Honest uncertainty / caveats → RacePrediction/ProjectedRace/DetrainEffect + report caveats (Tasks 2, 5, 6). ✓
- Graceful degradation on thin data → Task 3 (`insufficient`), Task 7 (insufficient-data path + per-scenario try/except). ✓
- Docs → Task 8. ✓

**Placeholder scan:** No TBD/TODO; every code step shows complete code; every test step shows complete assertions. ✓

**Type consistency:**
- `RacePrediction` fields (`distance_m`, `central_time_s`, `low_s`, `high_s`, `pace_s_per_km`, `per_model`, `confidence`, `caveats`) used identically in Tasks 2, 5, 6, 7. ✓
- `CurrentFitness(vdot, slope_per_week, n_efforts, confidence)` used identically in Tasks 3, 5, 7 (and constructed positionally in tests). ✓
- `estimate_fitness` returns `(CurrentFitness, DataFrame)`; `_predict_context` consumes both. ✓
- `ensemble_race_time(vdot, dist_m, cs_fit=None, ref_effort=None, cfg=DEFAULTS)` signature consistent across Tasks 2, 5, 7. ✓
- `optimized_splits(dist_m, total_time_s, cfg=DEFAULTS)` + `df.attrs["rationale"]` consistent across Tasks 4, 6, 7. ✓
- `label_for` / `render_current_race_table` / `write_prediction_report` names consistent across Tasks 6, 7. ✓
- `AthleteProfile(hr_max, hr_rest, vdot, hr_zones, pace_zones)` matches `athlete.py` and is constructed positionally in tests. ✓
