"""Smoke test for the Phase-A DSO collection-risk model.

Builds an in-memory sales_register with a clear signal (one chronically slow
customer, one reliably fast), writes it to a temp workbook, and confirms the
model trains and scores open invoices end-to-end without error.
"""
import pandas as pd

from predictive.dso_risk.__main__ import main


def _make_workbook(path):
    months = [(2026, m) for m in range(4, 13)] + [(2027, m) for m in (1, 2, 3)]
    rows = []
    n = 1
    # 60 settled invoices: CUST-C01 always late (~60d), CUST-C02 always fast (~10d)
    for y, m in months:
        for cust, dtp in [("CUST-C01", 60), ("CUST-C02", 10),
                          ("CUST-C01", 58), ("CUST-C02", 12),
                          ("CUST-C01", 62)]:
            inv = pd.Timestamp(y, m, 5)
            rows.append({
                "invoice_date": inv, "invoice_no": f"INV{n:04d}",
                "customer_id": cust, "customer_name": cust, "channel": "Corporate",
                "amount": 10000.0, "gst_amount": 1800.0,
                "payment_date": inv + pd.Timedelta(days=dtp), "days_to_pay": dtp,
            })
            n += 1
    # 4 open invoices (unpaid) for the slow customer -> should score HIGH
    for _ in range(4):
        rows.append({
            "invoice_date": pd.Timestamp(2027, 3, 20), "invoice_no": f"INV{n:04d}",
            "customer_id": "CUST-C01", "customer_name": "CUST-C01", "channel": "Corporate",
            "amount": 50000.0, "gst_amount": 9000.0,
            "payment_date": pd.NaT, "days_to_pay": float("nan"),
        })
        n += 1
    with pd.ExcelWriter(path, engine="openpyxl") as w:
        pd.DataFrame(rows).to_excel(w, sheet_name="sales_register", index=False)


def test_dso_model_trains_and_scores(tmp_path, capsys):
    wb = tmp_path / "hotel_dataset.xlsx"
    _make_workbook(str(wb))

    csv_path = tmp_path / "dso.csv"
    main(str(wb), out=str(csv_path))   # should run to completion, no sys.exit

    out = capsys.readouterr().out
    assert "DSO RISK MODEL" in out
    assert "Trained on" in out
    assert "TOP OPEN INVOICES BY COLLECTION RISK" in out
    assert "HIGH" in out               # the slow customer's open invoices flag high

    # the ranked collection-priority list is exported and consumable
    ranked = pd.read_csv(csv_path)
    assert len(ranked) == 4            # the 4 open invoices
    assert {"invoice_no", "risk_pct", "tier", "action"}.issubset(ranked.columns)
    assert (ranked["tier"] == "HIGH").any()
