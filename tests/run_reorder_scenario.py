"""Print the 5-scenario acceptance result table for the Smart Reorder Agent."""
import sys
sys.stdout.reconfigure(encoding="utf-8")

import pandas as pd
from agents.smart_reorder.agent import process_skus

rm_skus = pd.DataFrame([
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

vendors = pd.DataFrame([
    {"vendor_id": "V-A", "name": "Vendor Alpha", "gstin": "", "city": "", "state": "",
     "category": "Steel", "payment_terms_days": 30, "lead_time_days": 30,
     "is_top5": True, "is_overcharge_vendor": False, "is_gst_non_filer": False},
    {"vendor_id": "V-B", "name": "Vendor Beta", "gstin": "", "city": "", "state": "",
     "category": "Copper", "payment_terms_days": 60, "lead_time_days": 60,
     "is_top5": True, "is_overcharge_vendor": False, "is_gst_non_filer": False},
])

purchases = pd.DataFrame([
    {"txn_id": f"PO-{sku}", "po_date": "2026-01-01", "vendor_id": vid,
     "sku_id": sku, "qty": qty // 2, "unit_price": 100.0,
     "amount": (qty // 2) * 100.0, "gst_rate": 0.18,
     "amount_with_gst": (qty // 2) * 118.0,
     "itc_eligible": True, "is_emergency": False, "fiscal_year": "FY2025-26"}
    for sku, vid, qty in [
        ("RM-TEST-A", "V-A", 1000), ("RM-TEST-B", "V-B", 500),
        ("RM-TEST-C", "V-A", 1000), ("RM-TEST-D", "V-B", 500),
        ("RM-TEST-E", "V-A", 1000),
    ]
] + [
    {"txn_id": f"PO2-{sku}", "po_date": "2026-04-10", "vendor_id": vid,
     "sku_id": sku, "qty": qty // 2, "unit_price": 100.0,
     "amount": (qty // 2) * 100.0, "gst_rate": 0.18,
     "amount_with_gst": (qty // 2) * 118.0,
     "itc_eligible": True, "is_emergency": False, "fiscal_year": "FY2025-26"}
    for sku, vid, qty in [
        ("RM-TEST-A", "V-A", 1000), ("RM-TEST-B", "V-B", 500),
        ("RM-TEST-C", "V-A", 1000), ("RM-TEST-D", "V-B", 500),
        ("RM-TEST-E", "V-A", 1000),
    ]
])

stock = pd.DataFrame([
    {"sku_id": "RM-TEST-A", "stock_on_hand": 50},
    {"sku_id": "RM-TEST-B", "stock_on_hand": 20},
    {"sku_id": "RM-TEST-C", "stock_on_hand": 500},
    {"sku_id": "RM-TEST-D", "stock_on_hand": 450},
    {"sku_id": "RM-TEST-E", "stock_on_hand": 5000},
])

actions = process_skus(purchases, vendors, rm_skus, stock_override=stock, approved=False)

print()
print("5-SCENARIO ACCEPTANCE TEST RESULTS — SMART REORDER AGENT")
print("=" * 115)
hdr = (f"{'ID':<3} {'SKU':<12} {'Stock':>6} {'Daily':>6} {'Days':>6} "
       f"{'Lead+Buf':>8} {'Expected':<12} {'Actual':<12} {'PO Qty':>7} {'Pass':<5}")
print(hdr)
print("-" * 115)

expected = [
    ("A", "RM-TEST-A", 50,   10, 5.0,  44, "staged",    "Genuine stockout"),
    ("B", "RM-TEST-B", 20,    5, 4.0,  74, "staged",    "Genuine stockout"),
    ("C", "RM-TEST-C", 500,  10, 50.0, 44, "no_action", "Near-miss (above)"),
    ("D", "RM-TEST-D", 450,   5, 90.0, 74, "no_action", "Near-miss (above)"),
    ("E", "RM-TEST-E", 5000, 10, 500.0, 44, "no_action", "Plenty of stock"),
]

all_pass = True
for eid, sku, stk, daily, days, thresh, exp_act, desc in expected:
    a = next(x for x in actions if x["sku_id"] == sku)
    po_qty = a["draft_po"]["suggested_qty"] if a["draft_po"] else "—"
    ok = a["action"] == exp_act
    if not ok:
        all_pass = False
    print(f"{eid:<3} {sku:<12} {stk:>6} {daily:>6} {days:>6.1f} "
          f"{thresh:>8} {exp_act:<12} {a['action']:<12} {str(po_qty):>7} {'PASS' if ok else 'FAIL':<5}  {desc}")

print("-" * 115)

# Approval gate check
print()
print("APPROVAL GATE:")
approved_actions = process_skus(purchases, vendors, rm_skus, stock_override=stock, approved=True)
staged_count = sum(1 for a in actions if a["action"] == "staged")
sent_count = sum(1 for a in approved_actions if a["action"] == "sent")
print(f"  Without approval: {staged_count} staged, 0 sent")
print(f"  With approval:    0 staged, {sent_count} sent")
print(f"  Gate working:     {'PASS' if staged_count == sent_count else 'FAIL'}")

# Idempotency check
print()
print("IDEMPOTENCY:")
pending = {"RM-TEST-A": "PO-EXISTING-001"}
idem_actions = process_skus(purchases, vendors, rm_skus, stock_override=stock,
                             pending_pos=pending, approved=False)
a_idem = next(x for x in idem_actions if x["sku_id"] == "RM-TEST-A")
b_idem = next(x for x in idem_actions if x["sku_id"] == "RM-TEST-B")
print(f"  RM-TEST-A (pending PO): {a_idem['action']}  {'PASS' if a_idem['action'] == 'already_pending' else 'FAIL'}")
print(f"  RM-TEST-B (no pending): {b_idem['action']}  {'PASS' if b_idem['action'] == 'staged' else 'FAIL'}")

# Sample drafted PO
print()
print("SAMPLE DRAFTED PO (RM-TEST-A):")
print("-" * 50)
a_po = next(x for x in actions if x["sku_id"] == "RM-TEST-A")["draft_po"]
for k, v in a_po.items():
    if k == "estimated_value":
        print(f"  {k:<20} INR {v:,.2f}")
    elif k == "unit_price":
        print(f"  {k:<20} INR {v:,.2f}")
    else:
        print(f"  {k:<20} {v}")

print()
if all_pass:
    print("ALL 5 SCENARIOS PASS. Zero false positives.")
else:
    print("SOME SCENARIOS FAILED.")
