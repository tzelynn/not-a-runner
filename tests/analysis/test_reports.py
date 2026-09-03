import numpy as np
import pandas as pd

from running_analysis import reports
from running_analysis.insights import Insight


def _detail(n=4):
    return pd.DataFrame(
        {
            'activity_id': [str(i) for i in range(n)],
            'start_time_local': pd.date_range('2026-01-01 07:00', periods=n, freq='2D'),
            'distance_m': np.full(n, 10000.0),
            'duration_s': np.full(n, 3600.0),
            'avg_pace_s_per_km': np.full(n, 360.0),
            'gap_pace_s_per_km': np.full(n, 355.0),
            'avg_hr': np.full(n, 150.0),
            'perf_index': np.full(n, 3.5),
            'trimp': np.full(n, 110.0),
            'ef': np.full(n, 0.88),
            'decoupling_pct': np.full(n, 3.4),
            'pacing': ['even'] * n,
        }
    )


def test_write_report_creates_md_and_csvs(tmp_path):
    results = {
        'factors': None,
        'progression': {'perf_trend': pd.DataFrame({'perf_index': [1.0, 1.1]})},
        'runner_type': 'endurance-leaning',
        'caveats': ['ACWR is exploratory.'],
        'chart_paths': [],
    }
    path = reports.write_report(results, tmp_path)
    assert path.name == 'report.md'
    text = path.read_text()
    assert '## Progression' in text and '## Caveats' in text
    assert 'endurance-leaning' in text
    assert (tmp_path / 'progression_perf_trend.csv').exists()


def test_write_report_renders_training_load_section(tmp_path):
    results = {
        'factors': None,
        'progression': {},
        'training_load': {
            'acwr': pd.DataFrame({'acute': [1.0], 'chronic': [1.0], 'acwr': [1.0]}),
            'daily_load': pd.DataFrame({'date': ['2026-01-01'], 'trimp': [50.0]}),
        },
        'runner_type': 'unknown',
        'caveats': [],
        'chart_paths': [],
    }
    path = reports.write_report(results, tmp_path)
    text = path.read_text()
    assert '## Training Load' in text
    assert '### acwr' in text and '### daily_load' in text
    assert (tmp_path / 'training_load_acwr.csv').exists()
    assert (tmp_path / 'training_load_daily_load.csv').exists()
    # Training Load must appear after Progression and before Caveats.
    assert (
        text.index('## Progression')
        < text.index('## Training Load')
        < text.index('## Caveats')
    )


def test_write_report_renders_athlete_profile_as_tables(tmp_path):
    results = {
        'factors': None,
        'progression': {},
        'runner_type': 'endurance-leaning',
        'caveats': [],
        'chart_paths': [],
        'athlete': {
            'hr_max': 185.0,
            'hr_rest': 48.0,
            'vdot': 45.5,
            'hr_zones': {'Z1': (100.0, 120.0), 'Z2': (120.0, 140.0)},
            'pace_zones': {'E': (300.0, 340.0), 'T': (250.0, 260.0)},
        },
    }
    path = reports.write_report(results, tmp_path)
    text = path.read_text()
    assert '## Athlete Profile' in text
    assert '| HR max | 185 bpm |' in text
    assert '| HR rest | 48 bpm |' in text
    assert '| VDOT | 45.5 |' in text
    assert '| Z1 | 100-120 bpm |' in text
    # Athlete Profile must render before Factors.
    assert text.index('## Athlete Profile') < text.index('## Factors')


def test_write_report_renders_pace_zones_in_min_per_km(tmp_path):
    results = {
        'progression': {},
        'caveats': [],
        'athlete': {
            'hr_max': 185.0,
            'hr_rest': 48.0,
            'vdot': 45.5,
            'hr_zones': {},
            'pace_zones': {'E': (418.3, 524.6), 'T': (351.7, 372.9)},
        },
    }
    text = reports.write_report(results, tmp_path).read_text()
    assert '### Pace zones (min/km)' in text
    assert '| E | Easy / long run | 6:58–8:45/km |' in text
    assert '| T | Threshold / tempo | 5:52–6:13/km |' in text
    assert 'sec/km' not in text


def test_write_report_frames_render_as_pipe_tables(tmp_path):
    df = pd.DataFrame({'a': [1.0, 2.0], 'b': [3.0, 4.0]})
    text = reports.write_report(
        {'progression': {'perf_trend': df}, 'caveats': []}, tmp_path
    ).read_text()
    assert '| a | b |' in text
    assert '| --- | --- |' in text
    assert '| 1.000 | 3.000 |' in text


def test_write_report_caps_table_rows_and_says_so(tmp_path):
    df = pd.DataFrame({'a': list(range(50))})
    text = reports.write_report(
        {'progression': {'perf_trend': df}, 'caveats': []}, tmp_path
    ).read_text()
    assert 'Showing 20 of 50 rows' in text
    # the CSV keeps everything
    assert len(pd.read_csv(tmp_path / 'progression_perf_trend.csv')) == 50


def test_write_report_renders_insights_with_tier_and_action(tmp_path):
    results = {
        'progression': {},
        'caveats': [],
        'insights': [
            Insight(
                'acwr',
                'Load is high',
                'ACWR is 1.6.',
                'Back off.',
                'warning',
                'exploratory',
            ),
            Insight('pacing', 'Pacing is good', 'Mostly even splits.', None, 'good'),
        ],
    }
    text = reports.write_report(results, tmp_path).read_text()
    assert '## Key Insights' in text
    assert '### [WARNING] Load is high _(exploratory)_' in text
    assert '**Do:** Back off.' in text
    assert '### [GOOD] Pacing is good' in text
    assert text.index('## Key Insights') < text.index('## Factors')


def test_write_report_renders_recent_runs_and_writes_run_detail_csv(tmp_path):
    results = {'progression': {}, 'caveats': [], 'detail': _detail()}
    text = reports.write_report(results, tmp_path).read_text()
    assert '## Recent Runs' in text
    assert '| 2026-01-07 | 10.00 km | 1:00:00 | 6:00/km | 5:55/km | 150 |' in text
    # newest run first
    assert text.index('2026-01-07') < text.index('2026-01-01')
    assert (tmp_path / 'run_detail.csv').exists()
    assert len(pd.read_csv(tmp_path / 'run_detail.csv')) == 4


def test_write_report_writes_weekly_summary_csv(tmp_path):
    weekly = pd.DataFrame(
        {
            'week_start': pd.to_datetime(['2026-01-05']),
            'runs': [3],
            'distance_km': [28.9],
            'duration_s': [12236.0],
            'trimp': [429.0],
            'easy_share': [0.34],
        }
    )
    text = reports.write_report(
        {'progression': {}, 'caveats': [], 'weekly': weekly}, tmp_path
    ).read_text()
    assert '## Weekly Summary' in text
    assert (tmp_path / 'weekly_summary.csv').exists()


def test_write_report_links_the_html_twin(tmp_path):
    text = reports.write_report(
        {
            'progression': {},
            'caveats': [],
            'html_report': str(tmp_path / 'report.html'),
        },
        tmp_path,
    ).read_text()
    assert '[report.html](report.html)' in text


def test_write_report_without_athlete_key_renders_no_section(tmp_path):
    results = {
        'factors': None,
        'progression': {},
        'runner_type': 'unknown',
        'caveats': [],
        'chart_paths': [],
    }
    path = reports.write_report(results, tmp_path)
    text = path.read_text()
    assert '## Athlete Profile' not in text
