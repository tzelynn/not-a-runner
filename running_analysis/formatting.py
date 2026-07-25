"""Duration and pace formatting shared by the report modules."""
from __future__ import annotations


def fmt_time(seconds) -> str:
    """Seconds as m:ss, or h:mm:ss once it reaches an hour."""
    seconds = int(round(float(seconds)))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def fmt_pace(s_per_km) -> str:
    """Pace as m:ss per km; '-' when unknown."""
    if s_per_km is None:
        return "-"
    return fmt_time(s_per_km)
