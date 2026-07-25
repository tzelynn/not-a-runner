"""Composite daily readiness: should today's session be as planned, easier, harder?

Wellness components are z-scored against a trailing baseline. The two
training-state components use absolute scales instead -- they measure recovery
windows, not deviations from a personal normal. When factor attribution is
available, the wellness weights are rescaled by this runner's own measured
importances, blended with the defaults so a noisy small-n fit cannot take over.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .config import DEFAULTS, AnalysisConfig
from . import load as load_mod

BANDS: tuple[str, ...] = ("red", "amber", "green", "unknown")

# (component name, wellness column, sign) -- sign -1 means lower is better.
_WELLNESS_SPECS: tuple[tuple[str, str, int], ...] = (
    ("hrv", "hrv_avg_ms", +1),
    ("sleep", "sleep_score", +1),
    ("resting_hr", "resting_hr", -1),
    ("body_battery", "body_battery_high", +1),
    ("stress", "avg_stress", -1),
)
_WELLNESS_NAMES: tuple[str, ...] = tuple(name for name, _, _ in _WELLNESS_SPECS)
_STATE_NAMES: tuple[str, ...] = ("acwr", "days_since_hard")


@dataclass(frozen=True)
class Component:
    name: str
    value: float | None
    baseline: float | None
    score: float
    weight: float
    # NEW-16: True when `value` is a stand-in (e.g. "no hard session on
    # record" reporting the full-recovery window) rather than an actual
    # measurement -- otherwise it renders identically to a genuine reading
    # of the same magnitude, with no way to tell the two apart.
    is_estimated: bool = False


@dataclass(frozen=True)
class Readiness:
    score: float | None
    band: str
    components: tuple[Component, ...]
    weights_mode: str
    notes: tuple[str, ...] = ()


def band_for(score, cfg: AnalysisConfig = DEFAULTS) -> str:
    if score is None:
        return "unknown"
    if score >= cfg.ready_green_threshold:
        return "green"
    if score < cfg.ready_red_threshold:
        return "red"
    return "amber"


def _z_to_unit(z: float, cfg: AnalysisConfig) -> float:
    clipped = float(np.clip(z, -cfg.ready_z_clip, cfg.ready_z_clip))
    return 0.5 + 0.5 * (clipped / cfg.ready_z_clip)


def _wellness_window(wellness: pd.DataFrame, today, cfg: AnalysisConfig):
    if wellness is None or wellness.empty or "date" not in wellness:
        return None
    dates = pd.to_datetime(wellness["date"], errors="coerce")
    end = pd.Timestamp(today).normalize()
    start = end - pd.Timedelta(days=cfg.ready_baseline_days)
    window = wellness[dates.notna() & (dates >= start) & (dates <= end)].copy()
    if window.empty:
        return None
    # I12: sort chronologically so `.iloc[-1]` (the "latest" reading each
    # component takes below) is actually the most recent date, not whatever
    # row order the input happened to arrive in.
    window["date"] = pd.to_datetime(window["date"], errors="coerce")
    return window.sort_values("date").reset_index(drop=True)


def _wellness_components(window, cfg: AnalysisConfig) -> list[Component]:
    out: list[Component] = []
    for name, column, sign in _WELLNESS_SPECS:
        if window is None or column not in window:
            out.append(Component(name, None, None, 0.0, 0.0))
            continue
        series = pd.to_numeric(window[column], errors="coerce").dropna()
        if series.empty:
            out.append(Component(name, None, None, 0.0, 0.0))
            continue
        latest = float(series.iloc[-1])
        baseline = float(series.mean())
        spread = float(series.std(ddof=0))
        z = 0.0 if spread <= 0 else sign * (latest - baseline) / spread
        out.append(Component(name, latest, baseline, _z_to_unit(z, cfg), 0.0))
    return out


def _hrv_from_status(window, cfg: AnalysisConfig) -> float | None:
    if window is None or "hrv_status" not in window:
        return None
    statuses = window["hrv_status"].dropna()
    if statuses.empty:
        return None
    return cfg.ready_hrv_status_scores.get(str(statuses.iloc[-1]).strip().lower())


def _acwr_component(daily_load, cfg: AnalysisConfig) -> Component:
    if daily_load is None or len(daily_load) == 0:
        return Component("acwr", None, None, 0.0, 0.0)
    latest = load_mod.acwr_series(daily_load, cfg)["acwr"].dropna()
    if latest.empty:
        return Component("acwr", None, None, 0.0, 0.0)
    value = float(latest.iloc[-1])
    if cfg.acwr_sweet_low <= value <= cfg.acwr_sweet_high:
        score = 1.0
    else:
        distance = (cfg.acwr_sweet_low - value if value < cfg.acwr_sweet_low
                    else value - cfg.acwr_sweet_high)
        score = float(max(0.0, 1.0 - distance / cfg.ready_acwr_decay_width))
    midpoint = (cfg.acwr_sweet_low + cfg.acwr_sweet_high) / 2.0
    return Component("acwr", value, midpoint, score, 0.0)


def _days_since_hard(activities, today, profile, cfg: AnalysisConfig) -> Component:
    if activities is None or activities.empty:
        return Component("days_since_hard", None, None, 0.0, 0.0)
    if profile is None or profile.hr_max is None or profile.hr_rest is None:
        return Component("days_since_hard", None, None, 0.0, 0.0)
    reserve = profile.hr_max - profile.hr_rest
    if reserve <= 0 or "avg_hr" not in activities:
        return Component("days_since_hard", None, None, 0.0, 0.0)

    stamps = pd.to_datetime(activities["start_time_local"], errors="coerce")
    hr = pd.to_numeric(activities["avg_hr"], errors="coerce")
    fraction = (hr - profile.hr_rest) / reserve
    hard = stamps[stamps.notna() & fraction.notna()
                  & (fraction >= cfg.ready_hard_hrr_floor)]
    if hard.empty:
        # M18: no hard session on record means fully recovered, and that
        # score must actually count -- a None value would exclude this
        # component from `available` and discard the 1.0 score entirely
        # (the opposite of what the comment says happens). Report it as
        # "at least the full recovery window", the same value any gap this
        # large already saturates to.
        return Component("days_since_hard", cfg.ready_days_since_hard_full,
                         cfg.ready_days_since_hard_full, 1.0, 0.0,
                         is_estimated=True)
    gap_days = (pd.Timestamp(today).normalize() - hard.max().normalize()).days
    score = float(min(max(gap_days / cfg.ready_days_since_hard_full, 0.0), 1.0))
    return Component("days_since_hard", float(gap_days),
                     cfg.ready_days_since_hard_full, score, 0.0)


def _resolve_weights(available: set[str], attribution,
                     cfg: AnalysisConfig) -> tuple[dict[str, float], str]:
    base = dict(cfg.ready_weights)
    mode = "default"

    if attribution is not None:
        column_of = {name: column for name, column, _ in _WELLNESS_SPECS}
        importances = {str(row.feature): abs(float(row.perm_importance))
                       for row in attribution.importances.itertuples()}
        raw = {name: importances.get(column_of[name], 0.0)
               for name in _WELLNESS_NAMES}
        total = sum(raw.values())
        if total > 0:
            mass = sum(base[name] for name in _WELLNESS_NAMES)
            blend = cfg.ready_personalize_blend
            for name in _WELLNESS_NAMES:
                scaled = mass * raw[name] / total
                base[name] = (1.0 - blend) * base[name] + blend * scaled
            mode = "personalized"

    # Renormalize each group (wellness, training-state) independently against
    # its own fixed mass, so a missing component in one group never leaks
    # weight into -- or borrows weight from -- the other group.
    def _renormalize_group(names: tuple[str, ...]) -> dict[str, float]:
        group_mass = sum(base[name] for name in names)
        present = [name for name in names if name in available]
        present_mass = sum(base[name] for name in present)
        if present_mass <= 0:
            return {}
        return {name: base[name] * group_mass / present_mass for name in present}

    weights: dict[str, float] = {}
    weights.update(_renormalize_group(_WELLNESS_NAMES))
    weights.update(_renormalize_group(_STATE_NAMES))

    # A whole group can be absent (no wearable data at all, or no load/activity
    # history at all) -- in that case the per-group step above leaves the
    # present weights summing to less than 1.0 (e.g. 0.2 when only
    # training-state is present). Flatten across whatever is actually present
    # so the score stays a true weighted average on [0, 1]. When both groups
    # are present this is a no-op (the per-group step already totals 1.0).
    total = sum(weights.values())
    if total > 0:
        weights = {name: value / total for name, value in weights.items()}
    return weights, mode


def readiness_score(wellness, daily_load, today, activities=None, profile=None,
                    attribution=None, cfg: AnalysisConfig = DEFAULTS) -> Readiness:
    window = _wellness_window(wellness, today, cfg)
    components = _wellness_components(window, cfg)

    # Fall back to the categorical HRV status when the numeric field is blank.
    status_score = _hrv_from_status(window, cfg)
    if status_score is not None:
        components = [
            Component("hrv", status_score, None, status_score, 0.0)
            if (c.name == "hrv" and c.value is None) else c
            for c in components
        ]

    components.append(_acwr_component(daily_load, cfg))
    components.append(_days_since_hard(activities, today, profile, cfg))

    available = {c.name for c in components if c.value is not None}
    if not available:
        return Readiness(None, "unknown", tuple(components), "default",
                         ("No wellness or training-load data available for today; "
                          "showing the planned session without readiness input.",))

    weights, mode = _resolve_weights(available, attribution, cfg)
    weighted = tuple(
        Component(c.name, c.value, c.baseline, c.score, weights.get(c.name, 0.0),
                 is_estimated=c.is_estimated)
        for c in components
    )
    score = float(sum(c.score * c.weight for c in weighted))

    notes: tuple[str, ...] = ()
    # NEW-16: an estimated value (currently only "no hard session on
    # record", reported as the full-recovery window) reads identically to a
    # genuine measurement of the same magnitude otherwise -- e.g.
    # indistinguishable from an actual hard session exactly
    # `ready_days_since_hard_full` days ago. Say so explicitly.
    estimated = [c.name for c in weighted if c.is_estimated]
    if estimated:
        notes += (f"No hard session on record for {', '.join(estimated)}; shown "
                  "as fully recovered (the same value any sufficiently long "
                  "gap saturates to), not a literal reading.",)
    # I12: the wellness window's most recent entry may be several days stale
    # (e.g. a sync gap), in which case it must not be presented as today's
    # reading without saying so -- a multi-day-old bad night silently
    # driving today's band is exactly the failure this guards against.
    if window is not None and not window.empty:
        latest_date = window["date"].max()
        stale_days = (pd.Timestamp(today).normalize() - latest_date).days
        if stale_days > cfg.ready_staleness_days:
            notes += (f"Most recent wellness data is from {latest_date.date()} "
                      f"({stale_days:.0f} day(s) old); the wellness components "
                      "below reflect that date, not today.",)
    if mode == "personalized":
        notes += ("Wellness weights rescaled by your own factor attribution "
                  "(predictive, not causal).",)
    missing = [c.name for c in components if c.value is None]
    if missing:
        notes += (f"No data for {', '.join(missing)}; remaining weights "
                  "renormalized.",)

    return Readiness(score, band_for(score, cfg), weighted, mode, notes)
