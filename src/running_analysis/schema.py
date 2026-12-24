"""The payload's version, in a module that imports nothing.

The app checks it before serving a payload, on the way to its first paint, and
must not load pandas, scipy and scikit-learn to read one number.
"""

#: Bumped whenever the payload's shape changes, so a file written by an older
#: build is detected and rebuilt rather than mis-rendered.
SCHEMA_VERSION = 6
