# Race Prediction + Training Plans Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add the race-prediction and training-plan subsystem the foundation spec deferred — a `race` subcommand that projects a finish time for every week between now and race week with an uncertainty band, generates the periodized block that produces that projection, rates the probability of hitting a goal time, and reflows both around declared future inactivity.

**Architecture:** Six new pure modules (`efforts`, `fitness`, `projection`, `racetime`, `raceplan`, `race_html`) on top of the existing foundation, plus a `run_race(...)` orchestrator in `cli.py` sharing its load path with `run_analysis`. Fitness is observed per run via %HRR≈%VO2R, maximal efforts are extracted from inside streams, the trajectory is a validated Banister impulse-response fit with a damped-trend fallback, and race time is an ensemble of Daniels / Riegel / critical speed / Tanda.

**Design spec:** `docs/superpowers/specs/2026-09-06-race-prediction-and-training-plans-design.md` — the citation source for every constant added by this plan.

**Tech Stack:** Python 3.14, pandas, numpy, scipy, scikit-learn (all already declared); pytest, ruff. No new dependencies.

**Deviation from the foundation plan's format:** tasks below give complete *interfaces*, *algorithms* and *test specifications* rather than full verbatim module source. The science is pinned precisely (formulas, constants, published values to assert against); the code is not pre-written, because ~6000 lines of unexecuted Python in a plan document drifts from what gets committed. Every other convention — the 5-step TDD rhythm, `Run:`/`Expected:` lines, one commit per task — is unchanged.

## Global Constraints

- **Always invoke Python through the venv:** `.venv/bin/python`. Never global (PEP 668).
- **Dependencies are closed.** `numpy`, `pandas`, `scipy`, `scikit-learn`, `matplotlib` only. Do not add a package; if a task seems to need one, it is the wrong approach.
- **`loaders.py` is the only module that touches the CSVs.** New modules take frames, never paths.
- **Every metric function takes `cfg: AnalysisConfig = DEFAULTS` as its last parameter**, and every constant lives in `AnalysisConfig` with a citation. A literal at a call site is a bug.
- **Return `None`, don't raise and don't return NaN.** A metric whose input cannot support it returns `None`; callers read that as "not scored" and skip.
- **Every contested result carries its tier**, and the tier travels with the value (`ResponseFit.confidence`, `RacePrediction.confidence`, `RacePlan.confidence`, `df.attrs['confidence']`).
- **`garmin_export/` is untouched.** No cross-package import: `running_analysis` never imports `garmin_export`.
- **`analyze`'s output must not change.** `report.html` and `report.md` are byte-identical before and after this work; the only edit to `html_report.py` is a mechanical rename.
- **Tests:** real file I/O via `tmp_path`, synthetic data built inline, injected fakes, **no mocking**. Assert against published table values or an independent re-derivation, never against the implementation's own output. Run with `-W error::FutureWarning` — warnings are failures.
- **Style:** new modules are ruff-clean (single quotes, Google docstrings, 88 cols). `cli.py` and `config.py` are pre-ruff files — add to them in *their* local style (double quotes) and do **not** reformat; CLAUDE.md requires the formatting pass stay out of a feature change.
- **Git:** work on `predictions` (already branched off `main`, currently level with it). Conventional commits. Never commit to `main`. End commit messages with the `Co-Authored-By:` trailer.

## Shared signatures (defined across tasks; repeated here so tasks read in any order)

