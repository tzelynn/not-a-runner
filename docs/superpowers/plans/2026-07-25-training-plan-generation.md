# Training Plan Generation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the training-plan generation subsystem — goals and constraints read from an editable `plan_spec.json`, turned into a periodized plan with per-day session options, readiness modulation, and checkpoint time trials.

**Architecture:** Ten new pure modules under `running_analysis/` plus a `plan` subcommand. Data flows `plan_spec` → `goals` → `feasibility` → `periodization` → `week_builder` → (`day_options`, `checkpoints`) → `plan_reports`. Every module is a pure function library; `cli.main()` is the only code touching the real world. Nothing is stored except the user-edited spec file — each `plan` run re-derives the whole plan from that spec plus the current CSVs.

**Tech Stack:** Python 3.12 in a local venv, pandas, numpy, scipy, scikit-learn, matplotlib (Agg), pytest.

**Design spec:** `docs/superpowers/specs/2026-07-25-training-plan-generation-design.md`. Read it before starting; it carries the scientific citations for every constant.

## Global Constraints

- **Always invoke Python through the venv:** `.venv/bin/python -m pytest -q`. Never bare `python`/`pytest` (PEP 668 — there is no global install).
- **Test suite must stay warning-clean:** the suite is run as `.venv/bin/python -m pytest -W error::FutureWarning`. A pandas FutureWarning is a test failure.
- **No new dependencies.** Only `numpy`, `scipy`, `scikit-learn`, `matplotlib`, `pandas` are permitted. Hand-write math rather than adding a library.
- **All tunable numbers live in `running_analysis/config.py`** as fields on the frozen `AnalysisConfig` dataclass, overridable via `dataclasses.replace`. Never inline a magic number in a module.
- **All new dataclasses are `@dataclass(frozen=True)`**, matching every existing one in the layer.
- **Every module starts with `from __future__ import annotations`** and a one-line docstring, matching existing modules.
- **`loaders.py` remains the only module that reads `data/*.csv`.** New modules take DataFrames as arguments; they never open files.
- **Units:** distance metres, duration seconds, pace sec/km, velocity m/min internally (the `zones.py` convention). Never mix.
- **Broad `except Exception  # noqa: BLE001` in `cli.py` is intentional** per-stage resilience. Do not narrow it.
- **Conventional commits:** `feat:`, `fix:`, `docs:`, `test:`, `chore:`. Commit at the end of every task.
- **Never use `profile.vdot` for prescribing paces.** It is a `max()` over all history (`athlete.py:52`) — an all-time best. Use the current-fitness VDOT from `race_fitness.estimate_fitness`. `profile.vdot` is only a labelled fallback.

## File Structure

| File | Responsibility |
|------|----------------|
| `running_analysis/config.py` (modify) | All new `goal_*` / `plan_*` / `ready_*` constants; `STANDARD_DISTANCES` moves here |
| `running_analysis/scenarios.py` (modify) | Extract `project_vdot` so feasibility can reuse the projection band |
| `running_analysis/plan_spec.py` (create) | Goal/constraint model, JSON load + validation, `--init` template |
| `running_analysis/goals.py` (create) | Goal → required fitness + emphasis profile; blending; conflict detection |
| `running_analysis/feasibility.py` (create) | Verdict ladder + earliest realistic date |
| `running_analysis/periodization.py` (create) | Recent volume, phase sequence, weekly volume ramp |
| `running_analysis/sessions.py` (create) | Session catalogue with paces, HR ranges, estimated TRIMP |
| `running_analysis/week_builder.py` (create) | Place a week's sessions onto available days within time budgets |
| `running_analysis/readiness.py` (create) | Composite readiness score, personalized by attribution when available |
| `running_analysis/day_options.py` (create) | 2–3 variants per day, exactly one recommended |
| `running_analysis/checkpoints.py` (create) | Checkpoint time trials with predicted time/pace/HR |
| `running_analysis/formatting.py` (create) | `fmt_time` / `fmt_pace`, shared by both report modules |
| `running_analysis/plan_reports.py` (create) | `plan.md` + four companion CSVs |
| `running_analysis/cli.py` (modify) | `run_plan(...)` orchestration, `plan` subparser, `--init` |
| `tests/analysis/test_*.py` | One test module per new module, mirroring the existing layout |

Tasks are ordered so each depends only on earlier ones. Tasks 1–2 are foundation, 3–7 are pure leaf modules that can be built in any order after 1, 8–12 compose them, 13 wires the CLI, 14 documents.

---

### Task 1: Config constants and `STANDARD_DISTANCES` move

Every later task reads constants from here, so this lands first. `STANDARD_DISTANCES` moves out of `cli.py` because `checkpoints.py` (Task 11) needs it and importing `cli` from a module `cli` imports would be a circular import.

**Files:**
- Modify: `running_analysis/config.py`
- Modify: `running_analysis/cli.py:16` (delete the constant), `cli.py:28,52,219` (use the imported name)
- Test: `tests/analysis/test_config.py`

**Interfaces:**
- Consumes: nothing.
- Produces: `config.STANDARD_DISTANCES: tuple[float, ...]`; `AnalysisConfig` fields listed below, all reachable as `cfg.<name>`; `config.SESSION_CATEGORIES: tuple[str, ...]`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/analysis/test_config.py`:

```python
from dataclasses import replace
from types import MappingProxyType

from running_analysis.config import DEFAULTS, SESSION_CATEGORIES, STANDARD_DISTANCES


def test_standard_distances_available_from_config():
    assert STANDARD_DISTANCES == (5000.0, 10000.0, 21097.5, 42195.0)


def test_readiness_weights_sum_to_one():
    assert sum(DEFAULTS.ready_weights.values()) == pytest.approx(1.0)


def test_every_emphasis_profile_sums_to_one_over_session_categories():
    for name, profile in DEFAULTS.plan_emphasis_profiles.items():
        assert set(profile) == set(SESSION_CATEGORIES), name
        assert sum(profile.values()) == pytest.approx(1.0), name


def test_mapping_valued_config_field_is_overridable():
    custom = replace(DEFAULTS, ready_weights=MappingProxyType({"sleep": 1.0}))
    assert dict(custom.ready_weights) == {"sleep": 1.0}
    assert sum(DEFAULTS.ready_weights.values()) == pytest.approx(1.0)  # original untouched


def test_volume_ramp_is_conservative():
    # the 10% rule, applied at its conservative end
    assert 0.0 < DEFAULTS.plan_max_volume_ramp_pct <= 0.10
    assert DEFAULTS.plan_easy_volume_frac >= 0.75  # Seiler polarized distribution
```

Ensure `import pytest` is present at the top of the file.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/analysis/test_config.py -q`
Expected: FAIL with `ImportError: cannot import name 'SESSION_CATEGORIES'`.

- [ ] **Step 3: Add the constants to `config.py`**

At the top of `running_analysis/config.py`, extend the imports:

```python
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping
```

Immediately after the imports and before `@dataclass(frozen=True)`, add:

```python
# Standard race distances (metres). Lives here rather than in cli.py so
# checkpoints.py can use it without importing cli (which imports checkpoints).
STANDARD_DISTANCES: tuple[float, ...] = (5000.0, 10000.0, 21097.5, 42195.0)

# The session categories an emphasis profile distributes weight over.
SESSION_CATEGORIES: tuple[str, ...] = (
    "easy", "long", "threshold", "intervals", "reps", "marathon_pace",
)


def _profile(easy, long, threshold, intervals, reps, marathon_pace):
    """An emphasis profile over SESSION_CATEGORIES; each must sum to 1.0."""
    return MappingProxyType({
        "easy": easy, "long": long, "threshold": threshold,
        "intervals": intervals, "reps": reps, "marathon_pace": marathon_pace,
    })


# Emphasis per goal kind. Encodes Daniels' phase emphases and Seiler's
# easy-dominant distribution; speed_target splits by target distance.
_EMPHASIS_PROFILES = MappingProxyType({
    "lower_hr":           _profile(0.50, 0.20, 0.22, 0.05, 0.00, 0.03),
    "higher_vo2max":      _profile(0.30, 0.15, 0.18, 0.32, 0.05, 0.00),
    "endurance_target":   _profile(0.48, 0.35, 0.14, 0.03, 0.00, 0.00),
    "speed_target_short": _profile(0.34, 0.12, 0.22, 0.22, 0.10, 0.00),
    "speed_target_mid":   _profile(0.36, 0.18, 0.26, 0.14, 0.02, 0.04),
    "speed_target_long":  _profile(0.38, 0.24, 0.20, 0.05, 0.00, 0.13),
})

_READY_WEIGHTS = MappingProxyType({
    # wellness components (personalizable from factor attribution)
    "hrv": 0.25, "sleep": 0.20, "resting_hr": 0.20,
    "body_battery": 0.10, "stress": 0.05,
    # training-state components (never personalized)
    "acwr": 0.15, "days_since_hard": 0.05,
})

_HRV_STATUS_SCORES = MappingProxyType(
    {"balanced": 1.0, "unbalanced": 0.35, "low": 0.20})
```

Then inside `AnalysisConfig`, insert the following block immediately after the
`detrain_submax_hr_rise_frac` line and before the `# Athlete profile.` comment:

```python
    # --- Training plan: goals ---
    goal_vo2max_default_gain: float = 2.0    # VDOT points when unspecified
    goal_vo2_rest: float = 3.5               # ml/kg/min, VO2R reference (Swain 1997)
    goal_vdot_search_lo: float = 20.0
    goal_vdot_search_hi: float = 85.0
    plan_session_categories: tuple[str, ...] = SESSION_CATEGORIES
    plan_emphasis_profiles: Mapping[str, Mapping[str, float]] = _EMPHASIS_PROFILES
    plan_primary_goal_weight: float = 0.6
    plan_goal_conflict_threshold: float = 0.25  # total-variation distance

    # --- Periodization (Daniels 2014; Pfitzinger 2009; Seiler 2010) ---
    plan_volume_lookback_weeks: int = 4
    plan_max_volume_ramp_pct: float = 0.08   # conservative end of the 10% rule
    plan_down_week_every: int = 4
    plan_down_week_frac: float = 0.75
    plan_taper_weeks: int = 2
    plan_taper_fracs: tuple[float, ...] = (0.75, 0.55)
    plan_phase_min_weeks: int = 2
    plan_phase_split: tuple[float, float, float] = (0.40, 0.35, 0.25)
    plan_min_weeks: int = 4
    plan_default_weeks: int = 12
    plan_peak_volume_cap_mult: float = 1.6   # peak <= this x current weekly volume
    plan_min_weekly_m: float = 10000.0       # floor to ramp from off a zero base
    plan_max_quality_per_week: int = 3       # Daniels: 2-3 quality sessions/wk
    plan_quality_hard_gap_days: int = 2      # >=48 h between hard sessions
    plan_long_run_max_frac: float = 0.30     # long run <= 30% of weekly volume
    plan_easy_volume_frac: float = 0.80      # Seiler 80/20
    plan_volume_tolerance_frac: float = 0.05
    plan_detail_horizon_days: int = 14
    plan_feasibility_comfortable_frac: float = 0.75
    plan_feasibility_ambitious_frac: float = 1.25

    # --- Checkpoints ---
    plan_checkpoint_every_weeks: int = 3
    plan_checkpoint_distances_m: tuple[float, ...] = (3000.0,) + STANDARD_DISTANCES
    plan_min_checkpoint_m: float = 3000.0

    # --- Scheduling ---
    plan_blackout_detrain_days: int = 7
    plan_default_session_min: float = 60.0
    plan_min_session_min: float = 20.0

    # --- Session structures ---
    plan_warmup_frac: float = 0.20           # of session distance, each end
    plan_min_work_m: float = 800.0
    plan_threshold_rep_min: float = 8.0
    plan_threshold_recovery_s: float = 60.0
    plan_interval_rep_min: float = 4.0       # Billat / Daniels I: 3-5 min
    plan_interval_recovery_ratio: float = 1.0
    plan_rep_seconds: float = 60.0
    plan_rep_recovery_ratio: float = 2.0
    plan_long_mp_frac: float = 0.25          # tail of long run at M pace
    plan_fallback_easy_pace_s_per_km: float = 360.0  # only when VDOT is unknown

    # --- Daily options ---
    plan_easier_volume_frac: float = 0.80
    plan_harder_volume_frac: float = 1.12

    # --- Readiness composite ---
    ready_baseline_days: float = 42.0
    ready_z_clip: float = 2.0
    ready_green_threshold: float = 0.65
    ready_red_threshold: float = 0.40
    ready_personalize_blend: float = 0.5     # 0 = defaults only, 1 = attribution only
    ready_hard_hrr_floor: float = 0.80       # HRR fraction defining a 'hard' run
    ready_days_since_hard_full: float = 3.0
    ready_acwr_decay_width: float = 0.5
    ready_weights: Mapping[str, float] = _READY_WEIGHTS
    ready_hrv_status_scores: Mapping[str, float] = _HRV_STATUS_SCORES
```

- [ ] **Step 4: Point `cli.py` at the moved constant**

In `running_analysis/cli.py`, delete line 16 (`STANDARD_DISTANCES = [...]`) and
change the config import on line 14 to:

```python
from .config import DEFAULTS, STANDARD_DISTANCES, AnalysisConfig
```

The three usages at lines 28, 52 and 219 need no edit — the name still resolves,
now from the import. Line 219's `list(STANDARD_DISTANCES)` already wraps it, so
the tuple works unchanged.

- [ ] **Step 5: Run the full suite**

Run: `.venv/bin/python -m pytest -q -W error::FutureWarning`
Expected: PASS, 131 passed (126 existing + 5 new).

- [ ] **Step 6: Commit**

```bash
git add running_analysis/config.py running_analysis/cli.py tests/analysis/test_config.py
git commit -m "feat: add training-plan config constants; move STANDARD_DISTANCES to config"
```

---

### Task 2: Extract `scenarios.project_vdot`

`feasibility.py` (Task 5) needs the projected VDOT band directly. `project_to_date` can't provide it: it requires a distance and only returns race times, which is useless for `higher_vo2max` and `lower_hr` goals that have no race distance. Extracting keeps the projection math in one place.

**Files:**
- Modify: `running_analysis/scenarios.py:39-55`
- Test: `tests/analysis/test_scenarios.py`

**Interfaces:**
- Consumes: `config` fields from Task 1 (none new).
- Produces: `scenarios.project_vdot(fitness: CurrentFitness, today, target_date, cfg=DEFAULTS) -> tuple[float, float, float]` returning `(mid, low, high)`; `scenarios.weeks_between(today, target_date) -> float`.

- [ ] **Step 1: Write the failing tests**

Append to `tests/analysis/test_scenarios.py`:

```python
def test_project_vdot_orders_band_and_widens_with_horizon():
    fit = _fitness(vdot=50.0, slope=0.0)
    near_mid, near_lo, near_hi = scenarios.project_vdot(fit, _TODAY, "2026-08-01")
    far_mid, far_lo, far_hi = scenarios.project_vdot(fit, _TODAY, "2026-12-01")
    assert near_lo <= near_mid <= near_hi
    assert (far_hi - far_lo) > (near_hi - near_lo)


def test_project_vdot_caps_upside_but_keeps_decline():
    absurd = scenarios.project_vdot(_fitness(vdot=50.0, slope=5.0), _TODAY, "2026-09-26")
    weeks = scenarios.weeks_between(_TODAY, "2026-09-26")
    assert absurd[0] == pytest.approx(50.0 + 0.5 * weeks)  # capped at 0.5/wk
    declining = scenarios.project_vdot(_fitness(vdot=50.0, slope=-0.3), _TODAY, "2026-09-26")
    assert declining[0] == pytest.approx(50.0 - 0.3 * weeks)  # decline preserved


def test_project_vdot_floors_low_bound_above_zero():
    _, low, _ = scenarios.project_vdot(_fitness(vdot=1.2, slope=0.0), _TODAY, "2027-07-18")
    assert low >= 1.0


def test_project_to_date_still_agrees_with_project_vdot():
    fit = _fitness(vdot=50.0, slope=0.2)
    proj = scenarios.project_to_date(fit, _TODAY, "2026-10-01", 10000.0)
    mid, low, high = scenarios.project_vdot(fit, _TODAY, "2026-10-01")
    from running_analysis import race_models
    assert proj.low_time_s == pytest.approx(race_models.vdot_race_time(high, 10000.0))
    assert proj.high_time_s == pytest.approx(race_models.vdot_race_time(low, 10000.0))
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/analysis/test_scenarios.py -q`
Expected: FAIL with `AttributeError: module 'running_analysis.scenarios' has no attribute 'project_vdot'`.

- [ ] **Step 3: Extract the function**

In `running_analysis/scenarios.py`, replace the body of `project_to_date`
(lines 39–55) with:

```python
def weeks_between(today, target_date) -> float:
    """Non-negative whole-day horizon in weeks."""
    days = (pd.Timestamp(target_date) - pd.Timestamp(today)).days
    return max(0.0, days / 7.0)


def project_vdot(fitness: CurrentFitness, today, target_date,
                 cfg: AnalysisConfig = DEFAULTS) -> tuple[float, float, float]:
    """Projected (mid, low, high) VDOT at target_date.

    Upside slope is capped at a physiological gain rate; a negative observed
    slope is kept as-is (honest). The band widens with the horizon.
    """
    weeks = weeks_between(today, target_date)
    slope = min(fitness.slope_per_week, cfg.proj_max_vdot_gain_per_week)
    mid = fitness.vdot + slope * weeks
    band = cfg.proj_vdot_uncertainty_base + cfg.proj_vdot_uncertainty_per_week * weeks
    return mid, max(mid - band, 1.0), mid + band


def project_to_date(fitness: CurrentFitness, today, target_date, dist_m,
                    cfg: AnalysisConfig = DEFAULTS, cs_fit=None, ref_effort=None) -> ProjectedRace:
    weeks = weeks_between(today, target_date)
    vdot_mid, vdot_low, vdot_high = project_vdot(fitness, today, target_date, cfg)

    mid = race_models.ensemble_race_time(vdot_mid, dist_m, cs_fit, ref_effort, cfg)
    # higher VDOT -> faster -> shorter time; lower VDOT -> longer time
    low_time = race_models.vdot_race_time(vdot_high, dist_m)
    high_time = race_models.vdot_race_time(vdot_low, dist_m)
    assumptions = (
        "Assumes recent training load is sustained.",
        "Projection capped at physiological gain rate; band widens with horizon.",
    )
    return ProjectedRace(str(target_date), dist_m, weeks, mid, low_time, high_time, assumptions)
```

This is behaviour-preserving: `vdot_high` equals the old `vdot_mid + band` and
`vdot_low` equals the old `max(vdot_mid - band, 1.0)`.

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/python -m pytest tests/analysis/test_scenarios.py -q -W error::FutureWarning`
Expected: PASS. The four pre-existing projection tests must still pass — they
are the parity check on the refactor.

- [ ] **Step 5: Commit**

```bash
git add running_analysis/scenarios.py tests/analysis/test_scenarios.py
git commit -m "refactor: extract scenarios.project_vdot for reuse by feasibility"
```

---

### Task 3: `plan_spec.py` — goal file model and validation

The only stored state in the whole subsystem. Stdlib only (no pandas) so validation errors are cheap and the module has no heavy imports.

**Files:**
- Create: `running_analysis/plan_spec.py`
- Test: `tests/analysis/test_plan_spec.py`

**Interfaces:**
- Consumes: nothing from earlier tasks.
- Produces:
  - `PlanSpecError(ValueError)`
  - `Goal(kind: str, params: dict)`, `Blackout(from_date: str, to_date: str, reason: str)`, `Constraints(days_per_week: int, preferred_days: tuple[str, ...], minutes_available: dict[str, float], blackouts: tuple[Blackout, ...])`, `PlanSpec(target_date: str | None, goals: tuple[Goal, ...], constraints: Constraints)`
  - `parse_spec(raw: dict) -> PlanSpec`, `load_plan_spec(path) -> PlanSpec`, `write_template(path) -> Path`, `blackout_dates(constraints) -> frozenset[datetime.date]`
  - `WEEKDAYS: tuple[str, ...]` = `("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")` (Monday-first, matching `datetime.date.weekday()`)

- [ ] **Step 1: Write the failing tests**

Create `tests/analysis/test_plan_spec.py`:

```python
import json
from datetime import date

import pytest

from running_analysis import plan_spec
from running_analysis.plan_spec import PlanSpecError

_VALID = {
    "target_date": "2026-10-04",
    "goals": [
        {"kind": "speed_target", "distance_m": 21097.5, "target_time_s": 6300},
        {"kind": "lower_hr", "avg_hr": 150, "at_pace_s_per_km": 330},
    ],
    "constraints": {
        "days_per_week": 4,
        "preferred_days": ["Tue", "Thu", "Sat", "Sun"],
        "minutes_available": {"Tue": 60, "Thu": 60, "Sat": 120, "Sun": 90},
        "blackouts": [{"from": "2026-08-10", "to": "2026-08-12", "reason": "travel"}],
    },
}


def test_parses_a_valid_spec_and_keeps_goal_order():
    spec = plan_spec.parse_spec(_VALID)
    assert spec.target_date == "2026-10-04"
    assert [g.kind for g in spec.goals] == ["speed_target", "lower_hr"]  # first is primary
    assert spec.goals[0].params["distance_m"] == 21097.5
    assert spec.constraints.preferred_days == ("Tue", "Thu", "Sat", "Sun")
    assert spec.constraints.minutes_available["Sat"] == 120.0


def test_ignores_underscore_prefixed_keys():
    raw = dict(_VALID, _help=["docs", "for", "humans"])
    assert plan_spec.parse_spec(raw).target_date == "2026-10-04"


def test_blackout_dates_expands_inclusive_range():
    dates = plan_spec.blackout_dates(plan_spec.parse_spec(_VALID).constraints)
    assert dates == frozenset({date(2026, 8, 10), date(2026, 8, 11), date(2026, 8, 12)})


def test_requires_at_least_one_goal():
    with pytest.raises(PlanSpecError, match="at least one goal"):
        plan_spec.parse_spec({"goals": []})


def test_rejects_unknown_goal_kind():
    with pytest.raises(PlanSpecError, match="unknown goal kind"):
        plan_spec.parse_spec({"goals": [{"kind": "run_faster_somehow"}]})


def test_speed_target_with_time_requires_a_distance():
    with pytest.raises(PlanSpecError, match="target_time_s also needs distance_m"):
        plan_spec.parse_spec({"goals": [{"kind": "speed_target", "target_time_s": 1500}]})


def test_speed_target_needs_exactly_one_speed_form():
    with pytest.raises(PlanSpecError, match="exactly one of avg_speed_mps"):
        plan_spec.parse_spec({"goals": [
            {"kind": "speed_target", "distance_m": 5000, "target_time_s": 1200, "avg_speed_mps": 4.0}]})


def test_endurance_target_needs_exactly_one_dimension():
    with pytest.raises(PlanSpecError, match="exactly one of distance_m / duration_s"):
        plan_spec.parse_spec({"goals": [
            {"kind": "endurance_target", "distance_m": 21097.5, "duration_s": 7200}]})


def test_lower_hr_with_hr_requires_a_pace():
    with pytest.raises(PlanSpecError, match="at_pace_s_per_km"):
        plan_spec.parse_spec({"goals": [{"kind": "lower_hr", "avg_hr": 150}]})


def test_bare_lower_hr_is_legal():
    spec = plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}]})
    assert spec.goals[0].params == {}


def test_rejects_out_of_range_days_per_week():
    with pytest.raises(PlanSpecError, match="days_per_week must be 1-7"):
        plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}],
                              "constraints": {"days_per_week": 9}})


def test_rejects_days_per_week_exceeding_preferred_days():
    with pytest.raises(PlanSpecError, match="exceeds"):
        plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}],
                              "constraints": {"days_per_week": 5,
                                              "preferred_days": ["Mon", "Wed"]}})


def test_rejects_minutes_available_outside_preferred_days():
    with pytest.raises(PlanSpecError, match="not in preferred_days"):
        plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}],
                              "constraints": {"days_per_week": 2,
                                              "preferred_days": ["Mon", "Wed"],
                                              "minutes_available": {"Fri": 60}}})


def test_rejects_backwards_blackout():
    spec = plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}], "constraints": {
        "blackouts": [{"from": "2026-08-20", "to": "2026-08-01"}]}})
    with pytest.raises(PlanSpecError, match="before"):
        plan_spec.blackout_dates(spec.constraints)


