"""The plan goal/constraint spec: the only stored state for plan generation.

Editing the spec file IS the adaptation mechanism -- plans are regenerated from
it every run, so there is no in-place plan mutation and no adherence log.
Stdlib only, deliberately: validation must be cheap and import-light.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

WEEKDAYS: tuple[str, ...] = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")
GOAL_KINDS: tuple[str, ...] = (
    "lower_hr", "higher_vo2max", "endurance_target", "speed_target",
)


class PlanSpecError(ValueError):
    """A spec file is missing required fields, malformed, or self-inconsistent."""


@dataclass(frozen=True)
class Goal:
    kind: str
    params: dict


@dataclass(frozen=True)
class Blackout:
    from_date: str
    to_date: str
    reason: str = ""


@dataclass(frozen=True)
class Constraints:
    days_per_week: int = 3
    preferred_days: tuple[str, ...] = ()
    minutes_available: dict = field(default_factory=dict)
    blackouts: tuple[Blackout, ...] = ()


@dataclass(frozen=True)
class PlanSpec:
    target_date: str | None
    goals: tuple[Goal, ...]
    constraints: Constraints


def _require(condition, message: str) -> None:
    if not condition:
        raise PlanSpecError(message)


def _parse_date(value, field_name: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise PlanSpecError(
            f"{field_name} must be an ISO date (YYYY-MM-DD), got {value!r}") from exc


def _normalize_day(name) -> str:
    return str(name).strip()[:3].title()


def _to_int(value, field_name: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise PlanSpecError(
            f"{field_name} must be an integer, got {value!r}") from exc


def _to_float(value, field_name: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise PlanSpecError(
            f"{field_name} must be a number, got {value!r}") from exc


def _count_present(params: dict, *keys: str) -> int:
    return sum(params.get(k) is not None for k in keys)


# Numeric goal params per kind, and whether they must be strictly positive
# (a distance/duration/time/speed of 0 or below is physically meaningless;
# `gain` is the deliberate exception -- a runner can target maintenance or
# model a decline, so its sign is unconstrained).
_GOAL_NUMERIC_FIELDS: dict[str, tuple[str, ...]] = {
    "lower_hr": ("avg_hr", "at_pace_s_per_km", "distance_m"),
    "higher_vo2max": ("target_vdot", "gain"),
    "endurance_target": ("distance_m", "duration_s"),
    "speed_target": ("avg_speed_mps", "target_time_s", "distance_m", "duration_s"),
}
_GOAL_UNSIGNED_FIELDS: frozenset[str] = frozenset({"gain"})


def _coerce_goal_numerics(goal: Goal) -> None:
    """Coerce every present numeric param for goal.kind to float in-place.

    Numeric JSON values and numeric strings are accepted; anything else (a
    typo'd string, a unit suffix, None, a list/dict) raises PlanSpecError
    naming the goal kind and field. Rewrites goal.params so downstream
    consumers (goals.py) see real floats, not numeric strings.
    """
    p = goal.params
    for key in _GOAL_NUMERIC_FIELDS.get(goal.kind, ()):
        value = p.get(key)
        if value is None:
            continue
        coerced = _to_float(value, f"{goal.kind}.{key}")
        if key not in _GOAL_UNSIGNED_FIELDS:
            _require(coerced > 0,
                     f"{goal.kind}.{key} must be positive, got {value!r}")
        p[key] = coerced


def _validate_goal(goal: Goal) -> None:
    _require(goal.kind in GOAL_KINDS,
             f"unknown goal kind {goal.kind!r}; expected one of {', '.join(GOAL_KINDS)}")
    _coerce_goal_numerics(goal)
    p = goal.params
    if goal.kind == "lower_hr":
        if p.get("avg_hr") is not None:
            _require(p.get("at_pace_s_per_km") is not None,
                     "lower_hr with avg_hr also needs at_pace_s_per_km "
                     "(an HR target without a pace names no fitness level)")
    elif goal.kind == "higher_vo2max":
        _require(_count_present(p, "target_vdot", "gain") <= 1,
                 "higher_vo2max takes at most one of target_vdot / gain")
    elif goal.kind == "endurance_target":
        _require(_count_present(p, "distance_m", "duration_s") == 1,
                 "endurance_target needs exactly one of distance_m / duration_s")
    elif goal.kind == "speed_target":
        _require(_count_present(p, "avg_speed_mps", "target_time_s") == 1,
                 "speed_target needs exactly one of avg_speed_mps / target_time_s")
        if p.get("target_time_s") is not None:
            _require(p.get("distance_m") is not None,
                     "speed_target with target_time_s also needs distance_m")
        else:
            _require(_count_present(p, "distance_m", "duration_s") == 1,
                     "speed_target with avg_speed_mps needs exactly one of "
                     "distance_m / duration_s")


def _validate_constraints(c: Constraints) -> None:
    _require(1 <= c.days_per_week <= 7,
             f"days_per_week must be 1-7, got {c.days_per_week}")
    for day in c.preferred_days:
        _require(day in WEEKDAYS,
                 f"unknown weekday {day!r}; expected one of {', '.join(WEEKDAYS)}")
    if c.preferred_days:
        _require(len(c.preferred_days) >= c.days_per_week,
                 f"days_per_week={c.days_per_week} exceeds the "
                 f"{len(c.preferred_days)} preferred_days given")
        for day in c.minutes_available:
            _require(day in c.preferred_days,
                     f"minutes_available has {day!r} which is not in preferred_days")
    for day in c.minutes_available:
        _require(day in WEEKDAYS, f"unknown weekday {day!r} in minutes_available")


_TOP_LEVEL_KEYS: frozenset[str] = frozenset({"target_date", "goals", "constraints"})


def parse_spec(raw: dict) -> PlanSpec:
    raw = {k: v for k, v in raw.items() if not str(k).startswith("_")}
    unknown = sorted(set(raw) - _TOP_LEVEL_KEYS)
    _require(not unknown,
             f"unknown top-level key(s) {', '.join(unknown)}; expected only "
             f"{', '.join(sorted(_TOP_LEVEL_KEYS))} (keys starting with _ are ignored)")

    goals_raw = raw.get("goals") or []
    _require(len(goals_raw) >= 1, "spec needs at least one goal")
    goals = []
    for entry in goals_raw:
        _require(isinstance(entry, dict) and "kind" in entry,
                 "each goal needs a 'kind' field")
        goals.append(Goal(kind=str(entry["kind"]),
                          params={k: v for k, v in entry.items()
                                  if k != "kind" and v is not None}))
    for goal in goals:
        _validate_goal(goal)

    target_date = raw.get("target_date")
    if target_date is not None:
        _parse_date(target_date, "target_date")

    c_raw = raw.get("constraints") or {}
    blackout_entries = c_raw.get("blackouts") or []
    for b in blackout_entries:
        _require(isinstance(b, dict) and "from" in b and "to" in b,
                 "each blackout needs 'from' and 'to' dates, "
                 f"got {b!r}")
    blackouts = tuple(
        Blackout(from_date=str(b["from"]), to_date=str(b["to"]),
                 reason=str(b.get("reason", "")))
        for b in blackout_entries
    )
    constraints = Constraints(
        days_per_week=_to_int(c_raw.get("days_per_week", 3), "days_per_week"),
        preferred_days=tuple(_normalize_day(d)
                             for d in (c_raw.get("preferred_days") or ())),
        minutes_available={_normalize_day(k): _to_float(v, f"minutes_available[{k!r}]")
                           for k, v in (c_raw.get("minutes_available") or {}).items()},
        blackouts=blackouts,
    )
    _validate_constraints(constraints)
    return PlanSpec(target_date=target_date, goals=tuple(goals),
                    constraints=constraints)


def load_plan_spec(path) -> PlanSpec:
    path = Path(path)
    if not path.is_file():
        raise PlanSpecError(
            f"no plan spec at {path}; run "
            "`.venv/bin/python -m running_analysis plan --init` to create one")
    try:
        raw = json.loads(path.read_text())
    except json.JSONDecodeError as exc:
        raise PlanSpecError(f"{path} is not valid JSON: {exc}") from exc
    return parse_spec(raw)


def blackout_dates(constraints: Constraints) -> frozenset[date]:
    """Every calendar date covered by a blackout range, inclusive of both ends."""
    out: set[date] = set()
    for b in constraints.blackouts:
        start = _parse_date(b.from_date, "blackout 'from'")
        end = _parse_date(b.to_date, "blackout 'to'")
        _require(end >= start,
                 f"blackout 'to' {b.to_date} is before 'from' {b.from_date}")
        day = start
        while day <= end:
            out.add(day)
            day += timedelta(days=1)
    return frozenset(out)


TEMPLATE: dict = {
    "_help": [
        "Edit this file and re-run `python -m running_analysis plan`.",
        "The plan is fully regenerated each run; nothing else is stored.",
        "goals[].kind: lower_hr | higher_vo2max | endurance_target | speed_target",
        "The FIRST goal listed is primary and dominates the session mix.",
        "lower_hr: optional avg_hr + at_pace_s_per_km (+ distance_m).",
        "higher_vo2max: optional target_vdot OR gain (VDOT points).",
        "endurance_target: exactly one of distance_m / duration_s (no stopping).",
        "speed_target: avg_speed_mps OR target_time_s; a time also needs distance_m.",
        "target_date: ISO YYYY-MM-DD, or null for a default 12-week horizon.",
        "constraints.preferred_days: Mon..Sun; minutes_available is per weekday.",
        "constraints.blackouts: inclusive date ranges with no running.",
        "Keys starting with _ are ignored, so this help block is safe to keep.",
    ],
    "target_date": None,
    "goals": [{"kind": "higher_vo2max", "gain": 2.0}],
    "constraints": {
        "days_per_week": 3,
        "preferred_days": ["Tue", "Thu", "Sat"],
        "minutes_available": {"Tue": 45, "Thu": 45, "Sat": 90},
        "blackouts": [],
    },
}


def write_template(path) -> Path:
    path = Path(path)
    if path.exists():
        raise PlanSpecError(
            f"{path} already exists; edit it instead of re-initialising")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(TEMPLATE, indent=2) + "\n")
    return path
