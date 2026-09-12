# Running-Analysis Foundation + Analysis Layer — Design

**Date:** 2026-07-12
**Status:** Approved

## Goal

Build the first layer of a personal running-analytics package (`running_analysis/`)
that consumes the CSVs produced by `garmin_export/` and turns them into grounded,
interpretable analysis of a single runner. `docs/written/personal-analysis-specs.md`
describes three subsystems — **performance analysis**, **race/scenario prediction**, and
**adaptive training-plan generation**. All three sit on a shared foundation (typed data
access, pace normalization, athlete parameters, training load, a calibrated performance
measure).

This spec covers **only the shared foundation and the descriptive analysis subsystem**.
Prediction and training-plan generation are separate downstream projects, each with their
own spec/plan cycle, built on the primitives defined here. The foundation is deliberately
shaped so those subsystems reuse its VDOT math, zones, critical-speed fit, training-load
series, and performance index without change.

## Design principles (inherited from `garmin_export/`)

- **Small data drives every modeling choice.** ~150 runs and ~400 wellness-days is far too
  little to *train* machine-learning models, but plenty to *calibrate* published
  running-science formulas and to run guarded statistical attribution. Methods are
  classified (below) as **safe-to-build** (fixed-constant formulas), **fit-with-caution**
  (regularized regression, critical speed), or **descriptive-only** (Banister
  fitness-fatigue, ACWR thresholds). The layer never presents a fragile fit as fact.
- **Pure functions with injected I/O.** Like `run_pull(garmin, data_dir, state_path,
  today, logger, sleep)` in `garmin_export/cli.py`, the analysis entrypoint takes every
  impure input (paths, clock, logger) as an argument; `main()` is the only place that
  touches the real world.
- **Stable schemas as module constants.** Column→dtype maps and science defaults live in
  named module-level constants / frozen dataclasses (the `*_COLUMNS` discipline, applied to
  reading and to parameters).
- **Single read choke point.** `loaders.py` is the only module that reads `data/*.csv`,
  mirroring `writers.append_rows` as the only writer.
- **Decoupled.** `running_analysis/` never imports from `garmin_export/`. The contract
  between them is the four CSV files and their headers, nothing more.

## Data source

Input is the export's output under a configurable `data_dir` (default `data/`, gitignored):

- `activities.csv` — one row per run.
- `activity_splits.csv` — one row per lap.
- `activity_streams/<activity_id>.csv` — one row per ~1 s sample within a run.
- `wellness_daily.csv` — one row per calendar day.

Every column is written by the export as a **string with blanks for missing values** (never
NaN sentinels; see `garmin_export/writers.py`). The analysis layer must read with
`dtype=str, keep_default_na=False` and coerce numerics/dates itself. Join keys:
`activities.activity_id` ↔ `activity_splits.activity_id` ↔ stream filename;
`activities.start_time_local[:10]` ↔ `wellness_daily.date`.

**Provisional fields** (per `CLAUDE.md`, not yet validated against a live account):
`avg_stride_length_cm`, `temperature_c` (populated from `minTemperature`; unit/semantics
unconfirmed), `split_type`. The layer treats these defensively and surfaces the caveat in
reports; the first real end-to-end run is the point at which they get validated.

## Architecture

A sibling Python package with focused, independently-testable modules and a mirrored test
tree:

```
running_analysis/
  __init__.py
  config.py         # grounded default constants (frozen dataclasses), all overridable
  loaders.py        # read data/*.csv -> typed DataFrames (the ONLY CSV reader)
  athlete.py        # derive athlete params: HRmax/HRrest, threshold, VDOT, critical speed
  gap.py            # Minetti grade-adjusted pace from streams
  environment.py    # temperature -> pace adjustment
  zones.py          # HR zones (Karvonen/%HRR) + pace zones (Daniels VDOT E/M/T/I/R) + VDOT math
  load.py           # TRIMP, ACWR (exploratory), Banister fitness-fatigue (descriptive)
  efficiency.py     # aerobic decoupling, efficiency factor, HR drift
  performance.py    # the calibrated per-run performance index (pace+HR, elev+temp adjusted)
  factors.py        # ANALYSIS: feature-impact attribution
  trends.py         # ANALYSIS: pacing/form trends + runner typing
  progression.py    # ANALYSIS: progression metrics over time
  charts.py         # matplotlib (Agg) chart-image generation
  reports.py        # assemble markdown + CSV reports
  cli.py            # run_analysis(...) orchestration + main() argparse
  __main__.py       # sys.exit(main())
tests/analysis/     # mirrors modules 1:1
data/analysis/      # output reports/charts (gitignored)
```

