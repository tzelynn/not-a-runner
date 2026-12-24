from garmin_export import activities as A
from garmin_export import wellness as W


class FakeGarmin:
    def __init__(self, pages):
        self._pages = pages  # list of lists (per get_activities call)
        self.calls = []

    def get_activities(self, start, limit):
        self.calls.append((start, limit))
        idx = start // limit
        return self._pages[idx] if idx < len(self._pages) else []

    def get_activity_splits(self, aid):
        return {'aid': aid, 'lapDTOs': []}

    def get_activity_details(self, aid, **kwargs):
        return {'aid': aid}

    def get_stats(self, d):
        return {'day': d, 'restingHeartRate': 50}

    def get_sleep_data(self, d):
        return {'day': d}

    def get_hrv_data(self, d):
        return {'day': d}


def test_fetch_activities_stops_at_watermark():
    pages = [
        [
            {'activityId': 3, 'startTimeLocal': '2026-07-03 06:00:00'},
            {'activityId': 2, 'startTimeLocal': '2026-07-02 06:00:00'},
            {'activityId': 1, 'startTimeLocal': '2026-07-01 06:00:00'},
        ]
    ]
    g = FakeGarmin(pages)
    out = A.fetch_activities(
        g, since='2026-07-02 06:00:00', page_size=100, sleep=lambda s: None
    )
    ids = [a['activityId'] for a in out]
    assert ids == [3]  # strictly newer than watermark, oldest-first


def test_fetch_activities_all_when_no_watermark():
    pages = [
        [{'activityId': 2, 'startTimeLocal': '2026-07-02 06:00:00'}],
        [{'activityId': 1, 'startTimeLocal': '2026-07-01 06:00:00'}],
        [],
    ]
    g = FakeGarmin(pages)
    out = A.fetch_activities(g, since=None, page_size=1, sleep=lambda s: None)
    ids = [a['activityId'] for a in out]
    assert ids == [1, 2]


def test_fetch_splits_and_stream_raw():
    g = FakeGarmin([])
    assert A.fetch_splits_raw(g, 5)['aid'] == 5
    assert A.fetch_stream_raw(g, 5)['aid'] == 5


def test_iter_dates_inclusive():
    out = W.iter_dates('2026-07-01', '2026-07-04')
    assert out == ['2026-07-02', '2026-07-03', '2026-07-04']


def test_iter_dates_default_lookback_when_none():
    out = W.iter_dates(None, '2026-07-04')
    assert out[-1] == '2026-07-04'
    assert len(out) >= 1


def test_every_wellness_source_is_fetched_by_name():
    g = FakeGarmin([])
    day = {s: W.fetch_source(g, '2026-07-01', s) for s in W.SOURCES}
    assert list(day) == ['stats', 'sleep', 'hrv']
    assert day['stats']['restingHeartRate'] == 50
    assert day['sleep']['day'] == '2026-07-01'
    assert day['hrv']['day'] == '2026-07-01'
