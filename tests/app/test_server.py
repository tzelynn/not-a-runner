"""End-to-end checks against a live server, over real HTTP."""

import datetime as dt
import time
from pathlib import Path

from runner_app import paths, security, tasks

from .conftest import TOKEN, Client

# --- the guard -------------------------------------------------------------


def test_the_page_loads_once_the_opening_url_has_been_followed(live):
    reply = live.request('/')
    assert reply.status == 200
    assert '<title>not a runner</title>' in reply.body


def test_a_client_without_the_token_gets_nothing(live):
    stranger = Client(live.base)
    for path in (
        '/',
        '/app.js',
        '/render.js',
        '/api/status',
        '/api/dashboard',
        '/api/race/dashboard',
    ):
        reply = stranger.request(path)
        assert reply.status == 403, path
        assert 'error' in reply.json()


def test_the_token_is_taken_out_of_the_address_bar(live):
    fresh = Client(live.base)
    reply = fresh.request(f'/?token={TOKEN}')
    assert reply.status == 200
    # the redirect landed on the bare path, and the cookie carries the session
    names = {cookie.name for cookie in fresh.jar}
    assert security.COOKIE_NAME in names
    assert fresh.request('/').status == 200


def test_a_wrong_token_is_refused(live):
    stranger = Client(live.base)
    assert stranger.request('/?token=not-the-token').status == 403


def test_a_rebinding_host_header_is_refused_even_with_the_cookie(live):
    reply = live.request('/api/status', headers={'Host': 'rebind.attacker.test'})
    assert reply.status == 403
    assert '127.0.0.1' in reply.json()['error']


def test_a_mutating_request_without_the_header_is_refused(live):
    # exactly what a cross-site form can do: cookie yes, custom header no
    reply = live.request('/api/analyze', 'POST', {}, token=None)
    assert reply.status == 403
    assert 'did not come from this app' in reply.json()['error']


def test_every_response_carries_the_security_headers(live):
    for path in ('/', '/app.css', '/charts.js', '/api/status', '/api/dashboard'):
        headers = live.request(path).headers
        assert headers['Content-Security-Policy'] == security.CSP
        assert headers['X-Content-Type-Options'] == 'nosniff'
        assert headers['Referrer-Policy'] == 'no-referrer'
        assert headers['Cache-Control'] == 'no-store'


def test_the_session_cookie_cannot_be_read_by_script_or_sent_cross_site(live):
    fresh = Client(live.base)
    fresh.request(f'/?token={TOKEN}')
    cookie = next(c for c in fresh.jar if c.name == security.COOKIE_NAME)
    assert cookie.value == TOKEN
    # HttpOnly keeps it away from script; SameSite=strict is what makes a
    # cross-site request arrive without it, which is why /app.js is safe
    assert cookie.has_nonstandard_attr('HttpOnly')
    assert cookie.get_nonstandard_attr('SameSite', '').lower() == 'strict'


def test_the_script_carries_the_token_and_needs_the_cookie_to_be_fetched(live):
    reply = live.request('/app.js')
    assert reply.status == 200
    assert f"const TOKEN = '{TOKEN}';" in reply.body
    # a cross-site <script src> arrives without the SameSite=strict cookie
    assert Client(live.base).request('/app.js').status == 403


# --- status ----------------------------------------------------------------


def test_the_status_describes_the_export_on_disk(live):
    data = live.request('/api/status').json()
    assert data['data']['activities']['rows'] == 2
    assert data['data']['activities']['latest'].startswith('2026-01-08')
    assert data['data']['wellness']['rows'] == 2
    assert data['data']['streams'] == 2
    assert data['settings']['age'] == 30
    assert data['settings']['sex'] == 'F'
    assert data['busy'] is False
    assert data['job'] is None


def test_the_status_never_returns_a_password(live):
    body = live.request('/api/status').body
    assert 'password' not in body.lower()


# --- the dashboards --------------------------------------------------------


