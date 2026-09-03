import numpy as np
import pandas as pd

from running_analysis import trends


def test_fit_critical_speed_recovers_line():
    # D = 4.0*t + 100 ; efforts at 180s, 360s, 720s (all in 2-20 min window)
    efforts = [(4.0 * t + 100.0, float(t)) for t in (180, 360, 720)]
    fit = trends.fit_critical_speed(efforts)
    assert abs(fit.cs - 4.0) < 0.05
    assert abs(fit.d_prime - 100.0) < 5.0
    assert fit.confidence in {"ok", "moderate"}


def test_fit_refuses_too_few_efforts():
    fit = trends.fit_critical_speed([(1000.0, 240.0)])
    assert fit.cs is None and fit.confidence == "insufficient"


def test_fit_refuses_nondistinct_durations():
    fit = trends.fit_critical_speed([(1000.0, 240.0), (1005.0, 240.0)])
    assert fit.cs is None and fit.confidence == "insufficient"


def test_pacing_strategy_positive_split():
    # slows down in second half -> positive split
    t = np.arange(0, 100, dtype=float)
    speed = np.where(t < 50, 4.0, 3.0)
    dist = np.concatenate([[0], np.cumsum(speed[1:] * 1.0)])
    stream = pd.DataFrame({"elapsed_s": t, "distance_m": dist})
    assert trends.pacing_strategy(stream) == "positive"
