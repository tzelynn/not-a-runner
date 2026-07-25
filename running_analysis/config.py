"""Grounded, overridable default constants for the analysis layer.

Every value is a published default with a citation in
docs/superpowers/specs/2026-07-12-running-analysis-foundation-design.md.
Override with dataclasses.replace(DEFAULTS, field=value).
"""
from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Mapping


# Standard race distances (metres). Lives here rather than in cli.py so
# checkpoints.py can use it without importing cli (which imports checkpoints).
STANDARD_DISTANCES: tuple[float, ...] = (5000.0, 10000.0, 21097.5, 42195.0)

# The session categories an emphasis profile distributes weight over.
SESSION_CATEGORIES: tuple[str, ...] = (
    "easy", "long", "threshold", "intervals", "reps", "marathon_pace",
)


def _profile(easy, long, threshold, intervals, reps, marathon_pace):
    """An emphasis profile over SESSION_CATEGORIES; each must sum to 1.0."""
    return MappingProxyType({
        "easy": easy, "long": long, "threshold": threshold,
        "intervals": intervals, "reps": reps, "marathon_pace": marathon_pace,
    })


# Emphasis per goal kind. Encodes Daniels' phase emphases and Seiler's
# easy-dominant distribution; speed_target splits by target distance.
_EMPHASIS_PROFILES = MappingProxyType({
    "lower_hr":           _profile(0.50, 0.20, 0.22, 0.05, 0.00, 0.03),
    "higher_vo2max":      _profile(0.30, 0.15, 0.18, 0.32, 0.05, 0.00),
    "endurance_target":   _profile(0.48, 0.35, 0.14, 0.03, 0.00, 0.00),
    "speed_target_short": _profile(0.34, 0.12, 0.22, 0.22, 0.10, 0.00),
    "speed_target_mid":   _profile(0.36, 0.18, 0.26, 0.14, 0.02, 0.04),
    "speed_target_long":  _profile(0.38, 0.24, 0.20, 0.05, 0.00, 0.13),
})

_READY_WEIGHTS = MappingProxyType({
    # wellness components (personalizable from factor attribution)
    "hrv": 0.25, "sleep": 0.20, "resting_hr": 0.20,
    "body_battery": 0.10, "stress": 0.05,
    # training-state components (never personalized)
    "acwr": 0.15, "days_since_hard": 0.05,
})

