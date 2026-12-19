"""The native window: the same loopback server, in a Mac window of its own.

``pywebview`` puts a ``WKWebView`` (Safari's engine) in a real macOS window —
title bar, Dock icon, menu bar — around the page the server already serves.
Nothing about the server changes: it is the same ``create_app`` the real-HTTP
test suite drives, bound to the same loopback address with the same four
defences, because any other process on this Mac can still reach
``127.0.0.1`` whether or not a window is open.
"""

from __future__ import annotations

import threading
import time
from importlib import resources

#: How long to wait for the server to accept connections before giving up.
STARTUP_TIMEOUT_S = 20.0

#: The smallest window the dashboards are laid out for.
MIN_SIZE = (1100, 720)


def _serve(app, host: str, port: int):
    """Start uvicorn on a daemon thread and wait until it is listening.

    Args:
        app: The ASGI application.
        host: The loopback address to bind.
        port: The port to bind.

    Returns:
        ``(server, thread)``.

    Raises:
        RuntimeError: If the server has not started within
            :data:`STARTUP_TIMEOUT_S`.
    """
    import uvicorn

    config = uvicorn.Config(app, host=host, port=port, log_level='warning')
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, name='server', daemon=True)
    thread.start()
    deadline = time.monotonic() + STARTUP_TIMEOUT_S
    while not server.started and time.monotonic() < deadline:
        if not thread.is_alive():
            break
        time.sleep(0.02)
    if not server.started:
        raise RuntimeError(f'The local server did not start on {host}:{port}.')
    return server, thread


def _menu(window):
    """The native menu: each item calls into the page's own controls."""
    from webview.menu import Menu, MenuAction, MenuSeparator

    def call(script: str):
        return lambda: window.evaluate_js(script)

    return [
        Menu(
            'File',
            [
                MenuAction('Sync from Garmin', call('NARApp.sync()')),
                MenuSeparator(),
                MenuAction('Export dashboards as HTML…', call('NARApp.exportHtml()')),
            ],
        ),
        Menu(
            'View',
            [
                MenuAction('Today', call("NARApp.showTab('today')")),
                MenuAction('Runs', call("NARApp.showTab('runs')")),
                MenuAction('Trends', call("NARApp.showTab('trends')")),
                MenuAction('Progress', call("NARApp.showTab('progress')")),
                MenuAction('Race', call("NARApp.showTab('race')")),
                MenuAction('Details', call("NARApp.showTab('details')")),
                MenuSeparator(),
                MenuAction('Settings', call("NARApp.showTab('settings')")),
            ],
        ),
    ]


def run(app, host: str, port: int, url: str, title: str = 'not a runner') -> None:
    """Serve ``app`` and show it in a native window until the window closes.

    Args:
        app: The ASGI application from ``server.create_app``.
        host: The loopback address to bind.
        port: The port to bind.
        url: The opening URL, session token included; the server swaps the
            token for a cookie on the first request and strips it from the
            address.
        title: The window title.

    Raises:
        ImportError: If ``pywebview`` is not installed.
    """
    import webview

    server, thread = _serve(app, host, port)
    try:
        # the archive download is a plain link; WKWebView drops it otherwise
        webview.settings['ALLOW_DOWNLOADS'] = True
        webview.settings['OPEN_EXTERNAL_LINKS_IN_BROWSER'] = True
        window = webview.create_window(
            title,
            url,
            width=1320,
            height=880,
            min_size=MIN_SIZE,
            text_select=True,
        )
        # the Dock icon when run from source; the .app bundle has its own .icns
        icon = resources.files('runner_app') / 'web' / 'icon.png'
        webview.start(menu=_menu(window), icon=str(icon))
    finally:
        server.should_exit = True
        thread.join(timeout=10)
