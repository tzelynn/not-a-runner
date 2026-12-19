"""Human-facing value formatting (paces in min/km, durations, distances).

Every helper takes ``None``/NaN and renders the em dash placeholder, so report
builders can format a metric that was not scored without branching first.
"""

from __future__ import annotations

import math

MISSING = '—'


def _is_missing(value: float | None) -> bool:
    return value is None or (isinstance(value, float) and not math.isfinite(value))


def fmt_pace(sec_per_km: float | None, unit: bool = True) -> str:
    """Format a pace in seconds per km as ``m:ss/km``.

    Args:
        sec_per_km: Pace in seconds per kilometre.
        unit: Whether to append the ``/km`` suffix.

    Returns:
        e.g. ``'5:42/km'``, or the missing placeholder.
    """
    if _is_missing(sec_per_km) or sec_per_km <= 0:
        return MISSING
    total = int(round(sec_per_km))
    text = f'{total // 60}:{total % 60:02d}'
    return f'{text}/km' if unit else text


def fmt_pace_range(lo: float | None, hi: float | None) -> str:
    """Format a fast/slow pace pair as ``m:ss–m:ss/km``."""
    if _is_missing(lo) or _is_missing(hi):
        return MISSING
    return f'{fmt_pace(lo, unit=False)}–{fmt_pace(hi, unit=False)}/km'


def fmt_duration(seconds: float | None) -> str:
    """Format a duration as ``h:mm:ss`` (or ``m:ss`` under an hour)."""
    if _is_missing(seconds) or seconds < 0:
        return MISSING
    total = int(round(seconds))
    hours, rem = divmod(total, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f'{hours}:{minutes:02d}:{secs:02d}'
    return f'{minutes}:{secs:02d}'


def fmt_km(metres: float | None, digits: int = 2) -> str:
    """Format a distance in metres as kilometres."""
    if _is_missing(metres):
        return MISSING
    return f'{metres / 1000.0:.{digits}f}'


def fmt_planned_volume(
    volume_km: float | None, inactive: bool, away_label: str = 'away'
) -> str:
    """Format a planned week's distance, marking the weeks spent away.

    A week away entirely has no distance to print, so it prints as the label. A
    week only partly away still has kilometres in it, and they are the plan's
    own numbers: print them, marked, rather than hiding a planned week behind a
    word.
    """
    if _is_missing(volume_km):
        return MISSING
    if inactive and not volume_km:
        return away_label
    printed = fmt_km(volume_km * 1000.0, 0)
    return f'{printed} ({away_label})' if inactive else printed


def fmt_num(value: float | None, digits: int = 1) -> str:
    """Format a number to a fixed number of decimals.

    A value that rounds to zero prints as ``0`` rather than ``-0``.
    """
    if _is_missing(value):
        return MISSING
    if round(value, digits) == 0:
        value = 0.0
    return f'{value:.{digits}f}'


def fmt_signed(value: float | None, digits: int = 1, suffix: str = '') -> str:
    """Format a number with an explicit sign, for deltas.

    A value that rounds to zero has no direction, so it prints as ``0`` with
    no sign rather than ``-0`` or ``+0``.
    """
    if _is_missing(value):
        return MISSING
    if round(value, digits) == 0:
        return f'{0.0:.{digits}f}{suffix}'
    return f'{value:+.{digits}f}{suffix}'


def fmt_signed_duration(seconds: float | None) -> str:
    """Format a difference in time as ``+m:ss`` or ``-m:ss``."""
    if _is_missing(seconds):
        return MISSING
    size = fmt_duration(abs(seconds))
    if round(abs(seconds)) == 0:
        return size
    return f'{"+" if seconds > 0 else "-"}{size}'


def fmt_pct(value: float | None, digits: int = 0) -> str:
    """Format an already-percentage value with a ``%`` suffix.

    A value that rounds to zero prints as ``0%`` rather than ``-0%``.
    """
    if _is_missing(value):
        return MISSING
    if round(value, digits) == 0:
        value = 0.0
    return f'{value:.{digits}f}%'


def fmt_ordinal(value: float | None) -> str:
    """Format a rank as an English ordinal, e.g. ``'1st'``, ``'42nd'``.

    Args:
        value: The rank; rounded to the nearest integer.

    Returns:
        The ordinal, or the missing placeholder.
    """
    if _is_missing(value):
        return MISSING
    n = int(round(value))
    if 10 <= abs(n) % 100 <= 20:
        suffix = 'th'
    else:
        suffix = {1: 'st', 2: 'nd', 3: 'rd'}.get(abs(n) % 10, 'th')
    return f'{n}{suffix}'


def fmt_inline_label(label: str) -> str:
    """Lower-case a display name for mid-sentence use, preserving acronyms.

    Args:
        label: A metric's display name, e.g. ``'Max heart rate'`` or ``'VDOT'``.

    Returns:
        The name as it should read inside a sentence.
    """
    if not label:
        return label
    first = label.split(' ')[0]
    if len(first) > 1 and first.isupper():
        return label
    return label[0].lower() + label[1:]


def fmt_date(value: object) -> str:
    """Format a timestamp-ish value as ``YYYY-MM-DD``, best effort."""
    if value is None:
        return MISSING
    text = str(value)
    return text[:10] if len(text) >= 10 else text
