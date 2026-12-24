"""The only reader of the garmin_export CSVs. Inverse of writers.append_rows:
reads strings with blanks, coerces numerics to float (blank -> NaN) and parses
timestamps.
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Iterator

import numpy as np
import pandas as pd

# Non-numeric (string / datetime) columns per file; everything else -> float.
_ACTIVITY_STR = {"activity_id", "activity_name", "activity_type"}
_ACTIVITY_DT = {"start_time_local"}
_SPLIT_STR = {"activity_id", "split_type"}
_WELLNESS_STR = {"hrv_status"}
_WELLNESS_DT = {"date"}
_STREAM_STR = {"timestamp"}


def _read_typed(path: Path, str_cols: set[str], dt_cols: set[str]) -> pd.DataFrame:
    """Read one export CSV with the writer's conventions undone.

    Numeric columns are parsed by the C reader directly instead of being read as
    text and converted afterwards, which is about three times faster on the
    streams. ``float_precision='high'`` is the same converter ``to_numeric``
    uses, so the values are bit-for-bit what the old two-step read produced; a
    column holding anything unparseable still falls back to ``to_numeric`` with
    ``errors='coerce'``, as before.
    """
    header = pd.read_csv(path, nrows=0).columns
    text = [c for c in header if c in str_cols or c in dt_cols]
    numeric = [c for c in header if c not in str_cols and c not in dt_cols]
    df = pd.read_csv(
        path,
        dtype=dict.fromkeys(text, str),
        keep_default_na=False,
        na_values={c: [""] for c in numeric},
        float_precision="high",
    )
    for col in df.columns:
        if col in dt_cols:
            df[col] = pd.to_datetime(df[col], errors="coerce")
        elif col in str_cols:
            df[col] = df[col].replace("", pd.NA)
        elif df[col].dtype != np.float64:
            df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
    return df


# Stream files are written once and never rewritten (the export skips a stream
# whose file exists), and a sync reads them twice: once for the dashboard, once
# to re-project the race. Parsed frames are kept per file, keyed on its size and
# mtime, so only new or changed files are parsed again. Callers get a copy.
_STREAM_CACHE: dict[Path, tuple[tuple[int, int], pd.DataFrame]] = {}
_STREAM_CACHE_LOCK = threading.Lock()

# The C reader lets go of the interpreter lock while it parses, so a few files
# at once nearly halves a cold read. More threads than this gain nothing.
_PARSE_THREADS = 4


def _read_stream_cached(path: Path) -> pd.DataFrame:
    stat = path.stat()
    key = (stat.st_mtime_ns, stat.st_size)
    with _STREAM_CACHE_LOCK:
        hit = _STREAM_CACHE.get(path)
    if hit is not None and hit[0] == key:
        return hit[1].copy()
    df = _read_typed(path, _STREAM_STR, set())
    with _STREAM_CACHE_LOCK:
        _STREAM_CACHE[path] = (key, df)
    return df.copy()


def load_activities(data_dir: Path, running_only: bool = True) -> pd.DataFrame:
    df = _read_typed(Path(data_dir) / "activities.csv", _ACTIVITY_STR, _ACTIVITY_DT)
    if running_only:
        mask = df["activity_type"].fillna("").str.contains("running", case=False)
        df = df[mask].reset_index(drop=True)
    return df


def load_splits(data_dir: Path) -> pd.DataFrame:
    return _read_typed(Path(data_dir) / "activity_splits.csv", _SPLIT_STR, set())


def load_wellness(data_dir: Path) -> pd.DataFrame:
    return _read_typed(Path(data_dir) / "wellness_daily.csv", _WELLNESS_STR, _WELLNESS_DT)


def load_stream(data_dir: Path, activity_id: str) -> pd.DataFrame:
    path = Path(data_dir) / "activity_streams" / f"{activity_id}.csv"
    return _read_typed(path, _STREAM_STR, set())


def iter_streams(data_dir: Path) -> Iterator[tuple[str, pd.DataFrame]]:
    stream_dir = Path(data_dir) / "activity_streams"
    if not stream_dir.is_dir():
        return
    paths = sorted(stream_dir.glob("*.csv"))
    resolved = {path.resolve() for path in paths}
    with _STREAM_CACHE_LOCK:
        here = stream_dir.resolve()
        gone = [p for p in _STREAM_CACHE if p.parent == here and p not in resolved]
        for stale in gone:
            del _STREAM_CACHE[stale]
    with ThreadPoolExecutor(_PARSE_THREADS) as pool:
        frames = pool.map(_read_stream_cached, [path.resolve() for path in paths])
        for path, frame in zip(paths, frames, strict=True):
            yield path.stem, frame