def _build(live):
    """Ask for the dashboard and wait for the rebuild that request starts."""
    first = live.request('/api/dashboard').json()
    if first['refreshing']:
        job = live.wait_for_job()
        assert job['state'] == 'done', job['error']
    return live.request('/api/dashboard').json()


def test_a_first_visit_builds_the_dashboard_while_the_page_waits(live):
    first = live.request('/api/dashboard').json()
    assert first == {'payload': None, 'refreshing': True, 'has_data': True}
    job = live.wait_for_job()
    assert job['kind'] == 'analyze'
    assert job['state'] == 'done', job['error']
    assert job['result']['runs'] == 2

    second = live.request('/api/dashboard').json()
    assert second['refreshing'] is False
    payload = second['payload']
    assert payload['kind'] == 'dashboard'
    assert payload['schema_version'] >= 1
    assert payload['summary']['runs'] == 2


def test_a_fresh_dashboard_is_served_without_rebuilding_it(live):
    _build(live)
    before = live.request('/api/job').json()['id']
    again = live.request('/api/dashboard').json()
    assert again['refreshing'] is False
    assert live.request('/api/job').json()['id'] == before


def test_new_data_on_disk_makes_the_dashboard_stale(live):
    import os

    _build(live)
    data_dir = Path(live.request('/api/status').json()['data']['data_dir'])
    later = time.time() + 5
    os.utime(data_dir / 'activities.csv', (later, later))
    reply = live.request('/api/dashboard').json()
    # the stale payload is still served, so the page can show it dimmed
    assert reply['payload'] is not None
    assert reply['refreshing'] is True
    assert live.wait_for_job()['state'] == 'done'


def test_a_payload_from_another_schema_is_rebuilt_and_never_served(live):
    import json

    from runner_app import paths, tasks

    _build(live)
    settings = paths.load_settings()
    for name in tasks.PAYLOADS.values():
        old = {'schema_version': 1, 'week': {'volume': {'done_easy_share': 0.8}}}
        (settings.out_path / name).write_text(json.dumps(old), encoding='utf-8')

    # the page cannot draw the old shape, so it must not be handed it
    assert live.request('/api/race/dashboard').json()['payload'] is None
    assert live.request('/api/export', 'POST', {}).status == 404
    reply = live.request('/api/dashboard').json()
    assert reply == {'payload': None, 'refreshing': True, 'has_data': True}
    assert live.wait_for_job()['state'] == 'done'
    assert live.request('/api/dashboard').json()['payload']['week'] is not None


def test_choosing_run_days_rebuilds_the_week_on_them(live):
    _build(live)
    reply = live.request(
        '/api/settings',
        'POST',
        {'run_days': ['tue', 'Thu', 'Sun'], 'long_run_day': 'Sun'},
    )
    assert reply.status == 200
    assert reply.json()['run_days'] == ['Tue', 'Thu', 'Sun']
    assert reply.json()['long_run_day'] == 'Sun'
    assert reply.json()['age'] == 30  # a partial update keeps the rest
    assert live.request('/api/dashboard').json()['refreshing'] is True
    assert live.wait_for_job()['state'] == 'done'


def test_run_days_reject_what_is_not_a_weekday(live):
    reply = live.request('/api/settings', 'POST', {'run_days': ['Funday']})
    assert reply.status == 400
    reply = live.request(
        '/api/settings', 'POST', {'run_days': ['Tue'], 'long_run_day': 'Sat'}
    )
    assert reply.status == 400


def test_days_for_this_week_leave_the_usual_days_alone(live, app_home):
    live.request('/api/settings', 'POST', {'run_days': ['Tue', 'Sat']})
    _build(live)
    reply = live.request(
        '/api/week-days', 'POST', {'run_days': ['sun', 'Wed'], 'long_run_day': 'Sun'}
    )
    assert reply.status == 200
    status = live.request('/api/status').json()
    assert status['settings']['run_days'] == ['Tue', 'Sat']
    assert status['week_days']['run_days'] == ['Wed', 'Sun']
    assert status['week_days']['long_run_day'] == 'Sun'

    board = _build(live)
    assert board['payload']['week_inputs'] == status['week_days']
    assert board['refreshing'] is False

    # undoing it deletes the file, and the week still has to be rebuilt
    assert live.request('/api/week-days', 'DELETE').json() == {'removed': True}
    assert live.request('/api/status').json()['week_days'] is None
    assert live.request('/api/dashboard').json()['refreshing'] is True
    assert live.wait_for_job()['state'] == 'done'


