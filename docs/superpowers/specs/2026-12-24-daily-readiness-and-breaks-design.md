# Daily readiness and breaks from running

## What was asked

Check the training plan against the sports-science literature; make it use the
athlete's recovery data and adjust day by day; let them declare a period
without running, with sensible weeks either side; keep the screen uncluttered.

## The audit

| What the plan did | Verdict | Change |
|---|---|---|
| HRV, resting HR and sleep fed a chip and a chart only | Unused evidence | They now decide today's session and can hold or ease the week |
| ACWR above 1.3 eased the week by itself | Not supported (Impellizzeri 2020; Frandsen 2025) | It can stop a week growing, no more |
| Nothing limited a single run | The best-supported injury marker was missing (Frandsen 2025) | Long run capped at 10% over the longest of the last 30 days |
| Every break came back at 60% for one week, then past the old high | Too fast after a long break, too slow after a short one | Return follows the break's length (Daniels) |
| Breaks existed only with a race | Gap | Separate list, with or without a race |
| A recovery week could sit next to a break | Rest on top of rest | Dropped; that week is trained normally |
| The whole quality share was run at threshold | Above Daniels' caps | Threshold ≤10% of the week, intervals ≤8%, the rest of the session easy |
| The hero's next run came from a different rule than the week below it | They could disagree | One schedule feeds both |
| Missed sessions vanished | Gap | Placed once on a later easy day, or let go |
| Taper, 80/20 split, 10% ramp on new highs | Consistent with the literature | Unchanged |

## Today's run

| Reading | Rule | Basis |
|---|---|---|
| Seven-day HRV below, or resting HR above, the athlete's own line | A hard run becomes easy and moves to a later easy day at least `plan_min_hard_gap_days` from other hard days, or is dropped | Vesterinen 2016; Nuuttila 2022 |
| Both, over the week **and** last night, and yesterday was not a rest day | Rest | Heuristic: strictest agreement available |
| Under six hours' sleep last night | A hard run moves; with nowhere to go it stays, by feel | Craven 2022 for the threshold; the response is a judgement |
| One low HRV night alone | Nothing | The trials used rolling means |
| Latest night older than yesterday | Nothing; the page asks for a sync | Heuristic |

The week's stance reads the same signals as at Monday: one flagged stops it
building, both ease it.

On the 577 nights this was tuned against, either weekly mean was flagged on
about 20% of days and both, with last night agreeing, on under 5%. Replaying
200 days of a four-run week changed today's run 13 times.

### How strong this is

Modest. The HRV-guided trials are small (tens of runners), and a meta-analysis
found a small effect on submaximal measures and none that was significant on
performance or VO2peak. What supports the rule is that it costs little: it
moves work, rarely removes it, and never adds any. HRV also falls and sleeping
pulse rises in the luteal phase, so a flag is not always fatigue. That is one
reason a single flagged signal means easy running and not rest.

## Breaks

- **Before:** trained as normal. No distance is crammed in, and a neighbouring
  recovery week is dropped.
- **During:** each day costs what the athlete normally runs on that weekday.
  Keeping a third or more of normal running counts as maintenance (Spiering
  2021), not as a break.
- **After:** five days or fewer need nothing. Six to 28 days: the first half of
  a return as long as the break at 50%, the second at 75%. Longer: 33%, 50%,
  75%. All of it easy. The following week goes back to the pre-break distance
  and the ramp resumes after that.
- **Undeclared:** a gap of six days or more in the runs is treated the same,
  but only as far as the export reaches; days not yet synced are unknown.

Daniels' table is open-ended above eight weeks. Splitting that return into
thirds over at most 56 days is this project's reading, not his.

## Heuristics, named

`break_slack_days`, `ready_max_age_days`, `return_max_days`, the rest-day rule,
and moving (rather than dropping) a gated session. None is a published value.

## Sources, and how they were read

Read directly: Daniels' time-off table (news.vdoto2.com/?p=1285).

From abstracts, search extracts or secondary accounts, **not** full text:

- Daniels, *Running Formula*: return loads and session caps.
- Frandsen et al., Br J Sports Med 59(17):1203-1210, 2025.
- Impellizzeri et al., Int J Sports Physiol Perform 15:907-913, 2020.
- Vesterinen et al., Med Sci Sports Exerc 48(7):1347-1354, 2016.
- Nuuttila et al., Med Sci Sports Exerc 54(10):1690-1701, 2022.
- HRV-guided training meta-analysis, PubMed 34489178.
- Craven et al., Sports Med 52(11):2669-2690, 2022.
- Spiering et al., J Strength Cond Res 35(5):1449-1458, 2021.
- Mujika & Padilla, Sports Med 2000 (detraining).
- Menstrual cycle and vagal activity: PMC6912442, PMC5431053.

## Screen

One line under the next run gives the reading; a changed run says so. One
"Plan a break" link opens one sheet, which replaces the race form's "Days
away". The race timeline's drag writes to the same list.

## Out of scope

Illness and injury assessment, subjective scores, cycle tracking, and any
adjustment that adds training.
