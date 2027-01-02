"""Where the app keeps its settings and its data, and what those settings are.

Everything the app owns lives under one directory (``~/.not-a-runner`` by
default) so that "delete my data" is a single, auditable operation. Nothing is
written anywhere else, and no path is ever derived from a request.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, replace
from pathlib import Path

APP_DIR_ENV = 'NOT_A_RUNNER_HOME'
DEFAULT_APP_DIR = Path.home() / '.not-a-runner'
SETTINGS_NAME = 'settings.json'
STATE_NAME = 'sync_state.json'
RACE_NAME = 'race.json'
WEEK_DAYS_NAME = 'week_days.json'
BREAKS_NAME = 'breaks.json'

#: Weekday names as the settings store them, Monday first.
WEEKDAYS = ('Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun')

#: What a threshold heart rate can plausibly be, in bpm.
THRESHOLD_HR_RANGE = (100, 220)


def app_dir() -> Path:
    """Return the directory holding settings, sync state and (by default) data.

    Returns:
        ``$NOT_A_RUNNER_HOME`` when set, otherwise ``~/.not-a-runner``. The
        environment override exists so tests -- and anyone keeping the app on
        an encrypted volume -- can relocate every byte the app writes.
    """
    return Path(os.environ.get(APP_DIR_ENV) or DEFAULT_APP_DIR).expanduser()


def settings_path() -> Path:
    """Return the path of the settings JSON file."""
    return app_dir() / SETTINGS_NAME


def state_path() -> Path:
    """Return the path of the incremental-sync watermark file."""
    return app_dir() / STATE_NAME


def race_path() -> Path:
    """Return the path of the last-submitted race inputs."""
    return app_dir() / RACE_NAME


def breaks_path() -> Path:
    """Return the path of the declared breaks from running."""
    return app_dir() / BREAKS_NAME


def week_days_path() -> Path:
    """Return the path of the run days chosen for one week only."""
    return app_dir() / WEEK_DAYS_NAME


@dataclass(frozen=True)
class Settings:
    """The user's choices, none of which are science constants.

    Attributes:
        data_dir: Directory holding the export CSVs. Reports are written to
            ``data_dir/analysis``.
        age: Age in years, or ``None``. Unlocks the age-banded reference
            distributions and the Tanaka HRmax fallback.
        sex: ``'M'`` or ``'F'``; selects the TRIMP coefficients and the
            reference distributions.
        email: Garmin account e-mail, when the password is held in the OS
            keychain. Never a password -- see :mod:`runner_app.secrets`.
        run_days: The weekdays the user chose to run on (``'Tue'`` ...), or
            ``None`` to place the week on the days they habitually run.
        long_run_day: The weekday chosen for the long run, or ``None``.
        threshold_hr: Tested threshold heart rate in bpm, or ``None`` to
            estimate the heart-rate zones from max and resting heart rate.
    """

    data_dir: str
    age: int | None = None
    sex: str = 'M'
    email: str | None = None
    run_days: tuple[str, ...] | None = None
    long_run_day: str | None = None
    threshold_hr: int | None = None

    @property
    def data_path(self) -> Path:
        """The data directory as a :class:`~pathlib.Path`."""
        return Path(self.data_dir).expanduser()

    @property
    def out_path(self) -> Path:
        """The directory the reports are written into."""
        return self.data_path / 'analysis'


def _default_data_dir() -> Path:
    """Pick the data directory for a first run.

    Adopts a ``data/`` directory in the working directory when it already
    holds an export, so someone who has been running the CLI in a checkout
    keeps their history; otherwise the app's own directory is used.

    Returns:
        The directory to seed :attr:`Settings.data_dir` with.
    """
    local = Path.cwd() / 'data'
    if (local / 'activities.csv').is_file():
        return local
    return app_dir() / 'data'


def load_settings() -> Settings:
    """Read the settings file, falling back to defaults for a first run.

    Unreadable or partial settings degrade to the defaults rather than
    raising: the app must still start so the user can fix them in the UI.

    Returns:
        The stored settings, with unknown keys dropped.
    """
    path = settings_path()
    raw: dict = {}
    if path.is_file():
        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
        except OSError, ValueError:
            raw = {}
    if not isinstance(raw, dict):
        raw = {}
    fields = set(Settings.__dataclass_fields__)
    known = {k: v for k, v in raw.items() if k in fields}
    known.setdefault('data_dir', str(_default_data_dir()))
    settings = Settings(**known)
    return normalise(settings)


def normalise_weekday(value) -> str | None:
    """``'tuesday'`` / ``'TUE'`` -> ``'Tue'``, or ``None`` when unrecognised."""
    key = str(value or '').strip()[:3].title()
    return key if key in WEEKDAYS else None


def normalise_run_days(values) -> tuple[str, ...] | None:
    """Clean a list of weekdays into canonical order, or ``None`` for habit."""
    if not values or isinstance(values, str):
        return None
    days = {normalise_weekday(v) for v in values}
    days.discard(None)
    return tuple(d for d in WEEKDAYS if d in days) or None


def normalise_threshold_hr(value) -> int | None:
    """A threshold heart rate in whole bpm, or ``None`` when implausible."""
    try:
        bpm = int(value)
    except TypeError, ValueError, OverflowError:
        return None
    return bpm if THRESHOLD_HR_RANGE[0] <= bpm <= THRESHOLD_HR_RANGE[1] else None


def normalise(settings: Settings) -> Settings:
    """Return ``settings`` with out-of-range values brought back in range.

    Args:
        settings: The settings to check.

    Returns:
        The same settings with ``sex`` upper-cased to ``'M'``/``'F'``, an
        implausible ``age`` dropped to ``None``, run days in canonical
        weekday order, and a long-run day that is not a run day dropped.
    """
    sex = (settings.sex or 'M').upper()
    if sex not in ('M', 'F'):
        sex = 'M'
    age = settings.age
    if age is not None and not (10 <= int(age) <= 100):
        age = None
    email = (settings.email or '').strip() or None
    run_days = normalise_run_days(settings.run_days)
    long_day = normalise_weekday(settings.long_run_day)
    if run_days is None or long_day not in run_days:
        long_day = None
    return replace(
        settings,
        sex=sex,
        age=None if age is None else int(age),
        email=email,
        run_days=run_days,
        long_run_day=long_day,
        threshold_hr=normalise_threshold_hr(settings.threshold_hr),
    )


def save_settings(settings: Settings) -> Settings:
    """Write ``settings`` to disk, creating the app directory if needed.

    Args:
        settings: The settings to persist.

    Returns:
        The normalised settings that were written.
    """
    settings = normalise(settings)
    app_dir().mkdir(parents=True, exist_ok=True)
    settings_path().write_text(
        json.dumps(asdict(settings), indent=2, sort_keys=True), encoding='utf-8'
    )
    return settings
