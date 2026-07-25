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


def test_day_after_a_hard_day_is_easy_not_recovery_when_it_is_not_short():
    # M: "the day after a hard day" alone does not make a fill session a
    # genuine recovery jog -- a 95-minute/14 km day was being labelled
    # "Recovery" purely because of what came before it. Only a genuinely
    # short fill should be called recovery; anything bigger is a normal
    # easy day. Sat > Sun minutes so the long run lands on Sat (the day with
    # the most time -- see test_long_run_lands_on_the_day_with_the_most_time)
    # and Sun -- the day right after it -- is the one under test.
    constraints = _constraints(days_per_week=2, preferred_days=("Sat", "Sun"),
                               minutes_available={"Sat": 200.0, "Sun": 150.0})
    week = _build(volume_m=60000.0, constraints=constraints,
                  phase=Phase("base", 4, 0))
    other_days = [d for d in _sessions_of(week) if d.session.kind != "long"]
    assert other_days
    for day in other_days:
        assert day.session.distance_m > DEFAULTS.plan_recovery_max_m
        assert day.session.kind == "easy"


def test_day_after_a_hard_day_stays_recovery_when_genuinely_short():
    constraints = _constraints(days_per_week=2, preferred_days=("Sat", "Sun"),
                               minutes_available={"Sat": 200.0, "Sun": 150.0})
    week = _build(volume_m=13000.0, constraints=constraints,
                  phase=Phase("base", 4, 0))
    other_days = [d for d in _sessions_of(week) if d.session.kind != "long"]
    assert other_days
    for day in other_days:
        assert day.session.distance_m <= DEFAULTS.plan_recovery_max_m
        assert day.session.kind == "recovery"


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


# --- I8: day selection must not discard the biggest time window, or
# default to consecutive days when no preferred_days is given ---

def test_selection_keeps_the_biggest_time_window_over_mon_sun_order():
    # preferred_days=(Mon,Wed,Fri,Sun), minutes={40,40,40,180}, days_per_week=3:
    # truncating in Mon->Sun order picks Mon/Wed/Fri and silently drops
    # Sunday's 180-minute window -- the long run then gets a 40-minute budget
    # instead of the time it actually needs.
    constraints = Constraints(
        days_per_week=3, preferred_days=("Mon", "Wed", "Fri", "Sun"),
        minutes_available={"Mon": 40.0, "Wed": 40.0, "Fri": 40.0, "Sun": 180.0})
    week = _build(volume_m=40000.0, phase=Phase("base", 4, 1), constraints=constraints)
    long_day = next(d for d in _sessions_of(week) if d.session.kind == "long")
    assert long_day.weekday == "Sun"


def test_selected_days_are_a_proper_subset_when_more_are_offered_than_needed():
    constraints = Constraints(
        days_per_week=3, preferred_days=("Mon", "Wed", "Fri", "Sun"),
        minutes_available={"Mon": 40.0, "Wed": 40.0, "Fri": 40.0, "Sun": 180.0})
    week = _build(volume_m=40000.0, phase=Phase("base", 4, 1), constraints=constraints)
    running_days = {d.weekday for d in _sessions_of(week)}
    assert len(running_days) == 3
    assert running_days <= {"Mon", "Wed", "Fri", "Sun"}


def test_no_preferred_days_spreads_across_the_week_not_consecutively():
    constraints = Constraints(days_per_week=3, preferred_days=(),
                              minutes_available={})
    week = _build(volume_m=40000.0, phase=Phase("build", 4, 2), constraints=constraints)
    days = sorted(date.fromisoformat(d.date) for d in _sessions_of(week))
    assert days  # sanity: sessions were actually placed
    # Consecutive (Mon,Tue,Wed) would make the >=2-day hard-session spacing
    # rule unsatisfiable; a spread selection must not collapse to that.
    assert not all((b - a).days == 1 for a, b in zip(days, days[1:]))


def test_no_preferred_days_quality_spacing_is_satisfiable_over_many_weeks():
    # I8 repro: consecutive-day selection with no preferred_days dropped a
    # quality session almost every week. Over 12 weeks with a spread
    # selection, quality sessions should be droppable only rarely, not
    # systematically.
    constraints = Constraints(days_per_week=4, preferred_days=(),
                              minutes_available={})
    start = _MONDAY
    dropped = 0
    for i in range(12):
        week = week_builder.build_week(
            i + 1, Phase("build", 4, 2), 40000.0, _EMPHASIS, constraints,
            _VDOT, _profile(), start, frozenset())
        if any("spacing" in w for w in week.warnings):
            dropped += 1
        start = start + timedelta(days=7)
    assert dropped <= 1


