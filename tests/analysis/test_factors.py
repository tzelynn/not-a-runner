import numpy as np
import pandas as pd

from running_analysis import factors


def test_recovers_known_signal_and_clusters_collinear():
    rng = np.random.default_rng(0)
    n = 120
    x = rng.normal(size=n)
    noise = rng.normal(scale=0.1, size=n)
    df = pd.DataFrame(
        {
            "t": pd.date_range("2026-01-01", periods=n, freq="D"),
            "signal": x,
            "signal_copy": x + rng.normal(scale=1e-3, size=n),  # collinear duplicate
            "irrelevant": rng.normal(size=n),
            "target": 3.0 * x + noise,
        }
    )
    res = factors.attribute_factors(df, target_col="target", time_col="t")
    top = res.importances.iloc[0]["feature"]
    assert top in {"signal", "signal_copy"}
    # one of the collinear pair dropped
    assert "signal_copy" in res.dropped_collinear or "signal" in res.dropped_collinear
    assert res.cv_r2_mean > 0.5
    assert "causal" in res.caveat.lower()
