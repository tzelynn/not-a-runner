# Zones that agree

## Problem

On a real history the Trends screen gave an easy pace of 7:43-9:41/km beside a
Z2 ceiling of 163 bpm, but at 7:43/km this athlete's heart rate is about 171.
A run at 8:26/km averaging 162 bpm was labelled "Stuck in the moderate middle".
Three separate causes:

1. `zones.pace_zones` read Daniels' %VO2max fractions as fractions of speed.
   The oxygen-cost curve has a negative intercept, so every zone below 100%
   came out too slow. The 2026-12-17 spec recorded this and left it, because
   correcting it alone makes easy pace too fast in heat.
2. Nothing connected the pace table to the athlete's own heart rate.
3. `classify_session` required 80% of each run's time in Z1-Z2. 80/20 (Seiler
   2010) describes how training is divided over weeks. Applied to one run it
   fails a run that sat one beat above the line.

## Decisions

**Pace zones** solve `vo2_at_velocity(v) = fraction * VDOT`.

**Easy pace** is then slowed, never sped up, to the pace that usually keeps the
athlete's heart rate easy (`heartpace.easy_fast_pace`). Heart rate is regressed
on speed and elapsed time over the steady, flat minutes of the last
`train_recent_days`, each run weighing the same, and solved for the easy limit
at `easy_ref_elapsed_s`. The reverse reading, the median pace of minutes at an
easy heart rate, selects the best days: it gave 7:47/km, where the usual heart
rate is 171. The ratio to Daniels' easy pace is fixed at today's fitness and
carried through a race block (`raceplan.training_zones`), so Today and Race
still share one set of paces.

**A run is easy** if the heart rate it settled at (`runs.settled_heart_rate`,
the time-weighted median after the warm-up) is within `easy_hr_tolerance_bpm`
of the top of Z2. That is the same limit the easy pace is solved for, so the
two cannot disagree by construction. Hard is still a share of time at Z4+ and
is checked first. A last quarter above the limit reads as "Easy, drifted high
at the end", a neutral verdict; decoupling above twice the threshold still
reads as a fade.

**An easy run is never failed on its pace.** Its heart rate already said it was
easy. The `easy_pace` insight counts settled heart rates instead of paces, and
`easy_pace_tolerance_pct` is gone.

**The weekly easy share is unchanged.** It is still time in zone.

**Heart-rate zones** come from a tested threshold heart rate when the user
enters one (`AnalysisConfig.hr_threshold`, Settings, `--threshold-hr`), and
from heart-rate reserve otherwise. A value at or above the highest heart rate
on file is not used, and the payload says so.

## Constants

| Field | Value | Source |
|---|---|---|
| `easy_hr_tolerance_bpm` | 3 | Day-to-day variation of heart rate at a fixed effort is 2-4 bpm: Achten & Jeukendrup 2003, Sports Med 33(7):517-38. |
| `easy_ref_elapsed_s` | 1800 | Heuristic: the middle of an hour's run. |
| `easy_min_minutes`, `easy_min_runs` | 60, 8 | Heuristics: below these the line is not fitted. |
| `_THRESHOLD_HR_ZONE_PCT` | 85/89/94/100% | Friel, The Triathlete's Training Bible. Coaching practice, not a trial result. |

## Measured on one real history (202 runs, 29-31 °C)

Easy pace fitted on the trailing 90 days at the start of each month, then
checked on that month's runs, which the fit had not seen:

| Run pace against the predicted limit | Runs | Settled in the easy range |
|---|---|---|
| more than 30 s/km faster | 116 | 3% |
| 15-30 s/km faster | 12 | 50% |
| 0-15 s/km faster | 8 | 88% |
| at or slower | 11 | 73% |

Few runs were at or slower than the limit, so that row is weak evidence.

Easy went from 7:43-9:41 to 8:19-9:53/km, threshold from 6:29-6:53 to
6:19-6:37/km. Steady runs fell from 48 to 29 and easy ones rose from 18 to 37;
the 136 hard runs did not change.

**The marathon prediction moved from 4:59 to 4:42.** Tanda's model takes mean
training pace, which `raceplan._train_pace` reads off the easy zone. The old
formula gave it 8:42/km and the corrected one gives 7:55/km; the athlete's
actual eight-week mean was 7:20/km. It deliberately reads the table, without
the heat-slowed easy factor. Other distances do not use Tanda.

## Limits

- M, T and I are not adjusted to heart rate. In heat, heart rate at marathon
  pace runs above Z3; Trends prints the usual heart rate beside the target.
- The easy line is solved near the slow end of what has been run, and is
  clipped to it.
- The limit inherits any error in the zones. A threshold test is the remedy.
