"""Optimized per-km race splits: even effort with a distance-aware bias.

<= HM: prescribe a slight negative split (final third a touch faster).
Marathon: even until three-quarters, then a small realistic late fade.
Segment paces are renormalized so cumulative time equals the target exactly.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import DEFAULTS, AnalysisConfig

_HM_M = 21097.5


def optimized_splits(dist_m: float, total_time_s: float,
                     cfg: AnalysisConfig = DEFAULTS) -> pd.DataFrame:
    even_pace = total_time_s / dist_m  # s per m

    n_full = int(dist_m // 1000)
    seg_lengths = [1000.0] * n_full
    rem = dist_m - n_full * 1000.0
    if rem > 1e-6:
        seg_lengths.append(rem)
    seg_lengths = np.array(seg_lengths, dtype=float)
    cum_dist = np.cumsum(seg_lengths)
    mid_frac = (cum_dist - seg_lengths / 2.0) / dist_m

    mult = np.ones(len(seg_lengths))
    if dist_m > _HM_M:
        mult[mid_frac >= 0.75] = 1.0 + cfg.split_marathon_fade_frac
        rationale = "Even effort with a realistic late-race fade (marathon)."
    else:
        mult[mid_frac >= (2.0 / 3.0)] = 1.0 - cfg.split_negative_frac
        rationale = "Even effort with a slight negative split (last third faster)."

    seg_time = seg_lengths * even_pace * mult
    seg_time *= total_time_s / seg_time.sum()  # renormalize to preserve total
    pace_per_km = seg_time / (seg_lengths / 1000.0)

    df = pd.DataFrame({
        "km": np.arange(1, len(seg_lengths) + 1),
        "segment_m": seg_lengths,
        "target_pace_s_per_km": pace_per_km,
        "cum_time_s": np.cumsum(seg_time),
    })
    df.attrs["rationale"] = rationale
    return df
