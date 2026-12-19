# not a runner

A Mac app that reads your Garmin running history and tells you what to run
this week.

## Usage

You need macOS, [uv](https://docs.astral.sh/uv/) and Python 3.14.

```bash
git clone https://github.com/tzelynn/not-a-runner.git
cd not-a-runner
uv sync
uv run not-a-runner            # opens the app in its own window
uv run not-a-runner --browser  # the same page in your browser (other platforms)
```

The first time, enter your Garmin e-mail and password, your age and sex (these
set your heart-rate zones and the norms you are compared with), then press
**Sync**. The first sync fetches your whole history and can take a while.

To build a standalone `dist/Not a Runner.app` (unsigned, local only):

```bash
./scripts/build_mac_app.sh
```

### Command-line tools

The app drives two packages that also work on their own:

```bash
cp .env.example .env                 # Garmin credentials, for the CLI only
uv run garmin-export pull            # Garmin Connect → CSVs in data/
uv run running-analysis analyze --age 34 --sex F   # → data/analysis/dashboard.json
uv run running-analysis race \
  --race-date 2027-04-11 --race-distance half --goal-time 1:45:00 \
  --unavailable 2027-02-10:2027-02-24 2027-03-01:2027-03-07:0.4
                                     # → data/analysis/race_dashboard.json
```

| `race` flag | Purpose |
|-------------|---------|
| `--race-date` | Race day, `YYYY-MM-DD`, at least a week out (required) |
| `--race-distance` | `5k`, `10k`, `half`, `marathon`, or e.g. `15km` (required) |
| `--goal-time` / `--goal-pace` | Target finish (`h:mm:ss`) or pace (`m:ss` per km) |
| `--unavailable` | `START[:END][:RETAINED]`, repeatable: time away, with the fraction of normal volume you'll still run (default `0`) |
| `--race-temp-c` | Expected race-day temperature |
| `--age` / `--sex` | As for `analyze`: unlock the population comparisons |
| `--data-dir` / `--out-dir` | Defaults `data` / `data/analysis` |

Run any command with `--help` for the full list.

## What it shows

- **Today**: whether to build, hold or ease off this week and why, the week
  laid out on the days you run, the next run with its pace, and what your
  recent runs said.
- **Runs**: every run's pace and heart-rate trace against your own zones.
- **Trends**: volume, intensity, fitness, training load and recovery on one
  timeline.
- **Progress**: your heart rate at a given pace now against three, six and
  twelve months ago, adjusted for conditions.
- **Race**: a predicted time with its range, the training block to race day,
  and why the prediction differs from a pace calculator.
- **Details**: every finding, how you compare with published norms, and a
  glossary for every number.

Every threshold is a published value with a citation, and every contested
number carries a confidence tier on screen. The reasoning and sources are in
[`docs/superpowers/specs/`](docs/superpowers/specs/).

## Privacy

The app runs entirely on your Mac and uploads nothing: its one outbound
destination is Garmin. There is no hosted version because Garmin has no
consumer OAuth, so a hosted copy would have to hold your Garmin password next
to your heart rate, sleep and GPS traces.

- The server listens on `127.0.0.1` only and refuses any other `--host`.
- It checks a per-launch session key, the `Host` header and a request header,
  and serves `default-src 'none'`, so a web page you have open can't drive it.
- Your password goes to the macOS keychain, never to a file. The Garmin
  session token is cached in `~/.garmin_export/`.
- Settings and your saved race live in `~/.not-a-runner/`. Your data lives in
  a folder you choose (`data/` in a checkout).
- Settings can export the dashboards as one offline HTML file, zip all your
  data, or erase everything the app stores.

## Caveats

- **It uses an unofficial Garmin client.** Sign-in goes through the community
  [`garminconnect`](https://github.com/cyberjunky/python-garminconnect)
  library. It may break when Garmin changes its sign-in, and using it may fall
  outside Garmin's terms of use. Read them and decide for yourself.
- **It's not medical advice.** The guidance comes from published
  sports-science models and your own data. It doesn't replace a coach or a
  doctor.
- **Predictions are only as good as your hardest effort.** A recent race or
  time trial makes every number firmer. Courses are assumed flat.
- A few Garmin export fields (`temperature_c`, `avg_stride_length_cm`,
  `split_type`) haven't been checked against every device. The app lists them
  in its caveats.

## Development

```bash
uv sync
uv run pytest -q -W error::FutureWarning   # tests
uv run ruff format . && uv run ruff check . # format + lint
uv build                                    # sdist + wheel
```

```
src/garmin_export/      Garmin Connect → CSVs          (garmin-export)
src/running_analysis/   CSVs → dashboard JSON          (running-analysis)
src/runner_app/         local server + native window   (not-a-runner)
tests/                  mirrors the three packages
docs/superpowers/       design specs and plans
```

`running_analysis` reads the CSVs rather than importing `garmin_export`, so
the CSV schema is the only interface between them. [`CLAUDE.md`](CLAUDE.md)
describes the modules and the conventions the code follows.

## Licence

MIT. See [LICENSE](LICENSE).
