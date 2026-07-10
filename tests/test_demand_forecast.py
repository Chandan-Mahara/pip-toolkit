"""Smoke test for the demand/occupancy forecast model.

Builds an in-memory daily_occupancy sheet with a clear month + weekend signal,
writes it to a temp workbook, and confirms the model backtests and exports a
forecast CSV without error.
"""
import numpy as np
import pandas as pd

from predictive.demand_forecast.__main__ import main


def _make_workbook(path):
    rng = pd.date_range("2024-04-01", "2026-03-31", freq="D")   # 2 years daily
    base = {4: 86, 5: 86, 6: 82, 7: 84, 8: 84, 9: 85,
            10: 88, 11: 90, 12: 90, 1: 89, 2: 88, 3: 87}
    rows = []
    for d in rng:
        occ = base[d.month] + (4 if d.dayofweek >= 4 else 0)   # weekend uplift
        occ = min(100.0, occ + np.random.normal(0, 1.5))
        rows.append({"date": d, "rooms_available": 30,
                     "rooms_sold": round(occ / 100 * 30), "occupancy_pct": round(occ, 1),
                     "adr": 2000, "revpar": round(2000 * occ / 100, 1),
                     "is_weekend": int(d.dayofweek >= 4), "is_holiday": 0})
    with pd.ExcelWriter(path, engine="openpyxl") as w:
        pd.DataFrame(rows).to_excel(w, sheet_name="daily_occupancy", index=False)


def test_demand_forecast_backtests_and_exports(tmp_path, capsys):
    np.random.seed(0)
    wb = tmp_path / "hotel_dataset.xlsx"
    _make_workbook(str(wb))
    csv_path = tmp_path / "forecast.csv"

    main(str(wb), out=str(csv_path))

    out = capsys.readouterr().out
    assert "DEMAND / OCCUPANCY FORECAST" in out
    assert "Backtest" in out

    fc = pd.read_csv(csv_path)
    assert {"date", "occupancy_forecast", "segment"}.issubset(fc.columns)
    assert (fc["segment"] == "forecast").sum() == 30       # 30-day forward forecast
    assert fc["occupancy_forecast"].between(0, 100).all()
