# Race prediction + training plans — design

Date: 2026-09-06
Status: approved, not yet implemented
Supersedes the "out of scope" deferrals in
`2026-07-12-running-analysis-foundation-design.md` (§ "Race prediction — Riegel /
Cameron / VDOT") and `2026-09-03-report-and-insights-design.md` (§ "Out of scope").
Both remain the citation source for every constant they introduced; this document is
the citation source for every constant added here.

## Problem

The analysis layer answers "how is my training going?". It scores each run, tracks the
performance trend, and plans the coming week. It cannot answer the question a runner
with a race on the calendar actually has:

- *What will I run on the day?* — `best_efforts` reports the fastest run within 10% of
  each standard distance and the report says explicitly that these are "not race
  predictions". A 5 km training run at 5:30/km is reported as a 5 km best effort; it
  says nothing about a 5 km race.
- *Is my goal realistic?* — nothing in the report relates a target time to the
  athlete's own trajectory. There is no way to distinguish "ambitious" from
  "arithmetically impossible".
- *What should I do between now and then?* — `build_week_plan` plans one week, and it
  is purely reactive: `_stance` votes on ACWR, last week's ramp and the Banister form
  value. It has no horizon, so it cannot build toward a date, and it has no concept of
  a taper.
- *What happens to my race if I am away for a fortnight?* — nothing models future
  training at all, so a known future break cannot be accounted for.

The blocker has always been the same one, and it is why this was deferred twice: every
published race predictor takes a **maximal effort** as its input, and a Garmin history
of easy running contains almost none. Feeding training runs in unfiltered is what
already produces the negative `D'` that `cli.run_analysis` has to label "unclassified".
`athlete.derive_profile` has the same weakness — it takes the maximum of
`vdot_from_effort` over every run of 1500 m or more, treating each as if it were a race.

## Decisions

1. **Fitness is observed from every run, not from the rare maximal one.** %HR-reserve
   is equivalent to %VO2-reserve (Swain & Leutholtz 1997), so a steady sub-maximal run
   at a known grade- and temperature-neutralised speed and a known HR-reserve fraction
   implies a VO2max. Passed through Daniels' own oxygen-cost curve
   (`zones.vo2_at_velocity`) it lands on the VDOT scale by construction. This turns
   nearly every HR-equipped run into one fitness observation, which is what makes a
   *trajectory* fittable — a handful of maximal efforts never would be. It is a
   monotone re-expression of the existing `perf_index` onto a physiological axis.

2. **Maximal efforts are extracted from inside streams, not from whole activities.** A
   session with 5x1000 m contains five near-maximal three-minute efforts; as a whole
   activity it averages out to nothing. A mean-maximal pace curve — the best rolling
   effort at each of a set of durations, across every stream — surfaces them, gated on
   HR so a fast downhill kilometre is not mistaken for a maximal one. This also gives
   `trends.fit_critical_speed` the input it was designed for and has never had.

3. **The projection is a fitted impulse-response model, not an extrapolated trend.**
   `load.fitness_fatigue` already computes the Banister convolutions. Fitting
   `vdot ~ p0 + k1*fitness - k2*fatigue` against the observed VDOT series turns that
   *descriptive* frame into a *predictive* one, and rolling it forward over a planned
   future load gives the weekly projection directly. Two properties fall out for free:
   inactivity is not a special case (it is zero load), and taper works (fatigue decays
   at tau ~ 7 d while fitness decays at tau ~ 42 d, so performance peaks).

4. **The model must earn its use.** The fit is accepted only if it beats predicting the
   mean out-of-sample under `TimeSeriesSplit`, over enough runs and enough days.
   Otherwise the projection falls back to a *damped* trend, and below that to holding
   current fitness flat. Each tier is named in the report. This is the same posture the
   foundation spec takes toward ACWR and critical speed, applied to a model whose
   parameters `load.py` already admits "are not identifiable at this data scale".

5. **No trend extrapolates without damping.** A good six weeks linearly extrapolated to
   a twenty-week horizon predicts a world record. The fallback tier damps gains onto an
   asymptote and clamps the weekly rate to a literature ceiling.

6. **Race time comes from an ensemble, and disagreement widens the band.** Daniels
   VDOT, an individualised Riegel exponent, critical speed and (for the marathon) Tanda
   are computed independently. They are combined by inverse-variance weighting, and the
   spread between them enters the reported interval. A single-member prediction is
   tiered down.

7. **The plan and the projection are one loop.** Weekly volume and intensity are
   converted to weekly TRIMP using *this athlete's own* observed TRIMP-per-km at easy
   and at quality intensity, and that becomes the future load driving decision 3. The
   projection is therefore a projection *of this plan* — change the plan and the
   predicted time changes. A plan that did not feed the projection would be decoration.

8. **A goal gets a probability and three concrete answers.** The probability alone is
   not actionable, so the assessment also names the required VDOT gain per week against
   the plausible ceiling (so an impossible target is called impossible rather than
   given a small probability), the time that *is* achievable on this date, the date the
   goal *would* be achievable, and a decomposition of the shortfall.

9. **Its own subcommand and its own report.** `race` is a separate entry point writing
   `race_report.html` / `race_report.md`. `analyze`'s output is unchanged, byte for
   byte, when no race is set — a runner without a race on the calendar sees nothing new.

10. **Garmin data only.** No manually entered race results. `activities.vo2max` and
    `wellness.vo2max_running` are *cross-checked* against the derived series and the
    disagreement is reported, but they are never blended in: Firstbeat's estimator is
    proprietary and cannot be validated here, and the house rule is that an
    unsupportable number is omitted, not invented.

## Architecture

Six new pure modules, following the established shape — pure functions,
`cfg: AnalysisConfig = DEFAULTS` last, return `None` rather than raise or return NaN,
`loaders.py` remains the only reader of the CSVs.

### `efforts.py` — maximal efforts from inside the streams

`mean_maximal_curve(streams_by_id, cfg)` returns the best rolling effort at each
duration in `cfg.mmp_durations_s`, with the activity id, start offset and mean HR of
the window it came from. `maximal_efforts(curve, profile, cfg)` gates that to windows
whose mean HR reaches `cfg.race_maximal_hr_frac` of HR reserve.

Implementation note: over a per-second stream, the best effort of duration `d` is a
sliding window over cumulative `distance_m` — `dist[i+d] - dist[i]` maximised — not a
rolling mean of `speed_mps`, which is undefined across GPS gaps. Streams are
full-resolution but not guaranteed evenly sampled, so the window indices come from
`np.searchsorted` on `elapsed_s`.

### `fitness.py` — a VDOT observation per run

`vdot_series(detail, profile, cfg)` returns one row per usable run:

```
v      = 60000 / neutralize_pace_for_temp(gap_pace_s_per_km, temperature_c, cfg)  # m/min
vo2    = zones.vo2_at_velocity(v)                                                 # ml/kg/min
hr_frac = (avg_hr - hr_rest) / (hr_max - hr_rest)
vdot   = VO2_REST + (vo2 - VO2_REST) / hr_frac        # VO2_REST = 3.5 ml/kg/min
```

Gates, each a config field: `hr_frac` within
`[cfg.fitness_hr_frac_min, cfg.fitness_hr_frac_max]` (the region over which the
%HRR/%VO2R equivalence is acceptable), `duration_s >= cfg.fitness_min_duration_s`, and
`decoupling_pct <= cfg.fitness_max_decoupling_pct` where it is available — a run whose
HR drifted has an `avg_hr` that overstates its true oxygen cost. A run failing any gate
produces no observation rather than a NaN.

`calibrate(series, maximal_efforts)` fits one scalar offset against the true Daniels
VDOTs of the gated maximal efforts and applies it, correcting individual economy and
HR quirks. With no maximal efforts the offset is zero and the confidence tier drops
with a caveat naming the reason.

`garmin_crosscheck(series, activities, wellness)` reports agreement with the exported
`vo2max` fields. Reported, never blended — see decision 10.

### `projection.py` — the fitness trajectory

Three tiers, one return shape.

**`modelled`** — for each `(tau_fitness, tau_fatigue)` in `cfg.race_tau_grid`, call the
existing `load.fitness_fatigue` with those taus via `dataclasses.replace`, sample
`fitness`/`fatigue` at each run date, and solve `vdot ~ p0 + k1*fitness - k2*fatigue`
with `scipy.optimize.lsq_linear` bounded to `k1, k2 >= 0`. Score by mean out-of-sample
R-squared under `TimeSeriesSplit(n_splits=3)` — the same guardrail `factors.py` uses.
Accepted only with at least `cfg.race_model_min_runs` observations spanning at least
`cfg.race_model_min_days`, and R-squared above `cfg.race_model_min_r2`. Sigma is the
out-of-sample residual SD. Projecting means concatenating the planned future daily
TRIMP onto the historical series, recomputing `fitness_fatigue` and applying the fitted
coefficients.

**`trend`** — Theil-Sen slope over `cfg.race_trend_window_days`, clamped to
`+/- cfg.race_max_vdot_gain_per_week`, then damped onto an asymptote:

```
vdot(w) = vdot0 + slope * tau_d * (1 - exp(-w / tau_d))    # tau_d = cfg.race_trend_damp_weeks
```

Inactivity in this tier applies an explicit two-phase loss:
`cfg.race_detrain_pct_per_week_short` for the first 14 days and
`cfg.race_detrain_pct_per_week_long` thereafter. Return-to-training regain introduces
no new constant — the model's own slope handles it, with the plan capping the first
weeks' volume.

**`insufficient`** — hold current fitness flat, band from ensemble spread alone.

The band is `sigma_w = sqrt(sigma_model^2 + (sigma_horizon * w)^2 + sigma_ensemble^2)`,
reported at `cfg.race_interval_pct`. All three terms are named in the report: model
error, growth with horizon, and disagreement between predictors.

### `racetime.py` — VDOT to a finish time

| Member | Method | Applies to |
|---|---|---|
| Daniels | `brentq` solve of `velocity_at_vdot(vdot, t) * t/60 == D`, which finally wires up the primitive the foundation plan built for this subsystem | all |
| Riegel (individualised) | `log t = a + k * log d` fitted over the mean-maximal curve (at least 3 points spanning at least 3x in duration), `k` clamped to `[cfg.riegel_k_min, cfg.riegel_k_max]` and shrunk toward `cfg.riegel_k_prior` by sample size | all |
| Critical speed | `t = (D - D') / CS` from `trends.fit_critical_speed` over **maximal** efforts | only where `120 <= t <= 1800` s, `d_prime > 0` and confidence is not `insufficient` |
| Tanda | `Pm = c0 + c1 * exp(c2 * K) + c3 * P`, with `K` and `P` read from the projected plan's final 8 weeks | marathon |

Combined by inverse-variance weighting, with `sigma_ensemble = spread / 2`. For
`D >= 21100` m the Riegel prior shifts to `cfg.riegel_k_marathon_prior` and Tanda is
weighted up: Riegel is well calibrated to the half marathon but ten or more minutes
fast at the marathon for about half of recreational runners, and weekly volume is what
closes that gap. A single-member prediction, or a spread above
`cfg.race_spread_warn_pct`, drops the tier.

An optional race-day temperature applies `environment.temp_slowdown_pct` to the final
number. Without it the prediction is stated as flat-course and temperate.

### `raceplan.py` — the block, the goal, and the loop between them

Phases are back-computed from the race date: taper (`cfg.race_taper_weeks`, volume
decayed exponentially to `cfg.race_taper_volume_share`, **intensity and frequency
held**), peak, build (ramping no faster than `cfg.weekly_ramp_warn_pct`, with a down
week every `cfg.race_down_week_every` at `cfg.race_down_week_share`), and base when the
block is long enough. A block shorter than `cfg.race_taper_weeks + 1` collapses to a
taper and says so. Volume is capped at `cfg.race_volume_ceiling_multiple` times the
current four-week mean.

Sessions reuse `plan.Session` and mirror `plan._session_menu`'s structure, but are
priced from `zones.pace_zones(projected_vdot_for_that_week)` rather than today's zones,
and specialised by distance: 5 km and 10 km get I work in the peak, the half gets
threshold volume, the marathon gets long runs with M-pace segments capped at
`cfg.race_long_run_cap_km`.

Inactivity windows scale their weeks by the declared retained fraction (zero by
default); the following weeks resume at `cfg.race_return_volume_share` of pre-break
volume and re-ramp normally.

`assess_goal` maps the race-week VDOT distribution monotonically through the ensemble
to a time distribution, so `P(time <= goal) = Phi((t_goal - t_mean) / sigma_t)`.
Verdicts: at or above 0.75 `likely` (good), 0.40 to 0.75 `realistic` (good), 0.15 to
0.40 `ambitious` (warning), below 0.15 `unlikely` (critical) — reusing the insight tier
vocabulary. Alongside it: the required VDOT gain per week against
`cfg.race_max_vdot_gain_per_week`, the achievable time on this date, the date the goal
would be achievable, and a gap decomposition obtained by re-running the projection with
the inactivity windows removed and with volume at the ceiling.

### `race_html.py` and `reports.write_race_report` — the twin reports

Section order follows the house rule, decision then evidence then reference:

1. **Your race** — predicted time with its band, days out, goal verdict.
2. **Can you hit your target** — probability, required trajectory against the plausible
   ceiling, achievable time and achievable date, gap decomposition.
3. **Week by week to race day** — fan chart with an interval ribbon, plus its table
   twin: week, phase, volume, projected VDOT, predicted time, low and high, and flags
   for inactivity and taper weeks.
4. **The block** *(collapsed)* — per-week sessions with paces from that week's zones.
5. **How this was predicted** *(collapsed)* — every ensemble member with its time, its
   sigma and its citation, including the ones that were unavailable and why.
6. **Glossary and caveats** *(collapsed)*.

Two additions to `svgcharts.py`, both there to stop a point estimate being over-read:
an optional `ribbon` on `Series` filling between a low and high series in `line_chart`,
and `highlight_indices` on `column_chart` so inactivity weeks are visible in the volume
chart. Every value stays in a table twin, as always.

`html_report.py` promotes `_card` / `_table` / `_tile` / `_esc` to public names so
`race_html.py` reuses the shell and the stylesheet rather than forking them.

## New constants (all in `AnalysisConfig`)

| Field | Default | Source |
|---|---|---|
| `mmp_durations_s` | (60, 120, 300, 600, 1200, 1800, 3600) | The durations the mean-maximal curve is sampled at. Chosen to bracket the critical-speed window (120-1200 s, per `cs_min_dur_s`/`cs_max_dur_s`) and to give the Riegel fit a spread of at least 3x. Presentation of the search grid, not a published value. |
| `race_maximal_hr_frac` | 0.90 | HR-reserve fraction above which a rolling effort is treated as near-maximal. Taken from the existing Z4/Z5 boundary in `zones._HR_ZONE_PCT`, not from a separate published cut-off — a heuristic, and labelled as one in the report. |
| `fitness_hr_frac_min` | 0.45 | Lower bound of the range over which %HRR is an acceptable proxy for %VO2R; below it the HR-VO2 relationship curves and the estimate inflates. *Swain LA, Leutholtz BC. Heart rate reserve is equivalent to %VO2 reserve, not to %VO2max. Med Sci Sports Exerc 1997;29(3):410-4 — pubmed 9139182.* |
| `fitness_hr_frac_max` | 0.90 | Upper bound of the same range; above it HR plateaus toward maximum while VO2 does not. Same source. |
| `fitness_min_duration_s` | 900.0 | Floor below which an average HR has not settled and the estimate is dominated by the warm-up transient. Sized to the HR kinetics time constant rather than to a published threshold — a heuristic, labelled as one. |
| `fitness_max_decoupling_pct` | 10.0 | Decoupling above which `avg_hr` overstates the run's true oxygen cost. Twice the existing `decoupling_threshold_pct` (Friel), i.e. the point at which drift dominates. Heuristic, labelled as one. |
| `race_detrain_pct_per_week_short` | 2.3 | VO2max loss per week over the first 14 days of training cessation; gives 4.6% at two weeks, inside the published 4-7% range for trained athletes. *Mujika I, Padilla S. Detraining: loss of training-induced physiological and performance adaptations. Part I, Sports Med 2000;30(2):79-87; Part II, 30(3):145-54 — pubmed 10966148, 10999420.* |
| `race_detrain_pct_per_week_long` | 1.0 | Loss rate beyond 14 days, the slower second phase driven by the fall in maximal arteriovenous oxygen difference rather than by plasma volume. Same source. |
| `race_max_vdot_gain_per_week` | 0.40 | Ceiling on the rate of improvement: roughly 7% of VO2max over an eight-week block at VDOT 45, the upper end of what interval-training meta-analyses report for recreational responders (elite athletes gain 2-3% per block). Used as a clamp, never as an expectation. |
| `race_trend_damp_weeks` | 8.0 | Time constant of the diminishing-returns damping in the fallback tier, sized to the 6-8 week plateau consistently reported for VO2max training blocks. A heuristic that encodes a well-documented shape, not a published constant; labelled as one. |
| `race_trend_window_days` | 84.0 | Window the fallback slope is fitted over. Three months — long enough to average out a bad fortnight, short enough to describe current form. Heuristic. |
| `riegel_k_prior` | 1.06 | Population fatigue exponent in `T2 = T1 * (D2/D1)^k`. *Riegel PS. Athletic records and human endurance. American Scientist 1981;69(3):285-290.* |
| `riegel_k_marathon_prior` | 1.07 | The exponent used for marathon prediction where the population value underestimates. *Vickers AJ, Vertosick EA. An empirical study of race times in recreational endurance runners. BMC Sports Sci Med Rehabil 2016;8:26 — PMC5000509.* Riegel was well calibrated at 10 km (p=0.9) and the half (p=0.3) but significantly miscalibrated at the marathon (p<0.0001), ten minutes or more fast for about half of runners. |
| `riegel_k_min` / `riegel_k_max` | 1.04 / 1.12 | Bounds the individually fitted exponent is clamped to: the published spread across training levels, from elite to low-mileage. Same sources. |
| `tanda_c0` | 17.1 | Marathon pace regression, intercept. *Tanda G. Prediction of marathon performance time on the basis of training indices. J Sports Sci Med 2011;10(3):522-530.* `Pm (s/km) = c0 + c1*exp(c2*K) + c3*P`, with K the mean weekly distance in km and P the mean training pace in s/km over the eight weeks before the race. 22 runners, 46 races, RMSE about 4 min. |
| `tanda_c1` | 140.0 | Same source, amplitude of the volume term. |
| `tanda_c2` | -0.0053 | Same source, decay of the volume term per km/week. |
| `tanda_c3` | 0.55 | Same source, coefficient on mean training pace. |
| `tanda_rmse_s` | 240.0 | Published root-mean-square error of the above, used as that member's sigma. Same source. |
| `race_taper_weeks` | 2 | Taper duration. *Bosquet L, Montpetit J, Arvisais D, Mujika I. Effects of tapering on performance: a meta-analysis. Med Sci Sports Exerc 2007;39(8):1358-65 — pubmed 17762369.* A two-week taper was the most efficient of the strategies reviewed (27 of 182 studies). |
| `race_taper_volume_share` | 0.50 | Volume retained at the end of the taper. Bosquet's optimum was an exponential reduction of 41-60% with training intensity and frequency unchanged; 0.50 is the midpoint of that band. Same source. |
| `race_peak_weeks` | 3 | Length of the highest-volume, most race-specific phase before the taper. Structural convention from Daniels' Running Formula rather than a measured optimum; labelled as one. |
| `race_base_min_weeks` | 4 | Block length below which no separate base phase is created. Structural. |
| `race_down_week_every` | 4 | Recovery week cadence during the build phase. Widely used 3:1 loading pattern; not a measured optimum. Heuristic, labelled as one. |
| `race_down_week_share` | 0.75 | Volume retained in a down week. Heuristic, labelled as one. |
| `race_volume_ceiling_multiple` | 1.6 | Cap on total volume growth within one block, relative to the current four-week mean. Sized so that a 12-week block ramping at the 10% rule reaches the cap rather than compounding past it. Heuristic, labelled as one. |
| `race_return_volume_share` | 0.60 | Fraction of pre-break volume the first week after a layoff resumes at. Heuristic, labelled as one; the ACWR guard does the real work. |
| `race_long_run_cap_km` | 32.0 | Longest single run prescribed, for any race distance. Conventional marathon-plan ceiling; not a measured optimum. Heuristic, labelled as one. |
| `race_tau_grid` | ((28.0, 5.0), (42.0, 7.0), (56.0, 11.0)) | Candidate Banister time constants searched over. Centred on the existing `banister_tau_fitness`/`banister_tau_fatigue` defaults (Busso 2003) with one step either side. |
| `race_model_min_runs` | 30 | Minimum VDOT observations before the impulse-response fit is attempted. This spec's own identifiability guardrail, not a published threshold. |
| `race_model_min_days` | 84.0 | Minimum span those observations must cover. A fit over three weeks of data cannot identify a 42-day time constant. This spec's guardrail. |
| `race_model_min_r2` | 0.10 | Out-of-sample R-squared the fit must exceed to be used at all. Deliberately just above zero: the bar is "better than predicting the mean", not "good". This spec's guardrail. |
| `race_horizon_sigma_per_week` | 0.15 | VDOT-equivalent uncertainty added per week of horizon, over and above model error. Sized so a 16-week projection carries roughly the spread of the observed run-to-run scatter. Heuristic, labelled as one. |
| `race_spread_warn_pct` | 5.0 | Ensemble spread, as a percentage of the point estimate, above which the prediction is tiered down. Heuristic, labelled as one. |
| `race_interval_pct` | 80.0 | Width of the reported interval. Presentation only. |

## Refusals over guesses

Consistent with the foundation and report layers:

- **No HRmax means no feature.** Without `hr_max`/`hr_rest` there is no HR-reserve
  fraction, so there is no VDOT series, no trajectory and no prediction. The report
  renders an empty state naming what is missing and pointing at `--age`, exactly as
  `norms.py` does — it does not fall back to a guessed HRmax, because a fabricated one
  would silently mis-scale every number downstream.
- **No point estimate is ever printed without its band and its tier.** The same
  contract as `CriticalSpeedFit.confidence` and the `df.attrs` convention on the
  training-load frames.
- **A model that fails validation is not softened, it is replaced.** The report names
  which tier produced the number.
- **A race date in the past, or less than a week away, is rejected with a message**
  rather than given a projection.
- **No population percentile for a predicted race time.** Age-graded tables exist but
  none is shipped here, so `race_prediction` joins `norms.unbenchmarked_metrics()` and
  the report says why instead of inventing a placement.

## Glossary additions

One `Term` per printed metric, as always, each with `direction`, `improve`,
`improve_source` where the training guidance comes from elsewhere, `reference` only
where the literature publishes a range, and `source`: `race_prediction`,
`projection_band`, `goal_probability`, `riegel_exponent`, `vdot_trajectory`,
`training_phase`, `taper`, `detraining`, `mean_maximal_pace`.

Note the collision rule already learned in this repo: glossary prose is report text, so
the taper and detraining entries must not use wordings the race-report tests assert the
absence of.

## Out of scope

- **Course-specific correction** (elevation profile, surface). `gap.py` has the
  machinery, but a course profile is not in the export. The prediction is stated as
  flat-course and the report says so.
- **Age-graded race-time percentiles** (WMA tables). See "Refusals over guesses".
- **Pacing-split optimisation, nutrition, hydration, strength and cross-training.**
- **Multi-race season planning.** One target race per invocation.
- **Changes to `garmin_export/`.** The CSV schema is a fixed upstream contract.
