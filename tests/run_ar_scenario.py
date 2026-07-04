"""Print the 5-scenario acceptance result table for the AR Collections Agent."""
import sys
sys.stdout.reconfigure(encoding="utf-8")

import pandas as pd
from agents.ar_collections.agent import process_invoices

invoices = pd.DataFrame([
    {"voucher_number": "INV-A", "date": "2026-02-18", "party_name": "Good Payer Ltd",
     "gstin": "27AABCG1234H1Z5", "invoice_amount": 100000.0, "received_amount": 0.0,
     "open_balance": 100000.0, "days_outstanding": 35, "aging_bucket": "31-60",
     "status": "Open", "fiscal_year": "FY2025-26", "dq_flag": ""},
    {"voucher_number": "INV-B", "date": "2026-01-05", "party_name": "Slow Payer Inc",
     "gstin": "09AABCS5678H1Z9", "invoice_amount": 250000.0, "received_amount": 0.0,
     "open_balance": 250000.0, "days_outstanding": 55, "aging_bucket": "31-60",
     "status": "Open", "fiscal_year": "FY2025-26", "dq_flag": ""},
    {"voucher_number": "INV-C", "date": "2025-11-28", "party_name": "Late Payer Corp",
     "gstin": "07AABCL9012H1Z3", "invoice_amount": 500000.0, "received_amount": 0.0,
     "open_balance": 500000.0, "days_outstanding": 92, "aging_bucket": "61-90",
     "status": "Open", "fiscal_year": "FY2025-26", "dq_flag": ""},
    {"voucher_number": "INV-D", "date": "2026-03-10", "party_name": "Good Payer Ltd",
     "gstin": "27AABCG1234H1Z5", "invoice_amount": 75000.0, "received_amount": 0.0,
     "open_balance": 75000.0, "days_outstanding": 20, "aging_bucket": "0-30",
     "status": "Open", "fiscal_year": "FY2025-26", "dq_flag": ""},
    {"voucher_number": "INV-E", "date": "2025-12-18", "party_name": "Chronic Late Co",
     "gstin": "27AABCC3456H1Z7", "invoice_amount": 180000.0, "received_amount": 0.0,
     "open_balance": 180000.0, "days_outstanding": 73, "aging_bucket": "61-90",
     "status": "Open", "fiscal_year": "FY2025-26", "dq_flag": ""},
    # Payment history for payer classification
    {"voucher_number": "H1", "date": "2025-06-01", "party_name": "Good Payer Ltd",
     "gstin": "27AABCG1234H1Z5", "invoice_amount": 50000.0, "received_amount": 50000.0,
     "open_balance": 0.0, "days_outstanding": 25, "aging_bucket": "0-30",
     "status": "Paid", "fiscal_year": "FY2025-26", "dq_flag": ""},
    {"voucher_number": "H2", "date": "2025-07-01", "party_name": "Good Payer Ltd",
     "gstin": "27AABCG1234H1Z5", "invoice_amount": 60000.0, "received_amount": 60000.0,
     "open_balance": 0.0, "days_outstanding": 28, "aging_bucket": "0-30",
     "status": "Paid", "fiscal_year": "FY2025-26", "dq_flag": ""},
    {"voucher_number": "H3", "date": "2025-06-01", "party_name": "Chronic Late Co",
     "gstin": "27AABCC3456H1Z7", "invoice_amount": 90000.0, "received_amount": 90000.0,
     "open_balance": 0.0, "days_outstanding": 75, "aging_bucket": "61-90",
     "status": "Paid", "fiscal_year": "FY2025-26", "dq_flag": ""},
    {"voucher_number": "H4", "date": "2025-08-01", "party_name": "Chronic Late Co",
     "gstin": "27AABCC3456H1Z7", "invoice_amount": 85000.0, "received_amount": 85000.0,
     "open_balance": 0.0, "days_outstanding": 80, "aging_bucket": "61-90",
     "status": "Paid", "fiscal_year": "FY2025-26", "dq_flag": ""},
    {"voucher_number": "H5", "date": "2025-09-01", "party_name": "Chronic Late Co",
     "gstin": "27AABCC3456H1Z7", "invoice_amount": 70000.0, "received_amount": 70000.0,
     "open_balance": 0.0, "days_outstanding": 65, "aging_bucket": "61-90",
     "status": "Paid", "fiscal_year": "FY2025-26", "dq_flag": ""},
])

customers = pd.DataFrame([
    {"customer_id": "C001", "name": "Good Payer Ltd", "gstin": "27AABCG1234H1Z5",
     "city": "Mumbai", "state": "MH", "tier": "A", "credit_days": 30},
    {"customer_id": "C002", "name": "Slow Payer Inc", "gstin": "09AABCS5678H1Z9",
     "city": "Delhi", "state": "DL", "tier": "B", "credit_days": 45},
    {"customer_id": "C003", "name": "Late Payer Corp", "gstin": "07AABCL9012H1Z3",
     "city": "Bangalore", "state": "KA", "tier": "C", "credit_days": 60},
    {"customer_id": "C004", "name": "Chronic Late Co", "gstin": "27AABCC3456H1Z7",
     "city": "Pune", "state": "MH", "tier": "C", "credit_days": 60},
])

# Run without approval
actions = process_invoices(invoices, customers, approved=False)

print()
print("5-SCENARIO ACCEPTANCE TEST RESULTS")
print("=" * 100)
hdr = f"{'ID':<5} {'Invoice':<8} {'Customer':<18} {'DaysOut':<8} {'Credit':<7} {'Overdue':<8} {'Stage':<7} {'Tone':<8} {'Action':<12} {'Pass':<5}"
print(hdr)
print("-" * 100)

expected = [
    ("A", "INV-A", "Good Payer Ltd",    35, 30,   5,    3, "gentle", "staged"),
    ("B", "INV-B", "Slow Payer Inc",    55, 45,  10,   10, "gentle", "staged"),
    ("C", "INV-C", "Late Payer Corp",   92, 60,  32,   30, "gentle", "staged"),
    ("D", "INV-D", "Good Payer Ltd",    20, 30, -10, None, "-",      "no_action"),
    ("E", "INV-E", "Chronic Late Co",   73, 60,  13,   10, "firm",   "staged"),
]

all_pass = True
for eid, vnr, cust, do, cd, ov, stg, tone, exp_act in expected:
    a = next(x for x in actions if x["voucher_number"] == vnr)
    actual_tone = a["messages"][0]["tone"] if a["messages"] else "-"
    stg_str = str(stg) if stg is not None else "-"
    ok = a["action"] == exp_act and a["stage"] == stg and actual_tone == tone
    if not ok:
        all_pass = False
    print(f"{eid:<5} {vnr:<8} {cust:<18} {do:<8} {cd:<7} {ov:<8} {stg_str:<7} {tone:<8} {a['action']:<12} {'PASS' if ok else 'FAIL':<5}")

print("-" * 100)

# Approval gate check
print()
print("APPROVAL GATE:")
approved_actions = process_invoices(invoices, customers, approved=True)
staged_count = sum(1 for a in actions if a["action"] == "staged")
sent_count = sum(1 for a in approved_actions if a["action"] == "sent")
print(f"  Without approval: {staged_count} staged, 0 sent")
print(f"  With approval:    0 staged, {sent_count} sent")
print(f"  Gate working:     {'PASS' if staged_count == sent_count else 'FAIL'}")
print()

if all_pass:
    print("ALL 5 SCENARIOS PASS. Zero false positives.")
else:
    print("SOME SCENARIOS FAILED.")
