"""Orchestrate an incremental Garmin -> CSV pull."""

import argparse
import csv
import os
import time
from datetime import date, timedelta

from garmin_export import activities as A
from garmin_export import auth
from garmin_export import state as S
from garmin_export import wellness as W
from garmin_export.client import fetch_ahead, is_throttled
from garmin_export.writers import append_rows

_THROTTLED_NOTE = (
    'Garmin is limiting requests, so this pull stopped early. '
    'The next one carries on from here.'
)


def _attempt(fn, *args, **kwargs):
    """Call ``fn``, returning ``(result, None)`` or ``(None, exception)``."""
    try:
        return fn(*args, **kwargs), None
    except Exception as exc:  # noqa: BLE001 - reported per item by run_pull
        return None, exc


def _earliest_activity_date(activities_csv: str) -> str | None:
    """Return the date of the oldest exported activity, if there is one."""
    if not os.path.exists(activities_csv):
        return None
    with open(activities_csv, encoding='utf-8', newline='') as fh:
        starts = [row.get('start_time_local') for row in csv.DictReader(fh)]
    return min((start[:10] for start in starts if start), default=None)


def run_pull(
    garmin, data_dir: str, state_path: str, today: str, logger=print, sleep=time.sleep
) -> dict:
    """Run one incremental pull, writing new Garmin data into ``data_dir``.

    Fetches activities newer than the stored watermark and, for each, writes
    its summary row, lap rows, and per-sample stream file; then walks the
    wellness days still owed and writes one row per day. Writes dedupe, stream
    files already present are skipped, and every activity and wellness day is
    fetched inside its own guard, so a per-item failure is logged and counted
    rather than aborting the pull. Watermarks are saved as each item lands, so
    an interrupted run resumes where it stopped.

    Items are fetched a few at a time (:func:`client.fetch_ahead`) but written
    one by one in date order, which is what keeps the watermarks truthful. If
    Garmin is still rate limiting after the retries, the pull stops without
    moving the watermark past the item it could not get.

    On a first run (no wellness watermark) the wellness backfill is anchored to
    the earliest exported activity's date, so every training day gets matching recovery
    data. If the activities fetch itself failed on such a run, the backfill is
    skipped entirely rather than anchored to today -- that would poison the
    watermark and permanently lose history.

    Args:
        garmin: Authenticated Garmin client.
        data_dir: Directory for the output CSVs; created if missing.
        state_path: Path to the sync-state JSON holding the watermarks.
        today: ISO-8601 date treated as "now", the inclusive end of the
            wellness range. Passed in rather than read from the clock so the
            run is deterministic under test.
        logger: Callable taking one message string, used for per-item error
            reports. Defaults to :func:`print`.
        sleep: Sleep function used between pages and retries, injectable so
            tests run without real delays.

    Returns:
        Counts of what the run did, under the keys ``'activities'``,
        ``'splits'``, ``'streams'``, ``'wellness_days'`` and ``'errors'``.
    """
    os.makedirs(data_dir, exist_ok=True)
    st = S.load_state(state_path)
    summary = {
        'activities': 0,
        'splits': 0,
        'streams': 0,
        'wellness_days': 0,
        'errors': 0,
    }

    activities_csv = os.path.join(data_dir, 'activities.csv')
    splits_csv = os.path.join(data_dir, 'activity_splits.csv')
    streams_dir = os.path.join(data_dir, 'activity_streams')

    # --- Activities, splits, streams ---
    since_act = S.get_last_activity_start(st)
    activities_fetch_ok = True
    try:
        raw_acts = A.fetch_activities(garmin, since_act, sleep=sleep)
    except Exception as exc:  # noqa: BLE001
        logger(f'ERROR fetching activities: {exc}')
        raw_acts = []
        summary['errors'] += 1
        activities_fetch_ok = False

    def fetch_splits(worker, act):
        return _attempt(A.fetch_splits_raw, worker, act.get('activityId'), sleep=sleep)

    def fetch_stream(worker, act):
        aid = act.get('activityId')
        if os.path.exists(os.path.join(streams_dir, f'{aid}.csv')):
            return None, None
        return _attempt(A.fetch_stream_raw, worker, aid, sleep=sleep)

    for act, (splits_got, stream_got) in fetch_ahead(
        garmin, raw_acts, [fetch_splits, fetch_stream]
    ):
        aid = act.get('activityId')
        try:
            append_rows(
                activities_csv,
                [A.flatten_activity(act)],
                A.ACTIVITY_COLUMNS,
                'activity_id',
            )
            summary['activities'] += 1
        except Exception as exc:  # noqa: BLE001
            logger(f'ERROR activity {aid}: {exc}')
            summary['errors'] += 1
            continue

        try:
            raw_splits, error = splits_got
            if error:
                raise error
            splits = A.flatten_splits(aid, raw_splits)
            if splits:
                append_rows(
                    splits_csv, splits, A.SPLIT_COLUMNS, ('activity_id', 'split_index')
                )
                summary['splits'] += len(splits)
        except Exception as exc:  # noqa: BLE001
            logger(f'ERROR splits {aid}: {exc}')
            summary['errors'] += 1

        try:
            raw_stream, error = stream_got
            if error:
                raise error
            stream = A.flatten_stream(aid, raw_stream)
            if stream:
                stream_path = os.path.join(streams_dir, f'{aid}.csv')
                append_rows(stream_path, stream, A.STREAM_COLUMNS, 'timestamp')
                summary['streams'] += 1
        except Exception as exc:  # noqa: BLE001
            logger(f'ERROR stream {aid}: {exc}')
            summary['errors'] += 1

        if any(error and is_throttled(error) for _, error in (splits_got, stream_got)):
            logger(_THROTTLED_NOTE)
            return summary

        # Advance the activity watermark once the summary row is written.
        # Splits/stream errors above are logged and counted but do NOT block
        # progress (avoids a single broken activity stalling every future run).
        # To backfill detail for activities that errored, delete .sync_state.json
        # and re-run: writes dedupe and existing stream files are skipped, so
        # only the missing detail is re-fetched.
        ts = act.get('startTimeLocal')
        if ts:
            S.set_last_activity_start(st, ts)
            S.save_state(state_path, st)

    # --- Daily wellness ---
    # First run backfills wellness from the earliest activity's date (so every
    # training day has matching recovery data); later runs resume from the
    # watermark. iter_dates starts at since+1 day, so we pass (earliest - 1 day)
    # to make the earliest activity's own day inclusive.
    wellness_csv = os.path.join(data_dir, 'wellness_daily.csv')
    since_well = S.get_last_wellness_date(st)
    if since_well is None:
        if not activities_fetch_ok:
            logger(
                'Skipping first-run wellness backfill: activity fetch failed; '
                're-run once it succeeds to backfill from your earliest activity.'
            )
            return summary
        # Read from the CSV, not from this run's activities: a first run that
        # was interrupted leaves only the newer ones for the run resuming it.
        earliest = _earliest_activity_date(activities_csv)
        if earliest:
            anchor = date.fromisoformat(earliest) - timedelta(days=1)
        else:
            anchor = date.fromisoformat(today) - timedelta(days=1)
        since_well = anchor.isoformat()

    def fetch_source(source):
        def fetch(worker, day):
            return _attempt(W.fetch_source, worker, day, source, sleep=sleep)

        return fetch

    days = W.iter_dates(since_well, today)
    fetches = [fetch_source(source) for source in W.SOURCES]
    for day, got in fetch_ahead(garmin, days, fetches):
        try:
            error = next((error for _, error in got if error), None)
            if error:
                raise error
            stats, sleep_data, hrv = (payload for payload, _ in got)
            row = W.flatten_wellness(day, stats, sleep_data, hrv)
            append_rows(wellness_csv, [row], W.WELLNESS_COLUMNS, 'date')
            summary['wellness_days'] += 1
            # Don't record today as synced — it's still finalizing. Leaving the
            # watermark at the last completed day means today is re-fetched next
            # run and the partial row is overwritten (dedupe on date).
            if day < today:
                S.set_last_wellness_date(st, day)
                S.save_state(state_path, st)
        except Exception as exc:  # noqa: BLE001
            logger(f'ERROR wellness {day}: {exc}')
            summary['errors'] += 1
            if is_throttled(exc):
                logger(_THROTTLED_NOTE)
                return summary

    return summary


def main(argv=None) -> int:
    """Parse arguments, authenticate, and run the requested command.

    Args:
        argv: Argument list to parse. ``None`` reads ``sys.argv[1:]``.

    Returns:
        A process exit status: 0 when the command ran, 1 for an unhandled
        command.
    """
    parser = argparse.ArgumentParser(prog='garmin_export')
    sub = parser.add_subparsers(dest='command', required=True)
    sub.add_parser('pull', help='Pull new Garmin data into CSVs')
    args = parser.parse_args(argv)

    if args.command == 'pull':
        data_dir = os.path.join(os.getcwd(), 'data')
        state_path = os.path.join(os.getcwd(), '.sync_state.json')
        today = date.today().isoformat()
        client = auth.get_client()
        summary = run_pull(client, data_dir, state_path, today)
        print(
            f'Done: {summary["activities"]} activities, '
            f'{summary["splits"]} splits, {summary["streams"]} streams, '
            f'{summary["wellness_days"]} wellness days, '
            f'{summary["errors"]} errors.'
        )
        return 0
    return 1
