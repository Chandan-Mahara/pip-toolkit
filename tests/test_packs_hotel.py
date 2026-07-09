import logging

import pandas as pd

from packs.hotel import (
    BanquetCashShortfallCheck,
    FnbCostRatioCheck,
    GrnCutoffCheck,
    UnauthorizedDiscountCheck,
)
from packs.registry import run_checks
from packs.validation import validate_results


def _hotel_tables():
    return {
        "ledger": pd.DataFrame(
            [
                {"account_code": "5001", "account_name": "F&B Cost", "debit": 416.0, "credit": 0.0},
                {"account_code": "4002", "account_name": "Restaurant Rev", "debit": 0.0, "credit": 700.0},
                {"account_code": "4003", "account_name": "Banquet Rev", "debit": 0.0, "credit": 147.4576271186},
            ]
        ),
        "ar_aging": pd.DataFrame(
            [{"customer_id": "CUST-C001", "amount": 300.0}]
        ),
        "sales_register": pd.DataFrame(
            [
                {
                    "customer_id": "CUST-C001",
                    "channel": "Corporate",
                    "amount": 1000.0,
                    "invoice_id": "FOL001",
                    "discount_pct": 15.0,
                    "approved_discount_pct": 10.0,
                }
            ]
        ),
        "vendor_master": pd.DataFrame(
            [
                {"vendor_id": "VEND003", "bank_account": "BA-1"},
                {"vendor_id": "VEND004", "bank_account": "BA-1"},
            ]
        ),
        "purchase_register": pd.DataFrame(
            [
                {"bill_no": "BIL2026050011", "vendor_id": "VEND003", "amount": 1000.0},
                {"bill_no": "BIL2026050011", "vendor_id": "VEND004", "amount": 1000.0},
            ]
        ),
        "employees": pd.DataFrame(
            [{"employee_id": "EMP005", "monthly_salary": 45000.0}]
        ),
        "attendance": pd.DataFrame(
            [{"employee_id": "EMP005", "days_present": 1}]
        ),
        "banquet_events": pd.DataFrame(
            [{"event_id": "EVT001", "billed_amount": 1200.0, "revenue_posted": 1000.0}]
        ),
        "grn_register": pd.DataFrame(
            [
                {
                    "grn_id": "GRN001",
                    "invoice_date": "2026-03-31",
                    "grn_date": "2026-04-02",
                    "amount": 500.0,
                }
            ]
        ),
        "hidden_answer_key": pd.DataFrame(
            [
                {
                    "description": (
                        "Ratio = 41.6%; DSO = 109.5 days; "
                        "BIL2026050011 VEND003 VEND004 EMP005 EVT001 GRN001 FOL001"
                    )
                }
            ]
        ),
    }


def test_fnb_cost_ratio_uses_gst_inclusive_revenue():
    result = FnbCostRatioCheck().run(_hotel_tables()).to_dict()

    assert result["detected"] is True
    assert result["value"] == 41.6
    assert result["annual_impact_inr"] == 116
    assert result["benchmark"] == 30.0


def test_banquet_cash_shortfall_detects_unposted_revenue():
    result = BanquetCashShortfallCheck().run(_hotel_tables()).to_dict()

    assert result["detected"] is True
    assert result["value"] == 1
    assert result["annual_impact_inr"] == 200
    assert result["evidence"] == "EVT001"


def test_grn_cutoff_detects_invoice_before_goods_receipt():
    result = GrnCutoffCheck().run(_hotel_tables()).to_dict()

    assert result["detected"] is True
    assert result["value"] == 1
    assert result["annual_impact_inr"] == 500
    assert result["evidence"] == "GRN001"


def test_grn_cutoff_skips_with_scope_warning_when_columns_missing(caplog):
    caplog.set_level(logging.WARNING, logger="packs")
    result = GrnCutoffCheck().run({"grn_register": pd.DataFrame([{"grn_id": "GRN001"}])})

    assert result is None
    assert "SCOPE_WARNING H3" in caplog.text


def test_unauthorized_discount_detects_excess_discount():
    result = UnauthorizedDiscountCheck().run(_hotel_tables()).to_dict()

    assert result["detected"] is True
    assert result["value"] == 1
    assert result["annual_impact_inr"] == 50
    assert result["evidence"] == "FOL001"


def test_hotel_domain_reconciles_against_hidden_answer_key_fixture():
    tables = _hotel_tables()
    results = run_checks("hotel", tables)

    ids = {r["id"] for r in results}
    assert ids == {"S1", "S2", "S3", "S4", "H1", "H2", "H3", "H4"}
    assert all(r["detected"] for r in results)

    ok, rows, uncovered = validate_results(tables, results)

    assert ok is True
    assert not uncovered
    statuses = {row.check_id: row.status for row in rows}
    assert statuses["H1"] == "PASS"
    assert statuses["S4"] == "PASS"
    assert statuses["H4"] == "PASS"
