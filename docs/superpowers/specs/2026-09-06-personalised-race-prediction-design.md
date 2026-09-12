# Personalised race prediction: endurance profile, durability and readiness

Status: design + implemented
Supersedes nothing. Extends
`2026-09-06-race-prediction-and-training-plans-design.md`, which built the
four-model ensemble in `racetime.py`. That ensemble stays; this spec adds the
features it was missing and changes how its members are weighted.

## The problem

The shipped ensemble predicts too fast for a runner whose racing is not much
better than their hard training. Three causes, all structural:

1. **Daniels' VDOT is a one-parameter model.** `zones.pct_vo2max_at_time` is a
   fixed curve: one VDOT determines the time at every distance. The curve is a
   population average. The published spread in the equivalent individual
   parameter — the endurance index — is −4.07 to −9.96 %VO2max per ln-unit of
   time, mean −6.40 ± 1.50 (Peronnet, Thibault, Rhodes & McKenzie, *Med Sci
   Sports Exerc* 19(6):610-615, 1987; n=18 male marathon runners, VO2max 66±5).
   An athlete at the steep end of that range is 3.6 %VO2max per e-fold worse
   than an athlete at the shallow end; over the ~2.5 e-folds from a 7-minute
   effort to a half marathon that is roughly 9% of speed. Daniels' table cannot
   express it, and the member carries a flat 2% sigma, so it dominates the
   inverse-variance weighting regardless.

2. **The anchor is a training effort, and extrapolation is free.** Both
   `_riegel_anchor` and `fitness.calibrate` take the *maximum* over the
   mean-maximal curve, which is correct (an effort is a lower bound on fitness)
   but means the anchor is typically a 3-10 minute window cut out of an interval
   session. Predicting a 90-minute race from it is a large extrapolation, and no
   member's sigma grows with the size of that extrapolation. Vandewalle et al.,
   *BioMed Res Int* 2018:8203062, compared power-law, hyperbolic, logarithmic and
   exponential models on elite runners and found extrapolation accuracy to long
   distances differs sharply by model — the asymptotic (critical-speed) family
   worst — which is exactly the information the current equal treatment throws
   away.

3. **Nothing models durability.** The determinants of endurance performance are
   not constant during the race. After 120 min of running in well-trained male
   marathon runners, VO2peak fell 7.1%, speed at lactate threshold 6.6% and
   running economy worsened 5.8%, with an individual range of 0-16% (Zanini,
   Folland & Blagrove, *Scand J Med Sci Sports* 35(5):e70076, 2025; n=13). In
   recreational runners, 90 min of low-intensity running cut lactate-threshold
   speed by 5.3 ± 6.4% (men) and 5.8 ± 4.4% (women) — note the SD is as large as
   the mean (Nuuttila et al., *Eur J Appl Physiol* 125(3):697-705, 2024; n=31).
   Jones, *J Physiol* 602(17):4113-4128, 2024, names this "physiological
   resilience" as an independent, fourth determinant of endurance performance
   alongside VO2max, threshold and economy, and reports inter-individual
   variation in the deterioration of critical power from <1% to ~32%.

## What is added

Three measurements from the athlete's own data, and one change to how the
ensemble is combined.

### 1. Endurance index (`endurance.py`)

Peronnet & Thibault, *J Appl Physiol* 67(1):453-465, 1989, model sustainable
speed as a linear function of the natural log of duration beyond the time to
exhaustion at maximal aerobic speed:

    v(t) / v_MAS = 1 + (EI / 100) * ln(t / t_MAS),    t > t_MAS

with `t_MAS = 420 s` (the 7 minutes the model assumes VO2max can be held) and
`EI` negative, in % of MAS lost per e-fold of duration.

This report fits the two-parameter form directly, so no separate vVO2max
estimate is needed:

    v(t) = v_ref + s * ln(t / t_MAS),   EI = 100 * s / v_ref

over the athlete's own `efforts.mean_maximal_curve` points at or beyond
`t_MAS`. The fit is weighted toward heart-rate-gated points, because a
non-maximal window is a lower bound and would flatten the slope.

