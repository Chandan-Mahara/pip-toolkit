"""
Smart Reorder Agent — 5-Scenario Acceptance Test

Agenda acceptance criteria (Week 9-10):
  5 scenarios (2 genuine stockout, 2 near-miss, 1 false-positive-that-should-NOT-
  trigger) all behave correctly. Nothing sends without the approval flag.

Test scenarios:
  RM-TEST-A: stock=50, consumption=10/day, days_left=5    → lead+buffer=44  → REORDER
  RM-TEST-B: stock=20, consumption=5/day,  days_left=4    → lead+buffer=74  → REORDER
  RM-TEST-C: stock=500, consumption=10/day, days_left=50  → lead+buffer=44  → NO ACTION (near-miss)
  RM-TEST-D: stock=450, consumption=5/day,  days_left=90  → lead+buffer=74  → NO ACTION (near-miss)
  RM-TEST-E: stock=5000, consumption=10/day, days_left=500 → lead+buffer=44 → NO ACTION (plenty)
"""

import pandas as pd
import pytest

from agents.smart_reorder.agent import process_skus, SAFETY_BUFFER_DAYS


@pytest.fixture
def test_rm_skus():
    return pd.DataFrame([
        {"sku_id": "RM-TEST-A", "name": "Steel Sheet Test-A", "category": "Steel", "unit": "PCS",
         "benchmark_price": 500.0, "commodity_index_price": 510.0},
        {"sku_id": "RM-TEST-B", "name": "Copper Wire Test-B", "category": "Copper", "unit": "MT",
         "benchmark_price": 950.0, "commodity_index_price": 960.0},
        {"sku_id": "RM-TEST-C", "name": "Aluminium Test-C", "category": "Aluminium", "unit": "PCS",
         "benchmark_price": 870.0, "commodity_index_price": 865.0},
        {"sku_id": "RM-TEST-D", "name": "Rubber Test-D", "category": "Rubber", "unit": "KG",
         "benchmark_price": 120.0, "commodity_index_price": 125.0},
        {"sku_id": "RM-TEST-E", "name": "Fastener Test-E", "category": "Fasteners", "unit": "PCS",
         "benchmark_price": 15.0, "commodity_index_price": 16.0},
    ])


@pytest.fixture
def test_vendors():
    return pd.DataFrame([
        {"vendor_id": "V-A", "name": "Vendor Alpha", "gstin": "", "city": "", "state": "",
         "category": "Steel", "payment_terms_days": 30, "lead_time_days": 30,
         "is_top5": True, "is_overcharge_vendor": False, "is_gst_non_filer": False},
        {"vendor_id": "V-B", "name": "Vendor Beta", "gstin": "", "city": "", "state": "",
         "category": "Copper", "payment_terms_days": 60, "lead_time_days": 60,
         "is_top5": True, "is_overcharge_vendor": False, "is_gst_non_filer": False},
    ])


