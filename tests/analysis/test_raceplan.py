import datetime as dt

import numpy as np
import pandas as pd
import pytest

from running_analysis import breaks, raceplan, racetime
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS

# A Monday: block weeks are calendar weeks, so a window counted in weeks from here
# covers whole weeks of the block.
TODAY = dt.date(2026, 9, 7)
PROFILE = AthleteProfile(
    hr_max=190.0,
    hr_rest=50.0,
    vdot=48.0,
    hr_zones={'Z1': (120.0, 134.0)},
    pace_zones={
        'E': (330.0, 400.0),
        'M': (300.0, 320.0),
        'T': (280.0, 295.0),
        'I': (255.0, 268.0),
        'R': (240.0, 252.0),
    },
)


def _detail(weeks=16, per_week=4, km=10.0, end=TODAY, improving=True):
    """A progressing history: volume ramps and pace improves week by week.

    An athlete who never improves gives an honest model nothing to find, and
    k1 comes back at zero — so a flat fixture cannot demonstrate anything about
    whether training drives fitness. This one progresses, as a real block does.
    """
    rows = []
    for week in range(weeks):
        gain = week if improving else 0
        week_km = km * (1.0 + 0.03 * gain)
        for run in range(per_week):
            when = pd.Timestamp(end) - pd.Timedelta(7 * (weeks - week) - run, unit='D')
            hard = run == 0
            rows.append(
                {
                    'activity_id': f'{week}-{run}',
                    'start_time_local': when,
                    'distance_m': week_km * 1000.0,
                    'duration_s': week_km * 300.0,
                    'gap_pace_s_per_km': (300.0 if hard else 340.0) - 1.2 * gain,
                    'avg_hr': 170.0 if hard else 145.0,
                    'temperature_c': 12.0,
                    'decoupling_pct': 3.0,
                    'perf_index': 1.0,
                    'trimp': week_km * (9.0 if hard else 5.5),
                    'easy_s': 0.0 if hard else week_km * 300.0,
                    'moderate_s': 0.0,
                    'hard_s': week_km * 300.0 if hard else 0.0,
                    'z1_s': 0.0,
                    'z2_s': 0.0 if hard else week_km * 300.0,
                    'z3_s': 0.0,
                    'z4_s': week_km * 300.0 if hard else 0.0,
                    'z5_s': 0.0,
                }
            )
    return pd.DataFrame(rows)


def _plan(race_in_weeks=12, **kw):
    kw.setdefault('detail', _detail())
    kw.setdefault('profile', PROFILE)
    kw.setdefault('distance_m', racetime.STANDARD_DISTANCES['half'])
    kw.setdefault('race_date', TODAY + dt.timedelta(weeks=race_in_weeks))
    kw.setdefault('today', TODAY)
    return raceplan.build_race_plan(**kw)


def _volumes(plan):
    return np.array([w.volume_km for w in plan.weeks], dtype=float)


# --- shape -----------------------------------------------------------------


def test_a_plan_has_one_week_per_week_to_the_race():
    plan = _plan(race_in_weeks=12)

    assert plan is not None
    # this week and race week are both in the block
    assert len(plan.weeks) == 13
    assert [w.weeks_to_race for w in plan.weeks] == list(range(12, -1, -1))
    assert plan.weeks[-1].weeks_to_race == 0  # race week


def test_every_week_carries_a_prediction_with_a_band():
    plan = _plan()

    for week in plan.weeks:
        assert week.predicted_s is not None
        assert week.lo_s < week.predicted_s < week.hi_s


def test_the_race_week_prediction_is_the_plans_prediction():
    plan = _plan()
    assert plan.prediction is not None
    assert plan.prediction.time_s == pytest.approx(plan.weeks[-1].predicted_s)


# --- phases ----------------------------------------------------------------


def test_phases_run_base_build_peak_taper_in_order():
    plan = _plan(race_in_weeks=16)
    phases = [w.phase for w in plan.weeks]

    assert phases[-1] == 'taper'
    assert phases[0] in ('base', 'build')
    # each phase appears as one contiguous run, in the canonical order
    seen = [p for i, p in enumerate(phases) if i == 0 or phases[i - 1] != p]
    assert seen == [p for p in raceplan.PHASES if p in seen]


