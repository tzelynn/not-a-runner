# Training Plan Generation — Design

**Date:** 2026-07-25
**Branch:** `personal-data-analysis`
**Status:** Approved (brainstorm), pending implementation plan

## Context

`running_analysis/` ships two subsystems already:

1. The **descriptive-analysis foundation** — athlete profile, VDOT/zones, GAP,
   training load, performance index, factor attribution, trends, progression.
2. The **prediction engine** — current fitness, race-time models, optimized
   splits, future-date projection, detraining.

This project builds the **third and final subsystem** called out in
`CLAUDE.md`: adaptive **training-plan generation**. It consumes
`race_fitness`, `race_models`, `scenarios`, `load`, `factors`, and `zones`
**unchanged**, reads data only through `loaders.py`, and follows the same
discipline: pure functions with injected I/O, citeable constants in
`config.py`, small-data guardrails, graceful degradation, and honest
uncertainty labelling.

### Scope

From `docs/written/personal-analysis-specs.md`, "training plan generation":

1. Plans for **one or more** goals: lower heart rate, higher VO₂max,
   distance-or-time target (consecutive, without stopping), speed target.
2. Optional user specifications: target date; days per week and *which* days;
   time available per day; days/weeks with no runs.
3. Goals and specs modifiable at any time, with the plan adapting.
4. Plan mechanics: dynamically regenerated from progress and recent wellness;
   a progression overview for the whole horizon; per-day pace, distance/time
   and run type; **more than one option per day**; checkpoint runs with
   predicted paces/timings/HR; grounded in the analysis layer and in running
   science, and unique to this runner's data.

