"""The work the app does, and the dashboards it reads back.

This is the only module that reaches into ``garmin_export`` and
``running_analysis``. It calls their public orchestration functions and
nothing else, so the two packages stay unaware of the app -- and of each
other. The CSV directory remains the interface between them.

There is no Analyse button. The dashboard is rebuilt by the sync that brought
new data (one job: pull, analyse, re-project the saved race) and, failing
that, whenever :func:`dashboard` finds its payload older than what it was
built from.
"""

from __future__ import annotations

import csv
import json
import shutil
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime
from importlib import resources
from pathlib import Path

from runner_app import credentials as creds
from runner_app import paths
from runner_app.paths import Settings

#: The two payloads the analysis writes, keyed by the name the app uses.
PAYLOADS = {
    'dashboard': 'dashboard.json',
    'race': 'race_dashboard.json',
}

#: Race distances the UI offers, in metres, with how to print them.
DISTANCES = {
    '5k': (5000.0, '5 km'),
    '10k': (10000.0, '10 km'),
    'half': (21097.5, 'half marathon'),
    'marathon': (42195.0, 'marathon'),
}

#: The export CSVs whose change makes a dashboard stale.
_INPUTS = ('activities.csv', 'wellness_daily.csv')


def _config(settings: Settings):
    """Build an `AnalysisConfig` from the user's settings.

    Args:
        settings: The app settings holding age and sex.

    Returns:
        A config with `age` and `sex` replaced and every science constant
        left at its published default.
    """
    from running_analysis.config import DEFAULTS

    return replace(DEFAULTS, age=settings.age, sex=settings.sex)


def _stage(log: Callable[[str], None], message: str) -> None:
    """Log ``message`` as the job's current stage, for the progress pill."""
    getattr(log, 'stage', log)(message)


# --- jobs ------------------------------------------------------------------


class NoCredentials(RuntimeError):
    """A sign-in was needed and no Garmin account is configured."""


def _race_target(params: dict | None):
    """The saved race as the analysis takes it, or ``None`` without a usable one."""
    from running_analysis.block import RaceTarget

    if params is None:
        return None
    try:
        parsed = parse_race_params(params)
    except ValueError:
        return None
    return RaceTarget(
        date=parsed['race_date'],
        distance_m=parsed['distance_m'],
        label=parsed['distance_label'],
        windows=tuple(parsed['windows']),
    )


def _analyse(settings: Settings, log: Callable[[str], None]) -> dict:
    """Run the analysis and return the few numbers the job log reports."""
    from running_analysis.cli import run_analysis

    settings.out_path.mkdir(parents=True, exist_ok=True)
    params = load_race_params()
    payload = run_analysis(
        settings.data_path,
        settings.out_path,
        today=date.today().isoformat(),
        logger=log,
        cfg=_config(settings),
        run_days=list(settings.run_days) if settings.run_days else None,
        long_run_day=settings.long_run_day,
        race=_race_target(params),
        race_inputs=params,
    )
    week = payload.get('week') or {}
    return {**payload['summary'], 'headline': week.get('headline')}


def _project(settings: Settings, params: dict, log: Callable[[str], None]) -> dict:
    """Project the race and return its summary."""
    from running_analysis.cli import run_race

    settings.out_path.mkdir(parents=True, exist_ok=True)
    parsed = parse_race_params(params)
    log(f'Projecting a {parsed["distance_label"]} on {parsed["race_date"]}.')
    payload = run_race(
        settings.data_path,
        settings.out_path,
        race_date=parsed['race_date'],
        distance_m=parsed['distance_m'],
        distance_label=parsed['distance_label'],
        goal_s=parsed['goal_s'],
        temp_c=parsed['temp_c'],
        windows=parsed['windows'],
        today=date.today().isoformat(),
        logger=log,
        cfg=_config(settings),
        inputs=params,
    )
    summary = payload['summary']
    if summary.get('refused'):
        log(summary['refused'])
    return dict(summary)


