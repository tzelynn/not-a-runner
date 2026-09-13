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

#: How long the worker waits for an MFA code before giving up, in seconds.
MFA_TIMEOUT_S = 300.0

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
    """

    id: str
    kind: str
    state: str = RUNNING
    started_at: str = ''
    finished_at: str | None = None
    lines: list[str] = field(default_factory=list)
    result: dict | None = None
    error: str | None = None


class JobBusy(RuntimeError):
    """Raised when a job is asked for while another is still running."""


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

        Args:
            kind: Job kind, used by the UI to label the run.
            fn: The task. It is called with one argument, a logger taking a
                message string, and returns a result mapping.

        Returns:
            The newly created :class:`Job`.

        Raises:
            JobBusy: If another job is still running.
        """
        with self._lock:
            if self._job is not None and self._job.state in (RUNNING, AWAITING_MFA):
                if self._job.state == AWAITING_MFA:
                    # Naming the block matters: nothing but the sync ever asks
                    # Garmin for anything, so a code prompt left standing in
                    # front of an analysis looks like the analysis wanting one.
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
            self._job = job
            self._mfa_event.clear()
            self._mfa_code = None
            self._mfa_cancelled = False

        def runner() -> None:
            try:
                result = fn(self.log)
            except Exception as exc:  # noqa: BLE001 - every failure is reported
                with self._lock:
                    job.error = f'{type(exc).__name__}: {exc}'
                    job.state = ERROR
                    job.finished_at = datetime.now().strftime('%H:%M:%S')
                self.log(job.error)
                for line in traceback.format_exc().splitlines()[-6:]:
                    self.log(line)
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
            if self._job is None:
                return
            self._job.lines.append(str(message))
            if len(self._job.lines) > MAX_LINES:
                del self._job.lines[: len(self._job.lines) - MAX_LINES]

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
            raise RuntimeError(
                'The multi-factor prompt was cancelled, so the sync stopped. '
                'Nothing was downloaded, and the export already on disk is '
                'untouched \u2014 analysing it needs no Garmin sign-in.'
            )
        if not got or not code:
            raise RuntimeError(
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
                'lines': list(job.lines[start:]),
                'next_line': len(job.lines),
                'result': job.result,
                'error': job.error,
            }
