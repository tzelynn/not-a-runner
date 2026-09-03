"""Read/write incremental-sync watermarks in a JSON file."""

import json
import os

_ACTIVITY_KEY = 'last_activity_start'
_WELLNESS_KEY = 'last_wellness_date'


def load_state(path: str) -> dict:
    """Load the sync-state watermarks from disk.

    Args:
        path: Path to the state JSON file (``.sync_state.json``).

    Returns:
        The decoded state mapping, or an empty dict when the file does not
        exist yet (i.e. on a first run).
    """
    if not os.path.exists(path):
        return {}
    with open(path, encoding='utf-8') as fh:
        return json.load(fh)


def save_state(path: str, state: dict) -> None:
    """Write the sync-state watermarks to disk.

    Args:
        path: Path to the state JSON file (``.sync_state.json``).
        state: State mapping to serialise; written sorted and indented so
            successive runs produce readable diffs.
    """
    with open(path, 'w', encoding='utf-8') as fh:
        json.dump(state, fh, indent=2, sort_keys=True)


def get_last_activity_start(state: dict) -> str | None:
    """Return the local start timestamp of the newest exported activity.

    Args:
        state: State mapping from :func:`load_state`.

    Returns:
        An ISO-8601 local timestamp string, or ``None`` if no activity has
        been exported yet.
    """
    return state.get(_ACTIVITY_KEY)


def get_last_wellness_date(state: dict) -> str | None:
    """Return the last fully synced wellness day.

    Args:
        state: State mapping from :func:`load_state`.

    Returns:
        An ISO-8601 date string (``YYYY-MM-DD``), or ``None`` if no wellness
        day has been exported yet.
    """
    return state.get(_WELLNESS_KEY)


def set_last_activity_start(state: dict, value: str) -> None:
    """Advance the activity watermark in place.

    Args:
        state: State mapping to mutate.
        value: Local start timestamp of the activity just exported.
    """
    state[_ACTIVITY_KEY] = value


def set_last_wellness_date(state: dict, value: str) -> None:
    """Advance the wellness watermark in place.

    Args:
        state: State mapping to mutate.
        value: ISO-8601 date of the wellness day just exported. Only pass a
            completed day; today is deliberately left unmarked so it is
            re-fetched next run.
    """
    state[_WELLNESS_KEY] = value
