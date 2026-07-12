"""Retry/backoff wrapper for throttled Garmin endpoint calls."""
import time

_RETRYABLE = ("429", "500", "502", "503", "504")


def call_with_retry(fn, *args, max_retries: int = 4, base_delay: float = 1.0,
                    sleep=time.sleep, **kwargs):
    attempt = 0
    while True:
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - broad by design; re-raised below
            msg = str(exc)
            retryable = any(code in msg for code in _RETRYABLE)
            if not retryable or attempt >= max_retries:
                raise
            sleep(base_delay * (2 ** attempt))
            attempt += 1
