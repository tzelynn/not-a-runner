"""Retry/backoff and bounded concurrency for Garmin endpoint calls."""

import copy
import re
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor

_RETRYABLE = ('429', '500', '502', '503', '504')

#: Items fetched at once. Enough to hide the network latency that dominates a
#: pull, few enough to stay a polite client of an unofficial API.
MAX_WORKERS = 4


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


def is_throttled(exc: Exception) -> bool:
    """Say whether ``exc`` is Garmin refusing further requests (HTTP 429).

    Matches 429 as a whole number, because the message usually carries the URL
    and an activity id may contain those digits.

    Args:
        exc: An exception raised by a Garmin call.

    Returns:
        ``True`` when the failure is rate limiting rather than a bad item.
    """
    return re.search(r'\b429\b', str(exc)) is not None


def _worker_client(garmin):
    """Copy a client so one thread can use it without seeing another's replies.

    ``garth`` stores each reply on itself (``last_resp``) and returns it from
    there, so two threads sharing one client can be handed each other's data.
    The copy keeps the session, and with it the connection pool and tokens.

    Args:
        garmin: Authenticated Garmin client.

    Returns:
        A shallow copy owning its own ``garth`` client, where it has one.
    """
    clone = copy.copy(garmin)
    if hasattr(garmin, 'garth'):
        clone.garth = copy.copy(garmin.garth)
    return clone


def fetch_ahead(garmin, items, fetches, workers: int = MAX_WORKERS):
    """Fetch items concurrently, yielding the results in the order given.

    An item may take several independent calls. They overlap as well as the
    items do, because a sync that brings one run and two days of wellness
    otherwise waits on one reply after another. Never more than ``workers``
    calls are in flight.

    Order is what lets the caller advance a watermark as results arrive. At
    most ``workers`` items are in flight or waiting at once, so a long history
    is never held in memory. Closing the generator early drops the
    fetches that have not started.

    Args:
        garmin: Authenticated Garmin client; each worker uses its own copy.
        items: Items to fetch.
        fetches: Callables taking ``(client, item)``, one per call an item
            needs. They should return failures rather than raise them: an
            exception here ends the iteration.
        workers: Number of concurrent calls.

    Yields:
        ``(item, results)`` pairs in the order of ``items``, with one result
        per entry of ``fetches``, in that order.
    """
    local = threading.local()

    def run(fetch, item):
        if not hasattr(local, 'client'):
            local.client = _worker_client(garmin)
        return fetch(local.client, item)

    pool = ThreadPoolExecutor(max_workers=workers)
    pending = deque()
    try:
        for item in items:
            pending.append((item, [pool.submit(run, fetch, item) for fetch in fetches]))
            if len(pending) >= workers:
                done, futures = pending.popleft()
                yield done, [future.result() for future in futures]
        while pending:
            done, futures = pending.popleft()
            yield done, [future.result() for future in futures]
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
