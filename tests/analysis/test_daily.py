"""Today's run against last night, and the week against what has been run."""

import datetime as dt
from types import SimpleNamespace

import pandas as pd
import pytest

from running_analysis import daily, plan, readouts, recovery
from running_analysis.plan import EASY_KIND, LONG, QUALITY, REST, ScheduledDay
from tests.analysis.test_recovery import _nights

MONDAY = dt.date(2026, 2, 9)  # the day after the forty nights end
E = (330.0, 400.0)
T = (280.0, 295.0)


def _readiness(today_offset=0, rested=False, **change):
    nights = _nights(**change)
    today = nights['date'].iloc[-1].date() + dt.timedelta(days=today_offset)
    return daily.read_readiness(
        recovery.read_recovery(nights), today, rested_yesterday=rested
    )


@pytest.mark.parametrize(
    ('change', 'level'),
    [
        ({}, daily.READY),
        ({'hr': 58}, daily.STRAINED),
        ({'hrv': 40}, daily.STRAINED),
        ({'hr': 58, 'hrv': 40}, daily.REST_DAY),
        ({'sleep': 5.0, 'last': 1}, daily.SHORT_NIGHT),
        # one bad night of heart rate or HRV is noise
        ({'hrv': 40, 'last': 1}, daily.READY),
    ],
)
def test_the_level_follows_the_overnight_numbers(change, level):
    assert _readiness(**change).level == level


def test_a_second_rest_day_in_a_row_is_not_prescribed():
    assert _readiness(rested=True, hr=58, hrv=40).level == daily.STRAINED


def test_an_old_night_says_nothing_about_today():
    out = _readiness(today_offset=3, hr=58, hrv=40)
    assert out.level == daily.UNKNOWN
    assert 'Sync' in out.text
    assert daily.read_readiness(None, MONDAY).level == daily.UNKNOWN


# --- the week -----------------------------------------------------------------


def _week(*kinds):
    """Seven days, Monday first, from their kinds."""
    made = {
        QUALITY: ('Threshold session', 6.0, T, 'T'),
        LONG: ('Long easy run', 16.0, E, 'E'),
        EASY_KIND: ('Easy run', 8.0, E, 'E'),
        REST: ('Rest', None, None, None),
    }
    days = []
    for i, kind in enumerate(kinds):
        name, km, pace, zone = made[kind]
        day = MONDAY + dt.timedelta(days=i)
        days.append(
            ScheduledDay(day, plan.WEEKDAYS[i], kind, name, km, pace, zone, 'x', 'y')
        )
    return plan.WeekSchedule(days, 'chosen', [], None, [])


USUAL = _week(REST, QUALITY, REST, EASY_KIND, REST, EASY_KIND, REST)
WITH_LONG = _week(REST, QUALITY, REST, EASY_KIND, REST, REST, LONG)


def _adapt(schedule, level, today, runs=()):
    """``runs`` is ``[(day offset, km, session)]``."""
    detail = pd.DataFrame(
        {
            'activity_id': [str(i) for i in range(len(runs))],
            'start_time_local': pd.to_datetime(
                [MONDAY + dt.timedelta(days=d) for d, _, _ in runs]
            ),
            'distance_m': [km * 1000.0 for _, km, _ in runs],
        }
    )
    reads = [
        SimpleNamespace(activity_id=str(i), session=s)
        for i, (_, _, s) in enumerate(runs)
    ]
    out = daily.adapt_week(
        schedule,
        daily.Readiness(level, 'neutral', ''),
        detail,
        reads,
        MONDAY + dt.timedelta(days=today),
    )
    return out, [d.kind for d in out.schedule.days]


def test_a_ready_day_changes_nothing():
    out, _ = _adapt(USUAL, daily.READY, 1)
    assert out.schedule.days == USUAL.days
    assert out.change is None


def test_a_strained_day_moves_the_hard_session_to_a_later_easy_day():
    out, kinds = _adapt(USUAL, daily.STRAINED, 1)
    assert kinds == [REST, EASY_KIND, REST, QUALITY, REST, EASY_KIND, REST]
    assert out.change == 'Easy today; the threshold session moves to Thursday.'
    assert out.planned == 'Threshold session'
    assert out.schedule.days[1].pace == E
    # the days trade distances, so the week adds up to what it did
    assert [out.schedule.days[i].km for i in (1, 3)] == [8.0, 6.0]


