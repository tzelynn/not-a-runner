# not a runner

A Mac app that reads your Garmin running history and tells you what to run
this week.

Press **Sync** and it pulls your runs, heart rate, sleep and recovery data
from Garmin Connect, then rebuilds its dashboards on its own:

- **Today**: whether to build, hold or ease off this week, and why; the week
  laid out on the days you actually run; the next run with its pace; at most
  three things to change; and what each recent run said. The next month is one
  click away. With a race saved it counts down to race day and the week becomes
  that week of the race block, eased when your training load says to back off.
- **Runs**: every run, with its pace and heart-rate trace drawn against your
  own training zones, and a comparison with your other runs of the same kind.
- **Trends**: weekly volume and intensity, fitness, training load and
  recovery, on one linked timeline. Recovery is judged against your own normal
  range, and the chart marks where strained begins.
- **Race**: name a race and it predicts your time with a range, builds the
  training block to it week by week, and shows why the prediction differs
  from what a pace calculator would say. The race is re-projected after every
  sync.
- **Details**: every finding, how you compare with published norms for your
  age and sex, and a glossary for every number on screen.

Every threshold is a published value with a citation. Where the evidence is
thin, the app says so on the number rather than hiding it. See
`docs/superpowers/specs/` for the reasoning and sources.

## Privacy

The app runs entirely on your Mac. It listens on `127.0.0.1` only, so nothing
on your network or the internet can reach it, and it uploads nothing. It has
no analytics, no tracking and no account with us. Your Garmin password is kept
in the macOS keychain, never in a file. Your runs, heart rate, sleep and GPS
traces stay in a folder you choose. The local server also checks a per-launch
session key, the `Host` header and a request header, and serves a strict
content-security policy, so a web page you have open cannot drive it.

The app is local by design. Garmin has no consumer OAuth: signing in takes
your e-mail, password and an MFA code. A hosted copy would hold other people's
Garmin passwords along with special-category health data, including GPS
traces that reveal a home address. So there is no hosted mode and no "share"
button. Settings lets you export the dashboards as one offline HTML file,
download all your data as a zip, and erase everything the app stores.

## Running it

