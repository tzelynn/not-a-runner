from running_analysis.config import DEFAULTS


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


def test_race_constants_are_grounded():
    # Swain & Leutholtz 1997: the %HRR ~ %VO2R equivalence holds over a band,
    # not everywhere; below it the HR-VO2 relation curves and the estimate
    # inflates, above it HR plateaus while VO2 does not.
    assert DEFAULTS.fitness_hr_frac_min == 0.45
    assert DEFAULTS.fitness_hr_frac_max == 0.90
    assert DEFAULTS.fitness_min_duration_s == 900.0
    assert DEFAULTS.fitness_max_decoupling_pct == 10.0
    # Mujika & Padilla 2000: 2 weeks off costs 4-7% of VO2max in trained
    # athletes; the short-phase rate must land inside that band.
    two_week_loss = 2.0 * DEFAULTS.race_detrain_pct_per_week_short
    assert 4.0 <= two_week_loss <= 7.0
    # ... and the second phase is slower than the first (plasma volume goes
    # first, a-vO2 difference after).
    assert (
        DEFAULTS.race_detrain_pct_per_week_long
        < DEFAULTS.race_detrain_pct_per_week_short
    )
    # Riegel 1981 population exponent; Vickers & Vertosick 2016 for marathon.
    assert DEFAULTS.riegel_k_prior == 1.06
    assert DEFAULTS.riegel_k_marathon_prior == 1.07
    # Tanda 2011: Pm (s/km) = 17.1 + 140*exp(-0.0053*K) + 0.55*P
    assert DEFAULTS.tanda_c0 == 17.1
    assert DEFAULTS.tanda_c1 == 140.0
    assert DEFAULTS.tanda_c2 == -0.0053
    assert DEFAULTS.tanda_c3 == 0.55
    assert DEFAULTS.tanda_rmse_s == 240.0  # published RMSE ~4 min
    # Bosquet 2007: a 2-week taper reducing volume 41-60%, intensity held.
    assert DEFAULTS.race_taper_weeks == 2
    assert 0.40 <= DEFAULTS.race_taper_volume_share <= 0.59


def test_race_constants_are_internally_consistent():
    # The fitted Riegel exponent is clamped to the published spread across
    # training levels, and both priors sit inside it.
    assert (
        DEFAULTS.riegel_k_min
        < DEFAULTS.riegel_k_prior
        < DEFAULTS.riegel_k_marathon_prior
        < DEFAULTS.riegel_k_max
    )
    assert DEFAULTS.fitness_hr_frac_min < DEFAULTS.fitness_hr_frac_max
    assert 0.0 < DEFAULTS.race_taper_volume_share < 1.0
    assert 0.0 < DEFAULTS.race_down_week_share < 1.0
    for steps in (DEFAULTS.return_steps_short, DEFAULTS.return_steps_long):
        assert list(steps) == sorted(steps) and steps[0] > 0.0 and steps[-1] < 1.0
    assert DEFAULTS.race_volume_ceiling_multiple > 1.0
    # The tau grid must bracket the existing Banister defaults, or the search
    # cannot reproduce the behaviour the rest of the report already shows.
    pair = (DEFAULTS.banister_tau_fitness, DEFAULTS.banister_tau_fatigue)
    assert pair in DEFAULTS.race_tau_grid
    assert min(t for t, _ in DEFAULTS.race_tau_grid) < DEFAULTS.banister_tau_fitness
    assert max(t for t, _ in DEFAULTS.race_tau_grid) > DEFAULTS.banister_tau_fitness
    # The mean-maximal search must cover the critical-speed window, or the CS
    # fit gets no usable efforts out of it.
    durations = DEFAULTS.mmp_durations_s
    assert min(durations) <= DEFAULTS.cs_min_dur_s
    assert max(durations) >= DEFAULTS.cs_max_dur_s
    assert list(durations) == sorted(durations)
    # A near-maximal effort is at least Z4: reuse the zone boundary rather
    # than inventing a second, differently-placed threshold.
    assert DEFAULTS.race_maximal_hr_frac == 0.90
    # The out-of-sample bar is "better than predicting the mean", not "good".
    assert 0.0 < DEFAULTS.race_model_min_r2 < 0.5
    assert DEFAULTS.race_model_min_runs >= 30
    assert DEFAULTS.race_model_min_days >= 84.0


def test_race_constants_are_overridable():
    import dataclasses

    cfg = dataclasses.replace(DEFAULTS, race_taper_weeks=3, riegel_k_prior=1.08)
    assert cfg.race_taper_weeks == 3
    assert cfg.riegel_k_prior == 1.08
    assert DEFAULTS.race_taper_weeks == 2  # original unchanged
    assert DEFAULTS.riegel_k_prior == 1.06
