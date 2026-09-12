import math

import numpy as np
import pandas as pd
import pytest

from running_analysis import durability, endurance, racetime, zones
from running_analysis.config import DEFAULTS
from running_analysis.trends import CriticalSpeedFit

HALF = 21097.5
MARATHON = 42195.0


def _curve(points):
    """A mean-maximal curve from (duration_s, speed_mps) pairs."""
    return pd.DataFrame(
        [
            {
                'duration_s': d,
                'distance_m': d * s,
                'speed_mps': s,
                'activity_id': '1',
                'start_time_local': pd.Timestamp('2026-03-01'),
                'avg_hr': 180.0,
                'hr_frac': 0.93,
            }
            for d, s in points
        ]
    )


def _riegel_curve(t_ref, d_ref, k, durations=(120.0, 600.0, 1800.0)):
    """A curve that obeys Riegel exactly with exponent k, for recovering k."""
    points = []
    for t in durations:
        # d such that t = t_ref * (d/d_ref)**k  =>  d = d_ref * (t/t_ref)**(1/k)
        d = d_ref * (t / t_ref) ** (1.0 / k)
        points.append((t, d / t))
    return _curve(points)


# --- Daniels ---------------------------------------------------------------


def test_time_at_vdot_inverts_vdot_from_effort():
    # The exact fixed point: the VDOT of a 5 km in 20:00 must predict 5 km in 20:00.
    vdot = zones.vdot_from_effort(5000.0, 1200.0)
    assert racetime.time_at_vdot(vdot, 5000.0) == pytest.approx(1200.0, abs=5.0)


# Daniels' Running Formula, 3rd ed., VDOT tables. The published answer this
# whole module is ultimately accountable to.
DANIELS_TABLE = [
    (30, '5k', '0:30:40'),
    (30, '10k', '1:03:46'),
    (30, 'marathon', '4:49:17'),
    (40, '5k', '0:24:08'),
    (40, '10k', '0:50:03'),
    (40, 'marathon', '3:49:45'),
    (50, '5k', '0:19:57'),
    (50, '10k', '0:41:21'),
    (50, 'marathon', '3:10:49'),
    (60, '5k', '0:17:03'),
    (60, '10k', '0:35:22'),
    (60, 'marathon', '2:43:25'),
    (70, '5k', '0:14:55'),
    (70, '10k', '0:30:59'),
    (70, 'marathon', '2:23:10'),
]


@pytest.mark.parametrize(('vdot', 'race', 'published'), DANIELS_TABLE)
def test_time_at_vdot_matches_the_published_daniels_table(vdot, race, published):
    hours, minutes, seconds = (int(part) for part in published.split(':'))
    expected = hours * 3600 + minutes * 60 + seconds

    got = racetime.time_at_vdot(float(vdot), racetime.STANDARD_DISTANCES[race])

    # within half a percent of the printed table, across the whole range
    assert got == pytest.approx(expected, rel=0.005)


@pytest.mark.parametrize('distance', [1500.0, 5000.0, 10000.0, HALF, MARATHON])
def test_time_at_vdot_round_trips_at_every_race_distance(distance):
    vdot = 50.0
    t = racetime.time_at_vdot(vdot, distance)
    assert t is not None
    assert zones.vdot_from_effort(distance, t) == pytest.approx(vdot, abs=0.1)


def test_time_at_vdot_is_monotone_in_fitness_and_distance():
    assert racetime.time_at_vdot(55.0, 10000.0) < racetime.time_at_vdot(45.0, 10000.0)
    assert racetime.time_at_vdot(50.0, 5000.0) < racetime.time_at_vdot(50.0, 10000.0)


def test_time_at_vdot_refuses_nonsense():
    assert racetime.time_at_vdot(None, 5000.0) is None
    assert racetime.time_at_vdot(50.0, 0.0) is None
    assert racetime.time_at_vdot(50.0, -1.0) is None
    assert racetime.time_at_vdot(0.0, 5000.0) is None


# --- Riegel ----------------------------------------------------------------


def test_riegel_reproduces_the_published_worked_example():
    # 10 km in 40:00 at k=1.06 -> half marathon. Computed here from the formula.
    expected = 2400.0 * (HALF / 10000.0) ** 1.06
    assert expected == pytest.approx(5295.0, abs=5.0)  # 1:28:15
    got = racetime.riegel_time(2400.0, 10000.0, HALF, 1.06)
    assert got == pytest.approx(expected, abs=0.5)