# --- NEW-4/NEW-5: below ~8 km/week, an irreducible quality-session floor
# used to make the "long run" no longer the longest run and the week run
# 30-77% hard, with a warning claiming a scale-back that never happened. ---

@pytest.mark.parametrize("volume_m", [2000.0, 4000.0, 6000.0, 8000.0, 10000.0])
def test_low_volume_weeks_keep_the_long_run_longest_and_bound_the_hard_fraction(volume_m):
    week = _build(volume_m=volume_m)
    runs = _sessions_of(week)
    assert runs
    longest = max(runs, key=lambda d: d.session.distance_m)
    long_day = next(d for d in runs if d.session.kind == "long")
    # The long run must always be at least as long as every other session --
    # a "long run" that isn't the week's longest run is a contradiction.
    assert long_day.session.distance_m == pytest.approx(longest.session.distance_m) \
        or long_day.session.distance_m >= max(
            d.session.distance_m for d in runs if d is not long_day) - 1e-6
    hard = sum(seg.reps * seg.distance_m for d in runs
              if d.session.kind in ("threshold", "intervals", "reps")
              for seg in d.session.segments if seg.role == "work")
    total = sum(d.session.distance_m for d in runs)
    if total > 0:
        assert hard / total <= (1.0 - DEFAULTS.plan_easy_volume_frac) + 1e-6


def test_eighty_twenty_scale_back_message_only_fires_when_it_actually_worked():
    # NEW-5: the "scaled back to restore the 80/20 split" message must only
    # ever describe a scale-back that genuinely reduced the hard volume
    # (crossed an integer-rep-count boundary), not a rescale that re-floors
    # to the identical session. This scenario has enough per-day time budget
    # (90 min) relative to volume that the rescale actually drops a rep.
    generous = _constraints(
        days_per_week=4, preferred_days=("Tue", "Thu", "Sat", "Sun"),
        minutes_available={"Tue": 90.0, "Thu": 90.0, "Sat": 150.0, "Sun": 90.0})
    emphasis = {"easy": 0.30, "long": 0.15, "threshold": 0.20,
               "intervals": 0.25, "reps": 0.10, "marathon_pace": 0.0}
    week = week_builder.build_week(
        1, Phase("peak", 4, 3), 40000.0, emphasis, generous, _VDOT, _profile(),
        _MONDAY, frozenset())
    assert week.quality_count == 2
    assert any("scaled back to restore the 80/20 split" in w for w in week.warnings)
    assert not any("instead of a scale-back that could not actually reduce" in w
                  for w in week.warnings)


def test_eighty_twenty_drop_message_fires_when_scale_back_cannot_help():
    # Same emphasis/phase, but a smaller per-day time budget (60 min) means
    # both quality sessions are already floor-locked by the time budget --
    # scaling their target further cannot change the built session at all,
    # so the honest outcome is a drop, not a claimed fix.
    tight = _constraints(
        days_per_week=4, preferred_days=("Tue", "Thu", "Sat", "Sun"),
        minutes_available={"Tue": 60.0, "Thu": 60.0, "Sat": 150.0, "Sun": 60.0})
    emphasis = {"easy": 0.30, "long": 0.15, "threshold": 0.20,
               "intervals": 0.25, "reps": 0.10, "marathon_pace": 0.0}
    week = week_builder.build_week(
        1, Phase("peak", 4, 3), 25000.0, emphasis, tight, _VDOT, _profile(),
        _MONDAY, frozenset())
    assert any("instead of a scale-back that could not actually reduce" in w
              for w in week.warnings)
    assert not any("were scaled back to restore the 80/20 split" in w
                  for w in week.warnings)


def test_low_volume_week_drops_quality_rather_than_violate_the_long_run_cap():
    # At 2 km/week a threshold session's irreducible floor (~1.6 km) would
    # dwarf a long run sized off 30% of the week -- the quality session must
    # be dropped (an honestly-prescribed all-easy week), not silently
    # scheduled longer than the long run.
    week = _build(volume_m=2000.0)
    runs = _sessions_of(week)
    assert week.quality_count == 0
    assert all(d.session.kind not in ("threshold", "intervals", "reps") for d in runs)
    assert any("too low to fit" in w for w in week.warnings)