```python
# efforts.py
MMP_COLUMNS: list[str]  # ['duration_s','distance_m','speed_mps','activity_id','start_time_local','avg_hr','hr_frac']
def mean_maximal_curve(streams_by_id: dict[str, pd.DataFrame], activities: pd.DataFrame, profile: AthleteProfile, cfg=DEFAULTS) -> pd.DataFrame
def maximal_efforts(curve: pd.DataFrame, cfg=DEFAULTS) -> list[tuple[float, float]]   # (distance_m, time_s), HR-gated

# fitness.py
VDOT_SERIES_COLUMNS: list[str]  # ['activity_id','start_time_local','vdot','hr_frac','duration_s']
VO2_REST: float = 3.5           # ml/kg/min
def vdot_series(detail: pd.DataFrame, profile: AthleteProfile, cfg=DEFAULTS) -> pd.DataFrame          # .attrs['confidence']
def calibrate(series: pd.DataFrame, efforts: list[tuple[float, float]], cfg=DEFAULTS) -> tuple[pd.DataFrame, float | None]
def garmin_crosscheck(series: pd.DataFrame, activities: pd.DataFrame, wellness: pd.DataFrame) -> str | None

# projection.py
@dataclass(frozen=True) class ResponseFit: p0, k1, k2, tau_fitness, tau_fatigue, r2, sigma, n, confidence
PROJECTION_COLUMNS: list[str]   # ['week_start','weeks_out','vdot','vdot_lo','vdot_hi','sigma']
def fit_response(series: pd.DataFrame, daily_load: pd.Series, cfg=DEFAULTS) -> ResponseFit | None
def project(fit, daily_load: pd.Series, future_load: pd.Series, cfg=DEFAULTS) -> pd.DataFrame
def trend_projection(series: pd.DataFrame, weeks: int, inactive_days_by_week: dict[int, float], cfg=DEFAULTS) -> pd.DataFrame
def detrain(vdot: float, days_off: float, cfg=DEFAULTS) -> float
def hold_projection(vdot: float, weeks: int, cfg=DEFAULTS) -> pd.DataFrame

# racetime.py
STANDARD_DISTANCES: dict[str, float]   # {'5k':5000.0,'10k':10000.0,'half':21097.5,'marathon':42195.0}
@dataclass(frozen=True) class PredictionMember: name, time_s, sigma_s, source, unavailable_reason
@dataclass(frozen=True) class RacePrediction: distance_m, time_s, lo_s, hi_s, interval_pct, vdot, members, confidence, caveat
def time_at_vdot(vdot: float, distance_m: float) -> float | None        # brentq fixed point
def riegel_exponent(curve: pd.DataFrame, distance_m: float, cfg=DEFAULTS) -> tuple[float, int]
def tanda_pace(weekly_km: float, train_pace_s_per_km: float, cfg=DEFAULTS) -> float
def predict_time(vdot, distance_m, *, curve=None, cs_fit=None, weekly_km=None, train_pace=None, sigma_vdot=0.0, temp_c=None, cfg=DEFAULTS) -> RacePrediction | None

# raceplan.py
PHASES = ('base', 'build', 'peak', 'taper')
@dataclass(frozen=True) class Window: start: date; end: date; retained: float
@dataclass(frozen=True) class WeekProjection: week_start, weeks_to_race, phase, volume_km, easy_km, quality_km, trimp, vdot, vdot_lo, vdot_hi, predicted_s, lo_s, hi_s, inactive, note, sessions
@dataclass(frozen=True) class GoalAssessment: goal_s, goal_pace_s_per_km, probability, verdict, tier, required_vdot, required_gain_per_week, max_plausible_gain_per_week, achievable_time_s, achievable_date, gaps, suggestions
@dataclass(frozen=True) class RacePlan: race_date, distance_m, distance_label, weeks, prediction, goal, confidence, caveats
def phase_for_week(weeks_to_race: int, total_weeks: int, cfg=DEFAULTS) -> str
def weekly_volumes(current_km, total_weeks, windows, cfg=DEFAULTS) -> list[float]
def volume_to_trimp(detail: pd.DataFrame, cfg=DEFAULTS) -> tuple[float, float] | None   # (trimp_per_km_easy, trimp_per_km_quality)
def build_race_plan(detail, training_load, profile, curve, cs_fit, race_date, distance_m, *, today, windows=(), goal_s=None, temp_c=None, cfg=DEFAULTS) -> RacePlan | None
def assess_goal(plan_weeks, prediction, goal_s, race_date, cfg=DEFAULTS) -> GoalAssessment | None

# cli.py
def _load_context(data_dir, cfg) -> tuple[pd.DataFrame, pd.DataFrame, dict, AthleteProfile, pd.DataFrame]
def run_race(data_dir, out_dir, *, race_date, distance_m, distance_label, goal_s=None, temp_c=None, windows=(), today, logger=print, cfg=DEFAULTS) -> dict

# race_html.py / reports.py
def write_race_report_html(race: dict, out_dir: Path) -> Path      # race_report.html
def write_race_report(race: dict, out_dir: Path, cfg=DEFAULTS) -> Path   # race_report.md
```

---

### Task 1: `config.py` — the `race_*` constants block

**Files:**
- Modify: `src/running_analysis/config.py`
- Test: `tests/analysis/test_config.py`

