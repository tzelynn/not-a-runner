import numpy as np
import pandas as pd
import pytest

from running_analysis import race_fitness
from running_analysis.athlete import AthleteProfile

_TODAY = "2026-07-18"


def _profile(hr_max=190.0, hr_rest=50.0):
    return AthleteProfile(hr_max=hr_max, hr_rest=hr_rest, vdot=None, hr_zones={}, pace_zones={})


def _activities(rows):
    return pd.DataFrame(rows)


def test_effort_filter_excludes_easy_and_short_and_stale():
    prof = _profile()
    acts = _activities([
        # hard 5k, recent -> qualifies (frac = (175-50)/140 = 0.89)
        {"distance_m": 5000.0, "duration_s": 1300.0, "avg_hr": 175.0,
         "start_time_local": pd.Timestamp("2026-07-10")},
        # easy jog, recent -> excluded (frac 0.5)
        {"distance_m": 5000.0, "duration_s": 1800.0, "avg_hr": 120.0,
         "start_time_local": pd.Timestamp("2026-07-11")},
        # hard but too short -> excluded
        {"distance_m": 800.0, "duration_s": 200.0, "avg_hr": 180.0,
         "start_time_local": pd.Timestamp("2026-07-12")},
        # hard but stale (> 180 days) -> excluded
        {"distance_m": 5000.0, "duration_s": 1300.0, "avg_hr": 178.0,
         "start_time_local": pd.Timestamp("2025-01-01")},
    ])
    eff = race_fitness.effort_vdots(acts, prof, _TODAY)
    assert len(eff) == 1
    assert eff.iloc[0]["distance_m"] == 5000.0


def test_current_vdot_weights_recent_efforts_more():
    prof = _profile()
    # two qualifying hard efforts: old slow (low vdot), recent fast (high vdot)
    acts = _activities([
        {"distance_m": 5000.0, "duration_s": 1500.0, "avg_hr": 180.0,
         "start_time_local": pd.Timestamp("2026-05-01")},
        {"distance_m": 5000.0, "duration_s": 1200.0, "avg_hr": 180.0,
         "start_time_local": pd.Timestamp("2026-07-15")},
    ])
    eff = race_fitness.effort_vdots(acts, prof, _TODAY)
    fit = race_fitness.current_vdot(eff, _TODAY, prof)
    slow_vdot = eff.sort_values("start_time_local").iloc[0]["vdot"]
    fast_vdot = eff.sort_values("start_time_local").iloc[1]["vdot"]
    # EWMA sits between the two but nearer the recent (faster) one
    assert slow_vdot < fit.vdot <= fast_vdot
    assert fit.vdot > (slow_vdot + fast_vdot) / 2.0


def test_confidence_ladder_and_insufficient():
    prof = _profile()
    empty = race_fitness.effort_vdots(_activities([]), prof, _TODAY) \
        if False else race_fitness.effort_vdots(
            pd.DataFrame(columns=["distance_m", "duration_s", "avg_hr", "start_time_local"]),
            prof, _TODAY)
    fit = race_fitness.current_vdot(empty, _TODAY, prof)
    assert fit.vdot is None and fit.confidence == "insufficient"


def test_estimate_fitness_relaxes_floor_when_empty():
    prof = _profile()
    # only a moderate-intensity effort (frac 0.78): excluded at 0.85, kept at 0.75
    acts = _activities([
        {"distance_m": 6000.0, "duration_s": 1800.0, "avg_hr": 159.0,
         "start_time_local": pd.Timestamp("2026-07-10")},
    ])
    fit, eff = race_fitness.estimate_fitness(acts, prof, _TODAY)
    assert fit.vdot is not None
    assert fit.confidence == "low"  # widened floor caps confidence
    assert len(eff) == 1


def test_best_recent_effort_returns_highest_vdot_pair():
    prof = _profile()
    acts = _activities([
        {"distance_m": 5000.0, "duration_s": 1500.0, "avg_hr": 180.0,
         "start_time_local": pd.Timestamp("2026-07-01")},
        {"distance_m": 5000.0, "duration_s": 1200.0, "avg_hr": 180.0,
         "start_time_local": pd.Timestamp("2026-07-10")},
    ])
    eff = race_fitness.effort_vdots(acts, prof, _TODAY)
    ref = race_fitness.best_recent_effort(eff)
    assert ref == (5000.0, 1200.0)  # faster effort has higher vdot


def test_hr_missing_profile_falls_back_to_distance_recency_only():
    prof = _profile(hr_max=None, hr_rest=None)
    acts = _activities([
        {"distance_m": 5000.0, "duration_s": 1300.0, "avg_hr": 120.0,
         "start_time_local": pd.Timestamp("2026-07-10")},
    ])
    eff = race_fitness.effort_vdots(acts, prof, _TODAY)
    assert len(eff) == 1  # no intensity filter applied
    fit = race_fitness.current_vdot(eff, _TODAY, prof)
    assert fit.confidence == "low"  # HR unavailable caps confidence