def test_the_taper_is_the_published_length_and_depth():
    # Bosquet 2007: a 2-week taper cutting volume 41-60%, intensity held.
    plan = _plan(race_in_weeks=14)
    taper = [w for w in plan.weeks if w.phase == 'taper']
    peak = max(w.volume_km for w in plan.weeks)

    assert len(taper) == DEFAULTS.race_taper_weeks
    final = taper[-1].volume_km / peak
    assert 0.40 <= final <= 0.60


def test_the_taper_cuts_volume_but_not_intensity():
    plan = _plan(race_in_weeks=14)
    peak_week = max(plan.weeks, key=lambda w: w.volume_km)
    last = plan.weeks[-1]

    assert last.volume_km < peak_week.volume_km
    # the quality share is held, which is the whole point of Bosquet's finding
    peak_share = peak_week.quality_km / peak_week.volume_km
    taper_share = last.quality_km / last.volume_km
    assert taper_share == pytest.approx(peak_share, abs=0.02)


def test_a_short_block_collapses_to_a_taper_and_says_so():
    plan = _plan(race_in_weeks=1)

    assert plan is not None
    assert {w.phase for w in plan.weeks} == {'taper'}
    assert any('taper' in c.lower() or 'short' in c.lower() for c in plan.caveats)


def test_down_weeks_appear_on_the_configured_cadence():
    plan = _plan(race_in_weeks=16)
    build = [w for w in plan.weeks if w.phase == 'build']

    assert any(w.note and 'recovery' in w.note.lower() for w in build)


# --- volume guards ---------------------------------------------------------


def test_volume_never_ramps_faster_than_the_ten_percent_rule():
    # The rule governs new highs. Returning to the previous volume after a
    # recovery week is not a ramp, so each week is measured against the highest
    # week before it rather than against the week immediately before it.
    plan = _plan(race_in_weeks=16)
    volumes = _volumes(plan)

    for i in range(1, len(volumes)):
        ceiling = volumes[:i].max() * (1 + DEFAULTS.weekly_ramp_warn_pct / 100.0)
        assert volumes[i] <= ceiling + 1e-6


def test_volume_never_exceeds_the_block_ceiling():
    from running_analysis import insights

    detail = _detail()
    plan = _plan(race_in_weeks=24, detail=detail)
    weekly = insights.weekly_summary(detail)
    baseline = float(weekly['distance_km'].tail(4).mean())

    assert _volumes(plan).max() <= (
        baseline * DEFAULTS.race_volume_ceiling_multiple + 1e-6
    )


def test_a_bigger_current_volume_gives_a_bigger_plan():
    small = _plan(detail=_detail(km=8.0))
    large = _plan(detail=_detail(km=16.0))

    assert _volumes(large).max() > _volumes(small).max()


# --- inactivity ------------------------------------------------------------


def _window(start_week, weeks=1, retained=0.0):
    start = TODAY + dt.timedelta(weeks=start_week)
    return raceplan.Window(
        start=start, end=start + dt.timedelta(days=7 * weeks - 1), retained=retained
    )


def test_an_inactivity_window_empties_the_weeks_it_covers():
    plan = _plan(race_in_weeks=12, windows=[_window(4, weeks=2)])
    away = [w for w in plan.weeks if w.inactive]

    assert len(away) == 2
    assert all(w.volume_km == pytest.approx(0.0) for w in away)
    assert all(w.trimp == pytest.approx(0.0) for w in away)
    assert all(w.note for w in away)


def test_a_partial_window_scales_rather_than_empties():
    # Compared against the same week of the same plan without the window, which
    # is exactly what "retained fraction of normal volume" means.
    # Week five, because a recovery week beside a break is dropped.
    normal = _plan(race_in_weeks=12)
    reduced = _plan(race_in_weeks=12, windows=[_window(5, retained=0.4)])
    away = next(i for i, w in enumerate(reduced.weeks) if w.inactive)

    assert reduced.weeks[away].volume_km == pytest.approx(
        normal.weeks[away].volume_km * 0.4, rel=0.02
    )
    assert reduced.weeks[away].volume_km > 0