def sync(settings: Settings, mfa_prompt: Callable[[str], str]) -> Callable:
    """Return a task that pulls new data, then rebuilds every dashboard.

    One job, so nothing can interleave between the pull and the analysis, and
    it keeps the ``sync`` kind so the multi-factor gate and its displacement
    rule apply exactly as before. A pull that fails part-way still analyses
    what is on disk, and says so; a code prompt that was abandoned does not,
    because a displacing job is about to run.

    Args:
        settings: Where to write, and which account to use.
        mfa_prompt: Blocking callable returning the multi-factor code.

    Returns:
        A callable taking a logger and returning the run's summary.

    Raises:
        RuntimeError: If no credentials are configured. Raised when the task
            runs, not when it is built, so the message reaches the job log.
    """

    def task(log: Callable[[str], None]) -> dict:
        from garmin_export import auth
        from garmin_export.cli import run_pull
        from runner_app.jobs import MfaAbandoned

        def sign_in() -> tuple[str, str]:
            # reached only when the cached session no longer works, which is
            # what keeps the keychain dialog to a real sign-in
            pair = creds.load(settings.email)
            if not pair.complete:
                raise NoCredentials(
                    'No Garmin credentials are configured. Add them under '
                    'Settings; the password goes to your OS keychain.'
                )
            log(f'Signing in as {pair.email} (credentials from the {pair.source}).')
            return pair.email, pair.password

        result: dict = {'pull': None, 'pull_error': None}
        _stage(log, 'Signing in to Garmin…')
        try:
            client = auth.get_client(mfa_prompt=mfa_prompt, credentials=sign_in)
            _stage(log, 'Fetching new runs…')
            data_dir = settings.data_path
            data_dir.mkdir(parents=True, exist_ok=True)
            summary = run_pull(
                client,
                str(data_dir),
                str(paths.state_path()),
                date.today().isoformat(),
                logger=log,
            )
            log(
                f'Pulled {summary["activities"]} activities, '
                f'{summary["streams"]} streams, '
                f'{summary["wellness_days"]} wellness days, '
                f'{summary["errors"]} errors.'
            )
            result['pull'] = dict(summary)
        except MfaAbandoned, NoCredentials:
            raise
        except Exception as exc:  # noqa: BLE001 - analyse what is on disk anyway
            result['pull_error'] = f'{type(exc).__name__}: {exc}'
            log(f'The pull failed ({exc}); updating from the data already on disk.')

        if not (settings.data_path / 'activities.csv').is_file():
            if result['pull_error']:
                raise RuntimeError(result['pull_error'])
            return result
        _stage(log, 'Reading your runs…')
        result['analysis'] = _analyse(settings, log)
        params = load_race_params()
        if params is not None:
            _stage(log, 'Updating race projection…')
            try:
                result['race'] = _project(settings, params, log)
            except ValueError as exc:
                log(f'The saved race could not be projected: {exc}')
        _stage(log, 'Done')
        return result

    return task


def analyze(settings: Settings) -> Callable:
    """Return a task that rebuilds ``dashboard.json`` from the CSVs on disk.

    Args:
        settings: Where the CSVs are, and the age/sex/run days to build for.

    Returns:
        A callable taking a logger and returning the analysis summary.
    """

    def task(log: Callable[[str], None]) -> dict:
        _stage(log, 'Reading your runs…')
        return _analyse(settings, log)

    return task


def race(settings: Settings, params: dict) -> Callable:
    """Return a task that projects a race and writes ``race_dashboard.json``.

    Args:
        settings: Where the CSVs are, and the age/sex to project for.
        params: The race form as submitted, already checked by
            :func:`parse_race_params` and saved by :func:`save_race_params`.

    Returns:
        A callable taking a logger and returning the race summary.
    """

    def task(log: Callable[[str], None]) -> dict:
        _stage(log, 'Updating race projection…')
        return _project(settings, params, log)

    return task


# --- the saved race --------------------------------------------------------

#: The race-form fields that are persisted. Nothing else from a request body
#: is written to disk.
_RACE_FIELDS = ('race_date', 'distance', 'goal_time', 'goal_pace', 'temp_c')


def save_race_params(payload: dict) -> dict:
    """Validate the race form and store it as the race to keep projecting.

    Args:
        payload: The race form's JSON body.

    Returns:
        The stored inputs.

    Raises:
        ValueError: If :func:`parse_race_params` rejects the inputs.
    """
    parse_race_params(payload)
    stored = {key: payload.get(key) for key in _RACE_FIELDS}
    stored['unavailable'] = [
        {k: entry.get(k) for k in ('start', 'end', 'retained')}
        for entry in payload.get('unavailable') or []
        if isinstance(entry, dict)
    ]
    path = paths.race_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(stored, indent=2), encoding='utf-8')
    return stored


def load_race_params() -> dict | None:
    """Return the saved race inputs, or ``None`` when no race is saved."""
    path = paths.race_path()
    if not path.is_file():
        return None
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
    except OSError, ValueError:
        return None
    return raw if isinstance(raw, dict) else None


