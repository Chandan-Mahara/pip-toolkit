# Tally XML Notes — Structure, Gaps, and Extractor Guidance

> **Audience:** IT team building `extractor/data_extractor.py`.
> Read this before writing XPath selectors or sign-convention assumptions.

---

## What the Hardened XML Gets Right

These features were verified against real Tally Prime exports and are correctly implemented:

| Feature | Tag / Attribute | Status |
|---|---|---|
| Outer hierarchy | `ENVELOPE/BODY/EXPORTDATA/REQUESTDATA/TALLYMESSAGE/VOUCHER` | ✓ correct |
| Namespace on TALLYMESSAGE | `xmlns:UDF="TallyUDF"` | ✓ correct |
| GUID per voucher | `VOUCHER GUID="..."` (uuid5, deterministic from txn_id) | ✓ correct |
| Date format | `<DATE>YYYYMMDD</DATE>` | ✓ correct |
| Voucher type attribute | `VCHTYPE="Sales"` / `VCHTYPE="Purchase"` | ✓ correct |
| Party name in PARTYLEDGERNAME | Real company name (`"Wasim Automotive"`, not `"CUST001"`) | ✓ correct |
| GST ledger entries | Multiple `ALLLEDGERENTRIES.LIST` (Sales + CGST/SGST or IGST) netting to zero | ✓ correct |
| Intra vs inter-state GST | Maharashtra→Maharashtra = CGST+SGST; other states = IGST | ✓ correct |
| ITC-blocked ledger names | `"Input CGST - ITC Blocked"` / `"Input IGST - ITC Blocked"` for PL-5 vendors | ✓ correct |
| Nested inventory block | `INVENTORYENTRIES.LIST` containing `STOCKITEMNAME`, `BILLEDQTY`, `ACTUALQTY`, `RATE`, `AMOUNT` | ✓ correct |
| Blank RATE inside inventory | `<RATE/>` inside `INVENTORYENTRIES.LIST` when DQ-2 price is missing | ✓ correct |
| Party ledger master | `tally_ledger_master.xml` with canonical names + GSTINs for all 85 customers + 55 vendors | ✓ correct |

---

## Deliberate Simplifications

These are **known gaps** that will surface when the extractor moves to real Tally data.
Each entry explains what real Tally does, and what the extractor needs to handle.

### 1 · Voucher-number format — simplified

| Ours | Real Tally Prime |
|---|---|
| `SAL000001`, `PUR000001` (sequential) | `Sal/2023-24/001` or `23-24/0001` (includes FY prefix) |

**Extractor impact:** Do not parse date from voucher number. Always use `<DATE>`. The sequential format is fine for internal de-duplication; on real data, the pattern will be `FY/TYPE/sequence`.

---

### 2 · Voucher AMOUNT sign convention — simplified

Our convention:
- **Sales:** `VOUCHER AMOUNT = +amount_with_gst` (party debit). `ALLLEDGERENTRIES.LIST` entries are negative (credits), sum to `-amount_with_gst`, net = 0.
- **Purchases:** `VOUCHER AMOUNT = +amount_with_gst` (total payable). `ALLLEDGERENTRIES.LIST` debits (Purchase + GST entries) sum to `+amount_with_gst`. Vendor credit is implicit via `PARTYLEDGERNAME`.

Real Tally may additionally include the party as an explicit `ALLLEDGERENTRIES.LIST` entry with a negative amount (making the sum of all ledger entries = 0 without the separate `VOUCHER AMOUNT` element). The extractor should:
1. First try to resolve amounts from named `ALLLEDGERENTRIES.LIST` entries.
2. Fall back to the voucher `AMOUNT` element only if ledger entries are missing.

---

### 3 · Party ledger entry — simplified

Real Tally includes the party as an explicit `ALLLEDGERENTRIES.LIST` entry:
```xml
<ALLLEDGERENTRIES.LIST>
  <LEDGERNAME>Rajasthan Alloys Pvt Ltd</LEDGERNAME>
  <AMOUNT>-118000.00</AMOUNT>   <!-- credit to vendor, in a purchase voucher -->
</ALLLEDGERENTRIES.LIST>
```

Our XML omits this entry — the party is only identified by `PARTYLEDGERNAME` at the voucher level. The extractor should **not** expect a party entry in `ALLLEDGERENTRIES.LIST` to always be present; identify the party from `PARTYLEDGERNAME` instead.

---

### 4 · ALLLEDGERENTRIES.LIST multiplicity — simplified

Real Tally purchase invoices can have 10–20 ledger entries: TDS deduction, freight charges, advance payment adjustments, rounding differences, secondary GST components, etc.

Our XML has at most 3 entries (Purchase Account + CGST + SGST, or Purchase Account + IGST). The extractor must **iterate all entries** and filter by ledger name pattern — never assume a fixed index:
```python
# Correct
itc_blocked = sum(
    float(e.findtext("AMOUNT", 0))
    for e in voucher.findall("ALLLEDGERENTRIES.LIST")
    if "ITC Blocked" in (e.findtext("LEDGERNAME") or "")
)

# Wrong — will break on real data with variable entry count
gst_amount = float(voucher.findall("ALLLEDGERENTRIES.LIST")[1].findtext("AMOUNT"))
```