def test_no_vdot_still_produces_a_week():
    week = _build(vdot=None)
    assert _sessions_of(week)
    assert all(d.session.pace_lo_s_per_km is None for d in _sessions_of(week))


# --- I6: post-blackout weeks re-anchor to a detrained VDOT ---

def test_vdot_for_week_unaffected_by_a_short_or_future_blackout():
    week_start = date(2026, 8, 24)  # a Monday
    # A blackout shorter than the detrain threshold: no re-anchor.
    short = frozenset(date(2026, 8, 3) + timedelta(days=i) for i in range(3))
    vdot, note = week_builder.vdot_for_week(week_start, 45.0, short)
    assert vdot == 45.0 and note is None
    # A qualifying-length blackout that hasn't ended yet by this week: no
    # re-anchor either (nothing to re-anchor to until it's over).
    future = frozenset(week_start + timedelta(days=i) for i in range(10))
    vdot, note = week_builder.vdot_for_week(week_start, 45.0, future)
    assert vdot == 45.0 and note is None


def test_vdot_for_week_re_anchors_after_a_qualifying_blackout():
    import math
    from running_analysis import scenarios
    blackout_start = date(2026, 8, 3)
    length = DEFAULTS.plan_blackout_detrain_days  # exactly qualifying
    blackout = frozenset(blackout_start + timedelta(days=i) for i in range(length))
    latest_end = blackout_start + timedelta(days=length - 1)
    # NEW-9: the re-anchor decays back toward the pre-blackout VDOT as
    # training resumes -- one full week after the blackout ends, only a
    # fraction of the immediate post-blackout detraining remains.
    week_start = latest_end + timedelta(days=7)
    vdot, note = week_builder.vdot_for_week(week_start, 45.0, blackout)
    detrained = scenarios.detrained_vdot(45.0, length)
    expected = 45.0 - (45.0 - detrained) * math.exp(
        -1.0 / DEFAULTS.plan_reanchor_recovery_tau_weeks)
    assert vdot == pytest.approx(expected)
    assert vdot < 45.0
    assert vdot > detrained  # already partially recovered, one week on
    assert note is not None and "detrained" in note


def test_vdot_for_week_recovers_to_near_original_far_after_the_blackout():
    # NEW-9: the re-anchor must not be permanent -- far enough after the
    # blackout ended (with training resumed throughout), the prescribed
    # VDOT must be back at (or very near) the pre-blackout value, and no
    # longer reported as a re-anchor at all.
    blackout_start = date(2026, 8, 3)
    length = DEFAULTS.plan_blackout_detrain_days
    blackout = frozenset(blackout_start + timedelta(days=i) for i in range(length))
    far_week_start = blackout_start + timedelta(weeks=52)
    vdot, note = week_builder.vdot_for_week(far_week_start, 45.0, blackout)
    assert vdot == pytest.approx(45.0, abs=0.01)
    assert note is None


def test_vdot_for_week_none_base_passes_through():
    week_start = date(2026, 8, 24)
    blackout = frozenset(date(2026, 8, 3) + timedelta(days=i) for i in range(10))
    vdot, note = week_builder.vdot_for_week(week_start, None, blackout)
    assert vdot is None and note is None


# --- I7: the shortfall warning must fire on BOTH branches, correctly named ---

def test_shortfall_warning_fires_when_quality_consumes_every_non_long_day():
    # 3 training days, 2 quality sessions -> long + both quality days consume
    # every available day, leaving none free to carry the rest as easy
    # volume. This branch was unreachable before I7 (gated inside `if
    # remaining_days:`, which is empty here).
    #
    # NEW-5: at 40000 m/week this same setup pushed both quality sessions'
    # combined hard volume over the 80/20 budget with no room left to
    # actually scale them down (both were already at their 60-minute
    # time-budget floor) -- correctly dropping the lower-priority one now,
    # rather than silently keeping both over budget, which frees up its day
    # and no longer exercises the "every day consumed" branch this test
    # targets. 80000 m/week keeps the same 60-minute per-day floors (so the
    # quality sessions realize the same distances) while giving the 80/20
    # budget enough headroom that neither is dropped, isolating the I7
    # branch this test is actually about.
    constraints = _constraints(days_per_week=3, preferred_days=("Tue", "Thu", "Sat"),
                               minutes_available={"Tue": 60.0, "Thu": 60.0, "Sat": 150.0})
    week = _build(volume_m=80000.0, phase=Phase("build", 4, 2), constraints=constraints)
    assert week.quality_count == 2
    assert week.volume_m < 80000.0 * (1.0 - DEFAULTS.plan_volume_tolerance_frac)
    assert any("leaving none free to carry the rest as easy volume" in w
              for w in week.warnings)