You need macOS, [uv](https://docs.astral.sh/uv/) and Python 3.14.

```bash
git clone <this repository>
cd not-a-runner
uv sync
uv run not-a-runner
```

This opens the app in its own window. The first time, enter your Garmin
e-mail and password, your age and sex (these set your heart-rate zones and
the norms you are compared with), then press **Sync**. The first sync fetches
your whole history and can take a while.

On another platform, or for development, `uv run not-a-runner --browser`
serves the same page in your default browser.

### Building a Mac app (optional)

```bash
./scripts/build_mac_app.sh
```

This builds `dist/Not a Runner.app` on your own machine with PyInstaller.
Because you built it yourself, macOS opens it without a Gatekeeper warning.
The bundle is unsigned and not notarised, and it has no auto-update. Rebuild
it after you pull new code.

## Caveats

- **This uses an unofficial Garmin client.** Sign-in goes through the
  community [`garminconnect`](https://github.com/cyberjunky/python-garminconnect)
  library, not a Garmin API. It may break whenever Garmin changes its sign-in.
  Using it may also fall outside Garmin's terms of use, so read them and decide
  for yourself.
- **This is not medical advice.** The training guidance comes from published
  sports-science models and your own data. It is no substitute for a coach or
  a doctor, especially if you are injured, ill or new to running.
- The Garmin export's field mapping has not yet been checked against every
  device. Fields that are still provisional are listed in the caveats the app
  shows.

## Why it's an app you run, not a website you visit

Garmin Connect has no way to authorise a third party — no OAuth, no scoped
token you could grant and revoke. `garminconnect` signs in the way a browser
does: your e-mail, your password, and an MFA code. A hosted version of this
would therefore have to hold **your actual Garmin password**, next to your
heart rate, HRV, sleep, stress and the GPS trace of every run — which, over a
month of morning runs, is your home address. That's special-category data under
the GDPR and notifiable under Singapore's PDPA, and no amount of care makes a
shared server the right place for it.

So there isn't one. The app runs on your machine, talks to Garmin as you, and
writes to your disk.

What that means concretely:

- **It listens on the loopback interface only.** Nothing outside your machine
  can reach it. Passing a routable `--host` is refused rather than obeyed. The native window
  is a view onto that same loopback server, not a way around it.
- **The address carries a one-off key**, regenerated every start, which moves
  into a `HttpOnly`, `SameSite=strict` cookie and out of the address bar. Other
  programs on your machine can't drive the app just by guessing the port.
- **A hostile web page can't reach it either.** Requests must name a loopback
  host — which is what defeats DNS rebinding — and anything that changes state
  must carry the session key in a header, which a cross-site form cannot set.
- **One outbound destination: Garmin.** No analytics, no error reporting, no
  update check, no fonts or scripts from a CDN. The pages are served with
  `default-src 'none'`, so they cannot make a request off your machine even by
  accident.
- **Your password goes to your OS keychain** (Keychain Access, Secret Service,
  Credential Locker), never to a file the app controls. If there's no keychain
  available it refuses to store it rather than writing plaintext. The Garmin
  session token is cached in `~/.garmin_export/`, so the password is read as
  rarely as possible.
- **You can take it all with you, or destroy it.** "Download everything" is a
  zip of the export and the dashboards. "Erase" deletes the export, the
  dashboards, the saved race, the sync watermarks, the cached Garmin tokens
  and — if you tick the box — the keychain entry. There's no copy anywhere
  else, because there's nowhere else.
- **An exported dashboard carries no key.** "Export dashboards as HTML" writes
  one offline file built from the same drawing code, with the data inlined;
  the script that holds the session key is never part of it.

The app stores its settings and your saved race in `~/.not-a-runner/` (or
`$NOT_A_RUNNER_HOME`).
The data directory is configurable; in a checkout that already has `data/`, it
adopts it, so the app and the command-line tools read the same history.

## Command-line tools

The app drives two packages that also work on their own, and write the same
files the app reads:

```bash
uv run garmin-export pull         # Garmin Connect → CSVs in data/
uv run running-analysis analyze   # CSVs → data/analysis/dashboard.json
uv run running-analysis race --race-date 2027-04-11 --race-distance half
```

For the command-line export, put your credentials in a `.env` file
(`cp .env.example .env`, then edit). The app doesn't need one.

- **First run:** logs into Garmin Connect (enter the MFA code when prompted) and
  pulls your history. The session token is cached under `~/.garmin_export/`, so
  you enter the MFA code only once.
- **Later runs:** reuse the cached session and fetch only new activities and
  wellness days.

### `analyze` — the dashboard

`analyze` accepts:

| Flag | Default | Purpose |
|------|---------|---------|
| `--data-dir` | `data` | Where the export CSVs live |
| `--out-dir` | `data/analysis` | Where `dashboard.json` is written |
| `--age` | unset | Age in years (20-79); unlocks the age-banded reference distributions |
| `--sex` | `M` | Selects the TRIMP coefficients and the sex-specific reference distributions |

`--age` and `--sex` aren't in the Garmin export, so without them the "How you
compare" section is empty and the dashboard adds a caveat saying which half is
missing. `--sex` alone still gets you the resting-HR
comparison, which is sex-specific only.

### `race` — project a race and build the block to it

```bash
uv run running-analysis race \
  --race-date 2027-04-11 --race-distance half \
  --goal-time 1:35:00 \
  --unavailable 2027-02-10:2027-02-24 2027-03-01:2027-03-07:0.4 \
  --age 34 --sex F
```

| Flag | Default | Purpose |
|------|---------|---------|
| `--race-date` | *required* | Race day, `YYYY-MM-DD`. Must be at least a week out |
| `--race-distance` | *required* | `5k`, `10k`, `half`, `marathon`, or an explicit distance like `15km` / `15000m` |
| `--goal-time` | unset | Target finish time, `h:mm:ss` or `mm:ss` |
| `--goal-pace` | unset | Target pace per kilometre, `m:ss`. Mutually exclusive with `--goal-time` |
| `--unavailable` | none | `START[:END][:RETAINED]` — a stretch you won't be training normally. Takes several at once, and is repeatable. `RETAINED` is the fraction of normal volume you'll still run (`0` by default, a complete break) |
| `--race-temp-c` | unset | Expected race-day temperature. Without it the prediction is stated as temperate |
| `--data-dir` | `data` | Where the export CSVs live |
| `--out-dir` | `data/analysis` | Where `race_dashboard.json` is written |
| `--age` / `--sex` | unset / `M` | As for `analyze` |

`--unavailable` takes a single date, a range, or a range with a retained
fraction — so `--unavailable 2027-03-01:2027-03-07:0.4` means "that week I'll manage
about 40% of normal volume".

Declare as many periods as you need, either after one flag or across repeated
ones — these are the same block:

```bash
--unavailable 2027-01-12:2027-01-18 2027-02-23:2027-03-01:0.5
--unavailable 2027-01-12:2027-01-18 --unavailable 2027-02-23:2027-03-01:0.5
```

The block reflows around every window, the week after each one is capped rather
than resuming at full volume, and the projection accounts for the fitness every
break costs. Where declared periods overlap, the most restrictive one applies —
a fortnight at 40% containing a week you run nothing empties that week — so the
order you list them in never changes the plan.

A period with a retained fraction is training, and is planned as training: the
week keeps a session menu at its reduced volume (held to one quality session),
and it is charged only the days you are not running rather than a full week of
detraining. A complete break gets no sessions and the full cost.

`race` writes only `race_dashboard.json`; `analyze`'s output is left exactly as
it was. In the app the same inputs are a form on the Race screen (days away can
also be dragged onto the block), the race is saved, and every sync re-projects
it.

## Export output (under `data/`)

| File | Grain | Contents |
|------|-------|----------|
| `activities.csv` | one row per run | distance, duration, pace, avg/max HR, cadence, elevation, calories, power, training effect, VO₂max, running dynamics |
| `activity_splits.csv` | one row per lap/split | per-split distance, pace, HR, cadence, elevation, power — for interval/pacing analysis |
| `activity_streams/<activity_id>.csv` | one row per sample | second-by-second HR, pace, cadence, altitude, GPS, power within a single run |
| `wellness_daily.csv` | one row per day | resting HR, sleep stages + score, stress, body battery, HRV, steps, VO₂max, weight |

Columns Garmin doesn't return for a given row are left blank, so the schema is
stable across runs and loads cleanly into pandas.

## Analysis output (under `data/analysis/`)

| File | Contents |
|------|----------|
| `dashboard.json` | Everything the Today, Runs, Trends and Details screens show: the week (stance, targets, schedule, next run, changes), every run read in plain language with a pace/HR trace for the recent ones, the trend series, the comparisons, findings, glossary and caveats. Every value is carried raw and as a formatted label, so the page never formats a number |
| `race_dashboard.json` | Written by `race`: the predicted time with its range and tier, the week-by-week block and projection, the five models with how far each reached (or why it could not be used), the "why this is not the calculator time" steps, the goal assessment and the caveats |

Both carry a `schema_version`; the app rebuilds a payload whose version, day or
inputs no longer match, so neither ever needs deleting by hand.

### What the analysis computes

Every metric is a published method, and every constant is a cited default in
`running_analysis/config.py` — overridable via
`dataclasses.replace(DEFAULTS, field=value)`.

| Area | Method | Notes |
|------|--------|-------|
| Grade-adjusted pace | Minetti 2002 cost-of-running polynomial | Altitude is rolling-median smoothed; grade clamped to ±45% |
| Temperature | El Helou 2012 / Ely 2007, local linear approximation | Slowdown accrues only above ~10 °C |
| Fitness (VDOT) | Daniels–Gilbert | From your best effort ≥ 1500 m |
| Zones | %HR-reserve Z1–Z5, plus Daniels E/M/T/I/R paces | Needs both HRmax and HRrest |
| Performance index | Grade- and temperature-neutralized speed per fraction of HR reserve | The headline per-run number: same effort, faster ⇒ higher |
| Training load | Banister TRIMP from the HR stream | Sex-specific exponential coefficients |
| Load balance | ACWR (EWMA) and Banister fitness-fatigue | See confidence tiers below |
| Runner type | Critical speed / D' from a linear distance–time fit | Speed- vs. endurance-leaning, or `unclassified` when the fitted efforts weren't maximal |
| Factor attribution | Elastic net over time-series CV + permutation importance | Which wellness metrics track your good days |
| Durability | Aerobic decoupling and HR drift | First vs. second half of a run, split by elapsed time |
| Economy | Efficiency factor (flat-equivalent m/min per bpm) | Trends better than it compares between people |
| Pacing | Negative / even / positive splits | Per run, from the stream |
| Population comparison | Kaminsky 2015 (FRIEND) VO₂max, Tanaka 2001 HRmax, Quer 2020 resting HR | Percentiles for your age band and sex — the only place you're compared to anyone else |
| Best-effort curve | Fastest rolling effort at each of a set of durations, found inside the streams | A 5×1000 m session holds five near-maximal reps that vanish when the run is averaged whole |
| Fitness trajectory | %HR-reserve ≈ %VO₂-reserve (Swain & Leutholtz 1997), through Daniels' oxygen-cost curve | Turns nearly every HR-equipped run into one VDOT observation, anchored to your best maximal effort |
| Race projection | Banister impulse-response fitted to your own history, rolled forward over the planned block | Validated out-of-sample; falls back to a damped trend, then to holding flat |
| Detraining | Mujika & Padilla 2000, two-phase | 4–7% of VO₂max over two to three weeks off; caps every projection tier |
| Race time | Ensemble of Daniels–Gilbert VDOT, an individualised Riegel exponent, critical speed, and Tanda 2011 for the marathon | Combined by confidence; disagreement between them widens the reported range |
| Taper | Bosquet 2007 meta-analysis | Two weeks, volume down 41–60%, intensity and frequency unchanged |

The Today screen leads with a plan rather than the measurements. `plan.py` collapses the
metrics into one decision for the coming week — whether to build, hold or ease
off and why, a volume target and its 80/20 easy/quality split, a session menu
sized from how often you actually run and priced in your own pace zones, the
single next run, and the changes your recent runs asked for. It measures
nothing new and invents nothing: a stance the numbers can't decide is `hold`, a
week with no complete history gets no target, and sessions print without paces
rather than fabricating zones. It also lays the week onto days: the ones you
usually run (or the ones you choose in Settings), the long run on your biggest
day, and never two hard days in a row. Everything after it is the evidence
for it.

Everything the dashboard shows in numbers, it also explains in words. The
insights layer turns the metrics into ranked findings — each with a title, a
detail, an action, a status tier (`good` / `warning` / `critical` / `neutral`)
and a confidence — covering form, ACWR, performance trend, volume, intensity
distribution, easy-pace discipline, durability, efficiency, pacing, heat
response, resting HR, runner type and the factor ranking. A finding the data
can't support is omitted rather than softened.

Every metric on screen also has a glossary entry: units, a hover gloss
at the point of use, a full definition, which way is the better way for the
number to move, what actually moves it, the published reference range where the
literature has one, and a citation. `reference` being absent means the
literature publishes no threshold — not that one was forgotten. Direction is
four-state, so a metric with a target range (ACWR, easy share) is never
labelled "higher is better", and a metric that is a dose, a position or plain
individual variation (TRIMP, percentile, max heart rate) says there is nothing
to chase.

A race projection is a projection *of a plan*, not of a vague trajectory.
`race` builds the block first — phases counted back from race day, weekly
volume ramping no faster than the 10% rule against the highest week so far, a
two-week taper — then converts those planned kilometres into planned training
load using *your own* measured cost per kilometre, and rolls the fitness model
forward over it. Change the plan and the predicted time changes. Sessions are
priced in the pace zones of the fitness each week is projected to have, not the
fitness you have today.

The predicted time itself comes from five published models rather than one,
because no single one is trustworthy across the range: Daniels' VDOT tables,
the same answer re-priced with your own fall-off with duration, a Riegel
extrapolation off your best maximal effort with the exponent fitted to your own
fade, a critical-speed fit where the distance is short enough for one, and —
for the marathon — Tanda's regression on training volume and pace. They're
combined by how confident each is, and how much they disagree widens the
reported range. A model asked to reach a long way past the effort it stands on
is trusted less than one that isn't, and each says how far it reached. Every
model that couldn't be used says why, on screen, rather than quietly
vanishing.

Then the Race screen answers the question a calculator can't: **why this is not the
time the calculator gave you.** A VDOT table is a one-parameter model — one
number fixes your predicted time at every distance, through a fall-off with
duration that is a population average. The published spread in that fall-off is
wide (−4.07 to −9.96 %MAS per e-fold of duration, mean −6.40), and over the
distance from a seven-minute effort to a half marathon it is worth around 9% of
race pace. So the app fits *your* fall-off to *your* best-effort curve,
controlling for how hard each of those efforts was run, and says where it puts
you against the table's assumption.

Two more things no pace model can see are measured the same way. **Durability**
— after two hours of running, measured VO₂peak falls about 7% and threshold
speed about 7%, but the individual range is 0 to 16% — is read off the
heart-rate decoupling of your own long runs, and only your *departure* from
typical is priced in, because the race-fitted models already contain the typical
decline. **Readiness** prices weekly volume and longest run against the
distance, because training volume predicts race time over and above any
pace-based model. Both are reported with their components and their arithmetic,
never as a single unexplained adjustment, and the app says plainly that the
coefficients converting them into race pace are its own model rather than a
fitted one.

Recent runs are read rather than tabulated. Each one is named by session type
(easy, long easy, steady, hard), judged against what that kind of session asks
for, placed against your own recent form for the effort it cost, and given the
one change that would improve the next one — with the underlying GAP, EF,
decoupling, performance index and TRIMP kept one click away rather than in
front of you. A run whose stream can't support the reading says so instead of
receiving a verdict.

Implemented and tested but not yet wired into either dashboard: per-lap split
analysis (`load_splits`) and the per-sample grade-adjustment series
(`gap.gap_series`, `gap.grade_adjust_factor`). Splits are exported but nothing
reads them yet.

### Confidence tiers — read these before acting on the numbers

The dashboards carry a caveats section, and the contested metrics carry their
tier alongside the data:

- **Factor attribution is predictive, not causal.** The sample is small and
  wellness features are confounded (a hard workout both lowers next-day HRV and
  reflects fitness). Coefficients are shrunk; treat the ranking as hypotheses.
  It's skipped entirely below 20 scored runs.
- **ACWR is exploratory.** The ratio is mathematically contested and unstable
  off a low training base.
- **Banister fitness-fatigue is descriptive only.** Its parameters are not
  identifiable at one athlete's data scale — read the shape, not the values.
- **Critical speed** reports its own confidence (`insufficient` / `low` /
  `moderate`), which depends on how many distinct maximal 2–20 min efforts your
  history contains.
- **Population comparisons describe general adults, not runners.** The
  reference cohorts are lab-tested or tracker-measured general populations, so
  each percentile carries its own cohort caveat and citation. Percentiles clamp
  to 1-99 and are flagged as extrapolated outside the published 10th-90th range,
  and max heart rate is placed positionally only — it's individual variation,
  not fitness, so its comparison makes no fitness claim in either direction. Metrics with no published distribution (performance index,
  efficiency factor, TRIMP, ACWR, decoupling) get the glossary's interpretation
  range instead of an invented percentile.
- **The race projection carries its own tier.** `modelled` means the
  impulse-response model was fitted to your history and beat predicting the
  mean out-of-sample; `trend` means it didn't, so the projection is a damped
  extrapolation of your recent form; `insufficient` means fitness is held flat.
  The tier is printed with the number, and no predicted time is ever shown
  without its range.
- **A predicted race time gets no percentile.** Age-graded tables exist, but
  none is shipped here, so it gets the glossary's interpretation instead of an
  invented placement.
- **Your endurance index carries its own tier.** `fitted` means it came from
  your own efforts; `weak` means there were barely enough of them and it is
  mostly the published average; `prior` means there were none long enough and
  the published average is all you get, in which case the endurance-corrected
  model reports itself unavailable rather than repeating Daniels' answer under a
  different name.
- **Durability and readiness are this app's own model.** The magnitudes they
  are sized against are published — Zanini 2025 and Nuuttila 2024 for the
  late-race decline, van Poppel et al. and Vickers & Vertosick 2016 for volume —
  but the coefficients turning them into a percentage of race pace are a
  modelling choice, not a fitted one. The app says so every time it shows
  them, and the total is capped at 12% either way.
- **Durability is not measured without long runs.** Fewer than three runs of an
  hour or more with a usable decoupling reading and no durability adjustment is
  made at all — which the caveats name, because over a long race that is the
  adjustment that matters most.
- **Race predictions assume a flat course in temperate conditions.** Course
  profile isn't in the export and isn't modelled; `--race-temp-c` adjusts for
  heat if you know it.
- **Predictions are only as good as your hardest effort.** Every model needs
  something maximal to anchor on. Without one the app says so explicitly and
  the range widens — a time trial or a race makes every number firmer.
- `temperature_c`, `avg_stride_length_cm` and `split_type` are provisional
  export fields, not yet validated against a real account — and `temperature_c`
  now feeds the fitness estimate and the race-day adjustment as well as the
  performance index.

Metrics degrade rather than guess: a treadmill run with no altitude, a run with
no HR, or a profile with no observable HRmax yields `None` and that run is
skipped, instead of a fabricated number propagating through the dashboard.

## Incremental behavior

- Watermarks are stored in `.sync_state.json` (last activity + last wellness day
  pulled).
- **Activities** always pull full history on the first run.
- **Wellness** on the first run backfills from the date of your earliest
  activity through today, so every training day has matching recovery data.
- Re-running only adds new data: activities dedupe on `activity_id`, splits on
  `(activity_id, split_index)`, wellness on `date`, and per-activity stream files
  are skipped if already present.

Analysis, by contrast, is stateless: both `analyze` and `race` re-read
everything and rewrite their own payload on each run. In the app, a sync is
one job — pull, rebuild the dashboard, re-project the saved race — and if the
pull fails part-way the dashboards are still rebuilt from what is on disk.
The app keeps its own watermarks in `~/.not-a-runner/sync_state.json`.

## Rate limiting & errors

Garmin throttles bulk pulls, so requests use exponential backoff on HTTP
429/5xx and a short pause between calls. A large first pull can take a while.

Each activity and each day is fetched independently: if one fails, it's logged
and the pull continues, then a summary prints (`Done: N activities, M splits,
S streams, W wellness days, K errors.`).

**Recovering detail for activities that errored.** The activity watermark
advances once a run's summary row is written, so a transient splits/stream
failure is *not* retried automatically on the next incremental run. To backfill
that missing detail, delete `.sync_state.json` and re-run — the pull is
idempotent (summaries/splits dedupe, existing stream files are skipped), so it
re-fetches only what's missing.

To force a complete re-pull from scratch, delete both `.sync_state.json` and the
`data/` directory.

**Stream resolution.** Streams are fetched at full resolution. If you ran an
earlier version that truncated long runs, delete the affected files under
`data/activity_streams/` and re-run to re-fetch them at full resolution.

The analysis pipeline is resilient the same way: training load, runner typing
and factor attribution each fail independently, are logged and counted, and the
dashboard is still written. `analyze` prints
`N runs, M scored, K errors` when it finishes; `race` prints
`N runs read, W weeks planned, K errors`, and writes a dashboard naming the reason
even when it can't project at all — a race in the past, or no heart-rate
reserve to derive fitness from.

## Layout

```
src/garmin_export/      # export pipeline  -> garmin-export
src/running_analysis/   # analysis layer   -> running-analysis
src/runner_app/         # the Mac app      -> not-a-runner
src/runner_app/web/     # the page: index.html, app.css, charts.js, render.js, app.js
scripts/                # build_mac_app.sh (optional, local-only bundle)
tests/                  # mirrors garmin_export
tests/analysis/         # mirrors running_analysis
tests/app/              # mirrors runner_app
docs/superpowers/       # design specs and implementation plans
```

The two CLI packages share no code — `running_analysis` reads the CSVs rather
than importing `garmin_export`, so the CSV schema is the only interface between
them. `runner_app` sits on top and calls both, but only through their public
orchestration functions: it decides nothing, so the dashboards it shows are
the ones the commands write.

## Development

```bash
uv sync                                      # the app's dependencies are base dependencies now
uv run pytest -q -W error::FutureWarning     # the whole suite
uv run ruff format .                         # format
uv run ruff check .                          # lint
uv build                                     # sdist + wheel into dist/
```

Verify a packaging change against the built wheel in a throwaway environment,
not just with `uv sync`:

```bash
uv build
uv run --isolated --no-project --with dist/not_a_runner-*.whl not-a-runner --help
```

`CLAUDE.md` describes the module layout and the conventions the code follows.

## Licence

MIT. See [LICENSE](LICENSE).
