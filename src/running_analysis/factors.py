"""Feature-impact attribution with small-data guardrails (elastic-net + permutation)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.inspection import permutation_importance
from sklearn.linear_model import ElasticNetCV
from sklearn.model_selection import TimeSeriesSplit
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from .config import DEFAULTS, AnalysisConfig

_CAVEAT = (
    "Predictive, NOT causal. n is small and wellness features are confounded "
    "(a hard workout both lowers next-day HRV and reflects fitness). "
    "Coefficients are shrunk; treat rankings as hypotheses."
)


@dataclass(frozen=True)
class FactorResult:
    importances: pd.DataFrame
    cv_r2_mean: float
    cv_r2_std: float
    dropped_collinear: list[str]
    caveat: str


def _cluster_collinear(x: pd.DataFrame, threshold: float) -> tuple[list[str], list[str]]:
    corr = x.corr(method="spearman").abs()
    keep: list[str] = []
    dropped: list[str] = []
    for col in x.columns:
        if any(corr.loc[col, k] > threshold for k in keep):
            dropped.append(col)
        else:
            keep.append(col)
    return keep, dropped


def attribute_factors(
    feature_table: pd.DataFrame,
    target_col: str,
    time_col: str,
    cfg: AnalysisConfig = DEFAULTS,
) -> FactorResult:
    df = feature_table.sort_values(time_col).dropna(subset=[target_col]).reset_index(drop=True)
    feat_cols = [c for c in df.columns if c not in {target_col, time_col}]
    x_coerced = df[feat_cols].apply(pd.to_numeric, errors="coerce")
    x_coerced = x_coerced.dropna(axis="columns", how="all")  # all-NaN after coercion: no median to fill with
    x_all = x_coerced.fillna(x_coerced.median())
    keep, dropped = _cluster_collinear(x_all, cfg.attr_corr_threshold)
    keep = keep[: cfg.attr_max_predictors]
    x = x_all[keep].to_numpy(dtype=float)
    y = df[target_col].to_numpy(dtype=float)

    n_splits = max(2, min(cfg.attr_n_splits, len(df) // 20))
    tscv = TimeSeriesSplit(n_splits=n_splits)
    model = Pipeline(
        [
            ("scale", StandardScaler()),
            ("enet", ElasticNetCV(l1_ratio=[0.1, 0.5, 0.9], cv=tscv, max_iter=10000)),
        ]
    )
    model.fit(x, y)

    r2s = []
    for tr, te in tscv.split(x):
        m = Pipeline(
            [("scale", StandardScaler()), ("enet", ElasticNetCV(l1_ratio=[0.1, 0.5, 0.9], cv=2, max_iter=10000))]
        )
        m.fit(x[tr], y[tr])
        r2s.append(m.score(x[te], y[te]))

    perm = permutation_importance(model, x, y, n_repeats=cfg.attr_perm_repeats, random_state=0)
    coefs = model.named_steps["enet"].coef_
    importances = (
        pd.DataFrame({"feature": keep, "coef": coefs, "perm_importance": perm.importances_mean})
        .sort_values("perm_importance", ascending=False)
        .reset_index(drop=True)
    )
    return FactorResult(importances, float(np.mean(r2s)), float(np.std(r2s)), dropped, _CAVEAT)
