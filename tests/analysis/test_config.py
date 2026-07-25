import pytest
from dataclasses import replace
from types import MappingProxyType

from running_analysis.config import DEFAULTS, SESSION_CATEGORIES, STANDARD_DISTANCES, AnalysisConfig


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


def test_standard_distances_available_from_config():
    assert STANDARD_DISTANCES == (5000.0, 10000.0, 21097.5, 42195.0)


def test_readiness_weights_sum_to_one():
    assert sum(DEFAULTS.ready_weights.values()) == pytest.approx(1.0)


def test_every_emphasis_profile_sums_to_one_over_session_categories():
    for name, profile in DEFAULTS.plan_emphasis_profiles.items():
        assert set(profile) == set(SESSION_CATEGORIES), name
        assert sum(profile.values()) == pytest.approx(1.0), name


def test_mapping_valued_config_field_is_overridable():
    custom = replace(DEFAULTS, ready_weights=MappingProxyType({"sleep": 1.0}))
    assert dict(custom.ready_weights) == {"sleep": 1.0}
    assert sum(DEFAULTS.ready_weights.values()) == pytest.approx(1.0)  # original untouched


def test_volume_ramp_is_conservative():
    # the 10% rule, applied at its conservative end
    assert 0.0 < DEFAULTS.plan_max_volume_ramp_pct <= 0.10
    assert DEFAULTS.plan_easy_volume_frac >= 0.75  # Seiler polarized distribution


def test_marathon_long_run_default_is_the_pfitzinger_standard():
    # C1: the standard marathon-plan longest run is well under the full
    # 42.195 km race distance (Pfitzinger & Douglas 2009).
    assert 0.0 < DEFAULTS.plan_marathon_long_run_m < 42195.0
    assert DEFAULTS.plan_marathon_long_run_m == 32000.0


def test_ready_staleness_days_is_a_positive_small_window():
    # I12: a "today" reading should not tolerate a multi-week-old data gap
    # silently; a few days is the sane order of magnitude.
    assert 0.0 < DEFAULTS.ready_staleness_days <= 7.0