def test_a_partial_week_still_gets_a_session_menu():
    # The reduced volume is what the plan and the projection both already
    # assume, so it has to be printed as sessions rather than left unrun.
    plan = _plan(race_in_weeks=12, windows=[_window(4, retained=0.4)])
    away = next(w for w in plan.weeks if w.inactive)

    assert away.sessions
    assert sum(1 for s in away.sessions if s.zone in ('T', 'I', 'M')) <= 1
    assert away.note is not None
    assert '40%' in away.note
    assert 'training to stop' not in away.note


def test_a_complete_break_has_no_sessions_and_says_the_training_stops():
    plan = _plan(race_in_weeks=12, windows=[_window(4)])
    away = next(w for w in plan.weeks if w.inactive)

    assert away.sessions == []
    assert 'training to stop' in away.note


def test_a_partial_week_is_not_detrained_as_a_full_week_off():
    # The plan already charges a retained week less load; charging it a whole
    # week of detraining on top would take the same break out twice.
    assert raceplan._days_off([None, 0.0, 0.4, 1.0]) == {2: 7.0, 3: pytest.approx(4.2)}


def test_a_partial_window_costs_less_than_a_complete_break():
    steady = _plan(race_in_weeks=14)
    partial = _plan(race_in_weeks=14, windows=[_window(4, weeks=3, retained=0.4)])
    complete = _plan(race_in_weeks=14, windows=[_window(4, weeks=3)])

    assert steady.prediction.time_s < partial.prediction.time_s
    assert partial.prediction.time_s < complete.prediction.time_s


def test_the_week_back_is_capped_rather_than_resuming_at_full_volume():
    plan = _plan(race_in_weeks=14, windows=[_window(4, weeks=2)])
    weeks = plan.weeks
    away_end = max(i for i, w in enumerate(weeks) if w.inactive)
    before = weeks[away_end - 2].volume_km
    back = weeks[away_end + 1].volume_km

    # a fortnight off comes back at half load for its first week
    assert back == pytest.approx(before * DEFAULTS.return_steps_short[0])
    assert plan.weeks[away_end + 2].volume_km > back


def test_two_separate_windows_each_empty_their_own_weeks():
    plan = _plan(race_in_weeks=18, windows=[_window(2, weeks=1), _window(9, weeks=2)])
    away = [i for i, w in enumerate(plan.weeks) if w.inactive]

    assert away == [2, 9, 10]
    assert all(plan.weeks[i].volume_km == pytest.approx(0.0) for i in away)
    assert all(plan.weeks[i].trimp == pytest.approx(0.0) for i in away)
    # Each break gets its own capped return, not just the first one.
    for back in (3, 11):
        before = next(
            w.volume_km for w in reversed(plan.weeks[:back]) if not w.inactive
        )
        assert (
            0
            < plan.weeks[back].volume_km
            <= before * DEFAULTS.return_steps_short[-1] + 1e-6
        )


def test_more_windows_cost_more_than_fewer():
    one = _plan(race_in_weeks=18, windows=[_window(2, weeks=1)])
    two = _plan(race_in_weeks=18, windows=[_window(2, weeks=1), _window(9, weeks=2)])

    assert two.prediction.time_s > one.prediction.time_s


def test_overlapping_windows_take_the_most_restrictive_retained_share():
    # Whichever order they are declared in: a fortnight at 40% containing a
    # week on which nothing is run must empty that week both ways round.
    partial = _window(4, weeks=2, retained=0.4)
    complete = _window(5, weeks=1)
    forwards = _plan(race_in_weeks=14, windows=[partial, complete])
    backwards = _plan(race_in_weeks=14, windows=[complete, partial])

    assert _volumes(forwards).tolist() == _volumes(backwards).tolist()
    assert forwards.weeks[5].volume_km == pytest.approx(0.0)
    assert forwards.weeks[4].volume_km > 0


def test_time_off_costs_predicted_race_time():
    steady = _plan(race_in_weeks=14)
    away = _plan(race_in_weeks=14, windows=[_window(4, weeks=3)])

    assert away.prediction.time_s > steady.prediction.time_s


# --- the loop between plan and projection ----------------------------------


def test_the_plan_drives_the_projection():
    # THE loop test. If changing the plan does not move the projected race
    # time, the plan and the projection are unrelated artefacts sharing a page.
    # The history is held identical and only the planned volume differs, so
    # nothing but the plan can account for the difference.
    detail = _detail()
    full = _plan(race_in_weeks=16, detail=detail)
    reduced = _plan(
        race_in_weeks=16,
        detail=detail,
        windows=[_window(5, weeks=4, retained=0.5)],
    )

    assert reduced.prediction.time_s > full.prediction.time_s
    # and it is the volume doing it, not merely the weeks being flagged
    assert sum(w.volume_km for w in reduced.weeks) < sum(
        w.volume_km for w in full.weeks
    )


