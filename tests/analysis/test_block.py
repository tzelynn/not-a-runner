"""The week and the month as part of a race block."""

import datetime as dt
from types import SimpleNamespace

import pandas as pd
import pytest

from running_analysis import block, plan, raceplan
from running_analysis.config import DEFAULTS
from tests.analysis.test_raceplan import PROFILE, _detail

MONDAY = dt.date(2026, 9, 7)
DAYS = ['Tue', 'Thu', 'Sun']


def _history(*km, on=(0, 1, 2, 3)):
    """One run block per week, oldest first, ending the week before MONDAY."""
    rows = []
    for back, total in zip(range(len(km), 0, -1), km, strict=True):
        start = pd.Timestamp(MONDAY) - pd.Timedelta(7 * back, unit='D')
        week = _detail(weeks=1, per_week=len(on), improving=False)
        week['distance_m'] = total * 1000.0 / len(on)
        week['start_time_local'] = [start + pd.Timedelta(day, unit='D') for day in on]
        rows.append(week)
    return pd.concat(rows, ignore_index=True)


def _race(weeks, windows=(), weekday=6):
    day = MONDAY + dt.timedelta(weeks=weeks, days=weekday)
    return block.RaceTarget(day, 42195.0, 'marathon', tuple(windows))


def _ahead(race, detail=None, today=MONDAY, load=None, days=DAYS):
    detail = _history(*[40.0] * 10) if detail is None else detail
    base = plan.build_week_plan(detail, load or {}, PROFILE, [])
    weeks = raceplan.block_weeks(
        detail,
        PROFILE,
        race.distance_m,
        race.date,
        today=today,
        windows=list(race.windows),
        run_days=[plan.WEEKDAYS.index(d) for d in days],
    )
    week = block.race_week_plan(
        base, weeks[0], race, detail, load or {}, PROFILE, [], today
    )
    ahead = block.weeks_ahead(week, detail, PROFILE, today, race, weeks, days, 'Sun')
    return week, ahead


# --- the block ----------------------------------------------------------------


def test_the_week_and_the_projection_come_from_one_block():
    race = _race(14)
    detail = _detail(end=MONDAY)
    weeks = raceplan.block_weeks(
        detail, PROFILE, race.distance_m, race.date, today=MONDAY
    )
    projected = raceplan.build_race_plan(
        detail, PROFILE, race.distance_m, race.date, today=MONDAY
    ).weeks
    assert [w.phase for w in weeks] == [w.phase for w in projected]
    # race week's target leaves out the long run the race replaces
    assert [w.volume_km for w in weeks[:-1]] == pytest.approx(
        [w.volume_km for w in projected[:-1]]
    )


def test_following_the_block_week_after_week_actually_ramps():
    # The block is rebuilt on every sync. Restarted from a trailing mean it
    # stalls at about 15% over where it began; run as planned, it must climb.
    race_day = MONDAY + dt.timedelta(weeks=30, days=6)
    run = [30.0] * 8
    for step in range(12):
        today = MONDAY + dt.timedelta(weeks=step)
        detail = _history(*run)
        detail['start_time_local'] += pd.Timedelta(7 * step, unit='D')
        week = raceplan.block_weeks(detail, PROFILE, 42195.0, race_day, today=today)[0]
        run.append(week.volume_km)
    assert max(run) > 45.0
    for before, after in zip(run, run[1:], strict=False):
        assert after <= max(run[: run.index(after)] + [before]) * 1.1 + 1e-6


def test_the_recovery_week_stays_put_as_days_go_by():
    race_day = MONDAY + dt.timedelta(weeks=20, days=6)
    detail = _history(*[40.0] * 10)

    def recovery(today):
        weeks = raceplan.block_weeks(detail, PROFILE, 42195.0, race_day, today=today)
        return [w.week_start for w in weeks if w.recovery]

    first = recovery(MONDAY)
    assert first
    later = MONDAY + dt.timedelta(weeks=1, days=3)
    assert recovery(later) == [d for d in first if d >= MONDAY + dt.timedelta(weeks=1)]


def test_the_long_run_is_the_longest_run_at_three_runs_a_week():
    zones = PROFILE.pace_zones
    menu = raceplan.sessions_for('base', 42195.0, 25.0, 4.0, 3, zones)
    km = {s.name: s.km for s in menu}
    assert km['Long easy run'] >= km['Easy run']
    assert sum(s.km * s.count for s in menu) == pytest.approx(25.0)


# --- this week ------------------------------------------------------------------


def test_a_race_decides_the_week():
    week, _ = _ahead(_race(22))
    assert week.headline == 'Build your base'
    assert '22 weeks to go' in week.summary
    assert week.volume_km == pytest.approx(44.0)  # 10% on the last four weeks
    assert week.easy_km / week.volume_km == pytest.approx(0.85)


