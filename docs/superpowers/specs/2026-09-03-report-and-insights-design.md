# Report + insights layer — design

Date: 2026-09-03
Status: implemented
Supersedes nothing; extends
`2026-07-12-running-analysis-foundation-design.md` (which remains the citation
source for every constant in the metric layer).

## Problem

`running-analysis analyze` emitted a `report.md` that was hard to read and hard
to act on:

- pace zones were printed in seconds per km (`418.3-524.6 sec/km`), which no
  runner thinks in;
- frames were dumped with `DataFrame.to_string()`, so nothing rendered as a
  table in any markdown viewer;
- the report stated numbers but drew no conclusions — the reader had to know
  what an ACWR of 1.6 or a decoupling of 9% *means*;
- `efficiency.py`, `trends.pacing_strategy` and the grade-adjusted-pace helpers
  were implemented and tested but never reached the report.

## Decisions

1. **Two reports from one bundle.** `html_report.write_html_report` writes
   `report.html` (the report a human reads) and `reports.write_report` writes
   `report.md` (the plain-text twin, plus the companion CSVs). Both consume the
   same `results` dict, so they cannot drift in content — only in presentation.
2. **Units are a presentation concern.** All pace formatting goes through
   `formatting.py` (`m:ss/km`); the metric layer keeps working in seconds per km
   and metres per second. `formatting` renders `None`/NaN as an em dash so the
   report never prints `nan`.
3. **One stream pass.** `runs.run_detail_table` computes every per-run metric
   (GAP, performance index, TRIMP, EF, decoupling, HR drift, pacing strategy,
   time in HR zones) in a single pass and is the source for the performance
   table and the daily TRIMP series. This is what wires the previously unused
   `efficiency` and `pacing_strategy` modules into the pipeline.
4. **Conclusions are first-class and typed.** `insights.derive_insights`
   returns `Insight(key, title, detail, action, tier, confidence)`. `tier` is
   `good` / `warning` / `critical` / `neutral` and drives ordering and the
   status colour; `confidence` is `observed` for measured quantities and
   otherwise carries the metric's own tier (`exploratory` for ACWR,
   `descriptive` for Banister, the `CriticalSpeedFit` tier for runner typing).
   A finding whose data is missing is absent, never hedged.
5. **Charts are inline SVG, hand-built.** `svgcharts.py` emits SVG that
   references CSS custom properties, so the light and dark palettes live in one
   stylesheet and the file stays self-contained (no CDN, no base64 images). The
   matplotlib PNG is kept for the markdown report only.
6. **Every chart has a table twin.** No value is reachable only by hovering.

## New constants (all in `AnalysisConfig`)

| Field | Default | Source |
|---|---|---|
| `easy_share_target` | 0.80 | Seiler 2010, polarised/80-20 intensity distribution: ~80% of session time below the first lactate turnpoint. Mapped onto %HR-reserve zones as easy = Z1+Z2, moderate = Z3, hard = Z4+Z5. |
| `grey_zone_share_warn` | 0.25 | Seiler's "grey zone" argument: a moderate-intensity share this large is the signature of training that is neither easy nor hard. Chosen as the complement of the 80/20 target, not from a published cut-off — a heuristic, and labelled as one in the report. |
| `easy_pace_tolerance_pct` | 3.0 | Tolerance on the Daniels E-zone fast bound, sized to GPS/HR sampling noise rather than to a published value. |
| `weekly_ramp_warn_pct` | 10.0 | The "10% rule" for weekly volume progression (Johnston 2003; widely used in Daniels-style plans). Contested as an injury predictor — the report presents it as a guideline. |
| `long_run_min_s` | 3600.0 | Friel: aerobic decoupling is only interpretable on a long, steady effort. One hour is the usual floor. |
| `trend_window_runs` | 10 | Block size for the recent-vs-prior comparison of performance index and EF. Chosen for stability at this data scale. |
| `rhr_baseline_days` | 28 | Baseline window for resting HR, matching the chronic-load window. |
| `rhr_elevated_bpm` | 3.0 | A multi-day resting-HR elevation of ~3-5 bpm over baseline is the common overreaching/illness screen (Achten & Jeukendrup 2003 review). |
| `report_recent_runs` | 15 | Presentation only. |
| `report_table_rows` | 20 | Presentation only; the full data is in the companion CSVs. |

## Insight catalogue

Each builder returns one `Insight` or `None`. Order in the report is by tier
(critical → warning → neutral → good), stable within a tier.

| Key | Question | Tiering |
|---|---|---|
| `perf_trend` | Is neutralised performance rising or falling? | ±2% between the two most recent `trend_window_runs` blocks |
| `form` | Banister fitness/fatigue/form now, and its 7-day direction | sign of form × direction |
| `acwr` | Is acute load ahead of the base? | `acwr_sweet_low`/`acwr_sweet_high` |
| `volume` | Did weekly volume step up too fast? | `weekly_ramp_warn_pct` |
| `intensity` | Is the easy/moderate/hard split polarised? | `easy_share_target`, `grey_zone_share_warn` |
| `easy_pace` | Are easy runs run too fast? | share of easy runs faster than the E bound |
| `durability` | Do long runs decouple? | `decoupling_threshold_pct` |
| `efficiency` | Is running economy moving? | ±2% between EF blocks |
| `pacing` | How often does the second half fade? | ≥40% positive splits |
| `heat` | How much of raw pace is heat? | `temp_opt_c`, `temp_k_pct_per_c` |
| `resting_hr` | Is recovery drifting? | `rhr_elevated_bpm` over `rhr_baseline_days` |
| `runner_type` | Speed- or endurance-leaning? | D'/CS ratio; **refused when D' ≤ 0** |
| `factors` | Which wellness feature tracks performance? | permutation importance > 0 |

### Refusals over guesses

- A negative critical-speed intercept (D' ≤ 0) is not a physiological anaerobic
  reserve; it means the fitted efforts were not maximal. Both the insight and
  `cli.run_analysis`' `runner_type` string say "unclassified" instead of
  picking a side.
- A model whose top permutation importance is zero reports "no wellness factor
  explains performance yet" with the cross-validated R², rather than ranking
  noise.

## Colour and chart rules

The palette is the validated default from the data-visualisation guidance:
categorical slots blue `#2a78d6` / orange `#eb6834` / aqua `#1baf7a` (light) and
`#3987e5` / `#d95926` / `#199e70` (dark), which clear the CVD and
normal-vision separation gates for up to three series. The easy/moderate/hard
share bar is an *ordered* scale, so it uses a single-hue ordinal blue ramp
(`#86b6ef` → `#2a78d6` → `#104281`, dark `#9ec5f4` → `#3987e5` → `#184f95`)
rather than categorical hues — yellow beside orange fails the all-pairs floor.
Marks: 2px lines, hairline solid gridlines, columns capped at 24px with a 2px
surface gap, markers with a 2px surface ring, legends whenever there are two or
more series, direct labels only on the endpoint.

## Out of scope (unchanged)

Race prediction (Riegel / Cameron / VDOT tables) stays out of this layer. Best
efforts are reported as measured efforts within 10% of a standard distance, and
the report says so.
