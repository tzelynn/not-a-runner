"""Plain-language readings of individual runs.

The per-run table can print GAP, EF, decoupling, TRIMP and a performance index
and still leave the athlete to work out what they mean together. This module
does that reading instead: for each run it names the session, says whether it
was executed well and why, places it against the athlete's own recent form, and
gives the one change that would improve the next one.

Nothing here recomputes a metric — every reading is derived from the run detail
frame and the athlete profile. A run whose stream cannot support the metrics
gets a neutral "not enough data" reading rather than an invented one, and every
threshold lives in ``AnalysisConfig``.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import pandas as pd

from . import formatting as fmt
from .athlete import AthleteProfile
from .config import DEFAULTS, AnalysisConfig
from .insights import CRITICAL, GOOD, NEUTRAL, WARNING

EASY = 'Easy'
LONG_EASY = 'Long easy'
STEADY = 'Steady'
HARD = 'Hard'
UNCLASSIFIED = 'Unclassified'

BETTER = 'better'
FLAT = 'in line'
WORSE = 'below'


@dataclass(frozen=True)
class RunReadout:
    """What one run says, in the athlete's language.

    Attributes:
        activity_id: The run this reads.
        session: ``Easy`` / ``Long easy`` / ``Steady`` / ``Hard``, or
            ``Unclassified`` when no heart-rate zone time was recorded.
        tier: ``good`` / ``warning`` / ``critical`` / ``neutral``, matching the
            insight tiers so the report colours them the same way.
        verdict: Short headline for the run, e.g. ``'Easy run done easy'``.
        summary: The run's primary text: one plain sentence of at most
            ``cfg.dashboard_max_words`` words, free of jargon, that the
            dashboard shows beside the verdict.
        detail: The longer reading behind it, with the numbers, including the
            comparison against recent form when there is one.
        advice: The single change that would improve the next run of this kind,
            or ``None`` when the run was executed well.
        topic: What the advice is about (an ``Insight.key`` where the same
            finding exists across runs, e.g. ``'easy_pace'``), so the
            dashboard can merge a run's advice with a matching insight.
        form_delta_pct: Performance index against the median of the preceding
            runs, in percent, or ``None`` when the run was not scored or there
            is no baseline yet.
        form_direction: ``better`` / ``in line`` / ``below``, or ``None``.
    """

    activity_id: str
    session: str
    tier: str
    verdict: str
    summary: str
    detail: str
    advice: str | None
    topic: str | None
    form_delta_pct: float | None
    form_direction: str | None


@dataclass(frozen=True)
class AdviceItem:
    """One recurring change, and how many recent runs asked for it.

    Attributes:
        verdict: The verdict the runs shared.
        runs: How many of the runs read carried it.
        advice: What to do about it.
        tier: The tier of the verdict, for the status colour.
        topic: The readings' shared ``RunReadout.topic``.
        activity_ids: The runs that asked for it, oldest first.
    """

    verdict: str
    runs: int
    advice: str
    tier: str
    topic: str | None = None
    activity_ids: tuple[str, ...] = ()


def _num(value) -> float | None:
    """Coerce a frame cell to a float, mapping NaN and blanks to ``None``."""
    if value is None:
        return None
    try:
        out = float(value)
    except TypeError, ValueError:
        return None
    return out if math.isfinite(out) else None


def _shares(row) -> dict[str, float] | None:
    """Fraction of zone-classified time that was easy / moderate / hard."""
    parts = {key: _num(row.get(f'{key}_s')) for key in ('easy', 'moderate', 'hard')}
    total = sum(v for v in parts.values() if v is not None)
    if total <= 0:
        return None
    return {key: (value or 0.0) / total for key, value in parts.items()}


def _over(hr: float | None, limit: float | None) -> bool | None:
    """Whether a heart rate is over the easy limit; ``None`` if unknown."""
    return None if hr is None or limit is None else hr > limit


def classify_session(
    row, cfg: AnalysisConfig = DEFAULTS, easy_limit: float | None = None
) -> str:
    """Name the kind of session a run was.

    Hard is a share of time at Z4 or above. Below that, a run is easy if the
    heart rate it settled at was: 80% easy is how a *week* should be split, and
    asking it of every run fails one whose heart rate sat a beat over the line.
    The time split decides only when there is no settled heart rate to read.

    Args:
        row: One row of the run detail frame (anything with ``.get``).
        cfg: Analysis configuration.
        easy_limit: ``AthleteProfile.easy_hr_limit``.

    Returns:
        One of ``Easy``, ``Long easy``, ``Steady``, ``Hard`` or
        ``Unclassified``.
    """
    shares = _shares(row)
    if shares is None:
        return UNCLASSIFIED
    if shares['hard'] >= cfg.readout_hard_share:
        return HARD
    over = _over(_num(row.get('settled_hr')), easy_limit)
    if over:
        return STEADY
    if over is False or shares['easy'] >= cfg.easy_share_target:
        duration = _num(row.get('duration_s')) or 0.0
        return LONG_EASY if duration >= cfg.long_run_min_s else EASY
    if shares['moderate'] >= cfg.grey_zone_share_warn:
        return STEADY
    return EASY


def _form(
    perf_index: float | None, baseline: list[float], cfg: AnalysisConfig
) -> tuple[float | None, str | None]:
    """Compare a run's performance index against the preceding runs' median."""
    if perf_index is None or len(baseline) < 3:
        return None, None
    window = baseline[-cfg.trend_window_runs :]
    median = float(pd.Series(window).median())
    if not math.isfinite(median) or median == 0:
        return None, None
    delta = (perf_index - median) / abs(median) * 100.0
    if abs(delta) < cfg.readout_form_delta_pct:
        return delta, FLAT
    return delta, (BETTER if delta > 0 else WORSE)


def _form_sentence(delta: float | None, direction: str | None, n: int) -> str:
    """One sentence placing a run against the athlete's own recent form."""
    if direction is None or delta is None:
        return ''
    if direction == FLAT:
        return (
            f' For the effort it cost, it sits in line with your last {n} runs '
            f'({delta:+.0f}%).'
        )
    if direction == BETTER:
        return (
            f' For the effort it cost, it was {abs(delta):.0f}% better than the '
            f'median of your last {n} runs — the same heart rate bought more '
            'speed.'
        )
    return (
        f' For the effort it cost, it was {abs(delta):.0f}% below the median of '
        f'your last {n} runs; one run is weather and sleep, but watch it if the '
        'next few read the same.'
    )