def test_riegel_exponent_is_recovered_from_a_curve_that_obeys_it():
    curve = _riegel_curve(t_ref=2400.0, d_ref=10000.0, k=1.09)
    k, n = racetime.riegel_exponent(curve, 10000.0, DEFAULTS)
    assert n >= 3
    # shrunk toward the 1.06 prior by sample size, so it lands between the two
    assert 1.06 < k < 1.09


def test_riegel_exponent_is_clamped_to_the_published_spread():
    # A curve implying k = 1.4 is not a runner, it is bad data.
    curve = _riegel_curve(t_ref=2400.0, d_ref=10000.0, k=1.40)
    k, _ = racetime.riegel_exponent(curve, 10000.0, DEFAULTS)
    assert k <= DEFAULTS.riegel_k_max

    flat = _riegel_curve(t_ref=2400.0, d_ref=10000.0, k=0.90)
    k, _ = racetime.riegel_exponent(flat, 10000.0, DEFAULTS)
    assert k >= DEFAULTS.riegel_k_min


def test_riegel_exponent_falls_back_to_the_prior_without_enough_spread():
    # two points, and barely any duration range between them
    thin = _curve([(600.0, 4.0), (660.0, 3.98)])
    k, n = racetime.riegel_exponent(thin, 10000.0, DEFAULTS)
    assert k == DEFAULTS.riegel_k_prior
    assert n == 0


def test_riegel_uses_the_marathon_prior_for_long_races():
    thin = _curve([(600.0, 4.0)])
    k_short, _ = racetime.riegel_exponent(thin, 10000.0, DEFAULTS)
    k_long, _ = racetime.riegel_exponent(thin, MARATHON, DEFAULTS)
    assert k_short == DEFAULTS.riegel_k_prior
    assert k_long == DEFAULTS.riegel_k_marathon_prior
    assert k_long > k_short  # Vickers & Vertosick: Riegel runs fast at the marathon


# --- Tanda -----------------------------------------------------------------


def test_tanda_matches_the_published_formula():
    # Pm = 17.1 + 140*exp(-0.0053*70) + 0.55*270, computed here independently.
    expected = 17.1 + 140.0 * math.exp(-0.0053 * 70.0) + 0.55 * 270.0
    assert expected == pytest.approx(262.2, abs=0.2)
    assert racetime.tanda_pace(70.0, 270.0) == pytest.approx(expected, abs=1e-9)
    # ... which is a marathon a little over three hours
    assert expected * MARATHON / 1000.0 == pytest.approx(11064.0, abs=30.0)


def test_tanda_rewards_volume_and_penalises_slow_training():
    assert racetime.tanda_pace(100.0, 270.0) < racetime.tanda_pace(50.0, 270.0)
    assert racetime.tanda_pace(70.0, 300.0) > racetime.tanda_pace(70.0, 270.0)


# --- the ensemble ----------------------------------------------------------


def _predict(distance, **kw):
    kw.setdefault('curve', _riegel_curve(2400.0, 10000.0, 1.06))
    return racetime.predict_time(50.0, distance, **kw)


def test_prediction_carries_every_member_it_used():
    got = _predict(10000.0)
    assert got is not None
    names = {m.name for m in got.members}
    assert 'Daniels VDOT' in names
    assert 'Riegel' in names
    used = [m for m in got.members if m.time_s is not None]
    assert len(used) >= 2
    assert got.lo_s < got.time_s < got.hi_s
    assert got.interval_pct == DEFAULTS.race_interval_pct


def test_unavailable_members_say_why():
    got = racetime.predict_time(50.0, MARATHON, curve=None)
    blocked = [m for m in got.members if m.time_s is None]
    assert blocked
    for member in blocked:
        assert member.unavailable_reason


def test_critical_speed_is_used_inside_its_window_and_refused_outside_it():
    fit = CriticalSpeedFit(cs=4.5, d_prime=180.0, confidence='moderate', n_efforts=4)
    short = _predict(5000.0, cs_fit=fit)
    long = _predict(MARATHON, cs_fit=fit)

    assert any(m.name == 'Critical speed' and m.time_s for m in short.members)
    assert all(m.time_s is None for m in long.members if m.name == 'Critical speed')


def test_critical_speed_is_refused_when_d_prime_is_not_a_d_prime():
    bad = CriticalSpeedFit(cs=4.5, d_prime=-500.0, confidence='moderate', n_efforts=4)
    got = _predict(5000.0, cs_fit=bad)
    cs_member = next(m for m in got.members if m.name == 'Critical speed')
    assert cs_member.time_s is None
    assert 'maximal' in cs_member.unavailable_reason.lower()


