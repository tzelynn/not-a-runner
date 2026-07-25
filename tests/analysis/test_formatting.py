import pytest

from running_analysis.formatting import fmt_pace, fmt_time


def test_fmt_time_omits_hours_under_an_hour():
    assert fmt_time(0) == "0:00"
    assert fmt_time(59) == "0:59"
    assert fmt_time(1320) == "22:00"
    assert fmt_time(3599) == "59:59"


def test_fmt_time_includes_hours_when_needed():
    assert fmt_time(3600) == "1:00:00"
    assert fmt_time(3725) == "1:02:05"
    assert fmt_time(14400) == "4:00:00"


def test_fmt_time_rounds_to_the_nearest_second():
    assert fmt_time(1319.6) == "22:00"
    assert fmt_time(1320.4) == "22:00"


def test_fmt_pace_formats_like_time_but_handles_none():
    assert fmt_pace(264.0) == "4:24"
    assert fmt_pace(None) == "-"