def _easy_reading(row, session, profile, cfg):
    """Verdict for an easy run.

    Its pace is not judged. Heart rate already said the run was easy, and the
    easy pace is itself read off heart rate, so a fast easy run is a good day.
    """
    shares = _shares(row) or {'easy': 0.0}
    ceiling = profile.easy_ceiling
    settled = _num(row.get('settled_hr'))
    late = _num(row.get('late_hr'))
    decoupling = _num(row.get('decoupling_pct'))
    duration = _num(row.get('duration_s')) or 0.0
    drifted = settled is not None and _over(late, profile.easy_hr_limit(cfg))
    # a climb in heart rate and a moderate fade are one finding, said once; a
    # large fade is about endurance and comes first
    faded_over = cfg.decoupling_threshold_pct * (2.0 if drifted else 1.0)
    if (
        duration >= cfg.long_run_min_s
        and decoupling is not None
        and decoupling > faded_over
    ):
        return (
            WARNING,
            'Faded over the second half',
            (
                f'Efficiency dropped {decoupling:.0f}% from the first half to '
                'the second.'
            ),
            (
                f'Efficiency dropped {decoupling:.1f}% from the first half to '
                f'the second, against the {cfg.decoupling_threshold_pct:.0f}% '
                'reference — the aerobic system was working past its steady '
                'state by the end.'
            ),
            (
                'Start the long run a zone slower, take carbohydrate from about '
                'an hour in, and build the distance in steps of roughly 10%.'
            ),
            'durability',
        )
    if drifted:
        faded = (
            f' Efficiency slipped {decoupling:.1f}% with it.'
            if decoupling is not None and decoupling > cfg.decoupling_threshold_pct
            else ''
        )
        return (
            NEUTRAL,
            'Easy, drifted high at the end',
            (
                f'Heart rate settled at {settled:.0f} bpm, then climbed to '
                f'{late:.0f} by the end.'
            ),
            (
                f'Heart rate settled at {settled:.0f} bpm, in line with your easy '
                f'ceiling of {ceiling:.0f}, and averaged {late:.0f} over the last '
                f'quarter.{faded} Some climb is normal in heat or on a longer run.'
            ),
            (
                f'Ease the pace as your heart rate climbs, to stay near '
                f'{ceiling:.0f} bpm to the end.'
            ),
            'easy_drift',
        )
    easy_pct = shares['easy'] * 100.0
    tail = (
        f' Decoupling of {decoupling:.1f}% says the effort held to the end.'
        if decoupling is not None
        else ''
    )
    label = 'long run' if session == LONG_EASY else 'easy run'
    if settled is not None and ceiling is not None:
        summary = (
            f'Heart rate settled at {settled:.0f} bpm; your easy ceiling is '
            f'{ceiling:.0f}.'
        )
        text = (
            f'{summary} {easy_pct:.0f}% of the time was under it, warm-up '
            f'included.{tail}'
        )
    else:
        summary = f'{easy_pct:.0f}% of the run stayed easy.'
        text = f'{easy_pct:.0f}% of the time stayed below the moderate zone.{tail}'
    return (
        GOOD,
        f'Aerobic {label} done properly',
        summary,
        text,
        None,
        None,
    )