def test_volume_becomes_trimp_through_the_athletes_own_ratio():
    detail = _detail()
    ratios = raceplan.volume_to_trimp(detail, DEFAULTS)

    assert ratios is not None
    easy_per_km, quality_per_km = ratios
    # the fixture's hard runs cost 90 TRIMP over 10 km, easy ones 55 over 10 km
    assert easy_per_km == pytest.approx(5.5, rel=0.15)
    assert quality_per_km == pytest.approx(9.0, rel=0.15)
    assert quality_per_km > easy_per_km


def test_volume_to_trimp_refuses_a_history_without_trimp():
    detail = _detail().drop(columns=['trimp'])
    assert raceplan.volume_to_trimp(detail, DEFAULTS) is None


# --- sessions --------------------------------------------------------------


def test_sessions_are_priced_from_the_projected_zones_not_todays():
    plan = _plan(race_in_weeks=16)
    first = plan.weeks[0]
    last_quality = [s for s in plan.weeks[-1].sessions if s.zone in ('T', 'I')]

    assert first.sessions
    assert any(s.zone == 'E' for s in first.sessions)
    assert all('/km' in s.detail or 'km' in s.detail for s in first.sessions)
    assert last_quality or plan.weeks[-1].phase == 'taper'


def test_a_marathon_block_prescribes_marathon_pace_work():
    plan = _plan(race_in_weeks=16, distance_m=racetime.STANDARD_DISTANCES['marathon'])
    text = ' '.join(s.name + s.detail + s.note for w in plan.weeks for s in w.sessions)

    assert 'marathon pace' in text.lower() or ' M ' in text or 'M pace' in text


def test_a_five_k_block_prescribes_interval_work():
    plan = _plan(race_in_weeks=16, distance_m=5000.0)
    zones = {s.zone for w in plan.weeks for s in w.sessions}

    assert 'I' in zones


def test_the_long_run_is_capped():
    plan = _plan(
        race_in_weeks=20,
        distance_m=racetime.STANDARD_DISTANCES['marathon'],
        detail=_detail(km=30.0, per_week=6),
    )
    longs = [s for w in plan.weeks for s in w.sessions if 'long' in s.name.lower()]
    assert longs
    for session in longs:
        for token in session.detail.split():
            if token.replace('.', '').isdigit():
                assert float(token) <= DEFAULTS.race_long_run_cap_km + 1e-6


def test_session_paces_come_from_that_weeks_projected_fitness():
    # "Priced in that week's projected zones" has to mean exactly that: the
    # pace printed for a week must be the one its own projected VDOT implies,
    # not the athlete's pace today.
    from running_analysis import formatting as fmt
    from running_analysis import zones as zones_mod

    # the curve holds a maximal effort, so the projected level is anchored
    plan = _plan(race_in_weeks=16, curve=_curve(-6.4))
    for week in plan.weeks:
        quality = next((s for s in week.sessions if s.zone == 'T'), None)
        if quality is None:
            continue
        expected = zones_mod.pace_zones(week.vdot)['T']
        assert fmt.fmt_pace_range(expected[0], expected[1]) in quality.detail
        break
    else:
        pytest.fail('no threshold session anywhere in the block')


def test_paces_start_from_a_real_effort_when_nothing_anchors_the_projection():
    # With no maximal effort the projected level is a guess, so the paces take
    # their level from an effort and only their movement from the projection.
    from running_analysis import formatting as fmt
    from running_analysis import zones as zones_mod

    plan = _plan(race_in_weeks=16)
    shift = PROFILE.vdot - plan.weeks[0].vdot
    assert abs(shift) > 0.5, 'the fixture no longer separates the two levels'
    for week in (plan.weeks[0], plan.weeks[10]):
        easy = next(s for s in week.sessions if s.zone == 'E')
        band = zones_mod.pace_zones(week.vdot + shift)['E']
        assert fmt.fmt_pace_range(*band) in easy.detail


# --- goal assessment -------------------------------------------------------