@pytest.fixture
def test_purchases():
    """Purchase history covering 100 days.

    Daily consumption derived from total qty / 100 days:
      RM-TEST-A: 1000 / 100 = 10/day
      RM-TEST-B: 500 / 100 = 5/day
      RM-TEST-C: 1000 / 100 = 10/day
      RM-TEST-D: 500 / 100 = 5/day
      RM-TEST-E: 1000 / 100 = 10/day
    """
    rows = []
    for sku, vid, total_qty in [
        ("RM-TEST-A", "V-A", 1000),
        ("RM-TEST-B", "V-B", 500),
        ("RM-TEST-C", "V-A", 1000),
        ("RM-TEST-D", "V-B", 500),
        ("RM-TEST-E", "V-A", 1000),
    ]:
        rows.append({
            "txn_id": f"PO-{sku}", "po_date": "2026-01-01", "vendor_id": vid,
            "sku_id": sku, "qty": total_qty // 2, "unit_price": 100.0,
            "amount": (total_qty // 2) * 100.0, "gst_rate": 0.18,
            "amount_with_gst": (total_qty // 2) * 118.0,
            "itc_eligible": True, "is_emergency": False, "fiscal_year": "FY2025-26",
        })
        rows.append({
            "txn_id": f"PO2-{sku}", "po_date": "2026-04-10", "vendor_id": vid,
            "sku_id": sku, "qty": total_qty // 2, "unit_price": 100.0,
            "amount": (total_qty // 2) * 100.0, "gst_rate": 0.18,
            "amount_with_gst": (total_qty // 2) * 118.0,
            "itc_eligible": True, "is_emergency": False, "fiscal_year": "FY2025-26",
        })
    return pd.DataFrame(rows)


@pytest.fixture
def test_stock():
    """Controlled stock levels for the 5 scenarios.

    Lead times (from vendor payment_terms_days):
      V-A: 30 days → threshold = 30 + 14 = 44
      V-B: 60 days → threshold = 60 + 14 = 74

    days_remaining = stock / daily_consumption:
      A: 50 / 10  =  5.0  < 44  → REORDER
      B: 20 / 5   =  4.0  < 74  → REORDER
      C: 500 / 10 = 50.0  > 44  → NO ACTION (near-miss, 6 days above)
      D: 450 / 5  = 90.0  > 74  → NO ACTION (near-miss, 16 days above)
      E: 5000 / 10 = 500  > 44  → NO ACTION (plenty)
    """
    return pd.DataFrame([
        {"sku_id": "RM-TEST-A", "stock_on_hand": 50},
        {"sku_id": "RM-TEST-B", "stock_on_hand": 20},
        {"sku_id": "RM-TEST-C", "stock_on_hand": 500},
        {"sku_id": "RM-TEST-D", "stock_on_hand": 450},
        {"sku_id": "RM-TEST-E", "stock_on_hand": 5000},
    ])


def _find_action(actions, sku_id):
    return next(a for a in actions if a["sku_id"] == sku_id)


class TestSmartReorderAgent:
    """5-scenario acceptance test per agenda Week 9-10 criteria."""

    def test_scenario_a_genuine_stockout(self, test_purchases, test_vendors,
                                          test_rm_skus, test_stock):
        """RM-TEST-A: stock=50, consumption=10/day → 5 days left < 44 threshold → reorder."""
        actions = process_skus(test_purchases, test_vendors, test_rm_skus,
                               stock_override=test_stock, approved=False)
        a = _find_action(actions, "RM-TEST-A")
        assert a["action"] == "staged"
        assert a["days_remaining"] == pytest.approx(5.0, abs=0.1)
        assert a["threshold"] == 44
        assert a["draft_po"] is not None
        assert a["draft_po"]["vendor_id"] == "V-A"
        assert a["draft_po"]["suggested_qty"] > 0
        assert a["draft_po"]["status"] == "staged_pending_approval"

    def test_scenario_b_genuine_stockout(self, test_purchases, test_vendors,
                                          test_rm_skus, test_stock):
        """RM-TEST-B: stock=20, consumption=5/day → 4 days left < 74 threshold → reorder."""
        actions = process_skus(test_purchases, test_vendors, test_rm_skus,
                               stock_override=test_stock, approved=False)
        b = _find_action(actions, "RM-TEST-B")
        assert b["action"] == "staged"
        assert b["days_remaining"] == pytest.approx(4.0, abs=0.1)
        assert b["threshold"] == 74
        assert b["draft_po"] is not None
        assert b["draft_po"]["vendor_id"] == "V-B"

    def test_scenario_c_near_miss_no_trigger(self, test_purchases, test_vendors,
                                               test_rm_skus, test_stock):
        """RM-TEST-C: stock=500, consumption=10/day → 50 days left > 44 threshold → no action."""
        actions = process_skus(test_purchases, test_vendors, test_rm_skus,
                               stock_override=test_stock, approved=False)
        c = _find_action(actions, "RM-TEST-C")
        assert c["action"] == "no_action"
        assert c["days_remaining"] == pytest.approx(50.0, rel=0.02)
        assert c["draft_po"] is None

    def test_scenario_d_near_miss_no_trigger(self, test_purchases, test_vendors,
                                               test_rm_skus, test_stock):
        """RM-TEST-D: stock=450, consumption=5/day → 90 days left > 74 threshold → no action."""
        actions = process_skus(test_purchases, test_vendors, test_rm_skus,
                               stock_override=test_stock, approved=False)
        d = _find_action(actions, "RM-TEST-D")
        assert d["action"] == "no_action"
        assert d["days_remaining"] == pytest.approx(90.0, rel=0.02)
        assert d["draft_po"] is None

    def test_scenario_e_plenty_of_stock(self, test_purchases, test_vendors,
                                         test_rm_skus, test_stock):
        """RM-TEST-E: stock=5000, consumption=10/day → 500 days left >> 44 → no action."""
        actions = process_skus(test_purchases, test_vendors, test_rm_skus,
                               stock_override=test_stock, approved=False)
        e = _find_action(actions, "RM-TEST-E")
        assert e["action"] == "no_action"
        assert e["days_remaining"] == pytest.approx(500.0, rel=0.02)
        assert e["draft_po"] is None


class TestApprovalGate:
    """Approval gate blocks all sending without explicit sign-off."""

    def test_nothing_sent_without_approval(self, test_purchases, test_vendors,
                                            test_rm_skus, test_stock):
        actions = process_skus(test_purchases, test_vendors, test_rm_skus,
                               stock_override=test_stock, approved=False)
        for a in actions:
            assert a["action"] != "sent"
            if a["draft_po"]:
                assert a["draft_po"]["status"] == "staged_pending_approval"

    def test_reorders_sent_with_approval(self, test_purchases, test_vendors,
                                          test_rm_skus, test_stock):
        actions = process_skus(test_purchases, test_vendors, test_rm_skus,
                               stock_override=test_stock, approved=True)
        sent = [a for a in actions if a["action"] == "sent"]
        assert len(sent) == 2  # A and B
        for a in sent:
            assert a["draft_po"]["status"] == "sent_for_approval"


class TestIdempotency:
    """Don't re-draft PO for SKU that already has one pending."""

    def test_pending_po_skipped(self, test_purchases, test_vendors,
                                 test_rm_skus, test_stock):
        pending = {"RM-TEST-A": "PO-EXISTING-001"}
        actions = process_skus(test_purchases, test_vendors, test_rm_skus,
                               stock_override=test_stock, pending_pos=pending,
                               approved=False)
        a = _find_action(actions, "RM-TEST-A")
        assert a["action"] == "already_pending"
        assert a["draft_po"] is None

        b = _find_action(actions, "RM-TEST-B")
        assert b["action"] == "staged"


class TestDraftPO:
    """Verify draft PO content is sensible."""

    def test_draft_po_has_required_fields(self, test_purchases, test_vendors,
                                           test_rm_skus, test_stock):
        actions = process_skus(test_purchases, test_vendors, test_rm_skus,
                               stock_override=test_stock, approved=False)
        a = _find_action(actions, "RM-TEST-A")
        po = a["draft_po"]
        assert po["sku_id"] == "RM-TEST-A"
        assert po["sku_name"] == "Steel Sheet Test-A"
        assert po["vendor_id"] == "V-A"
        assert po["vendor_name"] == "Vendor Alpha"
        assert po["suggested_qty"] > 0
        assert po["unit_price"] == 500.0
        assert po["estimated_value"] == po["suggested_qty"] * 500.0

    def test_suggested_qty_covers_deficit(self, test_purchases, test_vendors,
                                           test_rm_skus, test_stock):
        """Suggested qty should cover lead_time + buffer days minus current stock."""
        actions = process_skus(test_purchases, test_vendors, test_rm_skus,
                               stock_override=test_stock, approved=False)
        a = _find_action(actions, "RM-TEST-A")
        po = a["draft_po"]
        # Need: 44 days * 10/day = 440, have 50, deficit = 390
        assert po["suggested_qty"] >= 390

    def test_zero_consumption_no_trigger(self, test_vendors, test_rm_skus, test_stock):
        """SKU with zero consumption should never trigger a reorder."""
        empty_purchases = pd.DataFrame({
            "txn_id": ["PO-X"], "po_date": ["2026-01-01"], "vendor_id": ["V-A"],
            "sku_id": ["RM-UNUSED"], "qty": [0], "unit_price": [100.0],
            "amount": [0.0], "gst_rate": [0.18], "amount_with_gst": [0.0],
            "itc_eligible": [True], "is_emergency": [False], "fiscal_year": ["FY2025-26"],
        })
        extra_rm = pd.DataFrame([{
            "sku_id": "RM-UNUSED", "name": "Unused Part", "category": "Other",
            "unit": "PCS", "benchmark_price": 100.0, "commodity_index_price": 100.0,
        }])
        extra_stock = pd.DataFrame([{"sku_id": "RM-UNUSED", "stock_on_hand": 10}])
        actions = process_skus(empty_purchases, test_vendors, extra_rm,
                               stock_override=extra_stock, approved=False)
        a = _find_action(actions, "RM-UNUSED")
        assert a["action"] in ("no_action", "data_insufficient")


class TestDataInsufficient:
    """SKUs missing consumption or lead time are flagged, not staged."""

    def test_no_lead_time_flagged(self, test_purchases, test_rm_skus, test_stock):
        """Vendor with no lead_time_days → DATA_INSUFFICIENT, not staged."""
        vendors_no_lt = pd.DataFrame([
            {"vendor_id": "V-A", "name": "Vendor Alpha"},
            {"vendor_id": "V-B", "name": "Vendor Beta"},
        ])
        actions = process_skus(test_purchases, vendors_no_lt, test_rm_skus,
                               stock_override=test_stock, approved=False)
        for a in actions:
            assert a["action"] != "staged", f"{a['sku_id']} staged without lead time"
            assert a["action"] in ("data_insufficient", "no_action")

    def test_no_consumption_flagged(self, test_vendors, test_rm_skus, test_stock):
        """SKU with no purchase history → DATA_INSUFFICIENT."""
        empty_purchases = pd.DataFrame({
            "txn_id": ["PO-X"], "po_date": ["2026-01-01"], "vendor_id": ["V-A"],
            "sku_id": ["RM-UNRELATED"], "qty": [100], "unit_price": [10.0],
            "amount": [1000.0], "gst_rate": [0.18], "amount_with_gst": [1180.0],
            "itc_eligible": [True], "is_emergency": [False], "fiscal_year": ["FY2025-26"],
        })
        actions = process_skus(empty_purchases, test_vendors, test_rm_skus,
                               stock_override=test_stock, approved=False)
        for a in actions:
            if a["sku_id"] != "RM-UNRELATED":
                assert a["action"] == "data_insufficient", \
                    f"{a['sku_id']} should be data_insufficient (no purchase history)"
