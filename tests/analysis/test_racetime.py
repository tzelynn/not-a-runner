import math

import pandas as pd
import pytest

from running_analysis import racetime, zones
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
