"""The HTTP surface: one page, a handful of JSON endpoints, and the reports.

Every route is guarded by :class:`runner_app.security.SessionGuard`, so there
is no unauthenticated surface at all beyond the favicon. Routes do three
things and no more: validate what came in, hand it to
:mod:`runner_app.tasks`, and return JSON. No analysis lives here.
"""

from __future__ import annotations

import tempfile
from dataclasses import asdict, replace
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from runner_app import credentials as creds
from runner_app import paths, security, tasks, ui
from runner_app.jobs import JobBusy, JobRunner
from runner_app.paths import Settings

#: Media types for the files the output directory is allowed to hand back.
DOWNLOAD_TYPES = {
    '.csv': 'text/csv; charset=utf-8',
    '.md': 'text/markdown; charset=utf-8',
    '.html': 'text/html; charset=utf-8',
    '.png': 'image/png',
    '.json': 'application/json',
}


def create_app(token: str | None = None) -> FastAPI:
    """Build the application.

    Args:
        token: The session token to require. A fresh one is minted when this
            is ``None``, which is what the launcher does.

    Returns:
        A configured :class:`~fastapi.FastAPI` instance. The token in force is
        on ``app.state.token``, because the launcher needs it to build the URL
        it opens.
    """
    app = FastAPI(title='not a runner', docs_url=None, redoc_url=None, openapi_url=None)
    app.state.token = token or security.new_token()
    app.state.settings = paths.load_settings()
    app.state.runner = JobRunner()
    app.add_middleware(security.SessionGuard, token=app.state.token)
    _register(app)
    return app


def _settings(request: Request) -> Settings:
    """Return the settings currently in force."""
    return request.app.state.settings


def _runner(request: Request) -> JobRunner:
    """Return the app's job runner."""
    return request.app.state.runner


def _bad(detail: str, status: int = 400) -> JSONResponse:
    """Build an error response the UI knows how to show.

    Args:
        detail: The message, written for the person reading it.
        status: HTTP status to send it with.

    Returns:
        A JSON response carrying ``{'error': detail}``.
    """
    return JSONResponse({'error': detail}, status_code=status)


async def _payload(request: Request) -> dict:
    """Read a JSON body, treating an absent or malformed one as empty.

    Args:
        request: The incoming request.

    Returns:
        The decoded mapping, or ``{}``.
    """
    try:
        body = await request.json()
    except Exception:  # noqa: BLE001 - an empty body is normal here
        return {}
    return body if isinstance(body, dict) else {}