`EI` is shrunk toward the population prior (−6.40) in proportion to the evidence
— the same estimator shape as `racetime.riegel_exponent` — and clamped to the
published range [−9.96, −4.07]. Shrinkage matters: with three curve points the
fitted slope is mostly noise.

Prediction: solve `v(t) * t = distance` for `t`. Speed is monotonically
decreasing in `t` and distance covered monotonically increasing, so the root is
unique and `brentq` finds it, exactly as `racetime.time_at_vdot` does.

**Why this is the member that fixes the complaint.** It is the only member
fitted to the *shape* of the athlete's own effort curve rather than to its level.
A runner whose long efforts fall away steeply relative to their short ones gets a
steep EI and a slower predicted race, from their own data, with no tuning.

`daniels_endurance_index(vdot)` fits the same log model to
`zones.velocity_at_vdot` over the same durations, giving the EI that Daniels'
table *assumes*. The gap between it and the athlete's own EI is the report's
answer to "why is this slower than the VDOT calculator said".

### 2. Durability (`durability.py`)

Durability is measured, not assumed, from the athlete's own long runs: the
median `decoupling_pct` over runs at or beyond `cfg.long_run_min_s`. Decoupling
is the heart-rate/speed divergence between the halves of a steady effort and is
the field proxy for the laboratory declines above; Friel's published reading is
that under 5% is good, over 5% is drift (already `cfg.decoupling_threshold_pct`).

The derate is **relative, not absolute**. Daniels, Riegel and Tanda are all
fitted to *race* results, so the typical athlete's durability decline is already
inside them. Applying the full Zanini decline on top would double-count it. What
is not inside them is this athlete's deviation from typical:

    excess_pct    = median_long_run_decoupling - cfg.decoupling_threshold_pct
    duration_term = clamp((t_race - t0) / (t_ref - t0), 0, ...)
    derate_pct    = cfg.durability_gain * excess_pct * duration_term

with `t0 = 3600 s` (durability declines are not measurable before about an hour;
Zanini found the changes at 90 and especially 120 min) and `t_ref = 7200 s` (the
120-minute point the 6.6% sLT decline was measured at). `durability_gain`
translates a percentage point of excess decoupling into a percentage point of
race-pace derate at `t_ref`; it is set to 1.0, i.e. one for one, which is a
modelling choice this spec owns rather than a published coefficient, and is
stated as such in the report. The derate is signed: a runner whose long runs
decouple *below* 5% earns a small speed-up, capped the same way.

### 3. Race readiness (`durability.py`)

Two training-volume facts predict race time independently of any pace-based
model:

* Weekly training mileage predicts race time over and above Riegel; adding it
  cut mean squared error from 380.7 to 227.6 min^2 in 2,303 recreational
  runners, and k=1.07 fitted their marathons better than Riegel's 1.06 (Vickers
  & Vertosick, *BMC Sports Sci Med Rehabil* 8:26, 2016).
* Training volume under 40 km/week, and a longest endurance run under 25 km,
  are each associated with a slower marathon finish (van Poppel et al.,
  *Scand J Med Sci Sports* 2018 / PMC7496388, marathon and half-marathon
  training volume and longest endurance run vs performance).

So a race longer than about an hour carries a readiness penalty when the
athlete's recent weekly volume is below `cfg.ready_weekly_km_floor` (40 km) or
their longest recent run covers less than `cfg.ready_long_run_share` (0.60) of
the race distance. Each shortfall contributes a percentage penalty scaled by how
far short it falls, capped at `cfg.ready_max_penalty_pct`. Below the hour the
penalty is zero: a 10k is not lost to a short long run.

The two penalties and the durability derate are summed and clamped to
`cfg.race_derate_cap_pct` either way, and applied to the ensemble point estimate
and both interval ends. The report prints the components, never just the total.

### 4. Extrapolation-aware weighting (`racetime.py`)

