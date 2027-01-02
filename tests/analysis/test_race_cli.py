import datetime as dt
import json

import numpy as np
import pandas as pd
import pytest

from running_analysis import cli, zones
from running_analysis.block import RaceTarget

TODAY = '2026-09-06'
RACE = '2026-12-13'

# `main()` plans from the real date, so its tests need a history and a race
# that sit around the real today rather than the fixed one above.
REAL_TODAY = dt.date.today()
MAIN_RACE = (REAL_TODAY + dt.timedelta(weeks=14)).isoformat()


def _window(start_weeks: int, days: int) -> str:
    start = REAL_TODAY + dt.timedelta(weeks=start_weeks)
    return f'{start}:{start + dt.timedelta(days=days)}'


def _make_data(data_dir, weeks=16, per_week=4, end=None):
    """A real export: a progressing athlete with streams, activities, wellness."""
    (data_dir / 'activity_streams').mkdir(parents=True)
    rows, wellness_rows = [], []
    end = end or dt.date.fromisoformat(TODAY)
    start = end - dt.timedelta(weeks=weeks)
    for week in range(weeks):
        for run in range(per_week):
            aid = f'{week}-{run}'
            day = start + dt.timedelta(days=7 * week + run)
            hard = run == 0
            # a time trial every fourth week: genuinely maximal, which is what
            # gives Riegel and the critical-speed fit something real to anchor
            # on and what the fitness estimate calibrates against
            trial = hard and week % 4 == 3
            speed = (3.3 if hard else 2.95) + 0.012 * week
            if trial:
                speed += 0.45
            seconds = 1200 if trial else 3000
            t = np.arange(seconds, dtype=float)
            pd.DataFrame(
                {
                    'elapsed_s': t,
                    'distance_m': t * speed,
                    'altitude_m': np.zeros(seconds),
                    'hr': np.full(
                        seconds, 182.0 if trial else (170.0 if hard else 145.0)
                    ),
                }
            ).to_csv(data_dir / 'activity_streams' / f'{aid}.csv', index=False)
            rows.append(
                {
                    'activity_id': aid,
                    'start_time_local': f'{day} 07:00:00',
                    'activity_type': 'running',
                    'distance_m': seconds * speed,
                    'duration_s': float(seconds),
                    'avg_speed_mps': speed,
                    'avg_hr': 182.0 if trial else (170.0 if hard else 145.0),
                    'max_hr': 190.0 if trial else (186.0 if hard else 168.0),
                    'temperature_c': 12.0,
                }
            )
            wellness_rows.append(
                {'date': str(day), 'resting_hr': 48.0, 'max_hr': 176.0}
            )
    pd.DataFrame(rows).to_csv(data_dir / 'activities.csv', index=False)
    pd.DataFrame(wellness_rows).to_csv(data_dir / 'wellness_daily.csv', index=False)


def _run(tmp_path, **kw):
    data, out = tmp_path / 'data', tmp_path / 'out'
    if not data.exists():
        _make_data(data)
    kw.setdefault('race_date', dt.date.fromisoformat(RACE))
    kw.setdefault('distance_m', 21097.5)
    kw.setdefault('distance_label', 'half marathon')
    return cli.run_race(data, out, today=TODAY, logger=lambda *a: None, **kw), out


# --- parsing ---------------------------------------------------------------


@pytest.mark.parametrize(
    ('text', 'metres', 'label'),
    [
        ('5k', 5000.0, '5 km'),
        ('10K', 10000.0, '10 km'),
        ('half', 21097.5, 'half marathon'),
        ('marathon', 42195.0, 'marathon'),
        ('15km', 15000.0, '15 km'),
        ('15000m', 15000.0, '15 km'),
        ('21.1km', 21100.0, '21.1 km'),
    ],
)
def test_distances_parse(text, metres, label):
    got_m, got_label = cli._parse_distance(text)
    assert got_m == pytest.approx(metres)
    assert got_label == label


@pytest.mark.parametrize('text', ['banana', '', '0k', '-5km', '5 miles'])
def test_bad_distances_are_rejected_with_a_message(text):
    import argparse

    with pytest.raises(argparse.ArgumentTypeError):
        cli._parse_distance(text)


