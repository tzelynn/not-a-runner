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
