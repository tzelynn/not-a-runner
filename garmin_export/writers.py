"""Append rows to a stable-schema CSV with dedupe on a key."""
import os
import pandas as pd


def append_rows(csv_path: str, rows: list[dict], columns: list[str],
                key: str | tuple[str, ...]) -> int:
    key_cols = [key] if isinstance(key, str) else list(key)
    parent = os.path.dirname(csv_path)
    if parent:
        os.makedirs(parent, exist_ok=True)

    frames = []
    if os.path.exists(csv_path):
        frames.append(pd.read_csv(csv_path, dtype=str, keep_default_na=False))
    if rows:
        frames.append(pd.DataFrame(rows, dtype=object))
    if not frames:
        combined = pd.DataFrame(columns=columns)
    else:
        combined = pd.concat(frames, ignore_index=True)

    # Enforce declared schema: add missing cols blank, keep only declared cols.
    for col in columns:
        if col not in combined.columns:
            combined[col] = ""
    combined = combined[columns]

    # Stringify and blank-fill, then dedupe keeping the last occurrence.
    # Use .where (not .fillna) to blank out nulls without triggering pandas'
    # object-dtype downcasting FutureWarning.
    combined = combined.where(combined.notna(), "").astype(str)
    combined = combined.drop_duplicates(subset=key_cols, keep="last")

    combined.to_csv(csv_path, index=False)
    return len(combined)
