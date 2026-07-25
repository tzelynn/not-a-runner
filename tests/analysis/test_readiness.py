import numpy as np
import pandas as pd
import pytest

from running_analysis import readiness
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS
from running_analysis.factors import FactorResult

_TODAY = "2026-07-25"


def _wellness(overrides=None, days=60):
    """A flat baseline of average days, with `overrides` applied to the last day."""
    dates = pd.date_range(end=pd.Timestamp(_TODAY), periods=days, freq="D")
    frame = pd.DataFrame({
        "date": dates,
        "hrv_avg_ms": 60.0,
        "sleep_score": 75.0,
        "resting_hr": 50.0,
        "body_battery_high": 80.0,
        "avg_stress": 30.0,
        "hrv_status": "balanced",
    })
    # jitter so the baseline has a non-zero standard deviation
    rng = np.random.default_rng(0)
    for col in ("hrv_avg_ms", "sleep_score", "resting_hr", "body_battery_high", "avg_stress"):
        frame[col] = frame[col] + rng.normal(0, 3.0, len(frame))
    if overrides:
        for col, value in overrides.items():
            frame.loc[frame.index[-1], col] = value
    return frame


def _daily_load(value=50.0, days=60):
    idx = pd.date_range(end=pd.Timestamp(_TODAY), periods=days, freq="D")
    return pd.Series(value, index=idx, dtype=float)


def _profile():
    return AthleteProfile(hr_max=190.0, hr_rest=50.0, vdot=None,
                          hr_zones={}, pace_zones={})


def _score(overrides=None, **kwargs):
    return readiness.readiness_score(
        _wellness(overrides), _daily_load(), _TODAY, profile=_profile(), **kwargs)


def test_score_is_between_zero_and_one_with_a_band():
    result = _score()
    assert 0.0 <= result.score <= 1.0
    assert result.band in readiness.BANDS
    assert result.weights_mode == "default"


def test_better_sleep_raises_the_score():
    poor = _score({"sleep_score": 40.0}).score
    good = _score({"sleep_score": 95.0}).score
    assert good > poor


def test_higher_hrv_raises_the_score():
    assert _score({"hrv_avg_ms": 90.0}).score > _score({"hrv_avg_ms": 35.0}).score


def test_elevated_resting_hr_lowers_the_score():
    # resting HR is sign-flipped: higher is worse
    assert _score({"resting_hr": 62.0}).score < _score({"resting_hr": 44.0}).score


def test_higher_stress_lowers_the_score():
    assert _score({"avg_stress": 80.0}).score < _score({"avg_stress": 12.0}).score


def test_acwr_component_peaks_inside_the_sweet_spot():
    def acwr_score(series):
        result = readiness.readiness_score(_wellness(), series, _TODAY, profile=_profile())
        return next(c.score for c in result.components if c.name == "acwr")

    steady = _daily_load(50.0)
    spiking = pd.concat([_daily_load(20.0, 50), _daily_load(300.0, 10)])
    spiking.index = pd.date_range(end=pd.Timestamp(_TODAY), periods=60, freq="D")
    assert acwr_score(steady) > acwr_score(spiking)


def test_days_since_hard_ramps_up_to_full_recovery():
    hard_today = pd.DataFrame({
        "start_time_local": [pd.Timestamp(_TODAY)], "distance_m": [10000.0],
        "avg_hr": [180.0],
    })
    long_ago = pd.DataFrame({
        "start_time_local": [pd.Timestamp(_TODAY) - pd.Timedelta(days=10)],
        "distance_m": [10000.0], "avg_hr": [180.0],
    })

    def gap_score(activities):
        result = readiness.readiness_score(
            _wellness(), _daily_load(), _TODAY, activities=activities,
            profile=_profile())
        return next(c.score for c in result.components if c.name == "days_since_hard")

    assert gap_score(hard_today) < gap_score(long_ago)
    assert gap_score(long_ago) == pytest.approx(1.0)


def test_missing_components_renormalize_the_remaining_weights():
    partial = _wellness().drop(columns=["hrv_avg_ms", "hrv_status", "body_battery_high"])
    result = readiness.readiness_score(partial, _daily_load(), _TODAY, profile=_profile())
    present = [c for c in result.components if c.value is not None]
    assert sum(c.weight for c in present) == pytest.approx(1.0)
    assert 0.0 <= result.score <= 1.0


def test_no_data_yields_unknown():
    result = readiness.readiness_score(
        pd.DataFrame(columns=["date"]), pd.Series(dtype=float), _TODAY)
    assert result.score is None
    assert result.band == "unknown"
    assert result.notes


def test_hrv_status_is_used_when_the_numeric_field_is_blank():
    frame = _wellness()
    frame["hrv_avg_ms"] = np.nan
    frame.loc[frame.index[-1], "hrv_status"] = "low"
    low = readiness.readiness_score(frame, _daily_load(), _TODAY, profile=_profile())
    hrv = next(c for c in low.components if c.name == "hrv")
    assert hrv.score == pytest.approx(DEFAULTS.ready_hrv_status_scores["low"])


def test_bands_follow_the_configured_thresholds():
    assert readiness.band_for(0.9) == "green"
    assert readiness.band_for(0.5) == "amber"
    assert readiness.band_for(0.1) == "red"
    assert readiness.band_for(None) == "unknown"


def test_attribution_personalizes_only_the_wellness_weights():
    attribution = FactorResult(
        importances=pd.DataFrame({
            "feature": ["sleep_score", "resting_hr", "hrv_avg_ms",
                        "body_battery_high", "avg_stress"],
            "coef": [0.5, -0.2, 0.1, 0.0, 0.0],
            "perm_importance": [0.9, 0.05, 0.05, 0.0, 0.0],
        }),
        cv_r2_mean=0.2, cv_r2_std=0.05, dropped_collinear=[], caveat="test")
    result = _score(attribution=attribution)
    assert result.weights_mode == "personalized"
    weights = {c.name: c.weight for c in result.components}
    # sleep dominated the attribution, so it must outrank its default share
    assert weights["sleep"] > DEFAULTS.ready_weights["sleep"]
    # training-state weights are never personalized
    default_state = DEFAULTS.ready_weights["acwr"] + DEFAULTS.ready_weights["days_since_hard"]
    assert weights["acwr"] + weights["days_since_hard"] == pytest.approx(default_state)


def test_blend_of_zero_reproduces_the_default_weights():
    from dataclasses import replace
    attribution = FactorResult(
        importances=pd.DataFrame({"feature": ["sleep_score"], "coef": [1.0],
                                  "perm_importance": [1.0]}),
        cv_r2_mean=0.2, cv_r2_std=0.05, dropped_collinear=[], caveat="test")
    cfg = replace(DEFAULTS, ready_personalize_blend=0.0)
    result = readiness.readiness_score(
        _wellness(), _daily_load(), _TODAY, profile=_profile(),
        attribution=attribution, cfg=cfg)
    weights = {c.name: c.weight for c in result.components}
    assert weights["sleep"] == pytest.approx(DEFAULTS.ready_weights["sleep"])


def test_attribution_with_no_useful_importance_falls_back_to_defaults():
    attribution = FactorResult(
        importances=pd.DataFrame({"feature": ["something_else"], "coef": [0.0],
                                  "perm_importance": [0.0]}),
        cv_r2_mean=0.0, cv_r2_std=0.0, dropped_collinear=[], caveat="test")
    assert _score(attribution=attribution).weights_mode == "default"
