"""Console entrypoint: ``python -m garmin_export``."""

import sys

from garmin_export.cli import main

if __name__ == '__main__':
    sys.exit(main())
