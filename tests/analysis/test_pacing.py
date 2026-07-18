import pytest

from running_analysis import pacing

_HM = 21097.5
_MARATHON = 42195.0


def test_splits_sum_exactly_to_total():
    df = pacing.optimized_splits(10000.0, 2400.0)
    assert df["cum_time_s"].iloc[-1] == pytest.approx(2400.0, abs=1e-6)
    assert (df["segment_m"].sum()) == pytest.approx(10000.0, abs=1e-6)


def test_row_count_and_partial_final_km():
    df = pacing.optimized_splits(_HM, 5400.0)
    assert len(df) == 22           # 21 full km + partial
    assert df["segment_m"].iloc[-1] == pytest.approx(97.5, abs=1e-3)
    assert list(df["km"]) == list(range(1, 23))


def test_sub_hm_has_slight_negative_split():
    df = pacing.optimized_splits(10000.0, 2400.0)
    # a later km is faster (smaller pace) than an early km
    assert df["target_pace_s_per_km"].iloc[-1] < df["target_pace_s_per_km"].iloc[0]
    assert "negative split" in df.attrs["rationale"]


def test_marathon_has_late_fade():
    df = pacing.optimized_splits(_MARATHON, 12600.0)
    # final km slower (larger pace) than an early km
    assert df["target_pace_s_per_km"].iloc[-1] > df["target_pace_s_per_km"].iloc[0]
    assert "fade" in df.attrs["rationale"]