_HRV_STATUS_SCORES = MappingProxyType(
    {"balanced": 1.0, "unbalanced": 0.35, "low": 0.20})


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

    # --- Race prediction: current fitness (EWMA of qualifying-effort VDOTs) ---
    pred_min_effort_dist_m: float = 1500.0
    pred_effort_hrr_floor: float = 0.85         # only >= threshold-effort runs define VDOT
    pred_effort_hrr_floor_relaxed: float = 0.75  # one-step widen if no qualifying efforts
    pred_recency_window_days: float = 180.0
    pred_fitness_halflife_days: float = 18.0
    pred_min_effort_efforts: int = 3            # >= this -> 'moderate' confidence
    pred_min_trend_efforts: int = 4             # >= this -> compute a trend slope

    # --- Race models ---
    riegel_exponent: float = 1.06               # Riegel 1981 endurance exponent

    # --- Optimized splits ---
    split_negative_frac: float = 0.01           # last third ~1% faster (<= HM)
    split_marathon_fade_frac: float = 0.02      # marathon final quarter ~2% slower

    # --- Future-date projection ---
    proj_max_vdot_gain_per_week: float = 0.5    # physiological upside cap
    proj_vdot_uncertainty_base: float = 0.5
    proj_vdot_uncertainty_per_week: float = 0.15

    # --- Detraining (Mujika & Padilla 2000; Coyle 1984) ---
    detrain_tau_days: float = 20.0
    detrain_floor_frac: float = 0.70            # VDOT asymptote as frac of current
    detrain_submax_hr_rise_frac: float = 0.10   # max fractional submax-HR rise at full detrain

    # --- Training plan: goals ---
    goal_vo2max_default_gain: float = 2.0    # VDOT points when unspecified
    goal_vo2_rest: float = 3.5               # ml/kg/min, VO2R reference (Swain 1997)
    goal_vdot_search_lo: float = 20.0
    goal_vdot_search_hi: float = 85.0
    # Standard marathon-plan longest training run (Pfitzinger & Douglas 2009):
    # a marathon plan peaks the long run around 32 km, not the full 42.195 km.
    # Used to derive a speed_target's required peak weekly volume regardless
    # of race distance, so a goal's distance always constrains volume.
    plan_marathon_long_run_m: float = 32000.0
    plan_session_categories: tuple[str, ...] = SESSION_CATEGORIES
    plan_emphasis_profiles: Mapping[str, Mapping[str, float]] = _EMPHASIS_PROFILES
    plan_primary_goal_weight: float = 0.6
    plan_goal_conflict_threshold: float = 0.25  # total-variation distance

    # --- Periodization (Daniels 2014; Pfitzinger 2009; Seiler 2010) ---
    plan_volume_lookback_weeks: int = 4
    plan_max_volume_ramp_pct: float = 0.08   # conservative end of the 10% rule
    plan_down_week_every: int = 4
    plan_down_week_frac: float = 0.75
    plan_taper_weeks: int = 2
    plan_taper_fracs: tuple[float, ...] = (0.75, 0.55)
    plan_phase_min_weeks: int = 2
    plan_phase_split: tuple[float, float, float] = (0.40, 0.35, 0.25)
    plan_min_weeks: int = 4
    plan_default_weeks: int = 12
    plan_peak_volume_cap_mult: float = 1.6   # peak <= this x current weekly volume
    plan_min_weekly_m: float = 10000.0       # floor to ramp from off a zero base
    plan_max_quality_per_week: int = 3       # Daniels: 2-3 quality sessions/wk
    plan_quality_hard_gap_days: int = 2      # >=48 h between hard sessions
    plan_long_run_max_frac: float = 0.30     # long run <= 30% of weekly volume
    plan_easy_volume_frac: float = 0.80      # Seiler 80/20
    plan_volume_tolerance_frac: float = 0.05
    plan_detail_horizon_days: int = 14
    plan_feasibility_comfortable_frac: float = 0.75
    plan_feasibility_ambitious_frac: float = 1.25
    # E: a slope this close to zero (VDOT points/week) is flat for any
    # practical horizon -- treated the same as slope <= 0 -- rather than
    # feeding `timedelta` a years-long horizon that overflows it.
    plan_flat_slope_epsilon: float = 1e-6
    # D: how far the plan's own REALIZED peak volume (week_builder, bound by
    # the declared time budget) may diverge from feasibility's fitness-only
    # "safe ceiling" before the report must say the time budget -- not
    # fitness -- is what is actually limiting this goal.
    plan_time_budget_gap_frac: float = 0.15

    # --- Checkpoints ---
    plan_checkpoint_every_weeks: int = 3
    plan_checkpoint_distances_m: tuple[float, ...] = (3000.0,) + STANDARD_DISTANCES
    plan_min_checkpoint_m: float = 3000.0

    # --- Scheduling ---
    plan_blackout_detrain_days: int = 7
    plan_default_session_min: float = 60.0
    plan_min_session_min: float = 20.0
    # NEW-9: the post-blackout VDOT re-anchor (week_builder.vdot_for_week)
    # decays back toward the pre-blackout VDOT as training resumes, rather
    # than staying permanently detrained -- Mujika & Padilla (the same
    # source cited for the detraining curve itself) describe recovery on a
    # comparable timescale to the loss. `plan_reanchor_recovery_tau_weeks` is
    # the exponential time constant (in weeks of resumed training since the
    # blackout ended); `plan_reanchor_recovered_epsilon` is the VDOT gap
    # below which recovery is treated as complete (no re-anchor note).
    plan_reanchor_recovery_tau_weeks: float = 4.0
    plan_reanchor_recovered_epsilon: float = 0.05

    # --- Session structures ---
    plan_warmup_frac: float = 0.20           # of session distance, each end
    plan_min_work_m: float = 800.0
    plan_threshold_rep_min: float = 8.0
    plan_threshold_recovery_s: float = 60.0
    plan_interval_rep_min: float = 4.0       # Billat / Daniels I: 3-5 min
    plan_interval_recovery_ratio: float = 1.0
    plan_rep_seconds: float = 60.0
    plan_rep_recovery_ratio: float = 2.0
    plan_long_mp_frac: float = 0.25          # tail of long run at M pace
    plan_fallback_easy_pace_s_per_km: float = 360.0  # only when VDOT is unknown
    # M: the day after a hard day is only a genuine recovery jog below this
    # distance (Daniels: recovery runs are short shakeouts); a bigger
    # day-after-hard fill is a normal easy day, not "recovery".
    plan_recovery_max_m: float = 10000.0

    # --- Daily options ---
    plan_easier_volume_frac: float = 0.80
    plan_harder_volume_frac: float = 1.12

    # --- Readiness composite ---
    ready_baseline_days: float = 42.0
    ready_z_clip: float = 2.0
    ready_green_threshold: float = 0.65
    ready_red_threshold: float = 0.40
    ready_personalize_blend: float = 0.5     # 0 = defaults only, 1 = attribution only
    ready_hard_hrr_floor: float = 0.80       # HRR fraction defining a 'hard' run
    ready_days_since_hard_full: float = 3.0
    ready_acwr_decay_width: float = 0.5
    # Wellness older than this is stale for a "today" reading (I12): a
    # multi-day-old bad night should not silently drive today's band.
    ready_staleness_days: float = 3.0
    ready_weights: Mapping[str, float] = _READY_WEIGHTS
    ready_hrv_status_scores: Mapping[str, float] = _HRV_STATUS_SCORES

    # Athlete profile.
    hr_rest_percentile: float = 5.0   # percentile of wellness resting_hr for HRrest
    sex: str = "M"                    # "M"/"F" for TRIMP coefficients
    age: int | None = None            # only used for Tanaka HRmax fallback


DEFAULTS = AnalysisConfig()
