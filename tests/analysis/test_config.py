from running_analysis.config import DEFAULTS, AnalysisConfig


def test_defaults_are_grounded():
    # Minetti level cost coefficient c0 = 3.6 J/kg/m (Minetti 2002)
    assert DEFAULTS.minetti_coeffs[-1] == 3.6
    assert DEFAULTS.grade_clamp == 0.45
    # Banister TRIMP male coefficients (Morton/Banister 1990)
    assert DEFAULTS.trimp_a == 0.64
    assert DEFAULTS.trimp_b == 1.92
    # ACWR EWMA smoothing (Gabbett/Murray 2017)
    assert DEFAULTS.acwr_lambda_acute == 0.25
    assert round(DEFAULTS.acwr_lambda_chronic, 3) == 0.069
    assert DEFAULTS.decoupling_threshold_pct == 5.0


def test_config_is_frozen_and_overridable():
    import dataclasses
    cfg = dataclasses.replace(DEFAULTS, temp_opt_c=8.0)
    assert cfg.temp_opt_c == 8.0
    assert DEFAULTS.temp_opt_c == 10.0  # original unchanged
    import pytest
    with pytest.raises(dataclasses.FrozenInstanceError):
        cfg.temp_opt_c = 5.0  # type: ignore[misc]


def test_prediction_defaults_present_and_sane():
    from running_analysis.config import DEFAULTS
    assert DEFAULTS.pred_min_effort_dist_m == 1500.0
    assert 0.0 < DEFAULTS.pred_effort_hrr_floor <= 1.0
    assert DEFAULTS.pred_effort_hrr_floor_relaxed < DEFAULTS.pred_effort_hrr_floor
    assert DEFAULTS.pred_fitness_halflife_days > 0
    assert DEFAULTS.riegel_exponent == 1.06
    assert 0.0 < DEFAULTS.split_negative_frac < 0.1
    assert 0.0 < DEFAULTS.split_marathon_fade_frac < 0.1
    assert DEFAULTS.proj_max_vdot_gain_per_week > 0
    assert 0.0 < DEFAULTS.detrain_floor_frac < 1.0
    assert 0.0 < DEFAULTS.detrain_submax_hr_rise_frac < 1.0