def test_days_for_this_week_reject_what_cannot_be_run(live):
    for body in (
        {},
        {'run_days': []},
        {'run_days': 'Tue'},
        {'run_days': ['Tue', 'Funday']},
        {'run_days': ['Tue'], 'long_run_day': 'Sat'},
    ):
        assert live.request('/api/week-days', 'POST', body).status == 400, body
    assert not paths.week_days_path().exists()


def test_days_for_one_week_expire_on_monday(live):
    import json

    from runner_app import tasks

    stored = tasks.save_week_days(['Tue'])
    assert tasks.load_week_days() == stored
    stored['week_start'] = '2020-01-06'
    paths.week_days_path().write_text(json.dumps(stored), encoding='utf-8')
    assert tasks.load_week_days() is None
    paths.week_days_path().write_text('not json', encoding='utf-8')
    assert tasks.load_week_days() is None


def test_a_break_is_stored_and_replans_both_dashboards(live):
    from runner_app import tasks

    _build(live)
    today = dt.date.today()
    entry = {
        'start': (today + dt.timedelta(days=10)).isoformat(),
        'end': (today + dt.timedelta(days=20)).isoformat(),
        'retained': 0,
    }
    reply = live.request('/api/breaks', 'POST', {'breaks': [entry]})
    assert reply.status == 200 and reply.json() == [entry]
    assert live.request('/api/status').json()['breaks'] == [entry]
    assert _build(live)['payload']['break_inputs'] == [entry]
    # forgetting a race leaves the break: it is not part of the race
    live.request('/api/race', 'DELETE')
    assert tasks.load_breaks() == [entry]
    # removing it makes the plan stale again
    assert live.request('/api/breaks', 'POST', {'breaks': []}).json() == []
    assert live.request('/api/dashboard').json()['refreshing'] is True
    assert live.wait_for_job()['state'] == 'done'


def test_breaks_reject_what_cannot_be_planned_around(live):
    cases = [
        ('soon', 'list of dates'),
        ([{'start': 'soon'}], 'Unreadable date'),
        ([{'start': '2026-12-10', 'end': '2026-12-01'}], 'end before it starts'),
        ([{'start': '2026-12-01', 'end': '2062-12-01'}], 'a year long'),
        ([{'start': '2026-12-01', 'retained': '4'}], 'fraction from 0 to 1'),
    ]
    for breaks, expected in cases:
        reply = live.request('/api/breaks', 'POST', {'breaks': breaks})
        assert reply.status == 400, breaks
        assert expected in reply.json()['error'], breaks
    assert not paths.breaks_path().exists()


def test_days_away_saved_with_an_old_race_are_carried_over(app_home):
    import json

    from runner_app import tasks

    end = (dt.date.today() + dt.timedelta(days=30)).isoformat()
    old = {'start': end, 'end': end, 'retained': 0.4}
    paths.race_path().parent.mkdir(parents=True, exist_ok=True)
    race = {'race_date': '2030-01-01', 'distance': 'half', 'unavailable': [old]}
    paths.race_path().write_text(json.dumps(race), encoding='utf-8')
    # editing the race drops the field, so they have to be moved before that
    tasks.save_race_params({'race_date': '2030-02-01', 'distance': 'half'})
    assert tasks.load_breaks() == [old]


def test_a_break_long_over_is_forgotten(app_home):
    from runner_app import tasks

    def ago(days):
        return (dt.date.today() - dt.timedelta(days=days)).isoformat()

    assert tasks.save_breaks([{'start': ago(30), 'end': ago(30)}]) == []
    # a long one still shapes the way back
    assert len(tasks.save_breaks([{'start': ago(40), 'end': ago(20)}])) == 1


