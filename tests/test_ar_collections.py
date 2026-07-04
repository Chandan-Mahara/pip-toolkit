"""
AR Collections Agent — 5-Scenario Acceptance Test

Agenda acceptance criteria (Week 7-8):
  5 test invoices at different overdue stages all trigger correct message
  at correct time. Zero false positives. Message text approved by senior
  consultant. Nothing sends without approval flag.

Test invoices:
  INV-A: 35 days outstanding, 30-day terms → 5 days overdue → stage 3
  INV-B: 55 days outstanding, 45-day terms → 10 days overdue → stage 10
  INV-C: 92 days outstanding, 60-day terms → 32 days overdue → stage 30
  INV-D: 20 days outstanding, 30-day terms → NOT overdue → no action
  INV-E: 73 days outstanding, 60-day terms → 13 days overdue → stage 10 (repeat-late → firm)
"""

import pandas as pd
import pytest

from agents.ar_collections.agent import process_invoices, _classify_payer


@pytest.fixture
def test_invoices():
    """5 test invoices at different overdue stages."""
    return pd.DataFrame([
        {
            "voucher_number": "INV-A", "date": "2026-02-18", "party_name": "Good Payer Ltd",
            "gstin": "27AABCG1234H1Z5", "invoice_amount": 100000.0, "received_amount": 0.0,
            "open_balance": 100000.0, "days_outstanding": 35, "aging_bucket": "31-60",
            "status": "Open", "fiscal_year": "FY2025-26", "dq_flag": "",
        },
        {
            "voucher_number": "INV-B", "date": "2026-01-05", "party_name": "Slow Payer Inc",
            "gstin": "09AABCS5678H1Z9", "invoice_amount": 250000.0, "received_amount": 0.0,
            "open_balance": 250000.0, "days_outstanding": 55, "aging_bucket": "31-60",
            "status": "Open", "fiscal_year": "FY2025-26", "dq_flag": "",
        },
        {
            "voucher_number": "INV-C", "date": "2025-11-28", "party_name": "Late Payer Corp",
            "gstin": "07AABCL9012H1Z3", "invoice_amount": 500000.0, "received_amount": 0.0,
            "open_balance": 500000.0, "days_outstanding": 92, "aging_bucket": "61-90",
            "status": "Open", "fiscal_year": "FY2025-26", "dq_flag": "",
        },
        {
            "voucher_number": "INV-D", "date": "2026-03-10", "party_name": "Good Payer Ltd",
            "gstin": "27AABCG1234H1Z5", "invoice_amount": 75000.0, "received_amount": 0.0,
            "open_balance": 75000.0, "days_outstanding": 20, "aging_bucket": "0-30",
            "status": "Open", "fiscal_year": "FY2025-26", "dq_flag": "",
        },
        {
            "voucher_number": "INV-E", "date": "2025-12-18", "party_name": "Chronic Late Co",
            "gstin": "27AABCC3456H1Z7", "invoice_amount": 180000.0, "received_amount": 0.0,
            "open_balance": 180000.0, "days_outstanding": 73, "aging_bucket": "61-90",
            "status": "Open", "fiscal_year": "FY2025-26", "dq_flag": "",
        },
        # Paid invoices for payment history classification
        {
            "voucher_number": "HIST-1", "date": "2025-06-01", "party_name": "Good Payer Ltd",
            "gstin": "27AABCG1234H1Z5", "invoice_amount": 50000.0, "received_amount": 50000.0,
            "open_balance": 0.0, "days_outstanding": 25, "aging_bucket": "0-30",
            "status": "Paid", "fiscal_year": "FY2025-26", "dq_flag": "",
        },
        {
            "voucher_number": "HIST-2", "date": "2025-07-01", "party_name": "Good Payer Ltd",
            "gstin": "27AABCG1234H1Z5", "invoice_amount": 60000.0, "received_amount": 60000.0,
            "open_balance": 0.0, "days_outstanding": 28, "aging_bucket": "0-30",
            "status": "Paid", "fiscal_year": "FY2025-26", "dq_flag": "",
        },
        {
            "voucher_number": "HIST-3", "date": "2025-06-01", "party_name": "Chronic Late Co",
            "gstin": "27AABCC3456H1Z7", "invoice_amount": 90000.0, "received_amount": 90000.0,
            "open_balance": 0.0, "days_outstanding": 75, "aging_bucket": "61-90",
            "status": "Paid", "fiscal_year": "FY2025-26", "dq_flag": "",
        },
        {
            "voucher_number": "HIST-4", "date": "2025-08-01", "party_name": "Chronic Late Co",
            "gstin": "27AABCC3456H1Z7", "invoice_amount": 85000.0, "received_amount": 85000.0,
            "open_balance": 0.0, "days_outstanding": 80, "aging_bucket": "61-90",
            "status": "Paid", "fiscal_year": "FY2025-26", "dq_flag": "",
        },
        {
            "voucher_number": "HIST-5", "date": "2025-09-01", "party_name": "Chronic Late Co",
            "gstin": "27AABCC3456H1Z7", "invoice_amount": 70000.0, "received_amount": 70000.0,
            "open_balance": 0.0, "days_outstanding": 65, "aging_bucket": "61-90",
            "status": "Paid", "fiscal_year": "FY2025-26", "dq_flag": "",
        },
    ])


