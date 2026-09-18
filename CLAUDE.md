# CLAUDE.md

Guidance for working in this repo. Read this before making changes.

## What this is

One pip-installable distribution (`not-a-runner`) shipping three packages from
`src/`:

- **`garmin_export`** — pulls a user's Garmin Connect history into stable-schema
  CSVs. Incremental, idempotent, resilient to per-item failures.
  Console script: `garmin-export`.
- **`running_analysis`** — consumes those CSVs and produces the training report
  (athlete profile, performance index, training load, progression, factor
  attribution, charts). Console script: `running-analysis`.
- **`runner_app`** — the local-first desktop app: a server bound to the
  loopback interface serving one page that drives the other two and opens the
  reports they write. Console script: `not-a-runner`. Optional install extra
  (`app`), so the two CLI packages keep their tight dependency list.

The first two share no code: `running_analysis` reads the CSVs, it does not
import `garmin_export`. Keep it that way — the CSV schema is the interface
between them. `runner_app` may call both, and calls nothing but their public
orchestration functions; it holds no science of its own.

Design specs and plans:

- `docs/superpowers/specs/2026-09-03-report-and-insights-design.md`
  (the report/insights layer: units, insight catalogue, chart + colour rules,
  and the citation source for the constants added for it)
- `docs/superpowers/specs/2026-07-12-garmin-data-export-design.md`
- `docs/superpowers/plans/2026-07-12-garmin-data-export.md`
- `docs/superpowers/specs/2026-07-12-running-analysis-foundation-design.md`
  (also the citation source for every constant in `config.py`)
- `docs/superpowers/plans/2026-07-12-running-analysis-foundation.md`
- `docs/superpowers/specs/2026-09-06-personalised-race-prediction-design.md`
  (the endurance profile, durability and readiness layer on top of the race
  ensemble, and the citation source for the `ei_*` / `durability_*` / `ready_*`
  constants and the duration-aware maximal-effort gate)
- `docs/superpowers/specs/2026-09-11-prediction-reliability-design.md`
  (why the prediction was both too wide and mis-levelled, the measured
  contribution of every covariate that was tested, and the citation source for
  the `fitness_covariates` block, `race_member_rho_*`,
  `race_horizon_sigma_per_week_modelled` and `race_heterogeneity_warn`)
- `docs/superpowers/specs/2026-09-13-local-app-design.md`
  (why the app is local rather than hosted, the four defences on the loopback
  server, credential custody, and the job model that carries the MFA prompt
  into a web page — the citation source for everything in `runner_app`)

## Environment

Dependencies live in a local virtualenv at `.venv/` (not global — PEP 668).
**Always invoke Python through it:**

```bash
.venv/bin/python -m pytest -q             # run the test suite
.venv/bin/python -m garmin_export pull    # run the export
.venv/bin/python -m running_analysis analyze  # run the analysis
.venv/bin/python -m running_analysis race \
    --race-date 2026-12-13 --race-distance half --goal-time 1:35:00
.venv/bin/python -m runner_app            # open the local app
```

Setup from scratch: `uv sync --extra app` (creates `.venv/` and installs the
project itself in editable mode from `pyproject.toml` + `uv.lock`). **Use the
extra** — a bare `uv sync` installs the two CLI packages only, and the app's
tests import `fastapi`/`uvicorn`, so the suite fails without it. Add deps with
`uv add <pkg>` / `uv add --optional app <pkg>` / `uv add --dev <pkg>`, never by
hand-editing the lock.

**src layout:** the packages live under `src/`, so they are importable only via
the editable install — not because they happen to sit in the cwd. After moving
or renaming a package, re-run `uv sync` or imports will go stale.

Runtime deps are declared in `pyproject.toml`'s `[project] dependencies` and
cover both CLI packages: `garminconnect`, `pandas`, `python-dotenv` (export)
plus `numpy`, `scipy`, `scikit-learn`, `matplotlib` (analysis). `pytest` and
`ruff` are in the `dev` dependency group. Since all three packages ship in one
distribution, anything added to `[project] dependencies` is installed for every
user of any one of them — keep that list tight.

`runner_app`'s own deps (`fastapi`, `uvicorn`, `keyring`) live in
`[project.optional-dependencies] app` for exactly that reason: somebody using
`running-analysis` in a script should not be made to install a web server. A
new app dependency goes in the extra, not the base list.

## Formatting and linting

Ruff is configured in `pyproject.toml` and is the only formatter/linter:

```bash
.venv/bin/ruff format .   # format (single quotes, 88 cols)
.venv/bin/ruff check .    # lint; --fix to autofix
```

Style is whatever `ruff format` produces — don't hand-tune it. Strings use
single quotes; docstrings keep double quotes. Docstrings are Google-style and
required on every public module and function outside `tests/`. `docs/` is
excluded, because ruff also reformats Python blocks inside Markdown and the
design/plan records there should stay verbatim.

`BLE` is in the lint selection so the deliberate broad `except Exception`
blocks must keep their `# noqa: BLE001` comment — that comment is what marks
them as intentional. Don't drop it.

## Packaging

`uv_build` builds all three packages from one distribution:

```toml
[tool.uv.build-backend]
module-root = "src"
module-name = ["garmin_export", "running_analysis", "runner_app"]
```

Every name is required — `module-name` defaults to the single normalized
project name (`not_a_runner`), which would ship an empty wheel here. Entry
points live in `[project.scripts]`. Verify a packaging change with
`uv build` plus an install of the wheel into a throwaway venv, not just
`uv sync`.

## Module map (`src/garmin_export/`)

| File | Responsibility |
|------|----------------|
| `auth.py` | Login: resume from token cache (`~/.garmin_export/`), else fresh login with MFA prompt. `garminconnect` import is **deferred** inside `_default_factory` so the module imports without the dep. |
| `client.py` | `call_with_retry(fn, ...)` — exponential backoff on HTTP 429/5xx. All network calls route through this. |
| `state.py` | Read/write `.sync_state.json` watermarks (`last_activity_start`, `last_wellness_date`). |
| `writers.py` | `append_rows(csv_path, rows, columns, key)` — the ONLY CSV writer. Stable schema + dedupe. |
| `activities.py` | Pure flatteners (`flatten_activity/_splits/_stream`) + column lists (`ACTIVITY_COLUMNS`, `SPLIT_COLUMNS`, `STREAM_COLUMNS`), and fetch functions (`fetch_activities` pagination, `fetch_splits_raw`, `fetch_stream_raw`). |
| `wellness.py` | Pure `flatten_wellness` + `WELLNESS_COLUMNS`, and fetch (`iter_dates`, `fetch_day`). |
| `cli.py` | `run_pull(...)` orchestration + `main()` argparse entrypoint (`pull`). |
| `__main__.py` | `sys.exit(main())`. |

## Module map (`src/running_analysis/`)

Same shape: `loaders.py` is the only reader of the CSVs, `cli.py` holds the
orchestration, and everything between them is a pure metric module.

