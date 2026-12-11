"""Monthly regional forecast with honest, chronological evaluation.

Target: monthly mean of the depth-bin mean (equal weight per profile) for one region/parameter/depth bin.
Models compared on a chronological hold-out (last 6 valid months, never seen in training):
  persistence | seasonal climatology (month-of-year mean) | linear trend + annual harmonic.
Best model by MAE is refit on all data. Interval = +/-1.96*hold-out RMSE (an approximation, not a calibrated PI).
If there is not enough data the forecast is reported as unavailable.
"""
import numpy as np
import pandas as pd
from . import config
from .analytics import load_bins, bin_label

MIN_POINTS_PER_MONTH = 5
MIN_MONTHS = 24
TEST_MONTHS = 6


def monthly_series(db, bbox, parameter, bin_idx):
    df = load_bins(db, bbox, parameter)
    if df.empty:
        return pd.DataFrame()
    df = df[df["bin"] == bin_idx]
    g = df.groupby(df["time"].dt.to_period("M"))["value"].agg(["mean", "count"])
    g = g[g["count"] >= MIN_POINTS_PER_MONTH]
    g.index = g.index.to_timestamp()
    return g


def _design(idx, t0):
    t = np.array([(i.year - t0.year) * 12 + i.month - t0.month for i in idx], dtype=float)
    m = np.array([i.month for i in idx], dtype=float)
    return np.column_stack([np.ones_like(t), t / 12.0, np.sin(2 * np.pi * m / 12), np.cos(2 * np.pi * m / 12)])


def _predict(name, train, future_idx):
    if name == "persistence":
        return np.full(len(future_idx), train["mean"].iloc[-1])
    if name == "seasonal_climatology":
        clim = train.groupby(train.index.month)["mean"].mean()
        return np.array([clim.get(i.month, train["mean"].mean()) for i in future_idx])
    X = _design(train.index, train.index[0])
    beta, *_ = np.linalg.lstsq(X, train["mean"].values, rcond=None)
    return _design(future_idx, train.index[0]) @ beta


def run(db, region, bbox, parameter="temperature", bin_idx=1, horizon=6):
    base = {"region": region, "parameter": parameter, "depth_bin": bin_label(bin_idx), "horizon_months": horizon,
            "unit": config.UNITS[parameter]}
    s = monthly_series(db, bbox, parameter, bin_idx)
    if len(s) < MIN_MONTHS:
        return {**base, "available": False,
                "reason": f"Only {len(s)} valid months meet the minimum of {MIN_POINTS_PER_MONTH} profiles per month; "
                          f"at least {MIN_MONTHS} months are required for chronological train/test evaluation."}
    train, test = s.iloc[:-TEST_MONTHS], s.iloc[-TEST_MONTHS:]
    models = []
    for name in ("persistence", "seasonal_climatology", "linear_trend_seasonal"):
        pred = _predict(name, train, test.index)
        err = test["mean"].values - pred
        models.append({"name": name, "mae": float(np.abs(err).mean()), "rmse": float(np.sqrt((err ** 2).mean()))})
    best = min(models, key=lambda m: m["mae"])
    future = pd.date_range(s.index[-1] + pd.offsets.MonthBegin(1), periods=horizon, freq="MS")
    fc = _predict(best["name"], s, future)
    half = 1.96 * best["rmse"]
    return {**base, "available": True, "best_model": best["name"], "models": models,
            "train_period": [str(train.index[0].date()), str(train.index[-1].date())],
            "test_period": [str(test.index[0].date()), str(test.index[-1].date())],
            "observed": [{"month": str(i.date()), "value": float(v), "n": int(n)} for i, v, n in zip(s.index, s["mean"], s["count"])],
            "forecast": [{"month": str(i.date()), "value": float(v), "lower": float(v - half), "upper": float(v + half)}
                         for i, v in zip(future, fc)],
            "interval_note": "Approximate 95% interval (±1.96 × hold-out RMSE), assuming future forecast errors behave similarly to the hold-out period.",
            "limitations": ["Based on monthly means of sparse, irregular float profiles rather than a continuous time series.",
                            "Evaluation uses a short 6-month chronological hold-out, so accuracy metrics carry sampling noise.",
                            "Intended as a short-term statistical projection, not a physical ocean or climate forecast.",
                            "Recent anomalous observations remain in the monthly averages and can influence the fitted trajectory."]}
