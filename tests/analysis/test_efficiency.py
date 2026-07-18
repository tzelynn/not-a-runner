import numpy as np
import pandas as pd

from running_analysis import efficiency as eff


def _steady_stream(hr_first, hr_second, n=120):
    # constant speed 3 m/s, flat; HR steps up in second half -> positive decoupling
    t = np.arange(n, dtype=float)
    dist = t * 3.0
    hr = np.where(t < n / 2, hr_first, hr_second)
    return pd.DataFrame(
        {"elapsed_s": t, "distance_m": dist, "altitude_m": np.zeros(n), "hr": hr}
    )


def test_decoupling_positive_when_hr_rises():
    d = eff.decoupling_pct(_steady_stream(150, 165))
    assert d is not None and d > 0


def test_decoupling_near_zero_when_hr_flat():
    d = eff.decoupling_pct(_steady_stream(150, 150))
    assert d is not None and abs(d) < 1.0


def test_hr_drift_matches_ratio():
    dr = eff.hr_drift(_steady_stream(150, 165))
    assert dr is not None and abs(dr - (165 / 150 - 1) * 100) < 0.5
