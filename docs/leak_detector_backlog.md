# Leak Detector Backlog

Future leak detection modules to build. These categories were surfaced by
reconciling toolkit output against ClickRight's `Leakage_Detail` sheet —
they are real, quantified leakage types that the current engine does not yet detect.

## Priority 1 — High-value, data available in Tally

### Discount Policy Violation
- **ClickRight annual leakage:** ₹3.51 L (15.8% of total leakage)
- **What it is:** Sales invoices where the applied discount exceeds the
  approved discount slab for that customer tier / volume bracket.
- **Data needed:** Sales register (have), discount policy rules (need from
  client or consultant). ClickRight flags these per-invoice with a
  `Discount Leakage?` field.
- **Detection logic:** Compare invoice discount % against approved slab by
  customer tier. Flag invoices where actual > approved. Sum the excess.
- **Engine location:** `_leak_detection()` → new PL8.

### Working Capital Delay (AR Financing Cost)
- **ClickRight annual leakage:** ₹5.52 L (24.9% of total leakage)
- **What it is:** The financing cost of receivables that take longer to
  collect than the agreed credit terms. Excess AR days × daily revenue ×
  cost of capital.
- **Data needed:** AR aging with actual collection days (have), customer
  credit terms (have), cost of capital (have — 12%).
- **Detection logic:** For each invoice, excess_days = actual_days −
  credit_days. Financing cost = (invoice_amount × excess_days / 365) ×
  cost_of_capital. Sum across all invoices.
- **Note:** PL3 (Tier-C DSO) partially covers this but only for Tier C
  customers. This detector would cover ALL customers and use per-invoice
  granularity rather than tier averages.
- **Engine location:** `_leak_detection()` → new PL9 or expand PL3.

## Priority 2 — Medium-value, data partially available

### Blocked GST Input Tax Credit (expanded)
- **ClickRight annual leakage:** ₹0.35 L (1.6% of total leakage)
- **What it is:** ITC that cannot be claimed because the vendor is a
  non-filer, the invoice is missing GSTIN, or the purchase is from an
  unregistered dealer.
- **Data needed:** AP data with ITC status (partially available — ClickRight
  has an `ITC Status` field; Tally exports have GSTIN presence).
- **Note:** PL5 already exists but fires only when `itc_blocked == True`
  in the purchase register. ClickRight's AP_Payments have blocked ITC rows
  but the adapter doesn't currently map them through. Wire the existing
  PL5 to the ClickRight ITC Status field.
- **Engine location:** Existing PL5 — improve data mapping.

### Freight Overrun
- **ClickRight annual leakage:** ₹0.12 L (0.6% of total leakage)
- **What it is:** Actual freight cost exceeding the standard/contracted rate
  for a shipment.
- **Data needed:** Delivery notes with freight charges (not in current
  extractor tables). Would need a new `delivery_notes` table or freight
  fields added to the sales register.
- **Detection logic:** Compare actual freight per unit/shipment against
  contracted rate. Sum the excess.
- **Engine location:** `_leak_detection()` → new PL10.

## Priority 3 — Low-value or data not typically in ERP

### Unplanned Overtime
- **ClickRight annual leakage:** ₹0.02 L (0.1% of total leakage)
- **Data needed:** Payroll / attendance data (not in Tally/Zoho Books).
- **Note:** Very small leakage. Only worth building if payroll integration
  is in scope (Phase 2+).

### Power Variance
- **ClickRight annual leakage:** ₹0.02 L (0.1% of total leakage)
- **Data needed:** Utility bills vs production output (not in ERP).
- **Note:** Negligible leakage. Skip unless manufacturing-specific
  engagement requires it.

---

## Summary

| Leak Type                 | ClickRight ₹ | % of Total | Priority | Status        |
|---------------------------|-------------|-----------|----------|---------------|
| Working Capital Delay     | 5.52 L      | 24.9%     | P1       | Not yet built |
| Discount Policy Violation | 3.51 L      | 15.8%     | P1       | Not yet built |
| Blocked GST ITC (expand)  | 0.35 L      | 1.6%      | P2       | PL5 partial   |
| Freight Overrun           | 0.12 L      | 0.6%      | P2       | Not yet built |
| Unplanned Overtime        | 0.02 L      | 0.1%      | P3       | Skip for now  |
| Power Variance            | 0.02 L      | 0.1%      | P3       | Skip for now  |

P1 detectors (Discount + WC Delay) account for 40.7% of ClickRight's total
leakage and should be built first.
