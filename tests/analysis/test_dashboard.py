"""The dashboard payload: its shape, its JSON-safety and its copy rules.

The copy rules are enforced on the payload rather than by review: every
main-screen sentence is short, says nothing in jargon, and there are never
more than three things to change.
"""

import datetime as dt
import json
import re
from dataclasses import replace

import numpy as np
import pandas as pd
import pytest

from running_analysis import block, cli, dashboard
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
    texts.append(week['readiness']['text'])
    texts += week['run_days']['notes']
    for change in week['changes']:
        texts += [change['text'], change['because']]
    for run in p['recent_runs']:
        texts += [run['verdict'], run['summary'], run['advice']]
    texts += [chip['summary'] for chip in p['stand']]
    texts.append(week['volume']['easy_share']['text'])
    texts.append(week['month']['summary'])
    for ahead in week['month']['weeks']:
        texts += ahead['schedule_notes']
    reading = p['trends']['recovery_reading']
    texts += [reading['title'], reading['action']]
    texts += [signal['text'] for signal in reading['signals']]
    return [t for t in texts if t]


def _sentences(text):
    return [s for s in re.split(r'(?<=[.!?])\s+', text.strip()) if s]


@pytest.fixture(scope='module')
def race_payloads(tmp_path_factory):
    """The dashboard at each stage of a block: base, peak, taper, race week."""
    tmp = tmp_path_factory.mktemp('race-dash')
    _make_data(tmp / 'data')
    today = dt.date.fromisoformat(TODAY)
    return {
        weeks: cli.run_analysis(
            tmp / 'data',
            tmp / 'out',
            today=TODAY,
            logger=lambda *a: None,
            race=block.RaceTarget(
                today + dt.timedelta(weeks=weeks), 21097.5, 'half marathon'
            ),
            race_inputs={'distance': 'half'},
        )
        for weeks in (14, 4, 1, 0)
    }


def test_a_race_puts_a_countdown_and_its_block_on_the_dashboard(race_payloads):
    for weeks, p in race_payloads.items():
        assert p['race']['days'] == 7 * weeks
        assert sum(x['weeks'] for x in p['race']['phases']) == weeks + 1
        assert p['race_inputs'] == {'distance': 'half'}
        assert len(p['week']['month']['weeks']) == min(weeks, 4)
        assert p['summary']['errors'] == 0
    assert race_payloads[0]['race']['days_label'] == 'Today'
    assert race_payloads[14]['week']['headline'] != race_payloads[0]['week']['headline']


def test_the_race_wording_obeys_the_copy_rules(race_payloads):
    for p in race_payloads.values():
        for text in _main_screen_text(p):
            for sentence in _sentences(text):
                assert len(sentence.split()) <= DEFAULTS.dashboard_max_words, sentence
            for word in dashboard.BANNED_JARGON:
                assert not re.search(rf'(?<![\w]){re.escape(word)}(?![\w])', text), text


def test_no_race_means_no_countdown_but_still_a_month(payload):
    assert payload['race'] is None
    assert len(payload['week']['month']['weeks']) == DEFAULTS.plan_month_weeks


def test_the_recovery_chip_and_chart_tell_one_story(payload):
    chip = next(c for c in payload['stand'] if c['key'] == 'recovery')
    reading = payload['trends']['recovery_reading']
    assert (chip['state'], chip['tier']) == (reading['state'], reading['tier'])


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


def _run(tmp_path, out='out', **kwargs):
    return cli.run_analysis(
        tmp_path / 'data',
        tmp_path / out,
        today=TODAY,
        logger=lambda *a: None,
        **kwargs,
    )


def test_days_for_this_week_move_this_week_only(tmp_path):
    _make_data(tmp_path / 'data')
    race = block.RaceTarget(
        dt.date.fromisoformat(TODAY) + dt.timedelta(weeks=14), 21097.5, 'half marathon'
    )
    usual = {'run_days': ['Mon', 'Wed', 'Fri', 'Sat'], 'race': race}
    plain = _run(tmp_path, **usual)
    echo = {'run_days': ['Tue', 'Sun']}
    out = _run(
        tmp_path,
        **usual,
        this_week=block.OneWeek(('Tue', 'Sun'), 'Sun'),
        week_inputs=echo,
    )
    assert out['summary']['errors'] == 0
    assert out['week_inputs'] == echo and plain['week_inputs'] is None
    assert out['week']['run_days']['source'] == 'this_week'
    used = {d['weekday'] for d in out['week']['schedule'] if d['kind'] != 'rest'}
    assert used == {'Tue', 'Sun'}
    # the distance is the block's; only the days carrying it have changed
    assert out['week']['volume']['target'] == plain['week']['volume']['target']
    assert out['week']['month'] == plain['week']['month']