### Module responsibilities

- **config.py** — Frozen dataclasses grouping every tunable, published default: Minetti
  coefficients, temperature model (`T_opt`, per-°C slope), TRIMP coefficients, ACWR
  parameters, Banister time constants, decoupling threshold, critical-speed fit bounds,
  attribution parameters (predictor cap, CV splits, permutation repeats). Every value is
  citeable and overridable so the science is auditable, not buried in code.
- **loaders.py** — Inverse of `writers.append_rows`. `load_activities/splits/wellness(data_dir)`
  read strings, coerce per a declared dtype map, parse timestamps/dates, and (for
  activities) default to filtering `activity_type` to running. `load_stream(data_dir,
  activity_id)` and `iter_streams(data_dir)` read per-run streams. Blanks become NaN/None.
- **athlete.py** — `derive_profile(activities, wellness, streams, config) -> AthleteProfile`
  (frozen dataclass): `hr_max` (highest observed HR; Tanaka `208−0.7·age` fallback if age
  supplied), `hr_rest` (low percentile of `wellness.resting_hr`), threshold HR/pace, current
  `vdot` (best recent efforts via `zones`), and `critical_speed`/`d_prime` (via
  `trends.fit_critical_speed`, may be `None`). One profile object threads through the layer.
- **gap.py** — `grade_adjust_factor(grade, coeffs)` (clamped Minetti ratio), `gap_series(stream_df,
  config)` (smoothed altitude → per-sample factor), `gap_pace(stream_df)` (Strava-style
  Σadj_dist / Σtime). Guards: require altitude+distance, skip non-positive distance deltas.
- **environment.py** — `temp_slowdown_pct(temp_c, model)` (0 at/below `T_opt`, linear above),
  `neutralize_pace_for_temp(pace, temp_c, model)`.
- **zones.py** — VDOT primitives (`vo2_at_velocity`, `pct_vo2max_at_time`, `vdot_from_effort`,
  `velocity_at_vdot` via numeric solve), `hr_zones(profile)` (Karvonen %HRR), `pace_zones(vdot)`
  (Daniels E/M/T/I/R). VDOT math lives here because zones need it now; prediction reuses it.
- **load.py** — `trimp_from_stream` (per-minute Banister), `edwards_trimp`, `daily_load_series`,
  `acwr_series` (EWMA + rolling, **exploratory**), `fitness_fatigue` (Banister, **descriptive**).
  Contested/low-confidence outputs carry an explicit `confidence`/`caveat` field.
- **efficiency.py** — `decoupling_pct`, `efficiency_factor` (NGP/HR via `gap`), `hr_drift`.
  Return `None`/flag on non-steady efforts (intervals) where the metric is meaningless.
- **performance.py** — the calibrated per-run **performance index** (defined below), plus a
  batch `performance_table`. The single comparable target for `factors` and the trend line
  for `progression`; the hook prediction later consumes.
- **factors.py / trends.py / progression.py** — the analysis subsystem (below).
- **charts.py** — matplotlib **Agg** backend (headless PNGs); one function per chart.
- **reports.py** — assemble a markdown report + companion CSVs, embed chart links, always
  render the science caveats.
- **cli.py / __main__.py** — `run_analysis(data_dir, out_dir, today, logger=print) -> dict`
  with impure inputs injected; `main(argv)` wires real paths/clock. Subcommand `analyze`
  with `--factors/--trends/--progression` and `--no-charts`.

## Data flow

1. `cli.main` resolves `data_dir`, `out_dir`, `today`, then calls `run_analysis`.
2. `loaders` read the four CSVs into typed DataFrames (running activities only, by default).
3. `athlete.derive_profile` computes athlete-level parameters once.
4. `performance.performance_table` computes the per-run calibrated index (via `gap`,
   `environment`, streams).
