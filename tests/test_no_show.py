"""Smoke test for the Phase-C no-show / cancellation risk model.

Builds an in-memory `bookings` sheet with a clear planted signal (OTA + long lead +
no deposit -> mostly cancel/no-show; Direct + deposit -> mostly checked-in), writes
it to a temp workbook, and confirms the model trains, validates, scores, and exports
the ranked list end-to-end without error. Mirrors tests/test_dso_risk.py.
"""
import pandas as pd

from predictive.no_show.__main__ import main


def _make_workbook(path):
    months = [(2026, m) for m in range(1, 13)]
    rows = []
    n = 1
    for y, m in months:
        # Risky: OTA, long lead, no deposit -> cancels/no-shows (~80% bad).
        for _ in range(2):
            arr = pd.Timestamp(y, m, 15)
            bad = (n % 5 != 0)
            rows.append({
                "booking_id": f"BK{n:04d}",
                "booking_date": arr - pd.Timedelta(days=120),
                "arrival_date": arr, "lead_time_days": 120, "channel": "OTA",
                "room_nights": 2, "adr": 4200.0, "deposit_paid": 0,
                "status": ("No-show" if n % 2 else "Cancelled") if bad else "Checked-in",
            })
            n += 1
        # Safe: Direct, short lead, deposit paid -> nearly all check in (~10% bad).
        for _ in range(2):
            arr = pd.Timestamp(y, m, 20)
            bad = (n % 10 == 0)
            rows.append({
                "booking_id": f"BK{n:04d}",
                "booking_date": arr - pd.Timedelta(days=6),
                "arrival_date": arr, "lead_time_days": 6, "channel": "Direct",
                "room_nights": 1, "adr": 5000.0, "deposit_paid": 1,
                "status": "Cancelled" if bad else "Checked-in",
            })
            n += 1
        # A walk-in that MUST be excluded from the model + export.
        arr = pd.Timestamp(y, m, 25)
        rows.append({
            "booking_id": f"BK{n:04d}",
            "booking_date": arr, "arrival_date": arr, "lead_time_days": 0,
            "channel": "Walk-in", "room_nights": 1, "adr": 5500.0,
            "deposit_paid": 0, "status": "Checked-in",
        })
        n += 1
    with pd.ExcelWriter(path, engine="openpyxl") as w:
        pd.DataFrame(rows).to_excel(w, sheet_name="bookings", index=False)


def test_no_show_model_trains_scores_and_exports(tmp_path, capsys):
    wb = tmp_path / "hotel_dataset.xlsx"
    _make_workbook(str(wb))

    csv_path = tmp_path / "no_show.csv"
    main(str(wb), out=str(csv_path))            # runs to completion, no sys.exit

    out = capsys.readouterr().out
    assert "NO-SHOW / CANCELLATION RISK MODEL" in out
    assert "Trained on" in out
    assert "Precision" in out
    assert "TOP BOOKINGS BY NON-ARRIVAL RISK" in out
    assert "HIGH" in out

    ranked = pd.read_csv(csv_path)
    # 12 months x (2 OTA + 2 Direct) = 48 non-walk-in bookings; walk-ins excluded.
    assert len(ranked) == 48
    assert {"booking_id", "arrival_date", "channel", "lead_time_days",
            "deposit_paid", "risk_pct", "tier", "action"}.issubset(ranked.columns)
    # The planted risky group must surface at least one HIGH-tier booking.
    assert (ranked["tier"] == "HIGH").any()
    # Walk-ins are excluded from the actionable list.
    assert not (ranked["channel"].astype(str).str.lower() == "walk-in").any()
