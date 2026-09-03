from garmin_export import wellness as W


def test_flatten_wellness_combines_sources():
    stats = {
        'restingHeartRate': 48,
        'maxHeartRate': 185,
        'averageStressLevel': 32,
        'totalSteps': 12000,
        'floorsAscended': 10,
        'bodyBatteryHighestValue': 95,
        'bodyBatteryLowestValue': 20,
        'vO2MaxValue': 52.0,
        'weight': 70000,
    }
    sleep = {
        'dailySleepDTO': {
            'sleepTimeSeconds': 27000,
            'deepSleepSeconds': 6000,
            'lightSleepSeconds': 15000,
            'remSleepSeconds': 5000,
            'awakeSleepSeconds': 1000,
            'sleepScores': {'overall': {'value': 82}},
        }
    }
    hrv = {'hrvSummary': {'lastNightAvg': 65, 'status': 'BALANCED'}}
    row = W.flatten_wellness('2026-07-01', stats, sleep, hrv)
    assert row['date'] == '2026-07-01'
    assert row['resting_hr'] == 48
    assert row['sleep_duration_s'] == 27000
    assert row['deep_sleep_s'] == 6000
    assert row['sleep_score'] == 82
    assert row['hrv_avg_ms'] == 65
    assert row['hrv_status'] == 'BALANCED'
    assert row['steps'] == 12000
    assert row['weight_kg'] == 70.0  # grams -> kg
    assert set(row.keys()) == set(W.WELLNESS_COLUMNS)


def test_flatten_wellness_all_missing():
    row = W.flatten_wellness('2026-07-02', None, None, None)
    assert row['date'] == '2026-07-02'
    assert row['resting_hr'] is None
    assert row['sleep_score'] is None
    assert row['hrv_avg_ms'] is None
    assert set(row.keys()) == set(W.WELLNESS_COLUMNS)
