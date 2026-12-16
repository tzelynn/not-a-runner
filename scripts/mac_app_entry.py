"""PyInstaller's entry point for the self-built Mac app.

The bundle runs exactly what ``not-a-runner`` runs from source: the launcher,
which refuses a non-loopback host and opens the native window.
"""

import sys

from runner_app.cli import main

if __name__ == '__main__':
    sys.exit(main())
