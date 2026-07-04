# Smart Reorder Agent — Layer 5

Automated raw-material reorder agent for the PIP toolkit. Monitors RM stock
levels and drafts purchase orders when days of stock remaining fall below the
vendor lead time + 14-day safety buffer.

## Architecture

```
purchases/issue history + rm_skus + vendors (with real lead_time_days)
        ↓
  ┌─────────────────┐
  │ agent.py        │ ← derives avg daily consumption from purchase/issue history
  │                 │ ← computes days_remaining = stock / daily consumption
  │                 │ ← triggers when days_remaining < lead_time + 14
  │                 │ ← SKUs missing data → DATA_INSUFFICIENT (never staged)
  └─────┬───────────┘
        ↓
  ┌─────────────────┐
  │ Draft PO        │ ← SKU, qty (cover lead+buffer), vendor, est. value
  │                 │ ← respects vendor's min_order_qty (real or median historical)
  └─────┬───────────┘
        ↓
  ┌─────────────────┐
  │ APPROVAL GATE   │ ← MANDATORY human sign-off before any PO is raised
  │                 │ ← approved=False → staged; True → sent (mock)
  └─────┬───────────┘
        ↓
  output/action_log.json ← full audit trail
```

## Hard Scope Boundaries

- **No autonomous external actions.** Every PO requires human approval.
- **No ML/LLM.** All logic is deterministic Python.
- **No PII in logs.** Action log contains SKU IDs and vendor names only.
- **Idempotent.** Won't re-draft a PO for an SKU that already has one pending.
- **Data-gated.** SKUs missing consumption, lead time, or stock are flagged
  `DATA_INSUFFICIENT` — never staged as false stockouts.

## Lead Time Source

Lead time must come from a **real `lead_time_days` field** in the vendor data.
The agent does NOT use `payment_terms_days` as a proxy — payment terms are
unrelated to delivery time. If vendors lack `lead_time_days`, all SKUs are
flagged `DATA_INSUFFICIENT`.

Sources that qualify:
- Vendor master `Std Lead` / `Lead Mean` (ClickRight)
- PO order-date to goods-receipt-date (when GRN data exists)
- Manual vendor questionnaire

## Files

| File | Purpose |
|---|---|
| `agent.py` | Core reorder logic: consumption derivation, stock check, PO drafting |
| `make_blueprint.json` | Make.com scenario blueprint for production deployment |
| `output/action_log.json` | Agent output from last run (fabricated dataset) |
| `output/clickright_action_log.json` | Agent output from ClickRight dataset |

## How to Run

```bash
# On ClickRight data (recommended — has real lead times + stock)
python -c "
from extractor.excel_ingest import build_reorder_inputs
from agents.smart_reorder.agent import process_skus
inputs = build_reorder_inputs('path/to/clickright_sample_dataset.xlsx')
actions = process_skus(
    inputs['purchases'], inputs['vendors'], inputs['rm_skus'],
    stock_override=inputs['stock'], approved=False,
)
for a in actions:
    print(a['sku_id'], a['action'], a.get('days_remaining'))
"

# On fabricated data (will show DATA_INSUFFICIENT — no lead_time_days column)
python -c "
from agents.smart_reorder.agent import run_agent
run_agent(
    purchases_path='datasets/clean/purchases.csv',
    vendors_path='datasets/clean/vendors.csv',
    rm_skus_path='datasets/clean/rm_skus.csv',
    output_path='agents/smart_reorder/output/action_log.json',
    approved=False,
)
"

# Run tests (5-scenario acceptance + data-insufficient + approval + idempotency)
python -m pytest tests/test_smart_reorder.py -v
```

## Trigger Logic

| Condition | Action |
|---|---|
| `days_remaining < lead_time + 14` AND data sufficient | Draft PO (reorder) |
| `days_remaining >= lead_time + 14` | No action |
| Missing consumption, lead time, or stock | `DATA_INSUFFICIENT` (never staged) |
| SKU already has pending PO | Skip (idempotent) |
| `avg_daily_consumption = 0` | No action (infinite days remaining) |

## Suggested Quantity Calculation

```
cover_needed = (lead_time + 14) * avg_daily_consumption
deficit = cover_needed - stock_on_hand
suggested_qty = max(deficit, min_order_qty)
```

Where `min_order_qty` comes from the vendor master (ClickRight) or median
historical order size (fallback).

## ClickRight Integration

The `extractor.excel_ingest.build_reorder_inputs()` function maps ClickRight
sheets to the agent's inputs:

| Agent Input | ClickRight Source |
|---|---|
| `lead_time_days` | Vendors_Master → `Std Lead` |
| `min_order_qty` | Vendors_Master → `Min Order Qty` |
| `stock_on_hand` | RM_Stock → latest `Closing Qty` ÷ 5 SKUs |
| `avg_daily_consumption` | RM_Stock → `Issued Qty` over 12 months ÷ 5 SKUs |
| `unit_price` | Products_BOM → `Unit Cost` |

## Test Scenarios (Acceptance Criteria)

| ID | SKU | Stock | Daily Use | Days Left | Threshold | Expected |
|---|---|---|---|---|---|---|
| A | RM-TEST-A | 50 | 10 | 5.0 | 44 | Reorder (genuine stockout) |
| B | RM-TEST-B | 20 | 5 | 4.0 | 74 | Reorder (genuine stockout) |
| C | RM-TEST-C | 500 | 10 | 50.0 | 44 | No action (near-miss, just above) |
| D | RM-TEST-D | 450 | 5 | 90.0 | 74 | No action (near-miss, above) |
| E | RM-TEST-E | 5000 | 10 | 500.0 | 44 | No action (plenty of stock) |

All 5 scenarios pass. Zero false positives (C, D, E correctly skipped).
Additionally: 2 tests for DATA_INSUFFICIENT (no lead time, no consumption).