def test_a_repeat_analysis_reuses_the_slow_stages_and_says_the_same(
    tmp_path, monkeypatch
):
    _make_data(tmp_path / 'data')
    cli._KEPT.clear()
    first = _run(tmp_path)

    def again(*args, **kwargs):
        raise AssertionError('recomputed from an export that has not changed')

    with monkeypatch.context() as patch:
        patch.setattr(cli.runs, 'run_detail_table', again)
        patch.setattr(cli.progress, 'build_progress', again)
        patch.setattr(cli.factors, 'attribute_factors', again)
        second = _run(tmp_path)
    cli._KEPT.clear()
    fresh = _run(tmp_path)
    for payload in (first, second, fresh):
        payload.pop('generated_at')
    assert first == second == fresh


def test_a_changed_export_or_config_is_never_answered_from_memory(tmp_path):
    data = tmp_path / 'data'
    _make_data(data)
    first = _run(tmp_path)
    older = _run(tmp_path, cfg=replace(DEFAULTS, sex='F'))
    assert older['trends']['load'] != first['trends']['load']

    path = data / 'activities.csv'
    lines = path.read_text().splitlines()
    path.write_text('\n'.join(lines[:-1]) + '\n')
    assert _run(tmp_path)['summary']['runs'] == first['summary']['runs'] - 1


def test_preloading_is_silent_and_leaves_the_analysis_less_to_do(tmp_path, monkeypatch):
    cli.preload(tmp_path / 'nowhere')  # nothing there: the analysis will say so
    _make_data(tmp_path / 'data')
    cli.preload(tmp_path / 'data')
    assert not (tmp_path / 'out').exists()
    monkeypatch.setattr(cli.runs, 'run_detail_table', None)
    assert _run(tmp_path)['summary']['errors'] == 0


def test_every_dated_trend_row_has_a_label_to_read(payload):
    trends = payload['trends']
    assert all(w['week_label'][-4:].isdigit() for w in trends['weekly'])
    for key in ('fitness', 'recovery'):
        assert trends[key] and all(r['date_label'] for r in trends[key])
    assert all(r['date_label'] for r in trends['load']['rows'])
    assert all(r['date_label'] for r in trends['zones']['runs'])


def test_the_next_run_is_the_schedules_own_next_day(race_payloads, payload):
    for p in (payload, *race_payloads.values()):
        week = p['week']
        days = week['schedule'] + [
            d for w in week['month']['weeks'] for d in w['schedule']
        ]
        coming = [
            d
            for d in days
            if not d['past'] and not d['done'] and d['kind'] not in ('rest', 'away')
        ]
        assert week['next_run']['title'].startswith(coming[0]['session'])


def test_a_strained_week_changes_today_on_the_payload(tmp_path):
    """From the CSVs to the page: poor nights turn today's hard run easy."""
    _make_data(tmp_path / 'data')
    today = dt.date.fromisoformat(TODAY)
    path = tmp_path / 'data' / 'wellness_daily.csv'
    nights = pd.DataFrame(
        {'date': [str(today - dt.timedelta(days=i)) for i in range(39, -1, -1)]}
    )
    nights['resting_hr'] = [50.0 + (-1) ** i for i in range(40)]
    nights['hrv_avg_ms'] = [60.0 + 4 * (-1) ** i for i in range(40)]
    nights['sleep_duration_s'] = 8 * 3600.0
    nights.loc[33:, 'hrv_avg_ms'] = 35.0
    nights.to_csv(path, index=False)
    p = cli.run_analysis(
        tmp_path / 'data', tmp_path / 'out', today=TODAY, logger=lambda *a: None
    )
    assert p['week']['readiness']['level'] == 'strained'
    now = next((d for d in p['week']['schedule'] if d['is_today']), None)
    assert now is None or now['kind'] != 'quality'
    for text in _main_screen_text(p):
        for sentence in _sentences(text):
            assert len(sentence.split()) <= DEFAULTS.dashboard_max_words, sentence