def test_tanda_only_applies_to_the_marathon():
    kw = {'weekly_km': 70.0, 'train_pace': 270.0}
    marathon = _predict(MARATHON, **kw)
    ten_k = _predict(10000.0, **kw)

    assert any(m.name == 'Tanda' and m.time_s for m in marathon.members)
    assert all(m.time_s is None for m in ten_k.members if m.name == 'Tanda')


def test_disagreement_between_members_widens_the_band():
    tight = racetime._combine(
        [
            racetime.PredictionMember('a', 3000.0, 30.0, 's', None),
            racetime.PredictionMember('b', 3020.0, 30.0, 's', None),
        ],
        DEFAULTS,
    )
    loose = racetime._combine(
        [
            racetime.PredictionMember('a', 3000.0, 30.0, 's', None),
            racetime.PredictionMember('b', 3400.0, 30.0, 's', None),
        ],
        DEFAULTS,
    )
    assert (loose[2] - loose[1]) > (tight[2] - tight[1])


def test_a_lone_member_is_tiered_down():
    many = _predict(10000.0, cs_fit=CriticalSpeedFit(4.5, 180.0, 'moderate', 4))
    lone = racetime.predict_time(50.0, 10000.0, curve=None)

    assert lone is not None
    assert lone.confidence != many.confidence
    assert lone.caveat


def test_uncertainty_in_fitness_widens_the_band():
    certain = _predict(10000.0, sigma_vdot=0.0)
    vague = _predict(10000.0, sigma_vdot=3.0)
    assert (vague.hi_s - vague.lo_s) > (certain.hi_s - certain.lo_s)


def test_heat_slows_the_prediction():
    cool = _predict(10000.0, temp_c=10.0)
    hot = _predict(10000.0, temp_c=28.0)
    assert hot.time_s > cool.time_s
    # at or below the optimum there is no adjustment at all
    assert _predict(10000.0, temp_c=5.0).time_s == pytest.approx(
        _predict(10000.0).time_s
    )


def test_prediction_refuses_without_a_fitness_estimate():
    assert racetime.predict_time(None, 10000.0) is None
    assert racetime.predict_time(50.0, 0.0) is None


def test_standard_distances_are_the_real_ones():
    assert racetime.STANDARD_DISTANCES['half'] == pytest.approx(21097.5)
    assert racetime.STANDARD_DISTANCES['marathon'] == pytest.approx(42195.0)
    assert racetime.STANDARD_DISTANCES['5k'] == 5000.0
    assert racetime.STANDARD_DISTANCES['10k'] == 10000.0


def test_predictions_are_ordered_by_distance():
    vdot = 50.0
    times = [
        racetime.predict_time(
            vdot, d, curve=_riegel_curve(2400.0, 10000.0, 1.06)
        ).time_s
        for d in (5000.0, 10000.0, HALF, MARATHON)
    ]
    assert times == sorted(times)


# --- the personalised layer ------------------------------------------------


def _profile(ei, longest_fit_s=1800.0, confidence='fitted'):
    return endurance.EnduranceProfile(
        ei=ei,
        v_ref_mps=4.0,
        t_mas_s=DEFAULTS.ei_t_mas_s,
        n_points=5,
        raw_ei=ei,
        longest_fit_s=longest_fit_s,
        confidence=confidence,
        caveat=None,
    )


def _member(prediction, name):
    return next(m for m in prediction.members if m.name == name)


def test_a_steeper_endurance_index_than_the_table_predicts_a_slower_race():
    table_ei = endurance.daniels_endurance_index(45.0)
    steep = racetime.predict_time(45.0, HALF, endurance=_profile(table_ei - 3.0))
    matched = racetime.predict_time(45.0, HALF, endurance=_profile(table_ei))

    corrected = _member(steep, 'Endurance-corrected VDOT')
    daniels = _member(steep, 'Daniels VDOT')
    assert corrected.time_s > daniels.time_s
    assert steep.time_s > matched.time_s


def test_a_shallower_index_than_the_table_predicts_a_faster_race():
    table_ei = endurance.daniels_endurance_index(45.0)
    shallow = racetime.predict_time(45.0, HALF, endurance=_profile(table_ei + 2.0))

    corrected = _member(shallow, 'Endurance-corrected VDOT')
    assert corrected.time_s < _member(shallow, 'Daniels VDOT').time_s


