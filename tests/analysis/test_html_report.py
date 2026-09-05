import numpy as np
import pandas as pd

from running_analysis import html_report, insights, plan, readouts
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
    reads = readouts.run_readouts(detail, profile)
    return {
        'plan': plan.build_week_plan(detail, training_load, profile, reads),
        'runner_type': 'endurance-leaning (CS=3.10 m/s, confidence=moderate)',
        'athlete': {
            'hr_max': profile.hr_max,
            'hr_rest': profile.hr_rest,
            'vdot': profile.vdot,
            'hr_zones': profile.hr_zones,
            'pace_zones': profile.pace_zones,
        },
        'detail': detail,
        'readouts': reads,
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
        'Your week',
        'Where you stand',
        'What your recent runs said',
        'Your paces and zones',
        'Performance over time',
        'Training load',
        'Intensity distribution',
        'Caveats and method',
    ):
        assert f'<h2>{heading}</h2>' in page


def test_render_html_report_leads_with_the_plan_then_its_evidence():
    page = html_report.render_html_report(_results())
    order = [
        '<h2>Your week</h2>',
        '<h2>Where you stand</h2>',
        '<h2>What your recent runs said</h2>',
        '<h2>Your paces and zones</h2>',
        '<h2>Training load</h2>',
        '<h2>What the terms mean</h2>',
    ]
    positions = [page.index(heading) for heading in order]
    assert positions == sorted(positions)


def test_the_supporting_analysis_is_folded_away_but_the_plan_is_not():
    page = html_report.render_html_report(_results())
    plan_card = page.split('<h2>Your week</h2>')[0]
    assert plan_card.endswith('<section class="card">')
    for heading in ('Training load', 'Intensity distribution', 'What the terms mean'):
        assert f'<details class="card"><summary><h2>{heading}</h2>' in page


def test_the_plan_card_leads_with_the_stance_and_the_next_run():
    section = html_report._plan_section(_results())
    assert '<h2>Your week</h2>' in section
    assert '<div class="stance' in section
    assert 'week' in section.split('class="headline">')[1][:40]
    run_next = section.split('<div class="value">')[1].split('</div>')[0]
    assert '/km' in run_next  # the next run carries the pace to run it at


def test_the_plan_card_prints_the_weeks_sessions_with_their_purpose():
    section = html_report._plan_section(_results())
    menu = section.split("The week's sessions")[1]
    assert 'Long easy run' in menu and 'Easy run' in menu
    assert '6:58–8:45/km' in menu  # the athlete's own E zone
    assert 'aerobic anchor' in menu


def test_the_plan_card_escapes_nothing_into_raw_none():
    section = html_report._plan_section(_results())
    assert 'None' not in section
    assert 'nan' not in section


def test_a_bundle_with_no_plan_renders_no_plan_card():
    results = _results()
    results.pop('plan')
    assert html_report._plan_section(results) == ''
    page = html_report.render_html_report(results)
    assert '<h2>Your week</h2>' not in page
    assert '<h2>Where you stand</h2>' in page  # the rest of the report survives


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
    body = page.split('<h2>What your recent runs said</h2>')[1].split('</table>')[0]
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
    assert '<h2>What your recent runs said</h2>' in path.read_text()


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


def _comparisons(age=42, sex='M'):
    import dataclasses

    from running_analysis import norms
    from running_analysis.config import DEFAULTS

    cfg = dataclasses.replace(DEFAULTS, age=age, sex=sex)
    return norms.profile_comparisons(
        AthleteProfile(
            hr_max=185.0, hr_rest=52.0, vdot=48.0, hr_zones={}, pace_zones={}
        ),
        cfg,
    )


def test_report_explains_every_metric_in_a_glossary_section():
    import html as html_mod

    from running_analysis import glossary

    page = html_report.render_html_report(_results())
    assert '<h2>What the terms mean</h2>' in page
    for term in glossary.entries():
        assert f'<dt>{html_mod.escape(term.name)}' in page
        assert html_mod.escape(term.definition, quote=True) in page


def test_metric_labels_carry_their_explanation_as_hover_text():
    from running_analysis import glossary

    page = html_report.render_html_report(_results())
    # the tile and the table header both gloss the term at the point of use
    assert f'class="term" title="{glossary.short("vdot")}"' in page
    assert glossary.short('decoupling') in page
    assert glossary.short('trimp') in page


def test_benchmarks_section_places_the_athlete_in_the_published_distribution():
    results = _results()
    results['benchmarks'] = _comparisons()
    page = html_report.render_html_report(results)
    assert '<h2>How you compare</h2>' in page
    assert 'men aged 40–49' in page
    assert 'class="ch-strip-outer"' in page  # the distribution strip
    assert 'Kaminsky' in page  # the citation travels with the number
    assert '78th percentile' in page or 'percentile' in page


