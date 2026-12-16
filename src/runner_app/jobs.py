"""One background job at a time, with a log the UI can poll and an MFA gate.

Syncing and analysing both take minutes, so they run on a worker thread while
the page stays responsive. The UI polls :meth:`JobRunner.snapshot` for new log
lines rather than holding a stream open -- there is exactly one client, on the
same machine, and polling removes a whole class of connection-state bugs.

The MFA gate is the reason this module exists at all: ``garmin_export.auth``
asks for the code through a blocking callable, which on a command line is
:func:`input`. Here that callable parks the worker on an event until the user
types the code into the page.
"""

from __future__ import annotations

import threading
import traceback
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

#: Job lifecycle states.
RUNNING = 'running'
AWAITING_MFA = 'awaiting_mfa'
DONE = 'done'
ERROR = 'error'

#: The one job kind that signs in to Garmin. Everything else reads the export
#: already on disk, so nothing else can ever ask for a code.
SYNC = 'sync'

#: How long the worker waits for an MFA code before giving up, in seconds.
MFA_TIMEOUT_S = 300.0

#: How long to wait for a displaced worker to unwind out of the code prompt.
MFA_RELEASE_TIMEOUT_S = 5.0

#: Logged first by a job that took the runner from a sync parked at the code
#: prompt, so the log says why the sync stopped.
DISPLACED_NOTE = (
    'A sync was waiting for a Garmin multi-factor code; it was cancelled so '
    'this could run. Nothing was downloaded, and this reads only the export '
    'already on disk.'
)

#: Most log lines kept for one job. Long syncs log one line per failure only,
#: so this is generous; the cap exists so a pathological run cannot grow
#: without bound.
MAX_LINES = 2000


@dataclass
class Job:
    """A single background run and everything the UI needs to show it.

    Attributes:
        id: Unique identifier, so a stale page cannot poll a finished job's
            successor by accident.
        kind: ``'sync'``, ``'analyze'`` or ``'race'``.
        state: One of :data:`RUNNING`, :data:`AWAITING_MFA`, :data:`DONE`,
            :data:`ERROR`.
        started_at: When the job began, ``HH:MM:SS``.
        finished_at: When it ended, or ``None`` while it runs.
        lines: Log lines emitted so far.
        result: The task's return value once it has one.
        error: The exception message when ``state`` is :data:`ERROR`.
        stage: What the job is doing now, in a few words, for the progress
            pill -- set by the task through its logger's ``stage``.
    """

    id: str
    kind: str
    state: str = RUNNING
    started_at: str = ''
    finished_at: str | None = None
    lines: list[str] = field(default_factory=list)
    result: dict | None = None
    error: str | None = None
    stage: str | None = None


class JobBusy(RuntimeError):
    """Raised when a job is asked for while another is still running."""


class MfaAbandoned(RuntimeError):
    """Raised out of the code prompt when it is cancelled or times out.

    Distinct from any other sync failure because what follows differs: a
    failed pull still analyses the export on disk, but a prompt abandoned
    because another job displaced it must unwind at once -- analysing then
    would run underneath the job that displaced it.
    """


