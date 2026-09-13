import socket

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