**Interfaces:**
- Produces: 34 new frozen fields on `AnalysisConfig`, appended as one block after the existing `plan_*` block and before `# Report presentation.`
- Consumes: nothing.

Every field, its default and its Source cell are in the design spec's "New constants" table. Each carries an inline comment naming the citation, matching the existing file's style (double quotes, `# Source — note` above each sub-group).

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_config.py` — append: every `race_*`/`fitness_*`/`riegel_*`/`tanda_*`/`mmp_*` field exists with the documented default; `AnalysisConfig` is still frozen (`dataclasses.replace` works, direct assignment raises `FrozenInstanceError`); `race_tau_grid` contains the existing `(banister_tau_fitness, banister_tau_fatigue)` pair so the grid brackets the current default; `riegel_k_min < riegel_k_prior < riegel_k_marathon_prior < riegel_k_max`; `fitness_hr_frac_min < fitness_hr_frac_max`; `0 < race_taper_volume_share < 1`.

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_config.py -v`
Expected: FAIL — `AttributeError: 'AnalysisConfig' object has no attribute 'race_maximal_hr_frac'`.

- [ ] **Step 3: Write minimal implementation**

Add the block to `config.py` in that file's existing style.

- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_config.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/running_analysis/config.py tests/analysis/test_config.py
git commit -m "feat: add race-prediction constants to AnalysisConfig"
```

---

### Task 2: `efforts.py` — maximal efforts from inside the streams

**Files:**
- Create: `src/running_analysis/efforts.py`
- Test: `tests/analysis/test_efforts.py`

**Interfaces:**
- Consumes: `config.DEFAULTS`, `athlete.AthleteProfile`, the stream frames from `loaders.iter_streams`.
- Produces: `mean_maximal_curve(...)`, `maximal_efforts(...)`, `MMP_COLUMNS`.

**Algorithm.** For each stream with `elapsed_s` and `distance_m` and at least 2 rows, and for each duration `d` in `cfg.mmp_durations_s` not exceeding the stream's span: find the window maximising `distance_m[j] - distance_m[i]` where `elapsed_s[j] - elapsed_s[i] >= d`. Take `j = np.searchsorted(elapsed_s, elapsed_s + d)` vectorised over `i`, so it is one pass per duration, not O(n²). Mean HR over the window comes from the `hr` column when present; `hr_frac` needs `profile.hr_max`/`hr_rest` and is `None` without them. Keep the best window per (duration, activity), then the best across activities. `maximal_efforts` filters to `hr_frac >= cfg.race_maximal_hr_frac` and returns `(distance_m, duration_s)` tuples — the exact input shape `trends.fit_critical_speed` takes.

**Gotchas to respect:** distance-based windowing, not `speed_mps` rolling means (undefined across GPS gaps); streams are full-resolution but not guaranteed evenly sampled, hence `searchsorted` rather than fixed index offsets; a stream shorter than the shortest duration contributes nothing rather than a partial window.

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_efforts.py`: a synthetic 1800 s stream at 3.0 m/s with a known 300 s surge at 5.0 m/s embedded at t=600 recovers `speed_mps ≈ 5.0` at duration 300 and a lower speed at duration 600 (independently hand-computed as the best 600 s window containing the surge); an all-easy stream yields no maximal effort at `race_maximal_hr_frac`; an HR-less stream still yields a curve but `hr_frac` is `None` and `maximal_efforts` returns `[]`; an empty `streams_by_id` returns an empty frame with `MMP_COLUMNS`; a stream shorter than the shortest duration contributes no row.

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_efforts.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'running_analysis.efforts'`.

- [ ] **Step 3: Write minimal implementation**
- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_efforts.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/running_analysis/efforts.py tests/analysis/test_efforts.py
git commit -m "feat: extract mean-maximal pace curve from activity streams"
```

---

### Task 3: `fitness.py` — a VDOT observation per run

**Files:**
- Create: `src/running_analysis/fitness.py`
- Test: `tests/analysis/test_fitness.py`

**Interfaces:**
- Consumes: `runs.run_detail_table`'s frame, `athlete.AthleteProfile`, `zones.vo2_at_velocity`, `zones.vdot_from_effort`, `environment.neutralize_pace_for_temp`.
- Produces: `vdot_series(...)`, `calibrate(...)`, `garmin_crosscheck(...)`, `VDOT_SERIES_COLUMNS`, `VO2_REST`.