@pytest.mark.parametrize(
    ('text', 'seconds'),
    [('1:45:00', 6300.0), ('45:00', 2700.0), ('3:59:59', 14399.0), ('0:30', 30.0)],
)
def test_durations_parse(text, seconds):
    assert cli._parse_duration(text) == pytest.approx(seconds)


@pytest.mark.parametrize('text', ['banana', '1:2:3:4', '', '-1:00', '1:75:00'])
def test_bad_durations_are_rejected_with_a_message(text):
    import argparse

    with pytest.raises(argparse.ArgumentTypeError):
        cli._parse_duration(text)


def test_windows_parse_in_every_documented_form():
    single = cli._parse_window('2026-11-10')
    assert single.start == single.end == dt.date(2026, 11, 10)
    assert single.retained == 0.0

    span = cli._parse_window('2026-11-10:2026-11-24')
    assert span.start == dt.date(2026, 11, 10)
    assert span.end == dt.date(2026, 11, 24)
    assert span.retained == 0.0

    partial = cli._parse_window('2026-11-10:2026-11-24:0.4')
    assert partial.retained == pytest.approx(0.4)


@pytest.mark.parametrize(
    'text',
    ['banana', '2026-13-01', '2026-11-24:2026-11-10', '2026-11-10:2026-11-24:2.0'],
)
def test_bad_windows_are_rejected_with_a_message(text):
    import argparse

    with pytest.raises(argparse.ArgumentTypeError):
        cli._parse_window(text)


# --- the run ---------------------------------------------------------------


def _written(out):
    return json.loads((out / 'race_dashboard.json').read_text())


def test_race_writes_its_dashboard_and_is_rerunnable(tmp_path):
    payload, out = _run(tmp_path)
    summary = payload['summary']

    assert _written(out) == payload
    assert sorted(p.name for p in out.iterdir()) == ['race_dashboard.json']
    assert summary['weeks'] > 0
    assert summary['errors'] == 0

    again, _ = _run(tmp_path)
    assert again['summary']['weeks'] == summary['weeks']
    assert again['summary']['predicted_s'] == pytest.approx(summary['predicted_s'])


def test_no_prediction_is_printed_without_its_range_and_tier(tmp_path):
    payload, _ = _run(tmp_path)
    prediction = payload['prediction']
    assert prediction['lo']['s'] <= prediction['time']['s'] <= prediction['hi']['s']
    assert prediction['tier'] in ('modelled', 'indicative', 'single-model')
    assert prediction['trajectory_tier'] in ('modelled', 'trend', 'insufficient')
    for week in payload['weeks']:
        if week['mid'] is not None:
            assert week['lo'] is not None and week['hi'] is not None
    # the waterfall starts at the calculator time and ends at the prediction
    steps = payload['waterfall']
    assert steps[0]['key'] == 'calculator' and steps[-1]['key'] == 'prediction'
    assert 'not a fitted one' in payload['waterfall_disclaimer']


def test_every_unavailable_member_says_why(tmp_path):
    payload, _ = _run(tmp_path)
    for member in payload['members']:
        assert member['time'] is not None or member['unavailable_reason']


def test_analyze_output_is_untouched_by_the_race_subcommand(tmp_path):
    # The whole contract of a separate subcommand: a runner with no race on the
    # calendar must see the same dashboard as before the race was projected.
    data, out = tmp_path / 'data', tmp_path / 'out'
    _make_data(data)
    cli.run_analysis(data, out, today=TODAY, logger=lambda *a: None)
    before = {'dashboard.json': (out / 'dashboard.json').read_text()}

    cli.run_race(
        data,
        out,
        today=TODAY,
        logger=lambda *a: None,
        race_date=dt.date.fromisoformat(RACE),
        distance_m=21097.5,
        distance_label='half marathon',
    )

    for name, text in before.items():
        assert (out / name).read_text() == text, name


def test_the_race_dashboard_names_the_distance_and_the_date(tmp_path):
    payload, _ = _run(tmp_path)

    assert payload['race']['label'] == 'half marathon'
    assert payload['race']['date'] == RACE
    assert payload['inputs']['race_date'] == RACE


