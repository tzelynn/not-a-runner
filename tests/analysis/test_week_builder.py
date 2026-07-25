from datetime import date, timedelta

import pytest

from running_analysis import week_builder
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS
from running_analysis.periodization import Phase
from running_analysis.plan_spec import Constraints

_MONDAY = date(2026, 7, 27)
_VDOT = 45.0
_EMPHASIS = {"easy": 0.40, "long": 0.20, "threshold": 0.20,
             "intervals": 0.15, "reps": 0.03, "marathon_pace": 0.02}


def _profile():
    return AthleteProfile(hr_max=190.0, hr_rest=50.0, vdot=None,
                          hr_zones={}, pace_zones={})


def _constraints(**kwargs):
    base = dict(days_per_week=4,
                preferred_days=("Tue", "Thu", "Sat", "Sun"),
                minutes_available={"Tue": 60.0, "Thu": 60.0, "Sat": 150.0, "Sun": 90.0},
                blackouts=())
    base.update(kwargs)
    return Constraints(**base)


def _build(volume_m=40000.0, phase=Phase("build", 4, 2), constraints=None,
           blackouts=frozenset(), vdot=_VDOT):
    return week_builder.build_week(
        1, phase, volume_m, _EMPHASIS, constraints or _constraints(),
        vdot, _profile(), _MONDAY, blackouts)


def _sessions_of(week):
    return [d for d in week.days if d.session is not None and d.session.kind != "rest"]


def test_week_start_for_returns_the_monday_of_that_week():
    assert week_builder.week_start_for("2026-07-25") == date(2026, 7, 20)  # a Saturday
    assert week_builder.week_start_for("2026-07-27") == date(2026, 7, 27)  # a Monday


def test_week_covers_seven_days_and_only_runs_on_preferred_days():
    week = _build()
    assert len(week.days) == 7
    running_days = {d.weekday for d in _sessions_of(week)}
    assert running_days <= {"Tue", "Thu", "Sat", "Sun"}
    assert len(running_days) <= 4


def test_long_run_lands_on_the_day_with_the_most_time():
    week = _build()
    longest = max(_sessions_of(week), key=lambda d: d.session.distance_m)
    assert longest.weekday == "Sat"  # 150 minutes available
    assert longest.session.kind == "long"


def test_long_run_respects_the_max_fraction_of_weekly_volume():
    week = _build(volume_m=40000.0)
    long_day = next(d for d in _sessions_of(week) if d.session.kind == "long")
    assert long_day.session.distance_m <= 40000.0 * DEFAULTS.plan_long_run_max_frac + 1e-6


def test_quality_sessions_are_spaced_and_counted():
    week = _build(phase=Phase("build", 4, 2))
    quality = [d for d in _sessions_of(week)
               if d.session.kind in ("threshold", "intervals", "reps")]
    assert week.quality_count == len(quality) == 2
    days = sorted(date.fromisoformat(d.date) for d in quality)
    for earlier, later in zip(days, days[1:]):
        assert (later - earlier).days >= DEFAULTS.plan_quality_hard_gap_days


def test_quality_sessions_are_spaced_from_the_long_run_too():
    week = _build(phase=Phase("peak", 4, 2))
    long_day = date.fromisoformat(
        next(d.date for d in _sessions_of(week) if d.session.kind == "long"))
    for day in _sessions_of(week):
        if day.session.kind in ("threshold", "intervals", "reps"):
            assert abs((date.fromisoformat(day.date) - long_day).days) >= \
                DEFAULTS.plan_quality_hard_gap_days


def test_quality_kinds_are_drawn_by_descending_emphasis():
    week = _build(phase=Phase("build", 4, 2))
    kinds = {d.session.kind for d in _sessions_of(week)}
    assert "threshold" in kinds       # highest-weighted quality category
    assert "reps" not in kinds        # lowest-weighted, not reached at 2/week


def test_unsatisfiable_spacing_drops_a_session_and_warns():
    tight = _constraints(days_per_week=2, preferred_days=("Sat", "Sun"),
                        minutes_available={"Sat": 120.0, "Sun": 90.0})
    week = _build(phase=Phase("peak", 4, 3), constraints=tight)
    assert week.quality_count < 3
    assert any("spacing" in w for w in week.warnings)


def test_weekly_volume_lands_within_tolerance_when_budgets_allow():
    week = _build(volume_m=40000.0)
    total = sum(d.session.distance_m for d in _sessions_of(week))
    assert total == pytest.approx(40000.0, rel=DEFAULTS.plan_volume_tolerance_frac)


