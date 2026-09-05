"""Grounded, overridable default constants for the analysis layer.

Every value is a published default with a citation in
docs/superpowers/specs/2026-07-12-running-analysis-foundation-design.md.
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

    # Report presentation.
    report_recent_runs: int = 15           # rows in the recent-runs table
    report_table_rows: int = 20            # rows per markdown companion table

    # Athlete profile.
    hr_rest_percentile: float = 5.0   # percentile of wellness resting_hr for HRrest
    sex: str = "M"                    # "M"/"F" for TRIMP coefficients
    age: int | None = None            # only used for Tanaka HRmax fallback


DEFAULTS = AnalysisConfig()
