"""The work the buttons do, and the summary the dashboard reads.

This is the only module that reaches into ``garmin_export`` and
``running_analysis``. It calls their public orchestration functions and
nothing else, so the two packages stay unaware of the app -- and of each
other. The CSV directory remains the interface between them.
"""

from __future__ import annotations

import csv
import shutil
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

from runner_app import credentials as creds
from runner_app import paths
from runner_app.paths import Settings

#: The report files the UI offers to open, keyed by the name it uses for them.
REPORTS = {
    'analysis': ('report.html', 'report.md'),
    'race': ('race_report.html', 'race_report.md'),
}

#: Race distances the UI offers, in metres, with how to print them.
DISTANCES = {
    '5k': (5000.0, '5 km'),
    '10k': (10000.0, '10 km'),
    'half': (21097.5, 'half marathon'),
    'marathon': (42195.0, 'marathon'),
}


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


# --- jobs ------------------------------------------------------------------


def sync(settings: Settings, mfa_prompt: Callable[[str], str]) -> Callable:
    """Return a task that pulls new Garmin data into the CSVs.

    Args:
        settings: Where to write, and which account to use.
        mfa_prompt: Blocking callable returning the multi-factor code.

    Returns:
        A callable taking a logger and returning the pull summary.

    Raises:
        RuntimeError: If no credentials are configured. Raised when the task
            runs, not when it is built, so the message reaches the job log.
    """

    def task(log: Callable[[str], None]) -> dict:
        from garmin_export import auth
        from garmin_export.cli import run_pull

        pair = creds.load()
        if not pair.complete:
            raise RuntimeError(
                'No Garmin credentials are configured. Add them under '
                'Settings; the password goes to your OS keychain.'
            )
        log(f'Signing in as {pair.email} (credentials from the {pair.source}).')
        client = auth.get_client(mfa_prompt=mfa_prompt)
        log('Signed in. Pulling everything newer than the last sync.')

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
            f'Done: {summary["activities"]} activities, '
            f'{summary["splits"]} splits, {summary["streams"]} streams, '
            f'{summary["wellness_days"]} wellness days, '
            f'{summary["errors"]} errors.'
        )
        return dict(summary)

    return task


def analyze(settings: Settings) -> Callable:
    """Return a task that runs the full analysis and writes ``report.*``.

    Args:
        settings: Where the CSVs are, and the age/sex the report is built for.

    Returns:
        A callable taking a logger and returning the analysis summary.
    """

    def task(log: Callable[[str], None]) -> dict:
        from running_analysis.cli import run_analysis

        settings.out_path.mkdir(parents=True, exist_ok=True)
        log('Reading the export and scoring every run.')
        summary = run_analysis(
            settings.data_path,
            settings.out_path,
            today=date.today().isoformat(),
            logger=log,
            cfg=_config(settings),
        )
        log(f'Report written: {summary["report_html"]}')
        return dict(summary)

    return task


def race(settings: Settings, params: dict) -> Callable:
    """Return a task that projects a race and writes ``race_report.*``.

    Args:
        settings: Where the CSVs are, and the age/sex to project for.
        params: The parsed race inputs from :func:`parse_race_params`.

    Returns:
        A callable taking a logger and returning the race summary.
    """

    def task(log: Callable[[str], None]) -> dict:
        from running_analysis.cli import run_race

        settings.out_path.mkdir(parents=True, exist_ok=True)
        log(f'Projecting a {params["distance_label"]} on {params["race_date"]}.')
        summary = run_race(
            settings.data_path,
            settings.out_path,
            race_date=params['race_date'],
            distance_m=params['distance_m'],
            distance_label=params['distance_label'],
            goal_s=params['goal_s'],
            temp_c=params['temp_c'],
            windows=params['windows'],
            today=date.today().isoformat(),
            logger=log,
            cfg=_config(settings),
        )
        if summary.get('refused'):
            log(summary['refused'])
        log(f'Report written: {summary["race_report_html"]}')
        return dict(summary)

    return task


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

    Reads with the stdlib reader rather than pandas: this runs on every poll
    of the dashboard and only needs two numbers.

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


def _file_facts(path: Path) -> dict | None:
    """Describe one output file, or return ``None`` if it is not there.

    Args:
        path: The file to describe.

    Returns:
        A mapping with ``name``, ``bytes`` and ``modified``, or ``None``.
    """
    if not path.is_file():
        return None
    stat = path.stat()
    return {
        'name': path.name,
        'bytes': stat.st_size,
        'modified': datetime.fromtimestamp(stat.st_mtime).strftime('%Y-%m-%d %H:%M'),
    }


def data_summary(settings: Settings) -> dict:
    """Describe what has been exported and what has been generated from it.

    Args:
        settings: Where to look.

    Returns:
        A JSON-safe mapping covering the export, the stream files, the two
        reports and every companion file in the output directory.
    """
    data_dir = settings.data_path
    streams = data_dir / 'activity_streams'
    stream_count = len(list(streams.glob('*.csv'))) if streams.is_dir() else 0
    reports = {}
    for name, (html_name, md_name) in REPORTS.items():
        reports[name] = {
            'html': _file_facts(settings.out_path / html_name),
            'markdown': _file_facts(settings.out_path / md_name),
        }
    files = []
    if settings.out_path.is_dir():
        for path in sorted(settings.out_path.iterdir()):
            facts = _file_facts(path)
            if facts is not None:
                files.append(facts)
    return {
        'data_dir': str(data_dir),
        'out_dir': str(settings.out_path),
        'activities': _csv_summary(data_dir / 'activities.csv', 'start_time_local'),
        'wellness': _csv_summary(data_dir / 'wellness_daily.csv', 'date'),
        'streams': stream_count,
        'reports': reports,
        'files': files,
    }


# --- data custody ----------------------------------------------------------


def erase(settings: Settings, *, forget_credentials: bool = True) -> dict:
    """Delete everything this app stores on the machine.

    Removes the export directory, the generated reports, the sync watermarks,
    the cached Garmin OAuth tokens and -- unless asked otherwise -- the
    keychain entry. Nothing is sent anywhere; nothing is kept back.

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
    targets = [settings.data_path, paths.state_path(), Path(TOKEN_DIR).expanduser()]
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
    if forget_credentials and creds.clear():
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
