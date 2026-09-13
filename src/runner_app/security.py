"""What keeps a localhost server from being a hole in the machine.

Binding to the loopback interface stops the network reaching the app, but it
does not stop a web page the user happens to have open, or another process on
the same machine, from talking to it. This module closes both:

* every request must carry the session token minted at start-up, so another
  local process cannot drive the app without the URL the user was handed;
* the ``Host`` header must name the loopback address, which is what defeats a
  DNS-rebinding attack -- a hostile page pointing its own domain at
  ``127.0.0.1`` fails this check even though the packets arrive;
* mutating requests must carry the token in a header as well as the cookie,
  which a cross-site form or image cannot do;
* every response ships a content-security policy that forbids loading
  anything from off the machine, so a report can never phone home.
"""

from __future__ import annotations

import secrets as _secrets
from urllib.parse import urlencode

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response

#: Cookie the browser keeps the session token in.
COOKIE_NAME = 'nar_session'
#: Header a mutating request must repeat the token in.
HEADER_NAME = 'X-Session-Token'
#: Query parameter the launcher puts the token in, once, in the opening URL.
QUERY_NAME = 'token'

#: Host names that mean "this machine". Anything else is a rebinding attempt.
LOOPBACK_HOSTS = frozenset({'127.0.0.1', 'localhost', '::1', '[::1]'})

#: No external anything. The reports are self-contained inline HTML and SVG,
#: so only inline styles need allowing -- never inline script.
CSP = (
    "default-src 'none'; "
    "img-src 'self' data:; "
    "style-src 'self' 'unsafe-inline'; "
    "script-src 'self'; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "frame-src 'self'; "
    "form-action 'self'; "
    "frame-ancestors 'self'; "
    "base-uri 'none'"
)

SECURITY_HEADERS = {
    'Content-Security-Policy': CSP,
    'Referrer-Policy': 'no-referrer',
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'SAMEORIGIN',
    'Permissions-Policy': (
        'geolocation=(), camera=(), microphone=(), interest-cohort=()'
    ),
    'Cache-Control': 'no-store',
}


def new_token() -> str:
    """Mint a fresh session token.

    Returns:
        A URL-safe random string, regenerated every time the app starts so a
        token left in a shell history cannot open a later session.
    """
    return _secrets.token_urlsafe(32)


def host_is_loopback(host_header: str | None) -> bool:
    """Whether a ``Host`` header names this machine.

    Args:
        host_header: The raw header value, possibly with a port.

    Returns:
        ``True`` for the loopback names, ``False`` for everything else --
        including a hostile domain that resolves to ``127.0.0.1``.
    """
    if not host_header:
        return False
    host = host_header.strip()
    if host.startswith('['):  # bracketed IPv6, with or without a port
        closing = host.find(']')
        host = host[: closing + 1] if closing != -1 else host
    elif ':' in host:
        host = host.rsplit(':', 1)[0]
    return host.lower() in LOOPBACK_HOSTS


class SessionGuard(BaseHTTPMiddleware):
    """Rejects any request that is not this session's own browser."""

    #: Paths served without a token, so the browser can be told what is wrong.
    OPEN_PATHS = frozenset({'/favicon.ico'})

    def __init__(self, app, token: str) -> None:
        """Wrap ``app`` with the guard.

        Args:
            app: The ASGI application to protect.
            token: The session token minted by :func:`new_token`.
        """
        super().__init__(app)
        self.token = token

    def _matches(self, candidate: str | None) -> bool:
        """Constant-time comparison of ``candidate`` against the token."""
        if not candidate:
            return False
        return _secrets.compare_digest(candidate, self.token)

    async def dispatch(self, request: Request, call_next):
        """Apply every check, then stamp the security headers on the reply.

        Args:
            request: The incoming request.
            call_next: The rest of the stack.

        Returns:
            The downstream response, or a 403 explaining the refusal.
        """
        if not host_is_loopback(request.headers.get('host')):
            return self._deny(
                'This app only answers to 127.0.0.1. The address you used '
                'points somewhere else.'
            )

        path = request.url.path
        if path not in self.OPEN_PATHS:
            refusal = self._authenticate(request)
            if refusal is not None:
                return refusal

        query_token = request.query_params.get(QUERY_NAME)
        if query_token and self._matches(query_token):
            # Take the token out of the address bar so it stops being copied
            # into bookmarks, screenshots and shell history.
            params = {k: v for k, v in request.query_params.items() if k != QUERY_NAME}
            target = path + (f'?{urlencode(params)}' if params else '')
            response = RedirectResponse(target, status_code=303)
            self._set_cookie(response)
            return self._harden(response)

        response = await call_next(request)
        if self._matches(request.cookies.get(COOKIE_NAME)) is False:
            self._set_cookie(response)
        return self._harden(response)

    def _authenticate(self, request: Request) -> Response | None:
        """Return a refusal for an unauthenticated request, else ``None``."""
        cookie_ok = self._matches(request.cookies.get(COOKIE_NAME))
        query_ok = self._matches(request.query_params.get(QUERY_NAME))
        if not (cookie_ok or query_ok):
            return self._deny(
                'This page needs the address the app printed when it started. '
                'Restart it, or copy that URL across in full.'
            )
        # A cross-site form can forge a cookie-bearing POST but cannot set a
        # custom header; requiring one is what makes that forgery fail.
        if request.method not in ('GET', 'HEAD', 'OPTIONS') and not self._matches(
            request.headers.get(HEADER_NAME)
        ):
            return self._deny('That request did not come from this app.')
        return None

    def _set_cookie(self, response: Response) -> None:
        """Attach the session cookie to ``response``."""
        response.set_cookie(
            COOKIE_NAME,
            self.token,
            httponly=True,
            samesite='strict',
            secure=False,  # loopback HTTP; the token never leaves the machine
            path='/',
        )

    def _deny(self, detail: str) -> Response:
        """Build a hardened 403 carrying ``detail``."""
        return self._harden(JSONResponse({'error': detail}, status_code=403))

    def _harden(self, response: Response) -> Response:
        """Stamp the security headers onto ``response`` and return it."""
        for key, value in SECURITY_HEADERS.items():
            response.headers[key] = value
        return response
