"""Fetch and flatten Garmin activities: summaries, splits, and streams.

The ``*_COLUMNS`` lists below are the CSV schema contract. Each flattener
returns dicts whose keys are exactly its column list, with ``None`` for fields
the payload does not carry, so the on-disk shape stays stable as the Garmin API
drifts.
"""

import time

from garmin_export.client import call_with_retry

ACTIVITY_COLUMNS = [
    'activity_id',
    'start_time_local',
    'activity_name',
    'activity_type',
    'distance_m',
    'duration_s',
    'moving_duration_s',
    'avg_pace_s_per_km',
    'avg_speed_mps',
    'max_speed_mps',
    'avg_hr',
    'max_hr',
    'avg_cadence',
    'max_cadence',
    'avg_stride_length_cm',
    'elevation_gain_m',
    'elevation_loss_m',
    'calories',
    'avg_power_w',
    'training_effect_aerobic',
    'training_effect_anaerobic',
    'vo2max',
    'avg_ground_contact_ms',
    'avg_vertical_oscillation_mm',
    'temperature_c',
]

SPLIT_COLUMNS = [
    'activity_id',
    'split_index',
    'split_type',
    'distance_m',
    'duration_s',
    'moving_duration_s',
    'avg_pace_s_per_km',
    'avg_speed_mps',
    'max_speed_mps',
    'avg_hr',
    'max_hr',
    'avg_cadence',
    'max_cadence',
    'elevation_gain_m',
    'elevation_loss_m',
    'avg_power_w',
    'calories',
]

STREAM_COLUMNS = [
    'timestamp',
    'elapsed_s',
    'distance_m',
    'lat',
    'lon',
    'altitude_m',
    'speed_mps',
    'pace_s_per_km',
    'hr',
    'cadence',
    'power_w',
    'vertical_oscillation_mm',
    'ground_contact_ms',
]


def _pace_from_speed(speed_mps):
    """Convert a speed to a pace.

    Args:
        speed_mps: Speed in metres per second, possibly ``None`` or zero.

    Returns:
        Seconds per kilometre, or ``None`` when the speed is missing or zero.
    """
    if not speed_mps:
        return None
    return 1000.0 / speed_mps


def flatten_activity(a: dict) -> dict:
    """Flatten one activity summary into an ``ACTIVITY_COLUMNS`` row.

    Args:
        a: A single activity dict as returned by ``get_activities``.

    Returns:
        One row keyed by exactly :data:`ACTIVITY_COLUMNS`, with ``None`` for
        any metric the activity does not report.
    """
    speed = a.get('averageSpeed')
    atype = a.get('activityType') or {}
    return {
        'activity_id': a.get('activityId'),
        'start_time_local': a.get('startTimeLocal'),
        'activity_name': a.get('activityName'),
        'activity_type': atype.get('typeKey') if isinstance(atype, dict) else atype,
        'distance_m': a.get('distance'),
        'duration_s': a.get('duration'),
        'moving_duration_s': a.get('movingDuration'),
        'avg_pace_s_per_km': _pace_from_speed(speed),
        'avg_speed_mps': speed,
        'max_speed_mps': a.get('maxSpeed'),
        'avg_hr': a.get('averageHR'),
        'max_hr': a.get('maxHR'),
        'avg_cadence': a.get('averageRunningCadenceInStepsPerMinute'),
        'max_cadence': a.get('maxRunningCadenceInStepsPerMinute'),
        'avg_stride_length_cm': a.get('avgStrideLength'),
        'elevation_gain_m': a.get('elevationGain'),
        'elevation_loss_m': a.get('elevationLoss'),
        'calories': a.get('calories'),
        'avg_power_w': a.get('avgPower'),
        'training_effect_aerobic': a.get('aerobicTrainingEffect'),
        'training_effect_anaerobic': a.get('anaerobicTrainingEffect'),
        'vo2max': a.get('vO2MaxValue'),
        'avg_ground_contact_ms': a.get('avgGroundContactTime'),
        'avg_vertical_oscillation_mm': a.get('avgVerticalOscillation'),
        'temperature_c': a.get('minTemperature'),
    }


def flatten_splits(activity_id, splits_payload: dict) -> list[dict]:
    """Flatten an activity's laps into ``SPLIT_COLUMNS`` rows.

    Args:
        activity_id: Id of the parent activity, stamped onto every row.
        splits_payload: Raw payload from ``get_activity_splits``; a missing or
            empty payload is tolerated.

    Returns:
        One row per lap keyed by exactly :data:`SPLIT_COLUMNS`, ordered as
        Garmin returned them, with ``split_index`` counting from zero. Empty
        if the payload carries no laps.
    """
    laps = (splits_payload or {}).get('lapDTOs') or []
    rows = []
    for idx, lap in enumerate(laps):
        speed = lap.get('averageSpeed')
        rows.append(
            {
                'activity_id': activity_id,
                'split_index': idx,
                'split_type': lap.get('lapDurationType') or lap.get('intensityType'),
                'distance_m': lap.get('distance'),
                'duration_s': lap.get('duration'),
                'moving_duration_s': lap.get('movingDuration'),
                'avg_pace_s_per_km': _pace_from_speed(speed),
                'avg_speed_mps': speed,
                'max_speed_mps': lap.get('maxSpeed'),
                'avg_hr': lap.get('averageHR'),
                'max_hr': lap.get('maxHR'),
                'avg_cadence': lap.get('averageRunCadence'),
                'max_cadence': lap.get('maxRunCadence'),
                'elevation_gain_m': lap.get('elevationGain'),
                'elevation_loss_m': lap.get('elevationLoss'),
                'avg_power_w': lap.get('averagePower'),
                'calories': lap.get('calories'),
            }
        )
    return rows


