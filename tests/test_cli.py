import json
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


class ThreeRuns(FakeGarmin):
    """Three runs on consecutive days, newest first as Garmin sends them."""

    def get_activities(self, start, limit):
        if start > 0:
            return []
        return [
            {'activityId': n, 'startTimeLocal': f'2026-06-{26 + n} 06:00:00'}
            for n in (3, 2, 1)
        ]


def _pull(garmin, tmp_path, today='2026-07-01'):
    return cli.run_pull(
        garmin,
        str(tmp_path / 'data'),
        str(tmp_path / 'state.json'),
        today=today,
        sleep=lambda s: None,
        logger=lambda *a: None,
    )


def _state(tmp_path):
    return json.loads((tmp_path / 'state.json').read_text())


def test_a_second_sync_only_asks_for_what_is_new(tmp_path):
    _pull(ThreeRuns(), tmp_path)
    calls = []

    class Counting(ThreeRuns):
        def get_activity_details(self, aid, **kw):
            calls.append(aid)
            return super().get_activity_details(aid, **kw)

        def get_stats(self, d):
            calls.append(d)
            return super().get_stats(d)

    _pull(Counting(), tmp_path)
    assert calls == ['2026-07-01']  # today only; it is still being recorded


def test_rate_limiting_stops_the_pull_and_the_next_one_resumes(tmp_path):
    class Throttled(ThreeRuns):
        def get_activity_details(self, aid, **kw):
            if aid == 2:
                raise RuntimeError('429 Client Error: Too Many Requests')
            return super().get_activity_details(aid, **kw)

    summary = _pull(Throttled(), tmp_path)
    assert summary['wellness_days'] == 0
    assert _state(tmp_path) == {'last_activity_start': '2026-06-27 06:00:00'}

    # The resumed run gets the missing streams, and its wellness still reaches
    # back to the first run even though that one is no longer being fetched.
    summary = _pull(ThreeRuns(), tmp_path)
    assert summary['streams'] == 2
    assert summary['wellness_days'] == 5  # 27 June to 1 July
    streams = os.listdir(tmp_path / 'data' / 'activity_streams')
    assert sorted(streams) == ['1.csv', '2.csv', '3.csv']


def test_rate_limited_wellness_is_not_skipped_over(tmp_path):
    class Throttled(ThreeRuns):
        def get_hrv_data(self, d):
            if d == '2026-06-29':
                raise RuntimeError('429 Client Error: Too Many Requests')
            return super().get_hrv_data(d)

    _pull(Throttled(), tmp_path)
    assert _state(tmp_path)['last_wellness_date'] == '2026-06-28'