**Algorithm** — spec §"`fitness.py`". The four gates (`hr_frac` range, duration floor, decoupling ceiling, and a positive finite GAP) each drop the run rather than emitting NaN. `calibrate` returns `(series, delta)` with `delta=None` when there are no maximal efforts, and sets `series.attrs['confidence']` to `'calibrated'` or `'uncalibrated'` plus `attrs['caveat']`.

**Gotcha:** `detail['gap_pace_s_per_km']` is *not* temperature-neutralised (only `performance_index` does that, internally). Neutralise here using `detail['temperature_c']`, and skip neutralisation when the temperature is missing rather than assuming a value.

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_fitness.py`: a synthetic run at a known GAP and a known `hr_frac` recovers a hand-computed VDOT (compute the expected value independently in the test from `VO2_REST + (vo2_at_velocity(v) - VO2_REST)/hr_frac`, not from the module); an `hr_frac` below `fitness_hr_frac_min` and one above `_max` are both dropped; a run under `fitness_min_duration_s` is dropped; a run whose `decoupling_pct` exceeds the ceiling is dropped; a run with a missing `temperature_c` is still scored; a profile with `hr_max=None` returns an empty frame with `VDOT_SERIES_COLUMNS` and a caveat; `calibrate` with a known maximal effort shifts the series by exactly the expected offset; `calibrate` with no efforts leaves the series untouched and reports `uncalibrated`.

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_fitness.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'running_analysis.fitness'`.

- [ ] **Step 3: Write minimal implementation**
- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_fitness.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/running_analysis/fitness.py tests/analysis/test_fitness.py
git commit -m "feat: derive a VDOT observation from every heart-rate-equipped run"
```

---

### Task 4: `racetime.py` — the race-time ensemble

**Files:**
- Create: `src/running_analysis/racetime.py`
- Test: `tests/analysis/test_racetime.py`

**Interfaces:**
- Consumes: `zones.velocity_at_vdot` (finally wired up), `trends.CriticalSpeedFit`, `environment.temp_slowdown_pct`, the `efforts` curve.
- Produces: `time_at_vdot`, `riegel_exponent`, `tanda_pace`, `predict_time`, `PredictionMember`, `RacePrediction`, `STANDARD_DISTANCES`.

**Algorithm** — spec §"`racetime.py`". `time_at_vdot` is the fixed point `velocity_at_vdot(vdot, t) * t/60 == D`, monotone in `t`, solved with `brentq` over a bracket derived from plausible velocity bounds. `riegel_exponent` fits `log t = a + k log d` over the curve, requires ≥3 points spanning ≥3x in duration, clamps to `[riegel_k_min, riegel_k_max]` and shrinks toward the prior as `(n*k_fit + 3*k_prior)/(n+3)`. Members are combined by inverse-variance weighting with `sigma_ensemble = spread/2`.

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_racetime.py` — all three headline assertions are against independently derived values, per house habit:
- `time_at_vdot` round-trips `zones.vdot_from_effort`: for VDOT `v = vdot_from_effort(5000, 1200)`, `time_at_vdot(v, 5000) ≈ 1200` within 5 s.
- Riegel at `k=1.06`: 10 km in 40:00 predicts a half marathon of 1:28:16 (`2400 * (21097.5/10000)**1.06`, computed in the test).
- Tanda at `K=70`, `P=270`: `17.1 + 140*exp(-0.0053*70) + 0.55*270 = 262.2` s/km, i.e. a marathon near 3:04:2x — computed in the test from the formula, asserted against the module.
- Critical speed is used inside its window and refused outside it (a marathon never uses the CS member; `d_prime <= 0` disqualifies it).
- Spread widens the band: two members 6% apart produce a wider `hi_s - lo_s` than two members 1% apart.
- A single available member drops the confidence tier.
- `predict_time` returns `None` for `vdot=None`, for a non-positive distance, and when every member is unavailable — and each unavailable member records a `unavailable_reason`.
- A supplied `temp_c` above `cfg.temp_opt_c` slows the prediction; at or below it, it does not.

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_racetime.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'running_analysis.racetime'`.

- [ ] **Step 3: Write minimal implementation**
- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_racetime.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/running_analysis/racetime.py tests/analysis/test_racetime.py
git commit -m "feat: predict race time from an ensemble of Daniels, Riegel, CS and Tanda"
```

