"""Grounded, overridable default constants for the analysis layer.

Every value is a published default with a citation in
docs/superpowers/specs/2026-07-12-running-analysis-foundation-design.md, or, for
the race_* / fitness_* / riegel_* / tanda_* / mmp_* block, in
docs/superpowers/specs/2026-09-06-race-prediction-and-training-plans-design.md.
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

    # Easy-pace discipline — Daniels E zone, with a tolerance for GPS/HR noise.
    easy_pace_tolerance_pct: float = 3.0   # % faster than the E fast bound still "easy"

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
    # second differently-placed threshold. Heuristic; the report says so.
    race_maximal_hr_frac: float = 0.90

    # Per-run fitness estimate — %HRR is equivalent to %VO2 reserve, not to
    # %VO2max (Swain & Leutholtz, Med Sci Sports Exerc 29(3):410-4, 1997).
    # The equivalence is acceptable over a band: below it the HR-VO2 relation
    # curves and the estimate inflates, above it HR plateaus while VO2 does not.
    fitness_hr_frac_min: float = 0.45
    fitness_hr_frac_max: float = 0.90
    fitness_min_duration_s: float = 900.0   # below this avg HR has not settled
    fitness_max_decoupling_pct: float = 10.0  # above this avg_hr overstates cost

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

    # Marathon pace from training indices — Tanda, J Sports Sci Med
    # 2011;10(3):522-530. Pm (s/km) = c0 + c1*exp(c2*K) + c3*P, with K the mean
    # weekly distance (km) and P the mean training pace (s/km) over the 8 weeks
    # before the race. 22 runners, 46 races, RMSE about 4 min.
    tanda_c0: float = 17.1
    tanda_c1: float = 140.0
    tanda_c2: float = -0.0053
    tanda_c3: float = 0.55
    tanda_rmse_s: float = 240.0   # published RMSE, used as that member's sigma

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
    race_return_volume_share: float = 0.60     # first week back after a layoff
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

    # Uncertainty. The horizon term is sized so a 16-week projection carries
    # roughly the spread of the observed run-to-run scatter. Heuristics.
    race_horizon_sigma_per_week: float = 0.15   # VDOT-equivalent, per week out
    race_spread_warn_pct: float = 5.0    # ensemble spread that tiers down
    race_interval_pct: float = 80.0      # reported interval width; presentation

    # Report presentation.
    report_recent_runs: int = 15           # rows in the recent-runs table
    report_table_rows: int = 20            # rows per markdown companion table

    # Athlete profile.
    hr_rest_percentile: float = 5.0   # percentile of wellness resting_hr for HRrest
    sex: str = "M"                    # "M"/"F" for TRIMP coefficients
    age: int | None = None            # only used for Tanaka HRmax fallback


DEFAULTS = AnalysisConfig()