def test_a_body_that_is_behind_overrules_the_block():
    load = {
        'fitness_fatigue': pd.DataFrame(
            {
                'date': [MONDAY],
                'fitness': 100.0,
                'fatigue': 300.0,
                'performance': -200.0,
            }
        )
    }
    planned, _ = _ahead(_race(22))
    eased, _ = _ahead(_race(22), load=load)
    assert eased.stance == plan.EASE
    assert eased.volume_km < planned.volume_km
    assert 'instead of' in eased.volume_line


def test_a_planned_ramp_does_not_flag_itself():
    # 30, 33, 36: past 10% on the four-week mean, exactly on plan for a block.
    run = (30, 30, 30, 30, 33, 36.3)
    started = _history(*run, 5)  # the plain plan sets the running week aside
    plain = plan.build_week_plan(started, {}, PROFILE, [])
    week, _ = _ahead(_race(22), detail=_history(*run))
    assert plain.stance == plan.EASE
    assert week.stance == plan.BUILD
    jump, _ = _ahead(_race(22), detail=_history(30, 30, 30, 30, 30, 45))
    assert jump.stance == plan.EASE


def test_race_week_is_short_runs_then_the_race_and_nothing_after():
    race = _race(0, weekday=5)
    week, ahead = _ahead(race, today=MONDAY + dt.timedelta(days=1))
    assert week.headline == 'Race week'
    assert 'in 4 days' in week.summary
    assert len(ahead) == 1  # nothing is planned past the race
    kinds = {d.weekday: d.kind for d in ahead[0].schedule.days}
    assert kinds['Sat'] == block.RACE_KIND
    assert kinds['Fri'] == kinds['Sun'] == plan.REST
    assert 'long' not in kinds.values()
    running = sum(d.km or 0 for d in ahead[0].schedule.days if d.kind != 'race')
    assert running == pytest.approx(week.volume_km)


# --- the month ------------------------------------------------------------------


def test_the_month_ahead_is_on_days_and_adds_up():
    _, ahead = _ahead(_race(22))
    assert len(ahead) == DEFAULTS.plan_month_weeks + 1
    for i, week in enumerate(ahead):
        assert week.week_start == MONDAY + dt.timedelta(weeks=i)
        assert week.schedule.run_days == DAYS
        km = sum(d.km or 0.0 for d in week.schedule.days)
        assert km == pytest.approx(week.volume_km)


def test_days_away_carry_no_runs_and_the_rest_carry_the_week():
    start = MONDAY + dt.timedelta(weeks=2)
    trip = raceplan.Window(start, start + dt.timedelta(days=4))
    habit = _history(*[40.0] * 10, on=(1, 3, 6))
    _, ahead = _ahead(_race(22, windows=[trip]), detail=habit)
    week = ahead[2]
    kinds = [d.kind for d in week.schedule.days]
    assert kinds[:5] == [block.AWAY_KIND] * 5
    runs = [d for d in week.schedule.days if d.km]
    assert [d.weekday for d in runs] == ['Sun']
    assert runs[0].km == pytest.approx(min(week.volume_km, 32.0))


def test_without_a_race_the_month_holds_rather_than_inventing_a_ramp():
    detail = _history(*[40.0] * 10)
    week = plan.build_week_plan(detail, {}, PROFILE, [])
    ahead = block.weeks_ahead(week, detail, PROFILE, MONDAY, run_days=DAYS)
    assert len(ahead) == DEFAULTS.plan_month_weeks + 1
    assert {round(w.volume_km, 6) for w in ahead} == {round(week.volume_km, 6)}
    assert {w.phase for w in ahead} == {None}


def test_no_plan_means_no_month():
    assert block.weeks_ahead(None, pd.DataFrame(), SimpleNamespace(), MONDAY) == []


def test_days_for_one_week_leave_the_weeks_after_it_alone():
    detail = _history(*[40.0] * 10)
    week = plan.build_week_plan(detail, {}, PROFILE, [])
    usual = block.weeks_ahead(week, detail, PROFILE, MONDAY, run_days=DAYS)
    own = block.OneWeek(('Mon', 'Wed', 'Fri'), 'Fri')
    ahead = block.weeks_ahead(
        week, detail, PROFILE, MONDAY, run_days=DAYS, this_week=own
    )
    first = ahead[0].schedule
    assert first.source == plan.THIS_WEEK
    assert set(first.run_days) <= {'Mon', 'Wed', 'Fri'}
    assert first.long_day == 'Fri'
    assert ahead[0].volume_km == usual[0].volume_km
    assert ahead[1:] == usual[1:]