---

### Task 5: `projection.py` — the fitness trajectory

**Files:**
- Create: `src/running_analysis/projection.py`
- Test: `tests/analysis/test_projection.py`

**Interfaces:**
- Consumes: `load.fitness_fatigue`, `load.daily_load_series`, `sklearn.model_selection.TimeSeriesSplit`, `scipy.optimize.lsq_linear`.
- Produces: `ResponseFit`, `fit_response`, `project`, `trend_projection`, `detrain`, `hold_projection`, `PROJECTION_COLUMNS`.

**Algorithm** — spec §"`projection.py`".

**Control for intensity.** `fitness.vdot_series` is biased low *and rises with
intensity* — a true VDOT-50 runner reads ~44 off an easy run and ~48 off a threshold
run (measured in Task 3). Left alone, a block of hard sessions would read as a fitness
gain. The design matrix must therefore carry `hr_frac` as a covariate alongside
`fitness` and `fatigue`, so the intensity effect is absorbed rather than attributed.
Test it: a series whose only change is session mix must not produce a rising projection.

**Gotchas to respect:** `load.fitness_fatigue` is O(n²) — call it once per tau pair (9 calls), never inside the CV loop. `df.attrs` does not survive `reset_index()`, so keep the frames indexed and read `attrs` before any reset. Use `pd.Timedelta(n, unit='D')`, never `pd.Timedelta(days=n)` or `'28D'` (numpy 2.5 DeprecationWarning, a failure under `-W error`).

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_projection.py`:
- **Recovery:** generate a daily load series, compute `fitness_fatigue` with known taus, synthesise `vdot = 40 + 0.05*fitness - 0.09*fatigue` exactly, and assert `fit_response` recovers `k1`/`k2` within tolerance and picks the right tau pair.
- **Rejection:** the same load series with `vdot` drawn from noise is rejected (`fit_response` returns `None`) because out-of-sample R² is below `race_model_min_r2`. This is the guardrail test — without it the whole tier is decoration.
- **Gates:** fewer than `race_model_min_runs`, or a span under `race_model_min_days`, returns `None` before any fitting.
- **Zero future load declines monotonically** under `project`, and fatigue falls faster than fitness (the taper property): performance at day 14 of zero load exceeds performance at day 0.
- **Detraining is in band:** `detrain(50.0, 21)` loses between 4% and 7% of VDOT (the Mujika & Padilla range asserted as a range, not a point).
- **Damping bounds the trend:** a steep observed slope projected 20 weeks out gains less than `race_max_vdot_gain_per_week * 20`, and the marginal weekly gain is strictly decreasing.
- **The band widens with horizon:** `sigma` in week 12 exceeds `sigma` in week 1.
- `hold_projection` is flat and carries the `insufficient` tier.

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_projection.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'running_analysis.projection'`.

