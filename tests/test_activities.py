from garmin_export import activities as A


def test_flatten_activity_maps_core_fields():
    raw = {
        'activityId': 123,
        'startTimeLocal': '2026-07-01 06:30:00',
        'activityName': 'Morning Run',
        'activityType': {'typeKey': 'running'},
        'distance': 10000.0,
        'duration': 3000.0,
        'movingDuration': 2950.0,
        'averageSpeed': 3.33,
        'maxSpeed': 4.1,
        'averageHR': 150,
        'maxHR': 170,
        'averageRunningCadenceInStepsPerMinute': 176,
        'maxRunningCadenceInStepsPerMinute': 190,
        'avgStrideLength': 105.0,
        'elevationGain': 50.0,
        'elevationLoss': 48.0,
        'calories': 600,
        'avgPower': 280,
        'aerobicTrainingEffect': 3.2,
        'anaerobicTrainingEffect': 1.1,
        'vO2MaxValue': 52.0,
        'avgGroundContactTime': 240.0,
        'avgVerticalOscillation': 8.5,
        'minTemperature': 18.0,
    }
    row = A.flatten_activity(raw)
    assert row['activity_id'] == 123
    assert row['activity_type'] == 'running'
    assert row['distance_m'] == 10000.0
    assert row['avg_hr'] == 150
    assert row['vo2max'] == 52.0
    # avg_pace_s_per_km derived from averageSpeed (m/s): 1000/3.33 ~= 300.3
    assert abs(row['avg_pace_s_per_km'] - 300.3) < 0.5
    assert set(row.keys()) == set(A.ACTIVITY_COLUMNS)


def test_flatten_activity_missing_fields_are_none():
    row = A.flatten_activity({'activityId': 9})
    assert row['activity_id'] == 9
    assert row['avg_hr'] is None
    assert row['avg_pace_s_per_km'] is None
    assert set(row.keys()) == set(A.ACTIVITY_COLUMNS)


def test_flatten_splits_maps_laps():
    payload = {
        'lapDTOs': [
            {
                'distance': 1000.0,
                'duration': 300.0,
                'movingDuration': 298.0,
                'averageSpeed': 3.33,
                'maxSpeed': 3.6,
                'averageHR': 150,
                'maxHR': 158,
                'averageRunCadence': 176,
                'maxRunCadence': 182,
                'elevationGain': 5.0,
                'elevationLoss': 4.0,
                'averagePower': 280,
                'calories': 60,
            },
            {'distance': 1000.0, 'duration': 290.0},
        ]
    }
    rows = A.flatten_splits(123, payload)
    assert len(rows) == 2
    assert rows[0]['activity_id'] == 123
    assert rows[0]['split_index'] == 0
    assert rows[0]['avg_hr'] == 150
    assert rows[1]['split_index'] == 1
    assert rows[1]['avg_hr'] is None
    assert set(rows[0].keys()) == set(A.SPLIT_COLUMNS)


def test_flatten_splits_empty():
    assert A.flatten_splits(1, {}) == []


def test_flatten_stream_maps_samples():
    payload = {
        'metricDescriptors': [
            {'key': 'directTimestamp', 'metricsIndex': 0},
            {'key': 'sumElapsedDuration', 'metricsIndex': 1},
            {'key': 'sumDistance', 'metricsIndex': 2},
            {'key': 'directLatitude', 'metricsIndex': 3},
            {'key': 'directLongitude', 'metricsIndex': 4},
            {'key': 'directElevation', 'metricsIndex': 5},
            {'key': 'directSpeed', 'metricsIndex': 6},
            {'key': 'directHeartRate', 'metricsIndex': 7},
            {'key': 'directRunCadence', 'metricsIndex': 8},
            {'key': 'directPower', 'metricsIndex': 9},
            {'key': 'directVerticalOscillation', 'metricsIndex': 10},
            {'key': 'directGroundContactTime', 'metricsIndex': 11},
        ],
        'activityDetailMetrics': [
            {
                'metrics': [
                    1719808200000,
                    0.0,
                    0.0,
                    1.3,
                    103.8,
                    15.0,
                    3.3,
                    150,
                    176,
                    280,
                    8.5,
                    240.0,
                ]
            },
            {
                'metrics': [
                    1719808201000,
                    1.0,
                    3.3,
                    1.3,
                    103.8,
                    15.1,
                    3.4,
                    151,
                    177,
                    281,
                    8.6,
                    241.0,
                ]
            },
        ],
    }
    rows = A.flatten_stream(123, payload)
    assert len(rows) == 2
    assert rows[0]['hr'] == 150
    assert rows[0]['distance_m'] == 0.0
    assert rows[1]['elapsed_s'] == 1.0
    assert set(rows[0].keys()) == set(A.STREAM_COLUMNS)


def test_flatten_stream_empty():
    assert A.flatten_stream(1, {}) == []