def test_a_failed_rebuild_is_not_retried_on_every_page_load(live, monkeypatch):
    from runner_app import tasks

    def broken(settings):
        def task(log):
            raise RuntimeError('the analysis fell over')

        return task

    monkeypatch.setattr(tasks, 'analyze', broken)
    assert live.request('/api/dashboard').json()['refreshing'] is True
    failed = live.wait_for_job()
    assert failed['state'] == 'error'
    again = live.request('/api/dashboard').json()
    assert again['refreshing'] is False
    assert live.request('/api/job').json()['id'] == failed['id']


def test_a_dashboard_with_no_export_is_not_rebuilt(live, app_home, tmp_path):
    empty = tmp_path / 'empty'
    live.request('/api/settings', 'POST', {'data_dir': str(empty)})
    assert live.request('/api/dashboard').json() == {
        'payload': None,
        'refreshing': False,
        'has_data': False,
    }
    assert live.request('/api/job').json() is None


def test_a_second_run_is_refused_while_one_is_in_flight(live, monkeypatch):
    import threading

    from runner_app import tasks

    release = threading.Event()
    monkeypatch.setattr(
        tasks, 'analyze', lambda settings: lambda log: {'held': release.wait(20)}
    )
    assert live.request('/api/analyze', 'POST', {}).status == 200
    second = live.request('/api/analyze', 'POST', {})
    assert second.status == 409
    assert 'already in progress' in second.json()['error']
    release.set()
    assert live.wait_for_job()['state'] == 'done'


def test_the_report_routes_are_gone(live):
    for path in ('/report/analysis', '/download/run_detail.csv'):
        assert live.request(path).status == 404, path


# --- syncing: pull, analyse, re-project, as one job -------------------------


def _fake_garmin(monkeypatch, pull=None):
    """Stand in for the account and the pull; the rest runs for real."""
    from garmin_export import auth
    from garmin_export import cli as export_cli
    from runner_app import credentials as creds

    monkeypatch.setattr(
        creds,
        'load',
        lambda email=None: creds.Credentials('a@b.test', 'pw', creds.KEYCHAIN),
    )
    monkeypatch.setattr(auth, 'get_client', lambda **kwargs: object())

    def run_pull(client, data_dir, state_path, today, logger=print):
        if pull is not None:
            pull()
        return {'activities': 0, 'streams': 0, 'wellness_days': 0, 'errors': 0}

    monkeypatch.setattr(export_cli, 'run_pull', run_pull)


def test_a_sync_pulls_then_rebuilds_the_dashboard_and_the_race(live, monkeypatch):
    from runner_app import tasks

    _fake_garmin(monkeypatch)
    tasks.save_race_params({'race_date': '2027-06-05', 'distance': 'half'})

    started = live.request('/api/sync', 'POST', {})
    assert started.status == 200
    job = live.wait_for_job()
    # one job, still a sync: the code-prompt rules apply to all of it
    assert job['kind'] == 'sync'
    assert job['state'] == 'done', job['error']
    assert job['stage'] == 'Done'
    assert job['result']['pull']['errors'] == 0
    assert job['result']['analysis']['runs'] == 2
    assert 'race' in job['result']

    board = live.request('/api/dashboard').json()
    assert board['refreshing'] is False
    assert board['payload']['kind'] == 'dashboard'
    race = live.request('/api/race/dashboard').json()
    assert race['refreshing'] is False
    assert race['payload']['kind'] == 'race_dashboard'
    assert race['params']['distance'] == 'half'