# Maps stream output column -> Garmin metricDescriptor key.
_STREAM_KEY_MAP = {
    'timestamp': 'directTimestamp',
    'elapsed_s': 'sumElapsedDuration',
    'distance_m': 'sumDistance',
    'lat': 'directLatitude',
    'lon': 'directLongitude',
    'altitude_m': 'directElevation',
    'speed_mps': 'directSpeed',
    'hr': 'directHeartRate',
    'cadence': 'directRunCadence',
    'power_w': 'directPower',
    'vertical_oscillation_mm': 'directVerticalOscillation',
    'ground_contact_ms': 'directGroundContactTime',
}


def flatten_stream(activity_id, details_payload: dict) -> list[dict]:
    """Flatten an activity's per-sample detail metrics into ``STREAM_COLUMNS`` rows.

    Garmin returns samples as bare value lists plus a separate descriptor list
    mapping metric keys to positions; this resolves that indirection into named
    columns and derives ``pace_s_per_km`` from the sampled speed.

    Args:
        activity_id: Id of the parent activity. Accepted for symmetry with the
            other flatteners -- the stream CSV is named after it rather than
            carrying it as a column.
        details_payload: Raw payload from ``get_activity_details``.

    Returns:
        One row per sample keyed by exactly :data:`STREAM_COLUMNS`. Empty if
        the payload has no descriptors or no samples.
    """
    payload = details_payload or {}
    descriptors = payload.get('metricDescriptors') or []
    samples = payload.get('activityDetailMetrics') or []
    if not descriptors or not samples:
        return []

    # key -> column index within each sample's "metrics" list.
    index_by_key = {d.get('key'): d.get('metricsIndex') for d in descriptors}

    def val(metrics, gkey):
        i = index_by_key.get(gkey)
        if i is None or i >= len(metrics):
            return None
        return metrics[i]

    rows = []
    for sample in samples:
        metrics = sample.get('metrics') or []
        row = {col: val(metrics, gkey) for col, gkey in _STREAM_KEY_MAP.items()}
        row['pace_s_per_km'] = _pace_from_speed(row.get('speed_mps'))
        rows.append(row)
    return rows


def fetch_activities(
    garmin, since, page_size: int = 100, sleep=time.sleep
) -> list[dict]:
    """Page newest-first through activities, keeping those newer than ``since``.

    Stops as soon as a page yields an activity at or before the watermark, so a
    routine incremental run costs a single request.

    Args:
        garmin: Authenticated Garmin client.
        since: Local start timestamp watermark; only strictly newer activities
            are kept. ``None`` fetches the full history.
        page_size: Activities per request; also the signal that the last page
            has been reached (a short page ends pagination).
        sleep: Sleep function used to pace requests between pages and
            retries, injectable so tests run without real delays.

    Returns:
        The new activity dicts, oldest-first, so callers can advance the
        watermark as they go.
    """
    collected = []
    start = 0
    while True:
        batch = call_with_retry(garmin.get_activities, start, page_size, sleep=sleep)
        if not batch:
            break
        stop = False
        for act in batch:
            ts = act.get('startTimeLocal')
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


def fetch_splits_raw(garmin, activity_id, sleep=time.sleep) -> dict:
    """Fetch one activity's raw lap payload.

    Args:
        garmin: Authenticated Garmin client.
        activity_id: Activity to fetch laps for.
        sleep: Sleep function used between retries, injectable so tests run
            without real delays.

    Returns:
        The raw ``get_activity_splits`` payload, for :func:`flatten_splits`.
    """
    return call_with_retry(garmin.get_activity_splits, activity_id, sleep=sleep)


def fetch_stream_raw(garmin, activity_id, sleep=time.sleep) -> dict:
    """Fetch one activity's raw per-sample detail payload at full resolution.

    Args:
        garmin: Authenticated Garmin client.
        activity_id: Activity to fetch samples for.
        sleep: Sleep function used between retries, injectable so tests run
            without real delays.

    Returns:
        The raw ``get_activity_details`` payload, for :func:`flatten_stream`.
    """
    # Pass large maxchart/maxpoly so long runs aren't downsampled/truncated;
    # garminconnect defaults (maxchart=2000, maxpoly=4000) cap the sample count.
    return call_with_retry(
        garmin.get_activity_details,
        activity_id,
        maxchart=1000000,
        maxpoly=1000000,
        sleep=sleep,
    )