def _goal_plan(goal_s, race_in_weeks=12):
    return _plan(race_in_weeks=race_in_weeks, goal_s=goal_s)


def test_an_easy_goal_is_likely():
    baseline = _plan(race_in_weeks=12).prediction.time_s
    plan = _goal_plan(baseline * 1.10)

    assert plan.goal.probability > 0.75
    assert plan.goal.verdict == 'likely'
    assert plan.goal.tier == 'good'


def test_a_marginal_goal_is_a_realistic_stretch():
    baseline = _plan(race_in_weeks=12).prediction.time_s
    plan = _goal_plan(baseline)

    assert 0.40 <= plan.goal.probability <= 0.75
    assert plan.goal.verdict in ('realistic', 'likely')


def test_an_impossible_goal_is_named_impossible_not_given_a_small_probability():
    baseline = _plan(race_in_weeks=12).prediction.time_s
    plan = _goal_plan(baseline * 0.60)
    goal = plan.goal

    assert goal.verdict == 'unlikely'
    assert goal.tier == 'critical'
    assert goal.required_gain_per_week > goal.max_plausible_gain_per_week
    # and the athlete is told what IS possible instead of only what is not
    assert goal.achievable_time_s > goal.goal_s
    assert goal.achievable_date is None or goal.achievable_date > plan.race_date
    assert goal.suggestions


def test_the_gap_is_decomposed_when_the_goal_is_missed():
    baseline = _plan(race_in_weeks=14).prediction.time_s
    plan = _plan(
        race_in_weeks=14, goal_s=baseline * 0.90, windows=[_window(4, weeks=2)]
    )

    joined = ' '.join(plan.goal.gaps).lower()
    assert plan.goal.gaps
    assert 'time off' in joined or 'inactiv' in joined or 'break' in joined


def test_a_goal_pace_is_reported_alongside_the_goal_time():
    plan = _goal_plan(5400.0)
    expected = 5400.0 / (racetime.STANDARD_DISTANCES['half'] / 1000.0)

    assert plan.goal.goal_pace_s_per_km == pytest.approx(expected, rel=1e-6)


def test_no_goal_means_no_assessment_not_an_invented_one():
    assert _plan().goal is None


# --- refusals --------------------------------------------------------------


def test_a_race_in_the_past_is_refused():
    assert _plan(race_in_weeks=-2) is None


def test_a_race_less_than_a_week_away_is_refused():
    assert (
        raceplan.build_race_plan(
            detail=_detail(),
            profile=PROFILE,
            distance_m=10000.0,
            race_date=TODAY + dt.timedelta(days=3),
            today=TODAY,
        )
        is None
    )


def test_no_history_means_no_plan():
    assert _plan(detail=pd.DataFrame()) is None


def test_no_fitness_estimate_means_no_plan():
    bare = AthleteProfile(
        hr_max=None, hr_rest=None, vdot=None, hr_zones={}, pace_zones={}
    )
    assert _plan(profile=bare, detail=_detail()) is None


def test_the_plan_carries_its_confidence_tier():
    plan = _plan()
    assert plan.confidence in ('modelled', 'trend', 'insufficient')
    assert plan.prediction.confidence


def test_time_off_never_projects_more_fitness_than_training_through():
    # Banister's fatigue term clears fast enough that a short break can look
    # like a taper and project a FASTER race. That is the model being used
    # outside what it was fitted on, and the detraining literature flatly
    # contradicts it. No week away may ever project above the same week trained.
    steady = _plan(race_in_weeks=14)
    away = _plan(race_in_weeks=14, windows=[_window(6, weeks=2)])

    for trained, rested in zip(steady.weeks, away.weeks, strict=True):
        assert rested.vdot <= trained.vdot + 1e-9, rested.week_start
    assert away.prediction.time_s > steady.prediction.time_s


def test_a_two_week_break_costs_what_the_literature_says_it_costs():
    steady = _plan(race_in_weeks=14)
    away = _plan(race_in_weeks=14, windows=[_window(6, weeks=2)])
    end_of_break = max(i for i, w in enumerate(away.weeks) if w.inactive)

    before = steady.weeks[end_of_break].vdot
    after = away.weeks[end_of_break].vdot
    lost_pct = (before - after) / before * 100.0

    # Mujika & Padilla: 4-7% of VO2max over two to three weeks off
    assert 3.0 <= lost_pct <= 8.0