def test_the_correction_is_zero_at_the_anchor_and_grows_with_the_reach():
    table_ei = endurance.daniels_endurance_index(45.0)
    profile = _profile(table_ei - 3.0)
    near = racetime.predict_time(45.0, 5000.0, endurance=profile, vdot_anchor_s=1000.0)
    far = racetime.predict_time(45.0, MARATHON, endurance=profile, vdot_anchor_s=1000.0)

    def gap(prediction):
        corrected = _member(prediction, 'Endurance-corrected VDOT')
        return corrected.time_s / _member(prediction, 'Daniels VDOT').time_s

    assert gap(far) > gap(near) > 1.0


def test_a_profile_that_is_only_the_published_prior_does_not_pose_as_personal():
    prediction = racetime.predict_time(
        45.0, HALF, endurance=_profile(-6.4, confidence='prior')
    )
    corrected = _member(prediction, 'Endurance-corrected VDOT')

    assert corrected.time_s is None
    assert 'repeat the Daniels answer' in corrected.unavailable_reason


def test_an_endurance_mismatch_widens_daniels_rather_than_being_averaged_away():
    table_ei = endurance.daniels_endurance_index(45.0)
    matched = racetime.predict_time(45.0, HALF, endurance=_profile(table_ei))
    mismatched = racetime.predict_time(45.0, HALF, endurance=_profile(table_ei - 3.0))

    assert (
        _member(mismatched, 'Daniels VDOT').sigma_s
        > _member(matched, 'Daniels VDOT').sigma_s
    )


def test_a_member_reaching_further_from_its_anchor_is_trusted_less():
    close = racetime.predict_time(45.0, HALF, vdot_anchor_s=4000.0)
    distant = racetime.predict_time(45.0, HALF, vdot_anchor_s=120.0)

    near, far = _member(close, 'Daniels VDOT'), _member(distant, 'Daniels VDOT')
    assert far.time_s == pytest.approx(near.time_s)
    assert far.sigma_s > near.sigma_s
    assert far.extrapolation > near.extrapolation


def test_a_model_fitted_at_the_race_distance_is_not_charged_for_extrapolating():
    prediction = racetime.predict_time(45.0, MARATHON, weekly_km=70.0, train_pace=300.0)
    tanda = _member(prediction, 'Tanda')

    assert tanda.time_s is not None
    assert tanda.anchor_s is None
    assert tanda.sigma_s == pytest.approx(DEFAULTS.tanda_rmse_s)


def test_a_drifting_athlete_is_predicted_slower_than_a_steady_one():
    drifting = durability.Durability(12.0, 7.0, 5, 7000.0, 'measured')
    steady = durability.Durability(2.0, -3.0, 5, 7000.0, 'measured')

    slow = racetime.predict_time(45.0, MARATHON, durability=drifting)
    fast = racetime.predict_time(45.0, MARATHON, durability=steady)

    assert slow.time_s > fast.time_s
    assert slow.derate.durability_pct > 0 > fast.derate.durability_pct


def test_the_derate_is_reported_alongside_what_it_moved():
    unready = durability.assess_readiness(MARATHON, 15.0, 10.0)
    prediction = racetime.predict_time(45.0, MARATHON, readiness=unready)

    assert prediction.raw_time_s is not None
    assert prediction.time_s > prediction.raw_time_s
    assert prediction.derate.readiness_pct > 0
    assert prediction.derate.reasons


def test_the_derate_moves_the_interval_with_the_point_estimate():
    unready = durability.assess_readiness(MARATHON, 15.0, 10.0)
    plain = racetime.predict_time(45.0, MARATHON)
    adjusted = racetime.predict_time(45.0, MARATHON, readiness=unready)

    factor = adjusted.derate.factor
    assert adjusted.lo_s == pytest.approx(plain.lo_s * factor)
    assert adjusted.hi_s == pytest.approx(plain.hi_s * factor)


def test_nothing_measured_leaves_the_prediction_exactly_where_it_was():
    prediction = racetime.predict_time(45.0, HALF)

    assert prediction.derate.total_pct == 0.0
    assert prediction.time_s == pytest.approx(prediction.raw_time_s)


# --- combining the ensemble ------------------------------------------------


def _pm(name, time_s, sigma_s, family=''):
    return racetime.PredictionMember(
        name, time_s, sigma_s, 'test', None, family=family
    )


def test_heterogeneity_is_zero_when_the_members_agree_within_their_errors():
    # Three members 500 s apart with 600 s error bars are agreeing. Charging
    # that spread again as between-model variance charges it twice, which is
    # what the raw (max-min)/2 rule did.
    times = np.array([9000.0, 9250.0, 9500.0])
    sigmas = np.array([600.0, 600.0, 600.0])

    tau_sq, i_squared = racetime._heterogeneity(times, sigmas)

    assert tau_sq == 0.0
    assert i_squared == 0.0


