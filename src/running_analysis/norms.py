"""Published population reference distributions, by age band and sex.

This is the only place the analysis compares the athlete to anyone else. Each
table is a published percentile distribution for one metric, keyed by sex and
age decade, and carries its own citation and its own cohort caveat — the
reference groups are general adults, not runners, and saying so is part of the
number.

The hard rule here is the same one the metric modules follow: a comparison the
literature cannot support is omitted, never invented. Most training metrics in
this report (performance index, efficiency factor, TRIMP, ACWR, decoupling)
have no published population distribution at all, so they get an interpretation
range in ``glossary`` and no percentile here.

Citations:
    VO2max — Kaminsky LA, Arena R, Myers J. "Reference Standards for
    Cardiorespiratory Fitness Measured With Cardiopulmonary Exercise Testing:
    Data From the Fitness Registry and the Importance of Exercise National
    Database (FRIEND)." Mayo Clin Proc 2015;90(11):1515-1523. Treadmill,
    maximal CPET, healthy US adults.

    Max heart rate — Tanaka H, Monahan KD, Seals DR. "Age-predicted maximal
    heart rate revisited." J Am Coll Cardiol 2001;37(1):153-156. Regression
    ``208 - 0.7 x age`` pooled over 351 studies (n=18,712); no sex difference
    reported. Between-subject SD around the line is about 10 bpm, from which
    the percentiles below are modelled.

    Resting heart rate — Quer G, Gouda P, Galarnyk M, Topol EJ, Steinhubl SR.
    "Inter- and intraindividual variability in daily resting heart rate and its
    associations with age, sex, sleep, BMI, and time of year." PLOS ONE
    2020;15(2):e0227709. 92,457 adults, wrist tracker, ~33M daily values;
    central 95% of individual means 50-80 bpm (men) and 53-82 bpm (women). The
    source publishes no age-decade breakdown, so this norm is sex-specific
    only and its cohort label says as much.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import formatting as fmt
from .config import DEFAULTS, AnalysisConfig
from .glossary import TERMS

PCT_LEVELS: tuple[int, ...] = (10, 25, 50, 75, 90)

# Standard-normal quantiles for PCT_LEVELS, used to expand a published
# mean/SD into the same percentile shape as a tabulated distribution.
_Z = {10: -1.2816, 25: -0.6745, 50: 0.0, 75: 0.6745, 90: 1.2816}

AGE_BANDS: tuple[tuple[int, int], ...] = (
    (20, 29),
    (30, 39),
    (40, 49),
    (50, 59),
    (60, 69),
    (70, 79),
)

# Kaminsky 2015 (FRIEND), treadmill VO2max in ml/kg/min, ordered as PCT_LEVELS.
VO2MAX_TREADMILL: dict[tuple[str, tuple[int, int]], tuple[float, ...]] = {
    ('M', (20, 29)): (32.1, 40.1, 48.0, 55.2, 61.8),
    ('M', (30, 39)): (30.2, 35.9, 42.4, 49.2, 56.5),
    ('M', (40, 49)): (26.8, 31.9, 37.8, 45.0, 52.1),
    ('M', (50, 59)): (22.8, 27.1, 32.6, 39.7, 45.6),
    ('M', (60, 69)): (19.8, 23.7, 28.2, 34.5, 40.3),
    ('M', (70, 79)): (17.1, 20.4, 24.4, 30.4, 36.6),
    ('F', (20, 29)): (23.9, 30.5, 37.6, 44.7, 51.3),
    ('F', (30, 39)): (20.9, 25.3, 30.2, 36.1, 41.4),
    ('F', (40, 49)): (18.8, 22.1, 26.7, 32.4, 38.4),
    ('F', (50, 59)): (17.3, 19.9, 23.4, 27.6, 32.0),
    ('F', (60, 69)): (14.6, 17.2, 20.0, 23.8, 27.0),
    ('F', (70, 79)): (13.6, 15.6, 18.3, 20.8, 23.1),
}

# Tanaka 2001: HRmax = TANAKA_INTERCEPT - TANAKA_SLOPE * age, SD about the line.
TANAKA_INTERCEPT = 208.0
TANAKA_SLOPE = 0.7
TANAKA_SD_BPM = 10.0

# Quer 2020: central 95% of individual mean daily resting HR, by sex.
RESTING_HR_CI95: dict[str, tuple[float, float]] = {
    'M': (50.0, 80.0),
    'F': (53.0, 82.0),
}


@dataclass(frozen=True)
class Norm:
    """One published reference distribution.

    Attributes:
        metric: Glossary key of the metric being compared.
        cohort: Who the distribution describes, in words the athlete can read.
        percentiles: Percentile level -> value, ascending in value.
        better: Which direction is the fitter one — ``'higher'``, ``'lower'``,
            or ``'neither'`` for a metric that is individual variation rather
            than fitness (max heart rate), where the placement is positional
            only.
        source: Citation for the distribution.
        caveat: Why the comparison is approximate. Always shown with the number.
        modelled: ``True`` when percentiles were expanded from a published
            mean/SD rather than read from a published percentile table.
        age_banded: ``True`` when the distribution is specific to the athlete's
            age, so it is only available once ``cfg.age`` is set.
    """

    metric: str
    cohort: str
    percentiles: dict[int, float]
    better: str
    source: str
    caveat: str
    modelled: bool = False
    age_banded: bool = False


@dataclass(frozen=True)
class Comparison:
    """The athlete's value placed in a reference distribution.

    Attributes:
        metric: Glossary key of the metric.
        label: Display name of the metric.
        unit: Unit of the value, or ``None``.
        value: The athlete's value.
        norm: The reference distribution it was placed in.
        percentile: Position in the population distribution, 1-99.
        favourable_percentile: ``percentile``, flipped for lower-is-better
            metrics, so a larger number always means "fitter". Equal to
            ``percentile`` when the metric has no fitter direction.
        extrapolated: ``True`` when the value falls outside the published
            percentile range, so its exact placement is an extrapolation.
        summary: One-line reading of the placement.
    """

    metric: str
    label: str
    unit: str | None
    value: float
    norm: Norm
    percentile: float
    favourable_percentile: float
    extrapolated: bool
    summary: str


def normalize_sex(sex: str | None) -> str | None:
    """Normalise a sex string to ``'M'``/``'F'``.

    Args:
        sex: Free-form sex value from the config, e.g. ``'f'`` or ``'female'``.

    Returns:
        ``'M'``, ``'F'``, or ``None`` if it cannot be read.
    """
    if not sex:
        return None
    first = str(sex).strip().upper()[:1]
    return first if first in ('M', 'F') else None


def age_band(age: int | None) -> tuple[int, int] | None:
    """Return the reference age decade containing ``age``.

    Args:
        age: Age in years, or ``None``.

    Returns:
        The ``(low, high)`` band, or ``None`` outside the published 20-79 range.
    """
    if age is None:
        return None
    for lo, hi in AGE_BANDS:
        if lo <= age <= hi:
            return (lo, hi)
    return None


def band_label(band: tuple[int, int]) -> str:
    """Format an age band as ``'40-49'`` with an en dash.

    Args:
        band: The ``(low, high)`` band.

    Returns:
        Display text for the band.
    """
    return f'{band[0]}–{band[1]}'


def _from_mean_sd(mean: float, sd: float) -> dict[int, float]:
    return {level: mean + _Z[level] * sd for level in PCT_LEVELS}


def vo2max_norm(cfg: AnalysisConfig = DEFAULTS) -> Norm | None:
    """Build the VO2max reference distribution for the configured athlete.

    Args:
        cfg: Analysis configuration; reads ``age`` and ``sex``.

    Returns:
        The ``Norm``, or ``None`` when age or sex is unknown or out of range.
    """
    sex = normalize_sex(cfg.sex)
    band = age_band(cfg.age)
    if sex is None or band is None:
        return None
    values = VO2MAX_TREADMILL.get((sex, band))
    if values is None:
        return None
    who = 'men' if sex == 'M' else 'women'
    return Norm(
        metric='vdot',
        cohort=f'{who} aged {band_label(band)}',
        percentiles=dict(zip(PCT_LEVELS, values, strict=True)),
        better='higher',
        source='Kaminsky et al. 2015 (FRIEND registry), Mayo Clin Proc 90(11).',
        caveat=(
            'The reference group is healthy adults given a maximal treadmill '
            'test, not runners, so a trained runner should expect to sit high '
            'in it. Your VDOT is derived from a best effort and includes '
            'running economy, so it is a close cousin of a measured VO2max '
            'rather than the same quantity.'
        ),
        age_banded=True,
    )


def hr_max_norm(cfg: AnalysisConfig = DEFAULTS) -> Norm | None:
    """Build the age-predicted max heart rate distribution.

    Args:
        cfg: Analysis configuration; reads ``age``.

    Returns:
        The ``Norm``, or ``None`` when age is unknown.
    """
    if cfg.age is None:
        return None
    mean = TANAKA_INTERCEPT - TANAKA_SLOPE * float(cfg.age)
    return Norm(
        metric='hr_max',
        cohort=f'adults aged {cfg.age}',
        percentiles=_from_mean_sd(mean, TANAKA_SD_BPM),
        better='neither',
        source='Tanaka et al. 2001, J Am Coll Cardiol 37(1):153-6.',
        caveat=(
            'Tanaka reports no sex difference, so this band is age-only. A high '
            'or low max heart rate is not fitness — it is individual variation, '
            'and it matters here only because every zone is cut from it. Your '
            'figure is the highest rate actually observed, which sits below '
            'your true maximum unless you have run an all-out effort.'
        ),
        modelled=True,
        age_banded=True,
    )


def resting_hr_norm(cfg: AnalysisConfig = DEFAULTS) -> Norm | None:
    """Build the resting heart rate distribution for the configured sex.

    Args:
        cfg: Analysis configuration; reads ``sex``.

    Returns:
        The ``Norm``, or ``None`` when sex is unknown.
    """
    sex = normalize_sex(cfg.sex)
    if sex is None:
        return None
    lo, hi = RESTING_HR_CI95[sex]
    mean = (lo + hi) / 2.0
    sd = (hi - lo) / (2.0 * 1.96)
    who = 'men' if sex == 'M' else 'women'
    return Norm(
        metric='hr_rest',
        cohort=f'{who} of all ages',
        percentiles=_from_mean_sd(mean, sd),
        better='lower',
        source='Quer et al. 2020, PLOS ONE 15(2):e0227709 (n=92,457).',
        caveat=(
            'The source publishes no age breakdown, so this band is '
            'sex-specific only. It describes wrist-tracker wearers generally, '
            'not runners. This report takes your resting rate as the 5th '
            'percentile of your daily readings rather than the average, so it '
            'sits a few bpm low and the placement flatters you slightly.'
        ),
        modelled=True,
    )


def percentile_of(value: float, norm: Norm) -> float:
    """Locate ``value`` in a reference distribution.

    Interpolates linearly between the tabulated percentiles and extrapolates
    beyond the outermost pair with that pair's slope, clamped to 1-99 — the
    tails of these tables are not published and should not be implied.

    Args:
        value: The athlete's value.
        norm: The reference distribution.

    Returns:
        The population percentile, 1-99.
    """
    points = sorted((v, float(p)) for p, v in norm.percentiles.items())
    if value <= points[0][0]:
        lo, hi = points[0], points[1]
    elif value >= points[-1][0]:
        lo, hi = points[-2], points[-1]
    else:
        lo, hi = next(
            (a, b)
            for a, b in zip(points, points[1:], strict=False)
            if a[0] <= value <= b[0]
        )
    span = hi[0] - lo[0]
    if span == 0:
        return lo[1]
    pct = lo[1] + (value - lo[0]) / span * (hi[1] - lo[1])
    return min(99.0, max(1.0, pct))


def compare(value: float | None, norm: Norm | None) -> Comparison | None:
    """Place a value in a reference distribution, if both are available.

    Args:
        value: The athlete's value, or ``None`` when the metric was not scored.
        norm: The reference distribution, or ``None`` when it cannot be built.

    Returns:
        The ``Comparison``, or ``None`` if either input is missing.
    """
    if value is None or norm is None:
        return None
    term = TERMS.get(norm.metric)
    value = float(value)
    pct = percentile_of(value, norm)
    tabulated = sorted(norm.percentiles.values())
    extrapolated = value < tabulated[0] or value > tabulated[-1]
    favourable = 100.0 - pct if norm.better == 'lower' else pct
    share = 100.0 - pct if norm.better == 'lower' else pct
    direction = 'lower' if norm.better == 'lower' else 'higher'
    summary = (
        f'at the {fmt.fmt_ordinal(pct)} percentile of {norm.cohort} — '
        f'{direction} than {share:.0f}% of them'
    )
    if extrapolated:
        levels = sorted(norm.percentiles)
        summary += (
            f', beyond the published {levels[0]}th–{levels[-1]}th percentile '
            'range, so the exact figure is an extrapolation'
        )
    return Comparison(
        metric=norm.metric,
        label=term.name if term else norm.metric,
        unit=term.unit if term else None,
        value=value,
        norm=norm,
        percentile=pct,
        favourable_percentile=favourable,
        extrapolated=extrapolated,
        summary=summary,
    )


def placement_verdict(comparison: Comparison) -> str:
    """Say which way is better for a comparison, and where that leaves it.

    The bare percentile is ambiguous: a 20th-percentile resting heart rate is
    good news and a 20th-percentile VO2max is not. This spells the direction
    out next to the number rather than leaving the reader to infer it.

    Args:
        comparison: The placement to describe.

    Returns:
        One sentence naming the better direction and the favourable share.
    """
    better = comparison.norm.better
    label = fmt.fmt_inline_label(comparison.label)
    if better not in ('higher', 'lower'):
        return (
            f'Neither direction is better here — {label} is individual '
            'variation rather than fitness, so this is a placement, not a '
            'ranking.'
        )
    return (
        f'{better.capitalize()} is better for {label}, so this reading is more '
        f'favourable than {comparison.favourable_percentile:.0f}% of that group.'
    )


def profile_comparisons(profile, cfg: AnalysisConfig = DEFAULTS) -> list[Comparison]:
    """Compare every profile metric that has a published distribution.

    Args:
        profile: The ``AthleteProfile`` for the athlete.
        cfg: Analysis configuration; reads ``age`` and ``sex``.

    Returns:
        The comparisons that could be built, in report order. Empty when age
        and sex are unknown or nothing was scored.
    """
    pairs = (
        (getattr(profile, 'vdot', None), vo2max_norm(cfg)),
        (getattr(profile, 'hr_max', None), hr_max_norm(cfg)),
        (getattr(profile, 'hr_rest', None), resting_hr_norm(cfg)),
    )
    return [c for c in (compare(v, n) for v, n in pairs) if c is not None]


def unbenchmarked_metrics() -> list[str]:
    """Glossary keys of reported metrics with no published distribution.

    Returns:
        The keys the report should show an interpretation range for instead of
        a percentile.
    """
    return [
        'perf_index',
        'ef',
        'trimp',
        'acwr',
        'decoupling',
        # Age-graded race tables exist, but none is shipped here, so a
        # predicted time gets the glossary's interpretation rather than an
        # invented placement.
        'race_prediction',
    ]
