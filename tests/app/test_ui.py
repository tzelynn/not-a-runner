"""The page, its scripts and the payload have to agree with one another.

There is no browser in the suite, so these check the things that silently
break when one side is edited: an element the script reaches for that is no
longer in the page (a blank screen on load), a payload field the renderer
reads that the analysis no longer writes (an empty card), and the split
between the file that holds the session token and the files an export inlines.
"""

import datetime as dt
import re
import subprocess
import sys

import pytest

from runner_app import security, tasks
from running_analysis import cli as analysis_cli
from running_analysis.block import RaceTarget
from tests.analysis.test_race_cli import RACE, TODAY, _make_data

PAGE = tasks.web_file('index.html')
STYLE = tasks.web_file('app.css')
APP = tasks.web_file('app.js')
RENDER = tasks.web_file('render.js')
CHARTS = tasks.web_file('charts.js')

REFERENCED_IDS = re.compile(r"\$\('([^']+)'\)")
PAGE_IDS = re.compile(r'id="([^"]+)"')
TAB_NAMES = re.compile(r'data-tab="([^"]+)"')
SNAKE_FIELDS = re.compile(r'\.([a-z][a-z0-9]*_[a-z0-9_]+)\b')


# --- the page and its script ---------------------------------------------


def test_every_element_the_script_reaches_for_exists_in_the_page():
    wanted = set(REFERENCED_IDS.findall(APP))
    present = set(PAGE_IDS.findall(PAGE))
    assert wanted, 'the script addresses nothing, so the pattern has drifted'
    assert wanted <= present, f'missing from the page: {sorted(wanted - present)}'


def test_every_tab_has_a_panel_to_show():
    tabs = TAB_NAMES.findall(PAGE)
    present = set(PAGE_IDS.findall(PAGE))
    assert set(tabs) == {
        'today',
        'runs',
        'trends',
        'progress',
        'race',
        'details',
        'settings',
    }
    for tab in tabs:
        assert f'panel-{tab}' in present, tab


def test_the_page_loads_its_assets_from_this_machine_only():
    for src in ('/charts.js', '/render.js', '/app.js'):
        assert f'<script src="{src}"></script>' in PAGE
    assert 'href="/app.css"' in PAGE
    # no CDN, no font host, no analytics beacon
    for text in (PAGE, STYLE, APP, RENDER, CHARTS):
        assert not re.search(r'(src|href)=["\']?(https?:)?//', text)
        assert 'http://' not in text.replace('http://www.w3.org/2000/svg', '')
        assert 'https://' not in text


def test_there_is_no_inline_script_for_the_policy_to_forbid():
    assert '<script>' not in PAGE
    assert 'onclick=' not in PAGE
    assert "script-src 'self'" in security.CSP


def test_the_script_sends_the_session_header_on_everything_that_mutates():
    assert security.HEADER_NAME in APP
    assert "opts.headers['X-Session-Token'] = TOKEN" in APP


def test_the_token_has_exactly_one_placeholder_and_it_is_in_app_js():
    from runner_app import server

    assert APP.count(server.TOKEN_PLACEHOLDER) == 1
    for text in (PAGE, STYLE, RENDER, CHARTS):
        assert server.TOKEN_PLACEHOLDER not in text


def test_the_renderer_fetches_nothing_and_holds_no_token():
    # render.js and charts.js are what an export inlines; they must work
    # without a server and must never learn the session key.
    for text in (RENDER, CHARTS):
        assert 'fetch(' not in text
        assert 'XMLHttpRequest' not in text
        assert 'TOKEN' not in text
        assert 'X-Session-Token' not in text


def test_the_renderer_never_parses_payload_text_as_markup():
    # Run names come from Garmin. Everything goes in through textContent.
    for text in (RENDER, CHARTS, APP):
        assert 'innerHTML' not in text
        assert 'outerHTML' not in text
        assert 'insertAdjacentHTML' not in text


def test_the_privacy_page_says_where_the_data_goes():
    for claim in ('127.0.0.1', 'keychain', 'GDPR', 'analytics'):
        assert claim in PAGE, claim


def test_the_race_form_offers_the_distances_the_server_accepts():
    offered = set(re.findall(r'<option value="([^"]+)"', PAGE))
    assert set(tasks.DISTANCES) <= offered


def test_the_code_box_belongs_to_the_sync():
    assert "job.kind === 'sync' && job.state === 'awaiting_mfa'" in APP


def test_the_control_on_today_changes_this_week_and_nothing_else():
    # the usual days are a setting, reached from Settings and the weeks ahead
    assert "button('editWeek', 'Change this week’s days'" in RENDER
    save = APP[APP.index("$('btn-week-save')") :]
    save = save[: save.index('});')]
    assert '/api/week-days' in save and '/api/settings' not in save