- [ ] **Step 3: Write minimal implementation**
- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_projection.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/running_analysis/projection.py tests/analysis/test_projection.py
git commit -m "feat: project the fitness trajectory with a validated Banister fit"
```

---

### Task 6: `raceplan.py` — the block, the goal, and the loop between them

**Files:**
- Create: `src/running_analysis/raceplan.py`
- Test: `tests/analysis/test_raceplan.py`

**Interfaces:**
- Consumes: everything above, plus `plan.Session`, `insights.weekly_summary`, `zones.pace_zones`, `readouts.advice_summary`.
- Produces: `Window`, `WeekProjection`, `GoalAssessment`, `RacePlan`, `phase_for_week`, `weekly_volumes`, `volume_to_trimp`, `build_race_plan`, `assess_goal`, `PHASES`.

**Algorithm** — spec §"`raceplan.py`". Order inside `build_race_plan`: weeks to race → phase sequence → weekly volumes (with windows applied) → volume→TRIMP via the athlete's own ratios → future daily load → projection (Task 5, best tier available) → per-week `predict_time` (Task 4) → sessions priced in each week's projected zones → `assess_goal`.

**Reuse, don't reimplement:** `plan.Session` is the session dataclass; `plan._session_menu`'s structure (long run share, quality count, easy pool) is the template for the per-week menu; `insights.weekly_summary` gives the current volume baseline; `readouts.advice_summary` supplies the recurring fixes.

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_raceplan.py`:
- **Taper:** the final `race_taper_weeks` weeks retain 41–60% of peak volume (asserted as the published Bosquet band), and the session *count* and intensity are unchanged from the peak week — volume only.
- **Ramp guard:** no week-over-week increase exceeds `weekly_ramp_warn_pct`, outside a declared return-from-layoff; total volume never exceeds `race_volume_ceiling_multiple` times the starting four-week mean.
- **Inactivity:** a window covering two whole weeks zeroes those weeks' volume and TRIMP; the following week resumes at `race_return_volume_share` of pre-break volume, not at pre-break volume; a window with `retained=0.4` scales rather than zeroes.
- **Down weeks:** every `race_down_week_every`-th build week is a down week at `race_down_week_share`.
- **Short blocks:** a 2-week horizon produces taper-only with an explicit note; a race date in the past and one under a week out both return `None`.
- **The loop:** raising the plan's volume raises the projected race-week VDOT (the plan actually drives the projection — if this passes trivially, the loop is not wired).
- **Goal:** `assess_goal` on an easily achievable target gives probability > 0.75 and verdict `likely`; on an arithmetically impossible one gives `unlikely` **and** reports `required_gain_per_week > max_plausible_gain_per_week` **and** an `achievable_time_s` slower than the goal and an `achievable_date` after the race date.
- **Degradation:** an empty `detail`, a profile with no VDOT, and a `None` projection each return `None` rather than raising.

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_raceplan.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'running_analysis.raceplan'`.

- [ ] **Step 3: Write minimal implementation**
- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_raceplan.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/running_analysis/raceplan.py tests/analysis/test_raceplan.py
git commit -m "feat: build a periodized race block and assess the goal against it"
```

---

### Task 7: chart + shell preparation

**Files:**
- Modify: `src/running_analysis/svgcharts.py`, `src/running_analysis/html_report.py`
- Test: `tests/analysis/test_svgcharts.py`, `tests/analysis/test_html_report.py`

**Interfaces:**
- `Series` gains `ribbon: tuple[list[float], list[float]] | None = None`; `line_chart` fills between the two at 12% opacity in `var(--series-{slot})`, drawn beneath every line.
- `column_chart` gains `highlight_indices: list[int] | None = None` alongside the existing `highlight_index`.
- `html_report._card/_table/_tile/_esc` are renamed to `card/table/tile/esc` (mechanical; ~30 call sites in that one file). `CSS` is already module-level and public.

**Constraint:** `analyze`'s rendered output must be byte-identical after this task. The rename changes no markup; the chart additions are opt-in and default to off.

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_svgcharts.py`: a ribbon renders a `<path>` whose every coordinate lies inside the viewBox (mirroring the existing `percentile_strip` bounds test — the gotcha that geometry outside the viewBox vanishes silently); a ribbon with mismatched lengths is ignored rather than raising; `highlight_indices` colours exactly the named bars; the existing `highlight_index` still works. `tests/analysis/test_html_report.py`: `html_report.card` and `html_report.table` are public and produce the same markup as before.

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_svgcharts.py tests/analysis/test_html_report.py -v`
Expected: FAIL — `TypeError: Series.__init__() got an unexpected keyword argument 'ribbon'`.

