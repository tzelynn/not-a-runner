"""End-to-end checks against a live server, over real HTTP."""

import time
from pathlib import Path

from runner_app import paths, security

from .conftest import TOKEN, Client

# --- the guard -------------------------------------------------------------


def test_the_page_loads_once_the_opening_url_has_been_followed(live):
    reply = live.request('/')
    assert reply.status == 200
    assert '<title>not a runner</title>' in reply.body


def test_a_client_without_the_token_gets_nothing(live):
    stranger = Client(live.base)
    for path in ('/', '/app.js', '/api/status', '/report/analysis'):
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
    for path in ('/', '/app.css', '/api/status'):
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
    assert f'const TOKEN = "{TOKEN}"' in reply.body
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


# --- running the analysis --------------------------------------------------


def test_analysing_writes_a_report_the_app_can_serve(live):
    started = live.request('/api/analyze', 'POST', {})
    assert started.status == 200
    assert started.json()['kind'] == 'analyze'

    job = live.wait_for_job()
    assert job['state'] == 'done', job['error']
    assert job['result']['runs'] == 2
    assert job['result']['errors'] == 0

    report = live.request('/report/analysis')
    assert report.status == 200
    assert report.body.startswith('<!doctype html>')
    assert '<h2>Your week</h2>' in report.body
    # the served report reaches nothing off this machine
    assert 'http://' not in report.body.replace('http://www.w3.org', '')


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


def test_the_report_says_so_when_it_has_not_been_written(live):
    reply = live.request('/report/analysis')
    assert reply.status == 404
    assert 'has not been written' in reply.json()['error']


def test_there_is_no_report_by_a_made_up_name(live):
    assert live.request('/report/../../etc/passwd').status in (403, 404)
    assert live.request('/report/nonsense').status == 404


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
        (
            {
                'race_date': '2027-01-01',
                'distance': 'half',
                'unavailable': [{'start': '2026-12-10', 'end': '2026-12-01'}],
            },
            'end before it starts',
        ),
        (
            {
                'race_date': '2027-01-01',
                'distance': 'half',
                'unavailable': [{'start': '2026-12-01', 'retained': '4'}],
            },
            'fraction from 0 to 1',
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
    # two 5-minute runs are not a training history; the report says so rather
    # than inventing a prediction
    assert job['result']['refused']
    assert Path(job['result']['race_report_html']).is_file()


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


def test_a_blank_age_means_no_age_rather_than_an_error(live):
    reply = live.request('/api/settings', 'POST', {'age': ''})
    assert reply.status == 200
    assert reply.json()['age'] is None


# --- files, archive and erasure --------------------------------------------


def test_the_companion_files_can_be_downloaded_and_nothing_else_can(live):
    live.request('/api/analyze', 'POST', {})
    live.wait_for_job()

    listing = live.request('/api/status').json()['data']['files']
    names = {f['name'] for f in listing}
    assert 'report.html' in names
    assert 'run_detail.csv' in names

    csv = live.request('/download/run_detail.csv')
    assert csv.status == 200
    assert csv.headers['content-type'].startswith('text/csv')

    for attempt in ('../../../etc/passwd', '..%2F..%2F.env', 'no-such-file.csv'):
        assert live.request(f'/download/{attempt}').status in (403, 404)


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


# --- syncing without credentials -------------------------------------------


def test_syncing_without_credentials_fails_with_an_explanation(live, monkeypatch):
    from runner_app import credentials as creds

    monkeypatch.setattr(
        creds, 'load', lambda: creds.Credentials(None, None, creds.NONE)
    )
    live.request('/api/sync', 'POST', {})
    job = live.wait_for_job()
    assert job['state'] == 'error'
    assert 'No Garmin credentials' in job['error']