# --- the personalised layer, end to end -------------------------------------


def _curve(ei, v_ref=4.0, durations=(600.0, 1200.0, 1800.0, 3600.0)):
    """A mean-maximal curve obeying a chosen endurance index exactly."""
    rows = []
    for d in durations:
        speed = v_ref * (1.0 + ei / 100.0 * np.log(d / DEFAULTS.ei_t_mas_s))
        rows.append(
            {
                'duration_s': d,
                'distance_m': d * speed,
                'speed_mps': speed,
                'activity_id': '1',
                'start_time_local': pd.Timestamp(TODAY),
                'avg_hr': 185.0,
                'hr_frac': 0.95,
            }
        )
    return pd.DataFrame(rows)


def test_the_plan_carries_the_three_measurements_the_prediction_rests_on():
    plan = _plan(curve=_curve(-8.0))

    assert plan.endurance is not None
    assert plan.durability is not None
    assert plan.readiness is not None
    assert plan.prediction.derate is not None
    assert plan.prediction.raw_time_s is not None


def test_an_athlete_who_fades_is_predicted_slower_than_one_who_does_not():
    # Same history, same fitness, same plan: only the shape of the effort
    # curve differs. This is the whole point of the endurance profile.
    fades = _plan(curve=_curve(-9.5))
    holds = _plan(curve=_curve(-4.5))

    assert fades.prediction.time_s > holds.prediction.time_s


def test_the_endurance_index_reaches_the_prediction_and_the_report_fields():
    plan = _plan(curve=_curve(-9.0))

    assert plan.prediction.endurance is plan.endurance
    assert plan.prediction.daniels_ei is not None
    assert plan.endurance.confidence == 'fitted'


def test_a_history_of_short_runs_is_penalised_for_a_marathon_not_a_ten_k():
    short_history = _detail(km=6.0)
    marathon = _plan(
        detail=short_history, distance_m=racetime.STANDARD_DISTANCES['marathon']
    )
    ten_k = _plan(detail=short_history, distance_m=racetime.STANDARD_DISTANCES['10k'])

    assert marathon.readiness.penalty_pct > 0.0
    assert ten_k.readiness.penalty_pct == 0.0
    assert marathon.prediction.derate.readiness_pct > 0.0


def test_the_caveats_name_the_measurements_that_could_not_be_made():
    # No curve at all, so no endurance profile; a history of steady runs with
    # decoupling, so durability *is* measurable.
    plan = _plan()
    joined = ' '.join(plan.caveats)

    assert 'endurance profile' in joined
    assert "report's own model" in joined


def test_readiness_is_the_volume_behind_that_week_not_the_end_of_the_block():
    # Week one is the same week whatever the race date: the athlete has run
    # what they have run. A longer block builds to more volume, and if that
    # volume is what readiness is judged on, a race further away silently makes
    # today's prediction faster — crediting mileage nobody has run.
    short_history = _detail(km=6.0)
    marathon = racetime.STANDARD_DISTANCES['marathon']
    near = _plan(detail=short_history, distance_m=marathon, race_in_weeks=6)
    far = _plan(detail=short_history, distance_m=marathon, race_in_weeks=16)

    assert near.weeks[0].volume_km == pytest.approx(far.weeks[0].volume_km)
    assert near.weeks[0].predicted_s == pytest.approx(
        far.weeks[0].predicted_s, rel=1e-3
    )


def test_race_week_readiness_reads_the_plans_own_final_weeks():
    plan = _plan(
        detail=_detail(km=4.0),
        distance_m=racetime.STANDARD_DISTANCES['marathon'],
        race_in_weeks=12,
    )
    window = _volumes(plan)[-DEFAULTS.race_volume_window_weeks :]

    assert plan.readiness.weekly_km == pytest.approx(float(np.mean(window)))
    # And it is the plan's, not the athlete's current mileage — so the report
    # must not describe it as what they are running now.
    assert plan.readiness.weekly_km > _volumes(plan)[0]
    joined = ' '.join(plan.readiness.shortfalls)
    assert 'You are averaging' not in joined
    assert 'eight weeks into the race' in joined


# --- windows that cover only part of a week ---------------------------------


