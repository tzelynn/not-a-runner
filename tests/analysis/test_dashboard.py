"""The dashboard payload: its shape, its JSON-safety and its copy rules.

The copy rules are enforced on the payload rather than by review: every
main-screen sentence is short, says nothing in jargon, and there are never
more than three things to change.
"""

import datetime as dt
import json
import re

import numpy as np
import pandas as pd
import pytest

from running_analysis import cli, dashboard
from running_analysis.config import DEFAULTS
from tests.analysis.test_race_cli import TODAY, _make_data

TOP_KEYS = {
    'schema_version',
    'generated_at',
    'data_through',
    'week',
    'recent_runs',
    'runs',
    'trends',
    'stand',
    'details',
    'glossary',
    'caveats',
}


@pytest.fixture(scope='module')
def payload(tmp_path_factory):
    tmp = tmp_path_factory.mktemp('dash')
    _make_data(tmp / 'data')
    return cli.run_analysis(
        tmp / 'data', tmp / 'out', today=TODAY, logger=lambda *a: None
    )


def _main_screen_text(p):
    """Every string the Today screen shows as prose."""
    week = p['week']
    texts = [week['headline'], week['summary'], week['next_run']['title']]
    texts.append(week['next_run']['why'])
    texts += week['run_days']['notes']
    for change in week['changes']:
        texts += [change['text'], change['because']]
    for run in p['recent_runs']:
        texts += [run['verdict'], run['summary'], run['advice']]
    texts += [chip['summary'] for chip in p['stand']]
    return [t for t in texts if t]


def _sentences(text):
    return [s for s in re.split(r'(?<=[.!?])\s+', text.strip()) if s]


def test_the_payload_has_every_section(payload):
    assert payload.keys() >= TOP_KEYS
    assert payload['schema_version'] == dashboard.SCHEMA_VERSION
    assert payload['week'] is not None
    assert payload['trends'].keys() >= {
        'weekly',
        'fitness',
        'load',
        'recovery',
        'zones',
    }


def test_the_payload_is_strict_json(payload):
    text = json.dumps(payload, allow_nan=False)
    assert json.loads(text) == payload


def test_every_main_screen_sentence_is_short(payload):
    limit = DEFAULTS.dashboard_max_words
    for text in _main_screen_text(payload):
        for sentence in _sentences(text):
            assert len(sentence.split()) <= limit, sentence


@pytest.mark.parametrize('word', dashboard.BANNED_JARGON)
def test_no_jargon_reaches_the_main_screen(payload, word):
    pattern = re.compile(rf'(?<![\w]){re.escape(word)}(?![\w])')
    for text in _main_screen_text(payload):
        assert not pattern.search(text), (word, text)


def test_there_are_at_most_three_changes_and_none_repeat(payload):
    changes = payload['week']['changes']
    assert len(changes) <= DEFAULTS.dashboard_max_changes
    assert len({c['text'] for c in changes}) == len(changes)
    assert len({c['key'] for c in changes}) == len(changes)
    ranks = [dashboard._TIER_RANK[c['tier']] for c in changes]
    assert ranks == sorted(ranks)


def test_contested_metrics_carry_their_tier(payload):
    assert payload['trends']['load']['tier'] == 'exploratory'
    assert payload['trends']['load']['caveat']
    form = payload['details']['form']
    assert form['tier'] == 'descriptive' and form['caveat']
    load_chip = next(c for c in payload['stand'] if c['key'] == 'load')
    assert load_chip['confidence'] == 'exploratory'
    for insight in payload['details']['insights']:
        assert insight['tier'] and insight['confidence']


def test_every_value_comes_raw_and_labelled(payload):
    run = payload['recent_runs'][0]
    assert isinstance(run['pace']['s_per_km'], float)
    assert run['pace']['label'].endswith('/km')
    assert run['distance']['label'].endswith(' km')
    target = payload['week']['volume']['target']
    assert target['km'] > 0 and target['label'].endswith(' km')


def test_recent_runs_are_newest_first_with_traces(payload):
    dates = [r['date'] for r in payload['recent_runs']]
    assert dates == sorted(dates, reverse=True)
    assert len(dates) == DEFAULTS.report_recent_runs
    for run in payload['recent_runs']:
        trace = run['trace']
        assert 0 < len(trace['t_s']) <= DEFAULTS.dashboard_trace_points
        assert len(trace['pace_s_per_km']) == len(trace['hr']) == len(trace['t_s'])


def test_the_glossary_covers_every_term_the_payload_names(payload):
    named = {m['term'] for r in payload['runs'] for m in r['metrics']}
    assert named <= set(payload['glossary'])
    for entry in payload['glossary'].values():
        assert entry['direction_phrase'] and entry['short']


def test_weekly_kilometres_split_into_intensities(payload):
    for week in payload['trends']['weekly']:
        parts = (
            week['easy_km'] + week['moderate_km'] + week['hard_km'] + week['unknown_km']
        )
        assert parts == pytest.approx(week['km'], abs=0.05)


def test_the_schedule_is_on_the_athletes_own_days(payload):
    schedule = payload['week']['schedule']
    assert len(schedule) == 7
    assert payload['week']['run_days']['source'] == 'habit'
    run_days = {d['weekday'] for d in schedule if d['kind'] != 'rest'}
    assert run_days == set(payload['week']['run_days']['days'])


def test_json_safety_is_enforced_at_the_producer():
    raw = {
        'a': np.float64('nan'),
        'b': np.int64(3),
        'c': pd.Timestamp('2026-12-14 07:00'),
        'd': dt.date(2026, 12, 14),
        'e': (1.5, float('inf')),
        'f': pd.NaT,
    }
    safe = dashboard.to_json_safe(raw)
    assert safe == {
        'a': None,
        'b': 3,
        'c': '2026-12-14T07:00:00',
        'd': '2026-12-14',
        'e': [1.5, None],
        'f': None,
    }
    json.dumps(safe, allow_nan=False)


def test_an_empty_history_still_builds_a_payload(tmp_path):
    data = tmp_path / 'data'
    (data / 'activity_streams').mkdir(parents=True)
    pd.DataFrame(
        columns=['activity_id', 'start_time_local', 'activity_type', 'distance_m']
    ).to_csv(data / 'activities.csv', index=False)
    pd.DataFrame(columns=['date', 'resting_hr']).to_csv(
        data / 'wellness_daily.csv', index=False
    )
    out = cli.run_analysis(data, tmp_path / 'out', today=TODAY, logger=lambda *a: None)
    assert out['week'] is None
    assert out['recent_runs'] == [] and out['runs'] == []
    json.dumps(out, allow_nan=False)


def test_run_days_reach_the_schedule(tmp_path):
    _make_data(tmp_path / 'data')
    out = cli.run_analysis(
        tmp_path / 'data',
        tmp_path / 'out',
        today=TODAY,
        logger=lambda *a: None,
        run_days=['Mon', 'Wed', 'Fri', 'Sat'],
        long_run_day='Sat',
    )
    days = out['week']['run_days']
    assert days['source'] == 'chosen'
    assert days['long_day'] == 'Sat'
    used = {d['weekday'] for d in out['week']['schedule'] if d['kind'] != 'rest'}
    assert used <= {'Mon', 'Wed', 'Fri', 'Sat'}
