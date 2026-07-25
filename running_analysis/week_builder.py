"""Fit one week's sessions onto the runner's actual available days.

Placement order matters: the long run claims the biggest time budget first, then
quality sessions are spaced apart from each other and from the long run, then
easy volume fills what is left.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

from .config import DEFAULTS, AnalysisConfig
from .athlete import AthleteProfile
from .periodization import Phase
from .plan_spec import Constraints, WEEKDAYS
from . import scenarios, sessions as sessions_mod

_QUALITY_KINDS: tuple[str, ...] = ("threshold", "intervals", "reps")


@dataclass(frozen=True)
class PlannedDay:
    date: str
    weekday: str
    session: sessions_mod.Session | None
    is_blackout: bool


@dataclass(frozen=True)
class Week:
    index: int
    phase_name: str
    start_date: str
    days: tuple[PlannedDay, ...]
    volume_m: float
    quality_count: int
    warnings: tuple[str, ...]


def week_start_for(today) -> date:
    """The Monday of the week containing `today`, so weeks are stable across runs."""
    day = date.fromisoformat(str(today))
    return day - timedelta(days=day.weekday())


def _blackout_streaks(blackouts: frozenset) -> list[tuple[date, date]]:
    """Contiguous (start, end) date ranges covered by a flattened blackout
    set. A single multi-day blackout, or several adjacent ones, collapse
    into one run -- what matters for detraining is how many consecutive
    days off it actually was, not how many spec entries produced it.
    """
    if not blackouts:
        return []
    days = sorted(blackouts)
    streaks: list[tuple[date, date]] = []
    start = prev = days[0]
    for day in days[1:]:
        if (day - prev).days == 1:
            prev = day
            continue
        streaks.append((start, prev))
        start = prev = day
    streaks.append((start, prev))
    return streaks


def vdot_for_week(week_start: date, base_vdot, blackouts: frozenset,
                  cfg: AnalysisConfig = DEFAULTS) -> tuple[float | None, str | None]:
    """The VDOT to prescribe sessions from for the week starting `week_start`.

    A blackout run of >= `plan_blackout_detrain_days` that fully ended before
    this week started means the runner detrained during it; this week (and
    every week after it, until a later qualifying blackout supersedes it) is
    re-anchored to the `scenarios.detrain`-adjusted VDOT rather than assuming
    training continued unbroken through the break (Mujika & Padilla 2000).
    Returns (vdot, note) -- note is None when no re-anchor applies.
    """
    if base_vdot is None or not blackouts:
        return base_vdot, None
    qualifying = [
        (start, end) for start, end in _blackout_streaks(blackouts)
        if (end - start).days + 1 >= cfg.plan_blackout_detrain_days and end < week_start
    ]
    if not qualifying:
        return base_vdot, None
    _, latest_end = max(qualifying, key=lambda se: se[1])
    latest_start = next(s for s, e in qualifying if e == latest_end)
    break_days = (latest_end - latest_start).days + 1
    adjusted = float(scenarios.detrained_vdot(float(base_vdot), break_days, cfg))
    note = (f"re-anchored to a detrained VDOT {adjusted:.1f} (from {base_vdot:.1f}) "
           f"after a {break_days}-day blackout")
    return adjusted, note


def _spread_weekday_indices(n: int) -> list[int]:
    """`n` weekday indices (0=Mon..6=Sun) spread as evenly as possible.

    Used when no `preferred_days` is given: the spec calls for days "spread
    evenly", and picking the first `n` weekdays (Mon, Tue, ...) instead gives
    consecutive days, which makes the hard-session spacing rule unsatisfiable
    every single week.
    """
    if n >= 7:
        return list(range(7))
    used: set[int] = set()
    indices: list[int] = []
    for i in range(n):
        idx = round(i * 7 / n) % 7
        while idx in used:
            idx = (idx + 1) % 7
        used.add(idx)
        indices.append(idx)
    return sorted(indices)


def _circular_gap(a: date, b: date) -> int:
    """Days between two dates, the short way around a 7-day week."""
    diff = abs((a - b).days) % 7
    return min(diff, 7 - diff)


def _select_days(candidates: list, days_per_week: int) -> list:
    """Choose `days_per_week` of `candidates`, preferring the largest time
    budgets first and then spreading the rest across the week -- rather than
    truncating in Mon->Sun order, which can silently drop the day with the
    most available time (e.g. a long Sunday run) in favour of whichever days
    happen to sort first.
    """
    if len(candidates) <= days_per_week:
        return list(candidates)
    remaining = sorted(candidates, key=lambda e: (-e[2], e[0]))
    chosen = [remaining.pop(0)]  # the single largest time budget, unconditionally
    while len(chosen) < days_per_week and remaining:
        def _spacing_key(entry):
            gap = min(_circular_gap(entry[0], c[0]) for c in chosen)
            return (gap, entry[2])  # farthest from what's chosen, then biggest
        remaining.sort(key=_spacing_key, reverse=True)
        chosen.append(remaining.pop(0))
    return sorted(chosen, key=lambda e: e[0])


def _available_days(week_start: date, constraints: Constraints,
                    blackouts: frozenset, cfg: AnalysisConfig):
    """[(date, weekday, minutes)] for days the runner can actually train on."""
    preferred = set(constraints.preferred_days) or {
        WEEKDAYS[i] for i in _spread_weekday_indices(constraints.days_per_week)
    }
    out = []
    for offset in range(7):
        day = week_start + timedelta(days=offset)
        weekday = WEEKDAYS[day.weekday()]
        if weekday not in preferred or day in blackouts:
            continue
        minutes = constraints.minutes_available.get(
            weekday, cfg.plan_default_session_min)
        if minutes < cfg.plan_min_session_min:
            continue
        out.append((day, weekday, float(minutes)))
    return _select_days(out, constraints.days_per_week)


def _quality_kinds_for(emphasis: dict, count: int) -> list[str]:
    ranked = sorted(_QUALITY_KINDS, key=lambda k: emphasis.get(k, 0.0), reverse=True)
    return [k for k in ranked if emphasis.get(k, 0.0) > 0][:count]


def _spaced_days(candidates, anchors: list[date], count: int,
                 cfg: AnalysisConfig) -> list:
    """Greedily pick `count` candidates >= the hard-day gap from anchors/each other."""
    gap = cfg.plan_quality_hard_gap_days
    chosen: list = []
    taken = list(anchors)
    for entry in candidates:
        if len(chosen) >= count:
            break
        day = entry[0]
        if all(abs((day - other).days) >= gap for other in taken):
            chosen.append(entry)
            taken.append(day)
    return chosen


def _hard_work_m(session: sessions_mod.Session) -> float:
    """Metres actually run at hard intensity: `work` segments only. A quality
    session's warmup, recovery jogs and cooldown are easy pace (sessions.py)
    and must not be counted as hard volume."""
    return sum(seg.reps * seg.distance_m for seg in session.segments
              if seg.role == "work")


_SHRINK_MAX_ITERS = 8


def _fit_to_budget(kind, target_m, minutes, vdot, profile, cfg, mp_tail=False):
    """Build a session, shrinking it if it overruns the day's time budget.

    Continuous kinds (recovery/easy/long/marathon_pace) scale duration linearly
    with distance, so one rescale hits the budget exactly. Interval kinds
    (threshold/intervals/reps) don't: warmup/cooldown are a fixed fraction of
    distance, work is floored at `plan_min_work_m`, and reps are quantized to
    whole repeats -- so a single rescale can still land over budget. Iterate
    the rescale (bounded) until it converges within budget.
    """
    session = sessions_mod.build_session(kind, target_m, vdot, profile, cfg,
                                         mp_tail=mp_tail)
    budget_s = minutes * 60.0
    if session.duration_s <= budget_s or session.duration_s <= 0:
        return session, None
    original_m = target_m
    current_m = target_m
    for _ in range(_SHRINK_MAX_ITERS):
        if session.duration_s <= budget_s:
            break
        current_m = max(current_m * (budget_s / session.duration_s), 0.0)
        session = sessions_mod.build_session(kind, current_m, vdot, profile, cfg,
                                             mp_tail=mp_tail)
    warning = (f"{kind} shrunk from {original_m / 1000:.1f} km to "
               f"{session.distance_m / 1000:.1f} km to fit the "
               f"{minutes:.0f}-minute time budget.")
    return session, warning


def build_week(index: int, phase: Phase, volume_m: float, emphasis: dict,
               constraints: Constraints, vdot, profile: AthleteProfile,
               week_start: date, blackouts: frozenset,
               cfg: AnalysisConfig = DEFAULTS, mp_tail: bool = False) -> Week:
    warnings: list[str] = []
    available = _available_days(week_start, constraints, blackouts, cfg)

    # Skeleton of seven rest/blackout days, filled in below.
    slots: dict[date, PlannedDay] = {}
    for offset in range(7):
        day = week_start + timedelta(days=offset)
        slots[day] = PlannedDay(str(day), WEEKDAYS[day.weekday()], None,
                                day in blackouts)

    if not available:
        warnings.append("No available days this week (blackout, or no preferred "
                        "day has enough time); treating it as a rest week.")
        return Week(index, phase.name, str(week_start),
                    tuple(slots[k] for k in sorted(slots)), 0.0, 0,
                    tuple(warnings))

    minutes_by_day = {e[0]: e[2] for e in available}
    built: dict[date, tuple[str, sessions_mod.Session]] = {}

    # 1. Long run on the day with the most time available. This is the week's
    #    reference session: nothing else placed below is ever allowed to be
    #    longer than it (a "long run" that isn't the longest run of the week
    #    is a contradiction in terms).
    long_entry = max(available, key=lambda e: (e[2], e[0]))
    long_target = volume_m * cfg.plan_long_run_max_frac
    long_session, long_warning = _fit_to_budget(
        "long", long_target, minutes_by_day[long_entry[0]], vdot, profile, cfg,
        mp_tail=mp_tail)
    if long_warning:
        warnings.append(long_warning)
    built[long_entry[0]] = ("long", long_session)
    # A tiny margin (not equality) so ties can never flip which session reads
    # as "the longest" -- floating-point session builds should never tie
    # exactly, but nothing downstream should depend on that.
    cap_ceiling = max(long_session.distance_m - 1.0, 0.0)

    # 2. Quality sessions, spaced from each other and from the long run.
    wanted = _quality_kinds_for(emphasis, phase.quality_per_week)
    candidates = [e for e in available if e[0] != long_entry[0]]
    quality_slots = _spaced_days(candidates, [long_entry[0]], len(wanted), cfg)
    if len(quality_slots) < len(wanted):
        dropped = wanted[len(quality_slots):]
        warnings.append(
            f"Available days cannot satisfy the "
            f"{cfg.plan_quality_hard_gap_days}-day hard-session spacing; dropped "
            f"{', '.join(dropped)} this week.")
        wanted = wanted[: len(quality_slots)]

    # Size EVERY non-long day -- quality and easy alike -- from an equal share
    # of the volume left after the long run. A quality session's warmup,
    # recovery jogs and cooldown are run at easy pace (sessions.py), so
    # sizing the whole session off a realistic day-share (rather than off a
    # 20%-of-week "hard" budget, the original defect) is what lets those legs
    # land as the easy volume they actually are. The 80/20 rule itself is
    # enforced afterwards, on work-segment volume only (step 4 below).
    other_days = [e for e in available if e[0] != long_entry[0]]
    per_day_target = ((volume_m - long_session.distance_m) / len(other_days)
                      if other_days else 0.0)
    for kind, entry in zip(wanted, quality_slots):
        target = min(per_day_target, cap_ceiling)
        session, warning = _fit_to_budget(
            kind, target, minutes_by_day[entry[0]], vdot, profile, cfg)
        if warning:
            warnings.append(warning)
        built[entry[0]] = (kind, session)

    # 3. Enforce Seiler's 80/20 on the volume actually run hard: only `work`
    #    segments count -- a quality session's warmup, recovery jogs and
    #    cooldown are easy pace and were already sized as easy volume above.
    #    Checked against this week's target volume (what step 4 below is
    #    about to fill the remaining days up to) rather than a partial
    #    running total, since the easy/recovery fill hasn't happened yet.
    #    Under the per-day-share sizing above this should rarely bind; when
    #    it does, shrinking the quality sessions here -- before the fill --
    #    lets the freed-up volume flow back into the easy days below instead
    #    of just being lost, so the weekly total still lands on target.
    quality_entries = [(day, kind, session) for day, (kind, session) in built.items()
                       if kind in _QUALITY_KINDS]
    hard_m = sum(_hard_work_m(session) for _, _, session in quality_entries)
    allowed_hard_m = volume_m * (1.0 - cfg.plan_easy_volume_frac)
    if quality_entries and hard_m > allowed_hard_m + 1e-6:
        scale = allowed_hard_m / hard_m if hard_m > 0 else 0.0
        for day, kind, session in quality_entries:
            new_target = min(session.distance_m * scale, cap_ceiling)
            new_session, warning = _fit_to_budget(
                kind, new_target, minutes_by_day[day], vdot, profile, cfg)
            if warning:
                warnings.append(warning)
            built[day] = (kind, new_session)
        warnings.append(
            f"Quality sessions carried {hard_m / 1000:.1f} km of hard "
            f"(work-segment) running, above the "
            f"{(1.0 - cfg.plan_easy_volume_frac) * 100:.0f}% hard budget for "
            "this week; quality sessions were scaled back to restore the "
            "80/20 split.")

    # 4. Remaining volume as easy running, or recovery the day after a hard
    #    day -- computed from what long/quality ACTUALLY realized (interval
    #    sessions land near, not exactly on, their requested target_m, since
    #    rep lengths are quantized by duration, and the 80/20 check above may
    #    have shrunk them further), so easy days absorb that drift -- and
    #    backfill any volume the 80/20 correction removed -- rather than
    #    compound it by planning off the requested targets.
    remaining_days = [e for e in available if e[0] not in built]
    realized = sum(session.distance_m for _, session in built.values())
    leftover = max(volume_m - realized, 0.0)
    capped_fill = False
    if remaining_days:
        share = leftover / len(remaining_days)
        hard_days = {long_entry[0], *(e[0] for e in quality_slots)}
        for entry in remaining_days:
            follows_hard = (entry[0] - timedelta(days=1)) in hard_days
            kind = "recovery" if follows_hard else "easy"
            target = min(share, cap_ceiling)
            if target < share - 1e-6:
                capped_fill = True
            session, warning = _fit_to_budget(
                kind, target, minutes_by_day[entry[0]], vdot, profile, cfg)
            if warning:
                warnings.append(warning)
            built[entry[0]] = (kind, session)

    # I7: this check used to live inside `if remaining_days:` gated on
    # `capped_fill`, which is only ever set inside that same block -- making
    # the warning unreachable whenever quality sessions consumed every
    # non-long day (no `remaining_days` left to even set `capped_fill`).
    # Compare realized-against-target unconditionally, and name the actual
    # cause rather than always blaming the per-day time budget.
    total_so_far = sum(session.distance_m for _, session in built.values())
    if total_so_far < volume_m * (1.0 - cfg.plan_volume_tolerance_frac) - 1e-6:
        summary = (f"Weekly volume target not fully met "
                  f"({total_so_far / 1000:.1f} of {volume_m / 1000:.1f} km): ")
        if not remaining_days:
            warnings.append(
                summary + "the long run and quality sessions filled every "
                "available day this week, leaving none free to carry the "
                "rest as easy volume.")
        elif capped_fill:
            warnings.append(
                summary + "filling every remaining day up to the time budget "
                "would have made an easy day longer than the long run, so "
                "easy volume was capped there instead.")
        else:
            warnings.append(
                summary + "the day/time budget did not allow the full "
                "target to be scheduled.")

    # 5. Assemble the week from the built sessions.
    quality_count = 0
    volume_total = 0.0
    for day, (kind, session) in built.items():
        if kind in _QUALITY_KINDS:
            quality_count += 1
        volume_total += session.distance_m
        slots[day] = PlannedDay(str(day), WEEKDAYS[day.weekday()], session,
                                day in blackouts)

    return Week(index, phase.name, str(week_start),
                tuple(slots[k] for k in sorted(slots)),
                volume_total, quality_count, tuple(warnings))