Out of scope: deployment/scheduling of the dynamic regeneration (the spec
defers this — "the dynamic aspect can be upon running of a certain script for
now").

## Decisions (locked during brainstorming)

| # | Decision | Choice |
|---|----------|--------|
| 1 | Plan state | **Stateless regeneration from an editable goal file.** `data/plan_spec.json` is the only stored state; every `plan` run re-derives the whole plan from it plus current CSVs. Adherence is inferred from `activities.csv`, never stored separately. |
| 2 | Plan engine | **Periodized template + daily readiness layer.** Macro: phase sequence sets weekly volume and quality mix, scaled from *current* volume and VDOT. Micro: the next 14 days get concrete sessions, and each day offers 2–3 readiness-modulated options. |
| 3 | Multiple goals | **Primary goal + weighted secondaries.** Each goal maps to an emphasis profile; the first goal listed dominates the mix, secondaries blend in at reduced weight. Every goal keeps its own tracked metric, and genuine conflicts are flagged. |
| 4 | Infeasible goals | **Always plan, report an honest verdict.** Classify comfortable / realistic / ambitious / out-of-reach; for out-of-reach also report the earliest realistic date; plan against the projected outcome regardless. |
| 5 | Detail horizon | **Full-horizon overview + detailed next 14 days.** Beyond that, detail would be invented; stateless regeneration refreshes it each run. |
| 6 | Readiness signal | **Fixed-weight composite, personalized by `factors.py` when available.** Wellness + training-state components with grounded default weights; wellness weights rescaled by measured importances when attribution has run, blended 50/50 with defaults. |

## Architecture

Ten new flat modules under `running_analysis/`, matching the existing
one-purpose-per-file convention, plus extensions to `cli.py` and `config.py`.
Each module is pure and independently testable; `cli.main()` remains the only
place touching the real world.

```
plan_spec.json ──► plan_spec.py ──► goals.py ──► feasibility.py
                                       │              (scenarios.project_to_date)
data/*.csv ──► loaders ──► athlete ──► race_fitness ───┤
                       ├─► load (TRIMP/ACWR) ──► readiness.py
                       └─► factors (weights) ─────┘
                                       │
                     periodization.py ─┴─► week_builder.py ──► day_options.py
                        (phases, volume ramp)  (sessions.py)          │
                                       └─────► checkpoints.py         │
                                                        └──► plan_reports.py ──► plan.md + CSVs
```

| Module | Responsibility | Reuses |
|--------|----------------|--------|
| `plan_spec.py` | Goal/constraint data model + JSON load & validation (`PlanSpecError`); template writer | — |
| `goals.py` | Goal → required fitness + emphasis profile; primary-weighted blend; conflict detection | `zones`, `race_models` |
| `feasibility.py` | Verdict ladder + earliest realistic date | `scenarios.project_to_date` |
| `periodization.py` | Recent weekly volume; phase sequence; volume ramp with down-weeks and taper | `load` |
| `sessions.py` | Session catalogue (easy/long/T/I/R/MP/recovery/checkpoint) with paces, expected HR, est. TRIMP | `zones`, `race_fitness` |
| `week_builder.py` | Fit a week's sessions onto available days and time budgets, honouring hard-day spacing | `sessions` |
| `readiness.py` | Composite readiness score + band; weights personalized by attribution when available | `load`, `factors` |
| `day_options.py` | 2–3 variants per day (harder / as-planned / easier), exactly one recommended | `sessions`, `readiness` |
| `checkpoints.py` | Checkpoint time-trials with predicted time/pace/HR at their future date | `scenarios`, `zones` |
| `plan_reports.py` | `plan.md` + companion CSVs | mirrors `predict_reports.py`; `efficiency` for the `lower_hr` progress trend |
| `cli.py` (extend) | `run_plan(...)` orchestration; `plan` subparser | — |
| `scenarios.py` (extend) | `project_vdot(...)` extracted so feasibility can reuse the projection band | — |
| `config.py` (extend) | New citeable defaults; `STANDARD_DISTANCES` moved here | — |

Data flow: `plan_spec` → `goals` → `feasibility` → `periodization` →
`week_builder` → (`day_options`, `checkpoints`) → `plan_reports`.

### Two small refactors of existing code

Both are required by this design rather than opportunistic cleanup:

1. **`STANDARD_DISTANCES` moves from `cli.py` to `config.py`.** `checkpoints.py`
   needs the standard distances, and importing `cli` from a module that `cli`
   imports would create a cycle. `cli.py`'s three usages are updated to import
   it from `config`. Nothing outside `cli.py` references it today, so the move
   is contained.
2. **`scenarios.project_vdot(fitness, today, target_date, cfg) -> tuple[float, float, float]`**
   is extracted from `project_to_date`, returning `(vdot_mid, vdot_low,
   vdot_high)` using the existing slope cap and widening band.
   `project_to_date` is refactored to call it, so behaviour is unchanged and
   covered by the existing `test_scenarios.py`. `feasibility.py` needs the VDOT
   band directly — `project_to_date` requires a distance and only exposes race
   times, which does not work for `higher_vo2max` and `lower_hr` goals that have
   no associated race distance. Extracting avoids duplicating the projection
   math in two places.

### Current VDOT, not profile VDOT

Session paces **must** come from `race_fitness.estimate_fitness`'s current
VDOT, not `AthleteProfile.vdot`. The latter is a `max()` over all history
(`athlete.py:52`) — an all-time best that would prescribe paces the runner
cannot currently hold. `profile.vdot` is used only as a fallback when current
fitness is unavailable, and that fallback is labelled in the report.

## The goal file

`data/plan_spec.json` (gitignored alongside the rest of `data/`):

```json
{
  "target_date": "2026-10-04",
  "goals": [
    {"kind": "speed_target", "distance_m": 21097.5, "target_time_s": 6300},
    {"kind": "lower_hr", "avg_hr": 150, "at_pace_s_per_km": 330, "distance_m": 10000}
  ],
  "constraints": {
    "days_per_week": 4,
    "preferred_days": ["Tue", "Thu", "Sat", "Sun"],
    "minutes_available": {"Tue": 60, "Thu": 60, "Sat": 120, "Sun": 90},
    "blackouts": [{"from": "2026-08-10", "to": "2026-08-17", "reason": "travel"}]
  }
}
```

Frozen dataclasses: `Goal(kind, params: dict)`, `Blackout(from_date, to_date,
reason)`, `Constraints(days_per_week, preferred_days, minutes_available,
blackouts)`, `PlanSpec(target_date, goals, constraints)`.

Goal kinds and validation rules:

| Kind | Params | Validation |
|------|--------|------------|
| `lower_hr` | `avg_hr`, `at_pace_s_per_km`, `distance_m` — all optional | Bare form (no params) is legal and means "general aerobic-efficiency emphasis". If `avg_hr` is given, `at_pace_s_per_km` is required (an HR target without a pace is meaningless). |
| `higher_vo2max` | `target_vdot` or `gain`, both optional | At most one of the two. |
| `endurance_target` | `distance_m` or `duration_s` | **Exactly one** required. |
| `speed_target` | `avg_speed_mps` or `target_time_s`, plus `distance_m` or `duration_s` | Exactly one of `avg_speed_mps` / `target_time_s`. With `target_time_s`, `distance_m` is **required** (a time with no distance names no speed, and `duration_s` would just restate the time). With `avg_speed_mps`, exactly one of `distance_m` / `duration_s` is required. This is the spec's "speed must be specified together with either time or distance" rule made unambiguous. |

The **first goal listed is primary**. `target_date` is optional; when absent
the horizon is `plan_default_weeks` and the report states the projected date
each goal is met. `preferred_days` and `minutes_available` are optional; when
absent, `days_per_week` is spread evenly and a default session length of
`plan_default_session_min` is assumed. `days_per_week` must be 1–7 and
consistent with `preferred_days` when both are given, and every key of
`minutes_available` must appear in `preferred_days`.

Weekday names are the three-letter forms `Mon`–`Sun` (case-insensitive on
read). **Plan weeks start on Monday**, and week 1 starts on the Monday of the
week containing `today`, so week boundaries are stable across regenerations
within the same week.

Any key beginning with `_` is ignored on read. `plan --init` uses this to embed
a `"_help"` array documenting every field, since JSON has no comment syntax:

```json
{
  "_help": [
    "goals[].kind: lower_hr | higher_vo2max | endurance_target | speed_target",
    "The first goal listed is the primary goal and dominates the session mix.",
    "..."
  ],
  "target_date": null,
  "goals": [{"kind": "higher_vo2max"}],
  "constraints": {"days_per_week": 3}
}
```

Editing this file *is* the adaptation mechanism (decision 1) — there is no
in-place plan mutation and no separate adherence log.

## Component detail

### `goals.py`

`required_fitness(goal, current_vdot, profile, cfg) -> GoalTarget` where
`GoalTarget(kind, required_vdot | None, required_peak_weekly_m | None,
metric_name, description)`:

- **`speed_target`** — required VDOT solves
  `race_models.vdot_race_time(vdot, dist_m) == target_time_s` via
  `scipy.optimize.brentq` over `[goal_vdot_search_lo, goal_vdot_search_hi]`
  (20–85). Race time is monotonically decreasing in VDOT, so the bracket is
  clean. Normalize to a `(dist_m, target_time_s)` pair first: given
  `target_time_s` the distance is `distance_m` (required by validation); given
  `avg_speed_mps`, either `target_time_s = distance_m / avg_speed_mps` or
  `dist_m = avg_speed_mps * duration_s` depending on which was supplied.
- **`higher_vo2max`** — `required_vdot = target_vdot` if given, else
  `current_vdot + (gain or goal_vo2max_default_gain)`. VDOT is used as the
  operational VO₂max proxy throughout the layer (it is a performance-derived
  velocity-at-VO₂max measure, not a lab VO₂max). When `wellness.vo2max_running`
  is present, the report shows Garmin's estimate alongside as a cross-reference
  and notes that the two scales differ; it never feeds the plan.
- **`lower_hr`** — HR at a fixed submaximal pace falls as fitness rises. Using
  %HRR ≈ %VO₂R (Swain & Leutholtz 1997) with VO₂rest = `goal_vo2_rest` (3.5
  ml/kg/min):

  ```
  v_m_per_min      = 60000 / at_pace_s_per_km
  pct_hrr_target   = (avg_hr - HRrest) / (HRmax - HRrest)
  required_vdot    = 3.5 + (zones.vo2_at_velocity(v_m_per_min) - 3.5) / pct_hrr_target
  ```

  Bare form (no params) yields `required_vdot=None` and contributes only its
  emphasis profile. Requires HRmax/HRrest; without them, degrades to the bare
  form with a logged note.
- **`endurance_target`** — a **volume** target rather than a VDOT one. Long-run
  target = `distance_m`, or `duration_s` converted at the current VDOT's easy
  (E-zone) pace. Required peak weekly volume =
  `target_long_m / plan_long_run_max_frac`. Feasibility is judged on ramp rate,
  not VDOT (see `feasibility.py`).

`emphasis(goal, cfg) -> dict[str, float]` over the session categories
`{easy, long, threshold, intervals, reps, marathon_pace}`, each vector summing
to 1:

| Goal | easy | long | threshold | intervals | reps | marathon_pace |
|------|------|------|-----------|-----------|------|---------------|
| `lower_hr` | 0.50 | 0.20 | 0.22 | 0.05 | 0.00 | 0.03 |
| `higher_vo2max` | 0.30 | 0.15 | 0.18 | 0.32 | 0.05 | 0.00 |
| `endurance_target` | 0.48 | 0.35 | 0.14 | 0.03 | 0.00 | 0.00 |
| `speed_target`, target < 10 000 m | 0.34 | 0.12 | 0.22 | 0.22 | 0.10 | 0.00 |
| `speed_target`, 10 000–21 097 m | 0.36 | 0.18 | 0.26 | 0.14 | 0.02 | 0.04 |
| `speed_target`, > 21 097 m | 0.38 | 0.24 | 0.20 | 0.05 | 0.00 | 0.13 |

These are defaults in `config.py` (`plan_emphasis_profiles`), overridable like
every other constant. They encode Daniels' phase emphases and Seiler's
easy-dominant distribution rather than being tuned numbers.

`blend_emphasis(goals, cfg) -> tuple[dict[str, float], list[str]]` — primary
gets `plan_primary_goal_weight` (0.6), secondaries split the remaining 0.4
equally; the weighted sum is renormalized to 1. Conflicts: for each secondary,
if the **total-variation distance** from the primary's vector
(`0.5 * Σ|a_i − b_i|`, i.e. 0 identical → 1 disjoint) exceeds
`plan_goal_conflict_threshold` (0.25), append a warning naming both goals.

Total variation rather than cosine distance, deliberately: because every
profile is easy-dominant, cosine distance across all six pairs spans only
0.03–0.24, so any threshold high enough to mean "conflict" would never fire and
any threshold low enough to fire would flag everything. Total variation spreads
the same pairs over 0.13–0.38, and 0.25 cleanly separates the genuinely
competing pairs (`higher_vo2max` vs `endurance_target` 0.38,
`endurance_target` vs short `speed_target` 0.37, `lower_hr` vs `higher_vo2max`
0.32) from the compatible ones (`endurance_target` vs long `speed_target` 0.21,
`lower_hr` vs `endurance_target` 0.15). Verified numerically against the profile
table above.

Also warn
when a plan combines a `speed_target` under 10 K with an `endurance_target`
above HM — every goal shares the plan's single `target_date`, so competing
adaptations on one horizon is the conflict worth naming.

### `feasibility.py`

`assess(goal_target, fitness, today, target_date, current_weekly_m, cfg) -> Feasibility`
with `Feasibility(kind, verdict, required, projected, projected_low,
projected_high, earliest_date, weeks_available, notes)`.

For VDOT-based goals: obtain the projected VDOT band from
`scenarios.project_vdot(fitness, today, target_date_or_default, cfg)` — which
works for every goal kind, including `higher_vo2max` and `lower_hr` that have no
associated race distance — then compare `required_vdot` against it:

| Condition | Verdict |
|-----------|---------|
| `required <= projected_low` | `comfortable` |
| `required <= projected` | `realistic` |
| `required <= projected_high` | `ambitious` |
| otherwise | `out_of_reach` |

Goals with `required_vdot is None` (the bare `lower_hr` form, or `lower_hr`
without HR data) get verdict `not_applicable` and contribute emphasis only;
their tracked metric — efficiency factor and submaximal HR from
`efficiency.py` — is still reported as a trend so progress remains visible.

`earliest_date` solves for the weeks needed at the capped slope:
`weeks = (required_vdot - fitness.vdot) / min(fitness.slope_per_week,
proj_max_vdot_gain_per_week)`, returning `None` when that slope is ≤ 0, with a
note that the current trend does not reach the goal at all. It is reported
whenever the verdict is `ambitious` or `out_of_reach`, and — per decision 4 —
whenever no target date was supplied.

For `endurance_target` (volume-based):
`weeks_needed = ln(peak_required / current_weekly) / ln(1 + plan_max_volume_ramp_pct)`,
inflated by the down-week overhead factor
`(plan_down_week_every / (plan_down_week_every - 1))`. Verdicts follow the same
ladder against `weeks_available`. When `current_weekly` is 0 (no recent
running), verdict is `out_of_reach` with a note to establish a base first.

A plan is always generated regardless of verdict; when the verdict is
`out_of_reach`, sessions target the **projected** fitness, and the report says
so explicitly.

### `periodization.py`

- `recent_weekly_m(activities, today, weeks=plan_volume_lookback_weeks) -> float`
  — trailing mean weekly metres over completed weeks. Anchors everything to
  what the runner actually does now.
- `build_phases(weeks_available, cfg) -> list[Phase]` where
  `Phase(name, weeks, quality_per_week)`. Reserve `plan_taper_weeks` (2) at the
  end, then split the remainder base/build/peak at 40/35/25 %, each at least
  `plan_phase_min_weeks` (2). Short horizons collapse in order: drop `peak`,
  then `build`, appending a warning. Under `plan_min_weeks` (4) the whole
  horizon becomes one `sharpening` phase with a warning that it is too short to
  periodize. Quality sessions per week: base 1, build 2, peak 3, taper 1, each
  capped at `plan_max_quality_per_week` (3).
- `weekly_volumes(current_weekly_m, peak_target_m, phases, cfg) -> list[float]`
  — geometric ramp at `plan_max_volume_ramp_pct` (0.08) per week; every
  `plan_down_week_every`-th week scaled to `plan_down_week_frac` (0.75) of the
  prior week and the ramp resuming from the pre-down value; peak clamped to
  `min(peak_target_m, current_weekly_m * plan_peak_volume_cap_mult)` (1.6×) so
  an aggressive goal cannot prescribe a dangerous jump; taper weeks set to
  `plan_taper_fracs` (0.75, 0.55) of peak. Emits a warning when the clamp binds.

### `sessions.py`

`Session` (frozen): `kind`, `label`, `segments: tuple[Segment, ...]`,
`distance_m`, `duration_s`, `pace_lo_s_per_km`, `pace_hi_s_per_km`,
`hr_lo`, `hr_hi`, `est_trimp`, `notes`.
`Segment(role, distance_m | duration_s, pace_lo, pace_hi, reps)` where `role`
is `warmup` / `work` / `recovery` / `cooldown`.

`build_session(kind, target_m | target_s, vdot, profile, cfg) -> Session`.
Paces come from `zones.pace_zones(vdot)` using the **current** VDOT.
Structures per kind:

| Kind | Structure | Zone |
|------|-----------|------|
| `recovery` | continuous | E (slow end) |
| `easy` | continuous | E |
| `long` | continuous (optionally last `plan_long_mp_frac` at MP when the primary goal is a long `speed_target`) | E, tail M |
| `marathon_pace` | warmup + continuous work + cooldown | M |
| `threshold` | warmup + cruise intervals (`plan_threshold_rep_min`, 8 min, with 1 min jog) or a continuous tempo when total work < 20 min | T |
| `intervals` | warmup + reps of `plan_interval_rep_min` (3–5 min) at I with equal-duration jog recovery | I |
| `reps` | warmup + short reps (`plan_rep_seconds`, 60 s) at R with full recovery | R |
| `checkpoint` | warmup + time-trial at target distance + cooldown | race effort |

Expected HR range inverts the %HRR ≈ %VO₂R relation used in `goals.py`: for the
zone's velocity bounds, `pct_hrr = (vo2_at_velocity(v) - 3.5) / (vdot - 3.5)`,
then `hr = HRrest + pct_hrr * (HRmax - HRrest)`, clipped to `[HRrest, HRmax]`.
`hr_lo`/`hr_hi` are `None` when HRmax/HRrest are unavailable. `est_trimp` uses
the existing Banister coefficients (`cfg.trimp_a`, `cfg.trimp_b`) on the
session's mean HR fraction and duration, so planned load is comparable with
`load.py`'s measured load.

### `week_builder.py`

`build_week(week_index, phase, volume_m, emphasis, constraints, vdot, profile,
week_start, cfg) -> Week` where `Week(week_index, phase_name, start_date,
days: tuple[PlannedDay, ...], volume_m, quality_count, warnings)` and
`PlannedDay(date, weekday, session | None, is_blackout)`.

Placement rules:

1. Available days = `preferred_days` minus blackout dates. A day whose
   `minutes_available` is below `plan_min_session_min` is treated as
   unavailable.
2. The long run goes on the available day with the largest
   `minutes_available`; its distance is
   `min(volume_m * plan_long_run_max_frac, what fits the time budget)`.
3. Quality sessions (count from the phase, kinds drawn by descending emphasis
   weight) are placed to maximize spacing, requiring
   ≥ `plan_quality_hard_gap_days` (2) days from each other *and* from the long
   run. If the available days cannot satisfy the spacing, drop the lowest-weight
   quality session and warn.
4. Remaining volume is distributed over the remaining available days as `easy`
   (or `recovery` on the day immediately after a quality day), keeping easy
   volume ≥ `plan_easy_volume_frac` (0.80) of the week; if the quality
   prescription would breach that, quality volume is trimmed and a warning
   emitted.
5. Every session is capped at its day's `minutes_available`; shrinking is
   logged in `Week.warnings`.
6. A fully blacked-out week yields `volume_m = 0` and no sessions, and
   `weekly_volumes` resumes the ramp from the pre-blackout volume. When a
   blackout run is ≥ `plan_blackout_detrain_days` (7), the post-blackout weeks
   are re-anchored to the `scenarios.detrain`-adjusted VDOT so paces and volume
   restart honestly rather than assuming no loss.

The weekly total is asserted in tests to land within
`plan_volume_tolerance_frac` (0.05) of the target whenever the day/time budget
allows it.

### `readiness.py`

`readiness_score(wellness, daily_load, today, attribution=None, cfg) -> Readiness`
with `Readiness(score, band, components: dict[str, Component],
weights_mode, notes)` and
`Component(value, baseline, z, contribution, weight)`.

The five wellness components are z-scored against the trailing
`ready_baseline_days` (42) of wellness, clipped to ±`ready_z_clip` (2.0) and
mapped to `[0, 1]` via `0.5 + 0.5 * (signed_z / z_clip)`. The two
training-state components (`acwr`, `days_since_hard`) are scored on absolute
scales instead, as noted in their rows:

| Component | Source | Sign |
|-----------|--------|------|
| `hrv` | `hrv_avg_ms`, or `hrv_status` mapped categorically (`balanced` 1.0, `unbalanced` 0.35, `low` 0.20) when the numeric field is blank | higher = better |
| `sleep` | `sleep_score`, falling back to `sleep_duration_s` | higher = better |
| `resting_hr` | `resting_hr` | **lower = better** (sign flipped) |
| `body_battery` | `body_battery_high` | higher = better |
| `stress` | `avg_stress` | **lower = better** |
| `acwr` | `load.acwr_series(daily_load)` latest value | 1.0 inside `[acwr_sweet_low, acwr_sweet_high]`, decaying linearly to 0 over `ready_acwr_decay_width` (0.5) either side. Absolute scale, not z-scored. |
| `days_since_hard` | days since the last run above `ready_hard_hrr_floor` | rises linearly from 0 on the day of a hard run to 1.0 at `ready_days_since_hard_full` (3) days, flat at 1.0 beyond. Not z-scored — it is an absolute recovery-window measure, so the raw ramp is used directly. |

Default weights (`ready_weights`): hrv 0.25, sleep 0.20, resting_hr 0.20,
body_battery 0.10, stress 0.05, acwr 0.15, days_since_hard 0.05.

**Personalization:** when an `attribution` result is passed (from
`factors.attribute_factors`, which only runs with ≥20 scored runs), the
*wellness* component weights are rescaled proportionally to `|importance|` for
the matching feature, renormalized to their original combined mass, then
blended with the defaults at `ready_personalize_blend` (0.5) so a noisy
small-n fit cannot fully take over. Training-state weights (`acwr`,
`days_since_hard`) are never personalized. `weights_mode` is `"personalized"`
or `"default"` and is always stated in the report.

Bands: `green` ≥ `ready_green_threshold` (0.65), `red` <
`ready_red_threshold` (0.40), else `amber`. Missing components are dropped and
the remaining weights renormalized; when no component is available, returns
`score=None, band="unknown"`.

### `day_options.py`

`options_for(planned_day, readiness, vdot, profile, cfg) -> list[SessionOption]`
where `SessionOption(letter, session, rationale, recommended)`.

- **as-planned** — the `week_builder` session. Always present.
- **easier** — same kind downgraded one intensity step (intervals→threshold,
  threshold→marathon_pace, easy→recovery) at `plan_easier_volume_frac` (0.80)
  of the volume. Always present.
- **harder** — next intensity step up, or the same kind at
  `plan_harder_volume_frac` (1.12) volume. Offered **only** when
  `band == "green"`.
- **rest** — offered in place of `harder` when `band == "red"` and the planned
  session is already easy/recovery.

Recommendation: `green` → as-planned (harder listed as a genuine option);
`amber` → as-planned; `red` → the easier variant, or `rest` when the planned
session was already easy. `unknown` → as-planned, with a note that no wellness
data was available. Exactly one option carries `recommended=True`.

### `checkpoints.py`

`schedule_checkpoints(weeks, goal_targets, fitness, today, cs_fit, ref_effort,
cfg) -> list[Checkpoint]` with `Checkpoint(date, week_index, distance_m,
predicted_time_s, predicted_pace_s_per_km, predicted_avg_hr, low_time_s,
high_time_s, tolerance_s, is_goal_race, notes)`.

- Placed every `plan_checkpoint_every_weeks` (3) weeks, on that week's
  first quality day (or its long-run day when the week has no quality
  session), and never inside the taper except for the goal race itself.
- Distance: the largest candidate ≤ half the primary goal distance, where the
  candidates are `plan_checkpoint_distances_m` (3 000 m plus
  `STANDARD_DISTANCES`). When no candidate qualifies — a 5 K goal has no
  standard distance at or below 2 500 m — fall back to
  `plan_min_checkpoint_m` (3 000 m), so a short-goal plan still gets a
  meaningful sub-distance time trial rather than repeatedly time-trialling the
  goal itself. For `endurance_target` goals the checkpoint is that week's
  long-run distance.
- Predicted time from `scenarios.project_to_date(fitness, today,
  checkpoint_date, distance_m, cfg, cs_fit, ref_effort)` — evaluated **at the
  checkpoint's own future date**, not today. `low_time_s`/`high_time_s` come
  from the projection band and `tolerance_s` is half its width.
- Predicted average HR from the predicted pace via the same %HRR relation used
  in `sessions.py`; `None` without HRmax/HRrest.
- When a `target_date` exists, the goal race is appended as the final
  checkpoint with `is_goal_race=True`.

### `plan_reports.py`

`write_plan_report(results, out_dir) -> Path`, mirroring `predict_reports.py`.
Writes `plan.md` plus `plan_overview.csv`, `plan_detail.csv`,
`plan_checkpoints.csv`. Sections:

1. **Goals & feasibility** — each goal, required vs. projected fitness, the
   verdict, and the earliest realistic date when relevant.
2. **Progression overview** — one row per week: phase, target volume, quality
   count, long-run distance, checkpoint marker. Covers the whole horizon.
3. **Next 14 days** — per day: type, distance/time, pace range, HR range, and
   the 2–3 options with the recommended one marked.
4. **Readiness** — today's score, band, per-component contributions, and
   `weights_mode`.
5. **Checkpoints** — date, distance, predicted time/pace/HR, tolerance.
6. **Caveats** — always rendered.

Caveats always include: the plan is a decision aid, not a coach; readiness
personalization derives from attribution that is predictive, not causal;
projections assume sustained load; volume ramps are capped conservatively and
pain/illness overrides any prescription.

`plan_volume.png` renders the weekly volume ramp through the existing
`charts.save_line_chart` — no new chart function needed.

### `cli.py` (extend)

- `run_plan(data_dir, out_dir, spec_path, today, logger=print, cfg=DEFAULTS) -> dict`
  Impure inputs injected, mirroring `run_analysis`/`run_prediction`. Loads
  activities/wellness, derives profile, reuses `_predict_context` for fitness /
  reference effort / CS fit, computes attribution when ≥20 scored runs are
  available, then assembles goals → feasibility → phases → volumes → weeks →
  options → checkpoints → report. Returns
  `{"weeks": n, "report": path, "errors": n}`.
  Each stage is wrapped in an intentional broad `except Exception  # noqa: BLE001`,
  logged and counted, so one failure does not lose the rest of the plan.
- `main()` gains a `plan` subparser: `--data-dir` (default `data`), `--out-dir`
  (default `data/analysis`), `--spec` (default `data/plan_spec.json`),
  `--init` (write a commented template spec and exit 0; refuses to overwrite an
  existing file).

### `config.py` additions

```
# --- Training plan: goals ---
goal_vo2max_default_gain: float = 2.0      # VDOT points when unspecified
goal_vo2_rest: float = 3.5                 # ml/kg/min, VO2R reference
goal_vdot_search_lo: float = 20.0
goal_vdot_search_hi: float = 85.0
plan_primary_goal_weight: float = 0.6
plan_goal_conflict_threshold: float = 0.25  # total-variation distance between emphases

# --- Periodization (Daniels 2014; Pfitzinger & Douglas 2009; Seiler 2010) ---
plan_volume_lookback_weeks: int = 4
plan_max_volume_ramp_pct: float = 0.08     # conservative end of the 10% rule
plan_down_week_every: int = 4
plan_down_week_frac: float = 0.75
plan_taper_weeks: int = 2
plan_taper_fracs: tuple[float, float] = (0.75, 0.55)
plan_phase_min_weeks: int = 2
plan_phase_split: tuple[float, float, float] = (0.40, 0.35, 0.25)  # base/build/peak
plan_min_weeks: int = 4
plan_default_weeks: int = 12
plan_peak_volume_cap_mult: float = 1.6     # peak <= this x current weekly volume
plan_max_quality_per_week: int = 3         # Daniels: 2-3 quality sessions/wk
plan_quality_hard_gap_days: int = 2        # >=48 h between hard sessions
plan_long_run_max_frac: float = 0.30       # long run <= 30% of weekly volume
plan_easy_volume_frac: float = 0.80        # Seiler 80/20 intensity distribution
plan_volume_tolerance_frac: float = 0.05
plan_detail_horizon_days: int = 14
plan_checkpoint_every_weeks: int = 3
plan_checkpoint_distances_m: tuple[float, ...] = (3000.0, 5000.0, 10000.0, 21097.5, 42195.0)
plan_min_checkpoint_m: float = 3000.0
plan_blackout_detrain_days: int = 7
plan_default_session_min: float = 60.0
plan_min_session_min: float = 20.0

# Standard race distances, moved here from cli.py so checkpoints.py can use
# them without importing cli (which would be a cycle).
STANDARD_DISTANCES: tuple[float, ...] = (5000.0, 10000.0, 21097.5, 42195.0)

# --- Session structures ---
plan_threshold_rep_min: float = 8.0
plan_interval_rep_min: float = 4.0
plan_rep_seconds: float = 60.0
plan_long_mp_frac: float = 0.25            # tail of long run at M pace

# --- Daily options ---
plan_easier_volume_frac: float = 0.80
plan_harder_volume_frac: float = 1.12

# --- Readiness composite ---
ready_baseline_days: float = 42.0
ready_z_clip: float = 2.0
ready_green_threshold: float = 0.65
ready_red_threshold: float = 0.40
ready_personalize_blend: float = 0.5       # 0 = defaults only, 1 = attribution only
ready_hard_hrr_floor: float = 0.80         # HRR fraction defining a 'hard' run
ready_days_since_hard_full: float = 3.0    # days for the recovery ramp to reach 1.0
ready_acwr_decay_width: float = 0.5        # ACWR distance outside the sweet spot scoring 0
ready_weights: Mapping[str, float] = MappingProxyType({
    "hrv": 0.25, "sleep": 0.20, "resting_hr": 0.20,
    "body_battery": 0.10, "stress": 0.05,        # <- wellness (personalizable)
    "acwr": 0.15, "days_since_hard": 0.05,       # <- training state (never personalized)
})
ready_hrv_status_scores: Mapping[str, float] = MappingProxyType(
    {"balanced": 1.0, "unbalanced": 0.35, "low": 0.20})
```

`plan_emphasis_profiles` (the table in `goals.py`) lives here the same way, so
every emphasis weight stays auditable and overridable.

Because `AnalysisConfig` is a **frozen** dataclass, mapping-valued fields use
`types.MappingProxyType` defaults: they are accepted as bare dataclass defaults
(no `field(default_factory=...)` needed) and cannot be mutated in place, and
`dataclasses.replace(DEFAULTS, ready_weights=...)` overriding still works —
both verified against this repo's Python 3.12 venv.

One consequence to accept knowingly: `AnalysisConfig` instances are hashable
today (all fields are scalars or tuples) and adding mapping fields makes them
unhashable. Nothing in the codebase hashes a config — there is no `lru_cache`
keyed on `cfg`, no config in a set or dict key — so this costs nothing. The
alternative, storing these as tuples of pairs to preserve hashability, would
make every lookup site noisier for no benefit. If a future cycle needs a
hashable config, convert these two fields to tuples of pairs then.

## Error handling & degradation

| Condition | Behaviour |
|-----------|-----------|
| Spec file missing | Clear error pointing at `plan --init`; non-zero exit |
| Spec invalid (e.g. `speed_target` without distance/time) | `PlanSpecError` naming the offending goal and rule; non-zero exit |
| `fitness.vdot is None` | Fall back to `profile.vdot`; if that is also `None`, emit a **duration + HR-zone** plan with no paces, explicitly labelled |
| HRmax/HRrest missing | `hr_lo`/`hr_hi` and `predicted_avg_hr` become `None`; `lower_hr` goals degrade to their bare emphasis-only form |
| Wellness fields missing | Those readiness components are dropped and remaining weights renormalized; none available → `band="unknown"`, single as-planned option |
| Attribution unavailable (<20 scored runs) | Default readiness weights; `weights_mode="default"` |
| No recent running (`recent_weekly_m == 0`) | Verdict `out_of_reach` with a note to establish a base; plan starts from `plan_min_session_min` sessions |
| `target_date` in the past | Treated as absent, with a warning |
| Horizon < `plan_min_weeks` | Single sharpening phase + warning |
| Goal out of reach | Plan generated against the projected outcome; verdict and earliest realistic date reported |
| Quality spacing unsatisfiable | Lowest-weight quality session dropped, warning recorded |
| Fully blacked-out week | Volume 0, ramp resumes pre-blackout; ≥7 days re-anchors VDOT via `scenarios.detrain` |
| Per-stage failure in `run_plan` | Logged, counted, broad `except Exception  # noqa: BLE001`; remaining sections still render |

## Testing

Mirror modules under `tests/analysis/`; synthetic fixtures, no network, no real
data files. The suite must stay warning-clean (`pytest -W error::FutureWarning`).
Roughly 55 new tests, taking the suite from 126 to ~180.

- `test_plan_spec.py` — JSON round-trip; each validation rule rejected with a
  clear message (`speed_target` missing distance/time, `endurance_target` with
  both, `lower_hr` with HR but no pace, unknown kind, `days_per_week` out of
  range, inconsistent `preferred_days`); blackout date parsing; `--init`
  template loads and validates.
- `test_goals.py` — `speed_target` required VDOT round-trips
  `race_models.vdot_race_time`; the `lower_hr` closed form matches a
  hand-computed value and is monotonic (lower target HR ⇒ higher required
  VDOT); `endurance_target` peak-volume derivation; emphasis vectors sum to 1;
  blend gives the primary the larger share and renormalizes; conflict warning
  fires on opposed emphases and stays silent on compatible ones.
- `test_feasibility.py` — the four-verdict ladder at boundary values;
  `not_applicable` for a bare `lower_hr` goal; `earliest_date` monotonic in the
  required gap and `None` on a non-positive slope; volume-based path for
  `endurance_target`; zero-volume path.
- `test_periodization.py` — ramp never exceeds the cap; down-weeks appear at
  the right cadence and the ramp resumes from the pre-down value; taper present
  and descending; peak clamp binds and warns; phases ordered with each ≥
  `plan_phase_min_weeks`; collapse order on short horizons; sharpening block
  under `plan_min_weeks`.
- `test_sessions.py` — paces derive from the passed (current) VDOT, **not**
  `profile.vdot`; HR ranges monotonic across kinds by intensity; segment
  totals equal the session distance/duration; `est_trimp` rises with intensity
  and duration; `hr_lo/hr_hi` are `None` without HRmax/HRrest.
- `test_week_builder.py` — only available days used; ≥`plan_quality_hard_gap_days`
  between hard sessions and the long run; long run ≤ 30 % of volume and on the
  longest-available day; per-day time budgets honoured with shrink warnings;
  weekly total within tolerance; easy fraction ≥ 0.80; blackout empties the
  week; unsatisfiable spacing drops a session and warns.
- `test_readiness.py` — score monotonic in each component with the correct
  sign (resting HR and stress inverted); ACWR component peaks inside the sweet
  spot; missing components renormalize the remaining weights; no components →
  `score=None, band="unknown"`; attribution rescales only wellness weights and
  sets `weights_mode="personalized"`; blend factor of 0 reproduces the defaults.
- `test_day_options.py` — always ≥2 options; `harder` present only on green;
  red on a quality day recommends the easier variant; red on an easy day offers
  rest; exactly one `recommended=True` in every case.
- `test_checkpoints.py` — spacing matches `plan_checkpoint_every_weeks`; none
  inside the taper except the goal race; predicted time matches
  `scenarios.project_to_date` at the checkpoint's own date (not today);
  `predicted_avg_hr` consistent with the %HRR relation and `None` without HR
  data; goal race appended last when a target date exists.
- `test_plan_reports.py` — all six sections render; the three CSVs are written
  with expected headers; caveats always present; the no-pace fallback plan is
  labelled; `weights_mode` surfaced.
- Extend `test_cli.py` — `plan` end-to-end on synthetic data writes a report;
  missing spec and invalid spec produce clear errors; thin data degrades
  gracefully rather than raising; `--init` writes a valid template and refuses
  to overwrite.
- Extend `test_scenarios.py` — `project_vdot` returns `low <= mid <= high`, the
  band widens with the horizon, the upside slope cap is applied while a negative
  slope is preserved, and `project_to_date` still produces its existing results
  after being refactored to call it (parity, not a rewrite of the old tests).
- Extend `test_config.py` — new constants present with documented defaults;
  `ready_weights` sums to 1.0; every `plan_emphasis_profiles` vector sums to
  1.0; `STANDARD_DISTANCES` importable from `config`; `dataclasses.replace`
  overrides a mapping-valued field.

## Scientific grounding (citations)

- **VDOT, pace zones, phase emphases, quality-session limits:** Daniels,
  *Running Formula* (3rd ed., 2014); Daniels & Gilbert, *Oxygen Power* (1979).
  Already implemented in `zones.py`.
- **Intensity distribution (~80 % easy):** Seiler & Tønnessen (2009); Seiler
  (2010) on polarized training in endurance athletes.
- **Periodization structure, long-run fraction, taper:** Pfitzinger & Douglas,
  *Advanced Marathoning* (2009); Mujika & Padilla (2003) on tapering.
- **Volume progression (~10 %/week ceiling):** widely used injury-prevention
  heuristic; applied here at the conservative 8 % end, with down-weeks.
- **VO₂max interval prescription (3–5 min at ~95–100 % vVO₂max):** Billat
  (2001); Daniels' I-pace.
- **%HRR ≈ %VO₂R:** Swain & Leutholtz (1997); Swain et al. (1994). Basis for
  the `lower_hr` required-VDOT form and all expected-HR ranges.
- **Submaximal HR as a fitness/efficiency marker:** Coyle et al. (1984);
  Mujika & Padilla, *Detraining* I–II (2000) — already used by `scenarios.py`.
- **TRIMP:** Banister; Morton et al. (1990) — reused from `load.py`.
- **ACWR:** Gabbett (2016); Murray et al. (2017). Contested, and already
  labelled exploratory in the foundation — used here only as one bounded
  readiness component, never as a gate.

All numeric defaults live in `config.py` and are overridable via
`dataclasses.replace`.

## Non-goals / YAGNI

- No strength, cross-training, or nutrition prescription.
- No course-elevation-aware planning (GAP handles grade descriptively
  elsewhere).
- No Banister-optimized load allocation — the foundation flags fitness-fatigue
  as fragile at this data scale, so periodization uses published templates
  scaled to the runner instead.
- No deployment, scheduling, or notifications; regeneration is a manual `plan`
  invocation, as the source spec allows.
- No automatic rewriting of `plan_spec.json` — the user edits it and the plan
  follows.
- No separate adherence log; actual training is read from `activities.csv`.
- No multi-athlete support.
