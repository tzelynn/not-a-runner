import dataclasses

import numpy as np
import pandas as pd

from running_analysis import insights
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS
from running_analysis.trends import CriticalSpeedFit


def _profile(pace_zones=None):
    return AthleteProfile(
        hr_max=200.0,
        hr_rest=50.0,
        vdot=45.0,
        hr_zones={'Z1': (125.0, 140.0), 'Z2': (140.0, 155.0), 'Z3': (155.0, 170.0)},
        pace_zones=pace_zones if pace_zones is not None else {'E': (300.0, 340.0)},
    )


def _detail(n=30, perf=None, ef=None, easy=1000.0, moderate=100.0, hard=100.0):
    start = pd.date_range('2026-01-01 07:00', periods=n, freq='2D')
    return pd.DataFrame(
        {
            'activity_id': [str(i) for i in range(n)],
            'start_time_local': start,
            'distance_m': np.full(n, 10000.0),
            'duration_s': np.full(n, 3600.0),
            'avg_pace_s_per_km': np.full(n, 360.0),
            'gap_pace_s_per_km': np.full(n, 360.0),
            'avg_hr': np.full(n, 150.0),
            'temperature_c': np.full(n, 29.0),
            'perf_index': perf if perf is not None else np.full(n, 3.5),
            'trimp': np.full(n, 100.0),
            'ef': ef if ef is not None else np.full(n, 0.9),
            'decoupling_pct': np.full(n, 3.0),
            'hr_drift_pct': np.full(n, 5.0),
            'pacing': ['even'] * n,
            'easy_s': np.full(n, easy),
            'moderate_s': np.full(n, moderate),
            'hard_s': np.full(n, hard),
            'z1_s': np.full(n, easy / 2),
            'z2_s': np.full(n, easy / 2),
            'z3_s': np.full(n, moderate),
            'z4_s': np.full(n, hard),
            'z5_s': np.zeros(n),
        }
    )


def _training_load(acwr=1.0, form=100.0):
    dates = pd.date_range('2026-01-01', periods=30, freq='D')
    return {
        'acwr': pd.DataFrame(
            {'date': dates, 'acute': 50.0, 'chronic': 50.0 / acwr, 'acwr': acwr}
        ),
        'fitness_fatigue': pd.DataFrame(
            {'date': dates, 'fitness': 500.0, 'fatigue': 200.0, 'performance': form}
        ),
    }


def test_weekly_summary_groups_into_weeks():
    weekly = insights.weekly_summary(_detail(n=14))
    assert list(weekly.columns) == [
        'week_start',
        'runs',
        'distance_km',
        'duration_s',
        'trimp',
        'easy_share',
    ]
    assert weekly['runs'].sum() == 14
    assert weekly['distance_km'].sum() == 140.0
    assert 0.0 < weekly['easy_share'].iloc[0] <= 1.0
    assert list(weekly['week_start']) == sorted(weekly['week_start'])


def test_weekly_summary_empty_frame():
    assert insights.weekly_summary(pd.DataFrame()).empty


def test_intensity_shares_sum_to_one():
    shares = insights.intensity_shares(_detail(easy=800.0, moderate=100.0, hard=100.0))
    assert abs(sum(shares.values()) - 1.0) < 1e-9
    assert abs(shares['easy'] - 0.8) < 1e-9


def test_intensity_shares_empty_without_zone_time():
    detail = _detail()
    for column in ('easy_s', 'moderate_s', 'hard_s'):
        detail[column] = None
    assert insights.intensity_shares(detail) == {}


def test_zone_totals_drops_zero_zones():
    totals = insights.zone_totals(_detail(n=2))
    assert set(totals) == {'Z1', 'Z2', 'Z3', 'Z4'}  # Z5 is all zero


def test_perf_trend_insight_flags_a_decline():
    perf = np.concatenate([np.full(10, 4.0), np.full(10, 3.5)])
    found = insights.derive_insights(_detail(n=20, perf=perf), {}, _profile())
    trend = next(i for i in found if i.key == 'perf_trend')
    assert trend.tier == 'warning'
    assert '-12.5%' in trend.detail
    assert trend.action


def test_perf_trend_insight_flags_an_improvement():
    perf = np.concatenate([np.full(10, 3.5), np.full(10, 4.0)])
    found = insights.derive_insights(_detail(n=20, perf=perf), {}, _profile())
    assert next(i for i in found if i.key == 'perf_trend').tier == 'good'


def test_perf_trend_insight_absent_without_two_blocks():
    found = insights.derive_insights(_detail(n=8), {}, _profile())
    assert not [i for i in found if i.key == 'perf_trend']


def test_acwr_insight_bands():
    high = insights._acwr_insight(_training_load(acwr=1.6), DEFAULTS)
    assert high.tier == 'warning' and high.confidence == 'exploratory'
    low = insights._acwr_insight(_training_load(acwr=0.5), DEFAULTS)
    assert low.tier == 'neutral'
    ok = insights._acwr_insight(_training_load(acwr=1.0), DEFAULTS)
    assert ok.tier == 'good' and ok.action is None


def test_form_insight_carries_descriptive_confidence():
    found = insights._form_insight(_training_load(form=-500.0), DEFAULTS)
    assert found.confidence == 'descriptive'


def test_intensity_insight_flags_the_grey_zone():
    found = insights._intensity_insight(
        _detail(easy=300.0, moderate=500.0, hard=200.0), DEFAULTS
    )
    assert found.tier == 'warning'
    assert 'moderate' in found.title.lower()