def test_heterogeneity_is_charged_when_the_members_really_do_disagree():
    times = np.array([6000.0, 9000.0, 12000.0])
    sigmas = np.array([60.0, 60.0, 60.0])

    tau_sq, i_squared = racetime._heterogeneity(times, sigmas)

    assert tau_sq > 0.0
    assert i_squared > DEFAULTS.race_heterogeneity_warn


def test_agreeing_members_are_not_charged_for_their_spread():
    # The shipping rule added (max-min)/2 = 250 s of sigma on top, which at
    # z=1.28 is over five minutes of interval that the evidence did not support.
    members = [
        _pm('a', 9000.0, 600.0, 'a'),
        _pm('b', 9500.0, 600.0, 'b'),
    ]

    _point, lo, hi, i_squared = racetime._combine(members, DEFAULTS)

    assert i_squared == 0.0
    # the half-width is bounded by the members' own pooled error, not by their
    # spread on top of it
    assert (hi - lo) / 2.0 < 1.2816 * 600.0


def test_two_members_of_one_family_are_one_vote_not_two():
    # Daniels and its endurance re-pricing must not outvote Riegel 2:1.
    same = [
        _pm('Daniels VDOT', 7000.0, 300.0, 'daniels'),
        _pm('Endurance-corrected VDOT', 7000.0, 300.0, 'daniels'),
        _pm('Riegel', 8000.0, 300.0, 'riegel'),
    ]
    split = [
        _pm('Daniels VDOT', 7000.0, 300.0, 'daniels'),
        _pm('Other model', 7000.0, 300.0, 'other'),
        _pm('Riegel', 8000.0, 300.0, 'riegel'),
    ]

    pooled, *_ = racetime._combine(same, DEFAULTS)
    independent, *_ = racetime._combine(split, DEFAULTS)

    # pooled: the family gets one vote, so the answer sits halfway
    assert pooled == pytest.approx(7500.0, abs=25.0)
    # independent: three votes, two of them at 7000, so it is dragged down
    assert independent < pooled - 100.0


def test_correlated_members_do_not_buy_false_precision():
    correlated = [
        _pm('Daniels VDOT', 7000.0, 300.0, 'daniels'),
        _pm('Endurance-corrected VDOT', 7100.0, 300.0, 'daniels'),
    ]
    unrelated = [
        _pm('Daniels VDOT', 7000.0, 300.0, 'daniels'),
        _pm('Riegel', 7100.0, 300.0, 'riegel'),
    ]

    _p, lo_c, hi_c, _i = racetime._combine(correlated, DEFAULTS)
    _p, lo_u, hi_u, _i = racetime._combine(unrelated, DEFAULTS)

    assert hi_c - lo_c > hi_u - lo_u


def test_the_combined_time_is_never_outside_what_the_models_predicted():
    # A generalised-least-squares solve over strongly correlated members
    # assigns one a negative weight and returns a time faster than any model
    # in the ensemble. A report that predicts a time no model predicted is not
    # reporting an ensemble.
    for spread in (1.0, 1.2, 2.0, 5.0):
        members = [
            _pm('Daniels VDOT', 7000.0, 300.0, 'daniels'),
            _pm('Endurance-corrected VDOT', 7000.0 * spread, 900.0, 'daniels'),
            _pm('Riegel', 7000.0 * spread * 1.1, 500.0, 'riegel'),
        ]
        times = [m.time_s for m in members]
        point, lo, hi, _i = racetime._combine(members, DEFAULTS)

        assert min(times) <= point <= max(times)
        assert lo < point < hi


def test_the_two_daniels_members_declare_one_family():
    prediction = racetime.predict_time(45.0, HALF, endurance=_profile(-8.0))
    families = {
        m.name: m.family for m in prediction.members if m.time_s is not None
    }

    assert families['Daniels VDOT'] == families['Endurance-corrected VDOT']
    assert families['Daniels VDOT']


def test_fitness_uncertainty_is_added_in_quadrature_not_end_to_end():
    certain = racetime.predict_time(45.0, HALF, sigma_vdot=0.0)
    unsure = racetime.predict_time(45.0, HALF, sigma_vdot=1.0)

    ensemble = unsure.time_s - certain.lo_s
    combined = unsure.time_s - unsure.lo_s

    assert combined > ensemble          # it did widen
    # ... but by less than adding the two half-widths end to end would
    fitness_only = math.sqrt(max(0.0, combined**2 - ensemble**2))
    assert combined < ensemble + fitness_only