def clear_race(settings: Settings) -> bool:
    """Forget the saved race and its dashboard.

    Returns:
        Whether there was a race to forget.
    """
    removed = False
    for path in (paths.race_path(), settings.out_path / PAYLOADS['race']):
        if path.is_file():
            path.unlink()
            removed = True
    return removed


# --- request parsing -------------------------------------------------------


def parse_duration(text: str | None) -> float | None:
    """Parse ``h:mm:ss`` or ``mm:ss`` into seconds.

    Args:
        text: The duration as typed, or ``None``/blank for no value.

    Returns:
        The duration in seconds, or ``None`` when nothing was given.

    Raises:
        ValueError: If the text is not a colon-separated duration.
    """
    text = (text or '').strip()
    if not text:
        return None
    parts = text.split(':')
    if not 1 <= len(parts) <= 3 or not all(p.strip().isdigit() for p in parts):
        raise ValueError(f'{text!r} is not a time. Use h:mm:ss or mm:ss.')
    total = 0.0
    for part in parts:
        total = total * 60 + int(part)
    return total


def parse_race_params(payload: dict) -> dict:
    """Validate the race form and return the arguments ``run_race`` wants.

    Args:
        payload: The JSON body from the race form.

    Returns:
        A mapping with ``race_date``, ``distance_m``, ``distance_label``,
        ``goal_s``, ``temp_c`` and ``windows``.

    Raises:
        ValueError: With a message meant for the user, if anything is
            missing, unparseable or out of range.
    """
    from running_analysis.raceplan import Window

    raw_date = (payload.get('race_date') or '').strip()
    if not raw_date:
        raise ValueError('Pick a race date.')
    try:
        race_date = date.fromisoformat(raw_date)
    except ValueError as exc:
        raise ValueError(f'Unreadable race date {raw_date!r}. Use YYYY-MM-DD.') from exc

    key = (payload.get('distance') or '').strip().lower()
    if key not in DISTANCES:
        raise ValueError(f'Pick a distance: {", ".join(DISTANCES)}.')
    distance_m, distance_label = DISTANCES[key]

    goal_s = parse_duration(payload.get('goal_time'))
    goal_pace_s = parse_duration(payload.get('goal_pace'))
    if goal_s is not None and goal_pace_s is not None:
        raise ValueError('Give a goal time or a goal pace, not both.')
    if goal_pace_s is not None:
        goal_s = goal_pace_s * (distance_m / 1000.0)

    temp_raw = payload.get('temp_c')
    temp_c = None
    if temp_raw not in (None, ''):
        try:
            temp_c = float(temp_raw)
        except (TypeError, ValueError) as exc:
            raise ValueError('Race-day temperature must be a number.') from exc

    windows = []
    for entry in payload.get('unavailable') or []:
        start_raw = (entry.get('start') or '').strip()
        end_raw = (entry.get('end') or '').strip() or start_raw
        if not start_raw:
            continue
        try:
            start = date.fromisoformat(start_raw)
            end = date.fromisoformat(end_raw)
        except ValueError as exc:
            raise ValueError(
                f'Unreadable date in the time-away period {start_raw!r}.'
            ) from exc
        if end < start:
            raise ValueError('A time-away period cannot end before it starts.')
        try:
            retained = float(entry.get('retained') or 0.0)
        except (TypeError, ValueError) as exc:
            raise ValueError('Retained volume must be a fraction from 0 to 1.') from exc
        if not 0.0 <= retained <= 1.0:
            raise ValueError('Retained volume must be a fraction from 0 to 1.')
        windows.append(Window(start=start, end=end, retained=retained))

    return {
        'race_date': race_date,
        'distance_m': distance_m,
        'distance_label': distance_label,
        'goal_s': goal_s,
        'temp_c': temp_c,
        'windows': windows,
    }


# --- what the dashboard shows ----------------------------------------------


def _csv_summary(path: Path, date_column: str) -> dict:
    """Count the rows of a CSV and find the newest value of one column.

    Reads with the stdlib reader rather than pandas: this runs on every
    status poll and only needs two numbers.

    Args:
        path: The CSV to read.
        date_column: Column holding the timestamp to take the maximum of.

    Returns:
        A mapping with ``exists``, ``rows`` and ``latest``.
    """
    if not path.is_file():
        return {'exists': False, 'rows': 0, 'latest': None}
    rows = 0
    latest = None
    try:
        with path.open(encoding='utf-8', newline='') as fh:
            for row in csv.DictReader(fh):
                rows += 1
                value = (row.get(date_column) or '').strip()
                if value and (latest is None or value > latest):
                    latest = value
    except OSError:
        return {'exists': True, 'rows': 0, 'latest': None}
    return {'exists': True, 'rows': rows, 'latest': latest}


