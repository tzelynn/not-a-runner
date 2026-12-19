from pathlib import Path

import pandas as pd

from running_analysis import loaders


def _write(path: Path, header: str, rows: list[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(header + "\n" + "\n".join(rows) + "\n")


def test_load_activities_coerces_and_filters(tmp_path):
    header = "activity_id,start_time_local,activity_type,distance_m,avg_hr"
    _write(
        tmp_path / "activities.csv",
        header,
        [
            "101,2026-01-01 07:00:00,running,5000,150",
            "102,2026-01-02 07:00:00,cycling,20000,",  # non-run + blank avg_hr
        ],
    )
    df = loaders.load_activities(tmp_path)
    assert list(df["activity_id"]) == ["101"]  # cycling filtered out
    assert df["distance_m"].iloc[0] == 5000.0
    assert pd.api.types.is_datetime64_any_dtype(df["start_time_local"])

    df_all = loaders.load_activities(tmp_path, running_only=False)
    assert len(df_all) == 2
    assert pd.isna(df_all["avg_hr"].iloc[1])  # blank coerced to NaN


def test_load_splits_coerces(tmp_path):
    header = "activity_id,split_index,split_type,distance_m,avg_hr"
    _write(
        tmp_path / "activity_splits.csv",
        header,
        [
            "1,0,interval,1000,150",
            "1,1,interval,,",  # blank distance_m and avg_hr
        ],
    )
    df = loaders.load_splits(tmp_path)
    assert list(df["activity_id"]) == ["1", "1"]  # not coerced to "1.0"
    assert list(df["split_type"]) == ["interval", "interval"]
    assert df["split_index"].iloc[0] == 0.0
    assert df["distance_m"].iloc[0] == 1000.0
    assert pd.isna(df["distance_m"].iloc[1])  # blank coerced to NaN


def test_load_wellness_parses_date_and_keeps_status(tmp_path):
    header = "date,resting_hr,hrv_status,sleep_score"
    _write(
        tmp_path / "wellness_daily.csv",
        header,
        [
            "2026-01-01,50,balanced,80",
            "2026-01-02,52,,75",  # blank hrv_status
        ],
    )
    df = loaders.load_wellness(tmp_path)
    assert pd.api.types.is_datetime64_any_dtype(df["date"])
    assert df["resting_hr"].iloc[0] == 50.0
    assert df["sleep_score"].iloc[1] == 75.0
    assert df["hrv_status"].iloc[0] == "balanced"
    assert pd.isna(df["hrv_status"].iloc[1])  # blank stays NA, not ""


def test_load_stream_reads_named_file(tmp_path):
    _write(
        tmp_path / "activity_streams" / "101.csv",
        "elapsed_s,distance_m,altitude_m,speed_mps,hr",
        ["0,0,100,0,120", "1,3,101,3.0,121"],
    )
    df = loaders.load_stream(tmp_path, "101")
    assert df["speed_mps"].iloc[1] == 3.0
    ids = dict(loaders.iter_streams(tmp_path))
    assert set(ids) == {"101"}


def _write_stream(tmp_path, aid, body):
    d = tmp_path / 'activity_streams'
    d.mkdir(exist_ok=True)
    path = d / f'{aid}.csv'
    path.write_text('timestamp,elapsed_s,hr\n' + body)
    return path


def test_numeric_columns_keep_blanks_as_nan_and_garbage_coerced(tmp_path):
    _write_stream(tmp_path, '1', 't0,0,\nt1,1,oops\nt2,2,150\n')
    ((_, df),) = loaders.iter_streams(tmp_path)
    assert df['hr'].dtype == float
    assert df['hr'].isna().tolist() == [True, True, False]
    assert df['elapsed_s'].tolist() == [0.0, 1.0, 2.0]


def test_iter_streams_rereads_a_changed_file_and_never_shares_frames(tmp_path):
    import os

    path = _write_stream(tmp_path, '1', 't0,0,100\n')
    ((_, first),) = loaders.iter_streams(tmp_path)
    first.loc[0, 'hr'] = -1.0  # a consumer mutating its copy
    ((_, again),) = loaders.iter_streams(tmp_path)
    assert again.loc[0, 'hr'] == 100.0

    path.write_text('timestamp,elapsed_s,hr\nt0,0,120\nt1,1,121\n')
    os.utime(path, ns=(1, 1))  # a different mtime even on coarse clocks
    ((_, changed),) = loaders.iter_streams(tmp_path)
    assert changed['hr'].tolist() == [120.0, 121.0]

    path.unlink()
    assert list(loaders.iter_streams(tmp_path)) == []
    assert path.resolve() not in loaders._STREAM_CACHE
