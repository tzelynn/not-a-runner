"""Grounded, overridable default constants for the analysis layer.

Every value is a published default with a citation in
docs/superpowers/specs/2026-07-12-running-analysis-foundation-design.md, or, for
the race_* / fitness_* / riegel_* / tanda_* / mmp_* block, in
docs/superpowers/specs/2026-09-06-race-prediction-and-training-plans-design.md,
or, for the ei_* / durability_* / ready_* block and the extrapolation sigmas, in
docs/superpowers/specs/2026-09-06-personalised-race-prediction-design.md.
Override with dataclasses.replace(DEFAULTS, field=value).
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class AnalysisConfig:
    # Grade-adjusted pace — Minetti 2002 polynomial (c5..c0) and clamp.
    minetti_coeffs: tuple[float, float, float, float, float, float] = (
        155.4, -30.4, -43.3, 46.3, 19.5, 3.6,
    )
    grade_clamp: float = 0.45
    altitude_smooth_window: int = 15  # samples (~seconds) for rolling-median smoothing

    # Temperature model — El Helou 2012 / Ely 2007 (local linear approximation).
    temp_opt_c: float = 10.0
    temp_k_pct_per_c: float = 0.7  # % slowdown per C above optimum (recreational)

    # TRIMP — Banister exponential (Morton/Banister 1990). Male defaults.
    trimp_a: float = 0.64
    trimp_b: float = 1.92

    # ACWR — EWMA (Gabbett/Murray 2017). Exploratory / contested.
    acwr_lambda_acute: float = 0.25       # 2/(7+1)
    acwr_lambda_chronic: float = 0.069    # 2/(28+1)
    acwr_sweet_low: float = 0.8
    acwr_sweet_high: float = 1.3

    # Banister fitness-fatigue (Busso 2003). Descriptive only.
    banister_tau_fitness: float = 42.0
    banister_tau_fatigue: float = 7.0
    banister_k1: float = 1.0
    banister_k2: float = 2.0

    # Efficiency / decoupling — Friel.
    decoupling_threshold_pct: float = 5.0

    # Critical speed fit bounds — efforts must be maximal, 2-20 min, distinct.
    cs_min_efforts: int = 2
    cs_min_dur_s: float = 120.0
    cs_max_dur_s: float = 1200.0

    # Statistical attribution — small-data guardrails.
    attr_max_predictors: int = 12
    attr_n_splits: int = 5
    attr_perm_repeats: int = 20
    attr_corr_threshold: float = 0.8  # Spearman |r| for collinearity clustering

    # Intensity distribution — Seiler 2010 polarized-training model, mapped
    # onto %HR-reserve zones (easy = Z1+Z2, moderate = Z3, hard = Z4+Z5).
    easy_share_target: float = 0.80        # fraction of run time that should be easy
    grey_zone_share_warn: float = 0.25     # Z3 share that flags grey-zone drift

    # Easy running, judged by heart rate (spec:
    # 2027-01-01-zones-that-agree-design.md). The tolerance is the day-to-day
    # variation of heart rate at a fixed effort (Achten & Jeukendrup 2003). The
    # minimums and the reference time are this spec's own heuristics.
    easy_hr_tolerance_bpm: float = 3.0
    easy_ref_elapsed_s: float = 1800.0     # how far into a run easy pace is read
    easy_min_minutes: int = 60
    easy_min_runs: int = 8

    # Weekly progression — the "10% rule" (Johnston 2003 / Daniels).
    weekly_ramp_warn_pct: float = 10.0     # week-over-week volume increase that flags

    # Durability — Friel: decoupling is only meaningful on long steady efforts.
    long_run_min_s: float = 3600.0

    # Trend windows for the report narrative.
    trend_window_runs: int = 10            # runs per block in the recent-form compare
    rhr_baseline_days: int = 28            # wellness window for the resting-HR baseline
    rhr_elevated_bpm: float = 3.0          # bpm over baseline that flags fatigue

    # Per-run readout — the plain-language reading of each recent run.
    readout_hard_share: float = 0.15       # Z4+Z5 share that makes a session "hard"
    readout_all_hard_share: float = 0.60   # Z4+Z5 share with no easy frame left
    readout_form_delta_pct: float = 3.0    # perf-index move vs recent median to call

    # Weekly plan — the session structure of a week. Daniels' Running Formula
    # (quality days separated by easy days; T and I are the two quality types)
    # and Seiler 2010 for how much of the week is easy.
    plan_window_days: float = 28.0         # window the plan reads recent training over
    plan_quality_per_week: int = 2         # quality sessions in a normal week
    plan_quality_when_easing: int = 1      # ... when the stance is to back off
    plan_long_run_share: float = 0.30      # long run as a fraction of weekly volume

    # --- Race prediction + training plans -------------------------------
    # (spec: 2026-09-06-race-prediction-and-training-plans-design.md)

    # Mean-maximal pace curve — the durations the streams are searched at.
    # Brackets the critical-speed window (cs_min_dur_s..cs_max_dur_s) and gives
    # the Riegel fit a spread of at least 3x. A search grid, not a published set.
    mmp_durations_s: tuple[float, ...] = (
        60.0, 120.0, 300.0, 600.0, 1200.0, 1800.0, 3600.0,
    )
    # HR-reserve fraction above which a rolling effort counts as near-maximal.
    # The existing Z4/Z5 boundary in zones._HR_ZONE_PCT, reused rather than a
    # second differently-placed threshold. Heuristic; the report says so. It is
    # the fallback for efforts.maximal_hr_frac, which is the real gate.
    race_maximal_hr_frac: float = 0.90
    # The real gate falls with duration, because the fraction of VO2max a
    # maximal effort holds does: Daniels' own pct_vo2max_at_time gives ~100% at
    # six minutes and 82% at two and a half hours, and %HR reserve is
    # equivalent to %VO2 reserve (Swain & Leutholtz, Med Sci Sports Exerc
    # Held flat at 0.90 the gate defines "maximal" as "short" and discards
    # every long race-pace effort in a history.
    # 29(3):410-4, 1997). Below race_maximal_ref_s the curve is already at its
    # ceiling, so the bar there is exactly the flat 0.90 it always was; above
    # it the bar falls with the physiology. The reference and the floor are
    # this report's own guardrails.
    race_maximal_ref_s: float = 600.0  # where 0.90 is the right bar
    race_maximal_hr_frac_floor: float = 0.70  # never maximal below this

    # Per-run fitness estimate — %HRR is equivalent to %VO2 reserve, not to
    # %VO2max (Swain & Leutholtz, Med Sci Sports Exerc 29(3):410-4, 1997).
    # The equivalence is acceptable over a band: below it the HR-VO2 relation
    # curves and the estimate inflates, above it HR plateaus while VO2 does not.
    fitness_hr_frac_min: float = 0.45
    fitness_hr_frac_max: float = 0.90
    fitness_min_duration_s: float = 900.0   # below this avg HR has not settled
    fitness_max_decoupling_pct: float = 10.0  # above this avg_hr overstates cost
    # Conditions of the observation that bias the inversion and are not
    # fitness. Each is carried on every row and centred on the athlete's own
    # median in projection._design, so only departures from their typical
    # session are corrected for. Measured contributions, out of sample, in
    # 2026-09-11-prediction-reliability-design.md: duration -27% of the
    # residual sd, stress a further -4%. Everything else in the wellness export
    # was tested and did not survive validation.
    fitness_covariates: tuple[str, ...] = (
        'hr_frac',          # intensity: the estimate rises with it
        'log_duration_s',   # cardiac drift: avg HR overstates cost on long runs
        'stress_dev',       # autonomic load on the day, vs own trailing median
    )
    # Days of wellness history the stress baseline is taken over. Same window
    # as rhr_baseline_days, so both daily-wellness baselines answer about the
    # same month.
    fitness_stress_baseline_days: int = 28
    fitness_stress_min_days: int = 30  # coverage below this drops the covariate

    # Detraining — Mujika & Padilla, Sports Med 2000;30(2):79-87 and 30(3):145-54.
    # Two phases: plasma volume first, then a-vO2 difference. 2.3%/wk gives 4.6%
    # at two weeks, inside the published 4-7% for trained athletes.
    race_detrain_pct_per_week_short: float = 2.3   # first 14 days of cessation
    race_detrain_pct_per_week_long: float = 1.0    # thereafter

    # Ceiling on the rate of improvement: ~7% of VO2max over an 8-week block at
    # VDOT 45, the upper end of what interval-training meta-analyses report for
    # recreational responders (elites gain 2-3% per block). A clamp, never an
    # expectation.
    race_max_vdot_gain_per_week: float = 0.40
    # Diminishing-returns damping in the fallback tier, sized to the 6-8 week
    # plateau consistently reported for VO2max blocks. Heuristic.
    race_trend_damp_weeks: float = 8.0
    race_trend_window_days: float = 84.0   # window the fallback slope is fit over

    # Riegel T2 = T1*(D2/D1)^k — Riegel, American Scientist 69(3):285-290, 1981.
    # The marathon prior and the min/max spread across training levels are from
    # Vickers & Vertosick, BMC Sports Sci Med Rehabil 8:26, 2016: Riegel is well
    # calibrated at 10k (p=0.9) and the half (p=0.3) but significantly fast at
    # the marathon (p<0.0001), 10+ min for about half of recreational runners.
    riegel_k_prior: float = 1.06
    riegel_k_marathon_prior: float = 1.07
    riegel_k_min: float = 1.04    # elite / high-mileage
    riegel_k_max: float = 1.12    # low-mileage
    # Riegel's own error, rather than a nominal one. Vickers & Vertosick report
    # MSE 380.7 min^2 for the classic formula against 227.6 for a model that
    # also knows weekly mileage — an RMSE of 19.5 min, about 7.6% of a
    # recreational marathon of roughly 4:15. Their penalised error, which
    # double-weights predicting an athlete faster than they ran, is 1429.8 for
    # Riegel against 646.1: the errors are disproportionately optimistic ones,
    # which is precisely why this member must not carry a 2% error bar.
    riegel_sigma_frac: float = 0.076

    # Marathon pace from training indices — Tanda, J Sports Sci Med
    # 2011;10(3):522-530. Pm (s/km) = c0 + c1*exp(c2*K) + c3*P, with K the mean
    # weekly distance (km) and P the mean training pace (s/km) over the 8 weeks
    # before the race. 22 runners, 46 races, RMSE about 4 min.
    tanda_c0: float = 17.1
    tanda_c1: float = 140.0
    tanda_c2: float = -0.0053
    tanda_c3: float = 0.55
    tanda_rmse_s: float = 240.0   # published RMSE, used as that member's sigma
    # The window that regression measures volume over. Also what race
    # readiness is judged on, so both answer about the same eight weeks.
    race_volume_window_weeks: int = 8

    # Taper — Bosquet et al., Med Sci Sports Exerc 39(8):1358-65, 2007. A 2-week
    # exponential taper cutting volume 41-60% with intensity and frequency
    # unchanged was the most efficient of the strategies reviewed; 0.50 is the
    # midpoint of that band.
    race_taper_weeks: int = 2
    race_taper_volume_share: float = 0.50

    # Block structure. Daniels' Running Formula for the shape; the 3:1 loading
    # cadence and the volume ceiling are conventions, not measured optima.
    race_peak_weeks: int = 3               # race-specific phase before the taper
    race_base_min_weeks: int = 4           # below this, no separate base phase
    race_down_week_every: int = 4          # recovery-week cadence in the build
    race_down_week_share: float = 0.75     # volume retained in a down week
    race_volume_ceiling_multiple: float = 1.6  # cap vs the current 4-week mean
    race_long_run_cap_km: float = 32.0     # longest single run, any distance

    # Impulse-response fit. The grid is centred on banister_tau_fitness /
    # banister_tau_fatigue (Busso 2003) with one step either side. The three
    # minimums are this spec's own identifiability guardrails, not published
    # thresholds: the R2 bar is "better than predicting the mean", not "good".
    race_tau_grid: tuple[tuple[float, float], ...] = (
        (28.0, 5.0), (42.0, 7.0), (56.0, 11.0),
    )
    race_model_min_runs: int = 30
    race_model_min_days: float = 84.0
    race_model_min_r2: float = 0.10

    # What training paces are priced from (spec:
    # 2026-12-17-training-pace-fitness-design.md). Heuristics: below this many
    # heart-rate observations the fitted level is too loose to train by, and a
    # best effort older than this describes an earlier athlete.
    train_min_runs: int = 20
    train_recent_days: int = 90

    # Uncertainty. The horizon term is sized so a 16-week projection carries
    # roughly the spread of the observed run-to-run scatter. Heuristics.
    race_horizon_sigma_per_week: float = 0.15   # VDOT-equivalent, per week out
    # A fit that beat the mean out of sample has demonstrated it tracks this
    # athlete, so what is left is mostly the plan not being followed rather
    # than the model being wrong. Half the unvalidated tier's penalty; this
    # report's own heuristic (2026-09-11-prediction-reliability-design.md).
    race_horizon_sigma_per_week_modelled: float = 0.08
    race_spread_warn_pct: float = 5.0    # ensemble spread that tiers down
    race_interval_pct: float = 80.0      # reported interval width; presentation

    # --- Personalised prediction: endurance profile, durability, readiness ---
    # (spec: 2026-09-06-personalised-race-prediction-design.md)

    # Endurance index — Peronnet & Thibault, J Appl Physiol 67(1):453-465, 1989:
    # v(t)/v_MAS = 1 + (EI/100)*ln(t/t_MAS) beyond t_MAS, the time to exhaustion
    # at maximal aerobic speed, which that model assumes is 7 minutes. EI is
    # negative, in % of MAS lost per e-fold of duration. The prior, its SD and
    # the clamp are the 18 male marathon runners of Peronnet, Thibault, Rhodes &
    # McKenzie, Med Sci Sports Exerc 19(6):610-615, 1987: -6.40 +/- 1.50,
    # observed range -9.96 to -4.07.
    ei_t_mas_s: float = 420.0
    ei_prior: float = -6.40
    ei_prior_sd: float = 1.50
    ei_min: float = -9.96
    ei_max: float = -4.07
    ei_min_points: int = 3  # fit floor and shrinkage weight. Heuristic.
    ei_min_spread: float = 3.0  # longest/shortest effort in the fit
    ei_hr_frac_spread: float = 0.05  # HR-reserve spread needed to control for it
    ei_max_correction_pct: float = 20.0  # cap on the shape correction. Heuristic.

    # Durability — the athlete's own long-run decoupling against Friel's 5%,
    # priced as a race-pace derate. Magnitudes and the duration scale come from
    # Zanini, Folland & Blagrove, Scand J Med Sci Sports 35(5):e70076, 2025
    # (after 120 min: VO2peak -7.1%, speed at lactate threshold -6.6%, economy
    # +5.8%, individual range 0-16%) and Nuuttila et al., Eur J Appl Physiol
    # 125(3):697-705, 2024 (-5.3 +/- 6.4% in men after 90 min of easy running).
    # The derate is a *deviation* from typical, because the race-fitted models
    # already contain the typical decline. Jones, J Physiol 602(17):4113-4128,
    # 2024, is the case for treating it as an independent determinant at all.
    durability_min_runs: int = 3  # long runs needed before it is measured
    durability_t0_s: float = 3600.0  # no measurable decline before about an hour
    durability_ref_s: float = 7200.0  # the 120-minute measurement point
    durability_gain: float = 1.0  # % derate per point of excess decoupling
    durability_max_pct: float = 8.0  # cap; half the published individual range

    # Race readiness — training volume predicts race time independently of any
    # pace model. Vickers & Vertosick, BMC Sports Sci Med Rehabil 8:26, 2016:
    # adding weekly mileage to Riegel cut MSE from 380.7 to 227.6 min^2 over
    # 2,303 runners. van Poppel et al. (PMC7496388): under 40 km/wk, and a
    # longest endurance run under 25 km of a 42.2 km race (0.59 of it), each
    # associated with a slower marathon.
    ready_weekly_km_floor: float = 40.0
    ready_long_run_share: float = 0.60
    ready_min_race_s: float = 3600.0  # below an hour, volume is not the limiter
    ready_max_penalty_pct: float = 6.0  # cap per shortfall. Heuristic.

    # How far the adjustments may move a prediction, and how extrapolation is
    # priced into each member's error. Both are this spec's own choices, not
    # published values, and the report names them as heuristics.
    race_derate_cap_pct: float = 12.0
    race_extrapolation_sigma: float = 0.35  # sigma multiplier per e-fold out
    race_daniels_ei_sigma: float = 1.0  # per SD of endurance-index mismatch

    # --- Combining the ensemble --------------------------------------------
    # (spec: 2026-09-11-prediction-reliability-design.md)
    # Between-model heterogeneity is estimated rather than assumed, by
    # DerSimonian & Laird, Control Clin Trials 7(3):177-188, 1986: only the
    # spread the members' own error bars do NOT already explain is charged to
    # the interval. Taking the raw (max-min)/2 charges it twice.
    # I^2 (Higgins & Thompson, Stat Med 21(11):1539-58, 2002) replaces the raw
    # spread as the tier-down rule; 0.50 is their conventional cut for
    # substantial heterogeneity.
    race_heterogeneity_warn: float = 0.50
    # Inverse-variance weighting assumes independence, and the members are not
    # independent: the endurance-corrected member IS the Daniels member with a
    # shape correction on it. Members declare a family and are combined by
    # generalised least squares over this correlation. Both values are this
    # report's own heuristics, sized to keep the matrix positive definite for
    # every subset of members that can occur.
    race_member_rho_family: float = 0.90   # two re-pricings of one estimate
    race_member_rho_cross: float = 0.30    # different models, same athlete

    # Dashboard presentation (spec: 2026-12-14-mac-app-dashboards-design.md).
    report_recent_runs: int = 15           # runs on the dashboard's recent list
    dashboard_trace_points: int = 300      # max points per run trace, time-bucketed
    dashboard_trace_smooth_s: float = 60.0  # window of the trace's smoothed pace
    dashboard_max_changes: int = 3         # "things to change this week" shown
    dashboard_max_words: int = 25          # longest main-screen sentence, in words

    # Week schedule: the fewest days between two hard days (a quality session
    # or the long run). 2 = never on consecutive days, at least one easy or rest
    # day between. Seiler, Haugen & Kuffel, Med Sci Sports Exerc
    # 39(8):1366-73, 2007: autonomic recovery is substantially delayed after
    # sessions above the second ventilatory threshold compared with sessions
    # below the first; Daniels, Daniels' Running Formula (3rd ed., Human
    # Kinetics, 2014) schedules quality days with easy days between them.
    plan_min_hard_gap_days: int = 2

    # How far past the highest of the four weeks before it last week may be
    # before a race week is eased. The plain plan flags 10% over the four-week
    # mean, which a block ramping 10% a week trips by design. Nielsen et al.,
    # J Orthop Sports Phys Ther 44(10):739-747, 2014: novices progressing more
    # than 30% were more vulnerable to distance-related injury than those under
    # 10%. 20 is the midpoint; this app's own heuristic.
    race_ramp_ease_pct: float = 20.0
    plan_month_weeks: int = 4              # weeks shown after this one; presentation

    # Recovery. A seven-day mean is compared with the athlete's own trailing
    # rhr_baseline_days, never with a population. For HRV the normal range is
    # the baseline +/- 0.5 SD: Plews et al., Sports Med 43(9):773-781, 2013, and
    # the same band steers training in Vesterinen et al., Med Sci Sports Exerc
    # 48(7):1347-1354, 2016. Sleep is judged against seven hours: Watson et al.,
    # Sleep 38(6):843-844, 2015 (AASM / Sleep Research Society consensus).
    recovery_week_days: int = 7
    recovery_min_week_nights: int = 3      # nights needed for a seven-day mean
    recovery_min_baseline_nights: int = 14  # ... and for a baseline. Heuristic.
    recovery_hrv_sd: float = 0.5
    recovery_sleep_min_h: float = 7.0

    # --- Daily readiness and breaks ----------------------------------------
    # (spec: 2026-12-24-daily-readiness-and-breaks-design.md)
    # Returning after time off: Daniels' Running Formula, "time off" table. Up
    # to 5 days costs nothing; 6-28 days returns over as many days, easy only,
    # half at 50% of the load and half at 75%; longer breaks start at 33%.
    # Spreading a return over at most 8 weeks is this app's reading of the
    # table's open-ended last row.
    return_free_days: int = 5
    return_short_max_days: int = 28
    return_steps_short: tuple[float, ...] = (0.50, 0.75)
    return_steps_long: tuple[float, ...] = (0.33, 0.50, 0.75)
    return_max_days: int = 56
    # Running at least this much is maintenance, not time off: endurance holds
    # for weeks on a volume cut by up to two thirds if some intensity stays.
    # Spiering et al., J Strength Cond Res 35(5):1449-1458, 2021.
    return_maintained_share: float = 1.0 / 3.0
    # Rest days a gap in the runs may add at either end of a declared break
    # before it counts as a longer one. Heuristic.
    break_slack_days: int = 3
    # A single run more than 10% longer than the longest of the last 30 days
    # raised overuse-injury rate by 64%; the weekly ratio and the acute:chronic
    # ratio did not predict it. Frandsen et al., Br J Sports Med
    # 59(17):1203-1210, 2025 (5,205 runners).
    long_run_spike_pct: float = 10.0
    long_run_spike_days: int = 30
    # The most of a week to run at threshold / interval pace in one session.
    # Daniels' Running Formula.
    threshold_week_share: float = 0.10
    interval_week_share: float = 0.08
    # A night short enough to blunt a hard session: Craven et al., Sports Med
    # 52(11):2669-2690, 2022 define sleep loss as six hours or less.
    ready_short_night_h: float = 6.0
    # How old the latest night may be and still speak for today. Heuristic.
    ready_max_age_days: int = 1

    # Progress: now against 3/6/12 months ago. Citations and the measured
    # out-of-sample score of every condition are in
    # docs/superpowers/specs/2026-12-19-progress-tab-design.md.
    progress_window_weeks: int = 8              # = race_volume_window_weeks
    progress_lookbacks_months: tuple[int, ...] = (3, 6, 12)
    progress_minute_s: float = 60.0             # the steady-minute slice
    progress_skip_s: float = 600.0              # HR kinetics + warm-up (Xu & Rhodes)
    progress_steady_cv: float = 0.10            # speed CV inside a slice; heuristic
    progress_flat_grade: float = 0.02           # ~10% cost over flat (Minetti 2002)
    progress_min_speed_mps: float = 1.8         # slower is walking, for this purpose
    progress_period_days: int = 56              # fitness intercept per block
    progress_days_since_cap: float = 7.0        # detraining onset (Coyle 1984)
    progress_cv_folds: int = 8                  # GroupKFold over runs
    progress_min_gain_bpm: float = 0.02         # held-out RMSE a condition must save
    progress_band_s: float = 30.0               # pace band width, s/km
    progress_min_band_minutes: int = 10
    progress_min_band_runs: int = 3
    progress_bootstrap: int = 400               # cluster bootstrap (Field & Welsh)
    progress_interval: float = 0.90
    progress_seed: int = 20261219               # reproducible payloads
    progress_best_distances_m: tuple[float, ...] = (1000.0, 5000.0, 10000.0, 21097.5)
    progress_change_floor_pct: float = 2.0      # smaller moves read as "about the same"

    # Athlete profile.
    hr_rest_percentile: float = 5.0   # percentile of wellness resting_hr for HRrest
    hr_threshold: float | None = None  # tested threshold HR; None = use HR reserve
    sex: str = "M"                    # "M"/"F" for TRIMP coefficients
    age: int | None = None            # only used for Tanaka HRmax fallback


DEFAULTS = AnalysisConfig()