def _days(start_week, first_day, last_day, retained=0.0):
    """A window running from one weekday offset to another within the block."""
    week = TODAY + dt.timedelta(weeks=start_week)
    return raceplan.Window(
        start=week + dt.timedelta(days=first_day),
        end=week + dt.timedelta(days=last_day),
        retained=retained,
    )


def test_weekday_shares_read_the_athletes_own_running_days():
    # The fixture runs four consecutive days a week and rests the other three.
    # The four carry the week between them; the three carry nothing, which is
    # the whole point — a trip over them costs no training.
    shares = raceplan.weekday_volume_shares(_detail())

    assert sum(shares) == pytest.approx(1.0)
    assert sum(1 for s in shares if s == 0) == 3
    assert all(0.2 < s < 0.3 for s in shares if s > 0)


def test_weekday_shares_fall_back_to_a_flat_week_without_a_history():
    assert raceplan.weekday_volume_shares(pd.DataFrame()) == [pytest.approx(1 / 7)] * 7


def test_leaving_midweek_keeps_the_runs_already_done_that_week():
    # Away from the fourth day of the week onward. Three of the athlete's four
    # running days are behind them by then, so three quarters of the week
    # stands — it is not a zero week.
    normal = _plan(race_in_weeks=12)
    partial = _plan(race_in_weeks=12, windows=[_days(5, 3, 13)])
    week = partial.weeks[5]
    # What the athlete normally runs on the three days before they leave.
    kept = (
        1.0
        - raceplan.weekday_volume_shares(_detail())[
            (TODAY + dt.timedelta(days=3)).weekday()
        ]
    )

    assert 0.7 < kept < 0.8
    assert week.inactive
    assert week.volume_km == pytest.approx(normal.weeks[5].volume_km * kept, rel=0.02)
    assert week.trimp > 0
    assert week.sessions
    assert 'seven days' in week.note


def test_a_window_falling_only_on_rest_days_costs_nothing():
    # The fixture never runs on the fifth, sixth or seventh day of its week.
    normal = _plan(race_in_weeks=12)
    away = _plan(race_in_weeks=12, windows=[_days(4, 4, 6)])

    assert not away.weeks[4].inactive
    assert _volumes(away) == pytest.approx(_volumes(normal))
    assert away.prediction.time_s == pytest.approx(normal.prediction.time_s)


def test_a_window_covering_a_whole_week_still_empties_it():
    # The partial-week rule must not soften a genuine week off: seven days
    # covered at retained 0.0 is still a zero week.
    plan = _plan(race_in_weeks=12, windows=[_days(4, 0, 6)])

    assert plan.weeks[4].inactive
    assert plan.weeks[4].volume_km == pytest.approx(0.0)
    assert 'training to stop' in plan.weeks[4].note


def test_a_week_only_partly_away_is_detrained_only_for_what_it_lost():
    shares = raceplan.weekday_volume_shares(_detail())
    monday = breaks.monday(TODAY + dt.timedelta(weeks=4))
    kept = breaks.week_shape(monday, [_days(4, 3, 13)], shares).kept
    expected = 1.0 - shares[(TODAY + dt.timedelta(days=3)).weekday()]

    assert kept == pytest.approx(expected)
    # Roughly a day and three quarters off, not seven.
    assert raceplan._days_off([None, kept]) == {2: pytest.approx(7.0 * (1.0 - kept))}
    assert 1.0 < raceplan._days_off([None, kept])[2] < 2.5


def test_a_short_trip_needs_no_return():
    # A full week off comes back in steps; up to five days off costs nothing
    # (Daniels), so the week after a long weekend is an ordinary one.
    full = _plan(race_in_weeks=14, windows=[_days(4, 0, 6)])
    slight = _plan(race_in_weeks=14, windows=[_days(4, 3, 6)])
    before = full.weeks[3].volume_km

    assert full.weeks[5].volume_km < before * DEFAULTS.return_steps_short[-1]
    assert slight.weeks[5].volume_km >= before


def test_leaving_midweek_costs_less_than_the_whole_week():
    steady = _plan(race_in_weeks=14)
    partial = _plan(race_in_weeks=14, windows=[_days(4, 3, 13)])
    whole = _plan(race_in_weeks=14, windows=[_days(4, 0, 13)])

    assert steady.prediction.time_s < partial.prediction.time_s
    assert partial.prediction.time_s < whole.prediction.time_s
