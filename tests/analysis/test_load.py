import numpy as np
import pandas as pd
import pytest

from running_analysis import load


def test_trimp_matches_hand_calc():
    # 30 min at constant HR giving HR-reserve 0.7, male: 30 * 0.7 * 0.64*e^(1.92*0.7)
    hr = 0.7 * (190 - 50) + 50  # = 148
    stream = pd.DataFrame({"elapsed_s": np.arange(0, 1801, 60), "hr": [hr] * 31})
    expected = 30 * 0.7 * 0.64 * np.exp(1.92 * 0.7)
    assert load.trimp_from_stream(stream, hr_max=190, hr_rest=50) == pytest.approx(
        expected, rel=0.02
    )


def test_daily_load_series_fills_gaps():
    s = load.daily_load_series({"2026-01-01": 50.0, "2026-01-03": 80.0})
    assert list(s.index.strftime("%Y-%m-%d")) == ["2026-01-01", "2026-01-02", "2026-01-03"]
    assert s.loc["2026-01-02"] == 0.0


def test_acwr_and_ff_are_labeled():
    s = load.daily_load_series({f"2026-01-{d:02d}": 50.0 for d in range(1, 31)})
    acwr = load.acwr_series(s)
    ff = load.fitness_fatigue(s)
    assert {"acute", "chronic", "acwr"} <= set(acwr.columns)
    assert {"fitness", "fatigue", "performance"} <= set(ff.columns)
    assert acwr.attrs["confidence"] == "exploratory"
    assert ff.attrs["confidence"] == "descriptive"
