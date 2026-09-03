"""Retry/backoff wrapper for throttled Garmin endpoint calls."""

import time

_RETRYABLE = ('429', '500', '502', '503', '504')


def call_with_retry(
    fn, *args, max_retries: int = 4, base_delay: float = 1.0, sleep=time.sleep, **kwargs
):
    """Call ``fn`` with exponential-backoff retries on throttling/server errors.

    A failure is retried only when its ``str()`` contains one of the retryable
    HTTP status codes (429, 500, 502, 503, 504); anything else is re-raised
    immediately. Waits ``base_delay * 2 ** attempt`` seconds between tries.

    Args:
        fn: Callable to invoke, typically a bound ``garminconnect`` method.
        *args: Positional arguments forwarded to ``fn``.
        max_retries: Maximum number of retries after the initial attempt.
        base_delay: Seconds to wait before the first retry; doubles each time.
        sleep: Sleep function, injectable so tests run without real delays.
        **kwargs: Keyword arguments forwarded to ``fn``.

    Returns:
        Whatever ``fn`` returns on its first successful call.

    Raises:
        Exception: The last exception raised by ``fn``, either because it was
            not retryable or because ``max_retries`` was exhausted.
    """
    attempt = 0
    while True:
        try:
            return fn(*args, **kwargs)
        except Exception as exc:  # noqa: BLE001 - broad by design; re-raised below
            msg = str(exc)
            retryable = any(code in msg for code in _RETRYABLE)
            if not retryable or attempt >= max_retries:
                raise
            sleep(base_delay * (2**attempt))
            attempt += 1
