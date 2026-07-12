"""The only reader of the garmin_export CSVs. Inverse of writers.append_rows:
reads strings with blanks, coerces numerics to float (blank -> NaN) and parses
timestamps.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pandas as pd

# Non-numeric (string / datetime) columns per file; everything else -> float.
_ACTIVITY_STR = {"activity_id", "activity_name", "activity_type"}
_ACTIVITY_DT = {"start_time_local"}
_SPLIT_STR = {"activity_id", "split_type"}
_WELLNESS_STR = {"date", "hrv_status"}
_WELLNESS_DT = {"date"}
_STREAM_STR = {"timestamp"}


def _read_typed(path: Path, str_cols: set[str], dt_cols: set[str]) -> pd.DataFrame:
    df = pd.read_csv(path, dtype=str, keep_default_na=False)
    for col in df.columns:
        if col in dt_cols:
            df[col] = pd.to_datetime(df[col], errors="coerce")
        elif col not in str_cols:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        else:
            df[col] = df[col].replace("", pd.NA)
    return df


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
    for path in sorted(stream_dir.glob("*.csv")):
        yield path.stem, _read_typed(path, _STREAM_STR, set())
