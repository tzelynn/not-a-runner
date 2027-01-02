"""The HTTP surface: one page, its scripts, and a handful of JSON endpoints.

Every route is guarded by :class:`runner_app.security.SessionGuard`, so there
is no unauthenticated surface at all beyond the favicon. Routes do three
things and no more: validate what came in, hand it to
:mod:`runner_app.tasks`, and return JSON. No analysis lives here, and no
formatting: the dashboards arrive as payloads the analysis already wrote.
"""

from __future__ import annotations

import contextlib
import tempfile
from dataclasses import asdict, replace
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from runner_app import credentials as creds
from runner_app import paths, security, tasks
from runner_app.jobs import JobBusy, JobRunner
from runner_app.paths import Settings

#: The page's files, by the path they are served at, with their media type.
#: A fixed table rather than a directory listing: nothing a request names is
#: ever joined onto a path.
STATIC = {
    '/': ('index.html', 'text/html; charset=utf-8'),
    '/app.css': ('app.css', 'text/css; charset=utf-8'),
    '/charts.js': ('charts.js', 'application/javascript; charset=utf-8'),
    '/render.js': ('render.js', 'application/javascript; charset=utf-8'),
}

#: Replaced, once, by the session token when ``app.js`` is served.
TOKEN_PLACEHOLDER = '__SESSION_TOKEN__'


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
    app.state.attempted = {}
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

    def _static(name: str, media: str):
        async def serve() -> Response:
            return Response(tasks.web_file(name), media_type=media)

        serve.__doc__ = f'Serve {name}.'
        return serve

    for route, (name, media) in STATIC.items():
        app.get(route)(_static(name, media))

    @app.get('/app.js')
    async def script(request: Request) -> Response:
        """Serve the script, with this session's token compiled into it.

        The token is the page's proof that a mutating request came from the
        app rather than from another site. Embedding it here is safe because
        this route needs the session cookie, and that cookie is
        ``SameSite=strict`` -- a cross-site ``<script src>`` arrives without
        it and is refused before reaching this handler.
        """
        source = tasks.web_file('app.js').replace(
            TOKEN_PLACEHOLDER, request.app.state.token, 1
        )
        return Response(source, media_type='application/javascript; charset=utf-8')

    @app.get('/favicon.ico')
    async def favicon() -> Response:
        """Answer the browser's favicon request without a redirect loop."""
        return Response(status_code=204)

    # --- state ------------------------------------------------------------

    @app.get('/api/status')
    async def status(request: Request) -> JSONResponse:
        """The settings, the account, the export and the running job."""
        settings = _settings(request)
        source, email = creds.status(settings.email)
        runner = _runner(request)
        return JSONResponse(
            {
                'settings': asdict(settings),
                'week_days': tasks.load_week_days(),
                'breaks': tasks.load_breaks(),
                'credentials': {
                    'source': source,
                    'email': email,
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

    # --- the dashboards ----------------------------------------------------

    def _refresh(request: Request, kind: str, task) -> bool:
        """Start a rebuild, unless one is running or the same one just failed.

        A running job is either the sync that will rebuild this anyway, or
        another rebuild; either way the page polls and picks the result up.
        A rebuild that failed is not retried until its inputs change, or the
        page would start it again on every load, forever.

        Returns:
            Whether a rebuild is under way.
        """
        runner = _runner(request)
        if runner.busy():
            return True
        signature = tasks.input_signature(_settings(request), kind)
        tried = request.app.state.attempted
        last = runner.snapshot(0)
        if (
            last is not None
            and last['kind'] == kind
            and last['state'] == 'error'
            and tried.get(kind) == signature
        ):
            return False
        tried[kind] = signature
        with contextlib.suppress(JobBusy):
            runner.start(kind, task)
        return True

    @app.get('/api/dashboard')
    async def dashboard(request: Request) -> JSONResponse:
        """The main dashboard, rebuilding it first when it is stale.

        A stale payload is returned as it stands with ``refreshing`` set, so
        the page can show it dimmed and swap the new one in when the job
        finishes, rather than showing nothing.
        """
        settings = _settings(request)
        payload, stale = tasks.dashboard(settings)
        refreshing = stale and _refresh(request, 'analyze', tasks.analyze(settings))
        return JSONResponse(
            {
                'payload': payload,
                'refreshing': bool(refreshing),
                'has_data': tasks.has_data(settings),
            }
        )

    @app.get('/api/race/dashboard')
    async def race_dashboard(request: Request) -> JSONResponse:
        """The race dashboard and the inputs it was projected from."""
        settings = _settings(request)
        payload, stale = tasks.race_dashboard(settings)
        params = tasks.load_race_params()
        refreshing = (
            stale
            and params is not None
            and _refresh(request, 'race', tasks.race(settings, params))
        )
        return JSONResponse(
            {'payload': payload, 'params': params, 'refreshing': bool(refreshing)}
        )

    @app.post('/api/export')
    async def export(request: Request) -> JSONResponse:
        """Save the dashboards as one offline HTML file in ~/Downloads."""
        try:
            path = tasks.export_html(_settings(request))
        except FileNotFoundError as exc:
            return _bad(str(exc), status=404)
        return JSONResponse({'path': str(path), 'name': path.name})

    # --- the jobs ---------------------------------------------------------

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
        """Pull anything new from Garmin, then rebuild every dashboard."""
        runner = _runner(request)
        settings = _settings(request)
        return _start(request, 'sync', tasks.sync(settings, runner.request_mfa))

    @app.post('/api/analyze')
    async def analyze(request: Request) -> JSONResponse:
        """Rebuild the dashboard from the CSVs on disk.

        There is no button for this: the page reaches it through the
        staleness check. It signs in to nothing, so a sync parked at the code
        prompt is cancelled rather than waited on.
        """
        return _start(request, 'analyze', tasks.analyze(_settings(request)))

    @app.post('/api/race')
    async def race(request: Request) -> JSONResponse:
        """Save the race and project it.

        The race is kept, so every later sync re-projects it without being
        asked. Like the analysis, this reads the export already on disk and
        touches Garmin nowhere -- which is why it never raises a code prompt,
        and cancels one it finds standing.
        """
        try:
            params = tasks.save_race_params(await _payload(request))
        except ValueError as exc:
            return _bad(str(exc))
        return _start(request, 'race', tasks.race(_settings(request), params))

    @app.delete('/api/race')
    async def forget_race(request: Request) -> JSONResponse:
        """Forget the saved race and its dashboard."""
        if _runner(request).busy():
            return _bad('Something is still running. Wait for it to finish.', 409)
        return JSONResponse({'removed': tasks.clear_race(_settings(request))})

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
        """Store the athlete's age, sex, data directory and run days.

        Any field left out of the body keeps its current value, so the
        run-day picker can save the days alone.
        """
        body = await _payload(request)
        current = _settings(request)

        run_days = current.run_days
        long_day = current.long_run_day
        if 'run_days' in body:
            raw_days = body.get('run_days')
            if raw_days is not None and not isinstance(raw_days, list):
                return _bad('Run days must be a list of weekdays, or null.')
            run_days = paths.normalise_run_days(raw_days)
            if raw_days and run_days is None:
                return _bad('Pick run days from Mon, Tue, Wed, Thu, Fri, Sat, Sun.')
        if 'long_run_day' in body:
            long_day = paths.normalise_weekday(body.get('long_run_day'))
            if body.get('long_run_day') and long_day is None:
                return _bad('The long-run day must be a weekday.')
        if long_day is not None and (run_days is None or long_day not in run_days):
            return _bad('The long-run day has to be one of your run days.')
        if 'age' not in body and 'sex' not in body and 'data_dir' not in body:
            saved = paths.save_settings(
                replace(current, run_days=run_days, long_run_day=long_day)
            )
            request.app.state.settings = saved
            return JSONResponse(asdict(saved))

        raw_age = body.get('age')
        age = None
        if raw_age not in (None, ''):
            try:
                age = int(raw_age)
            except TypeError, ValueError:
                return _bad('Age must be a whole number of years.')
            if not 10 <= age <= 100:
                return _bad('Age must be between 10 and 100.')

        # only when sent: a form without the field must not erase it
        threshold = current.threshold_hr
        if 'threshold_hr' in body:
            raw_threshold = body.get('threshold_hr')
            threshold = None
            if raw_threshold not in (None, ''):
                threshold = paths.normalise_threshold_hr(raw_threshold)
                if threshold is None:
                    low, high = paths.THRESHOLD_HR_RANGE
                    return _bad(
                        'Threshold heart rate must be a whole number between '
                        f'{low} and {high}.'
                    )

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
            replace(
                current,
                age=age,
                sex=sex,
                data_dir=str(resolved),
                run_days=run_days,
                long_run_day=long_day,
                threshold_hr=threshold,
            )
        )
        request.app.state.settings = saved
        return JSONResponse(asdict(saved))

    @app.post('/api/week-days')
    async def save_week_days(request: Request) -> JSONResponse:
        """Choose the run days for this week alone; the usual ones stand."""
        body = await _payload(request)
        try:
            saved = tasks.save_week_days(body.get('run_days'), body.get('long_run_day'))
        except ValueError as exc:
            return _bad(str(exc))
        return JSONResponse(saved)

    @app.delete('/api/week-days')
    async def forget_week_days(request: Request) -> JSONResponse:
        """Put this week back on the usual run days."""
        return JSONResponse({'removed': tasks.clear_week_days()})

    @app.post('/api/breaks')
    async def save_breaks(request: Request) -> JSONResponse:
        """Replace the list of breaks from running."""
        try:
            saved = tasks.save_breaks((await _payload(request)).get('breaks'))
        except ValueError as exc:
            return _bad(str(exc))
        return JSONResponse(saved)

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
        current = _settings(request)
        removed = creds.clear(current.email)
        request.app.state.settings = paths.save_settings(replace(current, email=None))
        return JSONResponse({'removed': removed})

    # --- data custody ----------------------------------------------------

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
