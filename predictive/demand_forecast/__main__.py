"""
predictive/demand_forecast - daily occupancy demand forecast.

Explainable seasonal model: forecasts daily occupancy for the 30-room hotel from
calendar features (month, day-of-week, weekend, holiday) plus a linear trend, using
Ridge regression. A READ-ONLY predictive layer: outputs forecasts only and NEVER
touches, feeds, or recomputes any number the deterministic engine produces.
(Prophet / StatsForecast are the documented upgrade for probabilistic intervals.)

Run:  python -m predictive.demand_forecast --workbook hotel_dataset.xlsx --out demand_forecast.csv
Requires: scikit-learn (predictive layer only). Needs the daily_occupancy sheet.
"""
from __future__ import annotations
import argparse
import sys
import numpy as np
import pandas as pd

HOLIDAYS_MMDD = {(1, 26), (3, 8), (4, 14), (5, 1), (8, 15), (10, 2),
                 (11, 1), (11, 14), (12, 25), (12, 31)}


def _load(path: str) -> pd.DataFrame:
    try:
        df = pd.read_excel(path, sheet_name="daily_occupancy")
    except ValueError:
        print("ERROR: no 'daily_occupancy' sheet. Regenerate the dataset (hotel.py).")
        sys.exit(1)
    df.columns = [c.lower() for c in df.columns]
    if "date" not in df.columns or "occupancy_pct" not in df.columns:
        print("ERROR: daily_occupancy needs 'date' and 'occupancy_pct' columns.")
        sys.exit(1)
    df["date"] = pd.to_datetime(df["date"])
    return df.sort_values("date").reset_index(drop=True)


def _features(dates, t0) -> pd.DataFrame:
    d = pd.DataFrame({"date": pd.to_datetime(dates)})
    x = pd.DataFrame(index=d.index)
    x["trend"] = (d["date"] - t0).dt.days
    for m in range(2, 13):
        x[f"m{m}"] = (d["date"].dt.month == m).astype(int)
    for w in range(1, 7):
        x[f"w{w}"] = (d["date"].dt.dayofweek == w).astype(int)
    x["is_weekend"] = (d["date"].dt.dayofweek >= 4).astype(int)
    x["is_holiday"] = [1 if (dt.month, dt.day) in HOLIDAYS_MMDD else 0 for dt in d["date"]]
    return x


def main(path: str, out: str = "demand_forecast.csv") -> None:
    from sklearn.linear_model import Ridge

    df = _load(path)
    if len(df) < 120:
        print("ERROR: too little history to forecast (need several months of daily rows).")
        sys.exit(1)
    t0 = df["date"].min()
    y = df["occupancy_pct"].to_numpy(dtype=float)
    X = _features(df["date"], t0)

    n = len(df)
    cut = int(n * 0.8)                                   # train earlier 80%, test later 20%
    model = Ridge(alpha=1.0).fit(X.iloc[:cut], y[:cut])
    pred_test = model.predict(X.iloc[cut:])
    act_test = y[cut:]
    mae = float(np.mean(np.abs(pred_test - act_test)))
    mape = float(np.mean(np.abs((pred_test - act_test) / np.clip(act_test, 1e-6, None))) * 100)

    model_full = Ridge(alpha=1.0).fit(X, y)             # refit on all, forecast forward
    future = pd.date_range(df["date"].max() + pd.Timedelta(days=1), periods=30)
    fpred = np.clip(model_full.predict(_features(future, t0)), 0, 100)

    print("=" * 70)
    print(f"DEMAND / OCCUPANCY FORECAST  -  {path}")
    print("=" * 70)
    print(f"History: {n} days, {df['date'].min().date()} to {df['date'].max().date()}")
    print(f"Backtest (last {n - cut} days held out): MAE {mae:.1f} occ-pts | MAPE {mape:.1f}%")
    print(f"Next 30 days: avg forecast occupancy {fpred.mean():.1f}% "
          f"(weekday {fpred[[d.weekday() < 4 for d in future]].mean():.1f}% / "
          f"weekend {fpred[[d.weekday() >= 4 for d in future]].mean():.1f}%)")
    print("-" * 70)

    bt = pd.DataFrame({"date": df["date"].iloc[cut:].dt.date.values,
                       "occupancy_actual": act_test.round(1),
                       "occupancy_forecast": pred_test.round(1), "segment": "backtest"})
    fw = pd.DataFrame({"date": [d.date() for d in future],
                       "occupancy_actual": np.nan,
                       "occupancy_forecast": fpred.round(1), "segment": "forecast"})
    pd.concat([bt, fw], ignore_index=True).to_csv(out, index=False)
    print(f"Forecast written: {out}")
    print("SEPARATE LAYER: read-only forecast; never alters the deterministic figures.")
    print("=" * 70)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Daily occupancy demand forecast")
    ap.add_argument("--workbook", required=True)
    ap.add_argument("--out", default="demand_forecast.csv")
    a = ap.parse_args()
    main(a.workbook, a.out)
