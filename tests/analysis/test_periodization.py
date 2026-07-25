import pandas as pd
import pytest

from running_analysis import periodization
from running_analysis.config import DEFAULTS

_TODAY = "2026-07-25"


def _activities(rows):
    return pd.DataFrame(rows, columns=["start_time_local", "distance_m"])


def test_recent_weekly_m_averages_over_the_lookback_window():
    # 4 runs of 10 km, one per week, over the trailing 4 weeks -> 10 km/week
    rows = [(pd.Timestamp("2026-07-24") - pd.Timedelta(days=7 * i), 10000.0)
            for i in range(4)]
    assert periodization.recent_weekly_m(_activities(rows), _TODAY) == pytest.approx(10000.0)


def test_recent_weekly_m_ignores_runs_outside_the_window():
    rows = [(pd.Timestamp("2020-01-01"), 100000.0)]
    assert periodization.recent_weekly_m(_activities(rows), _TODAY) == 0.0


def test_recent_weekly_m_handles_empty_and_missing_data():
    assert periodization.recent_weekly_m(_activities([]), _TODAY) == 0.0
    ragged = _activities([(pd.NaT, 5000.0), (pd.Timestamp("2026-07-20"), None)])
    assert periodization.recent_weekly_m(ragged, _TODAY) == 0.0


def test_phases_are_ordered_and_end_with_a_taper():
    phases, warnings = periodization.build_phases(12)
    assert [p.name for p in phases] == ["base", "build", "peak", "taper"]
    assert sum(p.weeks for p in phases) >= 12 - 1
    assert warnings == []
    for phase in phases:
        assert phase.weeks >= 1
        assert phase.quality_per_week <= DEFAULTS.plan_max_quality_per_week


def test_quality_load_rises_through_the_phases_then_drops_in_taper():
    phases = {p.name: p for p in periodization.build_phases(16)[0]}
    assert phases["base"].quality_per_week < phases["build"].quality_per_week
    assert phases["build"].quality_per_week <= phases["peak"].quality_per_week
    assert phases["taper"].quality_per_week < phases["peak"].quality_per_week


def test_short_horizon_drops_peak_then_build_with_warnings():
    phases, warnings = periodization.build_phases(6)
    names = [p.name for p in phases]
    assert "taper" in names
    assert "peak" not in names
    assert any("peak" in w for w in warnings)


def test_horizon_below_the_minimum_becomes_one_sharpening_block():
    phases, warnings = periodization.build_phases(3)
    assert [p.name for p in phases] == ["sharpening"]
    assert any("too short to periodize" in w for w in warnings)


def test_volume_ramp_never_exceeds_the_cap_between_rising_weeks():
    phases, _ = periodization.build_phases(12)
    vols, _ = periodization.weekly_volumes(40000.0, 200000.0, phases)
    every = DEFAULTS.plan_down_week_every
    assert len(vols) == sum(p.weeks for p in phases)
    for i, (prev, cur) in enumerate(zip(vols, vols[1:])):
        # The week right after a down week is a deliberate rebound back onto
        # the pre-dip trend, not progressive overload -- the 8% cap governs
        # rising weeks, not the recovery from a scheduled deload, so skip the
        # pair whose earlier element (1-based week i + 1) is a down week.
        if (i + 1) % every == 0:
            continue
        if cur > prev:
            assert cur / prev <= 1.0 + DEFAULTS.plan_max_volume_ramp_pct + 1e-9


def test_ramp_resumes_from_the_pre_down_value_not_the_dip():
    phases, _ = periodization.build_phases(12)
    vols, _ = periodization.weekly_volumes(40000.0, 500000.0, phases)
    every = DEFAULTS.plan_down_week_every
    down_index = every - 1  # 0-based index of the 4th week (the down week)
    pre_down = vols[down_index - 1]
    resumed = vols[down_index + 1]
    assert resumed == pytest.approx(pre_down * (1.0 + DEFAULTS.plan_max_volume_ramp_pct))


def test_down_weeks_appear_and_the_ramp_resumes_from_before_them():
    phases, _ = periodization.build_phases(12)
    vols, _ = periodization.weekly_volumes(40000.0, 500000.0, phases)
    every = DEFAULTS.plan_down_week_every
    down_index = every - 1  # 0-based index of the 4th week
    assert vols[down_index] < vols[down_index - 1]
    # the week after a down week resumes above the pre-down value, not from the dip
    assert vols[down_index + 1] > vols[down_index - 1]


def test_peak_is_capped_at_a_multiple_of_current_volume_and_warns():
    phases, _ = periodization.build_phases(24)
    vols, warnings = periodization.weekly_volumes(40000.0, 500000.0, phases)
    assert max(vols) <= 40000.0 * DEFAULTS.plan_peak_volume_cap_mult + 1e-6
    assert any("capped" in w for w in warnings)