5. `load.daily_load_series` builds the training-load time series (via `trimp_from_stream`).
6. Analysis modules run: `factors` (attribution on the performance table + wellness/load
   features), `trends` (form/pacing + runner typing), `progression` (metrics over time).
7. `charts` renders PNGs; `reports.write_report` writes markdown + CSVs to `out_dir`.
8. `run_analysis` returns a summary dict (counts, key metrics, error count).

Per-item resilience mirrors the export: a single unparseable run or stream is caught,
logged, counted, and skipped — never aborting the whole analysis.

## Science grounding (methods reference)

Every constant is a published default, cited, overridable via `config.py`. Formulas are
authoritative as of the 2026-07-12 research pass.

### Grade-adjusted pace — Minetti (safe to build)
Energy cost of running on gradient `i` (rise/run, dimensionless):
`Cr(i) = 155.4·i⁵ − 30.4·i⁴ − 43.3·i³ + 46.3·i² + 19.5·i + 3.6` J/kg/m, with `Cr(0)=3.6`.
Adjustment factor `= Cr(i)/Cr(0)`. **Clamp `i` to ±0.45** (measured range; polynomial
diverges beyond). Smooth altitude before differencing (GPS/barometric noise). Known bias:
pure-metabolic models overstate downhill benefit vs Strava's HR-based model — documented, not
corrected. *Minetti et al., J Appl Physiol 93(3):1039–1046, 2002 — pubmed 12183501; Strava
Engineering, "An Improved GAP Model".*

### Temperature adjustment (safe to build, local approximation)
Inverted-U response; performance optimum ≈ 3.8–9.9 °C. Above-optimum piecewise-linear
approximation: `slowdown% = k·max(0, T − T_opt)`, `T_opt ≈ 10 °C`, `k ≈ 0.5–1.0 %/°C`
(recreational). Prefer WBGT/dew-point over dry-bulb if humidity becomes available; ability
dependence is large. *El Helou et al., PLoS ONE 7(5):e37407, 2012; Ely et al., Med Sci Sports
Exerc 39(3):487–493, 2007 — pubmed 17473775.*

### VDOT — Daniels–Gilbert (safe to build)
`VO2(v) = −4.60 + 0.182258·v + 0.000104·v²` (v in **m/min**);
`%VO2max(t) = 0.8 + 0.1894393·e^(−0.012778·t) + 0.2989558·e^(−0.1932605·t)` (t in **min**);
`VDOT = VO2(v)/%VO2max(t)`, `v = D/t`. Equivalent times: hold VDOT fixed and solve
numerically for `T`. **Unit discipline is critical** (m/min, min). *Daniels & Gilbert,
Oxygen Power (1979); Daniels' Running Formula.*

### Zones (safe to build)
HR: Karvonen `target = pct·(HRmax − HRrest) + HRrest` (%HRR). HRmax prefers highest observed
HR; fallback Tanaka `208 − 0.7·age` (`220−age` is inaccurate). Pace: Daniels E/M/T/I/R from
VDOT. Threshold-anchored zones beat population %-based. *Tanaka et al., JACC 37(1):153–156,
2001 — pubmed 11153730; Daniels VDOT.*

### Training load — TRIMP (safe to build)
Banister per-minute: `TRIMP = minutes · ΔHRr · 0.64·e^(1.92·ΔHRr)` (male; female
`0.86·e^(1.67·ΔHRr)`), `ΔHRr = (HR − HRrest)/(HRmax − HRrest)`. Compute minute-by-minute from
streams, not whole-run average. Edwards zone-sum offered as an alternative. *Morton, Fitz-Clarke
& Banister, J Appl Physiol 69(3):1171–1177, 1990 — pubmed 2246166; Edwards, 1993.*