class JobRunner:
    """Runs one task at a time on a worker thread and records what it said."""

    def __init__(self) -> None:
        """Create an idle runner."""
        self._lock = threading.Lock()
        self._job: Job | None = None
        self._thread: threading.Thread | None = None
        self._mfa_event = threading.Event()
        self._mfa_code: str | None = None
        self._mfa_cancelled = False

    # --- lifecycle --------------------------------------------------------

    def busy(self) -> bool:
        """Whether a job is currently running or waiting for an MFA code."""
        with self._lock:
            return self._job is not None and self._job.state in (RUNNING, AWAITING_MFA)

    def start(self, kind: str, fn: Callable[[Callable[[str], None]], dict]) -> Job:
        """Start ``fn`` on a worker thread.

        A standing multi-factor prompt does not block a job that needs no
        Garmin sign-in. Only a sync ever signs in, so anything else cancels
        the prompt and takes the runner -- the code box belongs to the sync it
        came from, and goes when the sync does.

        Args:
            kind: Job kind, used by the UI to label the run.
            fn: The task. It is called with one argument, a logger taking a
                message string, and returns a result mapping.

        Returns:
            The newly created :class:`Job`.

        Raises:
            JobBusy: If another job is still running.
        """
        displaced = self._displace_mfa_prompt() if kind != SYNC else False
        with self._lock:
            if self._job is not None and self._job.state in (RUNNING, AWAITING_MFA):
                if self._job.state == AWAITING_MFA:
                    # Only a second sync reaches this now, and there the
                    # standing prompt is the answer: enter that code rather
                    # than starting another sign-in behind it.
                    raise JobBusy(
                        f'The {self._job.kind} run is waiting for a '
                        'multi-factor code. Enter it, or cancel the prompt, '
                        'and try again \u2014 nothing but syncing needs Garmin.'
                    )
                raise JobBusy(f'A {self._job.kind} run is already in progress.')
            job = Job(
                id=uuid.uuid4().hex,
                kind=kind,
                started_at=datetime.now().strftime('%H:%M:%S'),
            )
            if displaced:
                job.lines.append(DISPLACED_NOTE)
            self._job = job
            self._mfa_event.clear()
            self._mfa_code = None
            self._mfa_cancelled = False

        def emit(message: str) -> None:
            # Bound to this job, not to whichever job is current: a displaced
            # worker unwinding out of the code prompt must not write its
            # farewell into the log of the job that displaced it.
            self._append(job, message)

        def stage(message: str) -> None:
            with self._lock:
                job.stage = str(message)
            self._append(job, message)

        emit.stage = stage  # type: ignore[attr-defined]

        def runner() -> None:
            try:
                result = fn(emit)
            except Exception as exc:  # noqa: BLE001 - every failure is reported
                with self._lock:
                    job.error = f'{type(exc).__name__}: {exc}'
                    job.state = ERROR
                    job.finished_at = datetime.now().strftime('%H:%M:%S')
                emit(job.error)
                for line in traceback.format_exc().splitlines()[-6:]:
                    emit(line)
            else:
                with self._lock:
                    job.result = result if isinstance(result, dict) else {}
                    job.state = DONE
                    job.finished_at = datetime.now().strftime('%H:%M:%S')

        thread = threading.Thread(target=runner, name=f'job-{kind}', daemon=True)
        self._thread = thread
        thread.start()
        return job

    def log(self, message: str) -> None:
        """Append one line to the running job's log.

        Args:
            message: The line to record. Lines beyond :data:`MAX_LINES` drop
                the oldest.
        """
        with self._lock:
            job = self._job
        self._append(job, message)

    def _append(self, job: Job | None, message: str) -> None:
        """Append one line to ``job``'s own log.

        Args:
            job: The job the line belongs to, or ``None`` for no job at all.
            message: The line to record. Lines beyond :data:`MAX_LINES` drop
                the oldest.
        """
        if job is None:
            return
        with self._lock:
            job.lines.append(str(message))
            if len(job.lines) > MAX_LINES:
                del job.lines[: len(job.lines) - MAX_LINES]

    # --- multi-factor authentication --------------------------------------

    def request_mfa(self, _prompt: str = '') -> str:
        """Block until the user submits an MFA code, then return it.

        This is the callable handed to ``garmin_export.auth.get_client`` in
        place of :func:`input`.

        Args:
            _prompt: The prompt text the caller would have printed. Ignored --
                the page asks its own question.

        Returns:
            The code the user typed.

        Raises:
            RuntimeError: If the prompt is cancelled, or no code arrives
                within :data:`MFA_TIMEOUT_S`.
        """
        with self._lock:
            if self._job is not None:
                self._job.state = AWAITING_MFA
        self.log('Garmin asked for a multi-factor code.')
        got = self._mfa_event.wait(MFA_TIMEOUT_S)
        with self._lock:
            code = self._mfa_code
            cancelled = self._mfa_cancelled
            if self._job is not None and self._job.state == AWAITING_MFA:
                self._job.state = RUNNING
        if cancelled:
            raise MfaAbandoned(
                'The multi-factor prompt was cancelled, so the sync stopped. '
                'Nothing was downloaded, and the export already on disk is '
                'untouched \u2014 analysing it needs no Garmin sign-in.'
            )
        if not got or not code:
            raise MfaAbandoned(
                'No multi-factor code was entered in time; the sync was '
                'abandoned. Start it again when you have the code to hand.'
            )
        return code

    def submit_mfa(self, code: str) -> bool:
        """Hand an MFA code to a worker that is waiting for one.

        Args:
            code: The code the user typed.

        Returns:
            ``True`` if a worker was waiting, ``False`` otherwise.
        """
        with self._lock:
            waiting = self._job is not None and self._job.state == AWAITING_MFA
            if waiting:
                self._mfa_code = (code or '').strip()
        if waiting:
            self._mfa_event.set()
        return waiting

    def cancel_mfa(self) -> bool:
        """Release a worker parked at the MFA prompt without a code.

        Without this the only ways out of a prompt the user cannot answer are
        waiting :data:`MFA_TIMEOUT_S` or restarting the process, and until then
        the runner counts as busy -- so an analysis or a race projection, which
        need no Garmin sign-in at all, are refused behind a Garmin prompt.

        Returns:
            ``True`` if a worker was waiting, ``False`` otherwise.
        """
        with self._lock:
            waiting = self._job is not None and self._job.state == AWAITING_MFA
            if waiting:
                self._mfa_code = None
                self._mfa_cancelled = True
        if waiting:
            self._mfa_event.set()
        return waiting

    def _displace_mfa_prompt(self) -> bool:
        """Cancel a standing code prompt and wait for its worker to unwind.

        This is what keeps the Garmin code box out of the analysis and the
        race projection. Neither signs in to anything, so a prompt they did
        not raise must not stand in front of them -- and it cannot simply be
        ignored either, because the sync it belongs to would then write the
        CSVs underneath whichever job displaced it.

        Returns:
            ``True`` if a prompt was standing and was cancelled, ``False``
            if there was none.
        """
        if not self.cancel_mfa():
            return False
        with self._lock:
            thread = self._thread
        if thread is not None:
            thread.join(MFA_RELEASE_TIMEOUT_S)
        return True

    # --- reporting --------------------------------------------------------

    def snapshot(self, since: int = 0) -> dict | None:
        """Describe the current job, with the log lines after ``since``.

        Args:
            since: Index of the first log line the caller has not seen.

        Returns:
            A JSON-safe mapping, or ``None`` when no job has ever run.
        """
        with self._lock:
            job = self._job
            if job is None:
                return None
            start = max(0, min(int(since), len(job.lines)))
            return {
                'id': job.id,
                'kind': job.kind,
                'state': job.state,
                'started_at': job.started_at,
                'finished_at': job.finished_at,
                'stage': job.stage,
                'lines': list(job.lines[start:]),
                'next_line': len(job.lines),
                'result': job.result,
                'error': job.error,
            }
