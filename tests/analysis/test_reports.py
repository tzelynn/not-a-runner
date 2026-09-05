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
    assert '## Performance and Progression' in text and '## Caveats' in text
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
    # the per-day series are pointed at, not dumped into the prose
    assert (
        '`training_load_acwr.csv`' in text and '`training_load_daily_load.csv`' in text
    )
    assert (tmp_path / 'training_load_acwr.csv').exists()
    assert (tmp_path / 'training_load_daily_load.csv').exists()
    assert '| acute | chronic | acwr |' not in text
    # Training Load must appear after Progression and before Caveats.
    assert (
        text.index('## Performance and Progression')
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
    assert '## Your Paces and Zones' in text
    assert '| HR max | 185 bpm |' in text
    assert '| HR rest | 48 bpm |' in text
    assert '| VDOT | 45.5 |' in text
    assert '| Z1 | 100-120 bpm |' in text
    # Athlete Profile must render before Factors.
    assert text.index('## Your Paces and Zones') < text.index(
        '## What Predicts Your Performance'
    )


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
        {'progression': {'pace_duration_curve': df}, 'caveats': []}, tmp_path
    ).read_text()
    assert '| a | b |' in text
    assert '| --- | --- |' in text
    assert '| 1.000 | 3.000 |' in text


def test_write_report_caps_table_rows_and_says_so(tmp_path):
    df = pd.DataFrame({'a': list(range(50))})
    text = reports.write_report(
        {'progression': {'pace_duration_curve': df}, 'caveats': []}, tmp_path
    ).read_text()
    assert 'Showing 20 of 50 rows' in text
    # the CSV keeps everything
    assert len(pd.read_csv(tmp_path / 'progression_pace_duration_curve.csv')) == 50


def test_write_report_points_at_the_long_frames_instead_of_dumping_them(tmp_path):
    trend = pd.DataFrame({'perf_index': [1.0] * 50})
    text = reports.write_report(
        {'progression': {'perf_trend': trend}, 'caveats': []}, tmp_path
    ).read_text()
    assert '`progression_perf_trend.csv`' in text
    assert 'Showing 20 of 50 rows' not in text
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
    assert '## What Needs Attention' in text
    assert '### [WARNING] Load is high _(exploratory)_' in text
    assert '**Do:** Back off.' in text
    # findings that ask for nothing are grouped after the ones that do
    assert '## Everything Else the Data Found' in text
    assert '### [GOOD] Pacing is good' in text
    assert text.index('### [WARNING] Load is high') < text.index(
        '### [GOOD] Pacing is good'
    )
    assert text.index('## What Needs Attention') < text.index(
        '## What Predicts Your Performance'
    )


def _profile(**overrides):
    from running_analysis.athlete import AthleteProfile

    fields = {
        'hr_max': 190.0,
        'hr_rest': 50.0,
        'vdot': 45.0,
        'hr_zones': {},
        'pace_zones': {'E': (418.3, 524.6), 'T': (351.7, 372.9)},
    }
    fields.update(overrides)
    return AthleteProfile(**fields)


def _zoned_detail(gap_pace=480.0):
    detail = _detail()
    detail['easy_s'] = 3000.0
    detail['moderate_s'] = 400.0
    detail['hard_s'] = 200.0
    detail['gap_pace_s_per_km'] = gap_pace
    return detail


def _readouts(detail):
    from running_analysis import readouts

    return readouts.run_readouts(detail, _profile())


def _with_plan(detail):
    """A result bundle carrying the plan, the way ``run_analysis`` builds it."""
    from running_analysis import plan

    reads = _readouts(detail)
    return {
        'progression': {},
        'caveats': [],
        'detail': detail,
        'readouts': reads,
        'plan': plan.build_week_plan(detail, {}, _profile(), reads),
    }


def test_write_report_renders_recent_runs_and_writes_run_detail_csv(tmp_path):
    detail = _detail()
    results = {
        'progression': {},
        'caveats': [],
        'detail': detail,
        'readouts': _readouts(detail),
    }
    text = reports.write_report(results, tmp_path).read_text()
    assert '## What Your Recent Runs Said' in text
    assert '| 2026-01-07 | 10.00 km | 1:00:00 | 6:00/km |' in text
    # newest run first
    assert text.index('2026-01-07') < text.index('2026-01-01')
    assert (tmp_path / 'run_detail.csv').exists()
    assert len(pd.read_csv(tmp_path / 'run_detail.csv')) == 4


def test_recent_runs_reads_the_run_and_keeps_the_numbers_in_a_second_table(tmp_path):
    detail = _zoned_detail()
    results = {
        'progression': {},
        'caveats': [],
        'detail': detail,
        'readouts': _readouts(detail),
    }
    text = reports.write_report(results, tmp_path).read_text()
    reading, raw = text.split('### The Numbers Behind Them')
    assert '| Session | vs recent form | What it says |' in reading
    assert '**Aerobic long run done properly**' in reading
    # the technical columns moved out of the reading table
    assert '| EF | Decoupling |' not in reading
    assert (
        '| Date | GAP | Avg HR | Perf index | EF | Decoupling | Pacing | TRIMP |' in raw
    )


