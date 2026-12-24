"""Append rows to a stable-schema CSV with dedupe on a key."""

import os

import pandas as pd


def append_rows(
    csv_path: str, rows: list[dict], columns: list[str], key: str | tuple[str, ...]
) -> int:
    """Merge rows into a CSV under a fixed schema, deduping on a key.

    Reads any existing file, concatenates ``rows``, forces the frame to exactly
    ``columns`` (missing ones added blank, undeclared ones dropped), then drops
    duplicate keys keeping the last occurrence so re-fetched data overwrites
    stale data. Every value is written as a string; nulls become empty cells.
    Parent directories are created as needed.

    Args:
        csv_path: Destination CSV path; created if absent, rewritten in place
            otherwise.
        rows: Rows to append, each a dict keyed by column name.
        columns: The declared schema, in output order. This is the contract
            downstream consumers rely on -- never drop or reorder entries.
        key: Column name, or tuple of column names, identifying a logical row.

    Returns:
        The total number of rows in the file after the merge.
    """
    key_cols = [key] if isinstance(key, str) else list(key)
    parent = os.path.dirname(csv_path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    frames = []
    existing = None
    if os.path.exists(csv_path):
        with open(csv_path, encoding='utf-8', newline='') as fh:
            existing = fh.read()
        frames.append(pd.read_csv(csv_path, dtype=str, keep_default_na=False))
    if rows:
        frames.append(pd.DataFrame(rows, dtype=object))
    if not frames:
        combined = pd.DataFrame(columns=columns)
    else:
        combined = pd.concat(frames, ignore_index=True)

    # Enforce declared schema in one shot: reindex adds missing cols (as NaN,
    # blanked below) and drops undeclared ones. Assigning the missing columns
    # in a loop instead trips pandas' ChainedAssignmentError FutureWarning,
    # because `combined` still shares blocks with the frames it was built from.
    combined = combined.reindex(columns=columns)

    # Stringify and blank-fill, then dedupe keeping the last occurrence.
    # Use .where (not .fillna) to blank out nulls without triggering pandas'
    # object-dtype downcasting FutureWarning.
    combined = combined.where(combined.notna(), '').astype(str)
    combined = combined.drop_duplicates(subset=key_cols, keep='last')

    # Today's wellness is fetched again on every pull and usually comes back the
    # same. Leaving the file alone then keeps its modification time truthful,
    # which is how the app knows that nothing needs rebuilding.
    text = combined.to_csv(index=False, lineterminator='\n')
    if existing is None or text != existing:
        with open(csv_path, 'w', encoding='utf-8', newline='') as fh:
            fh.write(text)
    return len(combined)