def _register(app: FastAPI) -> None:  # noqa: C901 - a flat table of routes
    """Attach every route to ``app``.

    Args:
        app: The application to register on.
    """
    # --- the page ---------------------------------------------------------

    @app.get('/')
    async def index() -> Response:
        """Serve the single page."""
        return Response(ui.PAGE, media_type='text/html; charset=utf-8')

    @app.get('/app.css')
    async def stylesheet() -> Response:
        """Serve the stylesheet."""
        return Response(ui.STYLE, media_type='text/css; charset=utf-8')

    @app.get('/app.js')
    async def script(request: Request) -> Response:
        """Serve the script, with this session's token compiled into it.

        The token is the page's proof that a mutating request came from the
        app rather than from another site. Embedding it here is safe because
        this route needs the session cookie, and that cookie is
        ``SameSite=strict`` -- a cross-site ``<script src>`` arrives without
        it and is refused before reaching this handler.
        """
        preamble = f'const TOKEN = {request.app.state.token!r};\n'.replace("'", '"')
        return Response(
            preamble + ui.SCRIPT, media_type='application/javascript; charset=utf-8'
        )

    @app.get('/favicon.ico')
    async def favicon() -> Response:
        """Answer the browser's favicon request without a redirect loop."""
        return Response(status_code=204)

    # --- state ------------------------------------------------------------

    @app.get('/api/status')
    async def status(request: Request) -> JSONResponse:
        """Everything the dashboard renders in one call."""
        settings = _settings(request)
        pair = creds.load()
        runner = _runner(request)
        return JSONResponse(
            {
                'settings': asdict(settings),
                'credentials': {
                    'source': pair.source,
                    'email': pair.email,
                    'keychain': creds.keychain_available(),
                },
                'data': tasks.data_summary(settings),
                'job': runner.snapshot(0),
                'busy': runner.busy(),
            }
        )

    @app.get('/api/job')
    async def job(request: Request, since: int = 0) -> JSONResponse:
        """Report the running job, with the log lines after ``since``."""
        return JSONResponse(_runner(request).snapshot(since))

    # --- the three things the app does -------------------------------------

    def _start(request: Request, kind: str, task) -> JSONResponse:
        """Start a job, or explain why it cannot start."""
        runner = _runner(request)
        try:
            started = runner.start(kind, task)
        except JobBusy as exc:
            return _bad(str(exc), status=409)
        return JSONResponse(runner.snapshot(0) or asdict(started))

    @app.post('/api/sync')
    async def sync(request: Request) -> JSONResponse:
        """Pull anything new from Garmin into the CSVs."""
        runner = _runner(request)
        settings = _settings(request)
        return _start(request, 'sync', tasks.sync(settings, runner.request_mfa))

    @app.post('/api/analyze')
    async def analyze(request: Request) -> JSONResponse:
        """Run the full analysis and write the training report.

        Reads the CSVs already on disk and signs in to nothing, so a sync
        parked at the code prompt is cancelled rather than waited on.
        """
        return _start(request, 'analyze', tasks.analyze(_settings(request)))

    @app.post('/api/race')
    async def race(request: Request) -> JSONResponse:
        """Project a race and write the race report.

        Like the analysis, this is written from the export already on disk and
        touches Garmin nowhere -- which is why it never raises a code prompt,
        and cancels one it finds standing.
        """
        try:
            params = tasks.parse_race_params(await _payload(request))
        except ValueError as exc:
            return _bad(str(exc))
        return _start(request, 'race', tasks.race(_settings(request), params))

    @app.post('/api/mfa')
    async def mfa(request: Request) -> JSONResponse:
        """Hand a multi-factor code to a sync that is waiting for one."""
        code = (await _payload(request)).get('code') or ''
        if not _runner(request).submit_mfa(code):
            return _bad('Nothing is waiting for a code right now.', status=409)
        return JSONResponse({'ok': True})

    @app.delete('/api/mfa')
    async def cancel_mfa(request: Request) -> JSONResponse:
        """Abandon a sync that is waiting for a multi-factor code.

        The Cancel button beside Submit, for a prompt the user cannot answer:
        without it the only ways out are waiting out ``MFA_TIMEOUT_S`` or
        restarting. Starting an analysis or a race projection cancels it too,
        since neither touches Garmin.
        """
        if not _runner(request).cancel_mfa():
            return _bad('Nothing is waiting for a code right now.', status=409)
        return JSONResponse({'cancelled': True})

    # --- settings and credentials -----------------------------------------

    @app.post('/api/settings')
    async def save_settings(request: Request) -> JSONResponse:
        """Store the athlete's age, sex and data directory."""
        body = await _payload(request)
        current = _settings(request)

        raw_age = body.get('age')
        age = None
        if raw_age not in (None, ''):
            try:
                age = int(raw_age)
            except TypeError, ValueError:
                return _bad('Age must be a whole number of years.')
            if not 10 <= age <= 100:
                return _bad('Age must be between 10 and 100.')

        sex = str(body.get('sex') or current.sex).upper()
        if sex not in ('M', 'F'):
            return _bad('Sex must be M or F.')

        data_dir = str(body.get('data_dir') or current.data_dir).strip()
        if not data_dir:
            return _bad('The data directory cannot be blank.')
        resolved = Path(data_dir).expanduser()
        if not resolved.is_absolute():
            return _bad('Give the data directory as an absolute path.')
        try:
            resolved.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            return _bad(f'That directory cannot be used: {exc}')

        saved = paths.save_settings(
            replace(current, age=age, sex=sex, data_dir=str(resolved))
        )
        request.app.state.settings = saved
        return JSONResponse(asdict(saved))

    @app.post('/api/credentials')
    async def save_credentials(request: Request) -> JSONResponse:
        """Put a Garmin e-mail and password in the OS keychain."""
        body = await _payload(request)
        try:
            pair = creds.store(body.get('email') or '', body.get('password') or '')
        except RuntimeError as exc:
            return _bad(str(exc))
        current = _settings(request)
        request.app.state.settings = paths.save_settings(
            replace(current, email=pair.email)
        )
        return JSONResponse({'source': pair.source, 'email': pair.email})

    @app.delete('/api/credentials')
    async def forget_credentials(request: Request) -> JSONResponse:
        """Delete the keychain entry this app created."""
        removed = creds.clear()
        current = _settings(request)
        request.app.state.settings = paths.save_settings(replace(current, email=None))
        return JSONResponse({'removed': removed})

    # --- the reports and the files beside them ----------------------------

    @app.get('/report/{which}')
    async def report(request: Request, which: str) -> Response:
        """Serve a generated report as a page of its own."""
        names = tasks.REPORTS.get(which)
        if names is None:
            return _bad('There is no report by that name.', status=404)
        path = _settings(request).out_path / names[0]
        if not path.is_file():
            return _bad(
                'That report has not been written yet. Run the analysis first.',
                status=404,
            )
        return FileResponse(path, media_type='text/html; charset=utf-8')

    @app.get('/download/{name}')
    async def download(request: Request, name: str) -> Response:
        """Serve one file from the output directory.

        The name is matched against the directory listing rather than joined
        onto it, so no request can name a path at all, traversal or otherwise.
        """
        out_dir = _settings(request).out_path
        if not out_dir.is_dir():
            return _bad('Nothing has been written yet.', status=404)
        match = next((p for p in out_dir.iterdir() if p.name == name), None)
        if match is None or not match.is_file():
            return _bad('No such file.', status=404)
        media = DOWNLOAD_TYPES.get(match.suffix.lower(), 'application/octet-stream')
        return FileResponse(match, media_type=media, filename=match.name)

    @app.get('/api/archive')
    async def archive(request: Request) -> Response:
        """Hand back a zip of everything the app holds."""
        staging = Path(tempfile.mkdtemp(prefix='not-a-runner-archive-'))
        try:
            bundle = tasks.archive(_settings(request), staging)
        except FileNotFoundError as exc:
            return _bad(str(exc), status=404)
        return FileResponse(bundle, media_type='application/zip', filename=bundle.name)

    @app.post('/api/erase')
    async def erase(request: Request) -> JSONResponse:
        """Delete every local trace of the user's data."""
        if _runner(request).busy():
            return _bad(
                'Something is still running. Wait for it to finish.', status=409
            )
        body = await _payload(request)
        forget = bool(body.get('forget_credentials', True))
        result = tasks.erase(_settings(request), forget_credentials=forget)
        if forget:
            current = _settings(request)
            request.app.state.settings = paths.save_settings(
                replace(current, email=None)
            )
        return JSONResponse(result)