def test_intensity_insight_praises_an_eighty_twenty_split():
    found = insights._intensity_insight(
        _detail(easy=800.0, moderate=100.0, hard=100.0), DEFAULTS
    )
    assert found.tier == 'good'


def test_easy_pace_insight_flags_easy_runs_by_heart_rate():
    detail = _detail(easy=1000.0, moderate=0.0, hard=0.0)
    detail['settled_hr'] = 165.0  # the ceiling is 155
    found = insights._easy_pace_insight(detail, _profile(), DEFAULTS)
    assert found.tier == 'warning'
    assert 'under 155 bpm' in found.action and '5:00/km' in found.action
    assert found.summary and 'easy' in found.summary
    detail['settled_hr'] = 157.0  # within day-to-day variation
    assert insights._easy_pace_insight(detail, _profile(), DEFAULTS).tier == 'good'


def test_easy_pace_insight_leaves_hard_sessions_out():
    detail = _detail(easy=500.0, moderate=0.0, hard=500.0)
    detail['settled_hr'] = 180.0
    assert insights._easy_pace_insight(detail, _profile(), DEFAULTS) is None


def test_easy_pace_insight_absent_without_pace_zones():
    detail = _detail()
    assert (
        insights._easy_pace_insight(detail, _profile(pace_zones={}), DEFAULTS) is None
    )


def test_durability_insight_uses_the_decoupling_threshold():
    detail = _detail()
    detail['decoupling_pct'] = 9.0
    found = insights._durability_insight(detail, DEFAULTS)
    assert found.tier == 'warning'
    detail['decoupling_pct'] = 2.0
    assert insights._durability_insight(detail, DEFAULTS).tier == 'good'


def test_durability_insight_ignores_short_runs():
    detail = _detail()
    detail['duration_s'] = 1200.0
    assert insights._durability_insight(detail, DEFAULTS) is None


def test_pacing_insight_flags_frequent_fading():
    detail = _detail(n=10)
    detail['pacing'] = ['positive'] * 6 + ['even'] * 4
    found = insights._pacing_insight(detail, DEFAULTS)
    assert found.tier == 'warning'


def test_heat_insight_reports_the_penalty_and_is_neutral_when_cool():
    hot = insights._heat_insight(_detail(), DEFAULTS)
    assert 'pace penalty' in hot.detail
    cool = _detail()
    cool['temperature_c'] = 8.0
    assert insights._heat_insight(cool, DEFAULTS).tier == 'good'


def test_resting_hr_insight_flags_an_elevated_week():
    dates = pd.date_range('2026-01-01', periods=30, freq='D')
    rhr = [50.0] * 23 + [56.0] * 7
    wellness = pd.DataFrame({'date': dates, 'resting_hr': rhr})
    found = insights._resting_hr_insight(wellness, _detail(), DEFAULTS)
    assert found.tier == 'warning'
    settled = pd.DataFrame({'date': dates, 'resting_hr': [50.0] * 30})
    assert insights._resting_hr_insight(settled, _detail(), DEFAULTS).tier == 'good'


def test_runner_type_insight_refuses_a_negative_d_prime():
    fit = CriticalSpeedFit(cs=2.88, d_prime=-94.0, confidence='moderate', n_efforts=13)
    found = insights._runner_type_insight(fit, DEFAULTS)
    assert found.confidence == 'insufficient'
    assert 'not supported' in found.title


def test_runner_type_insight_classifies_a_valid_fit():
    fit = CriticalSpeedFit(cs=4.0, d_prime=400.0, confidence='moderate', n_efforts=3)
    found = insights._runner_type_insight(fit, DEFAULTS)
    assert found.title == 'Speed-leaning profile'
    assert found.confidence == 'moderate'


def test_derive_insights_sorts_warnings_before_good_news():
    perf = np.concatenate([np.full(10, 4.0), np.full(10, 3.5)])
    found = insights.derive_insights(
        _detail(n=20, perf=perf, easy=800.0, moderate=100.0, hard=100.0),
        _training_load(),
        _profile(),
    )
    tiers = [i.tier for i in found]
    order = {'critical': 0, 'warning': 1, 'neutral': 2, 'good': 3}
    assert tiers == sorted(tiers, key=lambda t: order[t])


def test_derive_insights_empty_detail():
    assert insights.derive_insights(pd.DataFrame(), {}, _profile()) == []


def test_derive_insights_survives_a_broken_builder():
    detail = _detail()
    detail['decoupling_pct'] = 'not a number'
    found = insights.derive_insights(detail, {}, _profile())
    assert found  # other findings still land
    assert not [i for i in found if i.key == 'durability']


def test_insight_is_frozen():
    found = insights.Insight('k', 't', 'd', None, 'good')
    assert dataclasses.is_dataclass(found)
    try:
        found.tier = 'warning'
    except dataclasses.FrozenInstanceError:
        pass
    else:  # pragma: no cover
        raise AssertionError('Insight must be immutable')


def test_headline_stats_reports_span_and_deltas():
    perf = np.concatenate([np.full(10, 3.5), np.full(10, 4.0)])
    stats = insights.headline_stats(
        _detail(n=20, perf=perf), _training_load(acwr=1.1), _profile()
    )
    assert stats['runs'] == 20
    assert stats['total_km'] == 200.0
    assert abs(stats['perf_index'] - 4.0) < 1e-9
    assert stats['perf_index_delta_pct'] > 0
    assert abs(stats['acwr'] - 1.1) < 1e-9
    assert stats['vdot'] == 45.0
    assert stats['first_run'] < stats['last_run']