def test_rejects_non_iso_target_date():
    with pytest.raises(PlanSpecError, match="ISO date"):
        plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}], "target_date": "4 Oct 2026"})


def test_load_missing_file_points_at_init(tmp_path):
    with pytest.raises(PlanSpecError, match="--init"):
        plan_spec.load_plan_spec(tmp_path / "nope.json")


def test_load_invalid_json_names_the_file(tmp_path):
    path = tmp_path / "plan_spec.json"
    path.write_text("{not json")
    with pytest.raises(PlanSpecError, match="not valid JSON"):
        plan_spec.load_plan_spec(path)


def test_round_trips_through_a_file(tmp_path):
    path = tmp_path / "plan_spec.json"
    path.write_text(json.dumps(_VALID))
    spec = plan_spec.load_plan_spec(path)
    assert spec.goals[0].kind == "speed_target"


def test_template_is_valid_and_refuses_to_overwrite(tmp_path):
    path = tmp_path / "sub" / "plan_spec.json"
    plan_spec.write_template(path)
    spec = plan_spec.load_plan_spec(path)          # the template must itself validate
    assert len(spec.goals) >= 1
    assert "_help" in json.loads(path.read_text())  # documentation for humans
    with pytest.raises(PlanSpecError, match="already exists"):
        plan_spec.write_template(path)


def test_weekday_names_are_normalized():
    spec = plan_spec.parse_spec({"goals": [{"kind": "lower_hr"}], "constraints": {
        "days_per_week": 2, "preferred_days": ["monday", "WED"]}})
    assert spec.constraints.preferred_days == ("Mon", "Wed")
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/analysis/test_plan_spec.py -q`
Expected: FAIL with `ImportError: cannot import name 'plan_spec'`.

- [ ] **Step 3: Write the implementation**

Create `running_analysis/plan_spec.py`:

```python
"""The plan goal/constraint spec: the only stored state for plan generation.

Editing the spec file IS the adaptation mechanism -- plans are regenerated from
it every run, so there is no in-place plan mutation and no adherence log.
Stdlib only, deliberately: validation must be cheap and import-light.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

WEEKDAYS: tuple[str, ...] = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
GOAL_KINDS: tuple[str, ...] = (
    "lower_hr", "higher_vo2max", "endurance_target", "speed_target",
)


class PlanSpecError(ValueError):
    """A spec file is missing required fields, malformed, or self-inconsistent."""


@dataclass(frozen=True)
class Goal:
    kind: str
    params: dict


@dataclass(frozen=True)
class Blackout:
    from_date: str
    to_date: str
    reason: str = ""


@dataclass(frozen=True)
class Constraints:
    days_per_week: int = 3
    preferred_days: tuple[str, ...] = ()
    minutes_available: dict = field(default_factory=dict)
    blackouts: tuple[Blackout, ...] = ()


@dataclass(frozen=True)
class PlanSpec:
    target_date: str | None
    goals: tuple[Goal, ...]
    constraints: Constraints

    @property
    def primary(self) -> Goal:
        return self.goals[0]


def _require(condition, message: str) -> None:
    if not condition:
        raise PlanSpecError(message)


def _parse_date(value, field_name: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise PlanSpecError(
            f"{field_name} must be an ISO date (YYYY-MM-DD), got {value!r}") from exc


def _normalize_day(name) -> str:
    return str(name).strip()[:3].title()


def _count_present(params: dict, *keys: str) -> int:
    return sum(params.get(k) is not None for k in keys)


def _validate_goal(goal: Goal) -> None:
    _require(goal.kind in GOAL_KINDS,
             f"unknown goal kind {goal.kind!r}; expected one of {', '.join(GOAL_KINDS)}")
    p = goal.params
    if goal.kind == "lower_hr":
        if p.get("avg_hr") is not None:
            _require(p.get("at_pace_s_per_km") is not None,
                     "lower_hr with avg_hr also needs at_pace_s_per_km "
                     "(an HR target without a pace names no fitness level)")
    elif goal.kind == "higher_vo2max":
        _require(_count_present(p, "target_vdot", "gain") <= 1,
                 "higher_vo2max takes at most one of target_vdot / gain")
    elif goal.kind == "endurance_target":
        _require(_count_present(p, "distance_m", "duration_s") == 1,
                 "endurance_target needs exactly one of distance_m / duration_s")
    elif goal.kind == "speed_target":
        _require(_count_present(p, "avg_speed_mps", "target_time_s") == 1,
                 "speed_target needs exactly one of avg_speed_mps / target_time_s")
        if p.get("target_time_s") is not None:
            _require(p.get("distance_m") is not None,
                     "speed_target with target_time_s also needs distance_m")
        else:
            _require(_count_present(p, "distance_m", "duration_s") == 1,
                     "speed_target with avg_speed_mps needs exactly one of "
                     "distance_m / duration_s")


def _validate_constraints(c: Constraints) -> None:
    _require(1 <= c.days_per_week <= 7,
             f"days_per_week must be 1-7, got {c.days_per_week}")
    for day in c.preferred_days:
        _require(day in WEEKDAYS,
                 f"unknown weekday {day!r}; expected one of {', '.join(WEEKDAYS)}")
    if c.preferred_days:
        _require(len(c.preferred_days) >= c.days_per_week,
                 f"days_per_week={c.days_per_week} exceeds the "
                 f"{len(c.preferred_days)} preferred_days given")
        for day in c.minutes_available:
            _require(day in c.preferred_days,
                     f"minutes_available has {day!r} which is not in preferred_days")
    for day in c.minutes_available:
        _require(day in WEEKDAYS, f"unknown weekday {day!r} in minutes_available")


def parse_spec(raw: dict) -> PlanSpec:
    raw = {k: v for k, v in raw.items() if not str(k).startswith("_")}

    goals_raw = raw.get("goals") or []
    _require(len(goals_raw) >= 1, "spec needs at least one goal")
    goals = []
    for entry in goals_raw:
        _require(isinstance(entry, dict) and "kind" in entry,
                 "each goal needs a 'kind' field")
        goals.append(Goal(kind=str(entry["kind"]),
                          params={k: v for k, v in entry.items()
                                  if k != "kind" and v is not None}))
    for goal in goals:
        _validate_goal(goal)

    target_date = raw.get("target_date")
    if target_date is not None:
        _parse_date(target_date, "target_date")

    c_raw = raw.get("constraints") or {}
    blackouts = tuple(
        Blackout(from_date=str(b["from"]), to_date=str(b["to"]),
                 reason=str(b.get("reason", "")))
        for b in (c_raw.get("blackouts") or [])
    )
    constraints = Constraints(
        days_per_week=int(c_raw.get("days_per_week", 3)),
        preferred_days=tuple(_normalize_day(d)
                             for d in (c_raw.get("preferred_days") or ())),
        minutes_available={_normalize_day(k): float(v)
                           for k, v in (c_raw.get("minutes_available") or {}).items()},
        blackouts=blackouts,
    )
    _validate_constraints(constraints)
    return PlanSpec(target_date=target_date, goals=tuple(goals),
                    constraints=constraints)


def load_plan_spec(path) -> PlanSpec:
    path = Path(path)
    if not path.is_file():
        raise PlanSpecError(
            f"no plan spec at {path}; run "
            "`.venv/bin/python -m running_analysis plan --init` to create one")
    try:
        raw = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise PlanSpecError(f"{path} is not valid JSON: {exc}") from exc
    return parse_spec(raw)


def blackout_dates(constraints: Constraints) -> frozenset[date]:
    """Every calendar date covered by a blackout range, inclusive of both ends."""
    out: set[date] = set()
    for b in constraints.blackouts:
        start = _parse_date(b.from_date, "blackout 'from'")
        end = _parse_date(b.to_date, "blackout 'to'")
        _require(end >= start,
                 f"blackout 'to' {b.to_date} is before 'from' {b.from_date}")
        day = start
        while day <= end:
            out.add(day)
            day += timedelta(days=1)
    return frozenset(out)


TEMPLATE: dict = {
    "_help": [
        "Edit this file and re-run `python -m running_analysis plan`.",
        "The plan is fully regenerated each run; nothing else is stored.",
        "goals[].kind: lower_hr | higher_vo2max | endurance_target | speed_target",
        "The FIRST goal listed is primary and dominates the session mix.",
        "lower_hr: optional avg_hr + at_pace_s_per_km (+ distance_m).",
        "higher_vo2max: optional target_vdot OR gain (VDOT points).",
        "endurance_target: exactly one of distance_m / duration_s (no stopping).",
        "speed_target: avg_speed_mps OR target_time_s; a time also needs distance_m.",
        "target_date: ISO YYYY-MM-DD, or null for a default 12-week horizon.",
        "constraints.preferred_days: Mon..Sun; minutes_available is per weekday.",
        "constraints.blackouts: inclusive date ranges with no running.",
        "Keys starting with _ are ignored, so this help block is safe to keep.",
    ],
    "target_date": None,
    "goals": [{"kind": "higher_vo2max", "gain": 2.0}],
    "constraints": {
        "days_per_week": 3,
        "preferred_days": ["Tue", "Thu", "Sat"],
        "minutes_available": {"Tue": 45, "Thu": 45, "Sat": 90},
        "blackouts": [],
    },
}


def write_template(path) -> Path:
    path = Path(path)
    if path.exists():
        raise PlanSpecError(
            f"{path} already exists; edit it instead of re-initialising")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(TEMPLATE, indent=2) + "\n")
    return path
```

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/python -m pytest tests/analysis/test_plan_spec.py -q -W error::FutureWarning`
Expected: PASS, 20 passed.

- [ ] **Step 5: Commit**

```bash
git add running_analysis/plan_spec.py tests/analysis/test_plan_spec.py
git commit -m "feat: add plan spec model with goal and constraint validation"
```

---

### Task 4: `goals.py` — required fitness and emphasis profiles

**Files:**
- Create: `running_analysis/goals.py`
- Test: `tests/analysis/test_goals.py`

**Interfaces:**
- Consumes: `plan_spec.Goal` (Task 3); `config` fields (Task 1); existing `zones.vo2_at_velocity`, `zones.pace_zones`, `race_models.vdot_race_time`, `athlete.AthleteProfile`.
- Produces:
  - `GoalTarget(kind: str, required_vdot: float | None, required_peak_weekly_m: float | None, distance_m: float | None, metric_name: str, description: str, notes: tuple[str, ...])`
  - `required_fitness(goal, current_vdot, profile, cfg=DEFAULTS) -> GoalTarget`
  - `vdot_for_time(dist_m, time_s, cfg=DEFAULTS) -> float`
  - `vdot_for_submax_hr(avg_hr, pace_s_per_km, profile, cfg=DEFAULTS) -> float | None`
  - `easy_pace_s_per_km(vdot, cfg=DEFAULTS) -> float`
  - `speed_target_pair(params) -> tuple[float, float]` returning `(dist_m, time_s)`
  - `emphasis(goal, cfg=DEFAULTS) -> dict[str, float]`
  - `blend_emphasis(goals, cfg=DEFAULTS) -> tuple[dict[str, float], list[str]]`

- [ ] **Step 1: Write the failing tests**

Create `tests/analysis/test_goals.py`:

```python
import pytest

from running_analysis import goals, race_models, zones
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS, SESSION_CATEGORIES
from running_analysis.plan_spec import Goal


def _profile(hr_max=190.0, hr_rest=50.0):
    return AthleteProfile(hr_max=hr_max, hr_rest=hr_rest, vdot=None,
                          hr_zones={}, pace_zones={})


def test_vdot_for_time_round_trips_vdot_race_time():
    target = race_models.vdot_race_time(48.0, 10000.0)
    assert goals.vdot_for_time(10000.0, target) == pytest.approx(48.0, abs=1e-3)


def test_vdot_for_time_clamps_outside_the_search_range():
    # absurdly slow -> the low bound; absurdly fast -> the high bound
    assert goals.vdot_for_time(5000.0, 20 * 3600.0) == DEFAULTS.goal_vdot_search_lo
    assert goals.vdot_for_time(5000.0, 60.0) == DEFAULTS.goal_vdot_search_hi


def test_speed_target_pair_normalizes_every_input_form():
    assert goals.speed_target_pair(
        {"distance_m": 5000.0, "target_time_s": 1200.0}) == (5000.0, 1200.0)
    dist, time_s = goals.speed_target_pair({"distance_m": 5000.0, "avg_speed_mps": 4.0})
    assert (dist, time_s) == (5000.0, 1250.0)
    dist, time_s = goals.speed_target_pair({"duration_s": 1250.0, "avg_speed_mps": 4.0})
    assert (dist, time_s) == (5000.0, 1250.0)


def test_vdot_for_submax_hr_matches_the_hrr_vo2r_relation():
    prof = _profile(hr_max=190.0, hr_rest=50.0)
    pace = 330.0
    got = goals.vdot_for_submax_hr(150.0, pace, prof)
    pct = (150.0 - 50.0) / (190.0 - 50.0)
    expected = 3.5 + (zones.vo2_at_velocity(60000.0 / pace) - 3.5) / pct
    assert got == pytest.approx(expected)


def test_lower_target_hr_demands_more_fitness():
    prof = _profile()
    easier = goals.vdot_for_submax_hr(160.0, 330.0, prof)
    harder = goals.vdot_for_submax_hr(145.0, 330.0, prof)
    assert harder > easier


def test_vdot_for_submax_hr_none_without_hr_profile():
    assert goals.vdot_for_submax_hr(150.0, 330.0, _profile(None, None)) is None


def test_required_fitness_speed_target():
    goal = Goal("speed_target", {"distance_m": 10000.0, "target_time_s": 2700.0})
    target = goals.required_fitness(goal, 45.0, _profile())
    assert target.distance_m == 10000.0
    assert target.required_vdot == pytest.approx(
        goals.vdot_for_time(10000.0, 2700.0))
    assert target.required_peak_weekly_m is None


def test_required_fitness_higher_vo2max_uses_gain_then_default():
    prof = _profile()
    explicit = goals.required_fitness(Goal("higher_vo2max", {"gain": 3.0}), 45.0, prof)
    assert explicit.required_vdot == pytest.approx(48.0)
    default = goals.required_fitness(Goal("higher_vo2max", {}), 45.0, prof)
    assert default.required_vdot == pytest.approx(45.0 + DEFAULTS.goal_vo2max_default_gain)
    absolute = goals.required_fitness(Goal("higher_vo2max", {"target_vdot": 52.0}), 45.0, prof)
    assert absolute.required_vdot == pytest.approx(52.0)


def test_bare_lower_hr_has_no_numeric_target():
    target = goals.required_fitness(Goal("lower_hr", {}), 45.0, _profile())
    assert target.required_vdot is None
    assert target.metric_name


def test_lower_hr_degrades_with_a_note_when_hr_is_missing():
    goal = Goal("lower_hr", {"avg_hr": 150.0, "at_pace_s_per_km": 330.0})
    target = goals.required_fitness(goal, 45.0, _profile(None, None))
    assert target.required_vdot is None
    assert any("HRmax" in n for n in target.notes)


def test_endurance_target_becomes_a_peak_volume_requirement():
    goal = Goal("endurance_target", {"distance_m": 21097.5})
    target = goals.required_fitness(goal, 45.0, _profile())
    assert target.required_vdot is None
    assert target.required_peak_weekly_m == pytest.approx(
        21097.5 / DEFAULTS.plan_long_run_max_frac)


def test_endurance_target_converts_a_duration_at_easy_pace():
    goal = Goal("endurance_target", {"duration_s": 7200.0})
    target = goals.required_fitness(goal, 45.0, _profile())
    expected_long = 7200.0 / goals.easy_pace_s_per_km(45.0) * 1000.0
    assert target.distance_m == pytest.approx(expected_long)


def test_easy_pace_falls_back_when_vdot_unknown():
    assert goals.easy_pace_s_per_km(None) == DEFAULTS.plan_fallback_easy_pace_s_per_km


def test_emphasis_profiles_sum_to_one_and_split_speed_by_distance():
    short = goals.emphasis(Goal("speed_target", {"distance_m": 5000.0, "target_time_s": 1200.0}))
    long = goals.emphasis(Goal("speed_target", {"distance_m": 42195.0, "target_time_s": 14400.0}))
    assert sum(short.values()) == pytest.approx(1.0)
    assert short["reps"] > long["reps"]           # short races need speed work
    assert long["marathon_pace"] > short["marathon_pace"]


def test_blend_of_one_goal_is_that_goal():
    goal = Goal("higher_vo2max", {})
    blended, warnings = goals.blend_emphasis([goal])
    assert blended == goals.emphasis(goal)
    assert warnings == []


def test_blend_weights_the_primary_more_and_renormalizes():
    primary, secondary = Goal("higher_vo2max", {}), Goal("endurance_target", {"distance_m": 30000.0})
    blended, _ = goals.blend_emphasis([primary, secondary])
    assert sum(blended.values()) == pytest.approx(1.0)
    assert set(blended) == set(SESSION_CATEGORIES)
    # intervals come from the primary; it must dominate the secondary's pull
    assert blended["intervals"] > goals.emphasis(secondary)["intervals"]
    reversed_blend, _ = goals.blend_emphasis([secondary, primary])
    assert blended["intervals"] > reversed_blend["intervals"]


def test_conflict_warning_fires_on_opposed_goals_only():
    opposed = [Goal("higher_vo2max", {}), Goal("endurance_target", {"distance_m": 30000.0})]
    _, warnings = goals.blend_emphasis(opposed)
    assert any("different directions" in w for w in warnings)

    compatible = [Goal("endurance_target", {"distance_m": 30000.0}),
                  Goal("speed_target", {"distance_m": 42195.0, "target_time_s": 14400.0})]
    _, warnings = goals.blend_emphasis(compatible)
    assert not any("different directions" in w for w in warnings)


def test_short_speed_plus_long_endurance_is_called_out():
    _, warnings = goals.blend_emphasis([
        Goal("speed_target", {"distance_m": 5000.0, "target_time_s": 1200.0}),
        Goal("endurance_target", {"distance_m": 30000.0}),
    ])
    assert any("competing adaptations" in w for w in warnings)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/analysis/test_goals.py -q`
Expected: FAIL with `ImportError: cannot import name 'goals'`.

- [ ] **Step 3: Write the implementation**

Create `running_analysis/goals.py`:

```python
"""Translate a plan goal into a required fitness target and a session emphasis.

Required-fitness math reuses the prediction engine unchanged: race-time goals
invert race_models.vdot_race_time, and HR goals use the %HRR = %VO2R identity
(Swain & Leutholtz 1997) over zones.vo2_at_velocity.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import brentq

from .config import DEFAULTS, AnalysisConfig
from .athlete import AthleteProfile
from .plan_spec import Goal
from . import race_models, zones

_HM_M = 21097.5


@dataclass(frozen=True)
class GoalTarget:
    kind: str
    required_vdot: float | None
    required_peak_weekly_m: float | None
    distance_m: float | None
    metric_name: str
    description: str
    notes: tuple[str, ...] = ()


def speed_target_pair(params: dict) -> tuple[float, float]:
    """Normalize a speed_target's params to (dist_m, target_time_s).

    plan_spec validation guarantees one of the three legal shapes.
    """
    if params.get("target_time_s") is not None:
        return float(params["distance_m"]), float(params["target_time_s"])
    speed = float(params["avg_speed_mps"])
    if params.get("distance_m") is not None:
        dist = float(params["distance_m"])
        return dist, dist / speed
    duration = float(params["duration_s"])
    return speed * duration, duration


def vdot_for_time(dist_m: float, time_s: float,
                  cfg: AnalysisConfig = DEFAULTS) -> float:
    """VDOT whose predicted race time at dist_m equals time_s.

    Race time is monotonically decreasing in VDOT, so the bracket is clean.
    Targets outside the searchable range clamp to its bounds rather than raising.
    """
    lo, hi = cfg.goal_vdot_search_lo, cfg.goal_vdot_search_hi

    def gap(vdot: float) -> float:
        return race_models.vdot_race_time(vdot, dist_m) - time_s

    if gap(lo) <= 0:   # even the slowest searchable VDOT beats the target
        return lo
    if gap(hi) >= 0:   # even the fastest cannot reach it
        return hi
    return float(brentq(gap, lo, hi))


def vdot_for_submax_hr(avg_hr, pace_s_per_km, profile: AthleteProfile,
                       cfg: AnalysisConfig = DEFAULTS) -> float | None:
    """VDOT at which `pace_s_per_km` costs `avg_hr`.

    %HRR = %VO2R (Swain & Leutholtz 1997), so with VO2rest = cfg.goal_vo2_rest:
        pct = (HR - HRrest) / (HRmax - HRrest)
        VDOT = VO2rest + (VO2_at_pace - VO2rest) / pct
    """
    if profile.hr_max is None or profile.hr_rest is None:
        return None
    reserve = profile.hr_max - profile.hr_rest
    if reserve <= 0:
        return None
    pct = (float(avg_hr) - profile.hr_rest) / reserve
    if pct <= 0:
        return None
    velocity = 60000.0 / float(pace_s_per_km)  # m/min
    rest = cfg.goal_vo2_rest
    return rest + (zones.vo2_at_velocity(velocity) - rest) / pct


def easy_pace_s_per_km(vdot, cfg: AnalysisConfig = DEFAULTS) -> float:
    """Middle of the Daniels E zone, or a nominal fallback when VDOT is unknown."""
    if vdot is None:
        return cfg.plan_fallback_easy_pace_s_per_km
    lo, hi = zones.pace_zones(float(vdot))["E"]
    return (lo + hi) / 2.0


def required_fitness(goal: Goal, current_vdot, profile: AthleteProfile,
                     cfg: AnalysisConfig = DEFAULTS) -> GoalTarget:
    p = goal.params

    if goal.kind == "speed_target":
        dist_m, time_s = speed_target_pair(p)
        return GoalTarget(
            kind="speed_target",
            required_vdot=vdot_for_time(dist_m, time_s, cfg),
            required_peak_weekly_m=None,
            distance_m=dist_m,
            metric_name="race time",
            description=f"{dist_m / 1000:.1f} km in {time_s / 60:.1f} min",
        )

    if goal.kind == "higher_vo2max":
        if p.get("target_vdot") is not None:
            required = float(p["target_vdot"])
        else:
            gain = float(p.get("gain", cfg.goal_vo2max_default_gain))
            required = (0.0 if current_vdot is None else float(current_vdot)) + gain
        return GoalTarget(
            kind="higher_vo2max",
            required_vdot=required,
            required_peak_weekly_m=None,
            distance_m=None,
            metric_name="VDOT",
            description=f"VDOT {required:.1f}",
        )

    if goal.kind == "lower_hr":
        if p.get("avg_hr") is None:
            return GoalTarget(
                kind="lower_hr", required_vdot=None, required_peak_weekly_m=None,
                distance_m=p.get("distance_m"),
                metric_name="efficiency factor / submaximal HR",
                description="general aerobic-efficiency emphasis",
            )
        required = vdot_for_submax_hr(p["avg_hr"], p["at_pace_s_per_km"], profile, cfg)
        notes = () if required is not None else (
            "HRmax/HRrest unavailable, so the lower_hr target cannot be quantified; "
            "it contributes training emphasis only.",
        )
        return GoalTarget(
            kind="lower_hr", required_vdot=required, required_peak_weekly_m=None,
            distance_m=p.get("distance_m"),
            metric_name="efficiency factor / submaximal HR",
            description=(f"{float(p['avg_hr']):.0f} bpm at "
                         f"{float(p['at_pace_s_per_km']):.0f} s/km"),
            notes=notes,
        )

    # endurance_target
    if p.get("distance_m") is not None:
        long_m = float(p["distance_m"])
    else:
        long_m = float(p["duration_s"]) / easy_pace_s_per_km(current_vdot, cfg) * 1000.0
    return GoalTarget(
        kind="endurance_target",
        required_vdot=None,
        required_peak_weekly_m=long_m / cfg.plan_long_run_max_frac,
        distance_m=long_m,
        metric_name="long-run distance",
        description=f"{long_m / 1000:.1f} km continuous",
    )


def _profile_key(goal: Goal) -> str:
    if goal.kind != "speed_target":
        return goal.kind
    dist_m, _ = speed_target_pair(goal.params)
    if dist_m < 10000.0:
        return "speed_target_short"
    if dist_m <= _HM_M:
        return "speed_target_mid"
    return "speed_target_long"


def emphasis(goal: Goal, cfg: AnalysisConfig = DEFAULTS) -> dict[str, float]:
    return dict(cfg.plan_emphasis_profiles[_profile_key(goal)])


