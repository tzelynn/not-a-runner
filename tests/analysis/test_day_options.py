import pytest

from running_analysis import day_options, sessions
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS
from running_analysis.readiness import Readiness
from running_analysis.week_builder import PlannedDay

_VDOT = 45.0


def _profile():
    return AthleteProfile(hr_max=190.0, hr_rest=50.0, vdot=None,
                          hr_zones={}, pace_zones={})


def _day(kind="intervals", target_m=10000.0):
    session = sessions.build_session(kind, target_m, _VDOT, _profile())
    return PlannedDay("2026-07-28", "Tue", session, False)


def _readiness(band="amber", score=0.5):
    return Readiness(score, band, (), "default", ())


def _opts(kind="intervals", band="amber"):
    return day_options.options_for(_day(kind), _readiness(band), _VDOT, _profile())


def test_intensity_steps_move_in_the_right_direction():
    assert day_options.easier_kind("intervals") == "threshold"
    assert day_options.harder_kind("threshold") == "intervals"
    assert day_options.easier_kind("recovery") == "recovery"   # already the floor
    assert day_options.harder_kind("reps") == "reps"           # already the ceiling


def test_always_offers_at_least_two_options_with_unique_letters():
    for band in ("green", "amber", "red", "unknown"):
        opts = _opts(band=band)
        assert len(opts) >= 2
        letters = [o.letter for o in opts]
        assert letters == sorted(set(letters))


def test_exactly_one_option_is_recommended():
    for band in ("green", "amber", "red", "unknown"):
        for kind in ("intervals", "easy", "long", "recovery"):
            opts = day_options.options_for(_day(kind), _readiness(band), _VDOT, _profile())
            assert sum(o.recommended for o in opts) == 1, (band, kind)


def test_green_offers_a_harder_option_and_recommends_as_planned():
    opts = _opts(band="green")
    kinds = [o.session.kind for o in opts]
    assert "reps" in kinds  # one step harder than intervals
    recommended = next(o for o in opts if o.recommended)
    assert recommended.session.kind == "intervals"


def test_amber_offers_no_harder_option():
    opts = _opts(band="amber")
    assert all(o.session.kind != "reps" for o in opts)
    assert next(o for o in opts if o.recommended).session.kind == "intervals"


def test_red_recommends_the_easier_option_on_a_quality_day():
    opts = _opts(band="red")
    recommended = next(o for o in opts if o.recommended)
    assert recommended.session.kind == "threshold"  # stepped down from intervals
    assert "readiness" in recommended.rationale.lower()


def test_red_offers_rest_when_the_day_was_already_easy():
    opts = day_options.options_for(_day("easy"), _readiness("red"), _VDOT, _profile())
    kinds = [o.session.kind for o in opts]
    assert "rest" in kinds
    assert next(o for o in opts if o.recommended).session.kind in ("rest", "recovery")


def test_easier_option_reduces_volume():
    opts = _opts(band="amber")
    planned = next(o for o in opts if o.session.kind == "intervals")
    easier = next(o for o in opts if o.session.kind == "threshold")
    assert easier.session.distance_m < planned.session.distance_m
    assert easier.session.distance_m == pytest.approx(
        planned.session.distance_m * DEFAULTS.plan_easier_volume_frac, rel=0.15)


def test_harder_option_increases_volume_when_the_kind_cannot_step_up():
    day = _day("reps", 8000.0)
    opts = day_options.options_for(day, _readiness("green"), _VDOT, _profile())
    harder = max(opts, key=lambda o: o.session.distance_m)
    assert harder.session.distance_m > day.session.distance_m


def test_unknown_readiness_notes_the_missing_data():
    opts = _opts(band="unknown")
    recommended = next(o for o in opts if o.recommended)
    assert "no wellness" in recommended.rationale.lower()


def test_a_rest_day_yields_a_single_rest_option():
    rest_day = PlannedDay("2026-07-29", "Wed", None, False)
    opts = day_options.options_for(rest_day, _readiness("green"), _VDOT, _profile())
    assert len(opts) == 1
    assert opts[0].session.kind == "rest"
    assert opts[0].recommended


def test_blackout_day_yields_a_single_rest_option():
    blackout = PlannedDay("2026-07-29", "Wed", None, True)
    opts = day_options.options_for(blackout, _readiness("green"), _VDOT, _profile())
    assert len(opts) == 1
    assert "no running" in opts[0].rationale.lower()
