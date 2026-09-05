import pytest

from running_analysis import glossary, norms


def test_every_term_is_complete_and_readable():
    assert glossary.TERMS
    for key, term in glossary.TERMS.items():
        assert term.key == key
        assert term.name and term.short and term.definition
        assert term.source, f'{key} has no citation'
        # short is hover text; it has to fit in a tooltip
        assert len(term.short) <= 130, key
        assert term.short.endswith('.')
        assert term.definition.endswith('.')


def test_short_is_the_hover_gloss_and_unknown_keys_are_silent():
    assert glossary.short('acwr').startswith('This week')
    assert glossary.short('not-a-metric') == ''
    assert glossary.term('not-a-metric') is None


def test_entries_are_alphabetical_by_display_name():
    names = [t.name.lower() for t in glossary.entries()]
    assert names == sorted(names)
    assert len(names) == len(glossary.TERMS)


@pytest.mark.parametrize(
    'key',
    ['perf_index', 'gap', 'ef', 'decoupling', 'trimp', 'acwr', 'vdot', 'hr_max'],
)
def test_every_metric_the_report_prints_has_a_term(key):
    assert glossary.term(key) is not None


def test_metrics_without_a_population_distribution_are_all_defined():
    for key in norms.unbenchmarked_metrics():
        assert glossary.term(key) is not None


def test_terms_with_no_published_threshold_say_so_rather_than_inventing_one():
    # perf_index is an internal index; no literature threshold exists for it
    assert glossary.term('perf_index').reference is None
    # decoupling does have one
    assert '5%' in glossary.term('decoupling').reference


def test_every_term_says_which_way_is_better_and_what_moves_it():
    for key, term in glossary.TERMS.items():
        assert term.direction in ('higher', 'lower', 'target', 'neither'), key
        assert term.improve, f'{key} does not say how to move it'
        assert term.improve.endswith('.'), key


def test_a_metric_with_no_better_direction_says_so_instead_of_implying_one():
    # max heart rate is individual variation, not fitness
    assert glossary.term('hr_max').direction == 'neither'
    assert 'does not respond to training' in glossary.term('hr_max').improve
    assert glossary.improve_label('neither') == 'How to read it'
    # TRIMP is a dose, so more is not better
    assert glossary.term('trimp').direction == 'neither'
    assert 'more is not better' in glossary.term('trimp').improve


def test_metrics_with_a_target_range_are_not_labelled_as_more_is_better():
    for key in ('acwr', 'easy_share', 'pace_zones', 'pacing'):
        assert glossary.term(key).direction == 'target', key
    assert glossary.direction_phrase('target') == 'aim for the range, not the extreme'


def test_vdot_explains_how_to_raise_it_and_cites_the_guidance():
    term = glossary.term('vdot')
    assert term.direction == 'higher'
    assert glossary.improve_label(term.direction) == 'How to raise it'
    assert 'threshold' in term.improve and 'easy kilometres' in term.improve
    assert term.improve_source and 'Daniels' in term.improve_source


def test_direction_phrase_never_invents_a_direction():
    assert glossary.direction_phrase('higher') == 'higher is better'
    assert glossary.direction_phrase('lower') == 'lower is better'
    assert glossary.direction_phrase(None) == 'no better direction'
    assert glossary.direction_phrase('sideways') == 'no better direction'


def test_the_glossary_and_the_reference_distributions_agree_on_direction():
    import dataclasses

    from running_analysis.config import DEFAULTS

    cfg = dataclasses.replace(DEFAULTS, age=42, sex='M')
    for norm in (
        norms.vo2max_norm(cfg),
        norms.hr_max_norm(cfg),
        norms.resting_hr_norm(cfg),
    ):
        assert norm.better == glossary.term(norm.metric).direction, norm.metric
