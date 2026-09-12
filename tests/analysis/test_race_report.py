import datetime as dt
import re
import sys

import pytest

from running_analysis import glossary, race_html, raceplan, racetime, reports
from running_analysis.config import DEFAULTS

sys.path.insert(0, str(__import__('pathlib').Path(__file__).parent))
from test_raceplan import PROFILE, TODAY, _curve, _detail, _window  # noqa: E402


def _plan(**kw):
    kw.setdefault('detail', _detail())
    kw.setdefault('profile', PROFILE)
    kw.setdefault('distance_m', racetime.STANDARD_DISTANCES['half'])
    kw.setdefault('race_date', TODAY + dt.timedelta(weeks=14))
    kw.setdefault('today', TODAY)
    return raceplan.build_race_plan(**kw)


def _bundle(**kw):
    plan = _plan(**kw)
    return {
        'race': plan,
        'generated_at': '2026-09-06 08:00',
        'caveats': list(plan.caveats) if plan else [],
    }


def _write(tmp_path, **kw):
    bundle = _bundle(**kw)
    html_path = race_html.write_race_report_html(bundle, tmp_path)
    md_path = reports.write_race_report(bundle, tmp_path, DEFAULTS)
    return html_path.read_text(), md_path.read_text(), html_path, md_path


# --- both files ------------------------------------------------------------


def test_both_reports_are_written_and_the_markdown_links_to_the_html(tmp_path):
    page, md, html_path, md_path = _write(tmp_path)

    assert html_path.name == 'race_report.html'
    assert md_path.name == 'race_report.md'
    assert page.startswith('<!doctype html>')
    assert 'race_report.html' in md


def test_the_html_is_self_contained(tmp_path):
    page, _, _, _ = _write(tmp_path)

    assert 'http://' not in page
    assert 'https://' not in page
    assert '<img' not in page
    assert 'base64' not in page
    assert '<style>' in page


def test_the_report_leads_with_the_race(tmp_path):
    page, md, _, _ = _write(tmp_path)

    assert page.index('Your race') < page.index('Week by week')
    assert md.index('# ') < md.index('## Week by Week')


# --- no bare point estimates -----------------------------------------------


def test_every_projected_week_shows_a_range_beside_its_time(tmp_path):
    from running_analysis import formatting as fmt

    plan = _plan()
    page, _md, _, _ = _write(tmp_path)

    for week in plan.weeks:
        assert fmt.fmt_duration(week.predicted_s) in page
        assert fmt.fmt_duration(week.lo_s) in page
        assert fmt.fmt_duration(week.hi_s) in page


def test_the_headline_prediction_never_appears_without_its_band(tmp_path):
    plan = _plan()
    page, md, _, _ = _write(tmp_path)
    from running_analysis import formatting as fmt

    for text in (page, md):
        assert fmt.fmt_duration(plan.prediction.time_s) in text
        assert fmt.fmt_duration(plan.prediction.lo_s) in text
        assert fmt.fmt_duration(plan.prediction.hi_s) in text


def test_the_confidence_tier_is_printed(tmp_path):
    plan = _plan()
    page, md, _, _ = _write(tmp_path)

    for text in (page, md):
        assert plan.confidence in text


# --- the week table ---------------------------------------------------------


def test_the_week_table_has_one_row_per_projected_week(tmp_path):
    plan = _plan()
    page, md, _, _ = _write(tmp_path)

    rows = re.findall(r'<tr>', page)
    assert len(rows) >= len(plan.weeks)
    for week in plan.weeks:
        assert str(week.week_start.date()) in page


def test_inactive_weeks_are_visible_in_both_twins(tmp_path):
    page, md, _, _ = _write(tmp_path, windows=[_window(4, weeks=2)])

    assert 'Away' in page or 'away' in page
    assert 'away' in md.lower()


def test_a_partial_week_shows_its_volume_rather_than_only_the_word_away(tmp_path):
    # It is a planned week with kilometres in it, and the plan's own numbers
    # may not be reachable only from the chart's hover text.
    window = _window(4, weeks=2, retained=0.4)
    plan = _plan(windows=[window])
    away = next(w for w in plan.weeks if w.inactive)
    page, md, _, _ = _write(tmp_path, windows=[window])

    printed = f'{away.volume_km:.0f}'
    assert away.volume_km > 0
    assert f'{printed} (Away)' in page
    assert f'{printed} (away)' in md
    # And the sentence that explains why a week marked away has volume in it.
    assert away.note in md
    assert '40%' in page


def test_every_chart_has_a_table_twin(tmp_path):
    page, _, _, _ = _write(tmp_path)

    charts = page.count('<svg')
    tables = page.count('<table')
    assert charts >= 1
    assert tables >= charts


# --- the ensemble -----------------------------------------------------------


def test_the_report_shows_how_the_prediction_was_made(tmp_path):
    plan = _plan()
    page, md, _, _ = _write(tmp_path)

    for member in plan.prediction.members:
        assert member.name in page
        assert member.name in md
    # including the ones that could not be used, and why
    blocked = [m for m in plan.prediction.members if m.time_s is None]
    for member in blocked:
        assert member.unavailable_reason in page