def data_summary(settings: Settings) -> dict:
    """Describe what has been exported, for Settings and the onboarding card.

    Args:
        settings: Where to look.

    Returns:
        A JSON-safe mapping covering the export and the stream files.
    """
    data_dir = settings.data_path
    streams = data_dir / 'activity_streams'
    stream_count = len(list(streams.glob('*.csv'))) if streams.is_dir() else 0
    return {
        'data_dir': str(data_dir),
        'out_dir': str(settings.out_path),
        'activities': _csv_summary(data_dir / 'activities.csv', 'start_time_local'),
        'wellness': _csv_summary(data_dir / 'wellness_daily.csv', 'date'),
        'streams': stream_count,
    }


def has_data(settings: Settings) -> bool:
    """Whether there is an export on disk to build a dashboard from."""
    return (settings.data_path / 'activities.csv').is_file()


def _mtime(path: Path) -> float:
    """A file's modification time, or 0 when it is not there."""
    try:
        return path.stat().st_mtime
    except OSError:
        return 0.0


def _read_payload(path: Path) -> dict | None:
    """Read one payload file, or ``None`` when this build cannot draw it.

    That is a missing or unreadable file, and equally one with another
    ``schema_version``: the renderer reads fields an older payload does not
    have, and would throw before it started waiting for the rebuild.
    """
    from running_analysis.dashboard import SCHEMA_VERSION

    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
    except OSError, ValueError:
        return None
    if not isinstance(raw, dict) or raw.get('schema_version') != SCHEMA_VERSION:
        return None
    return raw


def _stale(payload: dict | None, path: Path, inputs: list[Path]) -> bool:
    """Whether a payload must be rebuilt before it is trusted.

    It is stale when there is none this build can read (``_read_payload``),
    when it was built for another day (the week strip and "today" move), or
    when any input changed after it was written.
    """
    if payload is None:
        return True
    # the week is built towards the saved race; compared by content, because
    # forgetting a race deletes its file and leaves no newer mtime behind
    if payload.get('kind') == 'dashboard' and (
        payload.get('race_inputs') != load_race_params()
    ):
        return True
    if payload.get('kind') == 'dashboard' and payload.get('today') != (
        date.today().isoformat()
    ):
        return True
    written = _mtime(path)
    return any(_mtime(p) > written for p in inputs)


def _inputs(settings: Settings) -> list[Path]:
    """The files a dashboard is built from: the export and the settings."""
    data = settings.data_path
    return [data / name for name in _INPUTS] + [
        data / 'activity_streams',
        paths.settings_path(),
    ]


def input_signature(settings: Settings, kind: str) -> tuple:
    """What a rebuild of ``kind`` would be built from, as modification times.

    Two equal signatures mean nothing a rebuild reads has changed, so a
    rebuild that failed would fail again.
    """
    inputs = [*_inputs(settings), paths.race_path()]
    return (date.today().isoformat(), *(_mtime(p) for p in inputs))


def dashboard(settings: Settings) -> tuple[dict | None, bool]:
    """Read ``dashboard.json`` and say whether it needs rebuilding.

    Args:
        settings: Where the payload and its inputs live.

    Returns:
        ``(payload, stale)``. The payload is ``None`` when none was ever
        written, or another schema version was. A stale one is still
        returned, so the page can show it dimmed while the rebuild runs.
    """
    path = settings.out_path / PAYLOADS['dashboard']
    payload = _read_payload(path)
    return payload, has_data(settings) and _stale(payload, path, _inputs(settings))


def race_dashboard(settings: Settings) -> tuple[dict | None, bool]:
    """Read ``race_dashboard.json`` and say whether it needs re-projecting.

    Args:
        settings: Where the payload and its inputs live.

    Returns:
        ``(payload, stale)``. Never stale when no race is saved: there is
        nothing to project.
    """
    path = settings.out_path / PAYLOADS['race']
    payload = _read_payload(path)
    if load_race_params() is None or not has_data(settings):
        return payload, False
    inputs = [*_inputs(settings), paths.race_path()]
    return payload, _stale(payload, path, inputs)


# --- the HTML export --------------------------------------------------------

#: The page files an export inlines. ``app.js`` is never among them: it is
#: the only file that ever holds the session token.
EXPORT_FILES = ('app.css', 'charts.js', 'render.js')


