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
| `readout_hard_share` | 0.15 | Seiler 2010 three-zone model: a session earns the "hard" label once a real share of its time sits above the second turnpoint (Z4+Z5). Set below the classic 20% quality-session share so a short but genuine interval block is still read as one — a heuristic, not a published cut-off. |
| `readout_all_hard_share` | 0.60 | The share above which a run has no easy frame left around its hard work. Seiler's hard sessions are a warm-up, a concentrated block and a cool-down; a run spending most of its time at Z4+Z5 is not a session with hard work in it, it is a run that was hard throughout. Heuristic, and labelled as one. |
| `readout_form_delta_pct` | 3.0 | Noise floor on the per-run performance index against the median of the preceding `trend_window_runs`. Sized to the run-to-run scatter the index shows under stable training, not to a published value; below it the report says "in line" rather than naming a direction. |
| `plan_window_days` | 28.0 | The window the week plan reads recent intensity over, matching the chronic-load and resting-HR baseline windows so every "recently" in the report means the same four weeks. |
| `plan_quality_per_week` | 2 | Daniels' Running Formula: a week carries two quality sessions (a threshold day and an interval day), each separated by easy days. Above this the easy days that make the quality repeatable start disappearing. |
| `plan_quality_when_easing` | 1 | The same structure with the second quality day removed, which is the first thing a down week gives up — the volume comes down but the week keeps one stimulus. Heuristic, and labelled as one. |
| `plan_long_run_share` | 0.30 | The long run as a fraction of weekly volume; the widely used 25-30% ceiling in Daniels-style plans. Applied as the long run's *share*, with a floor at an even split of the week's easy volume so the long run is never shorter than an ordinary easy run. |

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

## Glossary and population comparisons (2026-09-05)

Two additions, both aimed at a reader who is not a sports scientist: say what
each number *means*, and say where it *sits* among comparable people.

### `glossary.py` — one `Term` per printed metric

Every metric name that appears in a tile, a table header or a chart title
resolves to a `Term(key, name, unit, short, definition, reference, source)`.
`short` is the hover gloss at the point of use (dotted underline, `title`
attribute); `definition` is the entry in the report's "What the terms mean"
section; `reference` is the published interpretation range **where one exists**.

`reference is None` is a claim about the literature, not an omission: the
performance index, EF and TRIMP are internal or arbitrary-unit quantities with
no published threshold, and the report says so rather than inventing a target.
Every term carries a `source`; a term without one is a bug.

### `norms.py` — published reference distributions, by age band and sex

The only module that compares the athlete to anyone else. Each `Norm` is a
percentile distribution keyed by sex and age decade, carrying its own citation,
its own cohort caveat, and two honesty flags: `modelled` (percentiles expanded
from a published mean/SD rather than read from a published percentile table)
and `age_banded` (available only once `cfg.age` is set).

| Metric | Cohort | Percentiles | Source |
|---|---|---|---|
| VDOT (vs measured VO₂max) | men / women, 20-29 … 70-79 | tabulated 10/25/50/75/90 | Kaminsky LA, Arena R, Myers J. *Reference Standards for Cardiorespiratory Fitness Measured With Cardiopulmonary Exercise Testing: Data From the FRIEND National Database.* Mayo Clin Proc 2015;90(11):1515-1523. Maximal treadmill CPET, healthy US adults. |
| Max heart rate | adults at the exact age; no sex split | modelled from `208 − 0.7 × age`, SD 10 bpm | Tanaka H, Monahan KD, Seals DR. *Age-predicted maximal heart rate revisited.* J Am Coll Cardiol 2001;37(1):153-156. 351 studies, n=18,712; the paper reports no sex difference, so the band is age-only. |
| Resting heart rate | men / women, all ages | modelled from the published central 95% (men 50-80, women 53-82 bpm) | Quer G et al. *Inter- and intraindividual variability in daily resting heart rate…* PLOS ONE 2020;15(2):e0227709. 92,457 adults, wrist tracker. No age-decade breakdown is published, so the norm is sex-specific only and its cohort label says so. |

Rules this layer follows:

- **A comparison the literature cannot support is omitted, never invented.**
  The performance index, EF, TRIMP, ACWR and decoupling have no published
  population distribution; `norms.unbenchmarked_metrics()` names them and the
  report points the reader at the glossary's interpretation range instead of
  fabricating a percentile.
- **The cohort caveat travels with the number**, exactly as a confidence tier
  does. These reference groups are general adults, not matched groups of
  runners: a trained runner should expect to sit high in them, and the report
  says that next to the figure rather than in a footnote.