# --- the goal ---------------------------------------------------------------


def test_a_goal_is_rated_in_both_twins(tmp_path):
    baseline = _plan().prediction.time_s
    page, md, _, _ = _write(tmp_path, goal_s=baseline * 0.75)

    for text in (page, md):
        assert 'unlikely' in text
        assert '%' in text


def test_an_impossible_goal_says_what_is_possible_instead(tmp_path):
    baseline = _plan().prediction.time_s
    page, md, _, _ = _write(tmp_path, goal_s=baseline * 0.60)

    for text in (page, md):
        assert 'VDOT a week' in text or 'per week' in text


def test_without_a_goal_no_goal_section_is_invented(tmp_path):
    page, md, _, _ = _write(tmp_path)

    assert 'Can you hit' not in page
    assert 'Can You Hit' not in md


# --- refusals ---------------------------------------------------------------


def test_a_missing_plan_renders_a_named_empty_state(tmp_path):
    bundle = {
        'race': None,
        'generated_at': '2026-09-06 08:00',
        'caveats': [],
        'refusal': 'No maximum heart rate, so no fitness estimate.',
    }
    page = race_html.write_race_report_html(bundle, tmp_path).read_text()
    md = reports.write_race_report(bundle, tmp_path, DEFAULTS).read_text()

    assert 'No maximum heart rate' in page
    assert 'No maximum heart rate' in md
    assert page.startswith('<!doctype html>')


def test_the_caveats_name_the_flat_course_assumption(tmp_path):
    page, md, _, _ = _write(tmp_path)

    for text in (page, md):
        assert 'flat course' in text


def test_companion_csvs_are_written(tmp_path):
    _write(tmp_path)

    assert (tmp_path / 'race_projection.csv').exists()
    assert (tmp_path / 'race_block.csv').exists()


# --- glossary ---------------------------------------------------------------

NEW_TERMS = [
    'race_prediction',
    'projection_band',
    'goal_probability',
    'riegel_exponent',
    'vdot_trajectory',
    'training_phase',
    'taper',
    'detraining',
    'mean_maximal_pace',
]


@pytest.mark.parametrize('key', NEW_TERMS)
def test_every_new_term_is_complete(key):
    term = glossary.term(key)

    assert term is not None, key
    assert term.source
    assert term.improve
    assert term.direction in ('higher', 'lower', 'target', 'neither')
    assert term.short and len(term.short) < 160


@pytest.mark.parametrize('key', NEW_TERMS)
def test_every_new_term_reaches_both_reports(tmp_path, key):
    page, md, _, _ = _write(tmp_path)
    term = glossary.term(key)

    assert term.definition in page
    assert term.definition in md
    assert term.improve in md


def test_a_predicted_race_time_is_not_given_an_invented_percentile():
    from running_analysis import norms

    assert 'race_prediction' in norms.unbenchmarked_metrics()


# --- why this is not the calculator time ------------------------------------


def test_both_reports_explain_why_this_is_not_the_calculator_time(tmp_path):
    html, md, _, _ = _write(tmp_path, curve=_curve(-9.0))

    assert 'Why this is not the calculator time' in html
    assert 'Why This Is Not The Calculator Time' in md
    for text in (html, md):
        assert 'endurance index' in text.lower()
        assert 'durability' in text.lower()
        assert 'readiness' in text.lower()


def test_the_card_sits_above_the_block_because_it_changes_the_decision(tmp_path):
    html, md, _, _ = _write(tmp_path, curve=_curve(-9.0))

    assert html.index('Why this is not the calculator time') < html.index('The block')
    assert md.index('Why This Is Not The Calculator Time') < md.index('## The Block')


def test_the_report_says_what_the_table_assumes_and_what_you_are(tmp_path):
    _, md, _, _ = _write(tmp_path, curve=_curve(-9.0))

    assert 'the tables assume' in md
    assert 'per e-fold of duration' in md


def test_the_adjustment_is_never_printed_without_its_components(tmp_path):
    _, md, _, _ = _write(tmp_path, curve=_curve(-9.0))

    assert 'Durability adjustment' in md
    assert 'Readiness adjustment' in md
    assert 'Total adjustment' in md


def test_the_report_names_the_coefficients_as_its_own_model_not_a_fitted_one(tmp_path):
    html, md, _, _ = _write(tmp_path, curve=_curve(-9.0))

    for text in (html, md):
        assert "report's own model" in text or 'report&#x27;s own model' in text


def test_every_model_says_how_far_it_had_to_extrapolate(tmp_path):
    html, md, _, _ = _write(tmp_path, curve=_curve(-9.0))

    for text in (html, md):
        assert 'Extrapolates from' in text
        assert 'out, log scale' in text


def test_the_new_terms_are_all_in_the_glossary(tmp_path):
    _, md, _, _ = _write(tmp_path, curve=_curve(-9.0))

    for key in ('endurance_index', 'durability', 'race_readiness'):
        assert glossary.term(key) is not None
        assert glossary.term(key).name in md
