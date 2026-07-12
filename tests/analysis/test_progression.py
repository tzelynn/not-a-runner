import pandas as pd

from running_analysis import progression


def test_progression_metrics_keys_and_trend():
    perf = pd.DataFrame(
        {
            "activity_id": ["1", "2", "3"],
            "start_time_local": pd.to_datetime(["2026-01-01", "2026-01-08", "2026-01-15"]),
            "perf_index": [1.0, 1.1, 1.2],
        }
    )
    activities = pd.DataFrame(
        {"distance_m": [5000.0, 10000.0, 5000.0], "avg_speed_mps": [3.0, 2.8, 3.2]}
    )
    out = progression.progression_metrics(perf, activities)
    assert "perf_trend" in out and "pace_duration_curve" in out
    assert out["perf_trend"]["perf_index"].is_monotonic_increasing
    # best 5 km speed is the faster of the two 5 km runs
    curve = out["pace_duration_curve"].set_index("distance_bucket_m")["best_speed_mps"]
    assert curve.loc[5000] == 3.2
