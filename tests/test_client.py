import threading
import time

import pytest

from garmin_export import client


def test_returns_result_no_retry():
    calls = []
    assert client.call_with_retry(lambda: calls.append(1) or 'ok') == 'ok'
    assert calls == [1]


def test_retries_on_429_then_succeeds():
    attempts = {'n': 0}
    slept = []

    def flaky():
        attempts['n'] += 1
        if attempts['n'] < 3:
            raise RuntimeError('HTTP 429 Too Many Requests')
        return 'done'

    out = client.call_with_retry(flaky, base_delay=0.5, sleep=slept.append)
    assert out == 'done'
    assert attempts['n'] == 3
    assert slept == [0.5, 1.0]  # base*2**0, base*2**1


def test_non_retryable_reraises_immediately():
    def boom():
        raise ValueError('bad input 400')

    with pytest.raises(ValueError):
        client.call_with_retry(boom, sleep=lambda s: None)


def test_gives_up_after_max_retries():
    def always429():
        raise RuntimeError('503 unavailable')

    with pytest.raises(RuntimeError):
        client.call_with_retry(always429, max_retries=2, sleep=lambda s: None)


def test_fetch_ahead_overlaps_but_yields_in_order():
    # Every fetch waits for a second one to be running, so a sequential
    # implementation breaks the barrier instead of passing slowly.
    barrier = threading.Barrier(2, timeout=5)

    def fetch(worker, item):
        barrier.wait()
        return item * 10

    out = list(client.fetch_ahead(object(), [1, 2, 3, 4], [fetch], workers=2))
    assert out == [(1, [10]), (2, [20]), (3, [30]), (4, [40])]


def test_the_calls_for_one_item_overlap_and_stay_in_order():
    barrier = threading.Barrier(2, timeout=5)

    def call(name):
        def fetch(worker, item):
            barrier.wait()
            return f'{name}{item}'

        return fetch

    out = list(client.fetch_ahead(object(), [1, 2], [call('a'), call('b')], workers=2))
    assert out == [(1, ['a1', 'b1']), (2, ['a2', 'b2'])]


def test_several_calls_per_item_never_exceed_the_worker_limit():
    lock = threading.Lock()
    running = peak = 0

    def fetch(worker, item):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.005)
        with lock:
            running -= 1

    list(client.fetch_ahead(object(), range(8), [fetch] * 3, workers=4))
    assert peak <= 4


def test_fetch_ahead_workers_never_see_each_others_replies():
    # The shape of garth.Client.request: store the reply, then return it.
    class Garth:
        last_resp = None

        def request(self, item):
            self.last_resp = item
            time.sleep(0.005)
            return self.last_resp

    class Garmin:
        def __init__(self):
            self.garth = Garth()

    items = list(range(40))
    out = client.fetch_ahead(Garmin(), items, [lambda g, i: g.garth.request(i)])
    assert [result for _, (result,) in out] == items


def test_real_client_copies_do_not_share_garth():
    from garminconnect import Garmin

    garmin = Garmin()
    clone = client._worker_client(garmin)
    assert clone.garth is not garmin.garth
    assert clone.garth.sess is garmin.garth.sess


def test_is_throttled_ignores_429_inside_an_activity_id():
    assert client.is_throttled(RuntimeError('429 Client Error: Too Many Requests'))
    assert not client.is_throttled(RuntimeError('404 for url: /activity/19429503193'))
