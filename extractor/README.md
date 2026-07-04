# extractor/ — Layer 1: Tally Prime XML Data Extraction

Reads messy Tally Prime XML exports and produces 6 clean standardised CSV tables
for the ratio engine (Layer 2).

## Quick Start

```bash
# From repo root (one command):
python extractor/data_extractor.py --input datasets/messy/ --output extractor_output/

# Run tests:
python -m pytest tests/test_extractor.py -v
```

## Input

Six Tally XML files in `datasets/messy/`:

| File | Content |
|---|---|
| `tally_ledger_master.xml` | Party master — 85 customers + 55 vendors with canonical names and GSTINs |
| `tally_sales.xml` | Sales vouchers (5,094 rows, Oct-2024 trimmed) |
| `tally_purchases.xml` | Purchase vouchers (2,768 rows, Oct-2024 trimmed) |
| `tally_stock_items.xml` | 220 FG SKU masters |
| `tally_receipts.xml` | Receipt vouchers (customer collections, with bill references to invoices) |
| `tally_payments.xml` | Payment vouchers (vendor payments, with bill references to POs) |

## Output

Six CSV files in `extractor_output/`:

| File | Rows | Description |
|---|---|---|
| `ledger.csv` | 140 | Party master (customers + vendors) |
| `inventory.csv` | 220 | Stock item master with DQ-5 zero-cost flags |
| `sales_register.csv` | ~5,094 | Line-item sales with GST breakdown, DQ-3/DQ-4 flags |
| `purchase_register.csv` | ~2,768 | Line-item purchases, DQ-1 deduped names, DQ-2 imputed rates, DQ-3/ITC-blocked flags |
| `ar_aging.csv` | ~5,094 | Receivables aging with open/paid status, receipt matching |
| `ap_aging.csv` | ~2,768 | Payables aging with open/paid status, payment matching |

Plus `extraction.log` (full audit trail), and `human_review.csv` (borderline fuzzy-match candidates for consultant sign-off).

## Data Quality Issues Handled

| Issue | What happens | Where to verify |
|---|---|---|
| DQ-1: Vendor name variants | High-confidence (>0.72) auto-merged; borderline (0.45–0.72) routed to `human_review.csv` | `purchase_register.csv` → `party_name_raw` vs `party_name`, `human_review.csv` |
| DQ-2: Missing unit prices (~14%) | Imputed from base_amount / qty (flagged) | `purchase_register.csv` → `dq_flag` contains `DQ-2:RATE_IMPUTED` |
| DQ-3: Incomplete Oct 2024 | Flagged in `dq_flag` column for affected rows | `sales_register.csv` / `purchase_register.csv` → `dq_flag` contains `DQ-3:INCOMPLETE_MONTH` |
| DQ-4: Blank customer GSTIN | Filled from ledger master, flagged as alert | `sales_register.csv` → `dq_flag` contains `DQ-4:GSTIN_BLANK_IN_VOUCHER` |
| DQ-5: Zero standard cost | Flagged in inventory | `inventory.csv` → `dq_flag` contains `DQ-5:ZERO_COST` |

## Dependencies

- Python 3.11+
- pandas (pinned in repo `requirements.txt`)
- All other imports are stdlib (`xml.etree`, `difflib`, `logging`)

## Architecture Notes

- **Namespace handling:** `xmlns:UDF="TallyUDF"` is stripped transparently via tag-name comparison.
- **Compatibility shim:** Inventory data is read from nested `INVENTORYENTRIES.LIST` first; falls back to flat sibling tags for older XML formats.
- **No PII in logs:** Party names and SKU IDs are logged; no addresses, phone numbers, or personal data.
- **Deterministic:** Same input always produces the same output.

See `docs/tally_xml_notes.md` for full structure documentation and known simplifications.
