"""The page and the script that drives it have to agree about the DOM.

There is no browser in the suite, so these check the one thing that silently
breaks when the page is edited: an element the script reaches for that is no
longer there. A missing id throws on load and leaves a blank page, which no
Python-level test would otherwise notice.
"""

import re

from runner_app import security, ui

REFERENCED_IDS = re.compile(r"\$\('([^']+)'\)")
PAGE_IDS = re.compile(r'id="([^"]+)"')
TAB_NAMES = re.compile(r'data-tab="([^"]+)"')


def test_every_element_the_script_reaches_for_exists_in_the_page():
    wanted = set(REFERENCED_IDS.findall(ui.SCRIPT))
    present = set(PAGE_IDS.findall(ui.PAGE))
    assert wanted, 'the script addresses nothing, so the pattern has drifted'
    assert wanted <= present, f'missing from the page: {sorted(wanted - present)}'


def test_every_tab_has_a_panel_to_show():
    tabs = TAB_NAMES.findall(ui.PAGE)
    present = set(PAGE_IDS.findall(ui.PAGE))
    assert tabs
    for tab in tabs:
        assert f'panel-{tab}' in present, tab


def test_the_page_loads_its_assets_from_this_machine_only():
    assert '<script src="/app.js">' in ui.PAGE
    assert 'href="/app.css"' in ui.PAGE
    # no CDN, no font host, no analytics beacon
    assert '//' not in ui.PAGE.replace('<!doctype', '').replace('https://', 'X')
    assert 'http' not in ui.STYLE


def test_there_is_no_inline_script_for_the_policy_to_forbid():
    assert '<script>' not in ui.PAGE
    assert 'onclick=' not in ui.PAGE
    assert "script-src 'self'" in security.CSP


def test_the_script_sends_the_session_header_on_everything_that_mutates():
    assert security.HEADER_NAME in ui.SCRIPT
    assert "opts.headers['X-Session-Token'] = TOKEN" in ui.SCRIPT


def test_the_privacy_page_says_where_the_data_goes():
    for claim in ('127.0.0.1', 'keychain', 'GDPR', 'analytics'):
        assert claim in ui.PAGE, claim


def test_the_race_form_offers_the_distances_the_server_accepts():
    from runner_app import tasks

    offered = set(re.findall(r'<option value="([^"]+)"', ui.PAGE))
    assert set(tasks.DISTANCES) <= offered