def test_an_inactivity_window_reaches_the_dashboard(tmp_path):
    payload, _ = _run(
        tmp_path,
        windows=[cli._parse_window('2026-10-12:2026-10-25')],
    )

    # weeks are counted from today, so the window lands on the weeks that
    # overlap it rather than on its own start date
    away = [w for w in payload['weeks'] if w['inactive']]
    assert away
    for week in away:
        week_start = dt.date.fromisoformat(week['week_start'])
        assert dt.date(2026, 10, 5) <= week_start <= dt.date(2026, 10, 25)
    assert payload['inputs']['windows'][0]['start'] == '2026-10-12'


def test_removing_the_window_predicts_a_faster_race(tmp_path):
    away, _ = _run(tmp_path, windows=[cli._parse_window('2026-10-12:2026-10-25')])
    steady, _ = _run(tmp_path)

    assert steady['summary']['predicted_s'] < away['summary']['predicted_s']


def test_a_goal_is_rated(tmp_path):
    payload, _ = _run(tmp_path, goal_s=5400.0)

    assert payload['summary']['goal_verdict'] in (
        'likely',
        'realistic',
        'ambitious',
        'unlikely',
    )
    goal = payload['goal']
    assert goal['words'] in ('On track', 'Within reach', 'A stretch', 'Out of reach')
    assert goal['time']['label'] == '1:30:00'


def test_the_ensemble_uses_more_than_one_model(tmp_path):
    # The streams contain genuinely hard efforts, so Riegel and critical speed
    # should both have something to work from — if the CLI forgets to pass the
    # mean-maximal curve through, this drops to a single-model prediction.
    payload, _ = _run(tmp_path)

    used = [m for m in payload['members'] if m['time'] is not None]
    assert len(used) >= 2, payload['members']


# --- refusals ---------------------------------------------------------------


def test_a_race_in_the_past_is_refused(tmp_path):
    payload, _ = _run(tmp_path, race_date=dt.date(2026, 1, 1))

    refusal = payload['summary']['refused']
    assert refusal and 'past' in refusal.lower()
    assert payload['refusal'] == refusal
    assert payload['prediction'] is None


def test_no_wellness_means_a_named_refusal_not_a_crash(tmp_path):
    data, out = tmp_path / 'data', tmp_path / 'out'
    _make_data(data)
    pd.DataFrame({'date': [], 'resting_hr': [], 'max_hr': []}).to_csv(
        data / 'wellness_daily.csv', index=False
    )
    payload = cli.run_race(
        data,
        out,
        today=TODAY,
        logger=lambda *a: None,
        race_date=dt.date.fromisoformat(RACE),
        distance_m=21097.5,
        distance_label='half marathon',
    )

    assert payload['summary']['refused']
    assert 'heart rate' in payload['refusal'].lower()


def test_a_thin_history_never_claims_the_modelled_tier(tmp_path):
    data = tmp_path / 'data'
    _make_data(data, weeks=3, per_week=3)
    payload, _ = _run(tmp_path)

    assert payload['summary']['confidence'] in ('trend', 'insufficient')
    assert payload['trajectory']['tier'] != 'modelled'


# --- the argparse surface ---------------------------------------------------


def test_main_accepts_the_race_subcommand(tmp_path):
    data, out = tmp_path / 'data', tmp_path / 'out'
    _make_data(data, end=REAL_TODAY)
    code = cli.main(
        [
            'race',
            '--data-dir',
            str(data),
            '--out-dir',
            str(out),
            '--race-date',
            MAIN_RACE,
            '--race-distance',
            'half',
            '--goal-time',
            '1:30:00',
            '--unavailable',
            _window(4, 13),
            '--age',
            '34',
            '--sex',
            'f',
        ]
    )

    assert code == 0
    payload = _written(out)
    assert payload['race']['label'] == 'half marathon'
    assert payload['goal']['time']['label'] == '1:30:00'


