import pytest

from running_analysis import environment as env


def test_no_penalty_at_or_below_optimum():
    assert env.temp_slowdown_pct(10.0) == 0.0
    assert env.temp_slowdown_pct(5.0) == 0.0


def test_linear_penalty_above_optimum():
    # 20C => 10C above opt * 0.7 %/C = 7%
    assert env.temp_slowdown_pct(20.0) == pytest.approx(7.0)


def test_neutralize_removes_penalty():
    # observed 407 s/km at 20C carried a 7% heat penalty -> ~380.4 neutral
    assert env.neutralize_pace_for_temp(407.0, 20.0) == pytest.approx(407.0 / 1.07, abs=0.1)