def _total_variation(a: dict, b: dict, categories) -> float:
    """0 for identical profiles, 1 for disjoint ones.

    Total variation rather than cosine distance: every profile here is
    easy-dominant, so cosine distance spans only ~0.03-0.24 across all pairs and
    no threshold can separate conflicting goals from compatible ones.
    """
    return 0.5 * float(np.sum(np.abs(
        np.array([a[c] for c in categories]) - np.array([b[c] for c in categories]))))


def _is_short_speed(goal: Goal) -> bool:
    return (goal.kind == "speed_target"
            and speed_target_pair(goal.params)[0] < 10000.0)


def _is_long_endurance(goal: Goal) -> bool:
    return (goal.kind == "endurance_target"
            and float(goal.params.get("distance_m") or 0.0) > _HM_M)


def blend_emphasis(goals: list[Goal],
                   cfg: AnalysisConfig = DEFAULTS) -> tuple[dict[str, float], list[str]]:
    """Primary-weighted blend of each goal's emphasis, plus conflict warnings."""
    categories = tuple(cfg.plan_session_categories)
    vectors = [emphasis(g, cfg) for g in goals]

    if len(vectors) == 1:
        blended = dict(vectors[0])
    else:
        w_primary = cfg.plan_primary_goal_weight
        w_secondary = (1.0 - w_primary) / (len(vectors) - 1)
        blended = {c: 0.0 for c in categories}
        for i, vec in enumerate(vectors):
            weight = w_primary if i == 0 else w_secondary
            for category, value in vec.items():
                blended[category] += weight * value
        total = sum(blended.values())
        blended = {c: v / total for c, v in blended.items()}

    warnings: list[str] = []
    for goal, vec in zip(goals[1:], vectors[1:]):
        distance = _total_variation(vectors[0], vec, categories)
        if distance > cfg.plan_goal_conflict_threshold:
            warnings.append(
                f"Goals '{goals[0].kind}' and '{goal.kind}' pull in different "
                f"directions (emphasis distance {distance:.2f}); the primary "
                "dominates the session mix.")
    if any(_is_short_speed(g) for g in goals) and any(_is_long_endurance(g) for g in goals):
        warnings.append(
            "A sub-10K speed target and a >HM endurance target on one horizon "
            "demand competing adaptations; consider consecutive training blocks "
            "instead of one plan.")
    return blended, warnings
```

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/python -m pytest tests/analysis/test_goals.py -q -W error::FutureWarning`
Expected: PASS, 18 passed.

- [ ] **Step 5: Commit**

```bash
git add running_analysis/goals.py tests/analysis/test_goals.py
git commit -m "feat: map training goals to required fitness and session emphasis"
```

---

### Task 5: `feasibility.py` — honest verdicts on reachability

**Files:**
- Create: `running_analysis/feasibility.py`
- Test: `tests/analysis/test_feasibility.py`

**Interfaces:**
- Consumes: `goals.GoalTarget` (Task 4); `scenarios.project_vdot` (Task 2); `race_fitness.CurrentFitness`; `config` (Task 1).
- Produces:
  - `Feasibility(kind: str, verdict: str, required: float | None, projected: float | None, projected_low: float | None, projected_high: float | None, earliest_date: str | None, weeks_available: float, notes: tuple[str, ...])`
  - `VERDICTS: tuple[str, ...]` = `("comfortable", "realistic", "ambitious", "out_of_reach", "not_applicable")`
  - `horizon_weeks(today, target_date, cfg=DEFAULTS) -> float`
  - `horizon_end_date(today, target_date, cfg=DEFAULTS) -> str`
  - `assess(goal_target, fitness, today, target_date, current_weekly_m, cfg=DEFAULTS) -> Feasibility`

- [ ] **Step 1: Write the failing tests**

Create `tests/analysis/test_feasibility.py`:

```python
import pytest

from running_analysis import feasibility, goals, scenarios
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS
from running_analysis.race_fitness import CurrentFitness

_TODAY = "2026-07-25"


def _fitness(vdot=45.0, slope=0.2):
    return CurrentFitness(vdot=vdot, slope_per_week=slope, n_efforts=6,
                          confidence="moderate")


def _profile():
    return AthleteProfile(hr_max=190.0, hr_rest=50.0, vdot=None,
                          hr_zones={}, pace_zones={})


def _vdot_target(required):
    return goals.GoalTarget("higher_vo2max", required, None, None, "VDOT", "test")


def test_horizon_weeks_uses_default_when_no_date_or_past_date():
    assert feasibility.horizon_weeks(_TODAY, None) == float(DEFAULTS.plan_default_weeks)
    assert feasibility.horizon_weeks(_TODAY, "2026-01-01") == float(DEFAULTS.plan_default_weeks)
    assert feasibility.horizon_weeks(_TODAY, "2026-08-22") == pytest.approx(4.0)


def test_verdict_ladder_walks_from_comfortable_to_out_of_reach():
    fit = _fitness(vdot=45.0, slope=0.2)
    mid, low, high = scenarios.project_vdot(fit, _TODAY, "2026-10-17")
    verdicts = [
        feasibility.assess(_vdot_target(r), fit, _TODAY, "2026-10-17", 30000.0).verdict
        for r in (low - 1.0, (low + mid) / 2, (mid + high) / 2, high + 1.0)
    ]
    assert verdicts == ["comfortable", "realistic", "ambitious", "out_of_reach"]


def test_boundaries_are_inclusive_of_the_easier_verdict():
    fit = _fitness()
    mid, low, high = scenarios.project_vdot(fit, _TODAY, "2026-10-17")
    assert feasibility.assess(_vdot_target(low), fit, _TODAY, "2026-10-17", 30000.0).verdict == "comfortable"
    assert feasibility.assess(_vdot_target(mid), fit, _TODAY, "2026-10-17", 30000.0).verdict == "realistic"
    assert feasibility.assess(_vdot_target(high), fit, _TODAY, "2026-10-17", 30000.0).verdict == "ambitious"


def test_not_applicable_when_the_goal_has_no_numeric_target():
    bare = goals.required_fitness(Goal("lower_hr", {}), 45.0, _profile())
    result = feasibility.assess(bare, _fitness(), _TODAY, "2026-10-17", 30000.0)
    assert result.verdict == "not_applicable"
    assert result.notes


def test_not_applicable_when_fitness_is_unknown():
    unknown = CurrentFitness(vdot=None, slope_per_week=0.0, n_efforts=0,
                             confidence="insufficient")
    result = feasibility.assess(_vdot_target(50.0), unknown, _TODAY, "2026-10-17", 30000.0)
    assert result.verdict == "not_applicable"


def test_earliest_date_is_monotonic_in_the_required_gap():
    fit = _fitness(vdot=45.0, slope=0.4)
    near = feasibility.assess(_vdot_target(46.0), fit, _TODAY, "2026-08-01", 30000.0)
    far = feasibility.assess(_vdot_target(50.0), fit, _TODAY, "2026-08-01", 30000.0)
    assert near.earliest_date < far.earliest_date


def test_earliest_date_is_none_on_a_flat_or_declining_trend():
    flat = feasibility.assess(_vdot_target(50.0), _fitness(slope=0.0), _TODAY, "2026-08-01", 30000.0)
    assert flat.earliest_date is None
    assert any("flat or declining" in n for n in flat.notes)


def test_already_met_goal_reports_today():
    met = feasibility.assess(_vdot_target(40.0), _fitness(vdot=45.0), _TODAY, "2026-10-17", 30000.0)
    assert met.earliest_date == _TODAY
    assert met.verdict == "comfortable"


def test_volume_goal_verdict_scales_with_the_horizon():
    # 21.1 km long run -> 70.3 km peak week, from 40 km now: needs ~9 ramp weeks
    target = goals.required_fitness(
        Goal("endurance_target", {"distance_m": 21097.5}), 45.0, _profile())
    tight = feasibility.assess(target, _fitness(), _TODAY, "2026-08-22", 40000.0)
    roomy = feasibility.assess(target, _fitness(), _TODAY, "2027-07-25", 40000.0)
    assert tight.verdict == "out_of_reach"
    assert roomy.verdict == "comfortable"


def test_volume_goal_out_of_reach_without_a_base():
    target = goals.GoalTarget("endurance_target", None, 70000.0, 21097.5,
                              "long-run distance", "21.1 km")
    result = feasibility.assess(target, _fitness(), _TODAY, "2027-07-25", 0.0)
    assert result.verdict == "out_of_reach"
    assert any("establish a base" in n for n in result.notes)


def test_volume_goal_already_within_current_volume_is_comfortable():
    target = goals.GoalTarget("endurance_target", None, 30000.0, 9000.0,
                              "long-run distance", "9 km")
    result = feasibility.assess(target, _fitness(), _TODAY, "2026-10-17", 40000.0)
    assert result.verdict == "comfortable"
    assert result.earliest_date == _TODAY
```

Add `from running_analysis.plan_spec import Goal` to the imports at the top of the
file — both `Goal`-constructing tests above rely on it.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/analysis/test_feasibility.py -q`
Expected: FAIL with `ImportError: cannot import name 'feasibility'`.

- [ ] **Step 3: Write the implementation**

Create `running_analysis/feasibility.py`:

```python
"""Is the goal reachable by the requested date? Answer honestly, then plan anyway.

A plan is always generated regardless of verdict; when a goal is out of reach the
plan targets the projected fitness instead and the report says so.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

from .config import DEFAULTS, AnalysisConfig
from .goals import GoalTarget
from .race_fitness import CurrentFitness
from . import scenarios

VERDICTS: tuple[str, ...] = (
    "comfortable", "realistic", "ambitious", "out_of_reach", "not_applicable",
)


@dataclass(frozen=True)
class Feasibility:
    kind: str
    verdict: str
    required: float | None
    projected: float | None
    projected_low: float | None
    projected_high: float | None
    earliest_date: str | None
    weeks_available: float
    notes: tuple[str, ...] = ()


def horizon_weeks(today, target_date, cfg: AnalysisConfig = DEFAULTS) -> float:
    """Weeks to the target date; the default horizon if absent or already past."""
    if target_date is None:
        return float(cfg.plan_default_weeks)
    weeks = (date.fromisoformat(str(target_date))
             - date.fromisoformat(str(today))).days / 7.0
    return float(cfg.plan_default_weeks) if weeks <= 0 else weeks


def horizon_end_date(today, target_date, cfg: AnalysisConfig = DEFAULTS) -> str:
    """The date the horizon ends, substituting a default when none was given."""
    weeks = horizon_weeks(today, target_date, cfg)
    return str(date.fromisoformat(str(today)) + timedelta(days=int(round(weeks * 7))))


def _date_after_weeks(today, weeks: float) -> str:
    return str(date.fromisoformat(str(today)) + timedelta(days=int(round(weeks * 7))))


def _earliest_vdot_date(required: float, fitness: CurrentFitness, today,
                        cfg: AnalysisConfig) -> tuple[str | None, tuple[str, ...]]:
    gap = required - fitness.vdot
    if gap <= 0:
        return str(date.fromisoformat(str(today))), ()
    slope = min(fitness.slope_per_week, cfg.proj_max_vdot_gain_per_week)
    if slope <= 0:
        return None, (
            "The current fitness trend is flat or declining, so this goal is not "
            "reached on the present trajectory; the plan aims to change that trend.",
        )
    return _date_after_weeks(today, gap / slope), ()


def _assess_vdot(goal_target: GoalTarget, fitness: CurrentFitness, today,
                 target_date, weeks: float, cfg: AnalysisConfig) -> Feasibility:
    end = horizon_end_date(today, target_date, cfg)
    mid, low, high = scenarios.project_vdot(fitness, today, end, cfg)
    required = goal_target.required_vdot

    if required <= low:
        verdict = "comfortable"
    elif required <= mid:
        verdict = "realistic"
    elif required <= high:
        verdict = "ambitious"
    else:
        verdict = "out_of_reach"

    earliest, notes = _earliest_vdot_date(required, fitness, today, cfg)
    if verdict == "out_of_reach":
        notes += ("Sessions target the projected fitness rather than the goal; "
                  "retune the goal or the date.",)
    return Feasibility(
        kind=goal_target.kind, verdict=verdict, required=required,
        projected=mid, projected_low=low, projected_high=high,
        earliest_date=earliest, weeks_available=weeks,
        notes=notes + goal_target.notes,
    )


def _assess_volume(goal_target: GoalTarget, today, weeks: float,
                   current_weekly_m, cfg: AnalysisConfig) -> Feasibility:
    peak = goal_target.required_peak_weekly_m

    if not current_weekly_m or current_weekly_m <= 0:
        return Feasibility(
            kind=goal_target.kind, verdict="out_of_reach", required=peak,
            projected=0.0, projected_low=None, projected_high=None,
            earliest_date=None, weeks_available=weeks,
            notes=("No recent running volume to ramp from; establish a base of "
                   "easy running before targeting a distance.",) + goal_target.notes,
        )

    if peak <= current_weekly_m:
        return Feasibility(
            kind=goal_target.kind, verdict="comfortable", required=peak,
            projected=float(current_weekly_m), projected_low=None,
            projected_high=None, earliest_date=str(date.fromisoformat(str(today))),
            weeks_available=weeks,
            notes=("Current weekly volume already supports this distance.",)
                  + goal_target.notes,
        )

    # Weeks of compounding ramp needed, inflated for the recovery-week overhead.
    ramp_weeks = (math.log(peak / current_weekly_m)
                  / math.log(1.0 + cfg.plan_max_volume_ramp_pct))
    overhead = cfg.plan_down_week_every / (cfg.plan_down_week_every - 1)
    needed = ramp_weeks * overhead

    if needed <= weeks * cfg.plan_feasibility_comfortable_frac:
        verdict = "comfortable"
    elif needed <= weeks:
        verdict = "realistic"
    elif needed <= weeks * cfg.plan_feasibility_ambitious_frac:
        verdict = "ambitious"
    else:
        verdict = "out_of_reach"

    notes: tuple[str, ...] = (
        f"Needs about {needed:.0f} ramp weeks at "
        f"{cfg.plan_max_volume_ramp_pct * 100:.0f}%/week from "
        f"{current_weekly_m / 1000:.0f} km to a {peak / 1000:.0f} km peak week.",
    )
    if verdict == "out_of_reach":
        notes += ("The plan ramps as far as is safe within the horizon rather "
                  "than reaching the target distance.",)
    return Feasibility(
        kind=goal_target.kind, verdict=verdict, required=peak,
        projected=float(current_weekly_m), projected_low=None, projected_high=None,
        earliest_date=_date_after_weeks(today, needed), weeks_available=weeks,
        notes=notes + goal_target.notes,
    )


def assess(goal_target: GoalTarget, fitness: CurrentFitness, today, target_date,
           current_weekly_m, cfg: AnalysisConfig = DEFAULTS) -> Feasibility:
    weeks = horizon_weeks(today, target_date, cfg)

    if goal_target.kind == "endurance_target":
        return _assess_volume(goal_target, today, weeks, current_weekly_m, cfg)

    if goal_target.required_vdot is None or fitness.vdot is None:
        note = ("This goal has no single numeric fitness target, so progress is "
                "tracked as a trend instead of scored against a threshold."
                if goal_target.required_vdot is None else
                "Current fitness could not be estimated, so reachability is unknown.")
        return Feasibility(
            kind=goal_target.kind, verdict="not_applicable",
            required=goal_target.required_vdot, projected=None,
            projected_low=None, projected_high=None, earliest_date=None,
            weeks_available=weeks, notes=(note,) + goal_target.notes,
        )

    return _assess_vdot(goal_target, fitness, today, target_date, weeks, cfg)
```

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/python -m pytest tests/analysis/test_feasibility.py -q -W error::FutureWarning`
Expected: PASS, 11 passed.

If `test_volume_goal_verdict_scales_with_the_horizon` fails, print the computed
`needed` from the note and adjust only the *test's* dates — the ladder thresholds
are config, not test fixtures.

- [ ] **Step 5: Commit**

```bash
git add running_analysis/feasibility.py tests/analysis/test_feasibility.py
git commit -m "feat: assess goal feasibility with honest verdicts and earliest dates"
```

---

### Task 6: `periodization.py` — phases and the volume ramp

**Files:**
- Create: `running_analysis/periodization.py`
- Test: `tests/analysis/test_periodization.py`

**Interfaces:**
- Consumes: `config` (Task 1). Takes an activities DataFrame; does not read files.
- Produces:
  - `Phase(name: str, weeks: int, quality_per_week: int)`
  - `recent_weekly_m(activities, today, cfg=DEFAULTS) -> float`
  - `build_phases(weeks_available, cfg=DEFAULTS) -> tuple[list[Phase], list[str]]`
  - `weekly_volumes(current_weekly_m, peak_target_m, phases, cfg=DEFAULTS) -> tuple[list[float], list[str]]`
  - `PHASE_ORDER: tuple[str, ...]` = `("base", "build", "peak", "taper")`

- [ ] **Step 1: Write the failing tests**

Create `tests/analysis/test_periodization.py`:

```python
import pandas as pd
import pytest

from running_analysis import periodization
from running_analysis.config import DEFAULTS

_TODAY = "2026-07-25"


def _activities(rows):
    return pd.DataFrame(rows, columns=["start_time_local", "distance_m"])


def test_recent_weekly_m_averages_over_the_lookback_window():
    # 4 runs of 10 km, one per week, over the trailing 4 weeks -> 10 km/week
    rows = [(pd.Timestamp("2026-07-24") - pd.Timedelta(days=7 * i), 10000.0)
            for i in range(4)]
    assert periodization.recent_weekly_m(_activities(rows), _TODAY) == pytest.approx(10000.0)


def test_recent_weekly_m_ignores_runs_outside_the_window():
    rows = [(pd.Timestamp("2020-01-01"), 100000.0)]
    assert periodization.recent_weekly_m(_activities(rows), _TODAY) == 0.0


def test_recent_weekly_m_handles_empty_and_missing_data():
    assert periodization.recent_weekly_m(_activities([]), _TODAY) == 0.0
    ragged = _activities([(pd.NaT, 5000.0), (pd.Timestamp("2026-07-20"), None)])
    assert periodization.recent_weekly_m(ragged, _TODAY) == 0.0


def test_phases_are_ordered_and_end_with_a_taper():
    phases, warnings = periodization.build_phases(12)
    assert [p.name for p in phases] == ["base", "build", "peak", "taper"]
    assert sum(p.weeks for p in phases) >= 12 - 1
    assert warnings == []
    for phase in phases:
        assert phase.weeks >= 1
        assert phase.quality_per_week <= DEFAULTS.plan_max_quality_per_week


def test_quality_load_rises_through_the_phases_then_drops_in_taper():
    phases = {p.name: p for p in periodization.build_phases(16)[0]}
    assert phases["base"].quality_per_week < phases["build"].quality_per_week
    assert phases["build"].quality_per_week <= phases["peak"].quality_per_week
    assert phases["taper"].quality_per_week < phases["peak"].quality_per_week


def test_short_horizon_drops_peak_then_build_with_warnings():
    phases, warnings = periodization.build_phases(6)
    names = [p.name for p in phases]
    assert "taper" in names
    assert "peak" not in names
    assert any("peak" in w for w in warnings)


def test_horizon_below_the_minimum_becomes_one_sharpening_block():
    phases, warnings = periodization.build_phases(3)
    assert [p.name for p in phases] == ["sharpening"]
    assert any("too short to periodize" in w for w in warnings)


def test_volume_ramp_never_exceeds_the_cap_between_rising_weeks():
    phases, _ = periodization.build_phases(12)
    vols, _ = periodization.weekly_volumes(40000.0, 200000.0, phases)
    assert len(vols) == sum(p.weeks for p in phases)
    for prev, cur in zip(vols, vols[1:]):
        if cur > prev:
            assert cur / prev <= 1.0 + DEFAULTS.plan_max_volume_ramp_pct + 1e-9


def test_down_weeks_appear_and_the_ramp_resumes_from_before_them():
    phases, _ = periodization.build_phases(12)
    vols, _ = periodization.weekly_volumes(40000.0, 500000.0, phases)
    every = DEFAULTS.plan_down_week_every
    down_index = every - 1  # 0-based index of the 4th week
    assert vols[down_index] < vols[down_index - 1]
    # the week after a down week resumes above the pre-down value, not from the dip
    assert vols[down_index + 1] > vols[down_index - 1]


def test_peak_is_capped_at_a_multiple_of_current_volume_and_warns():
    phases, _ = periodization.build_phases(24)
    vols, warnings = periodization.weekly_volumes(40000.0, 500000.0, phases)
    assert max(vols) <= 40000.0 * DEFAULTS.plan_peak_volume_cap_mult + 1e-6
    assert any("capped" in w for w in warnings)


def test_taper_weeks_descend_from_the_peak():
    phases, _ = periodization.build_phases(12)
    vols, _ = periodization.weekly_volumes(40000.0, 60000.0, phases)
    taper_weeks = sum(p.weeks for p in phases if p.name == "taper")
    taper = vols[-taper_weeks:]
    assert taper == sorted(taper, reverse=True)
    assert taper[0] < max(vols[:-taper_weeks])


def test_zero_current_volume_ramps_from_the_configured_floor():
    phases, _ = periodization.build_phases(12)
    vols, _ = periodization.weekly_volumes(0.0, 60000.0, phases)
    assert vols[0] == pytest.approx(DEFAULTS.plan_min_weekly_m)
    assert all(v > 0 for v in vols)
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/analysis/test_periodization.py -q`
Expected: FAIL with `ImportError: cannot import name 'periodization'`.

- [ ] **Step 3: Write the implementation**

Create `running_analysis/periodization.py`:

```python
"""Macro plan structure: phase sequence and the weekly volume ramp.

Everything is anchored to the runner's trailing volume rather than an abstract
ideal, and the ramp is capped conservatively (Daniels 2014; Pfitzinger 2009).
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .config import DEFAULTS, AnalysisConfig

PHASE_ORDER: tuple[str, ...] = ("base", "build", "peak", "taper")

# Quality (hard) sessions per week by phase, before the config cap is applied.
_QUALITY_BY_PHASE: dict[str, int] = {
    "base": 1, "build": 2, "peak": 3, "taper": 1, "sharpening": 2,
}


@dataclass(frozen=True)
class Phase:
    name: str
    weeks: int
    quality_per_week: int


def recent_weekly_m(activities: pd.DataFrame, today,
                    cfg: AnalysisConfig = DEFAULTS) -> float:
    """Mean weekly running metres over the trailing lookback window."""
    if activities is None or activities.empty:
        return 0.0
    if "start_time_local" not in activities or "distance_m" not in activities:
        return 0.0
    end = pd.Timestamp(today).normalize()
    start = end - pd.Timedelta(days=7 * cfg.plan_volume_lookback_weeks)
    stamps = pd.to_datetime(activities["start_time_local"], errors="coerce")
    metres = pd.to_numeric(activities["distance_m"], errors="coerce")
    mask = stamps.notna() & metres.notna() & (stamps >= start) & (stamps < end)
    if not mask.any():
        return 0.0
    return float(metres[mask].sum() / cfg.plan_volume_lookback_weeks)


