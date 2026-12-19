#!/usr/bin/env bash
# Rebuild the README screenshots from a synthetic athlete (no real data).
# Usage: scripts/readme_screenshots/shoot.sh   (needs Google Chrome)
set -euo pipefail
cd "$(dirname "$0")/../.."
work=$(mktemp -d)
chrome="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
.venv/bin/python scripts/readme_screenshots/make_data.py "$work/data"
NOT_A_RUNNER_HOME="$work/home" .venv/bin/python - "$work" <<'PY'
import sys
from datetime import date, timedelta
from pathlib import Path

from runner_app import tasks
from runner_app.paths import Settings

work = Path(sys.argv[1])
settings = Settings(data_dir=str(work / 'data'), age=34, sex='F')
today = date.today()
race_day = today + timedelta(weeks=11, days=6 - today.weekday())  # a Sunday
race = tasks.save_race_params(
    {'race_date': race_day.isoformat(), 'distance': 'half', 'goal_time': '1:39:00'}
)
tasks.analyze(settings)(lambda m: None)
tasks.race(settings, race)(lambda m: None)
tasks.export_html(settings, work).rename(work / 'export.html')
PY
for tab in today runs trends progress race; do
  sed "s#NAR.mountExport();#NAR.mountExport();NAR.showTab('$tab');#" \
    "$work/export.html" > "$work/$tab.html"
  "$chrome" --headless=new --disable-gpu --hide-scrollbars \
    --force-device-scale-factor=2 --window-size=1400,1000 \
    --virtual-time-budget=4000 --screenshot="$work/$tab.png" \
    "file://$work/$tab.html" > /dev/null 2>&1
  sips --resampleWidth 1400 "$work/$tab.png" --out "docs/screenshots/$tab.png" > /dev/null
done
rm -rf "$work"
