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


def test_best_efforts_picks_the_fastest_run_per_bucket():
    activities = pd.DataFrame(
        {
            "activity_id": ["a", "b", "c"],
            "start_time_local": ["2026-01-01", "2026-01-08", "2026-01-15"],
            "distance_m": [5000.0, 5100.0, 10000.0],
            "duration_s": [1500.0, 1400.0, 3300.0],
            "avg_speed_mps": [3.33, 3.64, 3.03],
        }
    )
    best = progression.best_efforts(activities)
    assert list(best["distance_bucket_m"]) == [5000, 10000]
    assert best.iloc[0]["activity_id"] == "b"
    assert abs(best.iloc[0]["pace_s_per_km"] - 1000.0 / 3.64) < 1e-6


def test_best_efforts_ignores_non_standard_distances():
    activities = pd.DataFrame(
        {
            "activity_id": ["a"],
            "start_time_local": ["2026-01-01"],
            "distance_m": [7000.0],
            "duration_s": [2400.0],
            "avg_speed_mps": [2.92],
        }
    )
    assert progression.best_efforts(activities).empty


def test_best_efforts_without_the_needed_columns():
    assert progression.best_efforts(pd.DataFrame({"distance_m": [5000.0]})).empty