def test_a_sync_that_brings_nothing_new_rebuilds_nothing(live, monkeypatch):
    import os

    from runner_app import tasks

    _fake_garmin(monkeypatch)
    tasks.save_race_params({'race_date': '2027-06-05', 'distance': 'half'})
    live.request('/api/sync', 'POST', {})
    assert 'analysis' in live.wait_for_job()['result']

    live.request('/api/sync', 'POST', {})
    job = live.wait_for_job()
    assert job['state'] == 'done', job['error']
    assert 'analysis' not in job['result'] and 'race' not in job['result']

    # anything new on disk, and the next one does the work again
    data = Path(live.request('/api/status').json()['data']['data_dir'])
    later = time.time() + 5
    os.utime(data / 'wellness_daily.csv', (later, later))
    live.request('/api/sync', 'POST', {})
    result = live.wait_for_job()['result']
    assert 'analysis' in result and 'race' in result


def test_a_sync_reprojects_a_race_last_projected_on_another_day(live, monkeypatch):
    import json

    from runner_app import tasks

    _fake_garmin(monkeypatch)
    tasks.save_race_params({'race_date': '2027-06-05', 'distance': 'half'})
    live.request('/api/sync', 'POST', {})
    live.wait_for_job()
    path = paths.load_settings().out_path / tasks.PAYLOADS['race']
    payload = json.loads(path.read_text())
    payload['generated_at'] = '2020-01-01T08:00'
    path.write_text(json.dumps(payload))
    live.request('/api/sync', 'POST', {})
    assert 'race' in live.wait_for_job()['result']


def test_a_sync_signs_in_with_the_keychain_credentials(live, monkeypatch):
    # The real get_client, with only the Garmin library faked: the password is
    # in the keychain and nowhere in the environment, so it must be passed on.
    from garmin_export import auth

    real_get_client = auth.get_client
    _fake_garmin(monkeypatch)
    monkeypatch.setattr(auth, 'get_client', real_get_client)
    monkeypatch.setattr(auth, 'load_dotenv', lambda *a, **k: None)
    monkeypatch.delenv('GARMIN_EMAIL', raising=False)
    monkeypatch.delenv('GARMIN_PASSWORD', raising=False)
    logins = []

    class Garmin:
        def __init__(self, email=None, password=None, prompt_mfa=None):
            self.pair = (email, password)
            self.garth = self

        def login(self, tokenstore=None):
            if tokenstore:
                raise FileNotFoundError('no tokens')
            logins.append(self.pair)

        def dump(self, path):
            pass

    monkeypatch.setattr(auth, '_default_factory', Garmin)
    live.request('/api/sync', 'POST', {})
    job = live.wait_for_job()
    assert job['state'] == 'done', job['error']
    assert job['result']['pull_error'] is None
    assert logins == [('a@b.test', 'pw')]


def test_a_sync_with_a_live_session_never_touches_the_keychain(live, monkeypatch):
    # Garmin's cached session lasts about a year. Reading the password anyway
    # put a macOS permission dialog in front of every sync.
    from garmin_export import auth
    from runner_app import credentials as creds

    real_get_client = auth.get_client
    _fake_garmin(monkeypatch)
    monkeypatch.setattr(auth, 'get_client', real_get_client)

    def forbidden(email=None):
        raise AssertionError('read the keychain with a working session')

    monkeypatch.setattr(creds, 'load', forbidden)

    class Garmin:
        def login(self, tokenstore=None):
            assert tokenstore

    monkeypatch.setattr(auth, '_default_factory', Garmin)
    live.request('/api/sync', 'POST', {})
    job = live.wait_for_job()
    assert job['state'] == 'done', job['error']
    assert job['result']['pull_error'] is None


def test_saving_or_forgetting_a_race_rebuilds_the_week(live):
    from runner_app import paths, tasks

    live.request('/api/dashboard')
    assert live.wait_for_job()['state'] == 'done'
    settings = paths.load_settings()
    assert tasks.dashboard(settings)[1] is False

    tasks.save_race_params({'race_date': '2099-06-07', 'distance': 'half'})
    assert tasks.dashboard(settings)[1] is True
    assert live.request('/api/dashboard').json()['refreshing'] is True
    assert live.wait_for_job()['state'] == 'done'
    board, stale = tasks.dashboard(settings)
    assert stale is False
    assert board['race']['date'] == '2099-06-07'

    # forgetting deletes the file, so no newer timestamp gives it away
    tasks.clear_race(settings)
    assert tasks.dashboard(settings)[1] is True


