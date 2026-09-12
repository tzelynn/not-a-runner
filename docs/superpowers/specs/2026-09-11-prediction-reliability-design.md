# Prediction reliability: conditioning the fitness estimate and combining the ensemble honestly

Status: design. Citation source for the `fitness_*` covariate block, the
`race_member_rho_*` / `race_horizon_sigma_per_week_modelled` /
`race_heterogeneity_warn` constants, and the changes to
`projection.ResponseFit`, `projection._trend_inputs` and `racetime._combine`.

Parent specs:

- `2026-09-06-race-prediction-and-training-plans-design.md` (the ensemble, the
  projection tiers, the mean-maximal curve)
- `2026-09-06-personalised-race-prediction-design.md` (the endurance profile,
  durability, readiness, extrapolation pricing)

## The problem

Measured on a real 16-month history (162 runs with streams, 468 days of
wellness, target a half marathon 12 weeks out) the shipping pipeline reported:

```
Predicted time   2:27:24
80% range        2:03:17 – 2:52:54      (±24 min, 34% of the point estimate)
Confidence       trend
```

Two things are wrong with that, and the second is the more serious one.

**The interval is about twice as wide as the evidence supports.** It is built
from three pieces that are each individually defensible and together double- and
triple-count:

| Piece | Width at 12 weeks | Where it comes from |
|---|---|---|
| `sigma_within` | ±9.9 min | each member's own sigma, inverse-variance combined |
| `sigma_between` | ±8.7 min | `(max − min) / 2` across members |
| `sigma_vdot` | ±12.4 min | `race_horizon_sigma_per_week × weeks_out` |

**The level is not credible.** The athlete's own history contains a 60-minute
effort at 6:11/km and a 30-minute effort at 5:46/km, both at 85–86% of heart-rate
reserve. The report predicted a half marathon at **6:59/km** — slower than an
hour-long training run. A prediction that a runner cannot hold, for half a
marathon, a pace they have already held for an hour is not a wide prediction, it
is a wrong one.

Both faults have the same root: **the per-run fitness estimate is read as if the
only thing that varies between runs is fitness.**

## Finding 1: duration is the dominant confound, and it is not controlled for

`fitness.vdot_series` inverts `%HRR ≈ %VO2R` (Swain & Leutholtz 1997) on each
run: a known neutralised speed at a known HR-reserve fraction implies a VO2max.
The parent spec identifies intensity as the confound on that inversion and
carries `hr_frac` as a covariate for exactly that reason.

Duration is a larger confound and was not carried. Over this history, on the
calibrated series:

```
Spearman(vdot, log duration)  r = −0.596   p < 1e-13   (n = 132)
Spearman(vdot, hr_frac)       r = +0.229   p = 0.008
```

The mechanism is cardiac drift, not the endurance curve: at a fixed oxygen cost,
heart rate rises through a long run, so the average heart rate over a two-hour
run overstates the oxygen cost it was bought at, and the inverted VO2max comes
back low. It is the same class of error as the intensity confound — a property
of the *observation*, not of the athlete — and it earns the same treatment.

Scored out of sample against the Banister basis the design already uses
(`vdot ~ 1 + fitness + fatigue + covariates`, `TimeSeriesSplit(3)` and 5-fold,
n = 132):

| Design | K-fold resid. sd | TS-CV resid. sd | TS-CV R² |
|---|---|---|---|
| Banister only | 3.536 | 3.900 | −0.148 |
| **+ `hr_frac` (shipping)** | **3.442** | **3.831** | **−0.098** |
| + log duration | 2.465 | 2.808 | 0.419 |
| + resting-HR deviation | 2.505 | 2.796 | 0.427 |
| + stress deviation | **2.445** | **2.710** | **0.460** |
| + sleep score, HRV, body battery | 2.459 | 2.721 | 0.449 |
| wellness but no log duration | 3.415 | 3.805 | −0.050 |

The shipping design scores **R² = −0.098**: worse than predicting the mean. That
is why `fit_response` refuses it (`race_model_min_r2 = 0.10`) and why the report
falls to the `trend` tier on a history that is long and dense enough to deserve
better. Adding log duration flips the model from rejected to accepted.

