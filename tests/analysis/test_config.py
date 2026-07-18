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