def test_a_failed_pull_still_rebuilds_from_what_is_on_disk(live, monkeypatch):
    def down():
        raise ConnectionError('Garmin is down')

    _fake_garmin(monkeypatch, pull=down)
    live.request('/api/sync', 'POST', {})
    job = live.wait_for_job()
    assert job['state'] == 'done', job['error']
    assert 'Garmin is down' in job['result']['pull_error']
    assert job['result']['analysis']['runs'] == 2
    assert live.request('/api/dashboard').json()['payload'] is not None


def test_syncing_without_credentials_fails_with_an_explanation(live, monkeypatch):
    from runner_app import credentials as creds

    monkeypatch.setattr(
        creds, 'load', lambda email=None: creds.Credentials(None, None, creds.NONE)
    )
    live.request('/api/sync', 'POST', {})
    job = live.wait_for_job()
    assert job['state'] == 'error'
    assert 'No Garmin credentials' in job['error']


# --- the race form ---------------------------------------------------------


def test_the_race_form_rejects_what_it_cannot_use(live):
    cases = [
        ({}, 'Pick a race date'),
        ({'race_date': 'soon', 'distance': 'half'}, 'Unreadable race date'),
        ({'race_date': '2027-01-01', 'distance': '3k'}, 'Pick a distance'),
        (
            {
                'race_date': '2027-01-01',
                'distance': 'half',
                'goal_time': '1:35:00',
                'goal_pace': '4:30',
            },
            'not both',
        ),
        (
            {'race_date': '2027-01-01', 'distance': 'half', 'goal_time': 'quickly'},
            'not a time',
        ),
        (
            {'race_date': '2027-01-01', 'distance': 'half', 'temp_c': 'warm'},
            'must be a number',
        ),
    ]
    for payload, expected in cases:
        reply = live.request('/api/race', 'POST', payload)
        assert reply.status == 400, payload
        assert expected in reply.json()['error'], payload


def test_a_race_the_history_cannot_support_is_refused_in_words(live):
    reply = live.request(
        '/api/race', 'POST', {'race_date': '2027-06-05', 'distance': 'half'}
    )
    assert reply.status == 200
    job = live.wait_for_job()
    assert job['state'] == 'done', job['error']
    # two 5-minute runs are not a training history; the dashboard says so
    # rather than inventing a prediction
    assert job['result']['refused']
    race = live.request('/api/race/dashboard').json()
    assert race['payload']['prediction'] is None
    assert race['payload']['refusal']


def test_the_race_is_kept_and_can_be_forgotten(live, app_home):
    race = {'race_date': '2027-06-05', 'distance': '10k', 'goal_time': '45:00'}
    assert live.request('/api/race', 'POST', race).status == 200
    live.wait_for_job()
    saved = paths.race_path()
    assert saved.is_file()
    assert saved.parent == app_home
    params = live.request('/api/race/dashboard').json()['params']
    assert params['distance'] == '10k'
    assert params['goal_time'] == '45:00'

    assert live.request('/api/race', 'DELETE').json() == {'removed': True}
    assert not saved.exists()
    after = live.request('/api/race/dashboard').json()
    assert after == {'payload': None, 'params': None, 'refreshing': False}


def test_a_rejected_race_is_not_saved(live):
    live.request('/api/race', 'POST', {'race_date': 'soon', 'distance': 'half'})
    assert not paths.race_path().exists()


# --- settings --------------------------------------------------------------


def test_settings_are_saved_and_survive_a_reload(live, app_home, tmp_path):
    target = tmp_path / 'elsewhere'
    reply = live.request(
        '/api/settings', 'POST', {'age': 42, 'sex': 'M', 'data_dir': str(target)}
    )
    assert reply.status == 200
    assert reply.json()['age'] == 42
    assert target.is_dir()
    assert paths.load_settings().age == 42
    assert live.request('/api/status').json()['settings']['data_dir'] == str(target)