def web_file(name: str) -> str:
    """Read one of the page's files from the package's ``web/`` directory.

    Args:
        name: A file name under ``runner_app/web``.

    Returns:
        Its text.
    """
    return resources.files('runner_app').joinpath('web', name).read_text('utf-8')


def _inline_json(payload: dict | None) -> str:
    """Serialise a payload so it cannot close the script element holding it."""
    text = json.dumps(payload, allow_nan=False)
    # `<` only ever occurs inside JSON strings, where \u003c means the same
    return text.replace('<', '\\u003c')


def export_html(settings: Settings, dest_dir: Path | None = None) -> Path:
    """Write the dashboards as one self-contained, offline HTML file.

    A snapshot built from the files the app serves rather than by a second
    renderer: the stylesheet, ``charts.js`` and the pure ``render.js`` inlined,
    with the payloads beside them as JSON. ``app.js`` is never included, so no
    session token can reach the file, and nothing in it makes a request.

    Args:
        settings: Where the payloads are.
        dest_dir: Directory to write into; ``~/Downloads`` by default.

    Returns:
        The written file.

    Raises:
        FileNotFoundError: If no dashboard has been built yet.
    """
    board = _read_payload(settings.out_path / PAYLOADS['dashboard'])
    if board is None:
        raise FileNotFoundError('There is no dashboard to export yet. Sync first.')
    race_board = _read_payload(settings.out_path / PAYLOADS['race'])
    css, charts, render = (web_file(name) for name in EXPORT_FILES)
    stamp = datetime.now().strftime('%Y-%m-%d')
    page = (
        '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f'<title>not a runner — {stamp}</title>\n<style>{css}</style>\n'
        '</head>\n<body class="export">\n<div id="app"></div>\n'
        '<script type="application/json" id="payload">'
        f'{_inline_json(board)}</script>\n'
        '<script type="application/json" id="race-payload">'
        f'{_inline_json(race_board)}</script>\n'
        f'<script>{charts}</script>\n<script>{render}</script>\n'
        '<script>NAR.mountExport();</script>\n</body>\n</html>\n'
    )
    dest_dir = dest_dir or Path.home() / 'Downloads'
    dest_dir.mkdir(parents=True, exist_ok=True)
    path = dest_dir / f'not-a-runner-{stamp}.html'
    path.write_text(page, encoding='utf-8')
    return path


# --- data custody ----------------------------------------------------------


def erase(settings: Settings, *, forget_credentials: bool = True) -> dict:
    """Delete everything this app stores on the machine.

    Removes the export directory (and the dashboards inside it), the sync
    watermarks, the saved race, the cached Garmin OAuth tokens and -- unless
    asked otherwise -- the keychain entry. Nothing is sent anywhere; nothing
    is kept back. Files the user exported on purpose are theirs and stay.

    Args:
        settings: Which data directory to remove.
        forget_credentials: Whether to drop the keychain entry too.

    Returns:
        A mapping naming what was removed, under ``removed``, and what could
        not be, under ``failed``.
    """
    from garmin_export.auth import TOKEN_DIR

    removed: list[str] = []
    failed: list[str] = []
    targets = [
        settings.data_path,
        paths.state_path(),
        paths.race_path(),
        Path(TOKEN_DIR).expanduser(),
    ]
    for target in targets:
        try:
            if target.is_dir():
                shutil.rmtree(target)
                removed.append(str(target))
            elif target.exists():
                target.unlink()
                removed.append(str(target))
        except OSError as exc:
            failed.append(f'{target}: {exc}')
    if forget_credentials and creds.clear(settings.email):
        removed.append('the Garmin password in your OS keychain')
    return {'removed': removed, 'failed': failed}


def archive(settings: Settings, dest_dir: Path) -> Path:
    """Write a zip of everything the app holds, for the user to keep or move.

    Args:
        settings: Which data directory to archive.
        dest_dir: Directory to write the archive into.

    Returns:
        The path of the written zip.

    Raises:
        FileNotFoundError: If there is no data directory to archive.
    """
    data_dir = settings.data_path
    if not data_dir.is_dir():
        raise FileNotFoundError(f'There is nothing at {data_dir} to export.')
    dest_dir.mkdir(parents=True, exist_ok=True)
    stem = dest_dir / f'not-a-runner-{date.today().isoformat()}'
    return Path(shutil.make_archive(str(stem), 'zip', root_dir=str(data_dir)))
