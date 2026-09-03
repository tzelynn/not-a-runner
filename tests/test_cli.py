import os

from garmin_export import cli


class FakeGarmin:
    def get_activities(self, start, limit):
        if start > 0:
            return []
        return [
            {
                'activityId': 1,
                'startTimeLocal': '2026-07-01 06:00:00',
                'distance': 5000.0,
                'averageSpeed': 3.0,
                'activityType': {'typeKey': 'running'},
            },
        ]

    def get_activity_splits(self, aid):
        return {
            'lapDTOs': [{'distance': 1000.0, 'duration': 300.0, 'averageSpeed': 3.0}]
        }

    def get_activity_details(self, aid, **kw):
        return {
            'metricDescriptors': [
                {'key': 'directTimestamp', 'metricsIndex': 0},
                {'key': 'directHeartRate', 'metricsIndex': 1},
            ],
            'activityDetailMetrics': [{'metrics': [1719808200000, 150]}],
        }

    def get_stats(self, d):
        return {'restingHeartRate': 48, 'totalSteps': 100}

    def get_sleep_data(self, d):
        return {'dailySleepDTO': {'sleepTimeSeconds': 27000}}

    def get_hrv_data(self, d):
        return {'hrvSummary': {'lastNightAvg': 60}}


def test_run_pull_writes_all_csvs_and_state(tmp_path):
    data_dir = str(tmp_path / 'data')
    state_path = str(tmp_path / '.sync_state.json')
    summary = cli.run_pull(
        FakeGarmin(), data_dir, state_path, today='2026-07-01', sleep=lambda s: None
    )

    assert summary['activities'] == 1
    assert summary['splits'] == 1
    assert summary['streams'] == 1
    assert summary['wellness_days'] == 1
    assert summary['errors'] == 0

    assert os.path.exists(os.path.join(data_dir, 'activities.csv'))
    assert os.path.exists(os.path.join(data_dir, 'activity_splits.csv'))
    assert os.path.exists(os.path.join(data_dir, 'activity_streams', '1.csv'))
    assert os.path.exists(os.path.join(data_dir, 'wellness_daily.csv'))
    assert os.path.exists(state_path)


def test_run_pull_is_idempotent_second_run_adds_nothing(tmp_path):
    data_dir = str(tmp_path / 'data')
    state_path = str(tmp_path / '.sync_state.json')
    g = FakeGarmin()
    cli.run_pull(g, data_dir, state_path, today='2026-07-01', sleep=lambda s: None)
    summary2 = cli.run_pull(
        g, data_dir, state_path, today='2026-07-01', sleep=lambda s: None
    )
    # Watermark advanced past activity 1; second run finds nothing new.
    assert summary2['activities'] == 0


def test_run_pull_continues_on_item_error(tmp_path):
    data_dir = str(tmp_path / 'data')
    state_path = str(tmp_path / '.sync_state.json')

    class BadStream(FakeGarmin):
        def get_activity_details(self, aid, **kw):
            raise RuntimeError('boom')

    summary = cli.run_pull(
        BadStream(),
        data_dir,
        state_path,
        today='2026-07-01',
        sleep=lambda s: None,
        logger=lambda *a: None,
    )
    assert summary['errors'] >= 1
    assert summary['activities'] == 1  # summary still written


def test_first_run_backfills_wellness_from_earliest_activity(tmp_path):
    # An activity dated 2 days before `today` must backfill wellness for that
    # day through today inclusive (earliest-activity-day .. today).
    class MultiDayGarmin(FakeGarmin):
        def get_activities(self, start, limit):
            if start > 0:
                return []
            return [
                {
                    'activityId': 7,
                    'startTimeLocal': '2026-06-29 06:00:00',
                    'distance': 5000.0,
                    'averageSpeed': 3.0,
                    'activityType': {'typeKey': 'running'},
                },
            ]

    data_dir = str(tmp_path / 'data')
    state_path = str(tmp_path / '.sync_state.json')
    summary = cli.run_pull(
        MultiDayGarmin(), data_dir, state_path, today='2026-07-01', sleep=lambda s: None
    )
    # 2026-06-29, 06-30, 07-01 -> 3 days inclusive.
    assert summary['wellness_days'] == 3


def test_first_run_skips_wellness_when_activities_fetch_fails(tmp_path):
    import json
    import os

    class FailingActs(FakeGarmin):
        def get_activities(self, start, limit):
            raise RuntimeError('boom')  # non-retryable -> fails fast

    data_dir = str(tmp_path / 'data')
    state_path = str(tmp_path / '.sync_state.json')
    summary = cli.run_pull(
        FailingActs(),
        data_dir,
        state_path,
        today='2026-07-01',
        sleep=lambda s: None,
        logger=lambda *a: None,
    )
    assert summary['wellness_days'] == 0
    assert summary['errors'] >= 1
    # Wellness watermark must NOT be set, so a later successful run can backfill.
    if os.path.exists(state_path):
        with open(state_path, encoding='utf-8') as fh:
            st = json.load(fh)
    else:
        st = {}
    assert 'last_wellness_date' not in st