def test_settings_reject_what_the_analysis_cannot_use(live):
    cases = [
        ({'age': 'thirty'}, 'whole number'),
        ({'age': 300}, 'between 10 and 100'),
        ({'sex': 'yes'}, 'must be M or F'),
        ({'data_dir': 'relative/path'}, 'absolute path'),
    ]
    for payload, expected in cases:
        reply = live.request('/api/settings', 'POST', payload)
        assert reply.status == 400, payload
        assert expected in reply.json()['error'], payload


def test_a_threshold_heart_rate_is_saved_kept_and_cleared(live):
    def post(**body):
        return live.request('/api/settings', 'POST', body)

    assert post(age=30, threshold_hr='185').json()['threshold_hr'] == 185
    assert tasks._config(paths.load_settings()).hr_threshold == 185
    # a save that does not mention it, and a run-days save, both leave it alone
    assert post(age=31).json()['threshold_hr'] == 185
    assert post(run_days=['Tue']).json()['threshold_hr'] == 185
    assert post(age=31, threshold_hr='').json()['threshold_hr'] is None
    for bad in ('fast', 40, 300):
        reply = post(age=31, threshold_hr=bad)
        assert reply.status == 400
        assert 'between 100 and 220' in reply.json()['error']


def test_a_blank_age_means_no_age_rather_than_an_error(live):
    reply = live.request('/api/settings', 'POST', {'age': ''})
    assert reply.status == 200
    assert reply.json()['age'] is None


# --- files, archive and erasure --------------------------------------------


def test_there_is_nothing_to_export_before_a_dashboard_exists(live):
    reply = live.request('/api/export', 'POST', {})
    assert reply.status == 404
    assert 'Sync first' in reply.json()['error']


def test_the_export_is_one_offline_file_without_the_session_key(
    live, monkeypatch, tmp_path
):
    import re

    from runner_app import server, tasks

    monkeypatch.setenv('HOME', str(tmp_path / 'user'))
    _build(live)
    reply = live.request('/api/export', 'POST', {})
    assert reply.status == 200
    out = Path(reply.json()['path'])
    assert out.parent == tmp_path / 'user' / 'Downloads'
    page = out.read_text(encoding='utf-8')

    # the payload and the renderer are in it; the app's own script is not
    assert '<script type="application/json" id="payload">' in page
    assert tasks.web_file('render.js') in page
    assert tasks.web_file('charts.js') in page
    assert 'NAR.mountExport()' in page
    assert tasks.web_file('app.js') not in page
    assert 'async function api(' not in page
    for secret in (TOKEN, server.TOKEN_PLACEHOLDER, 'X-Session-Token'):
        assert secret not in page, secret
    # nothing in it reaches off the file
    assert not re.search(r'(src|href)\s*=\s*["\']?(https?:)?//', page)
    assert not re.search(r'<script[^>]+src=', page)
    assert not re.search(r'<link[^>]+href=', page)


def test_an_activity_name_cannot_close_the_payload_element(tmp_path):
    from runner_app import tasks

    text = tasks._inline_json({'name': '</script><script>alert(1)</script>'})
    assert '</script' not in text
    import json

    assert json.loads(text)['name'].startswith('</script>')


def test_the_archive_is_a_zip_of_everything_held(live):
    reply = live.request('/api/archive')
    assert reply.status == 200
    assert reply.headers['content-type'] == 'application/zip'


def test_erasing_really_deletes_the_files(live):
    data_dir = Path(live.request('/api/status').json()['data']['data_dir'])
    assert (data_dir / 'activities.csv').is_file()

    reply = live.request('/api/erase', 'POST', {'forget_credentials': False})
    assert reply.status == 200
    assert str(data_dir) in reply.json()['removed']
    assert not data_dir.exists()

    after = live.request('/api/status').json()['data']
    assert after['activities']['rows'] == 0
    assert after['streams'] == 0