def test_every_benchmark_chart_has_a_table_twin():
    results = _results()
    results['benchmarks'] = _comparisons()
    page = html_report.render_html_report(results)
    section = page[page.index('How you compare') : page.index('Wellness factor')]
    # one strip and one table per comparison, and the athlete's own row in each
    assert section.count('class="ch-strip-outer"') == len(results['benchmarks'])
    assert section.count('<table>') == len(results['benchmarks'])
    assert section.count('<strong>You (') == len(results['benchmarks'])
    for level in (10, 25, 50, 75, 90):
        assert f'{level}th percentile' in section


def test_benchmarks_section_says_how_to_unlock_it_when_the_profile_is_unset():
    page = html_report.render_html_report(_results())  # no benchmarks key
    assert '<h2>How you compare</h2>' in page
    assert '--age' in page and '--sex' in page
    assert 'class="ch-strip-outer"' not in page  # no strip drawn, only its CSS


def test_a_modelled_distribution_is_labelled_as_modelled():
    results = _results()
    results['benchmarks'] = _comparisons()
    page = html_report.render_html_report(results)
    assert 'modelled from a published mean and SD' in page


def test_the_report_stays_self_contained_with_the_new_sections():
    results = _results()
    results['benchmarks'] = _comparisons()
    page = html_report.render_html_report(results)
    assert 'http://' not in page and 'https://' not in page
    assert 'base64' not in page


def _easy_detail(n=4):
    detail = _detail(n)
    detail['easy_s'] = 3000.0
    detail['moderate_s'] = 400.0
    detail['hard_s'] = 200.0
    detail['gap_pace_s_per_km'] = 330.0  # faster than the E zone
    return detail


def _results_with_benchmarks():
    results = _results()
    results['benchmarks'] = _comparisons()
    return results


def _runs_section(results):
    return html_report._runs_section(results)


def test_recent_runs_reads_each_run_instead_of_only_printing_its_numbers():
    section = _runs_section(_results())
    assert 'Session' in section and 'What it says' in section
    assert 'Quality session held together' in section
    assert 'of the time was at Z4–Z5' in section


def test_recent_runs_keeps_the_technical_numbers_behind_a_disclosure():
    section = _runs_section(_results())
    assert 'Show the underlying numbers' in section
    raw = section.split('<details class="raw">')[1]
    for header in ('GAP', 'Perf index', 'EF', 'Decoupling', 'TRIMP'):
        assert header in raw
    # the technical headers are no longer in the plain-language table
    reading = section.split('<details class="raw">')[0]
    assert 'Decoupling' not in reading and 'TRIMP' not in reading


def test_the_plan_collects_the_repeated_advice_into_what_to_change():
    section = html_report._plan_section(_results(_easy_detail()))
    assert 'What to change' in section
    assert 'Run too hard for an easy day' in section
    assert '4 of these runs' in section
    assert 'Hold easy days to' in section


def test_the_plan_says_when_nothing_needs_changing():
    section = html_report._plan_section(_results())
    assert 'Nothing in this window needs changing' in section
    assert 'What to change' not in section


def test_the_recent_runs_table_does_not_repeat_the_plans_advice():
    section = _runs_section(_results(_easy_detail()))
    assert 'What to change' not in section


def test_recent_runs_places_each_run_against_the_athletes_own_recent_form():
    section = _runs_section(_results())
    assert 'vs recent form' in section
    assert 'in line' in section or 'class="up"' in section


def test_recent_runs_survives_a_bundle_with_no_readouts():
    results = _results()
    results.pop('readouts')
    section = _runs_section(results)
    assert '<h2>What your recent runs said</h2>' in section


def test_the_percentile_section_says_which_direction_is_better():
    page = html_report.render_html_report(_results_with_benchmarks())
    section = page.split('<h2>How you compare</h2>')[1]
    assert 'higher is better' in section  # VDOT
    assert 'lower is better' in section  # resting heart rate
    assert 'no better direction' in section  # max heart rate
    assert 'Higher is better for VDOT' in section
    assert 'more favourable than' in section
    assert 'Neither direction is better' in section


def test_the_percentile_section_says_what_moves_each_metric():
    page = html_report.render_html_report(_results_with_benchmarks())
    section = page.split('<h2>How you compare</h2>')[1]
    assert 'How to raise it:' in section
    assert 'How to bring it down:' in section
    assert 'How to read it:' in section  # max heart rate is not trainable


def test_the_profile_card_explains_how_to_raise_vdot():
    page = html_report.render_html_report(_results())
    section = page.split('<h2>Your paces and zones</h2>')[1]
    assert 'VDOT is the number every pace zone below is cut from.' in section
    assert 'How to raise it:' in section
    assert 'threshold pace' in section


def test_the_glossary_gives_every_term_a_direction_and_a_way_to_move_it():
    from running_analysis import glossary

    page = html_report.render_html_report(_results())
    section = page.split('<h2>What the terms mean</h2>')[1]
    for term in glossary.entries():
        assert glossary.direction_phrase(term.direction) in section
        assert html_report._esc(term.improve) in section, term.key
