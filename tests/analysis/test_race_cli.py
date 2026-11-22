import datetime as dt
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from running_analysis import cli

TODAY = '2026-09-06'
RACE = '2026-12-13'


def _make_data(data_dir: Path, weeks=16, per_week=4):
    """A real export: a progressing athlete with streams, activities, wellness."""
    (data_dir / 'activity_streams').mkdir(parents=True)
    rows, wellness_rows = [], []
    start = dt.date.fromisoformat(TODAY) - dt.timedelta(weeks=weeks)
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


def test_race_writes_both_reports_and_is_rerunnable(tmp_path):
    summary, out = _run(tmp_path)

    assert Path(summary['race_report']).name == 'race_report.md'
    assert Path(summary['race_report_html']).name == 'race_report.html'
    assert (out / 'race_report.html').exists()
    assert summary['weeks'] > 0
    assert summary['errors'] == 0

    again, _ = _run(tmp_path)
    assert again['weeks'] == summary['weeks']
    assert again['predicted_s'] == pytest.approx(summary['predicted_s'])


def test_analyze_output_is_untouched_by_the_race_subcommand(tmp_path):
    # The whole contract of a separate subcommand: a runner with no race on the
    # calendar must see byte-identical output to before this feature existed.
    data, out = tmp_path / 'data', tmp_path / 'out'
    _make_data(data)
    cli.run_analysis(data, out, today=TODAY, logger=lambda *a: None)
    before = {name: (out / name).read_text() for name in ('report.html', 'report.md')}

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


def test_the_race_report_names_the_distance_and_the_date(tmp_path):
    _, out = _run(tmp_path)
    md = (out / 'race_report.md').read_text()

    assert 'half marathon' in md
    assert RACE in md


def test_an_inactivity_window_reaches_the_report(tmp_path):
    _, out = _run(
        tmp_path,
        windows=[cli._parse_window('2026-10-12:2026-10-25')],
    )
    md = (out / 'race_report.md').read_text()

    # weeks are counted from today, so the window lands on the weeks that
    # overlap it rather than on its own start date
    away_rows = [line for line in md.splitlines() if '| away |' in line]
    assert away_rows
    for row in away_rows:
        week_start = dt.date.fromisoformat(row.split('|')[1].strip())
        assert dt.date(2026, 10, 5) <= week_start <= dt.date(2026, 10, 25)


def test_removing_the_window_predicts_a_faster_race(tmp_path):
    away, _ = _run(tmp_path, windows=[cli._parse_window('2026-10-12:2026-10-25')])
    steady, _ = _run(tmp_path)

    assert steady['predicted_s'] < away['predicted_s']


def test_a_goal_is_rated(tmp_path):
    summary, out = _run(tmp_path, goal_s=5400.0)
    md = (out / 'race_report.md').read_text()

    assert summary['goal_verdict'] in (
        'likely',
        'realistic',
        'ambitious',
        'unlikely',
    )
    assert 'Can You Hit Your Target' in md


def test_the_ensemble_uses_more_than_one_model(tmp_path):
    # The streams contain genuinely hard efforts, so Riegel and critical speed
    # should both have something to work from — if the CLI forgets to pass the
    # mean-maximal curve through, this drops to a single-model prediction.
    _, out = _run(tmp_path)
    md = (out / 'race_report.md').read_text()

    models = md.split('## How This Was Predicted')[1]
    used = len(re.findall(r'\n\| [A-Z][^|]*\| \d+:\d\d', models))
    assert used >= 2, models


# --- refusals ---------------------------------------------------------------


def test_a_race_in_the_past_is_refused(tmp_path):
    summary, out = _run(tmp_path, race_date=dt.date(2026, 1, 1))

    assert summary['errors'] or summary.get('refused')
    md = (out / 'race_report.md').read_text()
    assert 'past' in md.lower() or 'not enough' in md.lower()


def test_no_wellness_means_a_named_refusal_not_a_crash(tmp_path):
    data, out = tmp_path / 'data', tmp_path / 'out'
    _make_data(data)
    pd.DataFrame({'date': [], 'resting_hr': [], 'max_hr': []}).to_csv(
        data / 'wellness_daily.csv', index=False
    )
    summary = cli.run_race(
        data,
        out,
        today=TODAY,
        logger=lambda *a: None,
        race_date=dt.date.fromisoformat(RACE),
        distance_m=21097.5,
        distance_label='half marathon',
    )

    md = (out / 'race_report.md').read_text()
    assert summary.get('refused')
    assert 'heart rate' in md.lower()


def test_a_thin_history_never_claims_the_modelled_tier(tmp_path):
    data = tmp_path / 'data'
    _make_data(data, weeks=3, per_week=3)
    summary, out = _run(tmp_path)
    md = (out / 'race_report.md').read_text()

    assert summary['confidence'] in ('trend', 'insufficient')
    assert 'modelled' not in md.split('## What the Terms Mean')[0]


# --- the argparse surface ---------------------------------------------------


def test_main_accepts_the_race_subcommand(tmp_path):
    data, out = tmp_path / 'data', tmp_path / 'out'
    _make_data(data)
    code = cli.main(
        [
            'race',
            '--data-dir',
            str(data),
            '--out-dir',
            str(out),
            '--race-date',
            RACE,
            '--race-distance',
            'half',
            '--goal-time',
            '1:30:00',
            '--unavailable',
            '2026-10-12:2026-10-25',
            '--age',
            '34',
            '--sex',
            'f',
        ]
    )

    assert code == 0
    assert (out / 'race_report.html').exists()
    assert 'half marathon' in (out / 'race_report.md').read_text()


def test_unavailable_takes_several_windows_in_one_flag_and_repeated(tmp_path):
    data, out = tmp_path / 'data', tmp_path / 'out'
    _make_data(data)
    code = cli.main(
        [
            'race',
            '--data-dir',
            str(data),
            '--out-dir',
            str(out),
            '--race-date',
            RACE,
            '--race-distance',
            'half',
            '--unavailable',
            '2026-10-12:2026-10-18',
            '2026-11-02:2026-11-08',
            '--unavailable',
            '2026-11-23:2026-11-29',
            '--age',
            '34',
            '--sex',
            'f',
        ]
    )

    assert code == 0
    # A window rarely lines up with the plan's own weeks, so a week it touches
    # may be fully away (`away`) or only partly (`41 km (away)`). Both count.
    weeks = [
        line.split('|')[1].strip()
        for line in (out / 'race_report.md').read_text().splitlines()
        if line.startswith('| 2026-') and 'away' in line
    ]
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
    assert (out / 'report.html').exists()
    assert not (out / 'race_report.html').exists()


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
                RACE,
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
            RACE,
            '--race-distance',
            '10k',
            '--goal-pace',
            '4:30',
        ]
    )
    md = (out / 'race_report.md').read_text()

    assert '45:00' in md  # 4:30/km over 10 km


def test_the_fitness_estimate_is_anchored_to_a_maximal_effort(tmp_path):
    # calibrate() exists to put the heart-rate-derived series onto the Daniels
    # axis. If it is never called the whole scale floats, so the report must
    # say when it could not be anchored — and must not say it when it could.
    _, out = _run(tmp_path)
    md = (out / 'race_report.md').read_text()

    assert 'hard enough to count as maximal' not in md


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

    _, out = _run(tmp_path)
    md = (out / 'race_report.md').read_text()

    assert 'hard enough to count as maximal' in md
    assert 'time trial' in md
