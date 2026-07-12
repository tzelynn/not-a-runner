import pandas as pd
import pytest

from running_analysis import gap


def test_factor_is_one_on_flat():
    assert gap.grade_adjust_factor(0.0) == pytest.approx(1.0)


def test_factor_uphill_costs_more_and_clamps():
    assert gap.grade_adjust_factor(0.10) == pytest.approx(1.6578, abs=1e-3)
    # beyond clamp, factor equals the clamped-grade factor
    assert gap.grade_adjust_factor(0.99) == pytest.approx(gap.grade_adjust_factor(0.45))


def test_gap_pace_uphill_faster_than_raw():
    # 100 m over 60 s climbing 10 m: raw pace 600 s/km, GAP should be faster (smaller)
    stream = pd.DataFrame(
        {
            "elapsed_s": [0, 30, 60],
            "distance_m": [0, 50, 100],
            "altitude_m": [100, 105, 110],
        }
    )
    gp = gap.gap_pace(stream)
    raw = 600.0
    assert gp is not None and gp < raw
