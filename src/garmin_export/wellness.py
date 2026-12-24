"""Fetch and flatten Garmin daily wellness metrics."""

import time
from datetime import date, timedelta

from garmin_export.client import call_with_retry

WELLNESS_COLUMNS = [
    'date',
    'resting_hr',
    'max_hr',
    'avg_stress',
    'sleep_duration_s',
    'deep_sleep_s',
    'light_sleep_s',
    'rem_sleep_s',
    'awake_s',
    'sleep_score',
    'body_battery_high',
    'body_battery_low',
    'hrv_avg_ms',
    'hrv_status',
    'steps',
    'floors',
    'vo2max_running',
    'weight_kg',
]

_DEFAULT_LOOKBACK_DAYS = 3650  # ~10 years on first run


def _grams_to_kg(grams):
    """Convert a Garmin weight reading to kilograms.

    Args:
        grams: Weight in grams, possibly ``None``.

    Returns:
        The weight in kilograms, or ``None`` if the reading is missing.
    """
    if grams is None:
        return None
    return grams / 1000.0


def flatten_wellness(date_str: str, stats: dict, sleep: dict, hrv: dict) -> dict:
    """Flatten one day's three wellness payloads into a ``WELLNESS_COLUMNS`` row.

    Args:
        date_str: ISO-8601 date the payloads describe; becomes the row key.
        stats: Raw ``get_stats`` payload for the day.
        sleep: Raw ``get_sleep_data`` payload for the day.
        hrv: Raw ``get_hrv_data`` payload for the day.

    Returns:
        One row keyed by exactly :data:`WELLNESS_COLUMNS`, with ``None`` for
        any metric the day does not report. Missing or empty payloads are
        tolerated -- a day the watch was not worn yields a row of blanks.
    """
    stats = stats or {}
    sleep_dto = (sleep or {}).get('dailySleepDTO') or {}
    scores = sleep_dto.get('sleepScores') or {}
    overall = scores.get('overall') or {}
    hrv_summary = (hrv or {}).get('hrvSummary') or {}

    return {
        'date': date_str,
        'resting_hr': stats.get('restingHeartRate'),
        'max_hr': stats.get('maxHeartRate'),
        'avg_stress': stats.get('averageStressLevel'),
        'sleep_duration_s': sleep_dto.get('sleepTimeSeconds'),
        'deep_sleep_s': sleep_dto.get('deepSleepSeconds'),
        'light_sleep_s': sleep_dto.get('lightSleepSeconds'),
        'rem_sleep_s': sleep_dto.get('remSleepSeconds'),
        'awake_s': sleep_dto.get('awakeSleepSeconds'),
        'sleep_score': overall.get('value'),
        'body_battery_high': stats.get('bodyBatteryHighestValue'),
        'body_battery_low': stats.get('bodyBatteryLowestValue'),
        'hrv_avg_ms': hrv_summary.get('lastNightAvg'),
        'hrv_status': hrv_summary.get('status'),
        'steps': stats.get('totalSteps'),
        'floors': stats.get('floorsAscended'),
        'vo2max_running': stats.get('vO2MaxValue'),
        'weight_kg': _grams_to_kg(stats.get('weight')),
    }


def iter_dates(since, today: str) -> list[str]:
    """List the wellness days still to fetch, oldest-first.

    Args:
        since: Watermark of the last fully synced day; the range starts the
            day *after* it. ``None`` falls back to a ~10-year backfill.
        today: ISO-8601 date to stop at, inclusive. Today is included on
            purpose so the in-progress day is exported and overwritten later.

    Returns:
        ISO-8601 date strings from ``since`` + 1 day through ``today``. Empty
        when the watermark is already at or past ``today``.
    """
    end = date.fromisoformat(today)
    if since is None:
        start = end - timedelta(days=_DEFAULT_LOOKBACK_DAYS)
    else:
        start = date.fromisoformat(since[:10]) + timedelta(days=1)
    out = []
    cur = start
    while cur <= end:
        out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


#: The payloads one wellness row is made of, in the order ``flatten_wellness``
#: takes them, and the client method each comes from.
SOURCES = {
    'stats': 'get_stats',
    'sleep': 'get_sleep_data',
    'hrv': 'get_hrv_data',
}


def fetch_source(garmin, date_str: str, source: str, sleep=time.sleep):
    """Fetch one of the raw wellness payloads for one day.

    Args:
        garmin: Authenticated Garmin client.
        date_str: ISO-8601 date to fetch.
        source: A key of ``SOURCES``.
        sleep: Sleep function used between retries, injectable so tests run
            without real delays.

    Returns:
        The raw payload.
    """
    return call_with_retry(getattr(garmin, SOURCES[source]), date_str, sleep=sleep)
