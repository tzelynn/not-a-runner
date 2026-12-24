import numpy as np
import pandas as pd
import pytest

from running_analysis import dashboard, efforts, progress
from running_analysis.athlete import AthleteProfile
from running_analysis.config import DEFAULTS

END = pd.Timestamp('2026-12-12')


def _stream(minutes, speeds, hr_fn, altitude=True, cadence=82.0, seed=0):
    """A 1 Hz stream whose speed steps through ``speeds`` in 10-minute blocks."""
    rng = np.random.default_rng(seed)
    n = int(minutes * 60)
    t = np.arange(n, dtype=float)
    block = (t // 600).astype(int) % len(speeds)
    speed = np.asarray(speeds, dtype=float)[block]
    dist = np.concatenate([[0.0], np.cumsum(speed[1:])])
    minute = np.floor(t / 60.0)
    hr = (
        hr_fn(speed, t) + rng.normal(0, 1.5, len(np.unique(minute)))[minute.astype(int)]
    )
    return pd.DataFrame(
        {
            'elapsed_s': t,
            'distance_m': dist,
            'speed_mps': speed,
            'altitude_m': np.zeros(n) if altitude else np.full(n, np.nan),
            'hr': hr,
            'cadence': np.full(n, cadence),
            'ground_contact_ms': np.full(n, 250.0),
            'vertical_oscillation_mm': np.full(n, 85.0),
        }
    )


def _history(improve_bpm=5.0, longer_now=True, weeks=62, seed=1):
    """A detail frame plus streams for a synthetic history.

    HR at pace drops by ``improve_bpm`` for the last 30 weeks, and (if
    ``longer_now``) those weeks' runs are twice as long, so cardiac drift hides
    the improvement from a raw comparison.
    """
    rng = np.random.default_rng(seed)
    rows, streams = [], {}
    start = END - pd.Timedelta(weeks * 7 - 1, unit='D')
    for w in range(weeks):
        for k, offset in enumerate((0, 2, 4)):
            day = start + pd.Timedelta(7 * w + offset, unit='D')
            if day > END:
                continue
            recent = w >= weeks - 30
            minutes = 80 if (recent and longer_now) else 40
            shift = 0.0 if recent else improve_bpm

            def hr_fn(speed, t, shift=shift):
                return 60 + 40 * speed + 6.0 * np.log(np.maximum(t, 60) / 60.0) + shift

            aid = f'{w}-{k}'
            streams[aid] = _stream(
                minutes, (2.5, 2.75, 3.0), hr_fn, seed=int(rng.integers(1e9))
            )
            rows.append(
                {
                    'activity_id': aid,
                    'start_time_local': day + pd.Timedelta(7, unit='h'),
                    'distance_m': float(streams[aid]['distance_m'].iloc[-1]),
                    'duration_s': minutes * 60.0,
                    'temperature_c': 28.0,
                    'decoupling_pct': 4.0,
                    'perf_index': 3.5,
                }
            )
    return pd.DataFrame(rows), streams


# --- windows and minutes -------------------------------------------------------


def test_windows_are_eight_weeks_ending_now_and_each_lookback_before():
    wins = progress.comparison_windows(END)
    assert [w.key for w in wins] == ['now', '3m', '6m', '12m']
    for w in wins:
        assert (w.end - w.start).days == 55
    assert wins[0].end == END
    assert wins[1].end == pd.Timestamp('2026-09-12')
    assert wins[3].end == pd.Timestamp('2025-12-12')


def test_minutes_skip_the_warm_up_and_keep_steady_flat_running():
    stream = _stream(30, (3.0,), lambda s, t: 150.0 + 0 * s)
    got = progress.stream_minutes(stream)
    assert got['elapsed_s'].min() >= DEFAULTS.progress_skip_s
    assert len(got) == 20
    # the stream counts one foot
    assert got['cadence_spm'].iloc[0] == pytest.approx(164.0)
    # stride is speed over step rate
    assert got['stride_cm'].iloc[0] == pytest.approx(
        3.0 / (164.0 / 60.0) * 100.0, rel=1e-3
    )


def test_a_hilly_minute_and_an_unsteady_minute_are_dropped():
    stream = _stream(30, (3.0,), lambda s, t: 150.0 + 0 * s)
    hill = (stream['elapsed_s'] >= 900) & (stream['elapsed_s'] < 960)
    stream.loc[hill, 'altitude_m'] = np.linspace(0, 10, hill.sum())  # ~5.5% grade
    surge = (stream['elapsed_s'] >= 1200) & (stream['elapsed_s'] < 1260)
    stream.loc[surge, 'speed_mps'] = np.where(np.arange(surge.sum()) % 2, 1.8, 4.2)
    got = progress.stream_minutes(stream)
    starts = set(got['elapsed_s'])
    assert 900.0 not in starts
    assert 1200.0 not in starts
    assert len(got) == 18


def test_a_treadmill_run_yields_no_minutes():
    stream = _stream(30, (3.0,), lambda s, t: 150.0 + 0 * s, altitude=False)
    assert progress.stream_minutes(stream).empty


def test_walking_is_not_a_pace_band():
    stream = _stream(30, (1.4,), lambda s, t: 110.0 + 0 * s)
    assert progress.stream_minutes(stream).empty


# --- conditions -----------------------------------------------------------------


def test_day_level_conditions_are_deviations_not_the_raw_fitness_signal():
    # resting HR falls steadily as the athlete gets fitter; the raw value would
    # charge the fitter period for its own fitness
    days = pd.date_range('2026-01-01', periods=200)
    wellness = pd.DataFrame(
        {
            'date': days,
            'resting_hr': np.linspace(60, 48, 200),
            'sleep_duration_s': 7 * 3600.0,
        }
    )
    detail = pd.DataFrame(
        {
            'activity_id': [str(i) for i in range(0, 200, 3)],
            'start_time_local': days[::3] + pd.Timedelta(7, unit='h'),
            'distance_m': 8000.0,
            'temperature_c': 28.0,
        }
    )
    got = progress.run_conditions(detail, wellness)
    dev = got['rhr_dev'].dropna()
    assert len(dev) > 50
    # a slow decline is ~0.06 bpm/day: the deviation is a fraction of a beat,
    # while the raw value spans twelve
    assert dev.abs().max() < 1.5
    assert got['sleep_dev'].dropna().abs().max() == pytest.approx(0.0)


def test_freshness_is_this_week_against_the_usual_week():
    days = pd.date_range('2026-01-01', periods=60)
    km = np.full(60, 10000.0)
    km[-7:] = 20000.0  # the last week is twice the usual
    detail = pd.DataFrame(
        {
            'activity_id': [str(i) for i in range(60)],
            'start_time_local': days + pd.Timedelta(7, unit='h'),
            'distance_m': km,
            'temperature_c': 28.0,
        }
    )
    got = progress.run_conditions(detail, None)
    assert got['freshness'].iloc[45] == pytest.approx(0.0)
    assert got['freshness'].iloc[-1] > 30.0
    assert got['days_since'].iloc[1:].eq(1.0).all()


# --- the heart-rate model --------------------------------------------------------


@pytest.fixture(scope='module')
def confounded():
    detail, streams = _history()
    minutes = progress.with_conditions(
        progress.steady_minutes(detail, streams), detail, None
    )
    return detail, streams, minutes


def test_time_into_the_run_is_found_and_bounded_and_noise_is_not(confounded):
    _, _, minutes = confounded
    rng = np.random.default_rng(3)
    noisy = minutes.assign(
        sleep_dev=minutes['activity_id'].map(
            {a: rng.normal() for a in minutes['activity_id'].unique()}
        )
    )
    model = progress.fit_heart_model(noisy)
    by_key = {c.key: c for c in model.conditions}
    drift = (
        by_key['log_elapsed']
        if by_key['log_elapsed'].verdict == progress.KEPT
        else by_key['km_before']
    )
    assert drift.verdict == progress.KEPT
    assert drift.beta > 0
    assert by_key['sleep_dev'].verdict == progress.NO_EFFECT
    # no wellness at all: those conditions could not be tested
    assert by_key['rhr_dev'].verdict == progress.NO_DATA
    assert model.rmse_bpm < model.base_rmse_bpm


def test_a_condition_whose_data_points_the_wrong_way_is_not_kept(confounded):
    _, _, minutes = confounded
    # heat that "lowers" heart rate: the bound forbids it, so it cannot help
    fake = minutes.assign(temp_c=-(minutes['hr'] - minutes['hr'].mean()))
    model = progress.fit_heart_model(fake)
    temp = next(c for c in model.conditions if c.key == 'temp_c')
    assert temp.verdict != progress.KEPT


def test_longer_recent_runs_do_not_hide_a_real_improvement(confounded):
    detail, _, minutes = confounded
    windows = progress.comparison_windows(END)
    model = progress.fit_heart_model(minutes)
    heart = progress.heart_at_pace(progress.adjusted_hr(minutes, model), windows)
    change = heart['changes']['12m']
    assert change['value'] == pytest.approx(-5.0, abs=1.5)
    assert change['hi'] < 0

    # and the confound is real: compared raw, most of the gain disappears
    raw = minutes.assign(band=progress.pace_band(1000.0 / minutes['speed_mps']))
    now = raw[windows[0].holds(raw['start_time_local'])].groupby('band')['hr'].mean()
    then = raw[windows[3].holds(raw['start_time_local'])].groupby('band')['hr'].mean()
    assert (now - then).mean() > -3.0


def test_no_change_reads_as_no_clear_change():
    detail, streams = _history(improve_bpm=0.0, longer_now=False, weeks=60, seed=7)
    minutes = progress.with_conditions(
        progress.steady_minutes(detail, streams), detail, None
    )
    windows = progress.comparison_windows(END)
    model = progress.fit_heart_model(minutes)
    heart = progress.heart_at_pace(progress.adjusted_hr(minutes, model), windows)
    change = heart['changes']['12m']
    assert change['lo'] < 0 < change['hi']
    tier, summary = dashboard._heart_summary(change, '12 months ago')
    assert tier == 'neutral'
    assert 'No clear change' in summary


def test_too_few_runs_is_refused_rather_than_fitted(confounded):
    _, _, minutes = confounded
    few = minutes[minutes['activity_id'].isin(minutes['activity_id'].unique()[:10])]
    assert progress.fit_heart_model(few) is None


# --- form, best times, the rest ------------------------------------------------------


def test_form_compares_cadence_at_matched_paces():
    detail, streams = _history(improve_bpm=0.0, longer_now=False, weeks=60, seed=2)
    windows = progress.comparison_windows(END)
    recent = set(
        detail.loc[windows[0].holds(detail['start_time_local']), 'activity_id']
    )
    for aid in recent:
        streams[aid]['cadence'] = 85.0  # 170 steps/min, up from 164
    minutes = progress.steady_minutes(detail, streams)
    form = progress.form_at_pace(minutes, windows)
    assert form['cadence_spm']['changes']['12m']['value'] == pytest.approx(
        6.0, abs=0.01
    )
    # pace = stride x cadence: more steps at the same pace means shorter ones
    assert form['stride_cm']['changes']['12m']['value'] < 0
    assert form['gct_ms']['changes']['12m']['value'] == pytest.approx(0.0)


def test_speed_up_share_is_one_when_cadence_never_changes():
    detail, streams = _history(improve_bpm=0.0, longer_now=False, weeks=20, seed=4)
    minutes = progress.steady_minutes(detail, streams)
    share = progress.speed_up_share(minutes, progress.comparison_windows(END))
    assert share['now'] == pytest.approx(1.0, abs=0.01)


def test_fastest_over_distance_finds_the_quick_kilometre_inside_a_run():
    t = np.arange(1800, dtype=float)
    speed = np.where((t >= 600) & (t < 900), 4.0, 2.5)
    dist = np.concatenate([[0.0], np.cumsum(speed[1:])])
    stream = pd.DataFrame(
        {'elapsed_s': t, 'distance_m': dist, 'hr': np.full(1800, 150.0)}
    )
    got = efforts.fastest_over_distance(stream, 1000.0)
    assert got['time_s'] == pytest.approx(250.0, abs=1.0)
    assert got['avg_hr'] == pytest.approx(150.0)
    assert efforts.fastest_over_distance(stream, 50000.0) is None


def test_an_easy_best_is_labelled_not_all_out():
    detail, streams = _history(improve_bpm=0.0, longer_now=False, weeks=12, seed=5)
    # the synthetic runs average ~185 bpm, which is easy only for a high maximum
    profile = AthleteProfile(
        hr_max=260.0, hr_rest=50.0, vdot=None, hr_zones={}, pace_zones={}
    )
    bests = progress.best_times(
        detail, streams, profile, progress.comparison_windows(END)
    )
    five = bests[5000.0]['now']
    assert five is not None
    assert five['maximal'] is False
    assert bests[21097.5]['now'] is None


def test_other_trends_are_read_per_window():
    detail, _ = _history(improve_bpm=0.0, longer_now=False, weeks=12, seed=6)
    acts = pd.DataFrame(
        {'start_time_local': detail['start_time_local'], 'vo2max': 44.0}
    )
    got = progress.other_trends(detail, acts, progress.comparison_windows(END))
    assert got['runs_per_week']['now'] == pytest.approx(3.0)
    assert got['garmin_vo2max']['now'] == 44.0
    assert got['long_run_decoupling']['now'] is None  # 40-minute runs are not long
    assert got['weekly_km']['12m'] is None


# --- the payload ---------------------------------------------------------------------


@pytest.fixture(scope='module')
def payload(confounded):
    detail, streams, _ = confounded
    acts = pd.DataFrame(
        {'start_time_local': detail['start_time_local'], 'vo2max': 44.0}
    )
    profile = AthleteProfile(
        hr_max=200.0, hr_rest=50.0, vdot=None, hr_zones={}, pace_zones={}
    )
    prog = progress.build_progress(detail, acts, None, streams, profile)
    terms = dashboard._Terms()
    return dashboard.to_json_safe(
        dashboard._progress({'progress': prog}, DEFAULTS, terms)
    ), terms


def test_every_summary_obeys_the_copy_rules(payload):
    out, _ = payload
    sentences = [c['summary'] for c in out['heart']['changes'].values()]
    sentences += [c['summary'] for c in out['form']['changes'].values()]
    for s in sentences:
        assert len(s.split()) <= DEFAULTS.dashboard_max_words, s
        assert not any(j.lower() in s.lower() for j in dashboard.BANNED_JARGON), s


def test_every_condition_tested_is_listed_with_its_verdict(payload):
    out, _ = payload
    listed = [c['key'] for c in out['heart']['conditions']]
    assert listed == list(progress.CONDITIONS)
    for c in out['heart']['conditions']:
        assert c['effect_label'] if c['verdict'] == 'kept' else c['text']


def test_every_number_travels_with_a_label_and_its_terms_are_in_the_glossary(payload):
    out, terms = payload
    for band in out['heart']['bands']:
        assert band['label'] != '—'
        for cell in band['windows'].values():
            if cell is not None:
                assert isinstance(cell['label'], str) and 'bpm' in cell['label']
    for row in out['others']['rows']:
        assert row['term'] in terms.keys
    assert {'hr_at_pace', 'cadence', 'best_effort'} <= terms.keys


def test_the_payload_is_reproducible(confounded):
    detail, streams, _ = confounded
    a = progress.build_progress(detail, pd.DataFrame(), None, streams, None)
    b = progress.build_progress(detail, pd.DataFrame(), None, streams, None)
    assert a.heart == b.heart


def test_slice_stats_matches_a_pandas_groupby():
    import numpy as np
    import pandas as pd

    from running_analysis.progress import _slice_stats

    rng = np.random.default_rng(3)
    n = 400
    slices = np.sort(rng.integers(0, 12, n)).astype(float)
    cols = {
        name: rng.normal(10, 2, n)
        for name in ('t', 'dist', 'alt', 'speed', 'hr', 'cad', 'gct', 'vo')
    }
    cols['t'] = np.arange(n, dtype=float)
    for name in ('alt', 'hr', 'gct'):
        cols[name][rng.random(n) < 0.2] = np.nan
    cols['vo'][slices == 3] = np.nan  # a slice with nothing at all
    got = pd.DataFrame(_slice_stats(slices, cols))
    g = pd.DataFrame({'slice': slices, **cols}).groupby('slice')
    want = pd.DataFrame(
        {
            'elapsed_s': g['t'].min(),
            'n': g['t'].size(),
            'span_s': g['t'].max() - g['t'].min(),
            'dist0': g['dist'].min(),
            'dist1': g['dist'].max(),
            'alt0': g['alt'].first(),
            'alt1': g['alt'].last(),
            'speed_mean': g['speed'].mean(),
            'speed_sd': g['speed'].std(),
            'hr': g['hr'].mean(),
            'cadence_spm': g['cad'].mean(),
            'gct_ms': g['gct'].mean(),
            'vo_mm': g['vo'].mean(),
        }
    ).reset_index(drop=True)
    pd.testing.assert_frame_equal(got, want, check_dtype=False, rtol=1e-12)