Every member now declares the duration it is anchored on, and its sigma is
inflated by how far it has to extrapolate:

    sigma *= 1 + cfg.race_extrapolation_sigma * abs(ln(t_race / t_anchor))

Anchors: Daniels — the effort the VDOT was calibrated from, or `t_MAS` when the
VDOT came from the heart-rate scale; Riegel — its own gated anchor effort;
critical speed — the midpoint of its fitted window; endurance profile — the
longest point in its fit; Tanda — none (it is fitted at the marathon and is
applied only there, so it never extrapolates).

Daniels carries one further inflation, because its error here is not random:

    sigma *= 1 + cfg.race_daniels_ei_sigma * abs(EI_athlete - EI_daniels) / 1.50

where 1.50 is the published between-athlete SD of the endurance index. An
athlete one SD off the table's assumed profile roughly doubles that member's
error bar, which is the correct statement — the table is not wrong, it is
answering for a different runner.

## What is deliberately not done

* **No blending of the athlete's EI into Daniels' curve.** The table is
  published as a unit; re-parameterising it would produce numbers that are
  neither Daniels' nor anyone's. The endurance-profile member is the
  individualised answer and stands beside the table instead.
* **No absolute durability derate.** See above: it would double-count.
* **No new anchor selection.** `max` over the curve stays, for the reason
  CLAUDE.md already records — an effort is a lower bound. The extrapolation
  sigma is what prices the anchor being short, not a different anchor.
* **Course profile, altitude and age grading** stay out of scope, as in the
  parent spec.

## Constants added to `AnalysisConfig`

| Field | Value | Source |
|---|---|---|
| `ei_t_mas_s` | 420.0 | Peronnet & Thibault 1989 (tMAS = 7 min) |
| `ei_prior` | −6.40 | Peronnet et al. 1987, mean of 18 marathon runners |
| `ei_prior_sd` | 1.50 | Peronnet et al. 1987, SD |
| `ei_min` / `ei_max` | −9.96 / −4.07 | Peronnet et al. 1987, observed range |
| `ei_min_points` | 3 | this spec: shrinkage weight and fit floor |
| `ei_gate_hr_frac` | reuses `race_maximal_hr_frac` | — |
| `durability_min_runs` | 3 | this spec: guardrail |
| `durability_t0_s` | 3600.0 | Zanini 2025: no measurable decline before ~90 min |
| `durability_ref_s` | 7200.0 | Zanini 2025: the 120-minute measurement point |
| `durability_gain` | 1.0 | this spec: modelling choice, stated in the report |
| `durability_max_pct` | 8.0 | Zanini 2025 individual range 0-16%, halved as a deviation |
| `ready_weekly_km_floor` | 40.0 | van Poppel et al.: <40 km/wk slower marathon |
| `ready_long_run_share` | 0.60 | van Poppel et al.: <25 km longest run of 42.2 km |
| `ready_min_race_s` | 3600.0 | this spec: below an hour, volume is not the limiter |
| `ready_max_penalty_pct` | 6.0 | this spec: cap |
| `race_derate_cap_pct` | 12.0 | this spec: cap on the total |
| `race_extrapolation_sigma` | 0.35 | this spec: sigma multiplier per e-fold extrapolated |
| `race_daniels_ei_sigma` | 1.0 | this spec: one SD of EI mismatch doubles Daniels' sigma |

The `this spec` rows are modelling choices with no published value behind them.
They are named as heuristics in the glossary and in the report's caveats, per the
existing rule that a contested number travels with its tier.

## Report changes

`race_report.html` and `race_report.md` gain one card, placed directly after the
headline because it is what changes the decision: **"Why this is not the
calculator time"** — the athlete's endurance index against the one Daniels'
table assumes, the measured durability and its derate, the readiness shortfalls,
and the total adjustment in seconds. The models table gains an "extrapolates
from" column. Glossary terms are added for `endurance_index`, `durability` and
`race_readiness`.

`analyze`'s output is untouched: none of this is reachable from `run_analysis`.
