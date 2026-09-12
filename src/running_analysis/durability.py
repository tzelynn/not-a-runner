"""Durability and race readiness — the two things a pace model cannot see.

The determinants of endurance performance are not constant during a race. After
120 minutes of running, well-trained marathon runners lose 7.1% of VO2peak and
6.6% of their speed at lactate threshold, and their running economy worsens by
5.8% — with an individual range of 0-16% (Zanini, Folland & Blagrove 2025). In
recreational runners, 90 minutes of *easy* running costs 5.3 +/- 6.4% of
lactate-threshold speed (Nuuttila et al. 2024): note that the spread is as large
as the mean. Jones 2024 argues this "physiological resilience" is an independent
determinant of endurance performance alongside VO2max, threshold and economy.

None of Daniels, Riegel, critical speed or the endurance profile knows about it.

**The derate is a deviation, not an absolute.** Daniels' tables, Riegel's
exponent and Tanda's regression are all fitted to race results, so the typical
athlete's durability decline is already inside them. Subtracting the full
published decline on top would count it twice. What is *not* inside them is this
athlete's departure from typical, and that is what is priced here — signed, so a
durable athlete earns a small speed-up rather than only a penalty.

Readiness is the second blind spot. Weekly training mileage predicts race time
over and above any pace model: adding it to Riegel cut mean squared error from
380.7 to 227.6 min^2 across 2,303 recreational runners (Vickers & Vertosick
2016). Training volume under 40 km/week, and a longest endurance run under 25 km
of a marathon, are each associated with a slower finish (van Poppel et al.).

Sources: Zanini, Folland & Blagrove, Scand J Med Sci Sports 35(5):e70076, 2025;
Nuuttila et al., Eur J Appl Physiol 125(3):697-705, 2024; Jones, J Physiol
602(17):4113-4128, 2024; Vickers & Vertosick, BMC Sports Sci Med Rehabil 8:26,
2016; van Poppel et al., training volume and longest endurance run vs
(half-)marathon performance, PMC7496388.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .config import DEFAULTS, AnalysisConfig

_DURABILITY_SOURCE = (
    'Zanini, Folland & Blagrove, Scand J Med Sci Sports 35(5):e70076, 2025; '
    'Nuuttila et al., Eur J Appl Physiol 125(3):697-705, 2024; Jones, '
    'J Physiol 602(17):4113-4128, 2024. Decoupling reference: Friel.'
)
_READINESS_SOURCE = (
    'Vickers & Vertosick, BMC Sports Sci Med Rehabil 8:26, 2016; van Poppel '
    'et al., training volume and longest endurance run vs performance, '
    'PMC7496388.'
)


@dataclass(frozen=True)
class Durability:
    """How well this athlete's engine holds up over a long effort.

    Attributes:
        decoupling_pct: Median heart-rate/speed decoupling over the athlete's
            long runs, or ``None`` when there were too few to measure.
        excess_pct: Points of decoupling above the published good reading.
            Negative for an athlete who holds together better than that.
        n_long_runs: Long runs the median was taken over.
        longest_s: Longest run in the window, in seconds.
        confidence: ``measured`` or ``unmeasured``.
        source: Citation.
    """

    decoupling_pct: float | None
    excess_pct: float | None
    n_long_runs: int
    longest_s: float | None
    confidence: str
    source: str = _DURABILITY_SOURCE


@dataclass(frozen=True)
class Readiness:
    """Whether the training behind the race is long enough for the distance.

    Attributes:
        weekly_km: Mean weekly distance over the weeks leading into the race —
            the training the race is run off, which for a plan that has not
            been run yet is the planned volume, not the athlete's current one.
        longest_run_km: Longest single run behind the race, on the same basis.
        race_km: The race distance, for the long-run comparison.
        shortfalls: One plain sentence per thing that falls short.
        penalty_pct: Total percentage added to the predicted time.
        source: Citation.
    """

    weekly_km: float | None
    longest_run_km: float | None
    race_km: float
    shortfalls: list[str] = field(default_factory=list)
    penalty_pct: float = 0.0
    source: str = _READINESS_SOURCE


@dataclass(frozen=True)
class Derate:
    """The total adjustment applied to a prediction, and its parts.

    Attributes:
        total_pct: Percentage added to the predicted time. Negative speeds it up.
        durability_pct: The durability component.
        readiness_pct: The readiness component.
        capped: Whether the total hit ``cfg.race_derate_cap_pct``.
        reasons: One sentence per component that moved the number.
    """

    total_pct: float
    durability_pct: float
    readiness_pct: float
    capped: bool
    reasons: list[str] = field(default_factory=list)

    @property
    def factor(self) -> float:
        """Multiplier to apply to a predicted time."""
        return 1.0 + self.total_pct / 100.0


def measure_durability(
    detail: pd.DataFrame | None, cfg: AnalysisConfig = DEFAULTS
) -> Durability:
    """Read the athlete's fatigue resistance off their own long runs.

    Decoupling is only meaningful on a long steady effort — the same rule
    ``cfg.long_run_min_s`` already encodes elsewhere — so short runs are not
    counted, however many of them there are. The median is taken rather than
    the mean: one badly paced long run is a pacing fact, not a durability one.

    Args:
        detail: A ``runs.run_detail_table`` frame, or ``None``.
        cfg: Analysis configuration.

    Returns:
        A ``Durability``. Never ``None``: with too few long runs it reports
        ``unmeasured`` rather than guessing a value.
    """
    if detail is None or detail.empty:
        return Durability(None, None, 0, None, 'unmeasured')
    if not {'duration_s', 'decoupling_pct'} <= set(detail.columns):
        return Durability(None, None, 0, None, 'unmeasured')

    durations = pd.to_numeric(detail['duration_s'], errors='coerce')
    decoupling = pd.to_numeric(detail['decoupling_pct'], errors='coerce')
    keep = durations.notna() & decoupling.notna() & (durations >= cfg.long_run_min_s)
    values = decoupling[keep].to_numpy(dtype=float)
    longest = float(durations[keep].max()) if keep.any() else None

    if len(values) < cfg.durability_min_runs:
        return Durability(None, None, int(len(values)), longest, 'unmeasured')

    median = float(np.median(values))
    return Durability(
        decoupling_pct=median,
        excess_pct=median - cfg.decoupling_threshold_pct,
        n_long_runs=int(len(values)),
        longest_s=longest,
        confidence='measured',
    )


def assess_readiness(
    distance_m: float,
    weekly_km: float | None,
    longest_run_km: float | None,
    cfg: AnalysisConfig = DEFAULTS,
) -> Readiness:
    """Price the training volume behind the race against the distance.

    Below ``cfg.ready_min_race_s`` of racing there is no penalty at all: a 10k
    is limited by what the athlete can hold, not by how far they have run in
    training. The two shortfalls scale with how far short they fall and are
    each capped, so a runner starting from nothing is not told they will
    finish in twice the time.

    Args:
        distance_m: Race distance.
        weekly_km: Mean weekly distance over the weeks into the race, or
            ``None``. The caller chooses the window; it is the volume behind
            the race being predicted, not necessarily the volume run so far.
        longest_run_km: Longest single run behind the race, or ``None``.
        cfg: Analysis configuration.

    Returns:
        A ``Readiness`` carrying the penalty and the sentences behind it.
    """
    race_km = float(distance_m) / 1000.0
    out = Readiness(weekly_km, longest_run_km, race_km)
    if not _long_enough_to_matter(distance_m, cfg):
        return out

    shortfalls: list[str] = []
    penalty = 0.0

    short_volume = weekly_km is not None and 0 < weekly_km < cfg.ready_weekly_km_floor
    if short_volume:
        deficit = 1.0 - weekly_km / cfg.ready_weekly_km_floor
        cost = min(cfg.ready_max_penalty_pct, cfg.ready_max_penalty_pct * deficit)
        penalty += cost
        shortfalls.append(
            f'The eight weeks into the race average {weekly_km:.0f} km a week. '
            f'Below {cfg.ready_weekly_km_floor:.0f} km is associated with a '
            f'slower finish independently of how fast you can run, and costs '
            f'about {cost:.1f}% here.'
        )

    needed_km = cfg.ready_long_run_share * race_km
    short_long_run = longest_run_km is not None and 0 < longest_run_km < needed_km
    if short_long_run:
        deficit = 1.0 - longest_run_km / needed_km
        cost = min(cfg.ready_max_penalty_pct, cfg.ready_max_penalty_pct * deficit)
        penalty += cost
        shortfalls.append(
            f'The longest run behind it is {longest_run_km:.0f} km, against '
            f'the {needed_km:.0f} km that is {cfg.ready_long_run_share:.0%} of '
            f'the race. Costs about {cost:.1f}% here.'
        )

    return Readiness(weekly_km, longest_run_km, race_km, shortfalls, penalty)


def derate(
    race_time_s: float | None,
    durability: Durability | None,
    readiness: Readiness | None,
    cfg: AnalysisConfig = DEFAULTS,
) -> Derate:
    """Combine the durability deviation and the readiness penalty.

    The durability component scales with race duration between
    ``cfg.durability_t0_s`` and ``cfg.durability_ref_s`` and is held flat above
    it. The published declines were measured at 90 and 120 minutes; nothing in
    the literature supports extrapolating them out to a six-hour race, so the
    120-minute figure is where the ramp stops.

    Args:
        race_time_s: The predicted time the derate applies to, in seconds.
        durability: A ``measure_durability`` result, or ``None``.
        readiness: An ``assess_readiness`` result, or ``None``.
        cfg: Analysis configuration.

    Returns:
        A ``Derate``. Zero in every component that could not be measured.
    """
    reasons: list[str] = []
    durability_pct = 0.0

    if (
        race_time_s is not None
        and np.isfinite(race_time_s)
        and durability is not None
        and durability.excess_pct is not None
    ):
        scale = _duration_scale(race_time_s, cfg)
        raw = cfg.durability_gain * durability.excess_pct * scale
        durability_pct = float(
            np.clip(raw, -cfg.durability_max_pct, cfg.durability_max_pct)
        )
        if abs(durability_pct) >= 0.05:
            word = 'drift' if durability_pct > 0 else 'hold together'
            reasons.append(
                f'Your long runs {word} at {durability.decoupling_pct:.1f}% '
                f'decoupling against a good reading of '
                f'{cfg.decoupling_threshold_pct:.0f}%, which over a race this '
                f'long is worth {durability_pct:+.1f}%.'
            )

    readiness_pct = float(readiness.penalty_pct) if readiness else 0.0
    if readiness is not None:
        reasons += list(readiness.shortfalls)

    total = durability_pct + readiness_pct
    capped = abs(total) > cfg.race_derate_cap_pct
    if capped:
        total = float(np.clip(total, -cfg.race_derate_cap_pct, cfg.race_derate_cap_pct))
        reasons.append(
            f'The total adjustment was capped at {cfg.race_derate_cap_pct:.0f}%. '
            'Beyond that the models are being asked to describe a runner they '
            'were not fitted on.'
        )
    return Derate(
        total_pct=float(total),
        durability_pct=durability_pct,
        readiness_pct=readiness_pct,
        capped=capped,
        reasons=reasons,
    )


def longest_run_km(detail: pd.DataFrame | None, days: float = 84.0) -> float | None:
    """Longest single run in the last ``days`` of the detail frame, in km."""
    if detail is None or detail.empty:
        return None
    if not {'distance_m', 'start_time_local'} <= set(detail.columns):
        return None
    times = pd.to_datetime(detail['start_time_local'], errors='coerce')
    distances = pd.to_numeric(detail['distance_m'], errors='coerce')
    keep = times.notna() & distances.notna()
    if not keep.any():
        return None
    cutoff = times[keep].max() - pd.Timedelta(days, unit='D')
    recent = distances[keep & (times >= cutoff)]
    return float(recent.max()) / 1000.0 if len(recent) else None


def _long_enough_to_matter(distance_m: float, cfg: AnalysisConfig) -> bool:
    """Whether a race of this distance is long enough for volume to bind.

    Judged on distance rather than predicted time so the answer does not move
    with the prediction it is about to adjust. 12 km/h is a round recreational
    pace, used only to turn the configured duration floor into a distance.
    """
    return float(distance_m) >= cfg.ready_min_race_s * (12000.0 / 3600.0)


def _duration_scale(race_time_s: float, cfg: AnalysisConfig) -> float:
    """0 below the durability floor, 1 at the reference duration and above."""
    span = cfg.durability_ref_s - cfg.durability_t0_s
    if span <= 0:
        return 1.0 if race_time_s >= cfg.durability_ref_s else 0.0
    return float(np.clip((race_time_s - cfg.durability_t0_s) / span, 0.0, 1.0))