def test_unavailable_takes_several_windows_in_one_flag_and_repeated(tmp_path):
    data, out = tmp_path / 'data', tmp_path / 'out'
    _make_data(data, end=REAL_TODAY)
    code = cli.main(
        [
            'race',
            '--data-dir',
            str(data),
            '--out-dir',
            str(out),
            '--race-date',
            MAIN_RACE,
            '--race-distance',
            'half',
            '--unavailable',
            _window(2, 6),
            _window(5, 6),
            '--unavailable',
            _window(8, 6),
            '--age',
            '34',
            '--sex',
            'f',
        ]
    )

    assert code == 0
    # A window rarely lines up with the plan's own weeks, so a week it touches
    # may be fully away (`away`) or only partly (`41 km (away)`). Both count.
    weeks = [w['week_start'] for w in _written(out)['weeks'] if w['inactive']]
    # Every declared window shows up, not just the first: three separate
    # stretches of the block are away, in the three periods that were asked for.
    breaks = [
        w
        for i, w in enumerate(weeks)
        if i == 0
        or dt.date.fromisoformat(w) - dt.date.fromisoformat(weeks[i - 1])
        > dt.timedelta(days=7)
    ]
    assert len(breaks) == 3


def test_main_still_runs_analyze(tmp_path):
    data, out = tmp_path / 'data', tmp_path / 'out'
    _make_data(data)
    code = cli.main(['analyze', '--data-dir', str(data), '--out-dir', str(out)])

    assert code == 0
    assert (out / 'dashboard.json').exists()
    assert not (out / 'race_dashboard.json').exists()


def test_goal_time_and_goal_pace_are_mutually_exclusive(tmp_path):
    data, out = tmp_path / 'data', tmp_path / 'out'
    _make_data(data)
    with pytest.raises(SystemExit):
        cli.main(
            [
                'race',
                '--data-dir',
                str(data),
                '--out-dir',
                str(out),
                '--race-date',
                MAIN_RACE,
                '--race-distance',
                'half',
                '--goal-time',
                '1:30:00',
                '--goal-pace',
                '4:15',
            ]
        )


def test_a_goal_pace_becomes_a_goal_time(tmp_path):
    data, out = tmp_path / 'data', tmp_path / 'out'
    _make_data(data)
    cli.main(
        [
            'race',
            '--data-dir',
            str(data),
            '--out-dir',
            str(out),
            '--race-date',
            MAIN_RACE,
            '--race-distance',
            '10k',
            '--goal-pace',
            '4:30',
        ]
    )

    assert _written(out)['goal']['time']['label'] == '45:00'  # 4:30/km × 10 km


def test_the_fitness_estimate_is_anchored_to_a_maximal_effort(tmp_path):
    # calibrate() exists to put the heart-rate-derived series onto the Daniels
    # axis. If it is never called the whole scale floats, so the report must
    # say when it could not be anchored — and must not say it when it could.
    payload, _ = _run(tmp_path)

    assert 'hard enough to count as maximal' not in json.dumps(payload)


def test_a_history_with_no_hard_efforts_says_the_scale_is_unanchored(tmp_path):
    data = tmp_path / 'data'
    _make_data(data)
    # flatten every heart rate to an easy jog: nothing maximal anywhere
    activities = pd.read_csv(data / 'activities.csv')
    activities['avg_hr'] = 140.0
    activities['max_hr'] = 160.0
    activities.to_csv(data / 'activities.csv', index=False)
    for path in (data / 'activity_streams').glob('*.csv'):
        stream = pd.read_csv(path)
        stream['hr'] = 140.0
        stream.to_csv(path, index=False)

    payload, _ = _run(tmp_path)
    text = ' '.join(payload['caveats'])

    assert 'hard enough to count as maximal' in text
    assert 'time trial' in text


def test_the_race_dashboard_labels_its_dates_and_deltas_for_reading(tmp_path):
    payload, _ = _run(tmp_path)

    race_day = dt.date.fromisoformat(RACE)
    assert payload['race']['title'] == 'Half marathon'
    assert payload['race']['date_label'] == (
        f'{race_day:%a} {race_day.day} {race_day:%b %Y}'
    )
    first = payload['weeks'][0]
    assert '–' in first['dates_label'] and first['dates_label'][-4:].isdigit()
    assert first['phase_label'][0].isupper()
    deltas = [s['delta_label'] for s in payload['waterfall'] if 'delta_label' in s]
    assert deltas and all(':' in d and not d.endswith('s') for d in deltas)


# --- one athlete, one set of training paces --------------------------------


