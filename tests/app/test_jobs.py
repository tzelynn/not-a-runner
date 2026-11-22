import threading
import time

import pytest

from runner_app import jobs


def _settle(runner, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        snap = runner.snapshot(0)
        if snap and snap['state'] in (jobs.DONE, jobs.ERROR):
            return snap
        time.sleep(0.01)
    raise AssertionError('the job never settled')


def test_a_job_runs_on_its_own_thread_and_reports_what_it_said():
    runner = jobs.JobRunner()
    started = threading.Event()

    def task(log):
        started.set()
        log('first')
        log('second')
        return {'value': 7}

    runner.start('analyze', task)
    assert started.wait(5)
    snap = _settle(runner)
    assert snap['kind'] == 'analyze'
    assert snap['result'] == {'value': 7}
    assert snap['lines'] == ['first', 'second']
    assert snap['finished_at'] is not None


def test_only_the_unseen_log_lines_come_back():
    runner = jobs.JobRunner()

    def task(log):
        log('a')
        log('b')
        log('c')
        return {}

    runner.start('analyze', task)
    snap = _settle(runner)
    assert snap['lines'] == ['a', 'b', 'c']
    assert runner.snapshot(2)['lines'] == ['c']
    assert runner.snapshot(3)['lines'] == []
    assert runner.snapshot(99)['lines'] == []


def test_a_failing_task_is_reported_not_lost():
    runner = jobs.JobRunner()

    def task(log):
        raise ValueError('the export is unreadable')

    runner.start('analyze', task)
    snap = _settle(runner)
    assert snap['state'] == jobs.ERROR
    assert 'the export is unreadable' in snap['error']
    assert any('unreadable' in line for line in snap['lines'])


def test_a_second_job_is_refused_while_the_first_runs():
    runner = jobs.JobRunner()
    release = threading.Event()
    runner.start('sync', lambda log: {'released': release.wait(5)})
    assert runner.busy()
    with pytest.raises(jobs.JobBusy, match='sync run is already in progress'):
        runner.start('analyze', lambda log: {})
    release.set()
    _settle(runner)
    assert not runner.busy()
    runner.start('analyze', lambda log: {'ok': True})
    assert _settle(runner)['result'] == {'ok': True}


def test_the_worker_waits_for_a_multi_factor_code_and_then_continues():
    runner = jobs.JobRunner()
    seen = {}

    def task(log):
        seen['code'] = runner.request_mfa('MFA one-time code: ')
        return {'signed_in': True}

    runner.start('sync', task)
    deadline = time.monotonic() + 5
    while runner.snapshot(0)['state'] != jobs.AWAITING_MFA:
        assert time.monotonic() < deadline, 'never asked for a code'
        time.sleep(0.01)
    assert runner.busy()
    assert runner.submit_mfa(' 123456 ') is True
    snap = _settle(runner)
    assert seen['code'] == '123456'
    assert snap['result'] == {'signed_in': True}
    assert snap['state'] == jobs.DONE


def test_a_code_nobody_asked_for_is_refused():
    runner = jobs.JobRunner()
    assert runner.submit_mfa('123456') is False
    runner.start('analyze', lambda log: {})
    _settle(runner)
    assert runner.submit_mfa('123456') is False


def test_the_worker_gives_up_when_no_code_arrives(monkeypatch):
    monkeypatch.setattr(jobs, 'MFA_TIMEOUT_S', 0.2)
    runner = jobs.JobRunner()
    runner.start('sync', lambda log: {'code': runner.request_mfa()})
    snap = _settle(runner)
    assert snap['state'] == jobs.ERROR
    assert 'No multi-factor code' in snap['error']


def _park_at_mfa(runner, kind='sync'):
    """Start a job and wait until it is sitting at the code prompt."""
    runner.start(kind, lambda log: {'code': runner.request_mfa()})
    deadline = time.monotonic() + 5
    while runner.snapshot(0)['state'] != jobs.AWAITING_MFA:
        assert time.monotonic() < deadline, 'never asked for a code'
        time.sleep(0.01)
    return runner


def test_a_race_displaces_a_standing_code_prompt_instead_of_queueing_behind_it():
    # This is what made a race projection look like it wanted a Garmin code:
    # the box came from a sync parked at the prompt, not from the race, which
    # is written from the CSVs on disk. The race takes the runner and the
    # prompt goes with the sync that raised it.
    runner = _park_at_mfa(jobs.JobRunner())

    runner.start('race', lambda log: {'ok': True})
    snap = _settle(runner)

    assert snap['kind'] == 'race'
    assert snap['state'] == jobs.DONE
    assert snap['result'] == {'ok': True}
    assert snap['lines'][0] == jobs.DISPLACED_NOTE


def test_a_displaced_sync_does_not_write_its_farewell_into_the_new_job():
    # The cancelled worker unwinds while the next job is already current, so
    # its error has to go to its own log or the race reports a Garmin failure
    # it never had.
    runner = _park_at_mfa(jobs.JobRunner())

    runner.start('analyze', lambda log: {})
    snap = _settle(runner)

    # Its own note and nothing else -- no 'the sync stopped', no traceback.
    assert snap['lines'] == [jobs.DISPLACED_NOTE]
    assert snap['error'] is None


def test_a_second_sync_still_waits_for_the_code_the_first_one_asked_for():
    # The one job that does sign in is the one job the prompt should stop:
    # starting another sign-in behind it answers nothing.
    runner = _park_at_mfa(jobs.JobRunner())

    with pytest.raises(jobs.JobBusy) as refusal:
        runner.start('sync', lambda log: {})

    assert 'multi-factor code' in str(refusal.value)
    assert 'nothing but syncing needs Garmin' in str(refusal.value)
    runner.cancel_mfa()
    _settle(runner)


def test_cancelling_the_code_prompt_frees_the_runner():
    runner = _park_at_mfa(jobs.JobRunner())

    assert runner.cancel_mfa() is True
    snap = _settle(runner)
    assert snap['state'] == jobs.ERROR
    assert 'cancelled' in snap['error']
    assert 'no Garmin sign-in' in snap['error']
    assert runner.busy() is False
    # And the work that never needed Garmin now runs.
    runner.start('race', lambda log: {'ok': True})
    assert _settle(runner)['result'] == {'ok': True}


def test_cancelling_when_nothing_is_waiting_is_refused():
    runner = jobs.JobRunner()
    assert runner.cancel_mfa() is False
    runner.start('analyze', lambda log: {})
    _settle(runner)
    assert runner.cancel_mfa() is False


def test_a_cancelled_prompt_does_not_poison_the_next_sync():
    runner = _park_at_mfa(jobs.JobRunner())
    runner.cancel_mfa()
    _settle(runner)

    _park_at_mfa(runner)
    assert runner.submit_mfa('654321') is True
    assert _settle(runner)['result'] == {'code': '654321'}


def test_an_idle_runner_has_nothing_to_report():
    assert jobs.JobRunner().snapshot(0) is None


def test_the_log_does_not_grow_without_bound(monkeypatch):
    monkeypatch.setattr(jobs, 'MAX_LINES', 10)
    runner = jobs.JobRunner()

    def task(log):
        for i in range(50):
            log(str(i))
        return {}

    runner.start('analyze', task)
    snap = _settle(runner)
    assert len(snap['lines']) == 10
    assert snap['lines'][-1] == '49'