| File | Responsibility |
|------|----------------|
| `config.py` | `AnalysisConfig` (frozen dataclass) + the `DEFAULTS` instance. Every constant is a published value with a citation in the design spec. Override with `dataclasses.replace(DEFAULTS, field=value)`. |
| `loaders.py` | The only reader of the export CSVs, and the inverse of `writers.append_rows`: reads as strings, blanks → NaN, everything not listed as string/datetime → float. `load_activities` (filters to running by default), `load_splits`, `load_wellness`, `load_stream`, `iter_streams`. |
| `gap.py` | Grade-adjusted pace off the Minetti 2002 cost-of-running polynomial: `grade_adjust_factor`, `gap_series`, `gap_pace` (sec per flat-equivalent km). Altitude is rolling-median smoothed; grade clamped to ±`cfg.grade_clamp`. |
| `environment.py` | `temp_slowdown_pct` and `neutralize_pace_for_temp` — El Helou 2012 / Ely 2007 local linear approximation, zero at or below `cfg.temp_opt_c`. |
| `zones.py` | Daniels–Gilbert VDOT primitives (`vo2_at_velocity`, `pct_vo2max_at_time`, `vdot_from_effort`, `velocity_at_vdot`) plus `hr_zones` (%HR-reserve Z1–Z5) and `pace_zones` (Daniels E/M/T/I/R, in sec/km). Unit discipline: velocity in m/min, time in minutes. |
| `athlete.py` | `AthleteProfile` + `derive_profile`: HRmax from the observed max across activities/wellness (Tanaka `208 − 0.7·age` only as a fallback), HRrest from the `cfg.hr_rest_percentile` percentile of wellness `resting_hr`, VDOT from the best effort ≥ 1500 m, and both zone sets. |
| `performance.py` | `performance_index` — grade- and temperature-neutralized speed per fraction of HR reserve — and `performance_table`, which scores every run it can and silently skips the rest. |
| `load.py` | `trimp_from_stream` (Banister exponential, sex-specific coefficients), `daily_load_series` (calendar-dense, zero-filled), `acwr_series` (EWMA acute/chronic), `fitness_fatigue` (Banister two-component). |
| `efficiency.py` | `efficiency_factor` (flat-equivalent m/min per bpm), `decoupling_pct`, `hr_drift` — the latter two split first vs. second half by elapsed time. |
| `trends.py` | `fit_critical_speed` → `CriticalSpeedFit` (CS = slope, D' = intercept of the linear distance–time fit, plus a confidence tier) and `pacing_strategy` (`negative`/`even`/`positive`/`unknown`). |
| `progression.py` | `progression_metrics` → `perf_trend` (chronological perf_index + 5-run rolling mean) and `pace_duration_curve` (best `avg_speed_mps` per standard distance bucket, matched within 10%); `best_efforts` adds the run each bucket's best came from. |
| `factors.py` | `attribute_factors` → `FactorResult`: elastic-net (`ElasticNetCV`) over `TimeSeriesSplit` CV plus permutation importance, with Spearman collinearity clustering and a hard predictor cap. |
| `runs.py` | `run_detail_table` — the single pass over the streams: one row per run with GAP, perf index, TRIMP, EF, decoupling, HR drift, pacing strategy and time in each HR zone (`hr_zone_seconds`). `perf_table_from_details` / `daily_trimp_from_details` derive what the rest of the pipeline used to recompute. |
| `readouts.py` | `run_readouts` → one plain-language `RunReadout` per run: the session type (`Easy`/`Long easy`/`Steady`/`Hard`), a tiered verdict judged against what that session asks for, the comparison with the athlete's own recent form, and the one change that would improve the next one. `advice_summary` collapses a window's advice by verdict. |
| `insights.py` | `derive_insights` → ranked `Insight(key, title, detail, action, tier, confidence)` findings, plus the aggregates they share with the charts (`weekly_summary`, `intensity_shares`, `zone_totals`, `headline_stats`). |
| `plan.py` | `build_week_plan` → `WeekPlan`: the report's lead section. Collapses the frames above into one decision — a `build`/`hold`/`ease` stance with the numbers behind it, a weekly volume and 80/20 intensity target, a `Session` menu sized from the athlete's own run frequency and priced in their pace zones, the single next run, and the recurring fixes from `advice_summary`. Measures nothing new; every threshold is an existing `AnalysisConfig` field. |
| `glossary.py` | One `Term` per metric the report prints: name, unit, hover gloss, definition, `direction` (which way is better), `improve` (what actually moves it) + `improve_source`, published reference range, citation. `reference=None` means the literature has no threshold, not that one was forgotten. `direction_phrase` / `improve_label` render the two new fields. |
| `norms.py` | The ONLY module that compares the athlete to other people: published percentile distributions by age band and sex (VO₂max/VDOT, HRmax, resting HR), `percentile_of`, `compare`, `placement_verdict` (which direction is favourable, in one sentence), `profile_comparisons`. Tables carry their own citation, cohort caveat, `modelled` and `age_banded` flags. |
| `formatting.py` | Presentation-only value formatting: `fmt_pace` (min/km), `fmt_pace_range`, `fmt_duration`, `fmt_km`, `fmt_pct`, `fmt_ordinal`, `fmt_inline_label`. `None`/NaN → `MISSING` (an em dash). |
| `svgcharts.py` | Hand-built inline SVG: `line_chart` (multi-series, bands, dots mode, `<title>` hover, and an optional per-point `ribbon` for a projection's uncertainty), `column_chart` (`highlight_indices` marks the weeks an athlete is away), `share_bar`, `percentile_strip`, `nice_ticks`. Colours are CSS custom properties, never literals. |
| `html_report.py` | `write_html_report(results, out_dir)` — the standalone `report.html`: inline CSS + SVG, light/dark palettes, the "Your week" plan card, insight cards, charts each paired with a table, the "How you compare" percentile strips and the glossary. `card(..., collapsed=True)` renders a section as a folded `<details>`; everything below the zones uses it. `CSS`, `card`, `table`, `tile` and `esc` are public because `race_html` renders with the same shell. |
| `charts.py` | `save_line_chart` — headless matplotlib (Agg) → PNG. Used by the markdown report only. |
| `reports.py` | `write_report(results, out_dir, cfg)` → `report.md` and `write_race_report(bundle, out_dir, cfg)` → `race_report.md` — assembles the markdown (pipe tables, paces in min/km, same section order as the HTML twin) and writes each result frame out as a companion CSV. Long per-day/per-run frames are written and named, not dumped into the prose. |
| `efforts.py` | `mean_maximal_curve` — the best rolling effort at each duration in `cfg.mmp_durations_s`, found *inside* the streams so a 5x1000 m session's near-maximal reps are visible, and reading only streams that have a row in the (running-filtered) activity frame; `maximal_hr_frac` / `gate_maximal` — the duration-aware "was this maximal" bar; `maximal_efforts` gates the curve on it and adds whole gated runs as candidates; `whole_run_maximal_efforts` is the same list with activity ids, which is what `fitness.calibrate` pairs on. This is what `trends.fit_critical_speed` was built for and never had. |
| `fitness.py` | `vdot_series` — one VDOT observation per usable run, via %HRR ≈ %VO2R (Swain & Leutholtz 1997) through Daniels' own oxygen-cost curve, each row carrying the *conditions* it was observed under (`hr_frac`, `log_duration_s`, `stress_dev` from `stress_baseline`) and `COVARIATE_DIRECTIONS` saying which way each may move the estimate; `calibrate` anchors that scale onto the Daniels axis, pairing each maximal whole run with *its own* estimate and taking the median offset (falling back to peak-against-peak only when no run matches); `garmin_crosscheck` compares with the exported `vo2max` and reports the difference without ever blending it in. |
| `projection.py` | The fitness trajectory in three tiers: `fit_response` (Banister impulse-response, 3x3 tau grid, accepted only if it beats the mean out-of-sample under `TimeSeriesSplit`) → `project`; `trend_projection` (Theil-Sen, clamped, damped onto an asymptote); `hold_projection`. `covariates` centres every `cfg.fitness_covariates` column the series supports and `Covariates.bounds` constrains each to the sign its mechanism allows. The band is `_level_sigma` — `sqrt(xᵀΣx)` off the fitted parameter covariance — plus a tier-dependent horizon term, *not* the residual sd. `detrain` and `apply_detraining` cap any tier at what a break empirically costs. |
| `endurance.py` | The athlete's own Peronnet-Thibault curve: `fit_endurance_index` → `EnduranceProfile` (the endurance index, %MAS lost per e-fold of duration, fitted to their mean-maximal curve with `hr_frac` controlled for, shrunk toward the published −6.40 and clamped to −9.96…−4.07), `sustainable_speed`, `time_for_distance`, `daniels_endurance_index` (what the VDOT table assumes) and `endurance_verdict`. |
| `durability.py` | The two things a pace model cannot see. `measure_durability` reads fatigue resistance off the median decoupling of the athlete's long runs; `assess_readiness` prices weekly volume and longest run against the race distance; `derate` combines them into a signed percentage of race pace, capped, with a sentence per component. The durability part is a *deviation* from typical, because the race-fitted models already contain the typical decline. |
| `racetime.py` | `time_at_vdot` (the brentq fixed point that finally wires up `zones.velocity_at_vdot`), `riegel_exponent`, `tanda_pace`, and `predict_time` — the five-model ensemble. Members declare a `family` and are pooled within it before being pooled across (`_generalised_mean` / `_pool`), only the disagreement their own errors cannot explain is charged (`_heterogeneity`: DerSimonian-Laird `tau²`, Higgins-Thompson `I²`), each member's sigma is grown by how far it extrapolates from its anchor, Daniels is widened by endurance-index mismatch, fitness uncertainty is folded in *in quadrature*, and the `durability` derate is applied last. |
| `raceplan.py` | `build_race_plan` → `RacePlan`: phases back-computed from the race date, weekly volume/intensity/sessions priced in *that week's projected* zones, reflowed around `Window` inactivity. `weekday_volume_shares` reads which days of the week the athlete actually runs, and how far, so a `Window` costs only the days it covers rather than the whole week it touches. `volume_to_trimp` is the loop — planned kilometres become planned load in the athlete's own units, and that drives the projection. `assess_goal` → `GoalAssessment`. |
| `race_html.py` | `write_race_report_html` — `race_report.html`, rendered with `html_report`'s `CSS`/`card`/`table`/`tile` so the two reports cannot drift apart visually. |
| `cli.py` | `_load_context(...)` (the shared load path), `run_analysis(...)`, `run_race(...)` + `main()` argparse entrypoint (`analyze` and `race`). `--age`/`--sex` build the `AnalysisConfig` via `dataclasses.replace`; the race inputs are function arguments, not config. |
| `__main__.py` | `sys.exit(main())`. |

`run_analysis` is the whole pipeline in order: load CSVs → `derive_profile` →
`run_detail_table` (one stream pass) → perf table + per-day TRIMP → ACWR +
fitness-fatigue → `progression_metrics` + `best_efforts` → critical-speed runner
typing → factor attribution → `derive_insights` + `headline_stats` →
`run_readouts` → `build_week_plan` → `norms.profile_comparisons` → PNG chart →
`write_html_report` → `write_report`. The HTML report is written first so the
markdown twin can link to it.

`run_race` is the second pipeline: `_load_context` (shared with `run_analysis`)
→ refusal checks → `efforts.mean_maximal_curve` + `maximal_efforts` →
`trends.fit_critical_speed` → `raceplan.build_race_plan` (which internally runs
`fitness.vdot_series` → `calibrate` (paired on `efforts.whole_run_maximal_efforts`)
→ `projection` → `endurance.fit_endurance_index` + `durability.measure_durability`
+ `durability.assess_readiness` → `racetime.predict_time` per week →
`assess_goal`) → `race_html.write_race_report_html` →
`reports.write_race_report`. It writes only `race_report.*`; `analyze`'s output
is untouched, and a test asserts it byte-identical.

## Module map (`src/runner_app/`)

The app layer. Same discipline as the others: one module owns each concern, and
nothing here decides a number.

| File | Responsibility |
|------|----------------|
| `paths.py` | `Settings` (frozen dataclass: `data_dir`, `age`, `sex`, `email`) plus load/save/normalise. Everything the app writes lives under one directory (`~/.not-a-runner`, or `$NOT_A_RUNNER_HOME`) so "erase everything" is enumerable. Corrupt or partial settings degrade to defaults rather than raising — the app must start so the user can fix them. |
| `credentials.py` | The Garmin password, and only it. `store`/`load`/`clear` over the OS keychain via `keyring`; `GARMIN_EMAIL`/`GARMIN_PASSWORD` stay a *read* fallback, reported as the weaker `source`. With no keychain backend, `store` **raises** rather than inventing a plaintext file of its own. |
| `jobs.py` | `JobRunner` — one background task at a time on a worker thread, a capped log the page polls, and the MFA gate: `request_mfa` is handed to `auth.get_client` in place of `input`, parks the worker on a `threading.Event`, and `submit_mfa` releases it. `cancel_mfa` releases it *without* a code, so a prompt the user cannot answer does not hold the runner for the whole timeout, and `_displace_mfa_prompt` does the same automatically for any job that is not a sync — the analysis and the race projection touch Garmin nowhere and must never sit behind a code box. |
| `tasks.py` | The ONLY module that imports `garmin_export` / `running_analysis`. Wraps `run_pull`, `run_analysis` and `run_race`; parses the race form (`parse_race_params`, `parse_duration`); reads the dashboard's `data_summary`; owns `erase` and `archive`. |
| `security.py` | `new_token`, `host_is_loopback`, `SessionGuard` and `CSP`. The four defences: per-start session token (URL once → `HttpOnly` `SameSite=strict` cookie, stripped from the address bar by a redirect), `Host` allow-list, `X-Session-Token` on every mutating request, and `default-src 'none'`. |
| `server.py` | `create_app(token)` and the route table. Routes validate, delegate to `tasks`, return JSON. No analysis, no formatting. |
| `ui.py` | `PAGE`, `STYLE`, `SCRIPT` — the single page, served from three routes so the policy can forbid inline script. Palette is deliberately `html_report.CSS`'s, so shell and report are one product. |
| `cli.py` | `main()` — argparse, the loopback refusal, `free_port`, the printed URL, `uvicorn.run`. |
| `__main__.py` | `sys.exit(main())`. |

`runner_app` is a front end, not a layer: every button maps to one existing
public function called with the same arguments the CLI would pass, so the
reports it writes are byte-identical to the CLI's.

Tests mirror modules: `tests/` covers `garmin_export` (36 tests),
`tests/analysis/` covers `running_analysis` (618), `tests/app/` covers
`runner_app` (102). Pure logic is unit-tested against fixtures; network is
exercised via injected fakes (no real API in the suite). The app tests are the
exception to "fakes": `tests/app/conftest.py` starts **a real uvicorn server on
a real port** and drives it over real HTTP with `urllib`, because the cookie,
the `Host` check, the CSRF header and the security headers only exist at that
layer and a mocked transport would assert nothing.

## Conventions (follow these)

### Export

- **CSV schema is defined by the `*_COLUMNS` lists.** Each flattener returns a
  dict whose keys are exactly its column list; missing fields are `None`, which
  the writer renders as blank. Never drop or reorder columns. Tests assert
  `set(row.keys()) == set(COLUMNS)` — keep that invariant.
- **All network calls go through `client.call_with_retry`.**
- **Incremental + idempotent:** dedupe activities on `activity_id`, splits on
  `(activity_id, split_index)`, wellness on `date`; stream files skipped if the
  file already exists. Re-running only adds new data.
- **Per-item resilience:** each activity and each wellness day is fetched in its
  own `try/except`; failures are logged via `logger` and counted, never
  aborting the whole pull. The broad `except Exception  # noqa: BLE001` blocks
  are intentional — do not "fix" them into narrow catches.

### Analysis

- **No magic numbers in metric modules.** Every constant lives in
  `AnalysisConfig`, and every metric function takes `cfg: AnalysisConfig =
  DEFAULTS` as its last argument. Adding a tunable means adding a field with a
  spec citation, not a literal at the call site.
- **Return `None`, don't raise and don't return NaN.** A metric whose input
  can't support it — missing column, fewer than N samples, non-positive
  denominator, all-NaN altitude — returns `None`. Callers read `None` as "not
  scored" and skip the run. This is what makes the pipeline survive treadmill
  runs, HR-less runs and partial streams.
- **Contested metrics carry their own confidence tier**, and it travels with
  the result: `df.attrs['confidence']` / `df.attrs['caveat']` on the `load.py`
  frames, `CriticalSpeedFit.confidence`, `FactorResult.caveat`. `run_analysis`
  also assembles `results['caveats']` and `write_report` prints them. Never
  surface ACWR, fitness-fatigue, critical speed or factor rankings without the
  tier attached.
- **Optional stages are best-effort.** `run_analysis` wraps training load,
  critical-speed typing and factor attribution in their own
  `try/except  # noqa: BLE001`, logs, increments `errors` and continues — the
  report is still written. Same philosophy as the export's per-item resilience.
- **`loaders.py` is the only module that touches the CSVs.** Metric modules take
  frames, never paths.

### Report layer

- **Units are formatted at the edge.** Metric modules keep seconds per km and
  metres per second; `formatting.py` is the only place a pace becomes `m:ss/km`.
  Never format a number inline in a report builder, and never print a bare
  `None`/NaN — `formatting` renders it as `MISSING`.
- **Insights carry a tier and a confidence.** `tier` (`good`/`warning`/
  `critical`/`neutral`) sets the ordering and the status colour; `confidence` is
  `observed` only for measured quantities and otherwise inherits the metric's own
  tier (`exploratory`, `descriptive`, or the `CriticalSpeedFit` tier). An
  insight the data cannot support is omitted, never softened.
- **Charts reference CSS custom properties, never colour literals.** That is
  what makes one stylesheet drive both the light and dark rendering of every
  chart. The palette, mark specs and the ordinal-vs-categorical rule are in
  `docs/superpowers/specs/2026-09-03-report-and-insights-design.md`.
- **Every chart has a table twin.** No value may be reachable only by hovering.
- **`report.html` stays self-contained** — inline CSS, inline SVG, no external
  requests, no base64 images.
- **Every printed metric has a glossary `Term`.** Hover text at the point of
  use plus a full entry in "What the terms mean". A term needs a `source`; a
  `reference` range only when the literature actually publishes one.
- **Every term says which way is better and what moves it.** `Term.direction`
  is four-state — `higher` / `lower` / `target` (there is a range, not an
  extreme: ACWR, easy share, pace zones, pacing) / `neither` (a dose, a
  position or individual variation) — and `Term.improve` says what actually
  moves it, headed by `improve_label(direction)`. For a `neither` metric that
  text says there is nothing to chase rather than implying a target. Where a
  term is also benchmarked, its `direction` must equal the `Norm.better` of its
  distribution; `test_glossary` asserts it. Training guidance that does not
  come from the definition's citation carries its own `improve_source`.
- **A percentile never ships without its direction.** `norms.placement_verdict`
  prints which way is favourable and where that leaves the athlete, because a
  20th-percentile resting heart rate is good news and a 20th-percentile VO₂max
  is not. For `better='neither'` it says the placement is a placement, not a
  ranking, and makes no fitness claim.
- **The report leads with the decision, not the measurements.** Section order
  is plan → evidence → reference: `Your week` (the `WeekPlan`), `Where you
  stand` (only the numbers the stance was decided from), the `warning`/
  `critical` insights, the recent-runs readings, the pace zones those sessions
  are run at, then the supporting analysis and the glossary. Everything from
  the supporting analysis down is a folded `_card(..., collapsed=True)` — that
  is presentation only, so nothing may be *omitted* because it is folded, and
  every value still has its table twin. A new finding goes where it changes a
  decision, not at the top because it is new.
- **The plan is derived, never prescribed from thin air.** `plan.py` reads the
  frames the pipeline already produced; a stance the numbers cannot decide is
  `hold`, a week with no complete history gets no volume target, and sessions
  print without paces rather than inventing zones. Adding a session type means
  adding a config field with a spec citation, the same rule as the metric
  modules.
- **The recent-runs table reads the run; the numbers sit behind it.** Each row
  is a `RunReadout` — session type, tiered verdict, why, and the one change
  worth making — with GAP/EF/decoupling/TRIMP moved into a `<details>`
  disclosure (HTML) or a second table (markdown). Judge a run against what its
  session type asks for, never against a universal standard, and give a run
  with no usable zone time an explicit "not enough data" rather than a verdict.
- **Population comparisons only where a distribution is published.** `norms.py`
  is the sole place the athlete is compared to anyone else, and its cohort
  caveat + citation travel with the number the way a confidence tier does.
  Metrics with no published distribution (perf index, EF, TRIMP, ACWR,
  decoupling) get the glossary's interpretation range, never an invented
  percentile.

### Race layer

- **A window costs the days it covers, not the weeks it touches.** Flying out
  on a Saturday does not undo the Tuesday and Thursday already run that week,
  so `raceplan._week_retained_share` weights each day of a plan week by
  `weekday_volume_shares` — the share of a typical week's distance this athlete
  runs on that weekday, read over the same trailing
  `cfg.race_volume_window_weeks` the plan reads volume over. A window covering
  all seven days still returns its `retained` exactly, so a genuine week off is
  unchanged; a window falling only on rest days costs nothing and does not mark
  the week away at all. The return-week cap is priced the same way: scaled by
  what the break actually cost, so a full week off still comes back at
  `cfg.race_return_volume_share` and a two-day trip is not held back as though
  it were one.

- **The plan and the projection are one loop.** `raceplan.volume_to_trimp`
  turns planned kilometres into planned load in the athlete's own units, and
  that is what `projection` rolls forward. A test holds the history identical,
  varies only the plan, and requires the predicted time to move. If that test
  ever passes trivially, the two have come apart and the report is showing a
  plan and a projection that ignore each other.
- **A covariate is a condition of the observation, and it is bounded.**
  `fitness.vdot_series` reads fitness through heart rate, so anything else that
  moves heart rate at a given oxygen cost — intensity, cardiac drift over a
  long run, a high-stress day — biases the estimate and is carried as a
  covariate centred on the athlete's own median. Each one declares the sign its
  mechanism allows in `fitness.COVARIATE_DIRECTIONS`, and `projection._solve`
  enforces it, for the same reason fitness is bounded non-negative and fatigue
  non-positive. An unbounded covariate that happens to trend with a training
  block absorbs the fitness signal instead of the bias: on a fixture whose runs
  grow longer as the athlete gets fitter, a free duration term took +9.8, drove
  `k1` to zero, and left a projection that ignored the plan entirely.
- **A new covariate must earn its place out of sample.** Every wellness field
  in the export was tested against `TimeSeriesSplit`; only `avg_stress`
  survived, and the spec records what each one scored. An in-sample
  correlation is not enough — resting HR had one, at p = 0.015, and its
  coefficient flips sign in the full design.
- **Each uncertainty is counted once, and they combine in quadrature.** The
  members' own errors, the disagreement those errors do not explain, and the
  uncertainty in the fitness estimate are three independent things. Adding a
  raw spread on top of the errors that produced it charges it twice; adding
  half-widths end to end assumes independent errors always land together.
- **No predicted time is printed without its range and its tier.** Same
  contract as `CriticalSpeedFit.confidence`. The tier vocabulary is
  `modelled` / `trend` / `insufficient` for the trajectory and
  `modelled` / `indicative` / `single-model` for the ensemble.
- **Every ensemble member says why it could not be used.** An unavailable
  model prints its `unavailable_reason` in the report rather than vanishing, so
  a single-model prediction is visibly a single-model prediction.
- **`analyze`'s output must not change.** `race` is a separate subcommand
  writing only `race_report.*`; `test_race_cli` snapshots `report.html` and
  `report.md` and asserts them byte-identical afterwards.
- **Per-invocation race inputs are function arguments, not `AnalysisConfig`
  fields.** Config holds tunable science constants with citations; a race date
  is neither. `--age`/`--sex` stay in config as they always were.
- **Level and shape come from different places, on purpose.** Daniels' table is
  a one-parameter model: it is good at the level near the effort the VDOT was
  calibrated from, and structurally blind to how fast *this* athlete fades with
  duration. `endurance.py` measures the shape; `racetime._endurance_member`
  re-runs only the extrapolation on it. Never re-parameterise the table itself —
  the result is neither Daniels' answer nor anyone's.
- **Extrapolation is priced, never free.** Every `PredictionMember` declares the
  `anchor_s` it stands on, and `_price_extrapolation` grows its sigma with
  `|ln(t_race / t_anchor)|`. A member with no anchor is one fitted at the race
  distance itself (Tanda), and it is charged nothing. Adding a member means
  giving it an anchor.
- **A member gets its published error where one exists.** Riegel carries
  `cfg.riegel_sigma_frac` (7.6%, from Vickers & Vertosick's MSE of 380.7 min²),
  not the 2% nominal, because it is measured to be optimistic and would
  otherwise dominate the inverse-variance weighting with an error bar it has not
  earned. Same for Tanda's `tanda_rmse_s`.
- **The durability derate is a deviation, never an absolute.** Daniels, Riegel
  and Tanda are all fitted to race results, so the *typical* athlete's late-race
  decline is already inside them. Subtracting the full published decline on top
  double-counts it. Only the athlete's departure from typical is priced, it is
  signed, and it is capped.
- **The adjustments are reported with their components, never as a total.** The
  "Why this is not the calculator time" card prints the endurance index against
  the one the table assumes, the measured durability, each readiness shortfall
  and what each cost — and says in the same breath that the coefficients turning
  them into a percentage of race pace are this report's own model, not a fitted
  one.

### App layer

- **The app is local, and that is not a preference.** Garmin has no consumer
  OAuth: `garminconnect` signs in with the account e-mail, password and an MFA
  code, so a hosted copy would take custody of users' Garmin *passwords*
  alongside Article 9 / PDPA health data — heart rate, HRV, sleep, stress and
  GPS traces from which a home address is legible. `cli.main` refuses a
  non-loopback `--host` and returns exit status 2. Don't add a hosted mode,
  a `--host 0.0.0.0` escape hatch, or a "share this report" upload.
- **Loopback is necessary and not sufficient.** `127.0.0.1` is an ordinary
  origin to a browser, so a page the user has open can still POST to it, and
  DNS rebinding can make it same-origin. All four defences in `security.py`
  are load-bearing: the per-start session token, the `Host` allow-list (that
  one *is* the rebinding defence, and it is checked before authentication),
  the `X-Session-Token` header on every mutating request, and the CSP. Removing
  any one of them is a security change, not a cleanup.
- **The CSP allows inline style and never inline script.** The report is
  self-contained inline CSS and inline SVG, which is why `style-src` carries
  `'unsafe-inline'`; it contains no `<script>` at all, and neither does the
  app's own page — hence three routes (`/`, `/app.css`, `/app.js`) rather than
  one file. Don't inline a handler "just for this button".
- **The password goes to the OS keychain or nowhere.** `credentials.store`
  raises when there is no backend rather than falling back to a file this app
  controls. The environment stays a *read* fallback only, because that is what
  the CLI has always used, and it is reported to the page as the weaker source
  by name.
- **`tasks.py` is the only module that imports the other two packages**, and it
  calls their public orchestration functions with the arguments the CLI would
  pass — nothing else. A threshold, a unit or a formatting decision appearing
  in `runner_app` means it has been put in the wrong package.
- **One job at a time is correctness, not simplification.** Two syncs race on
  the watermark file; a sync and an analysis race on the CSVs. `JobRunner.start`
  raises `JobBusy` and the route answers 409.
- **A code prompt belongs to the sync that raised it, and to nothing else.**
  Only `sync` signs in to Garmin; the analysis and the race projection are
  written from the CSVs already on disk. A sync parked at the prompt used to
  hold the runner for the whole `MFA_TIMEOUT_S`, so pressing *Project this
  race* was refused while a Garmin code box sat on screen — which reads as the
  race wanting a code that nothing but the sync has ever needed. So
  `JobRunner.start` cancels a standing prompt for any `kind != SYNC`, waits
  for that worker to unwind (`_displace_mfa_prompt`), and logs `DISPLACED_NOTE`
  as the new job's first line; the worker's own farewell goes to its own log,
  which is why the task logger is bound to its `Job` rather than to whichever
  job is current. The page gates the box on `job.kind === 'sync'` for the same
  reason, and a parked prompt no longer counts as busy, so the buttons that
  need no Garmin stay live. A *second sync* is still refused with the message
  naming the block — there the standing prompt is the answer. `cancel_mfa`,
  `DELETE /api/mfa` and the Cancel button remain the way out when there is no
  other work to displace it with.
- **Erasure must stay enumerable.** Everything the app writes goes under the
  app home or the configured data directory, so `tasks.erase` can name all of
  it. A new file written anywhere else has to be added to `erase`'s target list
  in the same change.
- **The page and the script must agree about the DOM.** There is no browser in
  the suite, so a missing element id throws on load and leaves a blank page
  that nothing else would catch. `tests/app/test_ui.py` asserts every `$('id')`
  the script reaches for exists in `PAGE`, and that every tab has a panel.
- **`hidden` only hides while no author rule sets `display`.** The script hides
  with the `hidden` property, and author declarations beat the browser's own
  `[hidden] { display: none }` whatever their specificity — so `.mfa`'s
  `display: flex` meant the Garmin code box was on screen for *every* job,
  including a race projection that signs in to nothing. `STYLE` therefore opens
  with `[hidden] { display: none !important; }`, and nothing else may declare
  `display` with `!important` — that ties on specificity and hands the decision
  to source order. `test_ui` asserts both.

### Both

- Tests must verify real behavior (real file I/O, real control flow), not mock
  echoes. Keep test output pristine — warnings are treated as failures via
  `.venv/bin/python -m pytest -W error::FutureWarning`.

## Non-obvious gotchas (learned the hard way)

### Export

- **Token save is `client.garth.dump(dir)`**, NOT `client.garth_dump(...)` (the
  latter does not exist on `garminconnect==0.2.25`). `tests/test_auth.py` has a
  drift-guard test that instantiates the real `Garmin()` and asserts the methods
  `auth` relies on exist — keep it; it's what catches mock/reality drift.
- **`fetch_stream_raw` passes `maxchart`/`maxpoly=1_000_000`.** The library
  defaults (`maxchart=2000`) silently truncate runs longer than ~33 min. Don't
  remove these kwargs.
- **`writers.append_rows` uses `pd.DataFrame(rows, dtype=object)` and
  `.where(notna, "")`** (not `.fillna`). This prevents pandas from coercing
  integer IDs to `"123.0"` and avoids a downcast FutureWarning. Don't revert.
- **It enforces the schema with `.reindex(columns=columns)`**, not by assigning
  missing columns in a loop. The frame still shares blocks with what it was
  concatenated from, so per-column assignment trips pandas'
  `ChainedAssignmentError` FutureWarning (a real failure under
  `-W error::FutureWarning`). One `reindex` both adds and drops columns.
- **First-run wellness backfills from the earliest activity's date** (product
  decision — every training day gets matching recovery data). If the activities
  fetch fails on a first run, `run_pull` skips the wellness backfill so the
  watermark isn't poisoned; a later successful run backfills correctly.
- **Today's wellness is fetched but not marked synced** (`if day < today`), so
  the still-finalizing current day is re-fetched and overwritten next run.

### Analysis

- **`gap_pace` returns `None`, not NaN, when altitude is all-NaN** (treadmill
  runs). The guard is the `np.isfinite(adj_dist)` check on the summed
  grade-adjusted distance — without it every downstream metric inherits a NaN
  that no `is None` check catches.
- **`charts.py` calls `matplotlib.use('Agg')` before importing `pyplot`**, and
  the `# noqa: E402` comments on the imports below it are what keep that legal.
  Don't reorder the imports or drop the noqa — importing pyplot first picks a
  GUI backend and the chart write fails headless.
- **`cli._build_factor_feature_table` merges on a derived string `date_key`**,
  not on the datetime columns. `perf_table['start_time_local']` and
  `wellness['date']` can carry incompatible dtypes depending on how each frame
  was built, and a raw dtype-mismatched merge raises `ValueError`. Don't
  "simplify" it back to a direct merge.
- **`zones.pace_zones` solves `vo2_at_velocity(v) == vdot` directly with
  `brentq`** for vVO2max, rather than calling `velocity_at_vdot`. Going through
  the time-based helper reintroduces the `pct_vo2max_at_time` term and gives
  wrong zone bounds.
- **`factors.attribute_factors` is gated on ≥ 20 scored runs** in `run_analysis`,
  and internally sets `n_splits = max(2, min(cfg.attr_n_splits, len(df) // 20))`.
  It also drops all-NaN-after-coercion columns *before* the median fill —
  a column with no median to fill from otherwise poisons the design matrix.
- **`progression_metrics` returns `perf_trend` already sorted** by
  `start_time_local`, and the chart plots it in frame order. If you rebuild that
  frame, keep the sort or the trend line zig-zags.
- **TRIMP's female coefficients (`0.86`, `1.67`) are hardcoded** in `load.py`;
  `cfg.trimp_a`/`trimp_b` hold the male defaults and `cfg.sex` selects between
  them. Both branches are covered by tests — keep it that way.
- **`derive_profile` degrades to `None` rather than guessing.** With no observed
  max HR and no `cfg.age`, `hr_max` is `None`, which makes `performance_index`,
  TRIMP and the HR zones all `None`/empty. That's intended: a fabricated HRmax
  would silently mis-scale every performance number.
- **`run_analysis(..., today=...)` is accepted and documented but not yet used.**
  It's reserved for date-bounding the analysis window. Don't delete the
  parameter (`main()` passes it) and don't assume it filters anything.
- **`pd.Timedelta(days=n)` trips a numpy DeprecationWarning** under numpy 2.5
  ("the 'generic' unit for NumPy timedelta is deprecated"), and so does
  `pd.Timedelta('28D')`. `insights.py` uses `pd.Timedelta(n, unit='D')`, which
  is the warning-free spelling. Don't "simplify" it back.
- **A negative critical-speed intercept is not a D'.** It means the fitted
  efforts weren't maximal, so both `insights._runner_type_insight` and
  `cli.run_analysis`' `runner_type` report "unclassified" rather than picking
  speed- or endurance-leaning off a nonsense number. The `d_prime <= 0` branch
  in each is deliberate.
- **The intensity share bar uses an ordinal blue ramp, not categorical slots.**
  Easy/moderate/hard is an ordered scale, and the categorical yellow+orange pair
  fails the colour-separation floor when both are on screen. `svgcharts.share_bar`
  therefore takes an explicit CSS colour rather than a palette slot number.
- **`svgcharts.line_chart` clamps a non-negative scale at zero** (it would
  otherwise pad 8% below the minimum and draw a `-50 TRIMP` gridline), and thins
  hover targets to `MAX_HIT_TARGETS` per series — without that the 460-day daily
  frames alone pushed `report.html` past 350 KB.
- **`norms` percentiles clamp to 1-99 and flag extrapolation.** The published
  tables stop at the 10th and 90th; `percentile_of` extrapolates with the
  outermost segment's slope but clamps, and `Comparison.extrapolated` makes the
  report say the figure is an extrapolation. Don't widen the tails — they are
  not in the source.
- **`Norm.better` is tri-state (`higher`/`lower`/`neither`), not a bool.** Max
  heart rate is individual variation, not fitness: it is placed positionally
  and must make no fitness claim. A bool forces a wrong direction on it.
- **Reference distributions need `cfg.age`/`cfg.sex`, which the Garmin export
  does not contain.** With them unset the section renders an empty state naming
  `--age`/`--sex` rather than disappearing, and `run_analysis` adds a caveat
  naming exactly which half is missing. `resting_hr_norm` needs only sex, so a
  partial section is the normal no-age result.
- **The distribution strip's geometry is bounded by its viewBox.** `bar_y =
  height - 54` leaves room for the value tick *and* the percentile label below
  it; shrinking the height without moving `bar_y` pushes the labels outside the
  viewBox, where they silently vanish. `tests/analysis/test_svgcharts.py` has a
  bounds test — keep it.
- **Glossary prose is report text, so it collides with report assertions.** The
  D′ entry deliberately says "speed bias"/"endurance bias" rather than
  "speed-leaning"/"endurance-leaning", because `test_cli` asserts the latter
  never appear when the critical-speed fit is unclassified.
- **An effort is a *lower bound* on fitness, so `max` is the operator, never
  `mean` or `median`.** The mean-maximal curve contains short windows cut from
  inside longer efforts — the first minute of a 20-minute time trial is run at
  20-minute pace — and `vdot_from_effort` on those lands far below what the
  athlete owns. Averaging over them dragged `fitness.calibrate` 6.9 VDOT below
  reality; taking the best discards them. Same reason `athlete.derive_profile`
  maximises. `efforts.maximal_efforts` deliberately returns weak candidates
  rather than trying to filter them, because every consumer takes the best.
- **`racetime`'s Riegel member is anchored on an HR-gated effort, not just the
  longest one.** Riegel extrapolates *from a race*; fed an easy long run it
  produces a confident, meaningless number that then drags the ensemble. With
  no maximal effort the member reports itself unavailable instead. The exponent
  is still fitted from the whole curve — that is about shape, not level.
- **`projection.apply_detraining` exists because Banister makes time off look
  like a taper.** Fatigue decays at tau ~ 7 d and fitness at tau ~ 42 d, so a
  fortnight away projected the *fastest* fitness of the whole block. That is
  the model extrapolated outside what it was fitted on; Mujika & Padilla
  measured the opposite. Every tier is capped at the empirical decay. Don't
  remove it because the impulse-response "already handles" inactivity.
- **The duration confound is bigger than the intensity one, and points the
  other way.** Heart rate drifts up through a long run at a fixed oxygen cost,
  so a two-hour run's average overstates what its pace was bought at and the
  inverted VDOT comes back low — Spearman −0.60 against the estimate on a real
  history, against +0.23 for intensity. Without `log_duration_s` in the design
  the projection scored R² = −0.10 out of sample, was correctly refused, and
  the whole pipeline fell to the `trend` tier on a history dense enough to
  deserve better. Don't drop it, and don't let it go unbounded.
- **`projection._trend_inputs` must not read the level off the last run.** The
  per-run estimate scatters by 2-3 VDOT. On a real history the last run was a
  long easy one reading 26.7 against a fitted 31.3, and the race prediction
  inherited the difference — about fifteen minutes of a half marathon. The
  level is the Theil-Sen line at the last date, on the covariate-residualised
  series, and its error is `sd/sqrt(n)`, not `sd`.
- **`fit.sigma` is not the uncertainty in the athlete's fitness.** It is the
  scatter of one *further* run; a hundred runs scattering ±2.7 pin the level to
  ±0.3. Using it as a projection band, or standing in for it with a flat
  `race_horizon_sigma_per_week`, was the single widest contributor to the
  reported interval. `projection._level_sigma` propagates the parameter
  covariance instead.
- **A raw member spread is not between-model heterogeneity.** Members carrying
  a ±14 minute sigma are *expected* to land 14 minutes apart, so
  `(max − min)/2` charges that spread twice. `racetime._heterogeneity` gives
  the excess their own errors do not explain, and on a real history it was
  exactly zero while the raw rule was charging nearly nine minutes. `I²`, not
  raw spread, is what tiers a prediction down.
- **The ensemble members are not independent, and GLS is not the fix.** The
  endurance-corrected member *is* the Daniels member with a shape correction,
  so they share a `family` and are pooled into one vote. A full
  generalised-least-squares solve over that correlation assigns one of them a
  negative weight and returns a time faster than every model in the ensemble —
  `test_the_combined_time_is_never_outside_what_the_models_predicted` holds the
  line. Weights stay non-negative; the correlation is spent on the interval.
- **`fitness.vdot_series` rises with intensity as well as with fitness** — the
  same athlete reads ~44 off an easy run and ~48 off a threshold run. `hr_frac`
  travels on every row and enters `projection`'s design matrix centred on the
  athlete's own median, so a block of hard sessions is not read as a fitness
  gain. Don't drop the covariate.
- **`projection.fit_response` returns `None` rather than a weak fit.** It is
  scored out-of-sample under `TimeSeriesSplit` and rejected unless it beats
  predicting the mean. `test_projection` has a test that fits it to pure noise
  and requires refusal — without that the `modelled` tier means nothing.
- **A `Window` is a range of days, and plan weeks almost never line up with
  it.** Plan weeks start on whichever weekday the plan is built, so a Monday-to-
  Sunday trip straddles two of them and a Saturday departure lands in the middle
  of one. Zeroing every week a window touches therefore deleted training the
  athlete would actually have done: on a real history, leaving on a Saturday
  blanked a week whose Sunday long run, Tuesday and Thursday were all behind it,
  costing 94% of a week that in fact lost 6.5%. The weekday profile is measured
  volume, not run count — one athlete's Sunday is 43.5% of their week — so the
  weighting has to be by distance.
- **`raceplan.weekly_volumes` ramps against the highest week so far, not the
  previous week.** That is what the 10% rule governs (new highs), and it stops a
  recovery week stalling the block or a week off resetting the progression to
  zero — which it did, producing a return-from-layoff week of 0 km.
- **Readiness is read per week, off the plan up to that week.** It is the
  volume *behind* the race, so `raceplan._readiness_for` gives week `i` the
  trailing `cfg.race_volume_window_weeks` of the plan — the same window Tanda's
  regression reads — and the longest run the block has built to by then. Held at
  the block's final value it leaked backwards: a race further away raised the
  peak, which made *this* week's prediction faster on mileage nobody had run.
  It is also why `durability.assess_readiness`' sentences say "the eight weeks
  into the race" rather than "you are averaging" — the number is the plan's, and
  claiming it as the athlete's current mileage is simply false.
- **A constant `hr_frac` column makes `projection`'s design matrix singular**
  (it duplicates the intercept). `_design` zeroes it in that case; without this
  scipy emits a `RuntimeWarning` from inside `lsq_linear`.
- **`loaders.iter_streams` yields every stream file, rides included.**
  `load_activities` filters to running; `iter_streams` reads the directory. A
  bike ride sits on the mean-maximal curve at four or five metres per second and
  makes Riegel, critical speed and the endurance profile all answer about a
  bike. `efforts.mean_maximal_curve` therefore skips any stream with no row in
  the activity frame — but only when that frame is non-empty, so passing an
  empty one still disables the filter rather than discarding everything.
- **The maximal-effort gate has to fall with duration.** Nobody holds 90% of
  heart-rate reserve for two and a half hours. Held flat, `race_maximal_hr_frac`
  silently defines "maximal" as "short", so a history whose best evidence is a
  race-pace half marathon is treated as having no maximal effort at all: Riegel
  reports itself unavailable and `fitness.calibrate` never anchors.
  `efforts.maximal_hr_frac` scales the bar by `zones.pct_vo2max_at_time`
  relative to its value at `cfg.race_maximal_ref_s`, so below ten minutes the
  bar is *exactly* the flat 0.90 it always was and only long efforts are
  relaxed. Don't flatten it, and don't raise the short end — the %VO2max curve
  exceeds 1.0 below about eleven minutes, and capping it at 1.0 would imply an
  average heart rate equal to HRmax, which no real window reaches.
- **`fitness.calibrate` maximises on the effort side and pairs on the estimate
  side.** An effort is a lower bound, so `max` is right for it (see above). The
  heart-rate estimate is *not* a lower bound but a noisy estimate, and the
  maximum of a noisy estimate is its worst reading — on a real history the
  per-run offsets clustered inside ±1 VDOT while max-against-max was 12 out,
  which dropped a projected half marathon by an hour and a quarter. Pass
  `efforts.whole_run_maximal_efforts` so each effort meets its own run's
  estimate. Only *whole runs* are pairable: a window cut out of a run is faster
  than the run it came from.
- **Shrinking or clamping a fitted slope invalidates its intercept.**
  `endurance.fit_endurance_index` refits the level by least squares with the
  final index held fixed. Without that step, a curve whose raw index came back
  at −16 gets clamped to −9.96 while keeping the intercept the steep fit
  justified, and the resulting curve sits above every effort it was fitted to —
  predicting a race faster than anything in the history. There is a test for
  exactly this.
- **The endurance index rises and falls with effort as well as with endurance.**
  The curve's long points are usually easy long runs and its short ones hard
  sessions, so a raw fit reads a drop in *intensity* as a collapse in endurance
  and lands outside the published range. `hr_frac` enters the design matrix for
  the same reason it does in `projection._design`. Don't drop the covariate, and
  don't fit a curve with no heart rate on it at all.
- **`pandas` must stay >= 2.3 while `requires-python` is `>=3.14`.** 2.2.3 has
  no cp314 wheel; installers build it from source and that build segfaults in
  `pd.date_range`, taking out every analysis module that touches a date index
  (`load.daily_load_series` first). 2.3.3 ships an official cp314 wheel. Don't
  pin back.

### App

- **`load_dotenv()` searches upward from the calling module's own file, not the
  cwd.** In a checkout that means `credentials.load` finds the repository's
  `.env` whatever directory the app was started from, so a test asserting "no
  credentials configured" has to stub `dotenv.load_dotenv`, not just clear the
  environment and `chdir`.
- **The launcher's `print` calls pass `flush=True`.** Python line-buffers to a
  terminal but block-buffers to a pipe, so without it the URL — the one thing
  the user needs immediately — sits in the buffer until shutdown whenever the
  output is redirected. `tests/app/test_cli.py` asserts the address is printed.
- **The session token is compiled into `/app.js`, not read from the cookie.**
  The cookie is `HttpOnly` and must stay that way, so the page cannot read it;
  the script route is itself cookie-gated, and `SameSite=strict` means a
  cross-site `<script src="…/app.js">` arrives without the cookie and is
  refused before the handler runs. Don't "simplify" this by dropping
  `HttpOnly`.
- **`/download/{name}` matches against the directory listing, it does not join
  onto it.** `next(p for p in out_dir.iterdir() if p.name == name)` cannot
  express a path at all, so traversal is impossible by construction rather than
  by a check that has to be right. Don't replace it with `out_dir / name` plus
  a `resolve()` guard.
- **The `Host` check runs before authentication.** A rebinding attack that also
  had the cookie would otherwise pass; ordering is the whole defence. The test
  sends a valid cookie *and* a hostile `Host` and requires a 403.
- **`JobRunner.request_mfa` has a timeout and uses it.** Without one, a user
  who closes the tab at the MFA prompt leaves a worker thread parked forever
  holding the "busy" flag, and every later sync is refused with 409 until the
  process is restarted.
- **`JobRunner.request_mfa` has a timeout, and a timeout is not an exit.** The
  timeout stops a closed tab parking a worker forever, but five minutes of
  refused work is still five minutes, and the refusal arrives while the code box
  is still on screen. `cancel_mfa` sets the same event with no code and a
  `_mfa_cancelled` flag, so the worker raises a message saying the sync stopped
  and that the export on disk needs no sign-in to analyse. Starting an analysis
  or a race projection now does the same thing on the user's behalf, so the
  five minutes are never spent on work that needed no code.
- **The task logger is bound to its own `Job`.** A displaced worker unwinds out
  of `request_mfa` *after* the job that displaced it is already current, so a
  logger reading `self._job` wrote the cancelled sync's error and traceback
  into the race's log — a Garmin failure reported by a run that never signed
  in. `start` hands the task an `emit` closed over its own `job`; `self.log`
  stays for the runner's own lines.
- **A job's result must be JSON-safe.** `run_race` returns a summary whose
  values are plain scalars and strings — if a future stage returns a frame or a
  dataclass, the `/api/job` response fails to serialise and the page hangs on
  "working" with no error. Convert at the `tasks.py` boundary.

## Output

### Export (under `data/`, gitignored)

`activities.csv` (per run), `activity_splits.csv` (per lap),
`activity_streams/<activity_id>.csv` (per sample), `wellness_daily.csv` (per day).

### Analysis (under `data/analysis/`, gitignored)

`report.html` (the report to read, in the order a runner needs it: the week to
run — stance, volume and intensity targets, the session menu with paces, the
next run and the changes worth making — then the numbers that decided it, the
findings that ask for a change, the recent runs read in plain language, the
pace and HR zones, and, folded away, the performance/load/intensity charts,
how you compare to published distributions for your age band and sex, factor
attribution, a glossary of every term and the caveats), `report.md` (the
plain-text twin — same order as pipe tables, with the per-day and per-run
frames left to the CSVs beside it),
`factor_importances.csv`, `progression_<name>.csv`, `training_load_<name>.csv`,
`run_detail.csv`, `weekly_summary.csv`, and `perf_trend.png`.

The `race` subcommand writes its own pair beside them and touches nothing else:
`race_report.html` (the race to run — predicted time with its range, why it is
not the time a VDOT calculator gives (your endurance index against the one the
tables assume, your measured durability, and what your volume and longest run
support), whether the goal is on and what would change it, the week-by-week
route there with a fan chart, and, folded away, the block week by week, the five
models behind the prediction with how far each had to extrapolate, the glossary
and the caveats), `race_report.md` (the plain-text
twin), plus `race_projection.csv` and `race_block.csv`.

### App (under `~/.not-a-runner/`, or `$NOT_A_RUNNER_HOME`)

`settings.json` (data directory, age, sex, e-mail — never a password) and
`sync_state.json` (the watermarks; the app's own copy, so it does not depend on
the cwd the way the CLI's `./.sync_state.json` does). The data directory itself
is wherever settings point — a checkout's `data/` is adopted on first run when
it already holds an export, otherwise `~/.not-a-runner/data`.

The Garmin password is in the OS keychain under service `not-a-runner`, and the
OAuth token cache stays where the export package puts it, `~/.garmin_export/`.
`tasks.erase` removes all four; `tasks.archive` zips the data directory.

## Status / known follow-ups

- Fully unit-tested (756 tests: 36 export + 618 analysis + 102 app).
- **The local app is built** — `src/runner_app/`, console script
  `not-a-runner`, spec at
  `docs/superpowers/specs/2026-09-13-local-app-design.md`. It has been run
  against the real 176-run export: the page, both reports, the archive and the
  erase path all work. **The sync button has not been driven through a real
  Garmin login** — the credential and MFA paths are covered by unit tests with
  injected fakes, not by a live account, so `JobRunner.request_mfa` standing in
  for `input` is the thing to watch on the first authenticated run.
- **`garmin_export` has not yet been run against a real Garmin account** — the
  flattener field names are based on documented `garminconnect` shapes and
  should be validated on the first authenticated run. Candidates to confirm
  then: `split_type` (`lapDurationType`/`intensityType`), `temperature_c` unit,
  `avg_stride_length_cm` unit. `running_analysis` consumes
  `temperature_c` (performance index) and `split_type`, so those three are
  provisional inputs to the report as well — the caveat list says so.
- `running_analysis/` predates ruff being applied to it: **89 lint violations
  in `src/running_analysis/`, 107 repo-wide** (double quotes, missing docstrings,
  long lines), all in the pre-ruff modules — the report/insights modules added
  since are clean. `garmin_export/`, `runner_app/` and `tests/app/` are clean.
  Worth a dedicated formatting pass
  — don't mix it into a feature change (and note `ruff format src/running_analysis/`
  rewrites every pre-ruff file's quotes, so run it deliberately, not as a
  side effect of touching one module).
- Implemented and tested but **not yet wired into `run_analysis`**:
  `loaders.load_splits` / `load_stream`, `gap.gap_series`,
  `gap.grade_adjust_factor` and
  `performance.performance_table` (superseded by `runs.perf_table_from_details`,
  kept as public API). `efficiency.py` and `trends.pacing_strategy` are now
  wired via `runs.run_detail_table`. Splits are exported but nothing reads them
  yet — per-lap interval analysis is the obvious next feature.
- Race prediction and training plans are **built** — see
  `docs/superpowers/specs/2026-09-06-race-prediction-and-training-plans-design.md`.
  Course profile, age-graded percentiles, pacing-split optimisation and
  multi-race season planning stay out of scope there.
- App follow-ups, none blocking: a `pywebview` wrapper for a real window and a
  double-clickable bundle (purely cosmetic — it wraps the same loopback server);
  a scheduled background sync; and surfacing `activity_splits.csv` once
  something reads it. Explicitly **not** planned: any hosted or shared mode —
  see the App layer conventions for why.

## Git

Commit style: conventional commits (`feat:`, `fix:`, `chore:`, `docs:`).
Branch off `main`; don't commit directly to it.