def _today_and_race(tmp_path, *, with_race=True):
    data, out = tmp_path / 'data', tmp_path / 'out'
    race_day = dt.date.fromisoformat(RACE)
    quiet = {'today': TODAY, 'logger': lambda *a: None}
    target = RaceTarget(race_day, 21097.5, 'half marathon') if with_race else None
    board = cli.run_analysis(data, out, race=target, **quiet)
    race = cli.run_race(data, out, race_date=race_day, distance_m=21097.5, **quiet)
    return board, race


def _easy(sessions):
    return next(s['pace']['label'] for s in sessions if s['zone'] == 'E')


def _add_old_best(data, days_ago):
    """One far faster run, as a personal best from another season."""
    activities = pd.read_csv(data / 'activities.csv')
    best = activities.iloc[0].copy()
    day = dt.date.fromisoformat(TODAY) - dt.timedelta(days=days_ago)
    best['activity_id'] = 'old-best'
    best['start_time_local'] = f'{day} 07:00:00'
    best['distance_m'], best['duration_s'] = 5000.0, 900.0
    best['avg_speed_mps'] = 5000.0 / 900.0
    pd.concat([best.to_frame().T, activities]).to_csv(
        data / 'activities.csv', index=False
    )


@pytest.mark.parametrize('weeks', [16, 3])
def test_today_and_race_give_the_same_paces_for_the_same_week(tmp_path, weeks):
    # three weeks is too little to trust the fitted level, so both screens
    # must take the fallback together
    _make_data(tmp_path / 'data', weeks=weeks)
    board, race = _today_and_race(tmp_path)

    assert _easy(board['week']['sessions']) == _easy(race['weeks'][0]['sessions'])
    for ahead, projected in zip(
        board['week']['month']['weeks'], race['weeks'][1:], strict=False
    ):
        assert _easy(ahead['sessions']) == _easy(projected['sessions'])


def test_an_easy_pace_held_to_heart_rate_is_the_same_on_both_screens(
    tmp_path, monkeypatch
):
    _make_data(tmp_path / 'data')
    plain, _ = _today_and_race(tmp_path)
    monkeypatch.setattr(cli.heartpace, 'easy_fast_pace', lambda *a: 600.0)
    board, race = _today_and_race(tmp_path)

    assert _easy(board['week']['sessions']).startswith('10:00')
    assert _easy(board['week']['sessions']) != _easy(plain['week']['sessions'])
    assert _easy(board['week']['sessions']) == _easy(race['weeks'][0]['sessions'])


def test_zones_say_where_they_come_from_and_which_go_together(tmp_path):
    _make_data(tmp_path / 'data')
    board, _ = _today_and_race(tmp_path, with_race=False)
    zoned = board['trends']['zones']
    assert 'Estimated from your max' in zoned['source']
    matched = {z['zone']: z['hr_target']['zones'] for z in zoned['pace']}
    assert matched['E'] == 'Z1–Z2' and matched['R'] is None
    assert all(z['usual_hr']['label'] for z in zoned['pace'])


def test_the_paces_do_not_depend_on_having_a_race(tmp_path):
    _make_data(tmp_path / 'data')
    board, race = _today_and_race(tmp_path, with_race=False)

    assert _easy(board['week']['sessions']) == _easy(race['weeks'][0]['sessions'])


def test_a_best_from_another_season_does_not_set_todays_paces(tmp_path):
    _make_data(tmp_path / 'data')
    before, _ = _today_and_race(tmp_path)
    _add_old_best(tmp_path / 'data', days_ago=500)
    after, _ = _today_and_race(tmp_path)

    athlete = after['details']['athlete']
    assert athlete['vdot'] > before['details']['athlete']['vdot'] + 5
    assert athlete['training_vdot'] == pytest.approx(
        before['details']['athlete']['training_vdot'], abs=0.5
    )


def test_a_short_history_is_priced_from_its_recent_best(tmp_path):
    _make_data(tmp_path / 'data', weeks=3)
    _add_old_best(tmp_path / 'data', days_ago=500)
    board, _ = _today_and_race(tmp_path)

    activities = pd.read_csv(tmp_path / 'data' / 'activities.csv')
    recent = activities[activities['activity_id'] != 'old-best']
    best = max(
        zones.vdot_from_effort(d, t)
        for d, t in zip(recent['distance_m'], recent['duration_s'], strict=True)
    )
    assert board['details']['athlete']['training_vdot'] == pytest.approx(best, abs=0.1)