- **The unpublished tails are not implied.** `percentile_of` interpolates
  between the tabulated points and clamps to 1-99; a value outside the
  published range sets `Comparison.extrapolated` and the summary line says the
  exact figure is an extrapolation.
- **`better` is tri-state** — `'higher'`, `'lower'` or `'neither'`. Max heart
  rate is individual variation rather than fitness, so it is placed
  positionally and makes no fitness claim.
- **The distribution strip is an ordinal ramp**, not categorical slots: the
  10th-90th band uses `--ordinal-1`, its middle half `--ordinal-2`, and the
  athlete's own marker is the categorical orange `--series-2` because it is a
  different kind of thing, not a further step on the scale. Like every other
  chart, it has a table twin listing each published percentile plus the
  athlete's row.

`cfg.age` (previously used only as the Tanaka HRmax fallback) and `cfg.sex`
(previously only the TRIMP coefficient selector) now also select the reference
distributions, and `analyze` gained `--age` / `--sex` to set them. Neither is
in the Garmin export, so when they are unset the section renders an empty state
naming the flags, and `run_analysis` adds a caveat naming exactly what is
missing.

## Reading the numbers back to the athlete (2026-09-05)

The glossary and the percentile strips say what a number *is* and where it
*sits*. Neither says which way is the better way for it to move, what moves it,
or what any of it means for the run in front of you. Three additions close
that.

### `Term.direction` and `Term.improve` — which way, and how

Every `Term` gains `direction`, `improve` and an optional `improve_source`.

`direction` is four-state, one more than `Norm.better`:

| Value | Phrase | Applies to |
|---|---|---|
| `higher` | higher is better | perf index, VDOT, EF, fitness, critical speed, D′ |
| `lower` | lower is better | GAP (a pace), resting HR, decoupling, HR drift |
| `target` | aim for the range, not the extreme | ACWR, easy share, pace zones, pacing |
| `neither` | no better direction | max HR, HR reserve, TRIMP, fatigue, form, permutation importance, percentile |

`target` is the value `Norm.better` does not have and needs: an ACWR of 0.4 is
not better than one of 1.1, and 100% easy is not better than 80%. A metric
labelled `higher` when it has a target range is a lie the report used to tell
by omission. Where a term is also benchmarked in `norms`, its `direction` and
the `Norm.better` of its distribution must agree — a test asserts it.

`improve` is one short paragraph of what actually moves the number, and its
heading follows the direction: *How to raise it* / *How to bring it down* /
*How to keep it in range* / *How to read it*. The last is the honest heading
for a metric that is a dose (TRIMP), a position (percentile) or individual
variation (max heart rate): the text says there is nothing to chase rather than
implying a target. `improve` is training guidance, so it carries its own
`improve_source` whenever the advice comes from somewhere other than the
definition's citation — VDOT's improvement path cites Daniels 2013, EF's cites
Barnes & Kilding 2015.

It renders in three places: the glossary entry, under each percentile strip in
"How you compare", and at the point of use for the two headline numbers (VDOT
in the profile card, performance index under the performance chart).

### Percentiles say which direction is favourable

A bare percentile is ambiguous — a 20th-percentile resting heart rate is good
news and a 20th-percentile VO₂max is not. Each comparison now prints its
direction as a pill, and `norms.placement_verdict` renders one sentence naming
the better direction and the favourable share (`Comparison.favourable_percentile`,
which already flipped for lower-is-better metrics but was never surfaced). For
a `neither` metric the sentence makes no fitness claim at all: it says the
placement is a placement, not a ranking.

### `readouts.py` — one plain-language reading per run

The recent-runs table printed GAP, EF, decoupling, TRIMP, a performance index
and a pacing word, and left the athlete to work out what they meant *together*.
`readouts.run_readouts(detail, profile, cfg)` does that reading instead, one
`RunReadout` per run:

1. **Name the session** from its time-in-zone split: `Hard` (≥
   `readout_hard_share` at Z4+Z5), `Easy` / `Long easy` (≥ `easy_share_target`
   below Z3, split on `long_run_min_s`), `Steady` (≥ `grey_zone_share_warn` in
   Z3), or `Unclassified` when no zone time was recorded.
2. **Judge it against what that session asks for**, not against a universal
   standard: an easy run above the Daniels E bound is a fault, the same pace in
   a threshold block is the point. Decoupling is read as a fault on a long
   steady run and as the expected cost of a hard one.
3. **Place it against the athlete's own recent form** — performance index
   versus the median of the preceding `trend_window_runs`, with
   `readout_form_delta_pct` as the noise floor and one sentence saying a single
   run is weather and sleep, not a trend.
