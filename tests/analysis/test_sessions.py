import pytest

from running_analysis import sessions, zones
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS

_VDOT = 45.0


def _profile(hr_max=190.0, hr_rest=50.0):
    return AthleteProfile(hr_max=hr_max, hr_rest=hr_rest, vdot=None,
                          hr_zones={}, pace_zones={})


def test_rest_session_is_empty():
    s = sessions.build_session("rest", 0.0, _VDOT, _profile())
    assert s.distance_m == 0.0 and s.duration_s == 0.0
    assert s.segments == ()
    assert s.est_trimp == 0.0


def test_continuous_session_holds_its_target_distance():
    s = sessions.build_session("easy", 8000.0, _VDOT, _profile())
    assert s.distance_m == pytest.approx(8000.0)
    assert len(s.segments) == 1
    assert s.segments[0].role == "work"
    assert s.duration_s == pytest.approx(8000.0 / 1000.0 * ((s.pace_lo_s_per_km + s.pace_hi_s_per_km) / 2))


def test_paces_come_from_the_passed_vdot_not_the_profile():
    # a stale all-time-best profile VDOT must not leak into prescriptions
    stale = AthleteProfile(hr_max=190.0, hr_rest=50.0, vdot=60.0,
                           hr_zones={}, pace_zones={})
    current = sessions.build_session("easy", 8000.0, 45.0, stale)
    fitter = sessions.build_session("easy", 8000.0, 60.0, stale)
    assert current.pace_lo_s_per_km > fitter.pace_lo_s_per_km  # 45 VDOT is slower
    expected_lo, expected_hi = zones.pace_zones(45.0)["E"]
    assert current.pace_lo_s_per_km == pytest.approx(expected_lo)
    assert current.pace_hi_s_per_km == pytest.approx(expected_hi)


def test_zone_mapping_orders_paces_by_intensity():
    easy_lo, _ = sessions.zone_pace("easy", _VDOT)
    thr_lo, _ = sessions.zone_pace("threshold", _VDOT)
    int_lo, _ = sessions.zone_pace("intervals", _VDOT)
    rep_lo, _ = sessions.zone_pace("reps", _VDOT)
    assert easy_lo > thr_lo > int_lo > rep_lo  # sec/km: smaller is faster


def test_recovery_is_the_slow_half_of_easy():
    e_lo, e_hi = sessions.zone_pace("easy", _VDOT)
    r_lo, r_hi = sessions.zone_pace("recovery", _VDOT)
    assert r_hi == pytest.approx(e_hi)
    assert r_lo > e_lo  # recovery starts slower than easy's fast end


def test_zone_pace_is_none_without_a_vdot():
    assert sessions.zone_pace("easy", None) == (None, None)


def test_interval_session_has_warmup_reps_and_cooldown():
    s = sessions.build_session("intervals", 12000.0, _VDOT, _profile())
    roles = [seg.role for seg in s.segments]
    assert roles == ["warmup", "work", "recovery", "cooldown"]
    work = next(seg for seg in s.segments if seg.role == "work")
    assert work.reps >= 1
    assert work.duration_s == pytest.approx(DEFAULTS.plan_interval_rep_min * 60, rel=0.5)


def test_segment_distances_sum_to_the_session_distance():
    for kind in ("easy", "long", "threshold", "intervals", "reps", "marathon_pace"):
        s = sessions.build_session(kind, 12000.0, _VDOT, _profile())
        total = sum(seg.reps * seg.distance_m for seg in s.segments)
        assert total == pytest.approx(s.distance_m), kind
        durations = sum(seg.reps * seg.duration_s for seg in s.segments)
        assert durations == pytest.approx(s.duration_s), kind


def test_hr_for_pace_rises_as_pace_quickens():
    prof = _profile()
    slow = sessions.hr_for_pace(360.0, _VDOT, prof)
    fast = sessions.hr_for_pace(260.0, _VDOT, prof)
    assert prof.hr_rest <= slow < fast <= prof.hr_max


def test_hr_is_none_without_hr_profile_data():
    assert sessions.hr_for_pace(300.0, _VDOT, _profile(None, None)) is None
    s = sessions.build_session("easy", 8000.0, _VDOT, _profile(None, None))
    assert s.hr_lo is None and s.hr_hi is None
    assert s.est_trimp is None


def test_session_hr_range_is_ordered_and_rises_with_intensity():
    prof = _profile()
    easy = sessions.build_session("easy", 8000.0, _VDOT, prof)
    hard = sessions.build_session("intervals", 8000.0, _VDOT, prof)
    assert easy.hr_lo < easy.hr_hi
    assert hard.hr_hi > easy.hr_hi


def test_est_trimp_rises_with_duration_and_intensity():
    prof = _profile()
    short = sessions.build_session("easy", 5000.0, _VDOT, prof)
    long = sessions.build_session("easy", 15000.0, _VDOT, prof)
    assert long.est_trimp > short.est_trimp
    hard = sessions.build_session("threshold", 15000.0, _VDOT, prof)
    assert hard.est_trimp > long.est_trimp


def test_long_run_can_carry_a_marathon_pace_tail():
    plain = sessions.build_session("long", 20000.0, _VDOT, _profile())
    tailed = sessions.build_session("long", 20000.0, _VDOT, _profile(), mp_tail=True)
    assert len(tailed.segments) == 2
    assert tailed.segments[1].distance_m == pytest.approx(
        20000.0 * DEFAULTS.plan_long_mp_frac)
    assert tailed.distance_m == pytest.approx(plain.distance_m)
    assert tailed.duration_s < plain.duration_s  # the tail is run faster