- [ ] **Step 3: Write minimal implementation**
- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/ -v -W error::FutureWarning`
Expected: PASS — all 279 existing analysis tests plus the new ones; no existing assertion changes.

- [ ] **Step 5: Commit**

```bash
git add src/running_analysis/svgcharts.py src/running_analysis/html_report.py tests/analysis/test_svgcharts.py tests/analysis/test_html_report.py
git commit -m "feat: add chart ribbons and multi-bar highlighting; make report shell helpers public"
```

---

### Task 8: the race reports, the glossary, and the refusal to benchmark

**Files:**
- Create: `src/running_analysis/race_html.py`
- Modify: `src/running_analysis/reports.py`, `src/running_analysis/glossary.py`, `src/running_analysis/norms.py`
- Test: `tests/analysis/test_race_report.py`, `tests/analysis/test_glossary.py`

**Interfaces:**
- `race_html.write_race_report_html(race, out_dir) -> Path` → `race_report.html`, reusing `html_report.CSS`, `card`, `table`, `tile`, `esc`.
- `reports.write_race_report(race, out_dir, cfg) -> Path` → `race_report.md`, plus companion `race_projection.csv` and `race_block.csv`.
- `glossary.TERMS` gains the nine terms named in the spec.
- `norms.unbenchmarked_metrics()` gains `'race_prediction'`.

Section order, collapse state and the chart/table-twin pairing are in the spec.

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_race_report.py`: both files are written and the markdown links to the HTML; the HTML starts `<!doctype html>` and contains no external request (`http://` / `https://` / `<img` appear nowhere); the week table has one row per projected week; **no predicted time appears without a band** (assert every rendered time is inside a row that also carries a lo and a hi); the tier string appears; a `None` prediction renders a named empty state, not a blank card; the caveats list names the flat-course assumption. `tests/analysis/test_glossary.py`: each new `Term` has a `source`, a non-empty `improve`, a `direction` in the four-state vocabulary, and `direction` equals the `Norm.better` of its distribution where one exists; every new `definition` and `improve` appears in both rendered outputs.

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_race_report.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'running_analysis.race_html'`.

- [ ] **Step 3: Write minimal implementation**
- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_race_report.py tests/analysis/test_glossary.py -v`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/running_analysis/race_html.py src/running_analysis/reports.py src/running_analysis/glossary.py src/running_analysis/norms.py tests/analysis/test_race_report.py tests/analysis/test_glossary.py
git commit -m "feat: write the race report as an HTML and markdown twin"
```

---

### Task 9: `cli.py` — the `race` subcommand

**Files:**
- Modify: `src/running_analysis/cli.py`
- Test: `tests/analysis/test_race_cli.py`

**Interfaces:**
- Extract `_load_context(data_dir, cfg)` from the head of `run_analysis` (activities, wellness, streams, profile, detail) and call it from both entry points — one load path, one stream pass.
- Add `run_race(...)` per the shared signatures, every stage wrapped in `except Exception  # noqa: BLE001` with `logger(...)` and `errors += 1`, matching `run_analysis`'s posture.
- Add the `race` subparser: `--data-dir`, `--out-dir`, `--age`, `--sex` (shared with `analyze`), plus `--race-date`, `--race-distance`, `--goal-time` / `--goal-pace` (mutually exclusive), `--race-temp-c`, `--unavailable` (repeatable, `START[:END][:frac]`).
- `main()` must now dispatch on `args.command` — today it parses it and ignores it, which works only because there is one subcommand.

**Parsing helpers** (module-private, unit-tested directly): `_parse_distance('half'|'5k'|'21.1km'|'15000m') -> tuple[float, str]`, `_parse_duration('1:45:00'|'45:00') -> float`, `_parse_window('2026-11-10:2026-11-24:0.4') -> Window`. Each raises `argparse.ArgumentTypeError` with a readable message on bad input.

- [ ] **Step 1: Write the failing test**

`tests/analysis/test_race_cli.py`, in the established `test_cli.py` style (real `tmp_path` CSVs via a `_make_data` helper, `today` pinned, `logger=lambda *a: None`, assertions on rendered report text):
- `run_race` writes both files and is re-runnable with identical results.
- **`analyze`'s output is untouched:** run `run_analysis` into a directory, snapshot `report.html` and `report.md`, run `run_race` into the same directory, and assert both are byte-identical.
- A race date in the past returns a non-zero exit with a message and writes nothing.
- An `--unavailable` window reaches the plan: the rendered week table shows that week at zero volume.
- Removing the window produces a faster projected race time than keeping it.
- No wellness file (no HRrest) renders the named refusal and mentions `--age`, and does not crash.
- Ten runs only: the report says `trend` or `insufficient`, never `modelled`.
- The parsing helpers round-trip every documented input form and reject malformed ones.
- `main(['race', ...])` returns 0 and prints both paths.

- [ ] **Step 2: Run test to verify it fails**

Run: `.venv/bin/python -m pytest tests/analysis/test_race_cli.py -v`
Expected: FAIL — `AttributeError: module 'running_analysis.cli' has no attribute 'run_race'`.

- [ ] **Step 3: Write minimal implementation**
- [ ] **Step 4: Run test to verify it passes**

Run: `.venv/bin/python -m pytest tests/analysis/test_race_cli.py tests/analysis/test_cli.py -v`
Expected: PASS — including every pre-existing `test_cli.py` assertion, unchanged.

- [ ] **Step 5: Commit**