4. **Give the one change that would improve the next run of that kind**, or
   `None` when it was executed well.

The readings inherit the insight tiers (`good` / `warning` / `critical` /
`neutral`) so the report colours them the same way, and a run whose stream
cannot support the reading gets an explicit "not enough data" rather than an
invented verdict — the same refusal rule the metric modules follow.

`advice_summary` collapses the window's advice by verdict, so the report prints
"Stuck in the moderate middle · 6 of these runs" once instead of the same
sentence six times.

The technical columns are not deleted — they move behind a `<details>`
disclosure in HTML and into a second table in markdown, which keeps the
table-twin rule (no value reachable only by hovering) while letting the default
view answer "was that a good run, and why".

## Leading with the decision, not the measurements (2026-09-05)

The report answered "what happened" well and "what should I run this week"
only implicitly, spread across thirteen insight cards, a zones table and a
recent-runs table. An athlete opening it before a run had to do the synthesis
themselves. The reorganisation makes that synthesis the report's first section
and demotes everything else to the evidence for it.

### `plan.py` — the coming week as one decision

`build_week_plan` reads frames the pipeline has already produced and returns a
`WeekPlan`. It measures nothing new; every threshold is an existing
`AnalysisConfig` field:

1. **Stance** — `build` / `hold` / `ease`, from three drivers, each of which
   contributes one sentence of `reasons` carrying the number that produced it:
   the latest ACWR against `acwr_sweet_low`/`acwr_sweet_high`, last week's
   volume against the four-week average and `weekly_ramp_warn_pct`, and the
   sign of Banister form. Any one ease trigger wins; `build` needs a low ratio
   and no ease trigger; everything else holds. A stance the numbers cannot
   decide is `hold`, never a guess.
2. **Volume** — hold repeats the last complete week, build adds
   `weekly_ramp_warn_pct`, ease takes the lower of the last week and the
   four-week average. `None` with no complete week to build from.
3. **Intensity** — the target split by `easy_share_target`, printed against
   what the athlete actually ran over `plan_window_days`, so the gap is visible
   rather than implied.
4. **Sessions** — the week shaped from the athlete's *own* median run
   frequency, not an invented template: `plan_quality_per_week` quality days
   (one when easing), one long run at `plan_long_run_share` of the volume, and
   the remaining easy runs. A week too short to keep its long run and an easy
   day does not buy a second quality day. Each session prints its distance and
   the pace zone it is run at, and prints without a pace when the zones could
   not be built.
5. **Next run** — the single session to run next, chosen from what the last run
   was (a quality or long day is followed by an easy one) and the stance, with
   the days since the last run.
6. **Fixes** — `readouts.advice_summary` over the recent window, moved here
   from the recent-runs table: the changes belong with the plan they change.

The long run is defined as the longest run in the week's easy volume — its
share of the week, floored at an even split of that volume — because a "long
run" that comes out shorter than the easy runs is a bug, not a plan.

### Section order

The page runs decision → evidence → reference:

1. **Your week** — the plan above.
2. **Where you stand** — only the numbers the stance was decided from
   (performance index and its move, weekly volume, easy share, ACWR, form).
   Total distance, VDOT and EF left the hero: they are context, not decisions,
   and VDOT belongs beside the zones it cuts.
3. **What needs attention** — the `critical` and `warning` insights, open.
   The `good` and `neutral` ones move into a folded card, which is the whole
   succinctness gain: nothing is deleted, and the athlete is not asked to read
   thirteen cards to find the four that ask for something.
4. **What your recent runs said** — the readouts table, with the numbers behind
   it still under its disclosure.
5. **Your paces and zones** — what the plan's sessions are executed against, so
   it sits directly under them.
6. The supporting analysis — performance trend, training load, intensity
   distribution, population comparisons, factor attribution and the glossary —
   each folded into a `<details>` card that names what is inside it.
7. **Caveats and method**, open, as before.

Folding is presentation only: every value is still in the page, still in a
table twin, and still reachable in the markdown report and the companion CSVs.
The markdown twin carries the same order, and stops dumping the per-day and
per-run frames (`perf_trend`, `daily_load`, `acwr`, `fitness_fatigue`) into
prose — they were the bulk of its length and every one of them is already
written as a CSV beside it, which the report now names instead.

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

**Superseded 2026-09-06 for the race layer only.** Race prediction and
goal-driven training plans now have their own spec,
`2026-09-06-race-prediction-and-training-plans-design.md`, and their own
`race` subcommand writing `race_report.html` / `race_report.md`. This layer is
unchanged: `analyze`'s two reports still make no prediction, and the best-effort
wording above still holds for them.
