# Progress: how my running is changing, now against then

Date: 2026-12-19. Status: built.

## The question

Trends answers "how is this number moving week by week?". Progress answers a
different one: "how does my running *now* compare with how it was?". It is a
separate tab with one control — compare with 3, 6 or 12 months ago — rather
than a fifth and sixth Trends card, because every card on it is read as a
then-against-now comparison and none as a time series.

**Windows.** "Now" is the 8 weeks ending on the last run in the export. "3
months ago" is the 8 weeks ending three calendar months before that, and the
same for 6 and 12 (`progress_window_weeks`, `progress_lookbacks_months`). Eight
weeks is the window the plan and Tanda already read volume over
(`race_volume_window_weeks`); on the author's history it holds 24-38 runs.

Four cards:

1. **Heart rate at each pace**, with the conditions accounted for.
2. **Form at each pace**: cadence, stride length, ground contact, vertical
   oscillation, and how the athlete speeds up.
3. **Best times** at 1 km, 5 km, 10 km and the half, found inside runs.
4. **The rest of the running**: weekly distance, runs per week, longest run,
   long-run decoupling, performance index, and Garmin's VO2max beside it (never
   blended in).

## 1. Heart rate at each pace

### What is compared

Not each run's average. An interval session's average blends warm-up, reps
and recoveries into a pace that was never run. The unit is the **steady
minute**: each stream is cut into `progress_minute_s` (60 s) slices, and a
slice is kept only if

- it starts at least `progress_skip_s` (600 s) into the run — heart rate takes
  two to three minutes to settle after a change in pace (heart-rate on-kinetics
  τ ≈ 30-60 s at moderate intensity; Xu & Rhodes, Sports Med 27(5):313-27,
  1999) and the first minutes of a run are also its warm-up; ten minutes is
  this app's conservative margin;
- pace is steady inside it: speed coefficient of variation at most
  `progress_steady_cv` (0.10; heuristic);
- it is flat: net grade over the slice within ±`progress_flat_grade` (2%),
  after the same rolling-median altitude smoothing `gap.py` uses — Minetti
  et al. 2002 put the cost of a 2% grade at roughly 10% over flat, so steeper
  slices would carry a hill in their heart rate;
- it is running: speed at least `progress_min_speed_mps` (1.8 m/s, slower
  than 9:15/km is walking pace for this purpose) and heart rate present.

On the author's 195-run export this keeps 8,053 minutes from 177 runs.

### What is accounted for, and how each condition earned its place

Heart rate at a fixed pace rises with things that are not fitness. Each is
fitted as a condition of the minute, centred on the athlete's own median, and
bounded to the sign its mechanism allows (the same rule as
`fitness.COVARIATE_DIRECTIONS`):

| Condition | Sign | Mechanism |
|---|---|---|
| `log_elapsed` — ln(minutes into the run) | + | cardiovascular drift: stroke volume falls and heart rate climbs at a fixed work rate (Coyle & González-Alonso, Exerc Sport Sci Rev 29(2):88-92, 2001) |
| `km_before` — distance already run | + | the same drift, read as work done rather than time |
| `rhr_dev` — morning resting HR minus own 28-day median | + | an elevated resting HR marks incomplete recovery, illness or heat (Buchheit, Front Physiol 5:73, 2014) |
| `hrv_dev` — overnight HRV minus own 28-day median | − | the parasympathetic side of the same signal (Plews et al. 2013) |
| `sleep_dev` — sleep hours minus own 28-day median | − | short sleep raises submaximal HR (Mougin et al., Eur J Appl Physiol 63:77-82, 1991) |
| `stress_dev` — previous day's Garmin stress minus own median | + | as `fitness.stress_baseline` |
| `temp_c` — the watch's temperature reading | + | heat raises HR at a fixed pace (González-Alonso et al., J Appl Physiol 86(3):1032-9, 1999) |
| `days_since` — days since the previous run, capped at 7 | + | plasma volume and stroke volume start to fall within days of stopping (Coyle et al., J Appl Physiol 57(6):1857-64, 1984; Mujika & Padilla 2000) |
| `freshness` — last 7 days' km minus the weekly mean of the last 42 | − | accumulated fatigue *lowers* submaximal and maximal HR (Le Meur et al., Med Sci Sports Exerc 45(11):2061-71, 2013; Bosquet et al., Br J Sports Med 42(9):709-14, 2008) |

**Every day-level condition is a deviation from the athlete's own rolling
baseline, never the raw value.** Raw resting HR and raw weekly mileage both
track fitness: resting HR falls and mileage rises as the athlete gets fitter.
Adjusting a then-against-now comparison for them removes exactly the
improvement the card exists to show. On the author's data raw prior-week
mileage came out at −0.36 bpm per km and was the second-strongest term; applied
across windows, it would have charged a higher-volume "now" with the heart
rate its volume had earned.

**Fitness is absorbed by period dummies.** The model carries one intercept per
`progress_period_days` (56-day) block, so a condition's coefficient is
identified from variation *within* a block, not from the fitness trend across
them.

`hr = f(speed) + period + Σ β_k (x_k − median_k)`, `f` quadratic in speed.

**A condition must earn its place out of sample, per athlete.** Candidates
enter by forward selection, scored by root-mean-square error on held-out runs
(`GroupKFold` over runs, `progress_cv_folds` = 8): a condition is kept only if
it lowers that error by at least `progress_min_gain_bpm` (0.02 bpm). Folds are
grouped by run, not split forward in time like `projection`, because the
question is "does this condition explain heart rate in a run the fit has not
seen", and the period intercepts cannot be estimated for a block that lies
wholly in a forward test fold.

