# Running Prediction Engine — Design

**Date:** 2026-07-18
**Branch:** `personal-data-analysis`
**Status:** Approved (brainstorm), pending implementation plan

## Context

`running_analysis/` currently ships the **descriptive-analysis foundation**
(athlete profile, VDOT/zones, GAP, training load, performance index, factor
attribution, trends, progression). This project builds the **prediction
subsystem** — the second of the two downstream projects called out in
`CLAUDE.md`, and a prerequisite for the third (adaptive training-plan
generation, a later cycle).

It reuses the foundation's VDOT math (`zones.vdot_from_effort`,
`zones.velocity_at_vdot`, `zones.pct_vo2max_at_time`) and critical-speed fit
(`trends.fit_critical_speed`) **unchanged**. It reads data only through
`loaders.py`. It follows the foundation's discipline: pure functions with
injected I/O, grounded/citeable constants in `config.py`, small-data
guardrails, graceful degradation, and honest uncertainty labelling.

### Scope

In scope (from `docs/written/personal-analysis-specs.md`, "predictions"):

1. Predict **current** race pace/time at 5 K, 10 K, 21.1 K (half), 42.2 K
   (marathon), with **optimized per-km splits** to hit the predicted time.
2. Predict **potential** race pace/time at a specified distance on a specified
   **future date**, assuming recent training continues.
3. Predict the **effect on pace and heart rate** for a specified distance
   after a specified **break** from running (detraining).

Out of scope (later cycle): training-plan generation. This engine deliberately
exposes the primitives that project will consume (current fitness, race-time
models, projection, detraining).

## Decisions (locked during brainstorming)

| # | Decision | Choice |
|---|----------|--------|
| 1 | Race-time model | **VDOT primary + ensemble cross-check** (VDOT central; Critical-Speed and Riegel bound a range) |
| 2 | Current-fitness input | **Time-weighted recent form** — EWMA over recent *qualifying* effort VDOTs |
| 3 | Optimized splits | **Even + slight-negative, distance-aware** (5K/10K/HM last third ~1% faster; marathon small late fade) |
| 4 | Future-date projection | **Trend extrapolation, capped + widening uncertainty band** |
| 5 | Break/detraining | Published detraining model (Mujika & Padilla 2000; Coyle 1984): exponential VDOT decay + submaximal HR rise |
| 6 | Interface | New `predict` subcommand + stdout tables + `predictions.md`/CSVs; current race table also folded into the `analyze` report |

## Architecture

New flat modules under `running_analysis/`, matching the existing
one-purpose-per-file convention. Each is pure and independently testable;
`cli.main()` is the only place touching the real world.

| Module | Responsibility | Reuses |
|--------|----------------|--------|
| `race_fitness.py` | Current-fitness estimate (EWMA of qualifying-effort VDOTs) + recent VDOT trend slope | `zones.vdot_from_effort` |
| `race_models.py` | VDOT / Critical-Speed / Riegel race-time models + ensemble → central time & range | `zones.velocity_at_vdot`, `trends.fit_critical_speed` |
| `pacing.py` | Optimized per-km split plan (even + slight-negative, distance-aware) | — |
| `scenarios.py` | Future-date projection + break/detraining effect | `race_models`, `race_fitness` |
| `predict_reports.py` | Markdown + CSV assembly for predictions | mirrors `reports.py` |
| `cli.py` (extend) | `run_prediction(...)` orchestration; `predict` subparser; shared `current_race_table()` fed into `analyze` too | — |
| `config.py` (extend) | New citeable defaults | — |

Data flow: `loaders` → `race_fitness` → `race_models` → (`pacing`, `scenarios`)
→ `predict_reports`.

Standard distances (metres): 5 000, 10 000, 21 097.5, 42 195.

## Component detail

### `race_fitness.py`

VDOT derived from a single run is only meaningful for **near-maximal** efforts
(the Daniels formula assumes race effort). EWMA-ing every run would let easy
jogs drag the estimate down, so we filter to **qualifying efforts** first.