def test_the_first_paint_does_not_wait_for_the_science_stack():
    # reading a payload back must not import what built it
    code = (
        'import sys; from runner_app import paths, server, tasks; '
        'tasks.dashboard(paths.Settings(data_dir="/nowhere")); tasks.load_breaks(); '
        'tasks._break_dates([{"start": "2026-01-01"}]); '
        'print(sorted({"pandas", "scipy", "sklearn"} & set(sys.modules)))'
    )
    out = subprocess.run(
        [sys.executable, '-c', code], capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == '[]'


def test_hiding_an_element_actually_hides_it():
    # The script hides with the `hidden` property, but an author rule setting
    # `display` beats the browser's own `[hidden]` rule regardless of
    # specificity. `.sheet-backdrop` is `display: flex`, so without this rule
    # the Garmin code box would stay on screen through every job.
    assert STYLE.lstrip().startswith('[hidden]')
    rule = re.search(r'\[hidden\]\s*\{([^}]*)\}', STYLE)
    assert rule, 'the stylesheet must neutralise author display rules'
    assert re.search(r'display:\s*none\s*!important', rule.group(1))

    # And nothing else may claim `display` with `!important`: that ties on
    # specificity with `[hidden]` and then source order decides.
    for selector, body in re.findall(r'([^{}]+)\{([^}]*)\}', STYLE):
        if '[hidden]' in selector:
            continue
        assert not re.search(r'display:[^;]*!important', body), selector.strip()


def test_the_elements_that_depend_on_that_rule_are_the_ones_we_think():
    # Named rather than inferred, so a new hidden-toggled element is a test
    # failure someone has to look at.
    hidden_ids = set(re.findall(r"\$\('([\w-]+)'\)\.hidden", APP))
    hidden_ids |= set(re.findall(r"openSheet\('([\w-]+)'\)", APP))
    assert hidden_ids == {
        'onboarding',
        'panel-settings',
        'job-sheet',
        'mfa',
        'btn-job-close',
        'days-sheet',
        'week-sheet',
        'btn-week-reset',
        'settings-week-days',
        'race-sheet',
        'break-sheet',
        'btn-race-forget',
        'panel-today',
    }


# --- the renderer and the payload -----------------------------------------


def _keys(obj, out):
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.add(k)
            _keys(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _keys(v, out)
    return out


@pytest.fixture(scope='module')
def payloads(tmp_path_factory):
    tmp = tmp_path_factory.mktemp('contract')
    _make_data(tmp / 'data')
    board = analysis_cli.run_analysis(
        tmp / 'data',
        tmp / 'out',
        today=TODAY,
        logger=lambda *a: None,
        race=RaceTarget(dt.date.fromisoformat(RACE), 21097.5, 'half marathon'),
    )
    race = analysis_cli.run_race(
        tmp / 'data',
        tmp / 'out',
        race_date=dt.date.fromisoformat(RACE),
        distance_m=21097.5,
        distance_label='half marathon',
        goal_s=95 * 60,
        today=TODAY,
        logger=lambda *a: None,
    )
    return board, race


def test_every_payload_field_the_renderer_reads_is_written(payloads):
    # JavaScript's own API is camelCase, so a snake_case property read in the
    # renderer is a payload field. Each one must exist in a payload the
    # analysis actually writes; otherwise a card renders empty and nothing
    # fails.
    board, race = payloads
    written = _keys(board, set()) | _keys(race, set())
    read = set(SNAKE_FIELDS.findall(RENDER)) | set(SNAKE_FIELDS.findall(APP))
    # fields of /api/status and of the race form, not of a payload
    not_payload = {
        'data_dir',
        'run_days',
        'long_run_day',
        'threshold_hr',
        'week_days',
        'race_date',
        'goal_time',
        'goal_pace',
        'temp_c',
        'next_line',
        'started_at',
        'finished_at',
        'pull_error',
        'forget_credentials',
        'has_data',
    }
    missing = sorted(read - written - not_payload)
    assert read, 'the pattern has drifted'
    assert not missing, f'read by the page, written by nothing: {missing}'


@pytest.mark.parametrize(
    'path',
    [
        'week.headline',
        'week.summary',
        'week.volume.target',
        'week.volume.done',
        'week.volume.easy_share.target_label',
        'week.next_run.why',
        'week.schedule',
        'week.next_run.title',
        'week.changes',
        'week.run_days.notes',
        'trends.weekly',
        'trends.fitness',
        'trends.recovery',
        'trends.recovery_reading.signals',
        'week.month.weeks',
        'race.phases',
        'race.days_label',
        'trends.zones.pace',
        'details.insights',
        'details.comparisons',
        'stand',
        'recent_runs',
        'glossary',
        'caveats',
    ],
)
def test_the_dashboard_has_what_the_today_screen_reads(payloads, path):
    node = payloads[0]
    for part in path.split('.'):
        assert part in node, path
        node = node[part]


@pytest.mark.parametrize(
    'path',
    [
        'prediction.time',
        'prediction.lo',
        'prediction.hi',
        'prediction.tier',
        'goal.words',
        'weeks',
        'members',
        'waterfall',
        'waterfall_disclaimer',
        'caveats',
    ],
)
def test_the_race_dashboard_has_what_the_race_screen_reads(payloads, path):
    node = payloads[1]
    for part in path.split('.'):
        assert part in node, path
        node = node[part]


def test_a_recent_run_carries_its_trace(payloads):
    run = payloads[0]['recent_runs'][0]
    assert set(run['trace']) == {
        't_s',
        'dist_m',
        'pace_s_per_km',
        'pace_smooth',
        'hr',
    }
