import pandas as pd

from packs.shared import (
    AttendancePayrollMismatchCheck,
    DuplicateInvoiceCheck,
    DuplicateVendorCheck,
    ReceivablesDsoCheck,
)


def test_duplicate_invoice_detects_extra_payment():
    tables = {
        "purchase_register": pd.DataFrame(
            [
                {"bill_no": "BIL2026050011", "amount": 1000},
                {"bill_no": "BIL2026050011", "amount": 1000},
                {"bill_no": "BIL2026050012", "amount": 700},
            ]
        )
    }

    result = DuplicateInvoiceCheck().run(tables).to_dict()

    assert result["detected"] is True
    assert result["value"] == 1
    assert result["annual_impact_inr"] == 1000
    assert result["evidence"] == "BIL2026050011"


def test_duplicate_vendor_detects_shared_bank_account_and_at_risk_spend():
    tables = {
        "vendor_master": pd.DataFrame(
            [
                {"vendor_id": "VEND003", "bank_account": "BA-1"},
                {"vendor_id": "VEND004", "bank_account": "BA-1"},
                {"vendor_id": "VEND005", "bank_account": "BA-2"},
            ]
        ),
        "purchase_register": pd.DataFrame(
            [
                {"vendor_id": "VEND003", "amount": 1000},
                {"vendor_id": "VEND004", "amount": 500},
                {"vendor_id": "VEND005", "amount": 250},
            ]
        ),
    }

    result = DuplicateVendorCheck().run(tables).to_dict()

    assert result["detected"] is True
    assert result["value"] == 1
    assert result["annual_impact_inr"] == 1500
    assert "VEND003" in result["evidence"]
    assert "VEND004" in result["evidence"]


def test_attendance_payroll_detects_salary_paid_for_near_zero_attendance():
    tables = {
        "employees": pd.DataFrame(
            [
                {"employee_id": "EMP005", "monthly_salary": 45000},
                {"employee_id": "EMP006", "monthly_salary": 50000},
            ]
        ),
        "attendance": pd.DataFrame(
            [
                {"employee_id": "EMP005", "days_present": 2},
                {"employee_id": "EMP006", "days_present": 24},
            ]
        ),
    }

    result = AttendancePayrollMismatchCheck().run(tables).to_dict()

    assert result["detected"] is True
    assert result["value"] == 1
    assert result["annual_impact_inr"] == 45000
    assert result["evidence"] == "EMP005"


def test_receivables_dso_detects_excess_corporate_ota_dso():
    tables = {
        "ar_aging": pd.DataFrame(
            [{"customer_id": "CUST-C001", "amount": 300}]
        ),
        "sales_register": pd.DataFrame(
            [{"customer_id": "CUST-C001", "channel": "Corporate", "amount": 1000}]
        ),
    }

    result = ReceivablesDsoCheck().run(tables).to_dict()

    assert result["detected"] is True
    assert result["value"] == 109.5
    assert result["annual_impact_inr"] == 33
