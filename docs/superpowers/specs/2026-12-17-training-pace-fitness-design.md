# Training paces from current fitness

## Problem

Today and Race gave one athlete two easy paces for the same week. Race priced
sessions from the projected fitness (`raceplan._project`); Today priced them
from `AthleteProfile.vdot`, the best effort ever run, with no limit on its age.
On a real history that effort was 16 months old and four VDOT above the fitness
152 recent runs support, so "easy" was prescribed at a moderate heart rate.

## Decision

One function decides: `raceplan.training_vdots`. `run_analysis` prices the
profile's pace zones from its first value (the run verdicts, the easy-pace
insight and the week all read those) and each block week from its own.
`build_race_plan` prices its sessions through the same `_pace_vdots`.
`AthleteProfile.vdot` stays the best effort ever run, and is labelled so.

The race prediction is not affected: only session paces go through
`_pace_vdots`, never the trajectory the ensemble reads.

## When the fitted level is not trusted

With fewer than `train_min_runs` (20) observations, or no maximal effort to
anchor the heart-rate scale to, the trajectory keeps its shape but starts from
the best effort in the last `train_recent_days` (90), and from the best ever
only when there is none. Both numbers are this spec's own heuristics, not
published thresholds. 20 was chosen because histories cut to 2-30 runs read one
to six VDOT below an effort in the same data.

## Limits

- `fitness.calibrate` compares heat-neutralised estimates with efforts as run,
  so the level is fitness *in the athlete's usual weather*. The zones' copy
  says so; do not also slow them for ordinary heat.
- The level can sit slightly below a very recent race. No floor was added.
- `zones.pace_zones` reads Daniels' %VO2max as a percentage of velocity, which
  makes every zone slower than his tables. Known, separate, unchanged here:
  correcting it alone would make easy pace too fast in heat.
  Corrected together with an easy pace held to heart rate in
  `2027-01-01-zones-that-agree-design.md`.
