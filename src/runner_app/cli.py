"""Start the local app in its window, or explain why it will not start.

The launcher is deliberately small and deliberately strict: it refuses to bind
anywhere but the loopback interface. That refusal is the single most important
line in the package -- a hosted copy of this app would be asking strangers for
their Garmin password.
"""

from __future__ import annotations

import argparse
import ipaddress
import socket
import threading
import webbrowser

DEFAULT_PORT = 8765
#: Ports tried, in order, before giving up on the default.
PORT_ATTEMPTS = 20


def is_loopback(host: str) -> bool:
    """Whether ``host`` names this machine and only this machine.

    Args:
        host: A host name or IP literal.

    Returns:
        ``True`` for ``localhost`` and any address in the loopback ranges.
    """
    if host in ('localhost', 'localhost.'):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def free_port(host: str, preferred: int) -> int:
    """Find a port to listen on, starting from ``preferred``.

    Args:
        host: The interface to bind.
        preferred: The port to try first.

    Returns:
        A port that was free a moment ago. Falls back to an
        operating-system-assigned port when the whole preferred range is busy.
    """
    for candidate in range(preferred, preferred + PORT_ATTEMPTS):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((host, candidate))
            except OSError:
                continue
            return candidate
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.bind((host, 0))
        return probe.getsockname()[1]


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser.

    Returns:
        The parser for the ``not-a-runner`` console script.
    """
    parser = argparse.ArgumentParser(
        prog='not-a-runner',
        description=(
            'Open the app for syncing and reading your Garmin running history. '
            'It listens on the loopback interface only; nothing is uploaded '
            'anywhere.'
        ),
    )
    parser.add_argument(
        '--port',
        type=int,
        default=DEFAULT_PORT,
        help=f'Port to listen on; the next free one is used if busy. '
        f'Default {DEFAULT_PORT}.',
    )
    parser.add_argument(
        '--host',
        default='127.0.0.1',
        help='Loopback address to bind. Anything routable is refused.',
    )
    parser.add_argument(
        '--browser',
        action='store_true',
        help='Open the app in your default browser instead of its own window '
        '(for development, and for platforms without a native window).',
    )
    parser.add_argument(
        '--no-browser',
        action='store_true',
        help='Serve and print the address only: no window, no browser.',
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Start the server and open the window (or the browser) at it.

    Args:
        argv: Argument list to parse. ``None`` reads ``sys.argv[1:]``.

    Returns:
        A process exit status: 0 on a clean shutdown, 2 when the requested
        host is not a loopback address.
    """
    args = build_parser().parse_args(argv)

    if not is_loopback(args.host):
        print(
            f'Refusing to listen on {args.host}. This app holds Garmin '
            'credentials and health data and is only ever served to the '
            'machine it runs on.'
        )
        return 2

    import uvicorn

    from runner_app import tasks
    from runner_app.server import create_app

    app = create_app()
    port = free_port(args.host, args.port)
    url = f'http://{args.host}:{port}/?token={app.state.token}'
    threading.Thread(
        target=tasks.warm_up, args=(app.state.settings,), name='warm-up', daemon=True
    ).start()

    if not (args.browser or args.no_browser):
        try:
            from runner_app import window
        except ImportError:  # pragma: no cover - pywebview is a base dependency
            window = None
        if window is not None:
            try:
                window.run(app, args.host, port, url)
                return 0
            except ImportError:
                print(
                    'No native window is available here; opening your browser instead.',
                    flush=True,
                )

    # Flushed explicitly: when the launcher's output is piped rather than
    # attached to a terminal, the address would otherwise sit in the buffer
    # until shutdown -- which is precisely when it is no longer any use.
    print('not a runner is running on this machine only.', flush=True)
    print(f'  {url}', flush=True)
    print(
        'The address carries a one-off key; it changes every time you start.',
        flush=True,
    )
    print('Press Ctrl-C to stop.', flush=True)

    if not args.no_browser:
        # Give uvicorn a moment to bind before the browser knocks.
        threading.Timer(0.8, webbrowser.open, args=(url,)).start()

    uvicorn.run(app, host=args.host, port=port, log_level='warning')
    return 0