def test_falls_back_to_a_nominal_pace_without_a_vdot():
    s = sessions.build_session("easy", 6000.0, None, _profile())
    assert s.pace_lo_s_per_km is None
    assert s.duration_s == pytest.approx(6.0 * DEFAULTS.plan_fallback_easy_pace_s_per_km)
    assert any("no pace" in n.lower() for n in s.notes)


def test_labels_describe_the_structure():
    assert "min" in sessions.build_session("intervals", 12000.0, _VDOT, _profile()).label
    assert "km" in sessions.build_session("easy", 8000.0, _VDOT, _profile()).label


def test_checkpoint_kind_falls_back_to_t_pace_without_a_predicted_pace():
    # C changed the checkpoint kind's PRIMARY pace source to the checkpoint's
    # own predicted_pace_s_per_km (design spec: checkpoint intensity is "race
    # effort", i.e. its own forecast, not a Daniels zone) -- but a bare
    # `build_session("checkpoint", ...)` call with no checkpoint context
    # available (there is none besides `week_builder._fit_to_budget`, which
    # always has one) still needs a sensible default, so it falls back to the
    # T zone this test now names explicitly as the FALLBACK, not the primary
    # behaviour.
    s = sessions.build_session("checkpoint", 10000.0, _VDOT, _profile())
    assert len(s.segments) == 1
    assert s.segments[0].role == "work"
    assert s.distance_m == pytest.approx(10000.0)
    t_lo, t_hi = zones.pace_zones(_VDOT)["T"]
    assert s.pace_lo_s_per_km == pytest.approx(t_lo)
    assert s.pace_hi_s_per_km == pytest.approx(t_hi)
    assert s.segments[0].pace_lo_s_per_km == pytest.approx(t_lo)
    assert s.segments[0].pace_hi_s_per_km == pytest.approx(t_hi)


def test_checkpoint_kind_uses_its_own_predicted_pace_band_when_given():
    # C: the checkpoint's session must be bracketed around ITS OWN predicted
    # pace (converted from a time tolerance over its own distance), not a
    # Daniels zone -- otherwise a runner following the prescribed band is
    # guaranteed to "miss" the very prediction the checkpoint exists to test.
    predicted_pace = 270.0  # 22:30 for a 5K, e.g.
    tolerance_s = 60.0      # +/- 1 minute over the checkpoint distance
    pace_tolerance = tolerance_s / (5000.0 / 1000.0)
    s = sessions.build_session(
        "checkpoint", 5000.0, _VDOT, _profile(),
        predicted_pace_s_per_km=predicted_pace,
        pace_tolerance_s_per_km=pace_tolerance)
    assert len(s.segments) == 1
    assert s.distance_m == pytest.approx(5000.0)
    assert s.pace_lo_s_per_km == pytest.approx(predicted_pace - pace_tolerance)
    assert s.pace_hi_s_per_km == pytest.approx(predicted_pace + pace_tolerance)
    # the band must bracket the prediction itself
    assert s.pace_lo_s_per_km <= predicted_pace <= s.pace_hi_s_per_km
    assert s.duration_s == pytest.approx(5000.0 / 1000.0 * predicted_pace)
    # and it must genuinely differ from the T-zone fallback -- confirming
    # the fix actually changes behaviour, not just plumbing that's never hit
    t_lo, t_hi = zones.pace_zones(_VDOT)["T"]
    assert (s.pace_lo_s_per_km, s.pace_hi_s_per_km) != pytest.approx((t_lo, t_hi))


def test_checkpoint_hr_band_stays_consistent_with_its_predicted_pace_band():
    # The HR band must invert via the existing `hr_for_pace` relation applied
    # to the SAME pace bounds the checkpoint session now uses -- not a
    # separately-sourced T-zone HR band.
    predicted_pace = 300.0
    pace_tolerance = 10.0
    profile = _profile()
    s = sessions.build_session(
        "checkpoint", 10000.0, _VDOT, profile,
        predicted_pace_s_per_km=predicted_pace,
        pace_tolerance_s_per_km=pace_tolerance)
    expected_hi = sessions.hr_for_pace(s.pace_lo_s_per_km, _VDOT, profile)
    expected_lo = sessions.hr_for_pace(s.pace_hi_s_per_km, _VDOT, profile)
    assert s.hr_hi == pytest.approx(expected_hi)
    assert s.hr_lo == pytest.approx(expected_lo)


def test_est_trimp_is_segment_weighted_not_charged_at_work_hr_throughout():
    # Regression test for the bug where a structured session's planned TRIMP
    # charged the hard work-zone HR to the warmup/recovery/cooldown too.
    prof = _profile()
    s = sessions.build_session("threshold", 12000.0, _VDOT, prof)

    # The correct value: per-segment TRIMP (own pace -> own HR bounds),
    # weighted by that segment's real time contribution, summed.
    expected = 0.0
    for seg in s.segments:
        seg_hr_hi = sessions.hr_for_pace(seg.pace_lo_s_per_km, _VDOT, prof)
        seg_hr_lo = sessions.hr_for_pace(seg.pace_hi_s_per_km, _VDOT, prof)
        expected += sessions.est_trimp(seg.reps * seg.duration_s, seg_hr_lo,
                                       seg_hr_hi, prof)
    assert s.est_trimp == pytest.approx(expected)

    # The bug's naive computation: whole-session duration at the work-zone
    # (session-level) HR band -- pins the bug shut by requiring the fixed
    # value be strictly less than this inflated one.
    naive = sessions.est_trimp(s.duration_s, s.hr_lo, s.hr_hi, prof)
    assert s.est_trimp < naive