def _steady_reading(row, profile, cfg):
    """Verdict for a run that lived in the moderate grey zone."""
    shares = _shares(row) or {'moderate': 0.0}
    threshold = (profile.pace_zones or {}).get('T')
    settled = _num(row.get('settled_hr'))
    ceiling = profile.easy_ceiling
    under = f' (under {ceiling:.0f} bpm)' if ceiling is not None else ''
    where = (
        f' Heart rate settled at {settled:.0f} bpm, above your easy ceiling of '
        f'{ceiling:.0f}.'
        if settled is not None and ceiling is not None
        else ''
    )
    target = (
        f' either slow it into Z1–Z2{under}, or commit and run it as a threshold block '
        f'at {fmt.fmt_pace_range(*threshold)}'
        if threshold
        else f' either slow it into Z1–Z2{under}, or commit and run it at threshold '
        'pace'
    )
    return (
        WARNING,
        'Stuck in the moderate middle',
        (
            f'{shares["moderate"] * 100:.0f}% of the run sat in the moderate '
            'zone: too hard to be easy, too easy to be hard.'
        ),
        (
            f'{shares["moderate"] * 100:.0f}% of the time sat in Z3 — hard '
            'enough to cost recovery, easy enough to miss both the aerobic '
            'adaptation of an easy run and the threshold stimulus of a hard '
            f'one.{where}'
        ),
        f'Pick a side on this session:{target}.',
        'intensity',
    )


def _hard_reading(row, cfg):
    """Verdict for a session with a real share of time at Z4 or above."""
    shares = _shares(row) or {'hard': 0.0}
    decoupling = _num(row.get('decoupling_pct'))
    pacing = row.get('pacing')
    hard_pct = shares['hard'] * 100.0
    if shares['hard'] >= cfg.readout_all_hard_share:
        return (
            WARNING,
            'Hard from start to finish',
            f'{hard_pct:.0f}% of the run was hard, with no easy part around it.',
            (
                f'{hard_pct:.0f}% of the run sat at Z4–Z5. That is not a session '
                'with hard work in it, it is a run that was hard throughout — it '
                'costs the recovery of a quality day without the concentrated '
                'stimulus that earns it.'
            ),
            (
                'Frame the hard work: easy warm-up, a defined block at the target '
                'effort, easy cool-down. The easy parts are what make the hard '
                'part repeatable.'
            ),
            'hard_framing',
        )
    if pacing == 'positive':
        return (
            WARNING,
            'Quality session faded in the second half',
            'The second half was slower than the first: it started too fast.',
            (
                f'{hard_pct:.0f}% of the time was at Z4–Z5, but the second half '
                'was slower than the first: the session started faster than it '
                'could be held.'
            ),
            (
                'Start the next one 10–15 s/km slower than felt right. A session '
                'you finish at the same pace you began is worth more than a fast '
                'first rep.'
            ),
            'pacing',
        )
    if decoupling is not None and decoupling > cfg.decoupling_threshold_pct * 2:
        return (
            NEUTRAL,
            'Hard session, efficiency drifted',
            (
                f'{hard_pct:.0f}% of the run was hard; heart rate crept up, as it '
                'does in intervals.'
            ),
            (
                f'{hard_pct:.0f}% of the time at Z4–Z5 with {decoupling:.1f}% '
                'decoupling. Intervals decouple by design, so read this as the '
                'cost of the session rather than as a fault in it.'
            ),
            None,
            None,
        )
    return (
        GOOD,
        'Quality session held together',
        f'{hard_pct:.0f}% of the run was hard, and the pace held to the end.',
        (
            f'{hard_pct:.0f}% of the time was at Z4–Z5 and the pace held across '
            'both halves — the session did the job it was there for.'
        ),
        None,
        None,
    )


