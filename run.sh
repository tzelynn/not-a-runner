# The app: everything below, with buttons.
# uv run not-a-runner

# Or the command-line tools directly.
uv run garmin-export pull
uv run running-analysis analyze
uv run running-analysis race --race-date 2026-12-05 --race-distance half --unavailable 2026-10-10:2026-10-17 --unavailable 2026-11-04:2026-11-09 --age 25 --sex F