def test_the_plan_lists_the_changes_worth_making(tmp_path):
    detail = _zoned_detail(gap_pace=330.0)  # faster than the E zone
    results = _with_plan(detail)
    text = reports.write_report(results, tmp_path).read_text()
    assert '### What to Change' in text
    assert '- **Run too hard for an easy day** (4 of your recent runs) —' in text
    assert 'Hold easy days to 6:58–8:45/km.' in text
    # the changes lead the report, in the plan, not the recent-runs section
    assert text.index('### What to Change') < text.index(
        '## What Your Recent Runs Said'
    )


def test_the_plan_says_when_nothing_needs_changing(tmp_path):
    detail = _zoned_detail()
    results = _with_plan(detail)
    text = reports.write_report(results, tmp_path).read_text()
    assert 'Nothing in the recent window needs changing' in text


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
    assert '### Recent weeks' in text
    assert '| 2026-01-05 | 3 | 28.9 km |' in text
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
    assert '## Your Paces and Zones' not in text


def _benchmarks(age=42, sex='M'):
    import dataclasses

    from running_analysis import norms
    from running_analysis.athlete import AthleteProfile
    from running_analysis.config import DEFAULTS

    return norms.profile_comparisons(
        AthleteProfile(
            hr_max=185.0, hr_rest=52.0, vdot=48.0, hr_zones={}, pace_zones={}
        ),
        dataclasses.replace(DEFAULTS, age=age, sex=sex),
    )


def test_markdown_twin_carries_the_glossary(tmp_path):
    from running_analysis import glossary

    reports.write_report({'detail': _detail()}, tmp_path)
    text = (tmp_path / 'report.md').read_text()
    assert '## What the Terms Mean' in text
    for term in glossary.entries():
        assert f'**{term.name}' in text
        assert term.definition in text


def test_markdown_twin_carries_the_population_comparisons(tmp_path):
    reports.write_report({'detail': _detail(), 'benchmarks': _benchmarks()}, tmp_path)
    text = (tmp_path / 'report.md').read_text()
    assert '## How You Compare' in text
    assert 'men aged 40–49' in text
    assert '| 50th percentile | 37.8 |' in text
    assert '**You (' in text
    assert 'Kaminsky' in text  # citation next to the number
    assert 'not runners' in text  # cohort caveat next to the number


def test_markdown_twin_explains_a_missing_comparison(tmp_path):
    reports.write_report({'detail': _detail()}, tmp_path)
    text = (tmp_path / 'report.md').read_text()
    assert '## How You Compare' in text
    assert '--age' in text and '--sex' in text
    assert 'percentile' not in text.split('## What the Terms Mean')[0]


def test_the_markdown_percentiles_say_which_direction_is_better(tmp_path):
    import dataclasses

    from running_analysis import norms
    from running_analysis.config import DEFAULTS

    cfg = dataclasses.replace(DEFAULTS, age=42, sex='M')
    results = {
        'progression': {},
        'caveats': [],
        'benchmarks': norms.profile_comparisons(_profile(hr_max=185.0), cfg),
    }
    text = reports.write_report(results, tmp_path, cfg).read_text()
    section = text.split('## How You Compare')[1].split('## Factors')[0]
    assert '**Which way is better:** higher is better.' in section
    assert '**Which way is better:** lower is better.' in section
    assert '**Which way is better:** no better direction.' in section
    assert 'Higher is better for VDOT' in section
    assert 'Neither direction is better' in section
    # and each one says what moves it
    assert '**How to raise it:**' in section
    assert '**How to bring it down:**' in section


def test_the_markdown_profile_explains_how_to_raise_vdot(tmp_path):
    results = {
        'progression': {},
        'caveats': [],
        'athlete': {
            'hr_max': 190.0,
            'hr_rest': 50.0,
            'vdot': 45.0,
            'hr_zones': {},
            'pace_zones': {'E': (418.3, 524.6)},
        },
    }
    text = reports.write_report(results, tmp_path).read_text()
    section = text.split('## Your Paces and Zones')[1]
    assert 'VDOT is the number every pace zone below is cut from.' in section
    assert '**How to raise it:**' in section
    assert 'Guidance: Daniels' in section


def test_the_markdown_glossary_carries_direction_and_how_to_move_each_term(tmp_path):
    from running_analysis import glossary

    text = reports.write_report(
        {'progression': {}, 'caveats': []}, tmp_path
    ).read_text()
    section = text.split('## What the Terms Mean')[1]
    for term in glossary.entries():
        assert f'_({glossary.direction_phrase(term.direction)})_' in section
        assert term.improve in section, term.key