def test_easy_volume_share_is_preserved():
    week = _build(volume_m=40000.0, phase=Phase("peak", 4, 3))
    runs = _sessions_of(week)
    total = sum(d.session.distance_m for d in runs)
    # Seiler's 80/20 is about intensity, not whole sessions: a quality
    # session's warmup, recovery jogs, and cooldown are run at easy pace
    # (sessions.py builds warmup + N*work + (N-1)*recovery + cooldown), so
    # only its `work` segments count as hard volume -- everything else in
    # that session is easy volume, same as a dedicated easy day.
    hard = sum(seg.reps * seg.distance_m
               for d in runs if d.session.kind in ("threshold", "intervals", "reps")
               for seg in d.session.segments if seg.role == "work")
    assert (total - hard) / total >= DEFAULTS.plan_easy_volume_frac - 0.01


def test_quality_session_easy_segments_count_as_easy_volume():
    """Regression guard: build_week used to size a quality session from its
    ENTIRE distance against the 20%-of-week hard budget, miscounting the
    warmup/recovery/cooldown legs (which run at easy pace) as hard. Confirm
    those easy legs are actually present and make up real volume, distinct
    from the work segments."""
    week = _build(volume_m=40000.0)
    quality = [d for d in _sessions_of(week)
               if d.session.kind in ("threshold", "intervals", "reps")]
    assert quality
    for day in quality:
        session = day.session
        easy_m = sum(seg.reps * seg.distance_m for seg in session.segments
                     if seg.role != "work")
        work_m = sum(seg.reps * seg.distance_m for seg in session.segments
                     if seg.role == "work")
        assert easy_m > 0
        assert work_m > 0
        assert easy_m + work_m == pytest.approx(session.distance_m)


def test_sessions_are_shrunk_to_fit_the_daily_time_budget():
    cramped = _constraints(minutes_available={"Tue": 25.0, "Thu": 25.0,
                                              "Sat": 30.0, "Sun": 25.0})
    week = _build(volume_m=60000.0, constraints=cramped)
    for day in _sessions_of(week):
        budget_s = cramped.minutes_available[day.weekday] * 60.0
        assert day.session.duration_s <= budget_s + 1.0
    assert any("time budget" in w for w in week.warnings)


def test_days_below_the_minimum_session_length_are_unavailable():
    week = _build(constraints=_constraints(
        minutes_available={"Tue": 5.0, "Thu": 60.0, "Sat": 150.0, "Sun": 90.0}))
    assert "Tue" not in {d.weekday for d in _sessions_of(week)}


def test_blackout_days_become_rest():
    blackout = frozenset({date(2026, 7, 28)})  # the Tuesday
    week = _build(blackouts=blackout)
    tuesday = next(d for d in week.days if d.weekday == "Tue")
    assert tuesday.is_blackout is True
    assert tuesday.session is None


def test_fully_blacked_out_week_has_no_volume_and_warns():
    whole_week = frozenset(date(2026, 7, 27) + timedelta(days=i) for i in range(7))
    week = _build(blackouts=whole_week)
    assert week.volume_m == 0.0
    assert _sessions_of(week) == []
    assert any("No available days" in w for w in week.warnings)


def test_recovery_follows_a_quality_day_when_days_are_adjacent():
    back_to_back = _constraints(days_per_week=4,
                               preferred_days=("Mon", "Tue", "Wed", "Sat"),
                               minutes_available={"Mon": 60.0, "Tue": 60.0,
                                                  "Wed": 60.0, "Sat": 150.0})
    week = _build(constraints=back_to_back, phase=Phase("base", 4, 1))
    by_day = {d.weekday: d.session.kind for d in _sessions_of(week)}
    hard_days = [d for d, k in by_day.items()
                 if k in ("threshold", "intervals", "reps")]
    assert hard_days  # at least one quality session was placed
    order = ["Mon", "Tue", "Wed", "Sat"]
    for hard in hard_days:
        idx = order.index(hard)
        if idx + 1 < len(order) and order[idx + 1] in by_day:
            assert by_day[order[idx + 1]] in ("recovery", "easy", "long")


def test_no_vdot_still_produces_a_week():
    week = _build(vdot=None)
    assert _sessions_of(week)
    assert all(d.session.pace_lo_s_per_km is None for d in _sessions_of(week))
