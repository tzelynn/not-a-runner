import numpy as np
import pandas as pd

from running_analysis import html_report, insights
from running_analysis.athlete import AthleteProfile


def _detail(n=12):
    return pd.DataFrame(
        {
            'activity_id': [str(i) for i in range(n)],
            'start_time_local': pd.date_range('2026-01-01 07:00', periods=n, freq='2D'),
            'activity_name': ['morning run'] * n,
            'distance_m': np.full(n, 10000.0),
            'duration_s': np.full(n, 3600.0),
            'avg_pace_s_per_km': np.full(n, 360.0),
            'gap_pace_s_per_km': np.full(n, 355.0),
            'avg_hr': np.full(n, 150.0),
            'max_hr': np.full(n, 175.0),
            'avg_cadence': np.full(n, 165.0),
            'temperature_c': np.full(n, 29.0),
            'elevation_gain_m': np.full(n, 12.0),
            'perf_index': np.linspace(3.0, 3.6, n),
            'trimp': np.full(n, 110.0),
            'ef': np.full(n, 0.88),
            'decoupling_pct': np.full(n, 3.4),
            'hr_drift_pct': np.full(n, 6.0),
            'pacing': ['negative'] * n,
            'z1_s': np.full(n, 600.0),
            'z2_s': np.full(n, 1200.0),
            'z3_s': np.full(n, 1200.0),
            'z4_s': np.full(n, 600.0),
            'z5_s': np.zeros(n),
            'easy_s': np.full(n, 1800.0),
            'moderate_s': np.full(n, 1200.0),
            'hard_s': np.full(n, 600.0),
        }
    )


def _results(detail=None):
    detail = _detail() if detail is None else detail
    profile = AthleteProfile(
        hr_max=200.0,
        hr_rest=50.0,
        vdot=45.0,
        hr_zones={'Z1': (125.0, 140.0), 'Z2': (140.0, 155.0)},
        pace_zones={'E': (418.3, 524.6), 'T': (351.7, 372.9)},
    )
    dates = pd.date_range('2026-01-01', periods=24, freq='D')
    training_load = {
        'acwr': pd.DataFrame(
            {'date': dates, 'acute': 60.0, 'chronic': 55.0, 'acwr': 1.09}
        ),
        'fitness_fatigue': pd.DataFrame(
            {'date': dates, 'fitness': 500.0, 'fatigue': 200.0, 'performance': 100.0}
        ),
    }
    trend = detail[['activity_id', 'start_time_local', 'perf_index']].copy()
    trend['perf_index_roll'] = trend['perf_index'].rolling(5, min_periods=1).mean()
    return {
        'runner_type': 'endurance-leaning (CS=3.10 m/s, confidence=moderate)',
        'athlete': {
            'hr_max': profile.hr_max,
            'hr_rest': profile.hr_rest,
            'vdot': profile.vdot,
            'hr_zones': profile.hr_zones,
            'pace_zones': profile.pace_zones,
        },
        'detail': detail,
        'progression': {'perf_trend': trend},
        'best_efforts': pd.DataFrame(
            {
                'distance_bucket_m': [5000, 10000],
                'activity_id': ['1', '2'],
                'start_time_local': pd.to_datetime(['2026-01-03', '2026-01-09']),
                'distance_m': [5020.0, 10008.0],
                'duration_s': [1500.0, 3300.0],
                'avg_speed_mps': [3.35, 3.03],
                'pace_s_per_km': [298.5, 330.0],
            }
        ),
        'training_load': training_load,
        'factors': None,
        'caveats': ['ACWR is exploratory.'],
        'insights': insights.derive_insights(detail, training_load, profile),
        'headline': insights.headline_stats(detail, training_load, profile),
        'recent_runs': 5,
        'generated_at': '2026-09-03 22:00',
        **html_report.build_results_extras(detail),
    }


def test_build_results_extras_shape():
    extras = html_report.build_results_extras(_detail())
    assert set(extras) == {'weekly', 'intensity', 'zone_seconds'}
    assert abs(sum(extras['intensity'].values()) - 1.0) < 1e-9


def test_render_html_report_is_a_complete_document():
    page = html_report.render_html_report(_results())
    assert page.startswith('<!doctype html>')
    assert page.rstrip().endswith('</html>')
    assert '<title>Running analysis' in page
    assert 'prefers-color-scheme: dark' in page  # both themes defined
    assert 'http://' not in page and 'https://' not in page  # self-contained


def test_render_html_report_has_every_section():
    page = html_report.render_html_report(_results())
    for heading in (
        'What the data says',
        'Performance over time',
        'Training load',
        'Intensity distribution',
        'Athlete profile and zones',
        'Recent runs',
        'Caveats and method',
    ):
        assert f'<h2>{heading}</h2>' in page


def test_render_html_report_shows_paces_in_min_per_km():
    page = html_report.render_html_report(_results())
    assert '6:58–8:45/km' in page  # E zone
    assert 'sec/km' not in page


def test_render_html_report_charts_are_inline_svg():
    page = html_report.render_html_report(_results())
    assert page.count('<svg') >= 4
    assert '<img' not in page


def test_render_html_report_honours_the_recent_runs_cap():
    results = _results()
    results['recent_runs'] = 3
    page = html_report.render_html_report(results)
    body = page.split('<h2>Recent runs</h2>')[1].split('</table>')[0]
    assert body.count('<tr>') == 4  # header + 3 rows


def test_render_html_report_survives_an_empty_bundle():
    page = html_report.render_html_report({})
    assert page.startswith('<!doctype html>')
    assert 'Running analysis' in page


def test_render_html_report_reports_a_missing_factor_model():
    page = html_report.render_html_report(_results())
    assert 'Not enough scored runs' in page


def test_write_html_report_writes_the_file(tmp_path):
    path = html_report.write_html_report(_results(), tmp_path / 'out')
    assert path.name == 'report.html'
    assert path.exists()
    assert '<h2>Recent runs</h2>' in path.read_text()


def test_render_html_report_escapes_activity_data():
    detail = _detail()
    detail.loc[0, 'pacing'] = '<script>alert(1)</script>'
    page = html_report.render_html_report(_results(detail))
    assert '<script>alert(1)</script>' not in page


def test_date_ticks_are_evenly_spaced_in_time():
    times = pd.date_range('2025-01-01', '2026-01-01', periods=50)
    ticks = html_report._date_ticks(pd.Series(times), count=5)
    assert len(ticks) >= 4
    gaps = [b[0] - a[0] for a, b in zip(ticks, ticks[1:], strict=False)]
    assert max(gaps) - min(gaps) < 1.0
