import dataclasses

import numpy as np
import pandas as pd
import pytest

from running_analysis import load
from running_analysis.config import DEFAULTS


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


def test_trimp_varying_hr_integrates_per_minute():
    # HR-reserve fractions at t=0,60,120 rise linearly so that the midpoint
    # of each 1-minute interval is 0.5 then 0.7 -- distinguishing the
    # midpoint scheme from left- or right-Riemann sums.
    hr_max, hr_rest = 190.0, 50.0
    fracs = np.array([0.4, 0.6, 0.8])
    hr = fracs * (hr_max - hr_rest) + hr_rest
    stream = pd.DataFrame({"elapsed_s": [0, 60, 120], "hr": hr})

    dt_min = np.array([1.0, 1.0])
    x_mid = (fracs[:-1] + fracs[1:]) / 2.0
    assert x_mid == pytest.approx([0.5, 0.7])
    expected = float(np.sum(dt_min * x_mid * 0.64 * np.exp(1.92 * x_mid)))

    result = load.trimp_from_stream(stream, hr_max=hr_max, hr_rest=hr_rest)
    assert result == pytest.approx(expected, rel=1e-6)

    # Sanity: midpoint differs from both left- and right-Riemann sums.
    left = float(np.sum(dt_min * fracs[:-1] * 0.64 * np.exp(1.92 * fracs[:-1])))
    right = float(np.sum(dt_min * fracs[1:] * 0.64 * np.exp(1.92 * fracs[1:])))
    assert result != pytest.approx(left, rel=1e-6)
    assert result != pytest.approx(right, rel=1e-6)


def test_trimp_none_paths():
    # Missing "hr" column.
    stream_no_hr = pd.DataFrame({"elapsed_s": [0, 60]})
    assert load.trimp_from_stream(stream_no_hr, hr_max=190, hr_rest=50) is None

    # Fewer than 2 rows.
    stream_short = pd.DataFrame({"elapsed_s": [0], "hr": [150]})
    assert load.trimp_from_stream(stream_short, hr_max=190, hr_rest=50) is None

    # Zero (or negative) HR reserve.
    stream_ok = pd.DataFrame({"elapsed_s": [0, 60], "hr": [150, 150]})
    assert load.trimp_from_stream(stream_ok, hr_max=150, hr_rest=150) is None


def test_trimp_female_coefficients():
    cfg = dataclasses.replace(DEFAULTS, sex="F")
    hr = 0.7 * (190 - 50) + 50  # = 148
    stream = pd.DataFrame({"elapsed_s": np.arange(0, 1801, 60), "hr": [hr] * 31})

    expected_female = 30 * 0.7 * 0.86 * np.exp(1.67 * 0.7)
    result = load.trimp_from_stream(stream, hr_max=190, hr_rest=50, cfg=cfg)
    assert result == pytest.approx(expected_female, rel=1e-6)

    expected_male = 30 * 0.7 * 0.64 * np.exp(1.92 * 0.7)
    assert result != pytest.approx(expected_male, rel=1e-6)


def test_acwr_zero_chronic_yields_nan():
    s = load.daily_load_series(
        {"2026-01-01": 0.0, "2026-01-02": 0.0, "2026-01-03": 50.0}
    )
    with np.errstate(all="raise"):
        acwr = load.acwr_series(s)
    assert np.isnan(acwr["acwr"].iloc[0])
