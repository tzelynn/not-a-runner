import os
from garmin_export import state


def test_load_missing_returns_empty(tmp_path):
    assert state.load_state(str(tmp_path / "nope.json")) == {}


def test_save_then_load_roundtrip(tmp_path):
    p = str(tmp_path / "s.json")
    state.save_state(p, {"last_wellness_date": "2026-01-01"})
    assert state.load_state(p) == {"last_wellness_date": "2026-01-01"}


def test_getters_default_none():
    assert state.get_last_activity_start({}) is None
    assert state.get_last_wellness_date({}) is None


def test_setters_and_getters():
    s = {}
    state.set_last_activity_start(s, "2026-01-02T06:00:00")
    state.set_last_wellness_date(s, "2026-01-02")
    assert state.get_last_activity_start(s) == "2026-01-02T06:00:00"
    assert state.get_last_wellness_date(s) == "2026-01-02"