def test_shortfall_warning_names_the_time_budget_when_that_is_the_cause():
    # Remaining (non-long, non-quality) days exist, and the per-day time
    # budget -- not the long-run cap_ceiling -- is what stops the full
    # target from landing; the warning must name that real cause.
    constraints = _constraints(
        days_per_week=4, preferred_days=("Tue", "Thu", "Sat", "Sun"),
        minutes_available={"Tue": 22.0, "Thu": 22.0, "Sat": 150.0, "Sun": 22.0})
    no_quality_emphasis = {"easy": 0.40, "long": 0.20, "threshold": 0.0,
                           "intervals": 0.0, "reps": 0.0, "marathon_pace": 0.0}
    week = week_builder.build_week(
        1, Phase("base", 4, 0), 40000.0, no_quality_emphasis, constraints,
        _VDOT, _profile(), _MONDAY, frozenset())
    assert week.volume_m < 40000.0 * (1.0 - DEFAULTS.plan_volume_tolerance_frac)
    assert any("the day/time budget did not allow the full target" in w
              for w in week.warnings)


def test_shortfall_warning_names_the_cap_ceiling_when_that_is_the_cause():
    # Regression guard for the pre-existing (but previously mislabelled)
    # branch: a tiny long-run day budget forces a small cap_ceiling, so
    # filling the remaining days to their full share would make an easy day
    # longer than the long run -- that specific cause must still be named.
    constraints = _constraints(
        days_per_week=4, preferred_days=("Tue", "Thu", "Sat", "Sun"),
        minutes_available={"Tue": 20.0, "Thu": 20.0, "Sat": 20.0, "Sun": 20.0})
    week = _build(volume_m=200000.0, phase=Phase("base", 4, 1), constraints=constraints)
    assert any("would have made an easy day longer than the long run" in w
              for w in week.warnings)


def test_build_week_sessions_use_the_re_anchored_vdot():
    # The point of the re-anchor: sessions actually get built at the lower
    # VDOT, not the pre-blackout one -- prescribing easier paces.
    lowered, _ = week_builder.vdot_for_week(
        _MONDAY, _VDOT, frozenset(
            date(2026, 6, 1) + timedelta(days=i)
            for i in range(DEFAULTS.plan_blackout_detrain_days)))
    week_full = _build(vdot=_VDOT)
    week_lowered = _build(vdot=lowered)
    full_long = next(d.session for d in _sessions_of(week_full) if d.session.kind == "long")
    lowered_long = next(d.session for d in _sessions_of(week_lowered) if d.session.kind == "long")
    assert lowered_long.pace_lo_s_per_km > full_long.pace_lo_s_per_km  # slower


def test_fit_to_budget_checkpoint_pace_band_survives_a_shrink():
    # C: a checkpoint shrunk to fit a tight time budget must still be
    # bracketed around its OWN predicted pace, not silently fall back to a
    # Daniels zone once `_fit_to_budget` starts rescaling the distance.
    predicted_pace = 280.0
    pace_tolerance = 8.0
    session, warning = week_builder._fit_to_budget(
        "checkpoint", 21097.5, 60.0, _VDOT, _profile(), DEFAULTS,
        predicted_pace_s_per_km=predicted_pace,
        pace_tolerance_s_per_km=pace_tolerance)
    assert warning is not None and "shrunk" in warning
    assert session.distance_m < 21097.5  # it really did shrink
    assert session.pace_lo_s_per_km == pytest.approx(predicted_pace - pace_tolerance)
    assert session.pace_hi_s_per_km == pytest.approx(predicted_pace + pace_tolerance)
