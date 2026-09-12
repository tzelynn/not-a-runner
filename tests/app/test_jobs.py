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