def _unclassified_reading():
    """Verdict for a run with no heart-rate zone time to read."""
    return (
        NEUTRAL,
        'Not enough data to read this run',
        'No heart-rate data was recorded, so this run could not be read.',
        (
            'No heart-rate zone time was recorded, so the effort cannot be '
            'classified and the run is left out of the intensity totals.'
        ),
        'Wear the heart-rate strap or watch for this kind of run to score it.',
        'hr_data',
    )


def run_readouts(
    detail: pd.DataFrame,
    profile: AthleteProfile,
    cfg: AnalysisConfig = DEFAULTS,
) -> list[RunReadout]:
    """Read every run in the detail frame in plain language.

    Args:
        detail: Per-run detail frame from ``runs.run_detail_table``, in
            chronological order.
        profile: Athlete profile; supplies the pace zones the easy-day and
            threshold advice is written against.
        cfg: Analysis configuration.

    Returns:
        One ``RunReadout`` per row, in frame order. Empty for an empty frame.
    """
    if detail is None or detail.empty:
        return []
    out: list[RunReadout] = []
    baseline: list[float] = []
    for _, row in detail.iterrows():
        session = classify_session(row, cfg, profile.easy_hr_limit(cfg))
        if session == UNCLASSIFIED:
            reading = _unclassified_reading()
        elif session == HARD:
            reading = _hard_reading(row, cfg)
        elif session == STEADY:
            reading = _steady_reading(row, profile, cfg)
        else:
            reading = _easy_reading(row, session, profile, cfg)
        tier, verdict, summary, text, advice, topic = reading
        perf = _num(row.get('perf_index'))
        delta, direction = _form(perf, baseline, cfg)
        text += _form_sentence(
            delta, direction, min(len(baseline), cfg.trend_window_runs)
        )
        if perf is not None:
            baseline.append(perf)
        out.append(
            RunReadout(
                activity_id=str(row.get('activity_id')),
                session=session,
                tier=tier,
                verdict=verdict,
                summary=summary,
                detail=text,
                advice=advice,
                topic=topic,
                form_delta_pct=delta,
                form_direction=direction,
            )
        )
    return out


def advice_summary(readouts: list[RunReadout]) -> list[AdviceItem]:
    """Collapse the per-run advice into the changes worth making.

    Args:
        readouts: The readings to summarise, typically the recent window.

    Returns:
        One ``AdviceItem`` per distinct verdict that carried advice, most
        frequent first, ties broken by first appearance. Empty when every run
        in the window was executed well.
    """
    order: list[str] = []
    seen: dict[str, AdviceItem] = {}
    for item in readouts:
        if not item.advice:
            continue
        if item.verdict not in seen:
            order.append(item.verdict)
            seen[item.verdict] = AdviceItem(
                item.verdict, 0, item.advice, item.tier, item.topic
            )
        current = seen[item.verdict]
        seen[item.verdict] = AdviceItem(
            current.verdict,
            current.runs + 1,
            current.advice,
            CRITICAL if CRITICAL in (current.tier, item.tier) else current.tier,
            current.topic,
            (*current.activity_ids, item.activity_id),
        )
    return sorted(
        (seen[v] for v in order),
        key=lambda a: (-a.runs, order.index(a.verdict)),
    )
