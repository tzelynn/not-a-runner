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