## Finding 2: wellness helps, but only second-order, and only one field survives

The user's export carries 468 days of near-complete daily wellness. Every field
was tested. Against the residual left after `hr_frac` and duration:

| Field (deviation from own trailing 28-day median) | Contribution |
|---|---|
| `avg_stress` | **R² 0.427 → 0.460**, sd 2.796 → 2.710; coefficient −0.14 VDOT per point of excess stress, stable sign |
| `resting_hr` | Spearman vs. residual −0.211 (p = 0.015), but the coefficient **flips sign** to +0.08 in the full design — collinear with load, not independently informative |
| `sleep_score`, `sleep_duration_s` | p = 0.09 / 0.20 vs. residual; no out-of-sample gain |
| `hrv_avg_ms` | no signal at all (r = +0.07, p = 0.42) |
| `body_battery_high/low` | no out-of-sample gain |
| `vo2max_running`, `weight_kg` | empty in the export |

So: **`avg_stress` deviation is carried as a covariate; nothing else is.** It is
worth about 4% of the residual, against 27% for duration. Reporting a
sleep-score term whose only support is an in-sample correlation would be the
same mistake as the invented percentile the report layer already refuses.

The physiological reading is the one the report gives: a day of elevated
autonomic stress raises heart rate at a given oxygen cost, which biases the
inverted VO2max low, in the same direction and by the same mechanism as cardiac
drift. It is a property of the day, not of the athlete's fitness.

Garmin's own `vo2max` is present on 160 activities and is **not** blended in.
`fitness.garmin_crosscheck` reports it and says so; that stays. Its day-to-day
standard deviation over the last 90 days is 0.39, which is a smoothed
proprietary output, not an independent measurement, and folding it in would
smuggle an unauditable input into the number.

## Finding 3: the level was read off a single run

`projection._trend_inputs` returns `current = window['vdot'].iloc[-1]` — the
last run's estimate, one draw from a distribution whose standard deviation is
2.8–3.5 VDOT. On this history the last run was long and easy, so:

```
last run's estimate                   26.68
calibrated series median              29.01
covariate-corrected level at today    31.32
best maximal effort in the history    33.06
```

The 27.5 the report projected traces directly to the 26.68. Corrected, the same
pipeline and the same calibration give 31.32, and a half marathon at 6:28/km —
between the athlete's hour-long effort pace and their easy pace, which is where
it belongs.

The fix is not smoothing for its own sake: it is that the level must be read off
the *fitted trajectory* at today's date with the covariates held at the
athlete's own median, exactly as the projection already holds `hr_frac`. The
trend tier gets the same treatment — the Theil-Sen line evaluated at the last
date rather than the last observation, on the covariate-residualised series.

## Finding 4: `sigma_vdot` is a flat heuristic standing in for a computable quantity

`_row` sets `sigma = hypot(sigma_model, race_horizon_sigma_per_week × weeks_out)`
with `race_horizon_sigma_per_week = 0.15`, and the trend tier passes
`sigma_model = 0`. At 12 weeks that is 1.80 VDOT of uncertainty with nothing
behind it, worth ±12.4 minutes of interval — the single widest contributor.

The uncertainty in *where the fitted trajectory is* is not a heuristic. It is
the standard error of the fitted mean, `sqrt(xᵀ Σ x)` for the design row at that
week, propagated from the parameter covariance `Σ = s² (XᵀX)⁻¹` with `s²` the
out-of-sample residual variance. On this history that is **0.311 VDOT**, not
1.80.

Two distinct quantities were being conflated:

- `fit.sigma`, the residual sd, is the spread of *one more run's* estimate. It
  is not the uncertainty in the athlete's fitness, and using it as such is a
  category error — a hundred runs scattering ±2.7 pin the level to ±0.3.
- The horizon term is real but is about the *future*: the plan may not be
  followed, and the model may drift. It stays, but a fit validated out of
  sample earns a smaller one than an unvalidated linear extrapolation.

### Constants