def test_it_is_left_out_when_no_day_keeps_it_clear_of_the_long_run():
    schedule = _week(REST, QUALITY, REST, REST, REST, EASY_KIND, LONG)
    out, kinds = _adapt(schedule, daily.STRAINED, 1)
    assert QUALITY not in kinds
    assert 'left out this week' in out.change


def test_a_rest_day_rests_and_the_session_still_moves():
    out, kinds = _adapt(USUAL, daily.REST_DAY, 1)
    assert kinds[1] == REST and kinds[3] == QUALITY
    assert out.change.startswith('Rest today')


def test_a_short_night_moves_a_session_but_never_cancels_it():
    _, kinds = _adapt(USUAL, daily.SHORT_NIGHT, 1)
    assert kinds[3] == QUALITY
    alone = _week(REST, QUALITY, REST, REST, REST, REST, LONG)
    out, kinds = _adapt(alone, daily.SHORT_NIGHT, 1)
    assert kinds[1] == QUALITY
    assert 'by feel' in out.change


def test_a_hard_run_yesterday_makes_today_easy():
    out, kinds = _adapt(USUAL, daily.READY, 1, [(0, 8.0, readouts.HARD)])
    assert kinds[1] == EASY_KIND and kinds[3] == QUALITY
    assert 'yesterday' in out.change


def test_a_strained_long_run_loses_its_fast_finish_but_not_its_distance():
    out, _ = _adapt(WITH_LONG, daily.STRAINED, 6, [(1, 6.0, readouts.HARD)])
    day = out.schedule.days[6]
    assert (day.kind, day.km) == (LONG, 16.0)
    assert 'marathon' not in day.detail


def test_a_moved_session_stays_moved_when_the_week_is_rebuilt():
    # nothing is stored: the next morning starts from the original week again
    ran = [(1, 6.0, readouts.EASY)]
    for today in (1, 2, 3):
        _, kinds = _adapt(USUAL, daily.READY, today, ran)
        assert kinds[3] == QUALITY, today


def test_a_missed_session_takes_a_later_easy_day_once():
    out, kinds = _adapt(USUAL, daily.READY, 2)
    assert kinds == [REST, REST, REST, QUALITY, REST, EASY_KIND, REST]
    assert 'moved to Thursday' in out.schedule.notes[0]


def test_a_missed_session_is_not_crammed_in():
    schedule = _week(REST, QUALITY, REST, REST, REST, EASY_KIND, LONG)
    out, kinds = _adapt(schedule, daily.READY, 3)
    assert kinds == [REST, QUALITY, REST, REST, REST, EASY_KIND, LONG]
    assert 'let it go' in out.schedule.notes[0]


def test_hard_running_already_done_is_not_repeated():
    out, kinds = _adapt(USUAL, daily.READY, 3, [(0, 8.0, readouts.HARD)])
    assert kinds[3] == EASY_KIND
    assert out.schedule.notes == []


def test_a_day_already_run_is_never_rewritten():
    out, _ = _adapt(USUAL, daily.REST_DAY, 1, [(1, 6.0, readouts.HARD)])
    assert out.change is None
    assert out.schedule.days == USUAL.days


def test_no_schedule_means_nothing_to_adapt():
    ready = daily.Readiness(daily.READY, 'good', '')
    assert daily.adapt_week(None, ready, pd.DataFrame(), [], MONDAY).schedule is None


def test_the_next_run_skips_rest_and_days_already_run():
    detail = pd.DataFrame(
        {
            'activity_id': ['a'],
            'start_time_local': [pd.Timestamp(MONDAY + dt.timedelta(days=1))],
            'distance_m': [6000.0],
        }
    )
    today = MONDAY + dt.timedelta(days=1)
    assert daily.next_day([USUAL], detail, today).weekday == 'Thu'
    assert daily.next_day([None], detail, today) is None