def build_phases(weeks_available,
                 cfg: AnalysisConfig = DEFAULTS) -> tuple[list[Phase], list[str]]:
    """Phase sequence for the horizon, plus any warnings about collapsing it.

    The returned phases' total may round up from `weeks_available` by a week;
    that total is the plan's authoritative length.
    """
    warnings: list[str] = []
    total = int(max(1, round(float(weeks_available))))

    def quality(name: str) -> int:
        return min(_QUALITY_BY_PHASE[name], cfg.plan_max_quality_per_week)

    if total < cfg.plan_min_weeks:
        warnings.append(
            f"A {total}-week horizon is below the {cfg.plan_min_weeks}-week "
            "minimum to periodize; using a single sharpening block.")
        return [Phase("sharpening", total, quality("sharpening"))], warnings

    taper_weeks = min(cfg.plan_taper_weeks, max(1, total // 4))
    body = total - taper_weeks

    names = ["base", "build", "peak"]
    fractions = list(cfg.plan_phase_split)
    while len(names) > 1 and body < cfg.plan_phase_min_weeks * len(names):
        dropped = names.pop()          # drop peak first, then build
        fractions.pop()
        warnings.append(
            f"Horizon too short to fit a {dropped} phase; it was dropped.")

    scale = sum(fractions)
    allocation = [max(cfg.plan_phase_min_weeks, int(body * f / scale))
                  for f in fractions]
    allocation[0] = max(cfg.plan_phase_min_weeks,
                        allocation[0] + (body - sum(allocation)))

    phases = [Phase(name, weeks, quality(name))
              for name, weeks in zip(names, allocation) if weeks > 0]
    phases.append(Phase("taper", taper_weeks, quality("taper")))
    return phases, warnings


def weekly_volumes(current_weekly_m, peak_target_m, phases: list[Phase],
                   cfg: AnalysisConfig = DEFAULTS) -> tuple[list[float], list[str]]:
    """Target weekly volume (metres) for each week of the plan."""
    warnings: list[str] = []
    total_weeks = sum(p.weeks for p in phases)
    taper_weeks = sum(p.weeks for p in phases if p.name == "taper")
    ramp_weeks = total_weeks - taper_weeks

    base = max(float(current_weekly_m or 0.0), cfg.plan_min_weekly_m)
    cap = base * cfg.plan_peak_volume_cap_mult
    peak = min(float(peak_target_m), cap) if peak_target_m else cap
    if peak_target_m and float(peak_target_m) > cap:
        warnings.append(
            f"The goal implies a {float(peak_target_m) / 1000:.0f} km peak week; "
            f"capped at {cap / 1000:.0f} km "
            f"({cfg.plan_peak_volume_cap_mult:.1f}x current volume) to keep the "
            "ramp within a safe progression rate.")

    volumes: list[float] = []
    ramp_ref = min(base, peak)
    for index in range(ramp_weeks):
        week_number = index + 1
        if week_number == 1:
            volumes.append(ramp_ref)
            continue
        if week_number % cfg.plan_down_week_every == 0:
            # A recovery week dips, but the ramp resumes from the pre-dip value.
            volumes.append(min(ramp_ref * cfg.plan_down_week_frac, peak))
            continue
        ramp_ref = min(ramp_ref * (1.0 + cfg.plan_max_volume_ramp_pct), peak)
        volumes.append(ramp_ref)

    reached = max(volumes) if volumes else peak
    for fraction in cfg.plan_taper_fracs[:taper_weeks]:
        volumes.append(reached * fraction)
    while len(volumes) < total_weeks:
        volumes.append(reached * cfg.plan_taper_fracs[-1])

    return volumes[:total_weeks], warnings
```

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/python -m pytest tests/analysis/test_periodization.py -q -W error::FutureWarning`
Expected: PASS, 12 passed.

- [ ] **Step 5: Commit**

```bash
git add running_analysis/periodization.py tests/analysis/test_periodization.py
git commit -m "feat: add periodization phases and capped weekly volume ramp"
```

---

### Task 7: `sessions.py` — the session catalogue

Builds one concrete workout from a kind and a target distance. This is where the "use current VDOT, never `profile.vdot`" rule bites: the caller passes the VDOT explicitly, and a test locks in that a stale all-time-best VDOT would produce different (faster) paces.

**Files:**
- Create: `running_analysis/sessions.py`
- Test: `tests/analysis/test_sessions.py`

**Interfaces:**
- Consumes: `config` (Task 1); `goals.easy_pace_s_per_km` (Task 4); existing `zones.pace_zones`, `zones.vo2_at_velocity`, `athlete.AthleteProfile`.
- Produces:
  - `Segment(role: str, reps: int, distance_m: float, duration_s: float, pace_lo_s_per_km: float | None, pace_hi_s_per_km: float | None)`
  - `Session(kind, label, segments: tuple[Segment, ...], distance_m, duration_s, pace_lo_s_per_km, pace_hi_s_per_km, hr_lo, hr_hi, est_trimp, notes)`
  - `build_session(kind, target_m, vdot, profile, cfg=DEFAULTS, mp_tail=False, notes=()) -> Session`
  - `zone_pace(kind, vdot, cfg=DEFAULTS) -> tuple[float | None, float | None]`
  - `hr_for_pace(pace_s_per_km, vdot, profile, cfg=DEFAULTS) -> float | None`
  - `est_trimp(duration_s, hr_lo, hr_hi, profile, cfg=DEFAULTS) -> float | None`
  - `CONTINUOUS_KINDS`, `QUALITY_KINDS`, `ALL_KINDS`, `INTENSITY_ORDER: tuple[str, ...]`

Pace-zone lookups are memoized on VDOT because `zones.pace_zones` runs a `brentq` solve and `week_builder` calls it once per session across many weeks. The memo is safe: `pace_zones` is a pure deterministic function of VDOT.

- [ ] **Step 1: Write the failing tests**

Create `tests/analysis/test_sessions.py`:

```python
import pytest

from running_analysis import sessions, zones
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS

_VDOT = 45.0


def _profile(hr_max=190.0, hr_rest=50.0):
    return AthleteProfile(hr_max=hr_max, hr_rest=hr_rest, vdot=None,
                          hr_zones={}, pace_zones={})


def test_rest_session_is_empty():
    s = sessions.build_session("rest", 0.0, _VDOT, _profile())
    assert s.distance_m == 0.0 and s.duration_s == 0.0
    assert s.segments == ()
    assert s.est_trimp == 0.0


def test_continuous_session_holds_its_target_distance():
    s = sessions.build_session("easy", 8000.0, _VDOT, _profile())
    assert s.distance_m == pytest.approx(8000.0)
    assert len(s.segments) == 1
    assert s.segments[0].role == "work"
    assert s.duration_s == pytest.approx(8000.0 / 1000.0 * ((s.pace_lo_s_per_km + s.pace_hi_s_per_km) / 2))


def test_paces_come_from_the_passed_vdot_not_the_profile():
    # a stale all-time-best profile VDOT must not leak into prescriptions
    stale = AthleteProfile(hr_max=190.0, hr_rest=50.0, vdot=60.0,
                           hr_zones={}, pace_zones={})
    current = sessions.build_session("easy", 8000.0, 45.0, stale)
    fitter = sessions.build_session("easy", 8000.0, 60.0, stale)
    assert current.pace_lo_s_per_km > fitter.pace_lo_s_per_km  # 45 VDOT is slower
    expected_lo, expected_hi = zones.pace_zones(45.0)["E"]
    assert current.pace_lo_s_per_km == pytest.approx(expected_lo)
    assert current.pace_hi_s_per_km == pytest.approx(expected_hi)


def test_zone_mapping_orders_paces_by_intensity():
    easy_lo, _ = sessions.zone_pace("easy", _VDOT)
    thr_lo, _ = sessions.zone_pace("threshold", _VDOT)
    int_lo, _ = sessions.zone_pace("intervals", _VDOT)
    rep_lo, _ = sessions.zone_pace("reps", _VDOT)
    assert easy_lo > thr_lo > int_lo > rep_lo  # sec/km: smaller is faster


def test_recovery_is_the_slow_half_of_easy():
    e_lo, e_hi = sessions.zone_pace("easy", _VDOT)
    r_lo, r_hi = sessions.zone_pace("recovery", _VDOT)
    assert r_hi == pytest.approx(e_hi)
    assert r_lo > e_lo  # recovery starts slower than easy's fast end


def test_zone_pace_is_none_without_a_vdot():
    assert sessions.zone_pace("easy", None) == (None, None)


def test_interval_session_has_warmup_reps_and_cooldown():
    s = sessions.build_session("intervals", 12000.0, _VDOT, _profile())
    roles = [seg.role for seg in s.segments]
    assert roles == ["warmup", "work", "recovery", "cooldown"]
    work = next(seg for seg in s.segments if seg.role == "work")
    assert work.reps >= 1
    assert work.duration_s == pytest.approx(DEFAULTS.plan_interval_rep_min * 60, rel=0.5)


def test_segment_distances_sum_to_the_session_distance():
    for kind in ("easy", "long", "threshold", "intervals", "reps", "marathon_pace"):
        s = sessions.build_session(kind, 12000.0, _VDOT, _profile())
        total = sum(seg.reps * seg.distance_m for seg in s.segments)
        assert total == pytest.approx(s.distance_m), kind
        durations = sum(seg.reps * seg.duration_s for seg in s.segments)
        assert durations == pytest.approx(s.duration_s), kind


def test_hr_for_pace_rises_as_pace_quickens():
    prof = _profile()
    slow = sessions.hr_for_pace(360.0, _VDOT, prof)
    fast = sessions.hr_for_pace(260.0, _VDOT, prof)
    assert prof.hr_rest <= slow < fast <= prof.hr_max


def test_hr_is_none_without_hr_profile_data():
    assert sessions.hr_for_pace(300.0, _VDOT, _profile(None, None)) is None
    s = sessions.build_session("easy", 8000.0, _VDOT, _profile(None, None))
    assert s.hr_lo is None and s.hr_hi is None
    assert s.est_trimp is None


def test_session_hr_range_is_ordered_and_rises_with_intensity():
    prof = _profile()
    easy = sessions.build_session("easy", 8000.0, _VDOT, prof)
    hard = sessions.build_session("intervals", 8000.0, _VDOT, prof)
    assert easy.hr_lo < easy.hr_hi
    assert hard.hr_hi > easy.hr_hi


def test_est_trimp_rises_with_duration_and_intensity():
    prof = _profile()
    short = sessions.build_session("easy", 5000.0, _VDOT, prof)
    long = sessions.build_session("easy", 15000.0, _VDOT, prof)
    assert long.est_trimp > short.est_trimp
    hard = sessions.build_session("threshold", 15000.0, _VDOT, prof)
    assert hard.est_trimp > long.est_trimp


def test_long_run_can_carry_a_marathon_pace_tail():
    plain = sessions.build_session("long", 20000.0, _VDOT, _profile())
    tailed = sessions.build_session("long", 20000.0, _VDOT, _profile(), mp_tail=True)
    assert len(tailed.segments) == 2
    assert tailed.segments[1].distance_m == pytest.approx(
        20000.0 * DEFAULTS.plan_long_mp_frac)
    assert tailed.distance_m == pytest.approx(plain.distance_m)
    assert tailed.duration_s < plain.duration_s  # the tail is run faster


def test_falls_back_to_a_nominal_pace_without_a_vdot():
    s = sessions.build_session("easy", 6000.0, None, _profile())
    assert s.pace_lo_s_per_km is None
    assert s.duration_s == pytest.approx(6.0 * DEFAULTS.plan_fallback_easy_pace_s_per_km)
    assert any("no pace" in n.lower() for n in s.notes)


def test_labels_describe_the_structure():
    assert "min" in sessions.build_session("intervals", 12000.0, _VDOT, _profile()).label
    assert "km" in sessions.build_session("easy", 8000.0, _VDOT, _profile()).label
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/analysis/test_sessions.py -q`
Expected: FAIL with `ImportError: cannot import name 'sessions'`.

- [ ] **Step 3: Write the implementation**

Create `running_analysis/sessions.py`:

```python
"""The session catalogue: one concrete workout from a kind and a target distance.

Paces come from the VDOT the caller passes in -- always the CURRENT fitness VDOT
from race_fitness, never AthleteProfile.vdot (an all-time max that would
prescribe paces the runner cannot hold today).
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from .config import DEFAULTS, AnalysisConfig
from .athlete import AthleteProfile
from . import zones

# Daniels training zone per session kind.
_ZONE_FOR_KIND: dict[str, str] = {
    "recovery": "E", "easy": "E", "long": "E", "marathon_pace": "M",
    "threshold": "T", "intervals": "I", "reps": "R", "checkpoint": "T",
}

CONTINUOUS_KINDS: tuple[str, ...] = ("recovery", "easy", "long", "marathon_pace")
QUALITY_KINDS: tuple[str, ...] = ("threshold", "intervals", "reps", "marathon_pace")
ALL_KINDS: tuple[str, ...] = ("rest",) + CONTINUOUS_KINDS + (
    "threshold", "intervals", "reps", "checkpoint")

# Ascending physiological demand; used to step a session easier or harder.
INTENSITY_ORDER: tuple[str, ...] = (
    "rest", "recovery", "easy", "long", "marathon_pace", "threshold",
    "intervals", "reps",
)

_NO_PACE_NOTE = ("Current fitness unknown, so no pace targets are given; "
                 "run this by duration and perceived effort.")

# pace_zones runs a brentq solve; memoize since week_builder calls it per session.
_PACE_CACHE: dict[float, dict[str, tuple[float, float]]] = {}


def _zones_for(vdot: float) -> dict[str, tuple[float, float]]:
    key = round(float(vdot), 3)
    if key not in _PACE_CACHE:
        _PACE_CACHE[key] = zones.pace_zones(key)
    return _PACE_CACHE[key]


@dataclass(frozen=True)
class Segment:
    role: str            # warmup | work | recovery | cooldown
    reps: int
    distance_m: float
    duration_s: float
    pace_lo_s_per_km: float | None
    pace_hi_s_per_km: float | None


@dataclass(frozen=True)
class Session:
    kind: str
    label: str
    segments: tuple[Segment, ...]
    distance_m: float
    duration_s: float
    pace_lo_s_per_km: float | None
    pace_hi_s_per_km: float | None
    hr_lo: float | None
    hr_hi: float | None
    est_trimp: float | None
    notes: tuple[str, ...] = ()


def zone_pace(kind: str, vdot,
              cfg: AnalysisConfig = DEFAULTS) -> tuple[float | None, float | None]:
    """(fast, slow) pace bounds in sec/km for a session kind, or (None, None)."""
    zone = _ZONE_FOR_KIND.get(kind)
    if vdot is None or zone is None:
        return None, None
    lo, hi = _zones_for(float(vdot))[zone]
    if kind == "recovery":
        return (lo + hi) / 2.0, hi       # the slow half of E
    return lo, hi


def _mid(lo, hi, cfg: AnalysisConfig) -> float:
    if lo is None or hi is None:
        return cfg.plan_fallback_easy_pace_s_per_km
    return (lo + hi) / 2.0


def hr_for_pace(pace_s_per_km, vdot, profile: AthleteProfile,
                cfg: AnalysisConfig = DEFAULTS) -> float | None:
    """Expected HR at a pace, via %HRR = %VO2R (Swain & Leutholtz 1997)."""
    if pace_s_per_km is None or vdot is None:
        return None
    if profile.hr_max is None or profile.hr_rest is None:
        return None
    rest = cfg.goal_vo2_rest
    if float(vdot) <= rest:
        return None
    velocity = 60000.0 / float(pace_s_per_km)  # m/min
    pct = (zones.vo2_at_velocity(velocity) - rest) / (float(vdot) - rest)
    pct = min(max(pct, 0.0), 1.0)
    return profile.hr_rest + pct * (profile.hr_max - profile.hr_rest)


def est_trimp(duration_s, hr_lo, hr_hi, profile: AthleteProfile,
              cfg: AnalysisConfig = DEFAULTS) -> float | None:
    """Banister TRIMP for a planned session, comparable with load.trimp_from_stream."""
    if hr_lo is None or hr_hi is None:
        return None
    if profile.hr_max is None or profile.hr_rest is None:
        return None
    reserve = profile.hr_max - profile.hr_rest
    if reserve <= 0:
        return None
    fraction = min(max((((hr_lo + hr_hi) / 2.0) - profile.hr_rest) / reserve, 0.0), 1.0)
    a, b = (0.86, 1.67) if cfg.sex.upper() == "F" else (cfg.trimp_a, cfg.trimp_b)
    return float(duration_s / 60.0 * fraction * a * math.exp(b * fraction))


def _rep_and_recovery_seconds(kind: str, cfg: AnalysisConfig) -> tuple[float, float]:
    if kind == "threshold":
        return cfg.plan_threshold_rep_min * 60.0, cfg.plan_threshold_recovery_s
    if kind == "intervals":
        rep = cfg.plan_interval_rep_min * 60.0
        return rep, rep * cfg.plan_interval_recovery_ratio
    rep = cfg.plan_rep_seconds  # "reps"
    return rep, rep * cfg.plan_rep_recovery_ratio


def _continuous_segments(kind, target_m, vdot, cfg, mp_tail):
    pace_lo, pace_hi = zone_pace(kind, vdot, cfg)
    pace_mid = _mid(pace_lo, pace_hi, cfg)

    if not (mp_tail and kind == "long"):
        duration = target_m / 1000.0 * pace_mid
        return (Segment("work", 1, target_m, duration, pace_lo, pace_hi),)

    tail_m = target_m * cfg.plan_long_mp_frac
    head_m = target_m - tail_m
    mp_lo, mp_hi = zone_pace("marathon_pace", vdot, cfg)
    mp_mid = _mid(mp_lo, mp_hi, cfg)
    return (
        Segment("work", 1, head_m, head_m / 1000.0 * pace_mid, pace_lo, pace_hi),
        Segment("work", 1, tail_m, tail_m / 1000.0 * mp_mid, mp_lo, mp_hi),
    )


def _interval_segments(kind, target_m, vdot, cfg):
    pace_lo, pace_hi = zone_pace(kind, vdot, cfg)
    easy_lo, easy_hi = zone_pace("easy", vdot, cfg)
    work_mid = _mid(pace_lo, pace_hi, cfg)
    easy_mid = _mid(easy_lo, easy_hi, cfg)

    warm_m = min(target_m * cfg.plan_warmup_frac, target_m / 3.0)
    cool_m = warm_m
    work_budget_m = max(target_m - warm_m - cool_m, cfg.plan_min_work_m)

    rep_s, recovery_s = _rep_and_recovery_seconds(kind, cfg)
    nominal_rep_m = rep_s / work_mid * 1000.0
    recovery_m = recovery_s / easy_mid * 1000.0
    reps = max(1, int(round(work_budget_m / (nominal_rep_m + recovery_m))))
    rep_m = nominal_rep_m
    rep_duration = rep_m / 1000.0 * work_mid

    return (
        Segment("warmup", 1, warm_m, warm_m / 1000.0 * easy_mid, easy_lo, easy_hi),
        Segment("work", reps, rep_m, rep_duration, pace_lo, pace_hi),
        Segment("recovery", max(reps - 1, 0), recovery_m, recovery_s, easy_lo, easy_hi),
        Segment("cooldown", 1, cool_m, cool_m / 1000.0 * easy_mid, easy_lo, easy_hi),
    )


def _label(kind: str, segments, distance_m, cfg) -> str:
    if kind == "rest":
        return "Rest"
    pretty = kind.replace("_", " ").title()
    if kind in CONTINUOUS_KINDS or kind == "checkpoint":
        return f"{pretty} {distance_m / 1000:.1f} km"
    work = next(seg for seg in segments if seg.role == "work")
    return f"{pretty} {work.reps} x {work.duration_s / 60:.0f} min"


def build_session(kind: str, target_m: float, vdot, profile: AthleteProfile,
                  cfg: AnalysisConfig = DEFAULTS, mp_tail: bool = False,
                  notes: tuple[str, ...] = ()) -> Session:
    """One concrete session of `kind` sized to about `target_m` metres."""
    if kind == "rest":
        return Session("rest", "Rest", (), 0.0, 0.0, None, None, None, None,
                       0.0, notes)

    if kind in CONTINUOUS_KINDS or kind == "checkpoint":
        segments = _continuous_segments(kind, target_m, vdot, cfg, mp_tail)
    else:
        segments = _interval_segments(kind, target_m, vdot, cfg)

    distance_m = sum(seg.reps * seg.distance_m for seg in segments)
    duration_s = sum(seg.reps * seg.duration_s for seg in segments)

    pace_lo, pace_hi = zone_pace(kind, vdot, cfg)
    # A faster pace (smaller sec/km) costs a higher HR, so the bounds cross over.
    hr_hi = hr_for_pace(pace_lo, vdot, profile, cfg)
    hr_lo = hr_for_pace(pace_hi, vdot, profile, cfg)

    if vdot is None:
        notes = notes + (_NO_PACE_NOTE,)

    return Session(
        kind=kind,
        label=_label(kind, segments, distance_m, cfg),
        segments=segments,
        distance_m=distance_m,
        duration_s=duration_s,
        pace_lo_s_per_km=pace_lo,
        pace_hi_s_per_km=pace_hi,
        hr_lo=hr_lo,
        hr_hi=hr_hi,
        est_trimp=est_trimp(duration_s, hr_lo, hr_hi, profile, cfg),
        notes=notes,
    )
```

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/python -m pytest tests/analysis/test_sessions.py -q -W error::FutureWarning`
Expected: PASS, 15 passed.

If `test_segment_distances_sum_to_the_session_distance` fails for an interval
kind, the cause is `_interval_segments` computing `distance_m` from the nominal
rep length while the session total is the sum of segments — the implementation
above derives `distance_m` from the segments, so the totals agree by
construction. Do not "fix" it by forcing `distance_m = target_m`; interval
sessions land near, not exactly on, their target distance.

- [ ] **Step 5: Commit**

```bash
git add running_analysis/sessions.py tests/analysis/test_sessions.py
git commit -m "feat: add session catalogue with paces, HR ranges and planned TRIMP"
```

---

### Task 8: `week_builder.py` — place sessions onto real days

The most rule-dense module. Placement order matters: long run first (it claims the biggest time budget), then quality sessions spaced apart, then easy volume fills what remains.

**Files:**
- Create: `running_analysis/week_builder.py`
- Test: `tests/analysis/test_week_builder.py`

**Interfaces:**
- Consumes: `plan_spec.Constraints`, `plan_spec.WEEKDAYS` (Task 3); `periodization.Phase` (Task 6); `sessions.build_session`, `sessions.Session`, `sessions.QUALITY_KINDS` (Task 7); `config` (Task 1).
- Produces:
  - `PlannedDay(date: str, weekday: str, session: Session | None, is_blackout: bool)`
  - `Week(index: int, phase_name: str, start_date: str, days: tuple[PlannedDay, ...], volume_m: float, quality_count: int, warnings: tuple[str, ...])`
  - `build_week(index, phase, volume_m, emphasis, constraints, vdot, profile, week_start: datetime.date, blackouts: frozenset[date], cfg=DEFAULTS, mp_tail=False) -> Week`
  - `week_start_for(today) -> datetime.date` (the Monday of `today`'s week)

- [ ] **Step 1: Write the failing tests**

Create `tests/analysis/test_week_builder.py`:

```python
from datetime import date, timedelta

import pytest

from running_analysis import week_builder
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS
from running_analysis.periodization import Phase
from running_analysis.plan_spec import Constraints

_MONDAY = date(2026, 7, 27)
_VDOT = 45.0
_EMPHASIS = {"easy": 0.40, "long": 0.20, "threshold": 0.20,
             "intervals": 0.15, "reps": 0.03, "marathon_pace": 0.02}


def _profile():
    return AthleteProfile(hr_max=190.0, hr_rest=50.0, vdot=None,
                          hr_zones={}, pace_zones={})


def _constraints(**kwargs):
    base = dict(days_per_week=4,
                preferred_days=("Tue", "Thu", "Sat", "Sun"),
                minutes_available={"Tue": 60.0, "Thu": 60.0, "Sat": 150.0, "Sun": 90.0},
                blackouts=())
    base.update(kwargs)
    return Constraints(**base)


def _build(volume_m=40000.0, phase=Phase("build", 4, 2), constraints=None,
           blackouts=frozenset(), vdot=_VDOT):
    return week_builder.build_week(
        1, phase, volume_m, _EMPHASIS, constraints or _constraints(),
        vdot, _profile(), _MONDAY, blackouts)


def _sessions_of(week):
    return [d for d in week.days if d.session is not None and d.session.kind != "rest"]


def test_week_start_for_returns_the_monday_of_that_week():
    assert week_builder.week_start_for("2026-07-25") == date(2026, 7, 20)  # a Saturday
    assert week_builder.week_start_for("2026-07-27") == date(2026, 7, 27)  # a Monday


def test_week_covers_seven_days_and_only_runs_on_preferred_days():
    week = _build()
    assert len(week.days) == 7
    running_days = {d.weekday for d in _sessions_of(week)}
    assert running_days <= {"Tue", "Thu", "Sat", "Sun"}
    assert len(running_days) <= 4


def test_long_run_lands_on_the_day_with_the_most_time():
    week = _build()
    longest = max(_sessions_of(week), key=lambda d: d.session.distance_m)
    assert longest.weekday == "Sat"  # 150 minutes available
    assert longest.session.kind == "long"


def test_long_run_respects_the_max_fraction_of_weekly_volume():
    week = _build(volume_m=40000.0)
    long_day = next(d for d in _sessions_of(week) if d.session.kind == "long")
    assert long_day.session.distance_m <= 40000.0 * DEFAULTS.plan_long_run_max_frac + 1e-6


def test_quality_sessions_are_spaced_and_counted():
    week = _build(phase=Phase("build", 4, 2))
    quality = [d for d in _sessions_of(week)
               if d.session.kind in ("threshold", "intervals", "reps")]
    assert week.quality_count == len(quality) == 2
    days = sorted(date.fromisoformat(d.date) for d in quality)
    for earlier, later in zip(days, days[1:]):
        assert (later - earlier).days >= DEFAULTS.plan_quality_hard_gap_days


def test_quality_sessions_are_spaced_from_the_long_run_too():
    week = _build(phase=Phase("peak", 4, 2))
    long_day = date.fromisoformat(
        next(d.date for d in _sessions_of(week) if d.session.kind == "long"))
    for day in _sessions_of(week):
        if day.session.kind in ("threshold", "intervals", "reps"):
            assert abs((date.fromisoformat(day.date) - long_day).days) >= \
                DEFAULTS.plan_quality_hard_gap_days


def test_quality_kinds_are_drawn_by_descending_emphasis():
    week = _build(phase=Phase("build", 4, 2))
    kinds = {d.session.kind for d in _sessions_of(week)}
    assert "threshold" in kinds       # highest-weighted quality category
    assert "reps" not in kinds        # lowest-weighted, not reached at 2/week


def test_unsatisfiable_spacing_drops_a_session_and_warns():
    tight = _constraints(days_per_week=2, preferred_days=("Sat", "Sun"),
                        minutes_available={"Sat": 120.0, "Sun": 90.0})
    week = _build(phase=Phase("peak", 4, 3), constraints=tight)
    assert week.quality_count < 3
    assert any("spacing" in w for w in week.warnings)


def test_weekly_volume_lands_within_tolerance_when_budgets_allow():
    week = _build(volume_m=40000.0)
    total = sum(d.session.distance_m for d in _sessions_of(week))
    assert total == pytest.approx(40000.0, rel=DEFAULTS.plan_volume_tolerance_frac)


def test_easy_volume_share_is_preserved():
    week = _build(volume_m=40000.0, phase=Phase("peak", 4, 3))
    runs = _sessions_of(week)
    total = sum(d.session.distance_m for d in runs)
    quality = sum(d.session.distance_m for d in runs
                  if d.session.kind in ("threshold", "intervals", "reps"))
    assert (total - quality) / total >= DEFAULTS.plan_easy_volume_frac - 0.01


def test_sessions_are_shrunk_to_fit_the_daily_time_budget():
    cramped = _constraints(minutes_available={"Tue": 25.0, "Thu": 25.0,
                                              "Sat": 30.0, "Sun": 25.0})
    week = _build(volume_m=60000.0, constraints=cramped)
    for day in _sessions_of(week):
        budget_s = cramped.minutes_available[day.weekday] * 60.0
        assert day.session.duration_s <= budget_s + 1.0
    assert any("time budget" in w for w in week.warnings)


def test_days_below_the_minimum_session_length_are_unavailable():
    week = _build(constraints=_constraints(
        minutes_available={"Tue": 5.0, "Thu": 60.0, "Sat": 150.0, "Sun": 90.0}))
    assert "Tue" not in {d.weekday for d in _sessions_of(week)}


def test_blackout_days_become_rest():
    blackout = frozenset({date(2026, 7, 28)})  # the Tuesday
    week = _build(blackouts=blackout)
    tuesday = next(d for d in week.days if d.weekday == "Tue")
    assert tuesday.is_blackout is True
    assert tuesday.session is None


def test_fully_blacked_out_week_has_no_volume_and_warns():
    whole_week = frozenset(date(2026, 7, 27) + timedelta(days=i) for i in range(7))
    week = _build(blackouts=whole_week)
    assert week.volume_m == 0.0
    assert _sessions_of(week) == []
    assert any("No available days" in w for w in week.warnings)


def test_recovery_follows_a_quality_day_when_days_are_adjacent():
    back_to_back = _constraints(days_per_week=4,
                               preferred_days=("Mon", "Tue", "Wed", "Sat"),
                               minutes_available={"Mon": 60.0, "Tue": 60.0,
                                                  "Wed": 60.0, "Sat": 150.0})
    week = _build(constraints=back_to_back, phase=Phase("base", 4, 1))
    by_day = {d.weekday: d.session.kind for d in _sessions_of(week)}
    hard_days = [d for d, k in by_day.items()
                 if k in ("threshold", "intervals", "reps")]
    assert hard_days  # at least one quality session was placed
    order = ["Mon", "Tue", "Wed", "Sat"]
    for hard in hard_days:
        idx = order.index(hard)
        if idx + 1 < len(order) and order[idx + 1] in by_day:
            assert by_day[order[idx + 1]] in ("recovery", "easy", "long")


def test_no_vdot_still_produces_a_week():
    week = _build(vdot=None)
    assert _sessions_of(week)
    assert all(d.session.pace_lo_s_per_km is None for d in _sessions_of(week))
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/analysis/test_week_builder.py -q`
Expected: FAIL with `ImportError: cannot import name 'week_builder'`.

- [ ] **Step 3: Write the implementation**

Create `running_analysis/week_builder.py`:

```python
"""Fit one week's sessions onto the runner's actual available days.

Placement order matters: the long run claims the biggest time budget first, then
quality sessions are spaced apart from each other and from the long run, then
easy volume fills what is left.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from .config import DEFAULTS, AnalysisConfig
from .athlete import AthleteProfile
from .periodization import Phase
from .plan_spec import Constraints, WEEKDAYS
from . import sessions as sessions_mod

_QUALITY_KINDS: tuple[str, ...] = ("threshold", "intervals", "reps")


@dataclass(frozen=True)
class PlannedDay:
    date: str
    weekday: str
    session: sessions_mod.Session | None
    is_blackout: bool


@dataclass(frozen=True)
class Week:
    index: int
    phase_name: str
    start_date: str
    days: tuple[PlannedDay, ...]
    volume_m: float
    quality_count: int
    warnings: tuple[str, ...]


def week_start_for(today) -> date:
    """The Monday of the week containing `today`, so weeks are stable across runs."""
    day = date.fromisoformat(str(today))
    return day - timedelta(days=day.weekday())


def _available_days(week_start: date, constraints: Constraints,
                    blackouts: frozenset, cfg: AnalysisConfig):
    """[(date, weekday, minutes)] for days the runner can actually train on."""
    preferred = set(constraints.preferred_days) or set(
        WEEKDAYS[: constraints.days_per_week])
    out = []
    for offset in range(7):
        day = week_start + timedelta(days=offset)
        weekday = WEEKDAYS[day.weekday()]
        if weekday not in preferred or day in blackouts:
            continue
        minutes = constraints.minutes_available.get(
            weekday, cfg.plan_default_session_min)
        if minutes < cfg.plan_min_session_min:
            continue
        out.append((day, weekday, float(minutes)))
    return out[: constraints.days_per_week]


def _quality_kinds_for(emphasis: dict, count: int) -> list[str]:
    ranked = sorted(_QUALITY_KINDS, key=lambda k: emphasis.get(k, 0.0), reverse=True)
    return [k for k in ranked if emphasis.get(k, 0.0) > 0][:count]


def _spaced_days(candidates, anchors: list[date], count: int,
                 cfg: AnalysisConfig) -> list:
    """Greedily pick `count` candidates >= the hard-day gap from anchors/each other."""
    gap = cfg.plan_quality_hard_gap_days
    chosen: list = []
    taken = list(anchors)
    for entry in candidates:
        if len(chosen) >= count:
            break
        day = entry[0]
        if all(abs((day - other).days) >= gap for other in taken):
            chosen.append(entry)
            taken.append(day)
    return chosen


def _fit_to_budget(kind, target_m, minutes, vdot, profile, cfg, mp_tail=False):
    """Build a session, shrinking it if it overruns the day's time budget."""
    session = sessions_mod.build_session(kind, target_m, vdot, profile, cfg,
                                         mp_tail=mp_tail)
    budget_s = minutes * 60.0
    if session.duration_s <= budget_s or session.duration_s <= 0:
        return session, None
    scaled_m = max(target_m * (budget_s / session.duration_s), 0.0)
    shrunk = sessions_mod.build_session(kind, scaled_m, vdot, profile, cfg,
                                       mp_tail=mp_tail)
    warning = (f"{kind} shrunk from {target_m / 1000:.1f} km to "
               f"{shrunk.distance_m / 1000:.1f} km to fit the "
               f"{minutes:.0f}-minute time budget.")
    return shrunk, warning


def build_week(index: int, phase: Phase, volume_m: float, emphasis: dict,
               constraints: Constraints, vdot, profile: AthleteProfile,
               week_start: date, blackouts: frozenset,
               cfg: AnalysisConfig = DEFAULTS, mp_tail: bool = False) -> Week:
    warnings: list[str] = []
    available = _available_days(week_start, constraints, blackouts, cfg)

    # Skeleton of seven rest/blackout days, filled in below.
    slots: dict[date, PlannedDay] = {}
    for offset in range(7):
        day = week_start + timedelta(days=offset)
        slots[day] = PlannedDay(str(day), WEEKDAYS[day.weekday()], None,
                                day in blackouts)

    if not available:
        warnings.append("No available days this week (blackout, or no preferred "
                        "day has enough time); treating it as a rest week.")
        return Week(index, phase.name, str(week_start),
                    tuple(slots[k] for k in sorted(slots)), 0.0, 0,
                    tuple(warnings))

    assigned: dict[date, tuple[str, float]] = {}

    # 1. Long run on the day with the most time available.
    long_entry = max(available, key=lambda e: (e[2], e[0]))
    long_target = volume_m * cfg.plan_long_run_max_frac
    assigned[long_entry[0]] = ("long", long_target)

    # 2. Quality sessions, spaced from each other and from the long run.
    wanted = _quality_kinds_for(emphasis, phase.quality_per_week)
    candidates = [e for e in available if e[0] != long_entry[0]]
    quality_slots = _spaced_days(candidates, [long_entry[0]], len(wanted), cfg)
    if len(quality_slots) < len(wanted):
        dropped = wanted[len(quality_slots):]
        warnings.append(
            f"Available days cannot satisfy the "
            f"{cfg.plan_quality_hard_gap_days}-day hard-session spacing; dropped "
            f"{', '.join(dropped)} this week.")
        wanted = wanted[: len(quality_slots)]

    # Quality volume is bounded so the easy share stays >= the configured floor.
    quality_budget = volume_m * (1.0 - cfg.plan_easy_volume_frac)
    per_quality = quality_budget / len(wanted) if wanted else 0.0
    for kind, entry in zip(wanted, quality_slots):
        assigned[entry[0]] = (kind, per_quality)

    # 3. Remaining volume as easy running, or recovery the day after a hard day.
    remaining_days = [e for e in available if e[0] not in assigned]
    used = sum(target for _, target in assigned.values())
    leftover = max(volume_m - used, 0.0)
    if remaining_days:
        share = leftover / len(remaining_days)
        hard_days = {long_entry[0], *(e[0] for e in quality_slots)}
        for entry in remaining_days:
            follows_hard = (entry[0] - timedelta(days=1)) in hard_days
            assigned[entry[0]] = ("recovery" if follows_hard else "easy", share)

    # 4. Build each session, shrinking any that overruns its day.
    minutes_by_day = {e[0]: e[2] for e in available}
    quality_count = 0
    volume_total = 0.0
    for day, (kind, target_m) in assigned.items():
        session, warning = _fit_to_budget(
            kind, target_m, minutes_by_day[day], vdot, profile, cfg,
            mp_tail=(mp_tail and kind == "long"))
        if warning:
            warnings.append(warning)
        if kind in _QUALITY_KINDS:
            quality_count += 1
        volume_total += session.distance_m
        slots[day] = PlannedDay(str(day), WEEKDAYS[day.weekday()], session,
                                day in blackouts)

    return Week(index, phase.name, str(week_start),
                tuple(slots[k] for k in sorted(slots)),
                volume_total, quality_count, tuple(warnings))
```

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/python -m pytest tests/analysis/test_week_builder.py -q -W error::FutureWarning`
Expected: PASS, 17 passed.

Two failures are plausible and have specific fixes:
- `test_weekly_volume_lands_within_tolerance_when_budgets_allow` — interval
  sessions land near, not exactly on, their target metres, so the week total can
  drift. If it drifts beyond 5 %, distribute the shortfall across the easy days
  in step 3 by computing `leftover` *after* building the quality sessions rather
  than from their targets. Do not widen the test tolerance.
- `test_quality_kinds_are_drawn_by_descending_emphasis` — check
  `_quality_kinds_for` sorts descending and that `marathon_pace` is excluded from
  `_QUALITY_KINDS` (it is an easy-adjacent continuous session, not a hard day).

- [ ] **Step 5: Commit**

```bash
git add running_analysis/week_builder.py tests/analysis/test_week_builder.py
git commit -m "feat: place weekly sessions onto available days within time budgets"
```

---

### Task 9: `readiness.py` — the composite readiness score

Wellness components are z-scored against a trailing baseline; the two training-state components use absolute scales because they measure recovery windows, not deviations from normal. When factor attribution is available, the *wellness* weights are rescaled by this runner's own measured importances.

**Files:**
- Create: `running_analysis/readiness.py`
- Test: `tests/analysis/test_readiness.py`

**Interfaces:**
- Consumes: `config` (Task 1); existing `load.acwr_series`, `factors.FactorResult`. Takes DataFrames/Series; reads no files.
- Produces:
  - `Component(name: str, value: float | None, baseline: float | None, score: float, weight: float)`
  - `Readiness(score: float | None, band: str, components: tuple[Component, ...], weights_mode: str, notes: tuple[str, ...])`
  - `readiness_score(wellness, daily_load, today, activities=None, profile=None, attribution=None, cfg=DEFAULTS) -> Readiness`
  - `BANDS: tuple[str, ...]` = `("red", "amber", "green", "unknown")`

- [ ] **Step 1: Write the failing tests**

Create `tests/analysis/test_readiness.py`:

```python
import numpy as np
import pandas as pd
import pytest

from running_analysis import readiness
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS
from running_analysis.factors import FactorResult

_TODAY = "2026-07-25"


def _wellness(overrides=None, days=60):
    """A flat baseline of average days, with `overrides` applied to the last day."""
    dates = pd.date_range(end=pd.Timestamp(_TODAY), periods=days, freq="D")
    frame = pd.DataFrame({
        "date": dates,
        "hrv_avg_ms": 60.0,
        "sleep_score": 75.0,
        "resting_hr": 50.0,
        "body_battery_high": 80.0,
        "avg_stress": 30.0,
        "hrv_status": "balanced",
    })
    # jitter so the baseline has a non-zero standard deviation
    rng = np.random.default_rng(0)
    for col in ("hrv_avg_ms", "sleep_score", "resting_hr", "body_battery_high", "avg_stress"):
        frame[col] = frame[col] + rng.normal(0, 3.0, len(frame))
    if overrides:
        for col, value in overrides.items():
            frame.loc[frame.index[-1], col] = value
    return frame


def _daily_load(value=50.0, days=60):
    idx = pd.date_range(end=pd.Timestamp(_TODAY), periods=days, freq="D")
    return pd.Series(value, index=idx, dtype=float)


def _profile():
    return AthleteProfile(hr_max=190.0, hr_rest=50.0, vdot=None,
                          hr_zones={}, pace_zones={})


def _score(overrides=None, **kwargs):
    return readiness.readiness_score(
        _wellness(overrides), _daily_load(), _TODAY, profile=_profile(), **kwargs)


def test_score_is_between_zero_and_one_with_a_band():
    result = _score()
    assert 0.0 <= result.score <= 1.0
    assert result.band in readiness.BANDS
    assert result.weights_mode == "default"


def test_better_sleep_raises_the_score():
    poor = _score({"sleep_score": 40.0}).score
    good = _score({"sleep_score": 95.0}).score
    assert good > poor


def test_higher_hrv_raises_the_score():
    assert _score({"hrv_avg_ms": 90.0}).score > _score({"hrv_avg_ms": 35.0}).score


def test_elevated_resting_hr_lowers_the_score():
    # resting HR is sign-flipped: higher is worse
    assert _score({"resting_hr": 62.0}).score < _score({"resting_hr": 44.0}).score


def test_higher_stress_lowers_the_score():
    assert _score({"avg_stress": 80.0}).score < _score({"avg_stress": 12.0}).score


def test_acwr_component_peaks_inside_the_sweet_spot():
    def acwr_score(series):
        result = readiness.readiness_score(_wellness(), series, _TODAY, profile=_profile())
        return next(c.score for c in result.components if c.name == "acwr")

    steady = _daily_load(50.0)
    spiking = pd.concat([_daily_load(20.0, 50), _daily_load(300.0, 10)])
    spiking.index = pd.date_range(end=pd.Timestamp(_TODAY), periods=60, freq="D")
    assert acwr_score(steady) > acwr_score(spiking)


def test_days_since_hard_ramps_up_to_full_recovery():
    hard_today = pd.DataFrame({
        "start_time_local": [pd.Timestamp(_TODAY)], "distance_m": [10000.0],
        "avg_hr": [180.0],
    })
    long_ago = pd.DataFrame({
        "start_time_local": [pd.Timestamp(_TODAY) - pd.Timedelta(days=10)],
        "distance_m": [10000.0], "avg_hr": [180.0],
    })

    def gap_score(activities):
        result = readiness.readiness_score(
            _wellness(), _daily_load(), _TODAY, activities=activities,
            profile=_profile())
        return next(c.score for c in result.components if c.name == "days_since_hard")

    assert gap_score(hard_today) < gap_score(long_ago)
    assert gap_score(long_ago) == pytest.approx(1.0)


def test_missing_components_renormalize_the_remaining_weights():
    partial = _wellness().drop(columns=["hrv_avg_ms", "hrv_status", "body_battery_high"])
    result = readiness.readiness_score(partial, _daily_load(), _TODAY, profile=_profile())
    present = [c for c in result.components if c.value is not None]
    assert sum(c.weight for c in present) == pytest.approx(1.0)
    assert 0.0 <= result.score <= 1.0


def test_no_data_yields_unknown():
    result = readiness.readiness_score(
        pd.DataFrame(columns=["date"]), pd.Series(dtype=float), _TODAY)
    assert result.score is None
    assert result.band == "unknown"
    assert result.notes


def test_hrv_status_is_used_when_the_numeric_field_is_blank():
    frame = _wellness()
    frame["hrv_avg_ms"] = np.nan
    frame.loc[frame.index[-1], "hrv_status"] = "low"
    low = readiness.readiness_score(frame, _daily_load(), _TODAY, profile=_profile())
    hrv = next(c for c in low.components if c.name == "hrv")
    assert hrv.score == pytest.approx(DEFAULTS.ready_hrv_status_scores["low"])


def test_bands_follow_the_configured_thresholds():
    assert readiness.band_for(0.9) == "green"
    assert readiness.band_for(0.5) == "amber"
    assert readiness.band_for(0.1) == "red"
    assert readiness.band_for(None) == "unknown"


def test_attribution_personalizes_only_the_wellness_weights():
    attribution = FactorResult(
        importances=pd.DataFrame({
            "feature": ["sleep_score", "resting_hr", "hrv_avg_ms",
                        "body_battery_high", "avg_stress"],
            "coef": [0.5, -0.2, 0.1, 0.0, 0.0],
            "perm_importance": [0.9, 0.05, 0.05, 0.0, 0.0],
        }),
        cv_r2_mean=0.2, cv_r2_std=0.05, dropped_collinear=[], caveat="test")
    result = _score(attribution=attribution)
    assert result.weights_mode == "personalized"
    weights = {c.name: c.weight for c in result.components}
    # sleep dominated the attribution, so it must outrank its default share
    assert weights["sleep"] > DEFAULTS.ready_weights["sleep"]
    # training-state weights are never personalized
    default_state = DEFAULTS.ready_weights["acwr"] + DEFAULTS.ready_weights["days_since_hard"]
    assert weights["acwr"] + weights["days_since_hard"] == pytest.approx(default_state)


def test_blend_of_zero_reproduces_the_default_weights():
    from dataclasses import replace
    attribution = FactorResult(
        importances=pd.DataFrame({"feature": ["sleep_score"], "coef": [1.0],
                                  "perm_importance": [1.0]}),
        cv_r2_mean=0.2, cv_r2_std=0.05, dropped_collinear=[], caveat="test")
    cfg = replace(DEFAULTS, ready_personalize_blend=0.0)
    result = readiness.readiness_score(
        _wellness(), _daily_load(), _TODAY, profile=_profile(),
        attribution=attribution, cfg=cfg)
    weights = {c.name: c.weight for c in result.components}
    assert weights["sleep"] == pytest.approx(DEFAULTS.ready_weights["sleep"])


def test_attribution_with_no_useful_importance_falls_back_to_defaults():
    attribution = FactorResult(
        importances=pd.DataFrame({"feature": ["something_else"], "coef": [0.0],
                                  "perm_importance": [0.0]}),
        cv_r2_mean=0.0, cv_r2_std=0.0, dropped_collinear=[], caveat="test")
    assert _score(attribution=attribution).weights_mode == "default"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/analysis/test_readiness.py -q`
Expected: FAIL with `ImportError: cannot import name 'readiness'`.

- [ ] **Step 3: Write the implementation**

Create `running_analysis/readiness.py`:

```python
"""Composite daily readiness: should today's session be as planned, easier, harder?

Wellness components are z-scored against a trailing baseline. The two
training-state components use absolute scales instead -- they measure recovery
windows, not deviations from a personal normal. When factor attribution is
available, the wellness weights are rescaled by this runner's own measured
importances, blended with the defaults so a noisy small-n fit cannot take over.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import DEFAULTS, AnalysisConfig
from . import load as load_mod

BANDS: tuple[str, ...] = ("red", "amber", "green", "unknown")

# (component name, wellness column, sign) -- sign -1 means lower is better.
_WELLNESS_SPECS: tuple[tuple[str, str, int], ...] = (
    ("hrv", "hrv_avg_ms", +1),
    ("sleep", "sleep_score", +1),
    ("resting_hr", "resting_hr", -1),
    ("body_battery", "body_battery_high", +1),
    ("stress", "avg_stress", -1),
)
_WELLNESS_NAMES: tuple[str, ...] = tuple(name for name, _, _ in _WELLNESS_SPECS)
_STATE_NAMES: tuple[str, ...] = ("acwr", "days_since_hard")


@dataclass(frozen=True)
class Component:
    name: str
    value: float | None
    baseline: float | None
    score: float
    weight: float


@dataclass(frozen=True)
class Readiness:
    score: float | None
    band: str
    components: tuple[Component, ...]
    weights_mode: str
    notes: tuple[str, ...] = ()


def band_for(score, cfg: AnalysisConfig = DEFAULTS) -> str:
    if score is None:
        return "unknown"
    if score >= cfg.ready_green_threshold:
        return "green"
    if score < cfg.ready_red_threshold:
        return "red"
    return "amber"


def _z_to_unit(z: float, cfg: AnalysisConfig) -> float:
    clipped = float(np.clip(z, -cfg.ready_z_clip, cfg.ready_z_clip))
    return 0.5 + 0.5 * (clipped / cfg.ready_z_clip)


def _wellness_window(wellness: pd.DataFrame, today, cfg: AnalysisConfig):
    if wellness is None or wellness.empty or "date" not in wellness:
        return None
    dates = pd.to_datetime(wellness["date"], errors="coerce")
    end = pd.Timestamp(today).normalize()
    start = end - pd.Timedelta(days=cfg.ready_baseline_days)
    window = wellness[dates.notna() & (dates >= start) & (dates <= end)]
    return None if window.empty else window


def _wellness_components(window, cfg: AnalysisConfig) -> list[Component]:
    out: list[Component] = []
    for name, column, sign in _WELLNESS_SPECS:
        if window is None or column not in window:
            out.append(Component(name, None, None, 0.0, 0.0))
            continue
        series = pd.to_numeric(window[column], errors="coerce").dropna()
        if series.empty:
            out.append(Component(name, None, None, 0.0, 0.0))
            continue
        latest = float(series.iloc[-1])
        baseline = float(series.mean())
        spread = float(series.std(ddof=0))
        z = 0.0 if spread <= 0 else sign * (latest - baseline) / spread
        out.append(Component(name, latest, baseline, _z_to_unit(z, cfg), 0.0))
    return out


def _hrv_from_status(window, cfg: AnalysisConfig) -> float | None:
    if window is None or "hrv_status" not in window:
        return None
    statuses = window["hrv_status"].dropna()
    if statuses.empty:
        return None
    return cfg.ready_hrv_status_scores.get(str(statuses.iloc[-1]).strip().lower())


def _acwr_component(daily_load, cfg: AnalysisConfig) -> Component:
    if daily_load is None or len(daily_load) == 0:
        return Component("acwr", None, None, 0.0, 0.0)
    latest = load_mod.acwr_series(daily_load, cfg)["acwr"].dropna()
    if latest.empty:
        return Component("acwr", None, None, 0.0, 0.0)
    value = float(latest.iloc[-1])
    if cfg.acwr_sweet_low <= value <= cfg.acwr_sweet_high:
        score = 1.0
    else:
        distance = (cfg.acwr_sweet_low - value if value < cfg.acwr_sweet_low
                    else value - cfg.acwr_sweet_high)
        score = float(max(0.0, 1.0 - distance / cfg.ready_acwr_decay_width))
    midpoint = (cfg.acwr_sweet_low + cfg.acwr_sweet_high) / 2.0
    return Component("acwr", value, midpoint, score, 0.0)


def _days_since_hard(activities, today, profile, cfg: AnalysisConfig) -> Component:
    if activities is None or activities.empty:
        return Component("days_since_hard", None, None, 0.0, 0.0)
    if profile is None or profile.hr_max is None or profile.hr_rest is None:
        return Component("days_since_hard", None, None, 0.0, 0.0)
    reserve = profile.hr_max - profile.hr_rest
    if reserve <= 0 or "avg_hr" not in activities:
        return Component("days_since_hard", None, None, 0.0, 0.0)

    stamps = pd.to_datetime(activities["start_time_local"], errors="coerce")
    hr = pd.to_numeric(activities["avg_hr"], errors="coerce")
    fraction = (hr - profile.hr_rest) / reserve
    hard = stamps[stamps.notna() & fraction.notna()
                  & (fraction >= cfg.ready_hard_hrr_floor)]
    if hard.empty:
        return Component("days_since_hard", None, None, 1.0,
                         0.0)  # no hard session on record: fully recovered
    gap_days = (pd.Timestamp(today).normalize() - hard.max().normalize()).days
    score = float(min(max(gap_days / cfg.ready_days_since_hard_full, 0.0), 1.0))
    return Component("days_since_hard", float(gap_days),
                     cfg.ready_days_since_hard_full, score, 0.0)


def _resolve_weights(available: set[str], attribution,
                     cfg: AnalysisConfig) -> tuple[dict[str, float], str]:
    base = dict(cfg.ready_weights)
    mode = "default"

    if attribution is not None:
        column_of = {name: column for name, column, _ in _WELLNESS_SPECS}
        importances = {str(row.feature): abs(float(row.perm_importance))
                       for row in attribution.importances.itertuples()}
        raw = {name: importances.get(column_of[name], 0.0)
               for name in _WELLNESS_NAMES}
        total = sum(raw.values())
        if total > 0:
            mass = sum(base[name] for name in _WELLNESS_NAMES)
            blend = cfg.ready_personalize_blend
            for name in _WELLNESS_NAMES:
                scaled = mass * raw[name] / total
                base[name] = (1.0 - blend) * base[name] + blend * scaled
            mode = "personalized"

    weights = {name: w for name, w in base.items() if name in available}
    total = sum(weights.values())
    if total > 0:
        weights = {name: w / total for name, w in weights.items()}
    return weights, mode


def readiness_score(wellness, daily_load, today, activities=None, profile=None,
                    attribution=None, cfg: AnalysisConfig = DEFAULTS) -> Readiness:
    window = _wellness_window(wellness, today, cfg)
    components = _wellness_components(window, cfg)

    # Fall back to the categorical HRV status when the numeric field is blank.
    status_score = _hrv_from_status(window, cfg)
    if status_score is not None:
        components = [
            Component("hrv", c.value, c.baseline,
                      c.score if c.value is not None else status_score,
                      0.0) if c.name == "hrv" else c
            for c in components
        ]
        components = [
            Component("hrv", status_score if c.value is None else c.value,
                      c.baseline, c.score, 0.0) if c.name == "hrv" else c
            for c in components
        ]

    components.append(_acwr_component(daily_load, cfg))
    components.append(_days_since_hard(activities, today, profile, cfg))

    available = {c.name for c in components if c.value is not None}
    if not available:
        return Readiness(None, "unknown", tuple(components), "default",
                         ("No wellness or training-load data available for today; "
                          "showing the planned session without readiness input.",))

    weights, mode = _resolve_weights(available, attribution, cfg)
    weighted = tuple(
        Component(c.name, c.value, c.baseline, c.score, weights.get(c.name, 0.0))
        for c in components
    )
    score = float(sum(c.score * c.weight for c in weighted))

    notes: tuple[str, ...] = ()
    if mode == "personalized":
        notes += ("Wellness weights rescaled by your own factor attribution "
                  "(predictive, not causal).",)
    missing = [c.name for c in components if c.value is None]
    if missing:
        notes += (f"No data for {', '.join(missing)}; remaining weights "
                  "renormalized.",)

    return Readiness(score, band_for(score, cfg), weighted, mode, notes)
```

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/python -m pytest tests/analysis/test_readiness.py -q -W error::FutureWarning`
Expected: PASS, 14 passed.

If `test_hrv_status_is_used_when_the_numeric_field_is_blank` fails, simplify the
double list-comprehension in `readiness_score` into a single pass that replaces
the `hrv` component when `c.value is None` and `status_score is not None`:

```python
    if status_score is not None:
        components = [
            Component("hrv", status_score, None, status_score, 0.0)
            if (c.name == "hrv" and c.value is None) else c
            for c in components
        ]
```

Prefer that single-pass form; it is clearer and is what the test asserts.

- [ ] **Step 5: Commit**

```bash
git add running_analysis/readiness.py tests/analysis/test_readiness.py
git commit -m "feat: add readiness composite personalized by factor attribution"
```

---

### Task 10: `day_options.py` — two or three choices per day

**Files:**
- Create: `running_analysis/day_options.py`
- Test: `tests/analysis/test_day_options.py`

**Interfaces:**
- Consumes: `sessions.build_session`, `sessions.INTENSITY_ORDER` (Task 7); `week_builder.PlannedDay` (Task 8); `readiness.Readiness` (Task 9); `config` (Task 1).
- Produces:
  - `SessionOption(letter: str, session: Session, rationale: str, recommended: bool)`
  - `options_for(planned_day, readiness, vdot, profile, cfg=DEFAULTS) -> list[SessionOption]`
  - `easier_kind(kind) -> str`, `harder_kind(kind) -> str`

- [ ] **Step 1: Write the failing tests**

Create `tests/analysis/test_day_options.py`:

```python
import pytest

from running_analysis import day_options, sessions
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS
from running_analysis.readiness import Readiness
from running_analysis.week_builder import PlannedDay

_VDOT = 45.0


def _profile():
    return AthleteProfile(hr_max=190.0, hr_rest=50.0, vdot=None,
                          hr_zones={}, pace_zones={})


def _day(kind="intervals", target_m=10000.0):
    session = sessions.build_session(kind, target_m, _VDOT, _profile())
    return PlannedDay("2026-07-28", "Tue", session, False)


def _readiness(band="amber", score=0.5):
    return Readiness(score, band, (), "default", ())


def _opts(kind="intervals", band="amber"):
    return day_options.options_for(_day(kind), _readiness(band), _VDOT, _profile())


def test_intensity_steps_move_in_the_right_direction():
    assert day_options.easier_kind("intervals") == "threshold"
    assert day_options.harder_kind("threshold") == "intervals"
    assert day_options.easier_kind("recovery") == "recovery"   # already the floor
    assert day_options.harder_kind("reps") == "reps"           # already the ceiling


def test_always_offers_at_least_two_options_with_unique_letters():
    for band in ("green", "amber", "red", "unknown"):
        opts = _opts(band=band)
        assert len(opts) >= 2
        letters = [o.letter for o in opts]
        assert letters == sorted(set(letters))


def test_exactly_one_option_is_recommended():
    for band in ("green", "amber", "red", "unknown"):
        for kind in ("intervals", "easy", "long", "recovery"):
            opts = day_options.options_for(_day(kind), _readiness(band), _VDOT, _profile())
            assert sum(o.recommended for o in opts) == 1, (band, kind)


def test_green_offers_a_harder_option_and_recommends_as_planned():
    opts = _opts(band="green")
    kinds = [o.session.kind for o in opts]
    assert "reps" in kinds  # one step harder than intervals
    recommended = next(o for o in opts if o.recommended)
    assert recommended.session.kind == "intervals"


def test_amber_offers_no_harder_option():
    opts = _opts(band="amber")
    assert all(o.session.kind != "reps" for o in opts)
    assert next(o for o in opts if o.recommended).session.kind == "intervals"


def test_red_recommends_the_easier_option_on_a_quality_day():
    opts = _opts(band="red")
    recommended = next(o for o in opts if o.recommended)
    assert recommended.session.kind == "threshold"  # stepped down from intervals
    assert "readiness" in recommended.rationale.lower()


def test_red_offers_rest_when_the_day_was_already_easy():
    opts = day_options.options_for(_day("easy"), _readiness("red"), _VDOT, _profile())
    kinds = [o.session.kind for o in opts]
    assert "rest" in kinds
    assert next(o for o in opts if o.recommended).session.kind in ("rest", "recovery")


def test_easier_option_reduces_volume():
    opts = _opts(band="amber")
    planned = next(o for o in opts if o.session.kind == "intervals")
    easier = next(o for o in opts if o.session.kind == "threshold")
    assert easier.session.distance_m < planned.session.distance_m
    assert easier.session.distance_m == pytest.approx(
        planned.session.distance_m * DEFAULTS.plan_easier_volume_frac, rel=0.15)


def test_harder_option_increases_volume_when_the_kind_cannot_step_up():
    day = _day("reps", 8000.0)
    opts = day_options.options_for(day, _readiness("green"), _VDOT, _profile())
    harder = max(opts, key=lambda o: o.session.distance_m)
    assert harder.session.distance_m > day.session.distance_m


def test_unknown_readiness_notes_the_missing_data():
    opts = _opts(band="unknown")
    recommended = next(o for o in opts if o.recommended)
    assert "no wellness" in recommended.rationale.lower()


def test_a_rest_day_yields_a_single_rest_option():
    rest_day = PlannedDay("2026-07-29", "Wed", None, False)
    opts = day_options.options_for(rest_day, _readiness("green"), _VDOT, _profile())
    assert len(opts) == 1
    assert opts[0].session.kind == "rest"
    assert opts[0].recommended


def test_blackout_day_yields_a_single_rest_option():
    blackout = PlannedDay("2026-07-29", "Wed", None, True)
    opts = day_options.options_for(blackout, _readiness("green"), _VDOT, _profile())
    assert len(opts) == 1
    assert "no running" in opts[0].rationale.lower()
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/analysis/test_day_options.py -q`
Expected: FAIL with `ImportError: cannot import name 'day_options'`.

- [ ] **Step 3: Write the implementation**

Create `running_analysis/day_options.py`:

```python
"""Two or three session options per day, one recommended by today's readiness.

The runner picks based on how they actually feel; readiness only sets the
recommendation. A red band never recommends a hard session, and a harder option
is only ever offered on a green band.
"""
from __future__ import annotations

from dataclasses import dataclass

from .config import DEFAULTS, AnalysisConfig
from .athlete import AthleteProfile
from .readiness import Readiness
from . import sessions as sessions_mod

_ORDER = sessions_mod.INTENSITY_ORDER
_EASY_KINDS = ("rest", "recovery", "easy")
_LETTERS = ("A", "B", "C")


@dataclass(frozen=True)
class SessionOption:
    letter: str
    session: sessions_mod.Session
    rationale: str
    recommended: bool


def _step(kind: str, delta: int) -> str:
    """Move `delta` places along the intensity ladder, clamped at both ends."""
    if kind not in _ORDER:
        return kind
    index = _ORDER.index(kind)
    # never step down into 'rest' implicitly; 'recovery' is the easy floor
    lower = _ORDER.index("recovery")
    return _ORDER[min(max(index + delta, lower), len(_ORDER) - 1)]


def easier_kind(kind: str) -> str:
    return _step(kind, -1)


def harder_kind(kind: str) -> str:
    return _step(kind, +1)


def _rest_option(rationale: str) -> list[SessionOption]:
    rest = sessions_mod.build_session("rest", 0.0, None, None)
    return [SessionOption("A", rest, rationale, True)]


def options_for(planned_day, readiness: Readiness, vdot,
                profile: AthleteProfile,
                cfg: AnalysisConfig = DEFAULTS) -> list[SessionOption]:
    if planned_day.is_blackout:
        return _rest_option("Blackout: no running scheduled.")
    planned = planned_day.session
    if planned is None or planned.kind == "rest":
        return _rest_option("Scheduled rest day.")

    band = readiness.band
    variants: list[tuple[str, sessions_mod.Session, str]] = []

    # as-planned
    variants.append((
        "as_planned",
        planned,
        f"As planned for this week's progression (readiness {band}).",
    ))

    # easier
    easier = easier_kind(planned.kind)
    easier_session = sessions_mod.build_session(
        easier, planned.distance_m * cfg.plan_easier_volume_frac, vdot, profile, cfg)
    variants.append((
        "easier",
        easier_session,
        "Lower intensity and volume if you are not feeling fresh.",
    ))

    # harder (green only) or rest (red on an already-easy day)
    if band == "green":
        harder = harder_kind(planned.kind)
        # Stepping up a zone is already harder at the same volume; when the kind
        # is already at the ceiling, add volume instead.
        target = (planned.distance_m * cfg.plan_harder_volume_frac
                  if harder == planned.kind else planned.distance_m)
        harder_session = sessions_mod.build_session(harder, target, vdot, profile, cfg)
        variants.append((
            "harder",
            harder_session,
            "Readiness is high; take this only if you feel genuinely good.",
        ))
    elif band == "red" and planned.kind in _EASY_KINDS:
        variants.append((
            "rest",
            sessions_mod.build_session("rest", 0.0, vdot, profile, cfg),
            "Readiness is low and today was already easy; a full rest day is "
            "the better training decision.",
        ))

    # Which variant is recommended.
    if band == "red":
        preferred = "rest" if any(v[0] == "rest" for v in variants) else "easier"
    else:
        preferred = "as_planned"

    if band == "red" and preferred == "easier":
        variants = [
            (name, session,
             "Readiness is low, so this steps the planned session down."
             if name == "easier" else rationale)
            for name, session, rationale in variants
        ]
    if band == "unknown":
        variants = [
            (name, session,
             "No wellness data for today, so the planned session stands."
             if name == "as_planned" else rationale)
            for name, session, rationale in variants
        ]

    return [
        SessionOption(letter, session, rationale, name == preferred)
        for letter, (name, session, rationale) in zip(_LETTERS, variants)
    ]
```

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/python -m pytest tests/analysis/test_day_options.py -q -W error::FutureWarning`
Expected: PASS, 13 passed.

If `test_red_recommends_the_easier_option_on_a_quality_day` fails on the
rationale assertion, the red-band rewrite above must fire before the option list
is built — confirm `preferred == "easier"` and that the easier variant's
rationale contains the word "readiness".

- [ ] **Step 5: Commit**

```bash
git add running_analysis/day_options.py tests/analysis/test_day_options.py
git commit -m "feat: offer readiness-modulated session options per day"
```

---

### Task 11: `checkpoints.py` — verification time trials

Each checkpoint's prediction is evaluated at **its own future date**, not today — that is what makes it a forecast the runner can falsify.

**Files:**
- Create: `running_analysis/checkpoints.py`
- Test: `tests/analysis/test_checkpoints.py`

**Interfaces:**
- Consumes: `week_builder.Week` (Task 8); `goals.GoalTarget` (Task 4); `sessions.hr_for_pace` (Task 7); `scenarios.project_to_date` (existing); `config.STANDARD_DISTANCES` (Task 1); `race_fitness.CurrentFitness`.
- Produces:
  - `Checkpoint(date: str, week_index: int, distance_m: float, predicted_time_s: float, predicted_pace_s_per_km: float, predicted_avg_hr: float | None, low_time_s: float, high_time_s: float, tolerance_s: float, is_goal_race: bool, notes: tuple[str, ...])`
  - `checkpoint_distance_for(goal_distance_m, week_long_run_m=None, kind=None, cfg=DEFAULTS) -> float`
  - `schedule_checkpoints(weeks, goal_target, fitness, today, profile, target_date=None, cs_fit=None, ref_effort=None, cfg=DEFAULTS) -> list[Checkpoint]`

- [ ] **Step 1: Write the failing tests**

Create `tests/analysis/test_checkpoints.py`:

```python
import pytest

from datetime import timedelta

from running_analysis import checkpoints, goals, scenarios, sessions
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS
from running_analysis.periodization import Phase, build_phases
from running_analysis.plan_spec import Constraints
from running_analysis.race_fitness import CurrentFitness
from running_analysis.week_builder import build_week, week_start_for

_TODAY = "2026-07-27"   # a Monday
_VDOT = 45.0


def _profile(hr_max=190.0, hr_rest=50.0):
    return AthleteProfile(hr_max=hr_max, hr_rest=hr_rest, vdot=None,
                          hr_zones={}, pace_zones={})


def _fitness(vdot=_VDOT, slope=0.2):
    return CurrentFitness(vdot=vdot, slope_per_week=slope, n_efforts=6,
                          confidence="moderate")


def _weeks(count=12):
    phases, _ = build_phases(count)
    emphasis = {"easy": 0.40, "long": 0.20, "threshold": 0.20,
                "intervals": 0.15, "reps": 0.03, "marathon_pace": 0.02}
    constraints = Constraints(days_per_week=4,
                              preferred_days=("Tue", "Thu", "Sat", "Sun"),
                              minutes_available={"Tue": 60.0, "Thu": 60.0,
                                                 "Sat": 150.0, "Sun": 90.0})
    out, start = [], week_start_for(_TODAY)
    index = 1
    for phase in phases:
        for _ in range(phase.weeks):
            out.append(build_week(index, phase, 40000.0, emphasis, constraints,
                                  _VDOT, _profile(), start, frozenset()))
            start = start + timedelta(days=7)
            index += 1
    return out


def _goal(distance_m=10000.0):
    return goals.GoalTarget("speed_target", 50.0, None, distance_m, "race time", "10K")


def test_checkpoint_distance_is_a_sub_distance_of_the_goal():
    assert checkpoints.checkpoint_distance_for(42195.0) == 21097.5
    assert checkpoints.checkpoint_distance_for(21097.5) == 10000.0
    assert checkpoints.checkpoint_distance_for(10000.0) == 5000.0


def test_short_goals_fall_back_to_the_minimum_checkpoint_distance():
    # a 5K goal has no standard distance at or below 2.5 km
    assert checkpoints.checkpoint_distance_for(5000.0) == DEFAULTS.plan_min_checkpoint_m


def test_endurance_goals_use_the_weeks_long_run():
    got = checkpoints.checkpoint_distance_for(30000.0, week_long_run_m=14000.0,
                                              kind="endurance_target")
    assert got == 14000.0


def test_checkpoints_are_spaced_at_the_configured_cadence():
    result = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile())
    indices = [c.week_index for c in result if not c.is_goal_race]
    assert indices
    for earlier, later in zip(indices, indices[1:]):
        assert later - earlier == DEFAULTS.plan_checkpoint_every_weeks


def test_no_checkpoints_inside_the_taper_except_the_goal_race():
    weeks = _weeks(12)
    taper_indices = {w.index for w in weeks if w.phase_name == "taper"}
    result = checkpoints.schedule_checkpoints(
        weeks, _goal(), _fitness(), _TODAY, _profile(), target_date="2026-10-17")
    for checkpoint in result:
        if checkpoint.week_index in taper_indices:
            assert checkpoint.is_goal_race


def test_prediction_is_evaluated_at_the_checkpoints_own_date():
    fitness = _fitness(slope=0.3)
    result = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), fitness, _TODAY, _profile())
    first = next(c for c in result if not c.is_goal_race)
    expected = scenarios.project_to_date(
        fitness, _TODAY, first.date, first.distance_m)
    assert first.predicted_time_s == pytest.approx(expected.mid.central_time_s)
    assert first.low_time_s == pytest.approx(expected.low_time_s)
    assert first.high_time_s == pytest.approx(expected.high_time_s)


def test_later_checkpoints_are_faster_on_an_improving_trend():
    result = [c for c in checkpoints.schedule_checkpoints(
        _weeks(18), _goal(), _fitness(slope=0.3), _TODAY, _profile())
        if not c.is_goal_race]
    same_distance = [c for c in result if c.distance_m == result[0].distance_m]
    paces = [c.predicted_pace_s_per_km for c in same_distance]
    assert paces == sorted(paces, reverse=True)  # sec/km falls as fitness rises


def test_predicted_hr_matches_the_pace_relation():
    result = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile())
    first = next(c for c in result if not c.is_goal_race)
    projected_vdot = scenarios.project_vdot(_fitness(), _TODAY, first.date)[0]
    expected = sessions.hr_for_pace(first.predicted_pace_s_per_km,
                                    projected_vdot, _profile())
    assert first.predicted_avg_hr == pytest.approx(expected)


def test_predicted_hr_is_none_without_hr_data():
    result = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile(None, None))
    assert all(c.predicted_avg_hr is None for c in result)


def test_tolerance_is_half_the_projection_band():
    result = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile())
    first = result[0]
    assert first.tolerance_s == pytest.approx(
        (first.high_time_s - first.low_time_s) / 2.0)


def test_goal_race_is_appended_last_when_a_target_date_exists():
    result = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile(),
        target_date="2026-10-17")
    assert result[-1].is_goal_race
    assert result[-1].date == "2026-10-17"
    assert result[-1].distance_m == 10000.0
    assert sum(c.is_goal_race for c in result) == 1


def test_no_goal_race_without_a_target_date():
    result = checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), _fitness(), _TODAY, _profile())
    assert not any(c.is_goal_race for c in result)


def test_returns_empty_when_fitness_is_unknown():
    unknown = CurrentFitness(None, 0.0, 0, "insufficient")
    assert checkpoints.schedule_checkpoints(
        _weeks(12), _goal(), unknown, _TODAY, _profile()) == []
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/analysis/test_checkpoints.py -q`
Expected: FAIL with `ImportError: cannot import name 'checkpoints'`.

- [ ] **Step 3: Write the implementation**

Create `running_analysis/checkpoints.py`:

```python
"""Checkpoint time trials: falsifiable forecasts along the plan.

Each checkpoint's predicted time is projected to the checkpoint's OWN date, not
today, so the runner can verify the plan is working (or find out that it isn't).
"""
from __future__ import annotations

from dataclasses import dataclass

from .config import DEFAULTS, AnalysisConfig
from .athlete import AthleteProfile
from .goals import GoalTarget
from .race_fitness import CurrentFitness
from . import scenarios, sessions as sessions_mod

_QUALITY_KINDS = ("threshold", "intervals", "reps")


@dataclass(frozen=True)
class Checkpoint:
    date: str
    week_index: int
    distance_m: float
    predicted_time_s: float
    predicted_pace_s_per_km: float
    predicted_avg_hr: float | None
    low_time_s: float
    high_time_s: float
    tolerance_s: float
    is_goal_race: bool
    notes: tuple[str, ...] = ()


def checkpoint_distance_for(goal_distance_m, week_long_run_m=None, kind=None,
                            cfg: AnalysisConfig = DEFAULTS) -> float:
    """The largest candidate distance at or below half the goal distance.

    Endurance goals check the week's long run instead -- the thing being trained
    is duration on feet, not a shorter time trial.
    """
    if kind == "endurance_target" and week_long_run_m:
        return float(week_long_run_m)
    if not goal_distance_m:
        return cfg.plan_min_checkpoint_m
    half = float(goal_distance_m) / 2.0
    candidates = [d for d in cfg.plan_checkpoint_distances_m if d <= half]
    return max(candidates) if candidates else cfg.plan_min_checkpoint_m


def _checkpoint_day(week) -> str:
    """The week's first quality day, else its long-run day, else its first run."""
    runs = [d for d in week.days if d.session is not None and d.session.kind != "rest"]
    if not runs:
        return week.start_date
    for day in runs:
        if day.session.kind in _QUALITY_KINDS:
            return day.date
    for day in runs:
        if day.session.kind == "long":
            return day.date
    return runs[0].date


def _long_run_m(week) -> float | None:
    longs = [d.session.distance_m for d in week.days
             if d.session is not None and d.session.kind == "long"]
    return max(longs) if longs else None


def _predict(distance_m, fitness, today, when, profile, cs_fit, ref_effort,
             cfg, week_index, is_goal_race, notes=()) -> Checkpoint:
    projection = scenarios.project_to_date(
        fitness, today, when, distance_m, cfg, cs_fit, ref_effort)
    time_s = projection.mid.central_time_s
    pace = time_s / (distance_m / 1000.0)
    projected_vdot, _, _ = scenarios.project_vdot(fitness, today, when, cfg)
    return Checkpoint(
        date=str(when),
        week_index=week_index,
        distance_m=distance_m,
        predicted_time_s=time_s,
        predicted_pace_s_per_km=pace,
        predicted_avg_hr=sessions_mod.hr_for_pace(pace, projected_vdot, profile, cfg),
        low_time_s=projection.low_time_s,
        high_time_s=projection.high_time_s,
        tolerance_s=(projection.high_time_s - projection.low_time_s) / 2.0,
        is_goal_race=is_goal_race,
        notes=notes,
    )


def schedule_checkpoints(weeks, goal_target: GoalTarget, fitness: CurrentFitness,
                         today, profile: AthleteProfile, target_date=None,
                         cs_fit=None, ref_effort=None,
                         cfg: AnalysisConfig = DEFAULTS) -> list[Checkpoint]:
    if fitness.vdot is None or not weeks:
        return []

    out: list[Checkpoint] = []
    for week in weeks:
        if week.index % cfg.plan_checkpoint_every_weeks != 0:
            continue
        if week.phase_name == "taper":
            continue  # racing into a taper defeats its purpose
        distance_m = checkpoint_distance_for(
            goal_target.distance_m, _long_run_m(week), goal_target.kind, cfg)
        out.append(_predict(
            distance_m, fitness, today, _checkpoint_day(week), profile,
            cs_fit, ref_effort, cfg, week.index, False,
            notes=("Run this as a genuine time trial on a flat route; a result "
                   "outside the tolerance means the plan needs retuning.",)))

    if target_date is not None and goal_target.distance_m:
        out.append(_predict(
            float(goal_target.distance_m), fitness, today, target_date, profile,
            cs_fit, ref_effort, cfg, weeks[-1].index, True,
            notes=("Goal race.",)))

    return out
```

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/python -m pytest tests/analysis/test_checkpoints.py -q -W error::FutureWarning`
Expected: PASS, 13 passed.

- [ ] **Step 5: Commit**

```bash
git add running_analysis/checkpoints.py tests/analysis/test_checkpoints.py
git commit -m "feat: schedule checkpoint time trials with dated predictions"
```

---

### Task 12: `plan_reports.py` — the markdown report and CSVs

**Files:**
- Create: `running_analysis/formatting.py`, `running_analysis/plan_reports.py`
- Modify: `running_analysis/predict_reports.py` (drop its private `_fmt_time`, use the shared one)
- Test: `tests/analysis/test_formatting.py`, `tests/analysis/test_plan_reports.py`

**Interfaces:**
- Consumes: every dataclass from Tasks 4–11.
- Produces:
  - `formatting.fmt_time(seconds) -> str` (`"22:00"`, `"1:02:05"`) and `formatting.fmt_pace(s_per_km) -> str` (`"4:24"`, `"-"` for `None`)
  - `plan_reports.write_plan_report(results: dict, out_dir) -> Path`; `plan_reports` re-exports `fmt_time`/`fmt_pace` via `from .formatting import fmt_pace, fmt_time` so the tests below can call `plan_reports.fmt_time`.

Both report modules share one formatter rather than each carrying a copy.
`predict_reports.py` currently defines a private `_fmt_time` at line 15 and calls
it in five places; replace the definition with the shared import and rename the
call sites. Its existing tests (`tests/analysis/test_predict_reports.py`) cover
the rendered output and must keep passing unchanged — that is the parity check on
this refactor.

Expected `results` dict keys, all optional except `weeks`:
`goals` (list of `{"goal": Goal, "target": GoalTarget, "feasibility": Feasibility}`), `weeks` (list of `Week`), `detail` (list of `{"date", "weekday", "options": list[SessionOption]}`), `readiness` (`Readiness`), `checkpoints` (list of `Checkpoint`), `fitness` (dict with `vdot`, `confidence`, `n_efforts`), `emphasis` (dict), `warnings` (list of str), `caveats` (list of str), `chart_paths` (list of str), `plan_weeks` (int), `pace_source` (str), `progress` (DataFrame with columns `date`, `efficiency_factor`, `submax_hr_frac`).

The `progress` section exists because goals whose feasibility verdict is
`not_applicable` — a bare `lower_hr` goal, or any `lower_hr` goal without HR data
— have no numeric threshold to score against. Their progress is a *trend*
instead: efficiency factor and submaximal HR fraction over recent runs, so the
runner can still see whether the goal is being served.

- [ ] **Step 1a: Write the failing formatter tests**

Create `tests/analysis/test_formatting.py`:

```python
import pytest

from running_analysis.formatting import fmt_pace, fmt_time


def test_fmt_time_omits_hours_under_an_hour():
    assert fmt_time(0) == "0:00"
    assert fmt_time(59) == "0:59"
    assert fmt_time(1320) == "22:00"
    assert fmt_time(3599) == "59:59"


def test_fmt_time_includes_hours_when_needed():
    assert fmt_time(3600) == "1:00:00"
    assert fmt_time(3725) == "1:02:05"
    assert fmt_time(14400) == "4:00:00"


def test_fmt_time_rounds_to_the_nearest_second():
    assert fmt_time(1319.6) == "22:00"
    assert fmt_time(1320.4) == "22:00"


def test_fmt_pace_formats_like_time_but_handles_none():
    assert fmt_pace(264.0) == "4:24"
    assert fmt_pace(None) == "-"
```

- [ ] **Step 1b: Create `formatting.py` and run its tests**

Create `running_analysis/formatting.py`:

```python
"""Duration and pace formatting shared by the report modules."""
from __future__ import annotations


def fmt_time(seconds) -> str:
    """Seconds as m:ss, or h:mm:ss once it reaches an hour."""
    seconds = int(round(float(seconds)))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def fmt_pace(s_per_km) -> str:
    """Pace as m:ss per km; '-' when unknown."""
    if s_per_km is None:
        return "-"
    return fmt_time(s_per_km)
```

Run: `.venv/bin/python -m pytest tests/analysis/test_formatting.py -q -W error::FutureWarning`
Expected: PASS, 4 passed.

- [ ] **Step 1c: Point `predict_reports.py` at the shared formatter**

In `running_analysis/predict_reports.py`, delete the `_fmt_time` definition
(lines 15–19) and add the import below the existing `import pandas as pd`:

```python
from .formatting import fmt_time
```

Then rename all five `_fmt_time(` call sites to `fmt_time(` (they are in
`render_current_race_table` and the projection/detraining sections).

Run: `.venv/bin/python -m pytest tests/analysis/test_predict_reports.py -q -W error::FutureWarning`
Expected: PASS with no test changes — the rendered output is byte-identical, which
is the parity check on this refactor.

- [ ] **Step 1: Write the failing tests**

Create `tests/analysis/test_plan_reports.py`:

```python
import pandas as pd
import pytest

from running_analysis import goals, plan_reports, sessions
from running_analysis.athlete import AthleteProfile
from running_analysis.checkpoints import Checkpoint
from running_analysis.day_options import SessionOption
from running_analysis.feasibility import Feasibility
from running_analysis.periodization import Phase, build_phases
from running_analysis.plan_spec import Constraints, Goal
from running_analysis.readiness import Component, Readiness
from running_analysis.week_builder import build_week, week_start_for

_VDOT = 45.0


def _profile():
    return AthleteProfile(hr_max=190.0, hr_rest=50.0, vdot=None,
                          hr_zones={}, pace_zones={})


def _weeks(count=6):
    phases, _ = build_phases(count)
    emphasis = {"easy": 0.40, "long": 0.20, "threshold": 0.20,
                "intervals": 0.15, "reps": 0.03, "marathon_pace": 0.02}
    constraints = Constraints(days_per_week=3, preferred_days=("Tue", "Thu", "Sat"),
                              minutes_available={"Tue": 60.0, "Thu": 60.0, "Sat": 120.0})
    from datetime import timedelta
    out, start, index = [], week_start_for("2026-07-27"), 1
    for phase in phases:
        for _ in range(phase.weeks):
            out.append(build_week(index, phase, 35000.0, emphasis, constraints,
                                  _VDOT, _profile(), start, frozenset()))
            start += timedelta(days=7)
            index += 1
    return out


def _results(**overrides):
    goal = Goal("speed_target", {"distance_m": 10000.0, "target_time_s": 2700.0})
    target = goals.required_fitness(goal, _VDOT, _profile())
    session = sessions.build_session("intervals", 10000.0, _VDOT, _profile())
    base = {
        "fitness": {"vdot": _VDOT, "confidence": "moderate", "n_efforts": 5},
        "goals": [{"goal": goal, "target": target, "feasibility": Feasibility(
            "speed_target", "ambitious", 50.0, 47.0, 46.0, 48.0,
            "2027-01-10", 12.0, ("retune the date",))}],
        "weeks": _weeks(),
        "detail": [{"date": "2026-07-28", "weekday": "Tue", "options": [
            SessionOption("A", session, "As planned.", True),
            SessionOption("B", sessions.build_session("easy", 8000.0, _VDOT, _profile()),
                          "Easier.", False),
        ]}],
        "readiness": Readiness(0.71, "green", (
            Component("sleep", 78.0, 74.0, 0.62, 0.20),
            Component("acwr", 1.18, 1.05, 1.0, 0.15),
        ), "personalized", ("Wellness weights rescaled by your own attribution.",)),
        "checkpoints": [Checkpoint("2026-08-15", 3, 5000.0, 1320.0, 264.0, 172.0,
                                   1290.0, 1350.0, 30.0, False, ("time trial",))],
        "emphasis": {"easy": 0.40, "long": 0.20, "threshold": 0.20,
                     "intervals": 0.15, "reps": 0.03, "marathon_pace": 0.02},
        "warnings": ["Peak volume capped."],
        "caveats": ["This is a decision aid, not a coach."],
        "plan_weeks": 6,
        "pace_source": "current fitness (VDOT 45.0)",
    }
    base.update(overrides)
    return base


def test_writes_report_and_all_three_csvs(tmp_path):
    path = plan_reports.write_plan_report(_results(), tmp_path)
    assert path.name == "plan.md"
    assert path.is_file()
    for name in ("plan_overview.csv", "plan_detail.csv", "plan_checkpoints.csv"):
        assert (tmp_path / name).is_file(), name


def test_report_renders_every_section(tmp_path):
    text = plan_reports.write_plan_report(_results(), tmp_path).read_text()
    for heading in ("# Training Plan", "## Goals", "## Progression overview",
                    "## Next", "## Readiness", "## Checkpoints", "## Caveats"):
        assert heading in text, heading


def test_overview_covers_every_week(tmp_path):
    results = _results()
    plan_reports.write_plan_report(results, tmp_path)
    overview = pd.read_csv(tmp_path / "plan_overview.csv")
    assert len(overview) == len(results["weeks"])
    assert {"week", "phase", "volume_km", "quality", "long_run_km"} <= set(overview.columns)


def test_feasibility_verdict_and_earliest_date_are_surfaced(tmp_path):
    text = plan_reports.write_plan_report(_results(), tmp_path).read_text()
    assert "ambitious" in text
    assert "2027-01-10" in text


def test_detail_marks_the_recommended_option(tmp_path):
    text = plan_reports.write_plan_report(_results(), tmp_path).read_text()
    assert "recommended" in text.lower()
    detail = pd.read_csv(tmp_path / "plan_detail.csv")
    assert detail["recommended"].sum() == 1
    assert {"date", "option", "kind", "distance_km", "recommended"} <= set(detail.columns)


def test_readiness_section_states_the_weights_mode(tmp_path):
    text = plan_reports.write_plan_report(_results(), tmp_path).read_text()
    assert "personalized" in text
    assert "0.71" in text


def test_progress_section_renders_a_tracked_trend(tmp_path):
    progress = pd.DataFrame({
        "date": ["2026-07-01", "2026-07-15"],
        "efficiency_factor": [1.82, 1.91],
        "submax_hr_frac": [0.78, 0.74],
    })
    text = plan_reports.write_plan_report(_results(progress=progress), tmp_path).read_text()
    assert "## Progress on tracked metrics" in text
    assert "1.91" in text
    assert (tmp_path / "plan_progress.csv").is_file()


def test_progress_section_is_omitted_when_absent(tmp_path):
    text = plan_reports.write_plan_report(_results(), tmp_path).read_text()
    assert "## Progress on tracked metrics" not in text


def test_checkpoints_csv_carries_predictions(tmp_path):
    plan_reports.write_plan_report(_results(), tmp_path)
    frame = pd.read_csv(tmp_path / "plan_checkpoints.csv")
    assert frame.loc[0, "distance_m"] == 5000.0
    assert frame.loc[0, "predicted_avg_hr"] == 172.0


def test_caveats_are_always_rendered_even_when_empty(tmp_path):
    text = plan_reports.write_plan_report(_results(caveats=[]), tmp_path).read_text()
    assert "## Caveats" in text
    assert "decision aid" in text  # the always-on caveat


def test_warnings_are_surfaced(tmp_path):
    text = plan_reports.write_plan_report(_results(), tmp_path).read_text()
    assert "Peak volume capped." in text


def test_no_pace_fallback_is_labelled(tmp_path):
    results = _results(pace_source="duration and effort only (no fitness estimate)")
    text = plan_reports.write_plan_report(results, tmp_path).read_text()
    assert "duration and effort only" in text


def test_degrades_to_a_note_when_there_is_no_plan(tmp_path):
    path = plan_reports.write_plan_report(
        {"note": "insufficient data to build a plan"}, tmp_path)
    text = path.read_text()
    assert "insufficient data" in text
    assert "## Caveats" in text


def test_time_and_pace_formatting():
    assert plan_reports.fmt_time(1320) == "22:00"
    assert plan_reports.fmt_time(3725) == "1:02:05"
    assert plan_reports.fmt_pace(264.0) == "4:24"
```

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/analysis/test_plan_reports.py -q`
Expected: FAIL with `ImportError: cannot import name 'plan_reports'`.

- [ ] **Step 3: Write the implementation**

Create `running_analysis/plan_reports.py`:

```python
"""Assemble the training-plan markdown report + companion CSVs (mirrors reports.py)."""
from __future__ import annotations

from pathlib import Path

import pandas as pd

from .formatting import fmt_pace, fmt_time

_ALWAYS_CAVEATS: tuple[str, ...] = (
    "This plan is a decision aid, not a coach; pain, illness or injury overrides "
    "any prescription here.",
    "Paces and predictions come from your own recent data and published models; "
    "they are estimates with real uncertainty, not guarantees.",
    "Volume ramps are capped conservatively. Do not 'catch up' on missed weeks.",
    "Readiness personalization derives from factor attribution, which is "
    "predictive, not causal.",
)


def _pace_range(session) -> str:
    if session.pace_lo_s_per_km is None:
        return "by effort"
    return f"{fmt_pace(session.pace_lo_s_per_km)}-{fmt_pace(session.pace_hi_s_per_km)}"


def _hr_range(session) -> str:
    if session.hr_lo is None:
        return "-"
    return f"{session.hr_lo:.0f}-{session.hr_hi:.0f}"


def _long_run_m(week) -> float:
    longs = [d.session.distance_m for d in week.days
             if d.session is not None and d.session.kind == "long"]
    return max(longs) if longs else 0.0


def _goals_section(entries, lines):
    lines.append("## Goals and feasibility")
    lines.append("")
    lines.append("| Goal | Target | Verdict | Required | Projected | Earliest |")
    lines.append("|---|---|---|---|---|---|")
    for entry in entries:
        target, feas = entry["target"], entry["feasibility"]
        required = "-" if feas.required is None else f"{feas.required:.1f}"
        projected = "-" if feas.projected is None else f"{feas.projected:.1f}"
        lines.append(
            f"| {target.kind} | {target.description} | **{feas.verdict}** | "
            f"{required} | {projected} | {feas.earliest_date or '-'} |")
    lines.append("")
    for entry in entries:
        for note in entry["feasibility"].notes:
            lines.append(f"- {note}")
    lines.append("")


def _overview_section(weeks, checkpoints, out_dir, lines):
    marks: dict[int, str] = {}
    for checkpoint in checkpoints or []:
        label = "RACE" if checkpoint.is_goal_race else f"{checkpoint.distance_m / 1000:.0f}K TT"
        marks[checkpoint.week_index] = label

    rows = []
    lines.append("## Progression overview")
    lines.append("")
    lines.append("| Week | Phase | Volume | Quality | Long run | Checkpoint |")
    lines.append("|---|---|---|---|---|---|")
    for week in weeks:
        long_km = _long_run_m(week) / 1000.0
        mark = marks.get(week.index, "")
        lines.append(
            f"| {week.index} | {week.phase_name} | {week.volume_m / 1000:.1f} km | "
            f"{week.quality_count} | {long_km:.1f} km | {mark} |")
        rows.append({"week": week.index, "phase": week.phase_name,
                     "start_date": week.start_date,
                     "volume_km": round(week.volume_m / 1000.0, 2),
                     "quality": week.quality_count,
                     "long_run_km": round(long_km, 2),
                     "checkpoint": mark})
    lines.append("")
    pd.DataFrame(rows).to_csv(out_dir / "plan_overview.csv", index=False)


def _detail_section(detail, horizon_days, out_dir, lines):
    rows = []
    lines.append(f"## Next {horizon_days} days")
    lines.append("")
    for day in detail:
        lines.append(f"**{day['date']} ({day['weekday']})**")
        lines.append("")
        for option in day["options"]:
            session = option.session
            mark = " — **recommended**" if option.recommended else ""
            if session.kind == "rest":
                lines.append(f"- _{option.letter}_ Rest{mark} — {option.rationale}")
            else:
                lines.append(
                    f"- _{option.letter}_ {session.label} @ {_pace_range(session)}/km "
                    f"(HR {_hr_range(session)}, {session.duration_s / 60:.0f} min)"
                    f"{mark} — {option.rationale}")
            rows.append({
                "date": day["date"], "weekday": day["weekday"],
                "option": option.letter, "kind": session.kind,
                "label": session.label,
                "distance_km": round(session.distance_m / 1000.0, 2),
                "duration_min": round(session.duration_s / 60.0, 1),
                "pace_lo_s_per_km": session.pace_lo_s_per_km,
                "pace_hi_s_per_km": session.pace_hi_s_per_km,
                "hr_lo": session.hr_lo, "hr_hi": session.hr_hi,
                "est_trimp": session.est_trimp,
                "recommended": bool(option.recommended),
            })
        lines.append("")
    pd.DataFrame(rows).to_csv(out_dir / "plan_detail.csv", index=False)


def _readiness_section(readiness, lines):
    lines.append("## Readiness today")
    lines.append("")
    score = "-" if readiness.score is None else f"{readiness.score:.2f}"
    lines.append(f"**{score}** ({readiness.band}) — weights: {readiness.weights_mode}")
    lines.append("")
    lines.append("| Component | Value | Baseline | Score | Weight |")
    lines.append("|---|---|---|---|---|")
    for component in readiness.components:
        value = "-" if component.value is None else f"{component.value:.1f}"
        baseline = "-" if component.baseline is None else f"{component.baseline:.1f}"
        lines.append(f"| {component.name} | {value} | {baseline} | "
                     f"{component.score:.2f} | {component.weight:.2f} |")
    lines.append("")
    for note in readiness.notes:
        lines.append(f"- {note}")
    lines.append("")


def _checkpoints_section(checkpoints, out_dir, lines):
    lines.append("## Checkpoints")
    lines.append("")
    lines.append("| Date | Distance | Predicted | Range | Pace/km | Avg HR |")
    lines.append("|---|---|---|---|---|---|")
    rows = []
    for checkpoint in checkpoints:
        label = f"{checkpoint.distance_m / 1000:.1f} km"
        if checkpoint.is_goal_race:
            label += " (goal race)"
        hr = "-" if checkpoint.predicted_avg_hr is None else f"{checkpoint.predicted_avg_hr:.0f}"
        lines.append(
            f"| {checkpoint.date} | {label} | {fmt_time(checkpoint.predicted_time_s)} | "
            f"{fmt_time(checkpoint.low_time_s)}-{fmt_time(checkpoint.high_time_s)} | "
            f"{fmt_pace(checkpoint.predicted_pace_s_per_km)} | {hr} |")
        rows.append({
            "date": checkpoint.date, "week": checkpoint.week_index,
            "distance_m": checkpoint.distance_m,
            "predicted_time_s": round(checkpoint.predicted_time_s, 1),
            "predicted_pace_s_per_km": round(checkpoint.predicted_pace_s_per_km, 1),
            "predicted_avg_hr": checkpoint.predicted_avg_hr,
            "low_time_s": round(checkpoint.low_time_s, 1),
            "high_time_s": round(checkpoint.high_time_s, 1),
            "tolerance_s": round(checkpoint.tolerance_s, 1),
            "is_goal_race": bool(checkpoint.is_goal_race),
        })
    lines.append("")
    pd.DataFrame(rows).to_csv(out_dir / "plan_checkpoints.csv", index=False)


def _progress_section(progress: pd.DataFrame, out_dir, lines):
    """Trend for goals with no numeric target (bare lower_hr): EF and submax HR."""
    lines.append("## Progress on tracked metrics")
    lines.append("")
    lines.append("_Goals without a single numeric target are tracked as trends._")
    lines.append("")
    lines.append("| Date | Efficiency factor | Submax HR (frac of reserve) |")
    lines.append("|---|---|---|")
    for row in progress.itertuples():
        ef = "-" if pd.isna(row.efficiency_factor) else f"{row.efficiency_factor:.2f}"
        hr = "-" if pd.isna(row.submax_hr_frac) else f"{row.submax_hr_frac:.2f}"
        lines.append(f"| {row.date} | {ef} | {hr} |")
    lines.append("")
    progress.to_csv(out_dir / "plan_progress.csv", index=False)


def write_plan_report(results: dict, out_dir) -> Path:
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    lines: list[str] = ["# Training Plan", ""]

    note = results.get("note")
    if note:
        lines.append(f"_{note}_")
        lines.append("")

    fitness = results.get("fitness")
    if fitness and fitness.get("vdot") is not None:
        lines.append(f"_Current fitness: VDOT ~{fitness['vdot']:.1f}, confidence "
                     f"{fitness['confidence']} ({fitness['n_efforts']} qualifying "
                     "efforts)._")
        lines.append("")
    if results.get("plan_weeks"):
        lines.append(f"_Plan length: {results['plan_weeks']} weeks. Paces from "
                     f"{results.get('pace_source', 'current fitness')}._")
        lines.append("")

    if results.get("goals"):
        _goals_section(results["goals"], lines)

    emphasis = results.get("emphasis")
    if emphasis:
        share = ", ".join(f"{k} {v * 100:.0f}%" for k, v in sorted(
            emphasis.items(), key=lambda kv: -kv[1]) if v > 0)
        lines.append(f"**Training emphasis:** {share}")
        lines.append("")

    if results.get("weeks"):
        _overview_section(results["weeks"], results.get("checkpoints"), out_dir, lines)
    if results.get("detail"):
        _detail_section(results["detail"], results.get("horizon_days", 14),
                        out_dir, lines)
    if results.get("readiness") is not None:
        _readiness_section(results["readiness"], lines)
    if results.get("checkpoints"):
        _checkpoints_section(results["checkpoints"], out_dir, lines)
    progress = results.get("progress")
    if progress is not None and not progress.empty:
        _progress_section(progress, out_dir, lines)

    for path in results.get("chart_paths") or []:
        lines.append(f"![{Path(path).stem}]({Path(path).name})")
        lines.append("")

    warnings = results.get("warnings") or []
    if warnings:
        lines.append("## Warnings")
        for warning in warnings:
            lines.append(f"- {warning}")
        lines.append("")

    lines.append("## Caveats")
    for caveat in list(_ALWAYS_CAVEATS) + list(results.get("caveats") or []):
        lines.append(f"- {caveat}")
    lines.append("")

    path = out_dir / "plan.md"
    path.write_text("\n".join(lines))
    return path
```

- [ ] **Step 4: Run the tests**

Run: `.venv/bin/python -m pytest tests/analysis/test_plan_reports.py tests/analysis/test_formatting.py tests/analysis/test_predict_reports.py -q -W error::FutureWarning`
Expected: PASS — 14 plan-report tests, 4 formatter tests, and the existing
prediction-report tests all green.

- [ ] **Step 5: Commit**

```bash
git add running_analysis/formatting.py running_analysis/plan_reports.py \
        running_analysis/predict_reports.py \
        tests/analysis/test_formatting.py tests/analysis/test_plan_reports.py
git commit -m "feat: assemble training plan report and companion CSVs"
```

---

### Task 13: Wire the `plan` subcommand

Orchestration only — every piece of logic already exists and is tested. This task adds `run_plan`, the `plan` subparser, and the per-stage resilience that mirrors `run_analysis` / `run_prediction`.

**Files:**
- Modify: `running_analysis/cli.py` (add `run_plan`, extend `main`)
- Test: `tests/analysis/test_cli.py`

**Interfaces:**
- Consumes: everything from Tasks 1–12; existing `loaders`, `athlete.derive_profile`, `cli._predict_context`, `performance.performance_table`, `factors.attribute_factors`, `cli._build_factor_feature_table`, `load.daily_load_series`, `charts.save_line_chart`.
- Produces: `run_plan(data_dir, out_dir, spec_path, today, logger=print, cfg=DEFAULTS) -> dict` with keys `weeks`, `report`, `errors`; `plan` subcommand accepting `--data-dir`, `--out-dir`, `--spec`, `--init`.

- [ ] **Step 1: Write the failing tests**

`tests/analysis/test_cli.py` already has two synthetic-data builders:
`_make_data(data_dir)` (used by the `analyze` tests, at line 9) and
`_make_pred_data(data_dir)` (used by the `predict` tests, at line 80). Reuse
`_make_pred_data` — the plan needs qualifying efforts for a fitness estimate,
which is exactly what it produces. Both take a `Path` and create the CSVs inside
it, so call them as `_make_pred_data(tmp_path / "data")` and pass that same path
as `data_dir`. Append:

`pandas as pd`, `pytest` and `cli` are already imported at the top of
`test_cli.py`; add only `import json` and the `PlanSpecError` import.

```python
import json

from running_analysis.plan_spec import PlanSpecError


def _write_spec(data_dir, spec):
    path = data_dir / "plan_spec.json"
    path.write_text(json.dumps(spec))
    return path


def test_plan_end_to_end_writes_report_and_csvs(tmp_path):
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    out_dir = tmp_path / "analysis"
    spec = _write_spec(data_dir, {
        "target_date": "2026-12-05",
        "goals": [{"kind": "speed_target", "distance_m": 10000.0,
                   "target_time_s": 2700.0}],
        "constraints": {"days_per_week": 3,
                        "preferred_days": ["Tue", "Thu", "Sat"],
                        "minutes_available": {"Tue": 50, "Thu": 50, "Sat": 100}},
    })
    summary = cli.run_plan(data_dir, out_dir, spec, today="2026-07-27",
                           logger=lambda _m: None)
    assert summary["weeks"] > 0
    assert summary["errors"] == 0
    assert (out_dir / "plan.md").is_file()
    assert (out_dir / "plan_overview.csv").is_file()
    text = (out_dir / "plan.md").read_text()
    assert "## Progression overview" in text
    assert "## Caveats" in text


def test_plan_detail_horizon_is_bounded(tmp_path):
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    spec = _write_spec(data_dir, {"goals": [{"kind": "higher_vo2max"}]})
    cli.run_plan(data_dir, tmp_path / "out", spec, today="2026-07-27",
                 logger=lambda _m: None)
    import pandas as pd
    detail = pd.read_csv(tmp_path / "out" / "plan_detail.csv")
    dates = pd.to_datetime(detail["date"])
    assert (dates.max() - dates.min()).days <= 14


def test_plan_missing_spec_raises_with_guidance(tmp_path):
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    with pytest.raises(PlanSpecError, match="--init"):
        cli.run_plan(data_dir, tmp_path / "out", data_dir / "absent.json",
                     today="2026-07-27", logger=lambda _m: None)


def test_plan_invalid_spec_raises_naming_the_rule(tmp_path):
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    spec = _write_spec(data_dir, {"goals": [{"kind": "speed_target",
                                            "target_time_s": 1200}]})
    with pytest.raises(PlanSpecError, match="needs distance_m"):
        cli.run_plan(data_dir, tmp_path / "out", spec, today="2026-07-27",
                     logger=lambda _m: None)


def test_plan_degrades_gracefully_on_thin_data(tmp_path):
    # no runs at all: no fitness estimate, no volume to ramp from
    data_dir = tmp_path / "data"
    (data_dir / "activity_streams").mkdir(parents=True)
    pd.DataFrame(columns=["activity_id", "start_time_local", "activity_type",
                          "distance_m", "duration_s", "avg_hr"]).to_csv(
        data_dir / "activities.csv", index=False)
    pd.DataFrame(columns=["date", "resting_hr", "max_hr"]).to_csv(
        data_dir / "wellness_daily.csv", index=False)
    spec = _write_spec(data_dir, {"goals": [{"kind": "higher_vo2max"}]})
    summary = cli.run_plan(data_dir, tmp_path / "out", spec, today="2026-07-27",
                           logger=lambda _m: None)
    text = (tmp_path / "out" / "plan.md").read_text()
    assert summary["errors"] == 0   # thin data degrades, it does not error
    assert "duration and effort only" in text  # no-pace fallback is labelled


def test_plan_reports_efficiency_trend_for_a_lower_hr_goal(tmp_path):
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    spec = _write_spec(data_dir, {"goals": [{"kind": "lower_hr"}]})
    cli.run_plan(data_dir, tmp_path / "out", spec, today="2026-07-27",
                 logger=lambda _m: None)
    text = (tmp_path / "out" / "plan.md").read_text()
    # a lower_hr goal has no numeric VDOT target, so progress is a tracked trend
    assert "## Progress on tracked metrics" in text


def test_plan_init_writes_a_template_and_refuses_to_overwrite(tmp_path, capsys):
    target = tmp_path / "plan_spec.json"
    assert cli.main(["plan", "--init", "--spec", str(target)]) == 0
    assert target.is_file()
    assert "goals" in json.loads(target.read_text())
    assert cli.main(["plan", "--init", "--spec", str(target)]) == 1
    assert "already exists" in capsys.readouterr().out


def test_plan_subcommand_runs_from_main(tmp_path):
    data_dir = tmp_path / "data"
    _make_pred_data(data_dir)
    spec = _write_spec(data_dir, {"goals": [{"kind": "higher_vo2max"}]})
    out_dir = tmp_path / "out"
    assert cli.main(["plan", "--data-dir", str(data_dir), "--out-dir", str(out_dir),
                     "--spec", str(spec)]) == 0
    assert (out_dir / "plan.md").is_file()
```

All of these reuse the existing `_make_pred_data` fixture rather than adding a
new CSV builder — the only test that hand-builds data is the thin-data one, which
deliberately needs *empty* activities that no existing fixture provides.

- [ ] **Step 2: Run the tests to verify they fail**

Run: `.venv/bin/python -m pytest tests/analysis/test_cli.py -q`
Expected: FAIL with `AttributeError: module 'running_analysis.cli' has no attribute 'run_plan'`.

- [ ] **Step 3: Add `run_plan` to `cli.py`**

Extend the module import block at `running_analysis/cli.py:10-13` to add the new
modules:

```python
from . import (
    loaders, athlete, performance, load, trends, factors, progression,
    reports, charts, race_fitness, race_models, pacing, scenarios, predict_reports,
    plan_spec, goals as goals_mod, feasibility, periodization, sessions,
    week_builder, readiness, day_options, checkpoints, plan_reports, efficiency,
)
```

Insert `run_plan` after `run_prediction` (which ends at line 256):

```python
def _plan_weekly_load(activities, streams_by_id, profile, cfg):
    """Daily TRIMP series for the readiness ACWR component; empty on thin data."""
    daily: dict[str, float] = {}
    if profile.hr_max is None or profile.hr_rest is None:
        return pd.Series(dtype=float)
    for _, row in activities.iterrows():
        stream = streams_by_id.get(str(row.get("activity_id")))
        if stream is None or row.get("start_time_local") is None:
            continue
        trimp = load.trimp_from_stream(stream, profile.hr_max, profile.hr_rest, cfg)
        if trimp is None:
            continue
        day = str(row["start_time_local"])[:10]
        daily[day] = daily.get(day, 0.0) + trimp
    return load.daily_load_series(daily) if daily else pd.Series(dtype=float)


def _plan_attribution(activities, wellness, streams_by_id, profile, cfg, logger):
    """Factor attribution for readiness personalization; None when unavailable."""
    try:
        perf_table = performance.performance_table(activities, streams_by_id, profile, cfg)
        if len(perf_table) < 20:
            return None
        feat = _build_factor_feature_table(perf_table, wellness)
        return factors.attribute_factors(feat, "perf_index", "t", cfg)
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR attribution for readiness: {exc}")
        return None


def _progress_trend(activities, streams_by_id, profile, cfg):
    """EF + submaximal HR fraction per run, for goals with no numeric target."""
    if profile.hr_max is None or profile.hr_rest is None:
        return pd.DataFrame(columns=["date", "efficiency_factor", "submax_hr_frac"])
    reserve = profile.hr_max - profile.hr_rest
    rows = []
    for _, row in activities.iterrows():
        if row.get("start_time_local") is None:
            continue
        # EF needs a stream; the submaximal-HR fraction does not, so a run with
        # no stream still contributes the HR half of the trend.
        stream = streams_by_id.get(str(row.get("activity_id")))
        ef = None if stream is None else efficiency.efficiency_factor(stream, cfg)
        avg_hr = row.get("avg_hr")
        frac = (None if avg_hr is None or pd.isna(avg_hr) or reserve <= 0
                else (float(avg_hr) - profile.hr_rest) / reserve)
        if ef is None and frac is None:
            continue
        rows.append({"date": str(row["start_time_local"])[:10],
                     "efficiency_factor": ef, "submax_hr_frac": frac})
    frame = pd.DataFrame(rows, columns=["date", "efficiency_factor", "submax_hr_frac"])
    return frame.sort_values("date").reset_index(drop=True)


def run_plan(data_dir, out_dir, spec_path, today, logger=print,
             cfg: AnalysisConfig = DEFAULTS) -> dict:
    """Generate a training plan. Raises PlanSpecError for a bad/missing spec."""
    from datetime import timedelta

    data_dir = Path(data_dir)
    out_dir = Path(out_dir)
    errors = 0

    spec = plan_spec.load_plan_spec(spec_path)   # deliberately not caught
    blackouts = plan_spec.blackout_dates(spec.constraints)

    activities = loaders.load_activities(data_dir)
    wellness = loaders.load_wellness(data_dir)
    streams_by_id = dict(loaders.iter_streams(data_dir))
    profile = athlete.derive_profile(activities, wellness, cfg)

    fitness, ref, cs_fit = _predict_context(activities, profile, today, cfg)
    vdot = fitness.vdot
    pace_source = f"current fitness (VDOT {vdot:.1f})" if vdot is not None else None
    if vdot is None and profile.vdot is not None:
        vdot = profile.vdot
        pace_source = f"all-time best VDOT {vdot:.1f} (no recent qualifying efforts)"
    if vdot is None:
        pace_source = "duration and effort only (no fitness estimate)"

    results: dict = {
        "fitness": {"vdot": fitness.vdot, "confidence": fitness.confidence,
                    "n_efforts": fitness.n_efforts},
        "pace_source": pace_source,
        "horizon_days": cfg.plan_detail_horizon_days,
    }
    warnings: list[str] = []

    current_weekly_m = periodization.recent_weekly_m(activities, today, cfg)

    # Goals -> emphasis + feasibility
    emphasis, conflict_warnings = goals_mod.blend_emphasis(list(spec.goals), cfg)
    warnings.extend(conflict_warnings)
    results["emphasis"] = emphasis

    goal_entries = []
    peak_target_m = None
    for goal in spec.goals:
        try:
            target = goals_mod.required_fitness(goal, fitness.vdot, profile, cfg)
            verdict = feasibility.assess(target, fitness, today, spec.target_date,
                                         current_weekly_m, cfg)
            goal_entries.append({"goal": goal, "target": target,
                                 "feasibility": verdict})
            if target.required_peak_weekly_m:
                peak_target_m = max(peak_target_m or 0.0, target.required_peak_weekly_m)
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR goal {goal.kind}: {exc}")
            errors += 1
    results["goals"] = goal_entries

    # Phases and volume
    horizon = feasibility.horizon_weeks(today, spec.target_date, cfg)
    phases, phase_warnings = periodization.build_phases(horizon, cfg)
    warnings.extend(phase_warnings)
    volumes, volume_warnings = periodization.weekly_volumes(
        current_weekly_m, peak_target_m, phases, cfg)
    warnings.extend(volume_warnings)

    # Weeks
    primary_long_race = any(
        e["target"].kind == "speed_target" and (e["target"].distance_m or 0) > 21097.5
        for e in goal_entries)
    weeks = []
    start = week_builder.week_start_for(today)
    index = 1
    week_volumes = iter(volumes)
    for phase in phases:
        for _ in range(phase.weeks):
            volume_m = next(week_volumes, volumes[-1] if volumes else 0.0)
            try:
                week = week_builder.build_week(
                    index, phase, volume_m, emphasis, spec.constraints, vdot,
                    profile, start, blackouts, cfg, mp_tail=primary_long_race)
                weeks.append(week)
                warnings.extend(week.warnings)
            except Exception as exc:  # noqa: BLE001
                logger(f"ERROR building week {index}: {exc}")
                errors += 1
            start = start + timedelta(days=7)
            index += 1
    results["weeks"] = weeks
    results["plan_weeks"] = len(weeks)

    # Readiness
    try:
        daily_load = _plan_weekly_load(activities, streams_by_id, profile, cfg)
        attribution = _plan_attribution(activities, wellness, streams_by_id,
                                        profile, cfg, logger)
        results["readiness"] = readiness.readiness_score(
            wellness, daily_load, today, activities=activities, profile=profile,
            attribution=attribution, cfg=cfg)
    except Exception as exc:  # noqa: BLE001
        logger(f"ERROR readiness: {exc}")
        errors += 1
        results["readiness"] = None

    # Detail for the next N days
    horizon_end = date.fromisoformat(str(today)) + timedelta(
        days=cfg.plan_detail_horizon_days)
    detail = []
    ready = results.get("readiness") or readiness.Readiness(None, "unknown", (),
                                                           "default", ())
    for week in weeks:
        for day in week.days:
            day_date = date.fromisoformat(day.date)
            if not (date.fromisoformat(str(today)) <= day_date <= horizon_end):
                continue
            try:
                options = day_options.options_for(day, ready, vdot, profile, cfg)
            except Exception as exc:  # noqa: BLE001
                logger(f"ERROR options for {day.date}: {exc}")
                errors += 1
                continue
            detail.append({"date": day.date, "weekday": day.weekday,
                           "options": options})
    results["detail"] = detail

    # Checkpoints, against the primary goal
    if goal_entries:
        try:
            results["checkpoints"] = checkpoints.schedule_checkpoints(
                weeks, goal_entries[0]["target"], fitness, today, profile,
                spec.target_date, cs_fit, ref, cfg)
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR checkpoints: {exc}")
            errors += 1

    # Volume chart
    chart_paths = []
    if weeks:
        try:
            series = pd.Series({w.index: w.volume_m / 1000.0 for w in weeks})
            chart_paths.append(str(charts.save_line_chart(
                {"weekly_km": series}, "Planned weekly volume", "km",
                out_dir / "plan_volume.png")))
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR volume chart: {exc}")
            errors += 1
    results["chart_paths"] = chart_paths

    # Tracked-metric trend for any goal with no numeric target to score against.
    if any(e["feasibility"].verdict == "not_applicable" for e in goal_entries):
        try:
            results["progress"] = _progress_trend(activities, streams_by_id,
                                                  profile, cfg)
        except Exception as exc:  # noqa: BLE001
            logger(f"ERROR progress trend: {exc}")
            errors += 1

    results["warnings"] = warnings
    if not weeks:
        results["note"] = "insufficient data or constraints to build a plan"

    report = plan_reports.write_plan_report(results, out_dir)
    logger(f"plan: {len(weeks)} weeks, {len(detail)} detailed days, {errors} errors")
    return {"weeks": len(weeks), "report": str(report), "errors": errors}
```

Add `from datetime import date` to the top-level imports of `cli.py` (it is
currently imported locally inside `main`); leave the local import in `main` alone
or remove it once the top-level one exists — do not leave both shadowing.

- [ ] **Step 4: Add the `plan` subparser to `main`**

After the `predict` subparser block (`cli.py:266-273`), add:

```python
    pl = sub.add_parser("plan", help="Generate an adaptive training plan.")
    pl.add_argument("--data-dir", default="data")
    pl.add_argument("--out-dir", default="data/analysis")
    pl.add_argument("--spec", default="data/plan_spec.json",
                    help="Path to the goal/constraints JSON spec.")
    pl.add_argument("--init", action="store_true",
                    help="Write a commented template spec and exit.")
```

And in the dispatch section, after the `predict` branch:

```python
    if args.command == "plan":
        if args.init:
            try:
                path = plan_spec.write_template(args.spec)
            except plan_spec.PlanSpecError as exc:
                print(str(exc))
                return 1
            print(f"Template spec written to {path}; edit it, then re-run `plan`.")
            return 0
        try:
            summary = run_plan(args.data_dir, args.out_dir, args.spec,
                               today=date.today().isoformat())
        except plan_spec.PlanSpecError as exc:
            print(f"Invalid plan spec: {exc}")
            return 1
        print(f"Plan written to {summary['report']}")
        return 0
```

- [ ] **Step 5: Run the full suite**

Run: `.venv/bin/python -m pytest -q -W error::FutureWarning`
Expected: PASS. The per-task counts above sum to roughly 164 new tests, so the
total lands near 290 (126 existing + the new ones). Treat that as a sanity
check, not an exact target — the requirement is that everything passes and no
previously passing test broke.

- [ ] **Step 6: Verify the CLI works end to end by hand**

```bash
.venv/bin/python -m running_analysis plan --init --spec /tmp/claude-1000/plan_spec.json
.venv/bin/python -m running_analysis plan --help
```
Expected: the first writes a template and prints its path; the second lists
`--data-dir`, `--out-dir`, `--spec`, `--init`.

- [ ] **Step 7: Commit**

```bash
git add running_analysis/cli.py tests/analysis/test_cli.py
git commit -m "feat: wire plan subcommand with spec init and per-stage resilience"
```

---

### Task 14: Documentation

**Files:**
- Modify: `CLAUDE.md` (module map, output section, status)
- Modify: `README.md` (usage)

**Interfaces:**
- Consumes: the finished subsystem. Produces no code.

- [ ] **Step 1: Extend the `running_analysis/` module map in `CLAUDE.md`**

Add these rows to the table, after the `predict_reports.py` row:

```markdown
| `plan_spec.py` | Training-plan goal/constraint model + JSON load/validation (`PlanSpecError`) and the `--init` template. **The only stored plan state** — editing the file is how a plan adapts. |
| `goals.py` | Goal → required fitness (VDOT or peak weekly volume) + session emphasis profile; primary-weighted blending; conflict detection. |
| `feasibility.py` | Verdict ladder (comfortable/realistic/ambitious/out-of-reach/not-applicable) + earliest realistic date. Always plans anyway. |
| `periodization.py` | Trailing weekly volume, phase sequence (base/build/peak/taper), capped volume ramp with down-weeks. |
| `sessions.py` | Session catalogue (easy/long/T/I/R/MP/recovery/checkpoint) with paces, expected HR, estimated TRIMP. Memoizes `zones.pace_zones`. |
| `week_builder.py` | Places a week's sessions onto available days within per-day time budgets, honouring hard-day spacing. |
| `readiness.py` | Composite readiness (wellness z-scores + ACWR + days-since-hard); wellness weights personalized by `factors` when available. |
| `day_options.py` | 2–3 session variants per day (harder/as-planned/easier), exactly one recommended by the readiness band. |
| `checkpoints.py` | Checkpoint time trials with time/pace/HR predicted **at the checkpoint's own future date**. |
| `plan_reports.py` | `plan.md` + `plan_overview.csv` / `plan_detail.csv` / `plan_checkpoints.csv` / `plan_progress.csv`. |
```

Update the `cli.py` row to mention the third subcommand:

```markdown
| `cli.py` | `run_analysis(...)`, `run_prediction(...)`, `run_plan(...)` (impure inputs injected) + `main()` argparse. Subcommands `analyze`, `predict`, `plan` (`--spec`, `--init`). |
```

- [ ] **Step 2: Add plan conventions to the "Conventions" section of `CLAUDE.md`**

Append to the analysis-layer bullet list:

```markdown
- **Plan paces come from *current* fitness VDOT, never `profile.vdot`.**
  `athlete.derive_profile` takes a `max()` over all history, so `profile.vdot` is
  an all-time best that would prescribe paces the runner cannot hold today. It is
  only a labelled fallback when no recent qualifying effort exists.
- **The training plan is stateless.** `data/plan_spec.json` is the only stored
  state; every `plan` run re-derives the whole plan from it plus the current CSVs.
  There is no plan state file and no adherence log — actual training is read back
  from `activities.csv`. Never add in-place plan mutation.
```

- [ ] **Step 3: Add the new gotchas to "Non-obvious gotchas" in `CLAUDE.md`**

```markdown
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
```

- [ ] **Step 4: Update the Output and Status sections of `CLAUDE.md`**

In the Output section, extend the analysis line:

```markdown
Analysis, under `data/analysis/` (gitignored): `report.md`, `predictions.md`,
`plan.md` plus companion CSVs (`factor_importances.csv`, `progression_*.csv`,
`training_load_*.csv`, `race_predictions.csv`, `splits_*.csv`,
`plan_overview.csv`, `plan_detail.csv`, `plan_checkpoints.csv`,
`plan_progress.csv`) and chart PNGs
(`perf_trend.png`, `plan_volume.png`). The plan reads `data/plan_spec.json`,
which the user owns and edits (`plan --init` writes a template).
```

Replace the training-plan follow-up bullet in Status with:

```markdown
- Training-plan generation (`plan` subcommand) is built and unit-tested: goals
  and constraints from `data/plan_spec.json`, periodized phases and volume ramp,
  per-day session options modulated by readiness, and checkpoint time trials.
  Like the rest of the layer it has **not** been validated against a real Garmin
  export yet.
```

- [ ] **Step 5: Document the `plan` subcommand in `README.md`**

Add a usage section next to the existing `analyze` / `predict` examples:

````markdown
### Training plans

```bash
# 1. create a goal file (writes a documented template)
.venv/bin/python -m running_analysis plan --init

# 2. edit data/plan_spec.json — set your goals, days, and time available

# 3. generate the plan; re-run any time to adapt it to new data
.venv/bin/python -m running_analysis plan
```

Goals (`goals[].kind`, first is primary): `lower_hr`, `higher_vo2max`,
`endurance_target` (distance or time without stopping), `speed_target`.
Optional `target_date`, preferred training days, minutes available per day, and
blackout ranges. Output: `data/analysis/plan.md` with a full-horizon progression
overview, concrete sessions for the next 14 days with 2–3 options each, and
checkpoint time trials carrying predicted time, pace and heart rate.

The plan is regenerated from scratch on every run — the spec file is the only
stored state, so editing it is how the plan adapts.
````

- [ ] **Step 6: Verify the suite and docs are consistent**

Run: `.venv/bin/python -m pytest -q -W error::FutureWarning`
Expected: PASS, all tests green.

Confirm every module listed in the `CLAUDE.md` table exists:

```bash
ls running_analysis/*.py | wc -l   # expect 22 modules
```

- [ ] **Step 7: Commit**

```bash
git add CLAUDE.md README.md
git commit -m "docs: document the training plan subsystem and plan subcommand"
```

---

## Verification

After Task 14, confirm the whole subsystem end to end before considering the plan
complete:

- [ ] `.venv/bin/python -m pytest -q -W error::FutureWarning` — all tests pass, output pristine
- [ ] `.venv/bin/python -m running_analysis plan --init --spec /tmp/claude-1000/spec.json` — writes a template
- [ ] `.venv/bin/python -m running_analysis analyze --help && .venv/bin/python -m running_analysis predict --help && .venv/bin/python -m running_analysis plan --help` — all three subcommands present
- [ ] `git log --oneline` shows one focused commit per task
- [ ] Spot-check a generated `plan.md`: the weekly volume ramp never jumps more than 8 % between rising weeks, quality days are ≥48 h apart, and every checkpoint carries a predicted time, pace and HR

Then use `superpowers:finishing-a-development-branch` to decide how to integrate.
