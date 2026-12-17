"""A real server on a real port, and a small client that speaks to it.

Nothing here mocks the transport: the tests start uvicorn, open sockets and
read the bytes that come back, because the things being checked -- the session
cookie, the Host header, the CSRF header, the security headers -- only exist
at that layer.
"""

from __future__ import annotations

import http.cookiejar
import json
import socket
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from garmin_export import auth
from runner_app import credentials, paths
from runner_app.server import create_app

TOKEN = 'test-session-token'


def make_export(data_dir: Path) -> None:
    """Write a small but genuine export that the analysis can read.

    Args:
        data_dir: Directory to create the CSVs and stream files in.
    """
    (data_dir / 'activity_streams').mkdir(parents=True)
    n = 300
    for aid, speed in (('1', 3.0), ('2', 3.2)):
        t = np.arange(n)
        pd.DataFrame(
            {
                'elapsed_s': t,
                'distance_m': t * speed,
                'altitude_m': np.zeros(n),
                'hr': np.full(n, 150.0),
            }
        ).to_csv(data_dir / 'activity_streams' / f'{aid}.csv', index=False)
    pd.DataFrame(
        {
            'activity_id': ['1', '2'],
            'start_time_local': ['2026-01-01 07:00:00', '2026-01-08 07:00:00'],
            'activity_type': ['running', 'running'],
            'distance_m': [900.0, 960.0],
            'duration_s': [300.0, 300.0],
            'avg_speed_mps': [3.0, 3.2],
            'avg_hr': [150.0, 150.0],
            'max_hr': [180.0, 182.0],
            'temperature_c': [10.0, 12.0],
        }
    ).to_csv(data_dir / 'activities.csv', index=False)
    pd.DataFrame(
        {
            'date': ['2026-01-01', '2026-01-08'],
            'resting_hr': [48.0, 49.0],
            'max_hr': [180.0, 178.0],
        }
    ).to_csv(data_dir / 'wellness_daily.csv', index=False)


class Headers(dict):
    """Response headers, addressable however the test spells them."""

    def __init__(self, items):
        """Build from an iterable of ``(name, value)`` pairs."""
        super().__init__((k.lower(), v) for k, v in items)

    def __getitem__(self, key):
        """Look up ``key`` without regard to case."""
        return super().__getitem__(key.lower())

    def __contains__(self, key):
        """Whether ``key`` is present, without regard to case."""
        return super().__contains__(key.lower())

    def get(self, key, default=None):
        """Look up ``key`` without regard to case, or return ``default``."""
        return super().get(key.lower(), default)


@dataclass
class Reply:
    """One HTTP response, decoded far enough for a test to assert on it.

    Attributes:
        status: The status code.
        raw: The body bytes, undecoded, so a zip survives the trip.
        headers: The response headers, case-insensitively addressable.
    """

    status: int
    raw: bytes
    headers: Headers

    @property
    def body(self) -> str:
        """The body as text, with undecodable bytes replaced."""
        return self.raw.decode('utf-8', 'replace')

    def json(self):
        """Decode the body as JSON."""
        return json.loads(self.body)


class Client:
    """A cookie-keeping HTTP client pointed at the live server."""

    def __init__(self, base: str) -> None:
        """Open a client against ``base``, e.g. ``http://127.0.0.1:8765``."""
        self.base = base
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar)
        )

    def request(
        self,
        path: str,
        method: str = 'GET',
        body: dict | None = None,
        *,
        token: str | None = TOKEN,
        headers: dict | None = None,
    ) -> Reply:
        """Make one request and return the reply, errors included.

        Args:
            path: Path on the server, with any query string.
            method: HTTP method.
            body: JSON body to send, if any.
            token: Value for the CSRF header; ``None`` omits the header.
            headers: Extra headers, which override the defaults.

        Returns:
            The :class:`Reply`, whatever the status.
        """
        data = None
        sent = dict(headers or {})
        if body is not None:
            data = json.dumps(body).encode()
            sent.setdefault('Content-Type', 'application/json')
        if token is not None and method not in ('GET', 'HEAD'):
            sent.setdefault('X-Session-Token', token)
        req = urllib.request.Request(
            self.base + path, data=data, method=method, headers=sent
        )
        try:
            with self.opener.open(req, timeout=30) as res:
                return Reply(res.status, res.read(), Headers(res.headers.items()))
        except urllib.error.HTTPError as err:
            return Reply(err.code, err.read(), Headers(err.headers.items()))

    def sign_in(self) -> Reply:
        """Follow the opening URL so the session cookie is set."""
        return self.request(f'/?token={TOKEN}')

    def wait_for_job(self, timeout: float = 120.0) -> dict:
        """Poll until the running job finishes, then return its snapshot.

        Args:
            timeout: Seconds to wait before failing the test.

        Returns:
            The final job snapshot.

        Raises:
            AssertionError: If the job has not settled within ``timeout``.
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = self.request('/api/job').json()
            if job and job['state'] in ('done', 'error'):
                return job
            time.sleep(0.1)
        raise AssertionError('the job never finished')


def _free_port() -> int:
    """Return a port that was free a moment ago."""
    with socket.socket() as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


@pytest.fixture
def app_home(tmp_path, monkeypatch):
    """Point the app's whole footprint at a temporary directory.

    Returns:
        The temporary app home, already holding settings that name a data
        directory with a small export in it.
    """
    home = tmp_path / 'home'
    home.mkdir()
    monkeypatch.setenv(paths.APP_DIR_ENV, str(home))
    # The developer's own sign-in lives outside the app home. Reading their
    # keychain blocks on a macOS permission dialog, and erase() would delete
    # their real Garmin token cache.
    monkeypatch.setattr(credentials, '_keyring', lambda: None)
    monkeypatch.setattr(auth, 'TOKEN_DIR', str(tmp_path / 'garmin_tokens'))

    # No test may reach Garmin. One that forgets to fake the client gets this
    # instead of the developer's own account.
    def no_garmin(**kwargs):
        raise RuntimeError('a test tried to build a real Garmin client')

    monkeypatch.setattr(auth, '_default_factory', no_garmin)
    data_dir = tmp_path / 'data'
    make_export(data_dir)
    paths.save_settings(paths.Settings(data_dir=str(data_dir), age=30, sex='F'))
    return home


@pytest.fixture
def live(app_home):
    """Start the real server on a free port and yield a client for it.

    Returns:
        A :class:`Client` already holding the session cookie.
    """
    import uvicorn

    app = create_app(TOKEN)
    port = _free_port()
    config = uvicorn.Config(app, host='127.0.0.1', port=port, log_level='error')
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 20
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.02)
    assert server.started, 'the server never came up'
    client = Client(f'http://127.0.0.1:{port}')
    client.sign_in()
    try:
        yield client
    finally:
        server.should_exit = True
        thread.join(timeout=20)