def test_taper_weeks_descend_from_the_peak():
    phases, _ = periodization.build_phases(12)
    vols, _ = periodization.weekly_volumes(40000.0, 60000.0, phases)
    taper_weeks = sum(p.weeks for p in phases if p.name == "taper")
    taper = vols[-taper_weeks:]
    assert taper == sorted(taper, reverse=True)
    assert taper[0] < max(vols[:-taper_weeks])


def test_zero_current_volume_ramps_from_the_configured_floor():
    phases, _ = periodization.build_phases(12)
    vols, warnings = periodization.weekly_volumes(0.0, 60000.0, phases)
    assert vols[0] == pytest.approx(DEFAULTS.plan_min_weekly_m)
    assert all(v > 0 for v in vols)
    # C2: substituting the floor for zero history is a real jump and must be
    # warned about explicitly, not applied silently.
    assert any("No recent running volume" in w for w in warnings)


def test_nonzero_runners_ramp_from_their_actual_volume_not_the_floor():
    # C2 repro: runners at 0 / 1000 / 4500 m/wk must NOT all land on the same
    # week-1 target just because 1000 and 4500 are below plan_min_weekly_m.
    phases, _ = periodization.build_phases(12)
    zero, _ = periodization.weekly_volumes(0.0, 60000.0, phases)
    low, low_warnings = periodization.weekly_volumes(1000.0, 60000.0, phases)
    mid, mid_warnings = periodization.weekly_volumes(4500.0, 60000.0, phases)
    assert len({zero[0], low[0], mid[0]}) == 3
    assert low[0] == pytest.approx(1000.0)
    assert mid[0] == pytest.approx(4500.0)
    # Only the zero-history case silently substituted a floor; 1000 and 4500
    # are real (if small) history and must ramp from themselves, unwarned.
    assert not any("No recent running volume" in w for w in low_warnings)
    assert not any("No recent running volume" in w for w in mid_warnings)


def test_peak_target_of_exactly_zero_is_not_treated_as_absent():
    # T6: `if peak_target_m` (falsy check) treated 0.0 the same as None,
    # silently discarding an explicit zero target in favor of the
    # current-volume cap. `is None` must be the only "no target" signal.
    #
    # NEW-1 changed what "honoured" means for a below-current target: a
    # goal-derived requirement is now a FLOOR, never a ceiling, so an explicit
    # 0.0 target must land at the runner's current volume (the floor), not
    # silently drift toward zero -- that would be the exact detraining
    # regression NEW-1 fixes. It must still differ from the "no target"
    # case, which uses the current-volume CAP (64000 here) rather than the
    # current volume itself (40000) -- that distinction is what proves 0.0
    # isn't being conflated with None.
    phases, _ = periodization.build_phases(12)
    vols, _ = periodization.weekly_volumes(40000.0, 0.0, phases)
    assert max(vols) == pytest.approx(40000.0)


def test_goal_derived_peak_below_current_volume_never_reduces_the_plan():
    # NEW-1 (CRITICAL): a short-race goal derives a SMALL required_peak_weekly_m
    # (e.g. a 5K's required long run is tiny), which used to be wired in as a
    # CEILING (`peak = min(peak_target_m, cap)`), cutting a well-trained
    # runner's volume to a fraction of what they already run and even
    # collapsing week 1 to equal peak (a flat-then-declining plan). The
    # requirement must only ever RAISE the plan's peak, never lower it below
    # the runner's current volume.
    phases, _ = periodization.build_phases(12)
    current = 49500.0
    small_goal_peak = 16700.0  # e.g. a 5K goal's derived requirement
    vols, warnings = periodization.weekly_volumes(current, small_goal_peak, phases)
    assert vols[0] == pytest.approx(current)
    assert max(vols) >= current
    assert not any("capped" in w for w in warnings)


def test_feasibility_and_periodization_agree_on_the_starting_volume():
    # C2: one report, one number. feasibility's ramp-weeks note and
    # periodization's actual week-1 prescription must quote the same
    # starting volume for a runner above the zero-history floor.
    from running_analysis import feasibility, goals
    from running_analysis.athlete import AthleteProfile
    from running_analysis.plan_spec import Goal
    from running_analysis.race_fitness import CurrentFitness

    phases, _ = periodization.build_phases(12)
    current = 4500.0
    target = goals.required_fitness(
        Goal("endurance_target", {"distance_m": 21097.5}), 45.0,
        AthleteProfile(hr_max=190.0, hr_rest=50.0, vdot=None, hr_zones={}, pace_zones={}))
    feas = feasibility.assess(
        target, CurrentFitness(vdot=45.0, slope_per_week=0.2, n_efforts=6,
                               confidence="moderate"),
        "2026-07-25", "2027-07-25", current)
    assert any(f"{current / 1000:.1f} km" in n for n in feas.notes)

    vols, _ = periodization.weekly_volumes(current, target.required_peak_weekly_m, phases)
    assert vols[0] == pytest.approx(current)
