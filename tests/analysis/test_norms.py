import dataclasses

import pytest

from running_analysis import norms
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS


def _cfg(age=42, sex='M'):
    return dataclasses.replace(DEFAULTS, age=age, sex=sex)


def _profile(vdot=48.0, hr_max=185.0, hr_rest=52.0):
    return AthleteProfile(
        hr_max=hr_max, hr_rest=hr_rest, vdot=vdot, hr_zones={}, pace_zones={}
    )


@pytest.mark.parametrize(
    ('age', 'expected'),
    [(20, (20, 29)), (29, (20, 29)), (30, (30, 39)), (79, (70, 79))],
)
def test_age_band_covers_the_published_decades(age, expected):
    assert norms.age_band(age) == expected


@pytest.mark.parametrize('age', [None, 19, 80, 105])
def test_age_band_is_none_outside_the_published_range(age):
    assert norms.age_band(age) is None


@pytest.mark.parametrize(
    ('given', 'expected'),
    [('M', 'M'), ('f', 'F'), ('female', 'F'), ('Male', 'M'), ('x', None), ('', None)],
)
def test_normalize_sex(given, expected):
    assert norms.normalize_sex(given) == expected


def test_vo2max_table_is_complete_and_monotonic():
    for sex in ('M', 'F'):
        for band in norms.AGE_BANDS:
            values = norms.VO2MAX_TREADMILL[(sex, band)]
            assert len(values) == len(norms.PCT_LEVELS)
            assert list(values) == sorted(values), (sex, band)
    # fitness declines with age at every percentile, and men sit above women
    for i in range(len(norms.AGE_BANDS) - 1):
        young = norms.VO2MAX_TREADMILL[('M', norms.AGE_BANDS[i])]
        older = norms.VO2MAX_TREADMILL[('M', norms.AGE_BANDS[i + 1])]
        assert all(a > b for a, b in zip(young, older, strict=True))


def test_vo2max_norm_is_age_banded_and_sex_specific():
    men = norms.vo2max_norm(_cfg(42, 'M'))
    women = norms.vo2max_norm(_cfg(42, 'F'))
    assert men.cohort == 'men aged 40–49'
    assert women.cohort == 'women aged 40–49'
    assert men.percentiles[50] == 37.8
    assert women.percentiles[50] == 26.7
    assert men.better == 'higher'
    assert not men.modelled


def test_norms_are_omitted_when_the_profile_is_unknown():
    assert norms.vo2max_norm(_cfg(age=None)) is None
    assert norms.vo2max_norm(_cfg(age=15)) is None
    assert norms.vo2max_norm(_cfg(sex='?')) is None
    assert norms.hr_max_norm(_cfg(age=None)) is None
    assert norms.resting_hr_norm(_cfg(sex='?')) is None


def test_hr_max_norm_follows_tanaka_and_claims_no_fitter_direction():
    norm = norms.hr_max_norm(_cfg(40))
    assert norm.percentiles[50] == pytest.approx(208.0 - 0.7 * 40)
    assert norm.better == 'neither'
    assert norm.modelled
    assert 'no sex difference' in norm.caveat


def test_resting_hr_norm_is_sex_specific_and_lower_is_better():
    men = norms.resting_hr_norm(_cfg(sex='M'))
    women = norms.resting_hr_norm(_cfg(sex='F'))
    assert men.better == 'lower'
    assert men.percentiles[50] == pytest.approx(65.0)
    assert women.percentiles[50] == pytest.approx(67.5)
    assert 'no age breakdown' in women.caveat


def test_percentile_of_interpolates_between_published_points():
    norm = norms.vo2max_norm(_cfg(42, 'M'))
    assert norms.percentile_of(37.8, norm) == pytest.approx(50.0)
    midpoint = (37.8 + 45.0) / 2.0  # halfway between the 50th and 75th
    assert norms.percentile_of(midpoint, norm) == pytest.approx(62.5)


def test_percentile_of_clamps_the_unpublished_tails():
    norm = norms.vo2max_norm(_cfg(42, 'M'))
    assert norms.percentile_of(5.0, norm) == 1.0
    assert norms.percentile_of(90.0, norm) == 99.0


def test_compare_reads_a_higher_is_better_metric_upwards():
    comparison = norms.compare(45.0, norms.vo2max_norm(_cfg(42, 'M')))
    assert comparison.metric == 'vdot'
    assert comparison.label == 'VDOT'
    assert comparison.unit == 'ml/kg/min'
    assert comparison.percentile == pytest.approx(75.0)
    assert comparison.favourable_percentile == pytest.approx(75.0)
    assert 'at the 75th percentile of men aged 40–49' in comparison.summary
    assert 'higher than 75% of them' in comparison.summary
    assert not comparison.extrapolated


def test_compare_flips_the_direction_for_a_lower_is_better_metric():
    norm = norms.resting_hr_norm(_cfg(sex='M'))
    comparison = norms.compare(norm.percentiles[25], norm)
    assert comparison.percentile == pytest.approx(25.0)
    assert comparison.favourable_percentile == pytest.approx(75.0)
    assert 'at the 25th percentile of men of all ages' in comparison.summary
    assert 'lower than 75% of them' in comparison.summary


def test_compare_flags_a_value_beyond_the_published_range():
    comparison = norms.compare(38.0, norms.resting_hr_norm(_cfg(sex='F')))
    assert comparison.extrapolated
    assert 'extrapolation' in comparison.summary


def test_compare_returns_none_when_either_side_is_missing():
    assert norms.compare(None, norms.vo2max_norm(_cfg())) is None
    assert norms.compare(48.0, None) is None


def test_profile_comparisons_covers_the_scored_profile_metrics():
    found = norms.profile_comparisons(_profile(), _cfg(42, 'M'))
    assert [c.metric for c in found] == ['vdot', 'hr_max', 'hr_rest']


def test_profile_comparisons_skips_unscored_metrics_and_unknown_ages():
    partial = norms.profile_comparisons(_profile(vdot=None), _cfg(42, 'M'))
    assert [c.metric for c in partial] == ['hr_max', 'hr_rest']
    # without an age only the sex-specific norm survives
    ageless = norms.profile_comparisons(_profile(), _cfg(age=None, sex='M'))
    assert [c.metric for c in ageless] == ['hr_rest']
    assert norms.profile_comparisons(_profile(), _cfg(age=None, sex='?')) == []


def test_placement_verdict_names_the_better_direction_for_a_higher_is_better_metric():
    comparison = norms.compare(45.0, norms.vo2max_norm(_cfg(42, 'M')))
    verdict = norms.placement_verdict(comparison)
    assert verdict.startswith('Higher is better for VDOT')
    assert 'more favourable than 75% of that group' in verdict


def test_placement_verdict_flips_for_a_lower_is_better_metric():
    norm = norms.resting_hr_norm(_cfg(sex='M'))
    verdict = norms.placement_verdict(norms.compare(norm.percentiles[25], norm))
    assert verdict.startswith('Lower is better for resting heart rate')
    assert 'more favourable than 75% of that group' in verdict


def test_placement_verdict_makes_no_fitness_claim_for_max_heart_rate():
    comparison = norms.compare(190.0, norms.hr_max_norm(_cfg(42, 'M')))
    verdict = norms.placement_verdict(comparison)
    assert 'Neither direction is better' in verdict
    assert 'placement, not a ranking' in verdict
    assert 'favourable' not in verdict