What the author's history kept, as built (7,850 minutes, 178 runs; held-out
RMSE 8.07 bpm with speed and period alone, 6.43 with the kept conditions):

| Condition | Kept | Effect as the card prints it |
|---|---|---|
| log_elapsed | yes | +4.6 bpm from 20 to 40 minutes in (β = 6.6 per e-fold) |
| rhr_dev | yes | +1.8 bpm when resting HR is 5 bpm above usual |
| freshness | yes | −2.3 bpm in a week 10 km bigger than usual |
| km_before | no — absorbed by log_elapsed | |
| days_since | no — +0.9 bpm/day alone in the prototype, absorbed once the rest are in | |
| temp_c | no | +0.84 bpm/°C alone, nothing once the rest are in; the watch reads 25-32 °C |
| sleep_dev | no | worse out of sample than leaving it out |
| hrv_dev | no | |
| stress_dev | no | small gain alone, absorbed by rhr_dev |

A first prototype with a cruder flat filter (|Δaltitude| < 3 m) also kept
`days_since`; which marginal conditions survive moves with the data, which is
why selection runs per athlete on every build rather than being fixed here.

On that history the result is −3.6 bpm against 12 months ago (90%: −6.6 to
−1.1, `good`), no clear change against 6, and +4.8 bpm (+3.0 to +6.9,
`warning`) against 3 — the last eight weeks are a half-marathon block, and the
heavier weeks are already accounted for.

Every candidate prints on the card with its verdict — kept with its effect, or
"tested: no measurable effect on your runs", or "not enough data" — so "did it
account for sleep?" has an answer on screen.

**Weather is the watch's own temperature sensor**, worn on the wrist and warmed
by it; the export has no air temperature or humidity. Real weather would need
the run's GPS position sent to an outside service, which is exactly the
location data the local-app design keeps on the Mac. Not done; the caveat says
what the temperature reading is.

### The comparison

Each minute's heart rate is moved to reference conditions — the athlete's own
medians, and `log_elapsed` at its median — by subtracting `Σ β_k (x_k −
median_k)`, then moved to the centre of its pace band along the fitted speed
curve, so a window whose minutes sit at the fast end of a band is not charged
for it.

Pace bands are `progress_band_s` (30 s/km) wide. A band is shown for a window
only with at least `progress_min_band_minutes` (10) minutes from
`progress_min_band_runs` (3) runs.

Minutes within a run are not independent, so the interval is a **cluster
bootstrap over runs** (`progress_bootstrap` = 400 resamples, fixed seed so the
payload is reproducible; Field & Welsh, J R Stat Soc B 69(3):369-90, 2007),
`progress_interval` = 90%. The headline difference is the mean over bands both
windows have, weighted by the smaller window's minutes, bootstrapped the same
way. It is `good` when the whole interval is below zero, `warning` when it is
wholly above, `neutral` otherwise ("no clear change").

## 2. Form at each pace

Same steady minutes. Vertical oscillation is exported as `*_mm` but Garmin
reports centimetres (8-9 on every run), so it is shown as centimetres unscaled.
The stream's `cadence` is per leg (83 ≈ 166 steps/min;
checked against the summary `avg_cadence` on 15 runs), so it is doubled.
Stride length is not in the stream; it is `speed / (cadence / 60)`, which on the
same 15 runs matches Garmin's own `avg_stride_length_cm` to within 2 cm.

**At a fixed pace, cadence and stride are one fact, not two** — pace = stride ×
cadence — so the card does not present them as independent findings. The
headline is the cadence change at matched paces, and the stride line says what
that necessarily did to the stride. What *can* vary independently is **how the
athlete speeds up**: the share of a speed increase that comes from stride
rather than cadence, `d ln(stride) / d ln(speed)` from a log-log fit per window
(so 1 − that share comes from cadence). Ground contact time and vertical
oscillation are shown per band too.

None of these has a better direction: a higher step rate at a given pace lowers
loading at the hip and knee (Heiderscheit et al., Med Sci Sports Exerc
43(2):296-302, 2011), but no step rate is a fitness target, and the glossary's
`direction` is `neither` for all of them. The card is `neutral`.

Running power is not shown. Garmin's wrist power is computed from speed, grade
and body mass, so watts per unit of speed is close to constant by construction
and would read as an economy measure it is not.

## 3. Best times

For each of `progress_best_distances_m` and each window, the fastest stretch of
any run covering that distance (a two-pointer over cumulative distance, so the
5 km inside a 10 km tempo counts), with its heart rate checked against
`efforts.maximal_hr_frac` for its own duration. A best that does not clear the
bar is labelled "not an all-out effort": a slower 5 km in a block with no hard
5 km is not evidence of lost fitness, and the card says so instead of reading
it as a decline.

## 4. The rest

Per window: mean weekly distance, runs per week, longest run, median
decoupling over runs of at least `long_run_min_s`, median performance index,
and median Garmin VO2max. Each carries its glossary term and its direction, so
the change is tiered `good`/`warning` only where the term has a better
direction and the change is larger than `progress_change_floor_pct` (2%) —
smaller moves read as "about the same".

## Payload

`dashboard.json` gains `progress` and `SCHEMA_VERSION` becomes 6. Every
lookback's comparison is computed in the analysis and shipped, so the page
switches between them without deciding anything. Every number travels as a
value and a label.
