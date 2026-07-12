"""Read/write incremental-sync watermarks in a JSON file."""
import json
import os

_ACTIVITY_KEY = "last_activity_start"
_WELLNESS_KEY = "last_wellness_date"


def load_state(path: str) -> dict:
    if not os.path.exists(path):
        return {}
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def save_state(path: str, state: dict) -> None:
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(state, fh, indent=2, sort_keys=True)


def get_last_activity_start(state: dict) -> str | None:
    return state.get(_ACTIVITY_KEY)


def get_last_wellness_date(state: dict) -> str | None:
    return state.get(_WELLNESS_KEY)


def set_last_activity_start(state: dict, value: str) -> None:
    state[_ACTIVITY_KEY] = value


def set_last_wellness_date(state: dict, value: str) -> None:
    state[_WELLNESS_KEY] = value