- `effort_vdots(activities, profile, cfg) -> pd.DataFrame`
  Columns `start_time_local` (datetime), `vdot` (float). Include a run only if:
  distance ≥ `pred_min_effort_dist_m`; a valid `duration_s`; **and** the run's
  intensity `(avg_hr − HRrest)/(HRmax − HRrest) ≥ pred_effort_hrr_floor`; and it
  falls within `pred_recency_window_days` of `today`. Uses activities columns
  only (`distance_m`, `duration_s`, `avg_hr`) — no stream dependency.
- `current_vdot(effort_vdots_df, today, cfg) -> CurrentFitness`
  EWMA over qualifying efforts by date with half-life `pred_fitness_halflife_days`
  (weight `0.5 ** (age_days / halflife)`); returns
  `CurrentFitness(vdot, slope_per_week, n_efforts, confidence)`.
  `slope_per_week` = OLS slope of `vdot` vs. time-in-weeks (0.0 with fewer than
  `pred_min_trend_efforts` efforts). Confidence:
  `insufficient` (0 efforts, `vdot=None`) → `low` (< `pred_min_effort_efforts`,
  or filter had to be widened) → `moderate` (≥ that many).
- Fallback: if 0 qualifying efforts, widen by lowering the HRR floor once
  (to `pred_effort_hrr_floor_relaxed`) and dropping distance to the min; if
  still none, return `vdot=None` (callers report "not enough data").

Depends on `AthleteProfile` for HRmax/HRrest. If those are `None`, intensity
filtering can't run → fall back to distance+recency filter only, confidence
capped at `low`.

### `race_models.py`

Pure functions, velocity in m/min internally (foundation convention).

- `vdot_race_time(vdot, dist_m) -> float` — time (s). Solve for `t_min` such
  that `velocity_at_vdot(vdot, t_min*60) * t_min == dist_m` via
  `scipy.optimize.brentq` over a bounded time interval. Inverse of the
  foundation's `velocity_at_vdot`; round-trips with it.
- `riegel_time(ref_dist_m, ref_time_s, target_dist_m, exp=cfg.riegel_exponent) -> float`
  — `ref_time * (target/ref) ** exp`.
- `cs_race_time(cs, d_prime, dist_m) -> float | None` — `(dist − D′)/cs`;
  returns `None` if non-positive (distance below `D′`).
- `ensemble_race_time(vdot, dist_m, cs_fit=None, ref_effort=None, cfg) -> RacePrediction`
  Central = VDOT time. Also compute CS time (if `cs_fit` valid) and Riegel time
  (if a `ref_effort=(dist,time)` is given, typically the best recent effort).
  `low_s`/`high_s` = min/max across all **available** model times. With only
  VDOT available, `low==high==central` and confidence drops. Marathon
  (`dist_m == 42195`) always attaches the endurance caveat and does **not** let
  a wild CS extrapolation widen the band beyond a sanity multiple of the VDOT
  estimate.

`RacePrediction` (frozen dataclass): `distance_m`, `central_time_s`, `low_s`,
`high_s`, `pace_s_per_km` (from central), `per_model: dict[str, float | None]`,
`confidence: str`, `caveats: list[str]`.

### `pacing.py`

