#!/usr/bin/env bash
# Build "Not a Runner.app" on this Mac, for this Mac.
#
# Optional. The supported way to run the app is from source
# (`uv sync && uv run not-a-runner`), which opens the same native window.
# This wraps that into a double-clickable bundle in dist/. Because it is built
# locally it is not quarantined, so Gatekeeper does not block it.
#
# Deliberately absent: code signing, notarisation, release artefacts and any
# update channel. The app is not distributed; the code is.
set -euo pipefail

cd "$(dirname "$0")/.."

if [[ "$(uname)" != "Darwin" ]]; then
  echo "This builds a macOS app bundle; run it on a Mac." >&2
  exit 1
fi

uv sync --group dev

# The analysis modules, the export package and uvicorn's protocol
# implementations are imported lazily, so PyInstaller's static scan cannot see
# them; keyring finds its macOS backend through package metadata. The page's
# files (runner_app/web) are package data.
uv run pyinstaller \
  --noconfirm \
  --clean \
  --windowed \
  --name "Not a Runner" \
  --icon "$PWD/scripts/icon/icon.icns" \
  --osx-bundle-identifier io.github.not-a-runner \
  --collect-data runner_app \
  --collect-submodules runner_app \
  --collect-submodules running_analysis \
  --collect-submodules garmin_export \
  --collect-submodules uvicorn \
  --collect-submodules keyring \
  --copy-metadata keyring \
  --distpath dist \
  --workpath build/pyinstaller \
  --specpath build/pyinstaller \
  scripts/mac_app_entry.py

echo
echo "Built: dist/Not a Runner.app"
echo "Drag it to /Applications, or open it from here."
