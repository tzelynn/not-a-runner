"""Fetch and flatten Garmin activities: summaries, splits, and streams."""

import time
from garmin_export.client import call_with_retry

ACTIVITY_COLUMNS = [
    "activity_id", "start_time_local", "activity_name", "activity_type",
    "distance_m", "duration_s", "moving_duration_s", "avg_pace_s_per_km",
    "avg_speed_mps", "max_speed_mps", "avg_hr", "max_hr", "avg_cadence",
    "max_cadence", "avg_stride_length_cm", "elevation_gain_m",
    "elevation_loss_m", "calories", "avg_power_w", "training_effect_aerobic",
    "training_effect_anaerobic", "vo2max", "avg_ground_contact_ms",
    "avg_vertical_oscillation_mm", "temperature_c",
]

SPLIT_COLUMNS = [
    "activity_id", "split_index", "split_type", "distance_m", "duration_s",
    "moving_duration_s", "avg_pace_s_per_km", "avg_speed_mps", "max_speed_mps",
    "avg_hr", "max_hr", "avg_cadence", "max_cadence", "elevation_gain_m",
    "elevation_loss_m", "avg_power_w", "calories",
]

STREAM_COLUMNS = [
    "timestamp", "elapsed_s", "distance_m", "lat", "lon", "altitude_m",
    "speed_mps", "pace_s_per_km", "hr", "cadence", "power_w",
    "vertical_oscillation_mm", "ground_contact_ms",
]


def _pace_from_speed(speed_mps):
    """Seconds per km from m/s; None if speed missing or zero."""
    if not speed_mps:
        return None
    return 1000.0 / speed_mps


def flatten_activity(a: dict) -> dict:
    speed = a.get("averageSpeed")
    atype = a.get("activityType") or {}
    return {
        "activity_id": a.get("activityId"),
        "start_time_local": a.get("startTimeLocal"),
        "activity_name": a.get("activityName"),
        "activity_type": atype.get("typeKey") if isinstance(atype, dict) else atype,
        "distance_m": a.get("distance"),
        "duration_s": a.get("duration"),
        "moving_duration_s": a.get("movingDuration"),
        "avg_pace_s_per_km": _pace_from_speed(speed),
        "avg_speed_mps": speed,
        "max_speed_mps": a.get("maxSpeed"),
        "avg_hr": a.get("averageHR"),
        "max_hr": a.get("maxHR"),
        "avg_cadence": a.get("averageRunningCadenceInStepsPerMinute"),
        "max_cadence": a.get("maxRunningCadenceInStepsPerMinute"),
        "avg_stride_length_cm": a.get("avgStrideLength"),
        "elevation_gain_m": a.get("elevationGain"),
        "elevation_loss_m": a.get("elevationLoss"),
        "calories": a.get("calories"),
        "avg_power_w": a.get("avgPower"),
        "training_effect_aerobic": a.get("aerobicTrainingEffect"),
        "training_effect_anaerobic": a.get("anaerobicTrainingEffect"),
        "vo2max": a.get("vO2MaxValue"),
        "avg_ground_contact_ms": a.get("avgGroundContactTime"),
        "avg_vertical_oscillation_mm": a.get("avgVerticalOscillation"),
        "temperature_c": a.get("minTemperature"),
    }


def flatten_splits(activity_id, splits_payload: dict) -> list[dict]:
    laps = (splits_payload or {}).get("lapDTOs") or []
    rows = []
    for idx, lap in enumerate(laps):
        speed = lap.get("averageSpeed")
        rows.append({
            "activity_id": activity_id,
            "split_index": idx,
            "split_type": lap.get("lapDurationType") or lap.get("intensityType"),
            "distance_m": lap.get("distance"),
            "duration_s": lap.get("duration"),
            "moving_duration_s": lap.get("movingDuration"),
            "avg_pace_s_per_km": _pace_from_speed(speed),
            "avg_speed_mps": speed,
            "max_speed_mps": lap.get("maxSpeed"),
            "avg_hr": lap.get("averageHR"),
            "max_hr": lap.get("maxHR"),
            "avg_cadence": lap.get("averageRunCadence"),
            "max_cadence": lap.get("maxRunCadence"),
            "elevation_gain_m": lap.get("elevationGain"),
            "elevation_loss_m": lap.get("elevationLoss"),
            "avg_power_w": lap.get("averagePower"),
            "calories": lap.get("calories"),
        })
    return rows


# Maps stream output column -> Garmin metricDescriptor key.
_STREAM_KEY_MAP = {
    "timestamp": "directTimestamp",
    "elapsed_s": "sumElapsedDuration",
    "distance_m": "sumDistance",
    "lat": "directLatitude",
    "lon": "directLongitude",
    "altitude_m": "directElevation",
    "speed_mps": "directSpeed",
    "hr": "directHeartRate",
    "cadence": "directRunCadence",
    "power_w": "directPower",
    "vertical_oscillation_mm": "directVerticalOscillation",
    "ground_contact_ms": "directGroundContactTime",
}


def flatten_stream(activity_id, details_payload: dict) -> list[dict]:
    payload = details_payload or {}
    descriptors = payload.get("metricDescriptors") or []
    samples = payload.get("activityDetailMetrics") or []
    if not descriptors or not samples:
        return []

    # key -> column index within each sample's "metrics" list.
    index_by_key = {d.get("key"): d.get("metricsIndex") for d in descriptors}

    rows = []
    for sample in samples:
        metrics = sample.get("metrics") or []

        def val(gkey):
            i = index_by_key.get(gkey)
            if i is None or i >= len(metrics):
                return None
            return metrics[i]

        row = {col: val(gkey) for col, gkey in _STREAM_KEY_MAP.items()}
        row["pace_s_per_km"] = _pace_from_speed(row.get("speed_mps"))
        rows.append(row)
    return rows


def fetch_activities(garmin, since, page_size: int = 100,
                     sleep=time.sleep) -> list[dict]:
    """Page newest-first through activities, keeping those newer than `since`."""
    collected = []
    start = 0
    while True:
        batch = call_with_retry(garmin.get_activities, start, page_size)
        if not batch:
            break
        stop = False
        for act in batch:
            ts = act.get("startTimeLocal")
            if since is not None and ts is not None and ts <= since:
                stop = True
                break
            collected.append(act)
        if stop or len(batch) < page_size:
            break
        start += page_size
        sleep(1.0)
    collected.reverse()  # oldest-first
    return collected


def fetch_splits_raw(garmin, activity_id) -> dict:
    return call_with_retry(garmin.get_activity_splits, activity_id)


def fetch_stream_raw(garmin, activity_id) -> dict:
    # Pass large maxchart/maxpoly so long runs aren't downsampled/truncated;
    # garminconnect defaults (maxchart=2000, maxpoly=4000) cap the sample count.
    return call_with_retry(garmin.get_activity_details, activity_id,
                           maxchart=1000000, maxpoly=1000000)