def test_erasing_removes_the_saved_race_too(live):
    from runner_app import tasks

    tasks.save_race_params({'race_date': '2027-06-05', 'distance': 'half'})
    reply = live.request('/api/erase', 'POST', {'forget_credentials': False})
    assert str(paths.race_path()) in reply.json()['removed']
    assert not paths.race_path().exists()


def test_erasing_removes_the_days_picked_for_this_week(live):
    from runner_app import tasks

    tasks.save_week_days(['Tue'])
    reply = live.request('/api/erase', 'POST', {'forget_credentials': False})
    assert str(paths.week_days_path()) in reply.json()['removed']
    assert not paths.week_days_path().exists()


def test_erasing_with_nothing_to_erase_is_not_an_error(live):
    live.request('/api/erase', 'POST', {'forget_credentials': False})
    reply = live.request('/api/erase', 'POST', {'forget_credentials': False})
    assert reply.status == 200
    assert reply.json()['failed'] == []


# --- multi-factor ----------------------------------------------------------


def test_a_code_offered_when_none_was_asked_for_is_refused(live):
    reply = live.request('/api/mfa', 'POST', {'code': '123456'})
    assert reply.status == 409
    assert 'Nothing is waiting' in reply.json()['error']


def test_cancelling_when_nothing_is_waiting_is_refused(live):
    reply = live.request('/api/mfa', 'DELETE')
    assert reply.status == 409
    assert 'Nothing is waiting' in reply.json()['error']


def _park_sync_at_the_code_prompt(live, monkeypatch):
    """Start a sync that stops at the MFA prompt, without a real account."""
    from runner_app import tasks

    monkeypatch.setattr(
        tasks,
        'sync',
        lambda settings, mfa_prompt: lambda log: {'code': mfa_prompt('code: ')},
    )
    assert live.request('/api/sync', 'POST', {}).status == 200
    deadline = time.monotonic() + 10
    while live.request('/api/job').json()['state'] != 'awaiting_mfa':
        assert time.monotonic() < deadline, 'the sync never asked for a code'
        time.sleep(0.02)


def test_a_race_runs_straight_through_a_standing_code_prompt(live, monkeypatch):
    # The race report is written from the CSVs on disk and touches Garmin
    # nowhere. What made it look otherwise was a sync parked at the code
    # prompt holding the runner, so the box sat on screen over a projection
    # that never asked for it. The race takes the runner instead.
    _park_sync_at_the_code_prompt(live, monkeypatch)
    race = {'race_date': '2027-06-05', 'distance': 'half'}

    started = live.request('/api/race', 'POST', race)
    assert started.status == 200
    assert started.json()['kind'] == 'race'

    done = live.wait_for_job()
    assert done['state'] == 'done'
    assert done['kind'] == 'race'
    # And the prompt is gone with the sync that raised it.
    assert live.request('/api/job').json()['state'] != 'awaiting_mfa'
    assert live.request('/api/status').json()['busy'] is False


def test_the_code_prompt_can_still_be_cancelled_on_its_own(live, monkeypatch):
    # The Cancel button beside Submit, for a prompt the user cannot answer
    # and no other work to displace it with.
    _park_sync_at_the_code_prompt(live, monkeypatch)

    cancelled = live.request('/api/mfa', 'DELETE')
    assert cancelled.status == 200
    assert cancelled.json() == {'cancelled': True}
    stopped = live.wait_for_job()
    assert stopped['state'] == 'error'
    assert 'no Garmin sign-in' in stopped['error']


def test_cancelling_a_code_prompt_needs_the_csrf_header(live, monkeypatch):
    _park_sync_at_the_code_prompt(live, monkeypatch)

    assert live.request('/api/mfa', 'DELETE', token=None).status == 403
    assert live.request('/api/job').json()['state'] == 'awaiting_mfa'
    live.request('/api/mfa', 'DELETE')
    live.wait_for_job()