### ACWR (exploratory — contested)
EWMA `λ_acute = 0.25 (N=7)`, `λ_chronic = 0.069 (N=28)`, ratio = acute/chronic; also rolling
7d/28d. "Sweet spot" 0.8–1.3, >1.5 danger. **Ship clearly labeled exploratory**: mathematically
contested (coupling artifact; no predictive value beyond acute load), unstable off a low base,
undefined in the first 28 days. *Murray/Gabbett, BJSM 51(9):749–754, 2017; Lolli et al., BJSM
2019; Impellizzeri et al., IJSPP 15(6):907–913, 2020.*

### Banister fitness-fatigue (descriptive only)
`Perf(t) = p0 + k1·Fitness(t) − k2·Fatigue(t)`, each a sum of daily TRIMP impulses decayed by
`e^(−Δt/τ)`, `τ1 ≈ 42 d`, `τ2 ≈ 7 d`. **Do not fit as a predictor at this scale**: 5 poorly
identifiable parameters, needs frequent objective performance tests we do not have. Present the
curve as descriptive/illustrative only. *Banister/Calvert, IEEE Trans SMC SMC-6(2), 1976; Busso,
MSSE 35(7):1188–1195, 2003.*

### Efficiency / decoupling (safe to build)
`EF = NGP/HR`; split a steady aerobic effort into equal halves,
`decoupling% = (EF₁ − EF₂)/EF₁ · 100`; <5% ⇒ sound aerobic base. Confounded by heat/hills/fuel;
meaningful only on steady efforts ≥ ~60 min; trend across sessions beats any single value. Hold
one unit convention (m/min ÷ bpm). *TrainingPeaks, "Efficiency Factor and Decoupling"; Friel,
The Triathlete's Training Bible; Coyle & González-Alonso, ESSR 29(2):88–92, 2001.*

### Critical speed / runner typing (fit with caution)
2-parameter model `D = CS·t + D'` (regress distance[m] on time[s]: slope=CS, intercept=D′).
Fit from **≥2 (ideally 3+) genuinely maximal efforts at distinct durations ~2–20 min**. `D'` is
test-sensitive and low-confidence; refuse fits from too-few or non-distinct-duration efforts.
Typing axis = `D'/CS` (endurance vs speed bias), reported with confidence. *Running Writings CS
guide; Jones et al. CS review — PMC8192409.*

### Race prediction — Riegel / Cameron / VDOT (deferred to prediction subsystem)
Riegel `T2 = T1·(D2/D1)^k`, `k ≈ 1.06–1.09`; Cameron; VDOT-equivalent. Training-informed models
roughly halve marathon error vs plain Riegel. **Not built in this pass** — the velocity/VDOT
math is built here (for zones) and reused later. *Riegel, American Scientist 69(3):285–290,
1981; Vickers & Vertosick, BMC Sports Sci Med Rehabil 8:26, 2016.*

**Built 2026-09-06** in `2026-09-06-race-prediction-and-training-plans-design.md`, which consumes
`zones.velocity_at_vdot` exactly as anticipated here, and adds Tanda 2011 and a per-run
%HRR≈%VO2R fitness estimate to reach the training-informed accuracy noted above.

### Statistical attribution (fit with caution)
Standardized **elastic-net** (α, λ via **nested `TimeSeriesSplit` CV**; prefer `lambda.1se`) +
**permutation importance** (10–30 repeats on held-out folds). **Cluster collinear wellness
features** (Spearman) to representatives before fitting. Cap effective predictors ~8–12 (EPV
rule). Report selection stability across resamples and CV variance. Present as **predictive, not
causal** — never causal, given confounding (a hard workout both lowers next-day HRV and reflects
fitness) and non-stationarity (year-long drift). *ISLR; Zou & Hastie, JRSS-B 67(2), 2005; Strobl
et al., BMC Bioinformatics 9:307, 2008; scikit-learn TimeSeriesSplit / permutation_importance.*

## Performance index (calibrated performance measure)

The spec requires performance be "judged based on pace and heart rate, with elevation and
temperature taken into consideration to calibrate the performance more accurately." Definition:

1. Compute the run's **grade-adjusted pace** from its stream (`gap.gap_pace`) → flat-equivalent
   speed.
2. **Neutralize for temperature** (`environment.neutralize_pace_for_temp`) → reference-condition
   speed `v_ref`.