- `race_horizon_sigma_per_week_modelled = 0.08` — the horizon penalty for a
  `modelled` fit, half the `trend` tier's 0.15. Both are this report's own
  heuristics and the report names them as such; the ratio encodes that a fit
  which beat the mean out of sample has already demonstrated it tracks this
  athlete, and the residual risk is the plan not being followed rather than the
  model being wrong.

## Finding 5: the ensemble double-counts its own disagreement

`_combine` computes an inverse-variance mean, then adds `(max − min) / 2` as
between-model heterogeneity. That term assumes any spread between the members is
excess variance over and above their own error bars. It is not: members with a
±14 minute sigma are *expected* to land 14 minutes apart, and charging that
spread again is charging it twice.

The published estimator for exactly this decomposition is DerSimonian & Laird
(Control Clin Trials 7(3):177-188, 1986):

```
Q    = Σ wᵢ (tᵢ − t̄)²          w = 1/σ²
C    = Σw − Σw²/Σw
τ²   = max(0, (Q − df) / C)
I²   = max(0, (Q − df) / Q)     Higgins & Thompson, Stat Med 21(11):1539-58, 2002
```

`τ²` is the between-model variance that the members' own sigmas do *not*
already explain. On this history:

```
Q = 0.73 on 2 df   →   τ² = 0
```

The three members agree *better* than their error bars predict. The shipping
code charged ±8.7 minutes for heterogeneity that measurably does not exist.

`I²` replaces the raw-spread rule in `_tier` for the same reason. A 12% spread
between members whose sigmas are 7–11% is agreement, and calling it
"the models disagree by 12%" is wrong. `race_heterogeneity_warn = 0.50` is
Higgins & Thompson's conventional cut for substantial heterogeneity.

### Finding 5b: the members are not independent

Inverse-variance weighting assumes independent estimates. `Daniels VDOT` and
`Endurance-corrected VDOT` are the *same* prediction — the second is the first
multiplied by a shape correction — so counting them as two votes understates the
combined error and lets the Daniels family outvote Riegel two to one.

The combination therefore becomes generalised least squares over a correlation
matrix built from each member's declared `family`:

```
Σ     = diag(σ_eff) · R · diag(σ_eff)     σ_eff = sqrt(σ² + τ²)
var   = 1 / (1ᵀ Σ⁻¹ 1)
point = var · (1ᵀ Σ⁻¹ t)
```

- `race_member_rho_family = 0.90` — two members that re-price the same
  underlying estimate.
- `race_member_rho_cross = 0.30` — two members fitted from different
  literature, which nonetheless read the same athlete's mean-maximal curve.

Both are this report's own heuristics, sized so the correlation matrix stays
positive definite for every subset of members that can occur, and the report
names them as heuristics. Where the matrix is not positive definite the
combination falls back to independence with `τ²`, which is the conservative
direction. A GLS point estimate can fall outside the members' range when they
are strongly correlated; it is clipped to that range, because a report that
predicts a time no model predicted is not reporting an ensemble.

## Net effect

On the same history, same data, same 12-week block:

| | Shipping | This spec |
|---|---|---|
| Fitness level at race week | 27.5 | 31.3 |
| Projection tier | `trend` | `modelled` (R² 0.46) |
| `sigma_vdot` at 12 weeks | 1.80 | 0.31 ⊕ 0.96 horizon |
| Ensemble `sigma_between` | ±8.7 min | ±0.0 min (τ² = 0), ±1.5 min from member correlation |
| Predicted half marathon | 2:27:24 | ~2:16 |
| 80% range | ±24 min (34% wide) | ~±13 min (~19% wide) |

The range narrows because two of its three components were not measurements.
The level moves because it was read off one run.

## What this does not change

- The level/shape separation. `endurance.py` still supplies the fall-off with
  duration and `racetime._endurance_member` still re-runs only the
  extrapolation on it. The duration covariate added here is about the
  *observation's* bias, not the athlete's endurance, and the two are fitted from
  different data.
- The durability derate stays a signed deviation from typical, capped.
- Extrapolation is still priced per member.
- Garmin's VO2max is still reported and never blended.
- `analyze`'s output. This is a `race` change; `test_race_cli` still asserts
  `report.html` and `report.md` byte-identical.
