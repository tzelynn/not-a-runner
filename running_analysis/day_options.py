"""Two or three session options per day, one recommended by today's readiness.

The runner picks based on how they actually feel; readiness only sets the
recommendation. A red band never recommends a hard session, and a harder option
is only ever offered on a green band.
"""
from __future__ import annotations

from dataclasses import dataclass

from .config import DEFAULTS, AnalysisConfig
from .athlete import AthleteProfile
from .readiness import Readiness
from . import sessions as sessions_mod

_ORDER = sessions_mod.INTENSITY_ORDER
_EASY_KINDS = ("rest", "recovery", "easy")
_LETTERS = ("A", "B", "C")


@dataclass(frozen=True)
class SessionOption:
    letter: str
    session: sessions_mod.Session
    rationale: str
    recommended: bool


def _step(kind: str, delta: int) -> str:
    """Move `delta` places along the intensity ladder, clamped at both ends."""
    if kind not in _ORDER:
        return kind
    index = _ORDER.index(kind)
    # never step down into 'rest' implicitly; 'recovery' is the easy floor
    lower = _ORDER.index("recovery")
    return _ORDER[min(max(index + delta, lower), len(_ORDER) - 1)]


def easier_kind(kind: str) -> str:
    return _step(kind, -1)


def harder_kind(kind: str) -> str:
    return _step(kind, +1)


def _rest_option(rationale: str) -> list[SessionOption]:
    rest = sessions_mod.build_session("rest", 0.0, None, None)
    return [SessionOption("A", rest, rationale, True)]


def options_for(planned_day, readiness: Readiness, vdot,
                profile: AthleteProfile,
                cfg: AnalysisConfig = DEFAULTS) -> list[SessionOption]:
    if planned_day.is_blackout:
        return _rest_option("Blackout: no running scheduled.")
    planned = planned_day.session
    if planned is None or planned.kind == "rest":
        return _rest_option("Scheduled rest day.")

    band = readiness.band
    variants: list[tuple[str, sessions_mod.Session, str]] = []

    # as-planned
    variants.append((
        "as_planned",
        planned,
        f"As planned for this week's progression (readiness {band}).",
    ))

    # easier
    easier = easier_kind(planned.kind)
    easier_session = sessions_mod.build_session(
        easier, planned.distance_m * cfg.plan_easier_volume_frac, vdot, profile, cfg)
    variants.append((
        "easier",
        easier_session,
        "Lower intensity and volume if you are not feeling fresh.",
    ))

    # harder (green only) or rest (red on an already-easy day)
    if band == "green":
        harder = harder_kind(planned.kind)
        # Stepping up a zone is already harder at the same volume; when the kind
        # is already at the ceiling, add volume instead.
        target = (planned.distance_m * cfg.plan_harder_volume_frac
                  if harder == planned.kind else planned.distance_m)
        harder_session = sessions_mod.build_session(harder, target, vdot, profile, cfg)
        variants.append((
            "harder",
            harder_session,
            "Readiness is high; take this only if you feel genuinely good.",
        ))
    elif band == "red" and planned.kind in _EASY_KINDS:
        variants.append((
            "rest",
            sessions_mod.build_session("rest", 0.0, vdot, profile, cfg),
            "Readiness is low and today was already easy; a full rest day is "
            "the better training decision.",
        ))

    # Which variant is recommended.
    if band == "red":
        preferred = "rest" if any(v[0] == "rest" for v in variants) else "easier"
    else:
        preferred = "as_planned"

    if band == "red" and preferred == "easier":
        variants = [
            (name, session,
             "Readiness is low, so this steps the planned session down."
             if name == "easier" else rationale)
            for name, session, rationale in variants
        ]
    if band == "unknown":
        variants = [
            (name, session,
             "No wellness data for today, so the planned session stands."
             if name == "as_planned" else rationale)
            for name, session, rationale in variants
        ]

    return [
        SessionOption(letter, session, rationale, name == preferred)
        for letter, (name, session, rationale) in zip(_LETTERS, variants)
    ]