- `optimized_splits(dist_m, total_time_s, cfg) -> pd.DataFrame`
  Columns: `km` (1-indexed; final row is the partial km for 21.1/42.2),
  `segment_m`, `target_pace_s_per_km`, `cum_time_s`.
  Baseline even pace = `total_time_s / dist_m`. Strategy:
  - **5K/10K/HM (and any dist ≤ HM):** run the final third at
    `(1 − split_negative_frac)` × even pace (faster), the first two-thirds
    proportionally slower, so the total is preserved (renormalize the two
    segments' paces so `sum(segment_time) == total_time_s` exactly).
  - **Marathon (> HM):** even through 3/4, then allow the final quarter to fade
    to `(1 + split_marathon_fade_frac)` × even pace (slower), renormalized to
    preserve the total.
  Returns a `df.attrs["rationale"]` one-liner ("Even effort with a slight
  negative split…" / "…realistic late-race fade").
  Guarantee (asserted in tests): `abs(cum_time_s.iloc[-1] − total_time_s) < 1e-6`.

### `scenarios.py`

- `project_to_date(current_fitness, today, target_date, dist_m, cfg, cs_fit=None, ref_effort=None) -> ProjectedRace`
  `weeks = max(0, (target_date − today).days / 7)`.
  `slope = min(current_fitness.slope_per_week, proj_max_vdot_gain_per_week)`
  (cap the **upside**; a negative observed slope is kept as-is — honest).
  `vdot_mid = current_vdot + slope*weeks`.
  Uncertainty (VDOT units):
  `band = proj_vdot_uncertainty_base + proj_vdot_uncertainty_per_week * weeks`;
  `vdot_low = vdot_mid − band`, `vdot_high = vdot_mid + band`.
  Feed all three through `ensemble_race_time` for `dist_m`; assemble a
  `ProjectedRace(target_date, dist_m, mid: RacePrediction, low_time_s,
  high_time_s, weeks, assumptions: list[str])`. Assumption line: "assumes recent
  training load sustained; projection capped at physiological gain rate."
- `detrain(current_vdot, break_days, dist_m, profile, cfg, cs_fit=None, ref_effort=None) -> DetrainEffect`
  VDOT decay toward a floor:
  `vdot_floor = current_vdot * detrain_floor_frac`;
  `vdot_after = vdot_floor + (current_vdot − vdot_floor) * exp(−break_days / detrain_tau_days)`.
  Race time before vs. after for `dist_m` (via `ensemble_race_time`) → Δtime,
  Δpace.
  **HR effect:** submaximal HR at a *fixed* pace rises as fitness falls. Model
  the fractional rise as
  `hr_rise_frac = detrain_submax_hr_rise_frac * (1 − vdot_after/current_vdot) / (1 − detrain_floor_frac)`
  (0 at no break, → `detrain_submax_hr_rise_frac` at full detraining), applied
  to the HR **reserve**: `Δhr_bpm ≈ hr_rise_frac * (HRmax − HRrest)` (0 / `None`
  if profile HR is missing). Returns `DetrainEffect(break_days, dist_m,
  vdot_before, vdot_after, time_before_s, time_after_s, pace_delta_s_per_km,
  hr_rise_bpm, caveats)`.

### `predict_reports.py`

`write_prediction_report(results, out_dir) -> Path` mirroring `reports.py`:
markdown `predictions.md` + companion CSVs (`race_predictions.csv`,
`splits_<label>.csv`), and always-rendered caveats. Sections rendered only for
the scenarios actually requested. Also exposes
`render_current_race_table(predictions) -> list[str]` so `reports.py` can embed
the current-fitness race table in the `analyze` report without duplicating
formatting.

### `cli.py` (extend)

- `current_race_table(activities, profile, cfg, today) -> list[RacePrediction]`
  Shared helper: derive current fitness, best recent effort, CS fit, and return
  a `RacePrediction` per standard distance. Called by both `run_analysis`
  (to embed the table) and `run_prediction`.
- `run_prediction(data_dir, out_dir, today, distance_m=None, target_date=None,
  break_days=None, logger=print, cfg=DEFAULTS) -> dict`
  Impure inputs injected (mirrors `run_analysis`). Loads activities/wellness,
  derives profile + current fitness, then:
  - no `distance_m`: current race table for all four standard distances (+
    splits for each).
  - `distance_m` only: that distance + optimized splits.
  - `distance_m` + `target_date`: projection.
  - `distance_m` + `break_days`: detraining effect.
  Writes the report; returns a summary dict `{predictions, report, errors}`.
  Per-scenario `try/except … # noqa: BLE001`, logged and counted, mirroring the
  foundation's resilience.
- `main()` gains a `predict` subparser: `--data-dir` (default `data`),
  `--out-dir` (default `data/analysis`), `--distance` (km float; accepts `5`,
  `10`, `21.1`, `42.2`), `--date` (ISO), `--break-days` (int). `--date` and
  `--break-days` require `--distance`.

### `config.py` additions

All published/citeable defaults, overridable via `dataclasses.replace`:

```
# --- Race prediction: current fitness ---
pred_min_effort_dist_m: float = 1500.0
pred_effort_hrr_floor: float = 0.85        # only ≥ threshold-effort runs define VDOT
pred_effort_hrr_floor_relaxed: float = 0.75  # one-step widen if no qualifying efforts
pred_recency_window_days: float = 180.0
pred_fitness_halflife_days: float = 18.0
pred_min_effort_efforts: int = 3           # ≥ this ⇒ 'moderate' confidence
pred_min_trend_efforts: int = 4            # ≥ this ⇒ compute a trend slope

# --- Race models ---
riegel_exponent: float = 1.06              # Riegel 1981

# --- Optimized splits ---
split_negative_frac: float = 0.01          # last third ~1% faster (≤ HM)
split_marathon_fade_frac: float = 0.02     # marathon final quarter ~2% slower

# --- Future-date projection ---
proj_max_vdot_gain_per_week: float = 0.5   # physiological upside cap
proj_vdot_uncertainty_base: float = 0.5
proj_vdot_uncertainty_per_week: float = 0.15

# --- Detraining (Mujika & Padilla 2000; Coyle 1984) ---
detrain_tau_days: float = 20.0
detrain_floor_frac: float = 0.70           # VDOT asymptote as frac of current
detrain_submax_hr_rise_frac: float = 0.10  # max fractional submax-HR rise at full detrain
```

## Error handling & degradation

- No qualifying efforts / `vdot is None` → report "not enough data to predict"
  for that section; other requested sections still render.
- Missing HRmax/HRrest → intensity filter and detraining HR effect degrade to
  distance/recency filter and `hr_rise_bpm=None`; confidence capped at `low`.
- CS fit insufficient / Riegel reference absent → ensemble runs on VDOT alone,
  confidence lowered, `low==high==central`.
- Marathon predictions always carry the extrapolation caveat.
- Every scenario in `run_prediction` is wrapped in an intentional broad
  `except Exception  # noqa: BLE001`, logged and counted.

## Testing

Mirror modules under `tests/analysis/`; synthetic fixtures, no network, no real
data files. Pytest must stay warning-clean
(`pytest -W error::FutureWarning`).

- `test_race_fitness.py`: qualifying-effort filter (easy runs excluded), EWMA
  weights recent efforts more, recency window enforced, trend slope sign,
  graceful fallback / confidence ladder, HR-missing path.
- `test_race_models.py`: `vdot_race_time` round-trips `velocity_at_vdot`; known
  Riegel values; CS linearity and `None` below `D′`; ensemble central == VDOT
  and range brackets available models; marathon caveat present.
- `test_pacing.py`: splits sum exactly to total; ≤HM final third faster than
  first two-thirds; marathon final quarter slower; row count matches distance.
- `test_scenarios.py`: projection slope cap enforced; band widens with horizon;
  negative slope preserved; detraining decay monotonic in `break_days` and
  bounded by floor; `hr_rise_bpm` monotonic and 0 at `break_days=0`.
- Extend `test_cli.py`: `predict` with none/one/date/break-days args writes a
  report and degrades gracefully on thin data; `analyze` report includes the
  current race table.
- Extend `test_reports.py`: prediction report renders requested sections + CSVs
  + caveats.

## Scientific grounding (citations)

- **VDOT / %VO₂max–time / velocity–VO₂:** Daniels & Gilbert, *Oxygen Power*
  (1979); Daniels, *Running Formula* (3rd ed.). Already implemented in
  `zones.py`.
- **Critical Speed / D′:** Monod & Scherrer (1965); Jones et al. (2010).
  Foundation `trends.fit_critical_speed`.
- **Riegel endurance exponent 1.06:** Riegel, *Athletic records and human
  endurance* (1981).
- **Even/negative-split optimality:** observed in elite endurance racing;
  even-effort pacing minimizes time given a fixed anaerobic reserve.
- **Detraining (VO₂max decay, submaximal HR rise):** Coyle et al. (1984);
  Mujika & Padilla, *Detraining* Parts I–II (2000). Short-term detraining shows
  a rapid early VO₂max decline decelerating toward a floor; stroke volume /
  plasma-volume loss raises submaximal HR at a fixed workload.

All numeric defaults live in `config.py` and are overridable.

## Non-goals / YAGNI

- No course-elevation profile input for splits (flat assumption; GAP already
  handles per-run grade elsewhere).
- No Banister load-simulation for projection (foundation flags it fragile;
  chose capped trend extrapolation).
- No calibration/back-testing harness in this cycle (predictions carry ranges
  and confidence instead).
- No training-plan generation (next cycle; this engine feeds it).
