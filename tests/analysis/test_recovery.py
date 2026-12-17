"""The recovery reading: each signal against its line."""

import pandas as pd
import pytest

from running_analysis import recovery
from running_analysis.config import DEFAULTS


def _nights(hr=None, hrv=None, sleep=None, nights=40, last=7):
    """Steady nights, with the final ``last`` replaced by the given values."""
    dates = pd.date_range('2026-01-01', periods=nights)
    wobble = [(-1) ** i for i in range(nights)]
    frame = pd.DataFrame(
        {
            'date': dates,
            'resting_hr': [50.0 + w for w in wobble],
            'hrv_avg_ms': [60.0 + 4 * w for w in wobble],
            'sleep_duration_s': [7.8 * 3600.0] * nights,
        }
    )
    for column, value in (
        ('resting_hr', hr),
        ('hrv_avg_ms', hrv),
        ('sleep_duration_s', sleep and sleep * 3600.0),
    ):
        if value is not None:
            frame.loc[nights - last :, column] = float(value)
    return frame


@pytest.mark.parametrize(
    ('change', 'state', 'flagged'),
    [
        ({}, recovery.SETTLED, []),
        ({'hr': 58}, recovery.STRAINED, ['resting_hr']),
        ({'hrv': 40}, recovery.STRAINED, ['hrv_ms']),
        ({'sleep': 5.5}, recovery.SHORT_SLEEP, ['sleep_h']),
        # only the unfavourable side counts
        ({'hr': 42, 'hrv': 80}, recovery.SETTLED, []),
    ],
)
def test_each_signal_is_judged_on_its_bad_side(change, state, flagged):
    out = recovery.read_recovery(_nights(**change))
    assert out.state == state
    assert [s.key for s in out.signals if s.ok is False] == flagged


def test_one_bad_night_is_not_a_bad_week():
    assert recovery.read_recovery(_nights(hr=58, last=1)).state == recovery.SETTLED


def test_the_lines_drawn_are_the_lines_judged_against():
    out = recovery.read_recovery(_nights(hr=58))
    last = out.daily.iloc[-1]
    signal = next(s for s in out.signals if s.key == 'resting_hr')
    assert last['resting_hr_hi'] == pytest.approx(signal.limit)
    assert last['resting_hr_avg'] == pytest.approx(signal.value)
    assert signal.limit == pytest.approx(signal.baseline + DEFAULTS.rhr_elevated_bpm)


def test_too_few_nights_says_so_rather_than_settled():
    out = recovery.read_recovery(_nights(nights=10, last=3))
    assert out.state == recovery.UNKNOWN


def test_no_wellness_means_no_reading():
    assert recovery.read_recovery(None) is None
    assert recovery.read_recovery(pd.DataFrame()) is None
    assert recovery.read_recovery(pd.DataFrame({'date': ['2026-01-01']})) is None


def test_a_night_the_watch_was_off_is_a_gap_not_a_zero():
    nights = _nights()
    nights.loc[35, ['resting_hr', 'sleep_duration_s']] = 0.0
    out = recovery.read_recovery(nights)
    assert pd.isna(out.daily['resting_hr'].iloc[35])
    assert out.state == recovery.SETTLED