```bash
git add src/running_analysis/cli.py tests/analysis/test_race_cli.py
git commit -m "feat: add the race subcommand"
```

---

### Task 10: Full-suite verification + end-to-end run

**Files:**
- Modify: `CLAUDE.md`

- [ ] **Step 1: Full suite, warnings as errors**

Run: `.venv/bin/python -m pytest -q -W error::FutureWarning`
Expected: PASS — 315 pre-existing plus roughly 70 new, zero warnings.

- [ ] **Step 2: Lint and format the new modules only**

Run: `.venv/bin/ruff check src/running_analysis/{efforts,fitness,projection,racetime,raceplan,race_html}.py tests/analysis/test_{efforts,fitness,projection,racetime,raceplan,race_report,race_cli}.py`
Run: `.venv/bin/ruff format --check` on the same paths.
Expected: clean. Do **not** run `ruff format src/running_analysis/` — it rewrites every pre-ruff file's quotes (CLAUDE.md).

- [ ] **Step 3: End-to-end against the real export**

```bash
.venv/bin/python -m running_analysis race --race-date 2026-12-06 \
  --race-distance half --goal-time 1:45:00 --age 34 --sex F \
  --unavailable 2026-11-10:2026-11-24
```

Manual checks, in `data/analysis/race_report.html`:
1. `report.html` / `report.md` are byte-identical to a pre-change run.
2. Every predicted time carries a band and a tier; no bare point estimate anywhere.
3. One row per week from this week to race week; inactivity weeks at zero; taper weeks at 41-60% of peak.
4. Re-running is idempotent; re-running without the window is visibly faster, and the gap decomposition agrees with that difference.
5. The race-week prediction is not slower than a measured effort at that distance in `progression.best_efforts` — if it is, that is a bug, not conservatism.
6. Degraded paths: with `wellness_daily.csv` removed, a named refusal; truncated to 10 runs, a `trend` or `insufficient` tier.

- [ ] **Step 4: Update `CLAUDE.md`**

Module-map rows for the six new modules; the `run_race` pipeline order beside the existing `run_analysis` one; the new outputs under "Output"; the new gotchas (distance-windowed MMP, `attrs` before `reset_index`, `fitness_fatigue` is O(n²) so call it once per tau pair, `gap_pace` is not temperature-neutralised); test counts; and strike the "Race prediction is deliberately out of scope" line under "Status / known follow-ups", replacing it with a pointer to the new spec.

- [ ] **Step 5: Commit**

```bash
git add CLAUDE.md
git commit -m "docs: record the race-prediction subsystem in CLAUDE.md"
```

---

## Self-Review Notes

**Spec coverage:** decision 1 → Task 3; decision 2 → Task 2; decisions 3-5 → Task 5; decision 6 → Task 4; decision 7 → Task 6 (and its "the loop" test, which is the one that proves the plan is not decoration); decision 8 → Task 6 `assess_goal`; decision 9 → Tasks 8 and 9; decision 10 → Task 3 `garmin_crosscheck`. The constants table maps entirely onto Task 1. Course correction, age-graded percentiles, pacing splits, nutrition and multi-race planning are out of scope per the spec and are not implemented anywhere in this plan.

**Deferred-but-reused primitives now consumed:** `zones.velocity_at_vdot` (Task 4 — the endpoint the foundation plan built for exactly this), `trends.fit_critical_speed` (Task 4, now fed genuinely maximal efforts for the first time), `load.daily_load_series` and `load.fitness_fatigue` (Task 5). `loaders.load_splits` and `gap.gap_series` remain unwired; per-lap interval analysis is still the obvious next feature and is untouched here.

**The two tests that carry the design:** Task 5's *rejection* test (a Banister fit on noise must be refused, or the `modelled` tier means nothing) and Task 6's *loop* test (changing plan volume must move the projected VDOT, or the plan and the projection are unrelated artefacts sharing a page). If either passes trivially, the implementation is wrong even if everything is green.

**Provisional inputs:** `temperature_c` is still an unvalidated export field, and it now feeds the race prediction through both `fitness.vdot_series` and the optional race-day adjustment. The existing caveat covering it must be carried into the race report's caveat list.

**Type consistency:** distances in metres, times in seconds, paces in seconds per km, velocity in m/min inside `zones` only, VDOT in ml/kg/min. Formatting happens at the edge in `formatting.py` and nowhere else.
