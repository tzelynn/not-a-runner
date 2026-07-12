"""Fetch and flatten Garmin daily wellness metrics."""

import time
from datetime import date, timedelta
from garmin_export.client import call_with_retry

WELLNESS_COLUMNS = [
    "date", "resting_hr", "max_hr", "avg_stress", "sleep_duration_s",
    "deep_sleep_s", "light_sleep_s", "rem_sleep_s", "awake_s", "sleep_score",
    "body_battery_high", "body_battery_low", "hrv_avg_ms", "hrv_status",
    "steps", "floors", "vo2max_running", "weight_kg",
]

_DEFAULT_LOOKBACK_DAYS = 3650  # ~10 years on first run


def _grams_to_kg(grams):
    if grams is None:
        return None
    return grams / 1000.0


def flatten_wellness(date_str: str, stats: dict, sleep: dict,
                     hrv: dict) -> dict:
    stats = stats or {}
    sleep_dto = (sleep or {}).get("dailySleepDTO") or {}
    scores = sleep_dto.get("sleepScores") or {}
    overall = scores.get("overall") or {}
    hrv_summary = (hrv or {}).get("hrvSummary") or {}

    return {
        "date": date_str,
        "resting_hr": stats.get("restingHeartRate"),
        "max_hr": stats.get("maxHeartRate"),
        "avg_stress": stats.get("averageStressLevel"),
        "sleep_duration_s": sleep_dto.get("sleepTimeSeconds"),
        "deep_sleep_s": sleep_dto.get("deepSleepSeconds"),
        "light_sleep_s": sleep_dto.get("lightSleepSeconds"),
        "rem_sleep_s": sleep_dto.get("remSleepSeconds"),
        "awake_s": sleep_dto.get("awakeSleepSeconds"),
        "sleep_score": overall.get("value"),
        "body_battery_high": stats.get("bodyBatteryHighestValue"),
        "body_battery_low": stats.get("bodyBatteryLowestValue"),
        "hrv_avg_ms": hrv_summary.get("lastNightAvg"),
        "hrv_status": hrv_summary.get("status"),
        "steps": stats.get("totalSteps"),
        "floors": stats.get("floorsAscended"),
        "vo2max_running": stats.get("vO2MaxValue"),
        "weight_kg": _grams_to_kg(stats.get("weight")),
    }


def iter_dates(since, today: str) -> list[str]:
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


def fetch_day(garmin, date_str: str) -> dict:
    return {
        "stats": call_with_retry(garmin.get_stats, date_str),
        "sleep": call_with_retry(garmin.get_sleep_data, date_str),
        "hrv": call_with_retry(garmin.get_hrv_data, date_str),
    }