@pytest.fixture
def test_customers():
    return pd.DataFrame([
        {"customer_id": "C001", "name": "Good Payer Ltd", "gstin": "27AABCG1234H1Z5",
         "city": "Mumbai", "state": "MH", "tier": "A", "credit_days": 30},
        {"customer_id": "C002", "name": "Slow Payer Inc", "gstin": "09AABCS5678H1Z9",
         "city": "Delhi", "state": "DL", "tier": "B", "credit_days": 45},
        {"customer_id": "C003", "name": "Late Payer Corp", "gstin": "07AABCL9012H1Z3",
         "city": "Bangalore", "state": "KA", "tier": "C", "credit_days": 60},
        {"customer_id": "C004", "name": "Chronic Late Co", "gstin": "27AABCC3456H1Z7",
         "city": "Pune", "state": "MH", "tier": "C", "credit_days": 60},
    ])


def _find_action(actions, voucher):
    return next(a for a in actions if a["voucher_number"] == voucher)


class TestARCollectionsAgent:
    """5-scenario acceptance test per agenda Week 7-8 criteria."""

    def test_scenario_a_3day_overdue_gentle(self, test_invoices, test_customers):
        """INV-A: 35 days outstanding, 30-day terms → 5 days overdue → stage 3, gentle."""
        actions = process_invoices(test_invoices, test_customers, approved=False)
        a = _find_action(actions, "INV-A")
        assert a["action"] == "staged"
        assert a["stage"] == 3
        assert a["days_overdue"] == 5
        assert len(a["messages"]) == 2
        assert all(m["tone"] == "gentle" for m in a["messages"])
        assert all(m["status"] == "staged_pending_approval" for m in a["messages"])
        channels = {m["channel"] for m in a["messages"]}
        assert channels == {"email", "whatsapp"}

    def test_scenario_b_10day_overdue_gentle(self, test_invoices, test_customers):
        """INV-B: 55 days outstanding, 45-day terms → 10 days overdue → stage 10, gentle."""
        actions = process_invoices(test_invoices, test_customers, approved=False)
        b = _find_action(actions, "INV-B")
        assert b["action"] == "staged"
        assert b["stage"] == 10
        assert b["days_overdue"] == 10
        assert len(b["messages"]) == 2
        assert all(m["tone"] == "gentle" for m in b["messages"])

    def test_scenario_c_30day_overdue_gentle(self, test_invoices, test_customers):
        """INV-C: 92 days outstanding, 60-day terms → 32 days overdue → stage 30, gentle."""
        actions = process_invoices(test_invoices, test_customers, approved=False)
        c = _find_action(actions, "INV-C")
        assert c["action"] == "staged"
        assert c["stage"] == 30
        assert c["days_overdue"] == 32
        assert len(c["messages"]) == 2

    def test_scenario_d_not_overdue_no_action(self, test_invoices, test_customers):
        """INV-D: 20 days outstanding, 30-day terms → NOT overdue → zero false positives."""
        actions = process_invoices(test_invoices, test_customers, approved=False)
        d = _find_action(actions, "INV-D")
        assert d["action"] == "no_action"
        assert d["stage"] is None
        assert d["messages"] == []
        assert d["days_overdue"] == -10

    def test_scenario_e_repeat_late_firm_tone(self, test_invoices, test_customers):
        """INV-E: 73 days outstanding, 60-day terms → 13 days overdue → stage 10, firm."""
        actions = process_invoices(test_invoices, test_customers, approved=False)
        e = _find_action(actions, "INV-E")
        assert e["action"] == "staged"
        assert e["stage"] == 10
        assert e["days_overdue"] == 13
        assert len(e["messages"]) == 2
        assert all(m["tone"] == "firm" for m in e["messages"])

    def test_approval_gate_blocks_sending(self, test_invoices, test_customers):
        """Without approved=True, nothing is 'sent' — all staged."""
        actions = process_invoices(test_invoices, test_customers, approved=False)
        for a in actions:
            assert a["action"] != "sent"
            for m in a["messages"]:
                assert m["status"] == "staged_pending_approval"

    def test_approval_gate_allows_sending(self, test_invoices, test_customers):
        """With approved=True, overdue invoices are marked 'sent'."""
        actions = process_invoices(test_invoices, test_customers, approved=True)
        sent_actions = [a for a in actions if a["action"] == "sent"]
        assert len(sent_actions) == 4  # A, B, C, E — not D
        for a in sent_actions:
            for m in a["messages"]:
                assert m["status"] == "sent"

    def test_stage_dedup_prevents_repeat(self, test_invoices, test_customers):
        """Once a stage is logged as sent, it is not re-triggered."""
        sent_log = {"INV-A": [3], "INV-B": [10]}
        actions = process_invoices(test_invoices, test_customers, sent_log=sent_log, approved=False)
        a = _find_action(actions, "INV-A")
        assert a["action"] == "already_staged"
        b = _find_action(actions, "INV-B")
        assert b["action"] == "already_staged"
        c = _find_action(actions, "INV-C")
        assert c["action"] == "staged"  # Not in sent_log

    def test_paid_invoice_never_triggers(self, test_invoices, test_customers):
        """Paid invoices (HIST-*) are never processed as actionable."""
        actions = process_invoices(test_invoices, test_customers, approved=False)
        vouchers = {a["voucher_number"] for a in actions}
        for v in vouchers:
            assert not v.startswith("HIST")

    def test_message_contains_invoice_details(self, test_invoices, test_customers):
        """Rendered messages contain the correct invoice/customer details."""
        actions = process_invoices(test_invoices, test_customers, approved=False)
        a = _find_action(actions, "INV-A")
        email_msg = next(m for m in a["messages"] if m["channel"] == "email")
        assert "INV-A" in email_msg["body"]
        assert "Good Payer Ltd" in email_msg["body"]
        assert "100,000.00" in email_msg["body"]
        assert "INV-A" in email_msg["subject"]


class TestPayerClassification:
    """Test payment history classification logic."""

    def test_good_payer(self, test_invoices, test_customers):
        """Good Payer Ltd: 2 paid invoices, both within 30-day terms → good."""
        history = test_invoices[test_invoices["status"] == "Paid"].copy()
        history["credit_days"] = history["party_name"].map(
            dict(zip(test_customers["name"], test_customers["credit_days"]))
        )
        assert _classify_payer("Good Payer Ltd", history) == "good"

    def test_repeat_late_payer(self, test_invoices, test_customers):
        """Chronic Late Co: 3 paid invoices, all > 60 days → repeat-late."""
        history = test_invoices[test_invoices["status"] == "Paid"].copy()
        history["credit_days"] = history["party_name"].map(
            dict(zip(test_customers["name"], test_customers["credit_days"]))
        )
        assert _classify_payer("Chronic Late Co", history) == "repeat-late"

    def test_unknown_customer_defaults_good(self, test_invoices, test_customers):
        """Customer with no history defaults to 'good'."""
        history = test_invoices[test_invoices["status"] == "Paid"].copy()
        history["credit_days"] = 30
        assert _classify_payer("Unknown Corp", history) == "good"