---

### 5 · Stock item master fields — simplified

| Our `STOCKITEM` fields | Real Tally Prime stock item (common fields) |
|---|---|
| `NAME`, `CATEGORY`, `BASEUNITS`, `STANDARDCOST` | All of ours plus: `OPENINGBALANCE`, `OPENINGRATE`, `OPENINGVALUE`, `CLOSINGBALANCE`, `CLOSINGRATE`, `CLOSINGVALUE`, `BATCHALLOCATIONS.LIST`, `GODOWNALLOCATIONS.LIST`, `COSTESTIMATIONS.LIST` |

**`STANDARDCOST` field name** — this is our fabricated field. Real Tally uses `COSTPRICEPERSINGLEUNIT` for the standard rate, or derives cost through costing methods (`FIFO`, `Standard`, `Avg`). The DQ-5 zero-cost check in the extractor works on our XML; on real Tally, the equivalent check is `COSTPRICEPERSINGLEUNIT = 0` or the costing method returning 0.

---

### 6 · `BILLEDQTY` and `RATE` format — simplified

| Ours | Real Tally Prime |
|---|---|
| `<BILLEDQTY>524 PCS</BILLEDQTY>` | Same format (`"524 Pcs"` or `"524 NOS"`) — real Tally uses the unit's abbreviated name |
| `<RATE>1174.44 / PCS</RATE>` | `"1174.44/Pcs"` (no spaces around slash; case-matched to the unit) |

Parse with: `qty = int(BILLEDQTY.split()[0])`, `rate = float(RATE.split('/')[0].strip())`.

---

### 7 · DQ-1: PARTYLEDGERNAME dedup with ledger master

The four Tata Steel name variants appear on `PARTYLEDGERNAME` in purchase vouchers. The `tally_ledger_master.xml` has the single canonical `"Tata Steel"` entry under `LEDGER NAME="Tata Steel"`.

Extractor de-dup pattern (for real Tally too):
1. Load ledger master: build `{name → canonical_name}` map using fuzzy match (rapidfuzz `token_sort_ratio > 88`).
2. Apply map to `PARTYLEDGERNAME` before any aggregation.
3. Unresolved names (no match in master) → flag as DQ issue.

---

## Extractor XPath Reference

Both our XML and real Tally use the same paths:

```python
# All sales vouchers
sales = root.findall(".//VOUCHER[@VCHTYPE='Sales']")

# Inventory line items (nested — Gap-1 fixed)
for inv in voucher.findall("INVENTORYENTRIES.LIST"):
    sku  = inv.findtext("STOCKITEMNAME")
    qty  = int((inv.findtext("BILLEDQTY") or "0").split()[0])
    rate_raw = inv.findtext("RATE") or ""
    rate = float(rate_raw.split("/")[0].strip()) if rate_raw.strip() else None  # DQ-2

# All ledger entries in a voucher
for entry in voucher.findall("ALLLEDGERENTRIES.LIST"):
    ledger = entry.findtext("LEDGERNAME")
    amount = float(entry.findtext("AMOUNT") or 0)

# PL-5: blocked ITC from XML
blocked = sum(
    float(e.findtext("AMOUNT", 0))
    for e in voucher.findall("ALLLEDGERENTRIES.LIST")
    if "ITC Blocked" in (e.findtext("LEDGERNAME") or "")
)

# Party and GSTIN
party_name = voucher.findtext("PARTYLEDGERNAME")  # may be a DQ-1 variant
party_gstin = voucher.findtext("PARTYGSTIN")       # may be "" for DQ-4 customers

# GUID (for de-duplication in sync scenarios)
guid = voucher.get("GUID")

# Namespace-safe search (strips xmlns if present)
# Use if real Tally adds namespace prefixes to element names:
vouchers = root.findall(".//{*}VOUCHER[@VCHTYPE='Sales']")
```

---

## Files in `datasets/messy/`

| File | Content | DQ issues present |
|---|---|---|
| `tally_sales.xml` | 5,094 sales vouchers (Apr 2023–Mar 2026, Oct-2024 trimmed -40%) | DQ-3 (Oct-24 gaps), DQ-4 (3 blank `PARTYGSTIN`) |
| `tally_purchases.xml` | 2,768 purchase vouchers (Oct-2024 trimmed -60%) | DQ-1 (Tata Steel variants), DQ-2 (14% blank `RATE`), DQ-3 (Oct-24 gaps) |
| `tally_receipts.xml` | 4,827 receipt vouchers (customer collections with `BILLALLOCATIONS.LIST` linking to sales invoices). Recent invoices with payment dates after 2026-03-31 have no receipt → open in AR aging. | DQ-1 (Tata Steel variants on payment vouchers) |
| `tally_payments.xml` | 2,654 payment vouchers (vendor payments with `BILLALLOCATIONS.LIST` linking to purchase POs). Recent POs with payment dates after 2026-03-31 have no payment → open in AP aging. | DQ-1 (Tata Steel variants on payment vouchers) |
| `tally_stock_items.xml` | 220 FG SKU masters | DQ-5 (12 SKUs with `STANDARDCOST = 0.0`) |
| `tally_ledger_master.xml` | 85 customers + 55 vendors, canonical names | None — always clean |
