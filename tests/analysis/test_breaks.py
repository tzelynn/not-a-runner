"""Time off: the days away, the way back, and the plan rebuilt during both."""

import datetime as dt

import pandas as pd
import pytest

from running_analysis import block, breaks, plan, raceplan
from running_analysis.breaks import Window
from tests.analysis.test_block import DAYS, MONDAY, _history
from tests.analysis.test_raceplan import PROFILE

DAY = dt.timedelta(days=1)


def _off(first, last, **kw):
    """A window between two day offsets from MONDAY."""
    return Window(MONDAY + first * DAY, MONDAY + last * DAY, **kw)


@pytest.mark.parametrize(
    ('days', 'expected'),
    [
        (5, []),
        (6, [0.5] * 3 + [0.75] * 3),
        (28, [0.5] * 14 + [0.75] * 14),
        (30, [0.33] * 10 + [0.5] * 10 + [0.75] * 10),
    ],
)
def test_the_way_back_lasts_as_long_as_the_break(days, expected):
    assert breaks.return_steps(days) == expected


def test_a_very_long_break_does_not_take_as_long_to_come_back_from():
    assert len(breaks.return_steps(200)) == 56


def test_two_breaks_back_to_back_are_one():
    split = [_off(0, 3), _off(4, 9)]
    assert breaks.return_share(MONDAY + 10 * DAY, split) == 0.5
    # neither half on its own is long enough at four days, but ten together are
    assert breaks.return_share(MONDAY + 4 * DAY, split[:1]) is None


def test_running_a_third_of_normal_is_maintenance_not_time_off():
    after = MONDAY + 14 * DAY
    assert breaks.return_share(after, [_off(0, 13, retained=0.5)]) is None
    assert breaks.return_share(after, [_off(0, 13, retained=0.2)]) == 0.5


def _nights(last):
    return pd.DataFrame({'date': pd.date_range(end=pd.Timestamp(last), periods=30)})


def test_a_gap_nobody_declared_is_found_in_the_runs():
    detail = _history(*[40.0] * 10)  # last run is the Thursday before MONDAY
    today = MONDAY + 7 * DAY
    gap = breaks.observed_break(detail, _nights(today), today)
    assert gap.observed
    assert (gap.start, gap.end) == (MONDAY - 3 * DAY, today - DAY)


def test_days_the_export_does_not_reach_are_not_days_off():
    # nothing synced since the last run: that is a missing sync, not a break
    detail = _history(*[40.0] * 10)
    today = MONDAY + 14 * DAY
    assert breaks.observed_break(detail, _nights(MONDAY - 3 * DAY), today) is None


def test_coming_back_early_ends_a_declared_break():
    detail = _history(*[40.0] * 10)
    ran = MONDAY - 4 * DAY
    declared = [Window(ran - 6 * DAY, ran + 2 * DAY)]
    out = breaks.current_breaks(declared, detail, None, ran + DAY)
    assert [(w.start, w.end) for w in out] == [(ran + DAY, ran + 2 * DAY)]


# --- the block ----------------------------------------------------------------

RACE = MONDAY + dt.timedelta(weeks=20, days=6)


def _block(detail, today, windows):
    return raceplan.block_weeks(
        detail,
        PROFILE,
        42195.0,
        RACE,
        today=today,
        windows=breaks.current_breaks(windows, detail, _nights(today), today),
        run_days=[1, 3, 6],
    )


def test_a_recovery_week_beside_a_break_is_trained_normally():
    detail = _history(*[40.0] * 10, on=(1, 3, 6))
    plain = _block(detail, MONDAY, [])
    down = next(i for i, w in enumerate(plain) if w.recovery and i > 1)
    away = _off(7 * (down + 1), 7 * (down + 1) + 6)
    weeks = _block(detail, MONDAY, [away])
    assert not weeks[down].recovery
    assert weeks[down].volume_km > plain[down].volume_km
    assert weeks[down].note == raceplan.BEFORE_NOTE


