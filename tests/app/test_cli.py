import socket
import threading

import pytest

from runner_app import cli


@pytest.mark.parametrize(
    'host', ['127.0.0.1', '127.0.0.2', 'localhost', '::1', '0:0:0:0:0:0:0:1']
)
def test_the_loopback_addresses_are_allowed(host):
    assert cli.is_loopback(host)


@pytest.mark.parametrize(
    'host', ['0.0.0.0', '192.168.1.14', '::', 'example.com', '', 'garmin.com']
)
def test_everything_routable_is_not(host):
    assert not cli.is_loopback(host)


def test_the_launcher_refuses_to_serve_the_network(capsys):
    assert cli.main(['--host', '0.0.0.0']) == 2
    printed = capsys.readouterr().out
    assert 'Refusing to listen on 0.0.0.0' in printed
    assert 'health data' in printed


def test_a_free_port_is_actually_free():
    port = cli.free_port('127.0.0.1', 8765)
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(('127.0.0.1', port))


def test_a_busy_port_is_stepped_over():
    with socket.socket() as taken:
        taken.bind(('127.0.0.1', 0))
        taken.listen(1)
        busy = taken.getsockname()[1]
        assert cli.free_port('127.0.0.1', busy) != busy


def test_the_opening_url_carries_a_token_and_the_browser_is_not_forced(
    capsys, monkeypatch, tmp_path
):
    from runner_app import paths

    monkeypatch.setenv(paths.APP_DIR_ENV, str(tmp_path))
    opened = []
    monkeypatch.setattr('webbrowser.open', opened.append)

    import uvicorn

    monkeypatch.setattr(uvicorn, 'run', lambda *a, **k: None)

    assert cli.main(['--no-browser']) == 0
    printed = capsys.readouterr().out
    assert 'http://127.0.0.1:' in printed
    assert '?token=' in printed
    assert opened == []


def test_the_launcher_gets_the_next_rebuild_ready(monkeypatch, tmp_path):
    from runner_app import tasks

    _no_serving(monkeypatch, tmp_path)
    warmed = threading.Event()
    monkeypatch.setattr(tasks, 'warm_up', lambda settings: warmed.set())
    assert cli.main(['--no-browser']) == 0
    assert warmed.wait(5)


@pytest.fixture(autouse=True)
def _no_warm_up(monkeypatch):
    # started from a checkout, the launcher would read the developer's own runs
    from runner_app import tasks

    monkeypatch.setattr(tasks, 'warm_up', lambda settings: None)


def _no_serving(monkeypatch, tmp_path):
    from runner_app import paths

    monkeypatch.setenv(paths.APP_DIR_ENV, str(tmp_path))
    import uvicorn

    served = []
    monkeypatch.setattr(uvicorn, 'run', lambda *a, **k: served.append(k))
    opened = []
    monkeypatch.setattr('webbrowser.open', opened.append)
    return served, opened


def test_the_app_opens_in_its_own_window_by_default(monkeypatch, tmp_path):
    from runner_app import window

    served, opened = _no_serving(monkeypatch, tmp_path)
    shown = []
    monkeypatch.setattr(
        window, 'run', lambda app, host, port, url: shown.append((host, url))
    )
    assert cli.main([]) == 0
    assert len(shown) == 1
    host, url = shown[0]
    # the window gets the same loopback server and the same one-off key
    assert host == '127.0.0.1'
    assert url.startswith('http://127.0.0.1:') and '?token=' in url
    assert served == [] and opened == []


def test_browser_mode_serves_without_a_window(monkeypatch, tmp_path, capsys):
    from runner_app import window

    served, _ = _no_serving(monkeypatch, tmp_path)
    monkeypatch.setattr(window, 'run', lambda *a: pytest.fail('no window wanted'))
    monkeypatch.setattr(
        'threading.Timer', lambda *a, **k: type('T', (), {'start': lambda self: None})()
    )
    assert cli.main(['--browser']) == 0
    assert served and served[0]['host'] == '127.0.0.1'
    assert 'http://127.0.0.1:' in capsys.readouterr().out


def test_the_window_refuses_nothing_the_server_would_not(monkeypatch):
    # The window wraps the same app; the loopback refusal happens before it.
    from runner_app import window

    monkeypatch.setattr(window, 'run', lambda *a: pytest.fail('never reached'))
    assert cli.main(['--host', '0.0.0.0']) == 2