3. Express relative to cardiovascular cost as an efficiency-style index:
   `perf_index = v_ref / HR_reserve_fraction`, where `HR_reserve_fraction = (avg_hr − HRrest)/
   (HRmax − HRrest)`. Higher = faster at lower relative HR.

This yields one comparable number per run across varied terrain/weather/effort. It is the target
variable for attribution (`factors`), the trend line for `progression`, and the hook the
prediction subsystem consumes. Runs lacking HR or stream data return `None` (surfaced, not
silently dropped). The exact functional form is tunable in `config.py`.

## Analysis subsystem

- **factors.py — what affects performance & how much.** Build a per-run feature matrix:
  leading-up wellness (prior-night sleep score/duration, resting HR, HRV, body battery, stress;
  configurable lag window), days-since-last-activity, recent training load, environmental (temp,
  elevation), time-of-day. Target = `performance_index`. Pipeline: standardize → cluster collinear
  wellness features → elastic-net (nested time-series CV) → permutation importance → selection
  stability. Output: ranked factor impacts with effect sizes, CV variance, and a prominent
  "predictive not causal / small-n" caveat block.
- **trends.py — running trends & runner type.** Per-run stream descriptors: pacing strategy
  (positive/negative/even split, fade slope), cadence & stride-length signature, HR-drift pattern,
  elevation response. `fit_critical_speed(best_efforts) -> (CS, D', confidence)` for runner typing
  (with the guardrails above). Output: a runner-type descriptor + recurring form trends.
- **progression.py — improvement over time.** Time series of rolling VO2max, `performance_index`
  trend, EF & decoupling trend, CS trend, and a **mean-max pace-duration curve** (best pace for
  each duration, all-time vs recent) as the headline progression metric.

## Dependencies

Add to `requirements.txt`, pinned to latest stable at implementation time: `numpy`, `scipy`,
`scikit-learn`, `matplotlib`. `requirements-dev.txt` already chains `-r requirements.txt`.
matplotlib uses the Agg backend (no display). Additions are limited to exactly these four;
bespoke math is hand-written only where a dependency would be overkill.

## Out of scope

- The **prediction** subsystem (race pace/time at 5/10/21.1/42 km, optimized splits, future-date
  projection, post-break effect) — separate spec/plan, reuses this foundation.
  *Specified 2026-09-06: `2026-09-06-race-prediction-and-training-plans-design.md`. Optimized
  splits remain out of scope there too.*
- The **training-plan generation** subsystem (goal-driven adaptive plans, taper, checkpoints) —
  separate spec/plan. *Specified 2026-09-06, same document.*
- Any GUI/web interface; database storage (CSV/markdown/PNG only).
- Modifying `garmin_export/` (the export tool is a fixed upstream contract).

## Testing approach

Match existing conventions (`tests/`): pure logic unit-tested with fake/synthetic data injection,
real file I/O via `tmp_path`, no library mocking, output pristine, warnings-as-errors
(`-W error::FutureWarning`).

- **Pure formulas** — hand-computed expected values: Minetti factor at grade 0 (=1.0) and a known
  grade; VDOT against a published table row; TRIMP for a known HR-reserve; temperature slowdown at
  and above `T_opt`; Karvonen zone bounds.
- **loaders** — write a tiny real CSV in the export's string-with-blanks format to `tmp_path`, read
  back, assert numeric/date coercion and blank→NaN/None (real I/O, not mock echoes).
- **factors** — synthetic dataset with an injected known signal → assert the pipeline recovers it
  and clusters collinear duplicates; assert CV is time-respecting (no shuffle).
- **critical speed** — assert refusal on <2 / non-distinct-duration efforts and low D′ confidence.
- **charts** — assert a non-empty PNG is written to `tmp_path` (Agg backend).
- **cli** — `run_analysis` on a small synthetic `data_dir` writes the expected report/CSV files and
  is safely re-runnable.

End-to-end validation runs the real tool against the actual 150-run export
(`python -m running_analysis analyze --data-dir data --out-dir data/analysis`), sanity-checks the
report/PNGs, and validates the provisional fields (`avg_stride_length_cm`, `temperature_c`,
`split_type`) against live data.