def test_the_way_back_is_all_easy_and_ends_where_the_break_began():
    detail = _history(*[40.0] * 10, on=(1, 3, 6))
    weeks = _block(detail, MONDAY, [_off(14, 27)])
    before = max(w.volume_km for w in weeks[:2])
    assert [w.volume_km for w in weeks[2:4]] == [0.0, 0.0]
    back = weeks[4:6]
    assert [w.volume_km for w in back] == pytest.approx([before * 0.5, before * 0.75])
    assert all(s.zone == 'E' for w in back for s in w.sessions)
    assert weeks[6].volume_km == pytest.approx(before)
    assert any(s.zone == 'T' for s in weeks[6].sessions)
    assert weeks[7].volume_km > before or weeks[7].recovery


def test_the_return_is_the_same_when_rebuilt_from_what_was_run():
    # The plan is remade on every sync. Someone who follows it through a break
    # must keep getting the plan they were given, not a new one each week.
    history = [40.0] * 10
    detail = _history(*history, on=(1, 3, 6))
    window = _off(0, 13)
    first = _block(detail, MONDAY, [window])
    runs = [detail]
    for i in (2, 3, 4):
        today = MONDAY + 7 * i * DAY
        again = _block(pd.concat(runs, ignore_index=True), today, [window])
        assert again[0].volume_km == pytest.approx(first[i].volume_km, rel=0.03), i
        done = _history(first[i].volume_km, on=(1, 3, 6))
        done['start_time_local'] += pd.Timedelta(7 * (i + 1), unit='D')
        runs.append(done)


# --- without a race -----------------------------------------------------------


def _month(windows, today=MONDAY, detail=None):
    detail = _history(*[40.0] * 10, on=(1, 3, 6)) if detail is None else detail
    windows = tuple(breaks.current_breaks(windows, detail, _nights(today), today))
    week = plan.build_week_plan(detail, {}, PROFILE, [])
    week, normal = block.break_week_plan(week, detail, PROFILE, windows, today, DAYS)
    return week, block.weeks_ahead(
        week,
        detail,
        PROFILE,
        today,
        run_days=DAYS,
        windows=windows,
        normal_km=normal,
    )


def test_a_break_works_without_a_race():
    week, ahead = _month([_off(7, 20)])
    assert week.volume_km == pytest.approx(40.0)
    km = [w.volume_km for w in ahead]
    assert km == pytest.approx([40.0, 0.0, 0.0, 20.0, 30.0])
    assert {d.kind for d in ahead[1].schedule.days} == {block.AWAY_KIND}
    assert ahead[3].note == raceplan.RETURN_NOTE


def test_a_week_back_leads_with_easing_in():
    today = MONDAY + 14 * DAY
    week, ahead = _month([_off(0, 13)], today)
    assert week.headline == block.EASING_BACK
    # the break ran from the last run on file, so the first half is at 50%
    assert week.volume_km == pytest.approx(20.0)
    assert all(s.zone == 'E' for s in week.sessions)
    assert ahead[2].volume_km == pytest.approx(40.0)


# --- one run too long ----------------------------------------------------------


def test_the_long_run_stays_near_the_longest_of_the_last_month():
    # six short runs a week: 30% of the week would be a jump for one run
    detail = _history(*[42.0] * 10, on=(0, 1, 2, 3, 4, 5))
    menu = raceplan.sessions_for(
        'base',
        42195.0,
        42.0,
        0.0,
        6,
        {},
        longest_km=raceplan.LongestRun(detail).limit(MONDAY),
    )
    longest = next(s.km for s in menu if s.name.startswith('Long'))
    assert longest == pytest.approx(7.0 * 1.1)
    assert sum(s.km * s.count for s in menu) == pytest.approx(42.0)


def test_threshold_running_is_held_to_a_tenth_of_the_week():
    menu = raceplan.sessions_for('base', 42195.0, 40.0, 6.0, 4, PROFILE.pace_zones)
    session = next(s for s in menu if s.zone == 'T')
    assert session.km == 6.0
    assert '4.0 km' in session.detail and 'rest easy' in session.detail
