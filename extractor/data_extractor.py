"""
Alquimie Advisors PIP — Layer 1: Tally Prime XML -> 6 Clean Standardised Tables
================================================================================

Reads messy Tally XML exports and produces:
  1. ledger.csv            — party master (customers + vendors)
  2. inventory.csv         — stock item master (FG SKUs)
  3. sales_register.csv    — line-item sales with GST breakdown
  4. purchase_register.csv — line-item purchases with GST, ITC flags, deduped names
  5. ar_aging.csv          — receivables aging by invoice
  6. ap_aging.csv          — payables aging by invoice

Usage:
    python extractor/data_extractor.py --input datasets/messy/ --output extractor_output/
"""

from __future__ import annotations

import argparse
import logging
import xml.etree.ElementTree as ET
from datetime import date, datetime
from difflib import SequenceMatcher
from pathlib import Path

import pandas as pd

from common.safe_io import write_csv_verified
from common.scope import ScopeReport, Code
from common.pii import mask_pii as _mask_pii

logger = logging.getLogger("pip.extractor")

REFERENCE_DATE = date(2026, 3, 31)

# Inventory schema — used to write a headers-only stub when there is no SKU data,
# so downstream code that reads inventory.csv by column name never breaks.
INVENTORY_COLUMNS = ["sku_id", "name", "category", "unit", "standard_cost", "dq_flag"]


def _detect_tally_legacy(input_dir: Path) -> tuple[bool, str]:
    """Sniff whether the export looks like a legacy (Tally 9 / pre-Prime) schema.

    Tally Prime exports carry an <ENVELOPE> with Prime-era version tags; older Tally 9
    exports use the same <ENVELOPE>/<TALLYMESSAGE> shell but declare an older
    REQUESTDESC/version and omit several Prime-only elements. We look for explicit
    legacy version markers, and treat their presence as a DEGRADED signal rather than
    trying to hard-classify every historical build.
    """
    for fname in ("tally_ledger_master.xml", "tally_sales.xml", "tally_purchases.xml"):
        p = input_dir / fname
        if not p.exists():
            continue
        try:
            head = p.read_text(encoding="utf-8", errors="ignore")[:4000].upper()
        except OSError:
            continue
        # Explicit legacy markers seen in Tally 9 / ERP 9 exports.
        markers = ("TALLY 9", "TALLY9", "RELEASE 9", "VERSION>9", "ERP 9", "ERP9")
        for m in markers:
            if m in head:
                return True, f"legacy version marker {m!r} in {fname}"
    return False, ""

# ---------------------------------------------------------------------------
# XML helpers — namespace-safe, with compatibility shim
# ---------------------------------------------------------------------------

def _strip_ns(tag: str) -> str:
    return tag.split("}", 1)[1] if "}" in tag else tag


def _findtext(el: ET.Element, tag: str, default: str = "") -> str:
    child = el.find(tag)
    if child is not None:
        return (child.text or "").strip()
    for sub in el:
        if _strip_ns(sub.tag) == tag:
            return (sub.text or "").strip()
    return default


def _findall_tag(el: ET.Element, tag: str) -> list[ET.Element]:
    result = el.findall(tag)
    if not result:
        result = [sub for sub in el if _strip_ns(sub.tag) == tag]
    return result


def _find_vouchers(root: ET.Element, vch_type: str) -> list[ET.Element]:
    vouchers = root.findall(f".//VOUCHER[@VCHTYPE='{vch_type}']")
    if not vouchers:
        vouchers = [
            el for el in root.iter()
            if _strip_ns(el.tag) == "VOUCHER" and el.get("VCHTYPE") == vch_type
        ]
    return vouchers


def _parse_date(s: str) -> date | None:
    if not s or len(s) != 8:
        return None
    try:
        return datetime.strptime(s, "%Y%m%d").date()
    except ValueError:
        return None


def _parse_qty(s: str) -> int:
    if not s:
        return 0
    try:
        return int(s.split()[0])
    except (ValueError, IndexError):
        return 0


def _parse_rate(s: str) -> float | None:
    if not s or not s.strip():
        return None
    try:
        return float(s.split("/")[0].strip())
    except (ValueError, IndexError):
        return None


def _fiscal_year(d: date) -> str:
    fy = d.year if d.month >= 4 else d.year - 1
    return f"FY{fy}-{str(fy + 1)[2:]}"


def _aging_bucket(days: int) -> str:
    if days <= 30:
        return "0-30"
    if days <= 60:
        return "31-60"
    if days <= 90:
        return "61-90"
    return "90+"


# ---------------------------------------------------------------------------
# DQ-1: Party name deduplication via ledger master
# ---------------------------------------------------------------------------

def _dedup_score(raw_lower: str, canonical_lower: str) -> float:
    """Combined character + token score for name deduplication.

    Pure SequenceMatcher can mis-rank on shared suffixes (e.g. "Tata Steel
    Industries" matching "Yash Industries" over "Tata Steel").  Token overlap
    corrects this by rewarding matches on the canonical name's core tokens.
    """
    char_ratio = SequenceMatcher(None, raw_lower, canonical_lower).ratio()
    raw_tokens = set(raw_lower.split())
    canon_tokens = set(canonical_lower.split())
    token_overlap = (
        len(raw_tokens & canon_tokens) / max(len(canon_tokens), 1)
    )
    return 0.4 * char_ratio + 0.6 * token_overlap


import re

_INITIALS_RE = re.compile(r"^[A-Za-z]\.(?:[A-Za-z]\.)*$")


def _is_abbreviation_of(raw_token: str, canonical_words: list[str]) -> bool:
    """Check if raw_token is an initialism of canonical_words.

    "T.S." matches ["Tata", "Steel"] because T=T, S=S.
    "J.S." would match ["Jindal", "Steel"] but NOT ["Tata", "Steel"].
    """
    if not _INITIALS_RE.match(raw_token):
        return False
    initials = raw_token.replace(".", "").lower()
    if len(initials) != len(canonical_words):
        return False
    return all(
        init == word[0].lower()
        for init, word in zip(initials, canonical_words)
    )


def _abbreviation_boost(raw: str, canonical: str) -> bool:
    """Return True if raw is an abbreviation-expanded form of canonical.

    Requires BOTH:
      1. A raw token that is an initialism of the canonical's words
      2. At least one shared non-abbreviated distinctive token

    "T.S. Steel" -> "Tata Steel": T.S.=initials(Tata,Steel) + shared "Steel" -> True
    "T.S. Steel" -> "Jindal Steel": T.S.!=initials(Jindal,Steel) -> False
    "T.S. Steel" -> "Essar Steel": T.S.!=initials(Essar,Steel) -> False
    """
    raw_tokens = raw.split()
    canon_words = canonical.split()
    if len(canon_words) < 2:
        return False

    has_initialism = False
    non_abbrev_raw_tokens: list[str] = []
    for tok in raw_tokens:
        if _is_abbreviation_of(tok, canon_words):
            has_initialism = True
        else:
            non_abbrev_raw_tokens.append(tok.lower())

    if not has_initialism:
        return False

    canon_lower = {w.lower() for w in canon_words}
    shared = set(non_abbrev_raw_tokens) & canon_lower
    return len(shared) >= 1


AUTO_MERGE_THRESHOLD = 0.72
REVIEW_THRESHOLD = 0.45


def build_canonical_name_map(
    ledger_names: list[str],
    voucher_names: set[str],
) -> tuple[dict[str, str], list[dict]]:
    """Map raw voucher party names to canonical ledger master names.

    Pass 1 — exact (case-insensitive).
    Pass 2 — abbreviation/initialism check (deterministic, high-confidence).
    Pass 3 — combined char + token fuzzy score (see ``_dedup_score``).

    Returns (name_map, human_review):
      - name_map: {raw_name: canonical_name} — high-confidence merges
      - human_review: list of borderline matches for consultant sign-off
    """
    canonical_set = set(ledger_names)
    canonical_lower = {n.lower(): n for n in ledger_names}

    name_map: dict[str, str] = {}
    human_review: list[dict] = []

    for raw in sorted(voucher_names):
        if raw in canonical_set:
            continue
        low = raw.lower()
        if low in canonical_lower:
            name_map[raw] = canonical_lower[low]
            logger.info("DQ-1 DEDUP (case): '%s' -> '%s'",
                        _mask_pii(raw), _mask_pii(canonical_lower[low]))
            continue

        best_score, best_match = 0.0, None
        abbrev_match = None
        for canonical in ledger_names:
            score = _dedup_score(low, canonical.lower())
            if score > best_score:
                best_score, best_match = score, canonical
            if _abbreviation_boost(raw, canonical):
                abbrev_match = canonical

        if abbrev_match is not None:
            name_map[raw] = abbrev_match
            logger.info(
                "DQ-1 DEDUP (abbreviation): '%s' -> '%s'",
                _mask_pii(raw), _mask_pii(abbrev_match),
            )
        elif best_score >= AUTO_MERGE_THRESHOLD and best_match is not None:
            name_map[raw] = best_match
            logger.info(
                "DQ-1 DEDUP (auto %.2f): '%s' -> '%s'",
                best_score, _mask_pii(raw), _mask_pii(best_match),
            )
        elif best_score >= REVIEW_THRESHOLD and best_match is not None:
            human_review.append({
                "raw_name": raw,
                "suggested_canonical": best_match,
                "score": round(best_score, 3),
                "action": "NEEDS_HUMAN_REVIEW",
            })
            logger.warning(
                "DQ-1 BORDERLINE (%.2f): '%s' -> '%s' — routed to human review",
                best_score, _mask_pii(raw), _mask_pii(best_match),
            )
        else:
            logger.warning(
                "DQ-1 UNRESOLVED: '%s' — best match '%s' @ %.2f (below %.2f)",
                raw, best_match, best_score, REVIEW_THRESHOLD,
            )

    return name_map, human_review


# ---------------------------------------------------------------------------
# GST ledger entry parser (shared by sales + purchase parsers)
# ---------------------------------------------------------------------------

def _parse_ledger_entries(voucher: ET.Element) -> dict:
    """Extract base amount and GST components from ALLLEDGERENTRIES.LIST entries."""
    entries = _findall_tag(voucher, "ALLLEDGERENTRIES.LIST")
    result = {
        "base_amount": 0.0, "cgst": 0.0, "sgst": 0.0, "igst": 0.0,
        "itc_blocked": False,
    }
    for entry in entries:
        ledger_name = _findtext(entry, "LEDGERNAME")
        try:
            amt = float(_findtext(entry, "AMOUNT") or "0")
        except ValueError:
            amt = 0.0

        upper = ledger_name.upper()
        if "PURCHASE ACCOUNT" in upper or "SALES ACCOUNT" in upper:
            result["base_amount"] = abs(amt)
        elif "CGST" in upper:
            result["cgst"] = abs(amt)
            if "ITC BLOCKED" in upper:
                result["itc_blocked"] = True
        elif "SGST" in upper:
            result["sgst"] = abs(amt)
            if "ITC BLOCKED" in upper:
                result["itc_blocked"] = True
        elif "IGST" in upper:
            result["igst"] = abs(amt)
            if "ITC BLOCKED" in upper:
                result["itc_blocked"] = True

    return result


# ---------------------------------------------------------------------------
# Inventory line-item parser with flat-sibling compatibility shim
# ---------------------------------------------------------------------------

def _parse_inventory_lines(voucher: ET.Element) -> list[dict]:
    """Parse INVENTORYENTRIES.LIST; fall back to flat siblings for old-style XML."""
    inv_blocks = _findall_tag(voucher, "INVENTORYENTRIES.LIST")

    if inv_blocks:
        lines = []
        for inv in inv_blocks:
            lines.append({
                "sku_id": _findtext(inv, "STOCKITEMNAME"),
                "qty":    _parse_qty(_findtext(inv, "BILLEDQTY")),
                "rate":   _parse_rate(_findtext(inv, "RATE")),
                "inv_amount": _parse_rate(_findtext(inv, "AMOUNT")),
            })
        return lines

    # Compatibility shim: flat siblings (pre-hardened XML / alternative Tally export)
    sku = _findtext(voucher, "STOCKITEMNAME")
    if sku:
        logger.debug("Flat-sibling fallback for voucher %s",
                      _findtext(voucher, "VOUCHERNUMBER"))
        return [{
            "sku_id": sku,
            "qty":    _parse_qty(_findtext(voucher, "BILLEDQTY")),
            "rate":   _parse_rate(_findtext(voucher, "RATE")),
            "inv_amount": None,
        }]
    return []


# ---------------------------------------------------------------------------
# Table 1: Ledger master
# ---------------------------------------------------------------------------

def parse_ledger_master(xml_path: Path) -> pd.DataFrame:
    logger.info("Parsing ledger master: %s", xml_path)
    if not xml_path.exists():
        raise FileNotFoundError(f"Ledger master not found: {xml_path}")

    tree = ET.parse(xml_path)
    rows = []
    for el in tree.getroot().iter():
        if _strip_ns(el.tag) != "LEDGER":
            continue
        name   = _findtext(el, "NAME")
        parent = _findtext(el, "PARENT")
        gstin  = _findtext(el, "GSTIN") or None
        state  = _findtext(el, "STATENAME")

        party_type = "Customer" if parent == "Sundry Debtors" else "Vendor"
        dq = "DQ-4:BLANK_GSTIN" if not gstin else ""
        if dq:
            logger.info("DQ-4: Blank GSTIN in ledger for %s '%s'", party_type, _mask_pii(name))

        rows.append({
            "party_name": name, "party_type": party_type,
            "gstin": gstin, "state": state,
            "country": _findtext(el, "COUNTRYNAME"),
            "dq_flag": dq,
        })

    df = pd.DataFrame(rows)
    n_cust = (df["party_type"] == "Customer").sum()
    n_vend = (df["party_type"] == "Vendor").sum()
    logger.info("Ledger: %d parties (%d customers, %d vendors)", len(df), n_cust, n_vend)
    return df


# ---------------------------------------------------------------------------
# Table 2: Inventory (stock items)
# ---------------------------------------------------------------------------

def parse_stock_items(xml_path: Path) -> pd.DataFrame:
    """Parse the stock-item master → inventory table.

    Hardened: a missing or empty stock-item file is NOT fatal (no SKU-level data is a
    supported degraded scenario). It returns a headers-only DataFrame so downstream
    code can still address the columns; run_extraction records the SKU_NONE warning.
    """
    logger.info("Parsing stock items: %s", xml_path)
    if not xml_path.exists():
        logger.warning("No stock-item file (%s) — inventory table will be empty "
                       "(no SKU-level data).", xml_path)
        return pd.DataFrame(columns=INVENTORY_COLUMNS)

    tree = ET.parse(xml_path)
    rows = []
    for el in tree.getroot().iter():
        if _strip_ns(el.tag) != "STOCKITEM":
            continue
        sku_id = el.get("NAME", "")
        cost_str = _findtext(el, "STANDARDCOST")
        try:
            cost = float(cost_str) if cost_str else 0.0
        except ValueError:
            cost = 0.0

        dq = "DQ-5:ZERO_COST" if cost == 0.0 else ""
        if dq:
            logger.info("DQ-5: Zero standard cost — SKU '%s'", sku_id)

        rows.append({
            "sku_id": sku_id,
            "name": _findtext(el, "NAME"),
            "category": _findtext(el, "CATEGORY"),
            "unit": _findtext(el, "BASEUNITS"),
            "standard_cost": cost,
            "dq_flag": dq,
        })

    if not rows:
        logger.warning("Stock-item file parsed but contained 0 SKUs — "
                       "inventory table will be empty (no SKU-level data).")
        return pd.DataFrame(columns=INVENTORY_COLUMNS)

    df = pd.DataFrame(rows)
    logger.info("Inventory: %d SKUs (%d zero-cost DQ-5)",
                len(df), (df["standard_cost"] == 0).sum())
    return df


# ---------------------------------------------------------------------------
# Table 3: Sales register
# ---------------------------------------------------------------------------

def parse_sales_vouchers(
    xml_path: Path,
    name_map: dict[str, str],
    gstin_lookup: dict[str, str],
) -> pd.DataFrame:
    logger.info("Parsing sales vouchers: %s", xml_path)
    if not xml_path.exists():
        raise FileNotFoundError(f"Sales XML not found: {xml_path}")

    tree = ET.parse(xml_path)
    vouchers = _find_vouchers(tree.getroot(), "Sales")
    rows: list[dict] = []

    for v in vouchers:
        vch_num  = _findtext(v, "VOUCHERNUMBER")
        date_val = _parse_date(_findtext(v, "DATE"))
        guid     = v.get("GUID", "")

        raw_party  = _findtext(v, "PARTYLEDGERNAME")
        party_name = name_map.get(raw_party, raw_party)

        raw_gstin = _findtext(v, "PARTYGSTIN") or None

        try:
            total = round(float(_findtext(v, "AMOUNT") or "0"), 2)
        except ValueError:
            total = 0.0

        ledger = _parse_ledger_entries(v)
        inv_lines = _parse_inventory_lines(v)

        unmapped = not party_name or not party_name.strip()
        if unmapped:
            party_name = "UNMAPPED"

        if not inv_lines:
            logger.error("PARSE FAILURE: %s has no inventory lines — "
                         "skipped (investigate XML structure)", vch_num)
            continue

        for line in inv_lines:
            dq_flags: list[str] = []

            if unmapped:
                dq_flags.append("DQ-1:UNMAPPED_PARTY")
                logger.warning("DQ-1: Blank party name in %s — mapped to UNMAPPED", vch_num)

            # DQ-4: fill blank GSTIN from ledger master but flag as alert
            gstin = raw_gstin
            if not gstin:
                gstin = gstin_lookup.get(party_name)
                if gstin:
                    dq_flags.append("DQ-4:GSTIN_BLANK_IN_VOUCHER")
                    logger.info("DQ-4 ALERT: GSTIN blank in voucher for '%s' "
                                "(filled from master — verify with client)",
                                _mask_pii(party_name))
                else:
                    dq_flags.append("DQ-4:GSTIN_MISSING")

            rows.append({
                "voucher_number": vch_num,
                "date":           date_val,
                "guid":           guid,
                "party_name":     party_name,
                "gstin":          gstin or "",
                "sku_id":         line["sku_id"],
                "qty":            line["qty"],
                "unit_price":     line["rate"] if line["rate"] is not None else 0.0,
                "base_amount":    round(ledger["base_amount"], 2),
                "cgst":           round(ledger["cgst"], 2),
                "sgst":           round(ledger["sgst"], 2),
                "igst":           round(ledger["igst"], 2),
                "total_amount":   total,
                "fiscal_year":    _fiscal_year(date_val) if date_val else "",
                "dq_flag":        "|".join(dq_flags) if dq_flags else "",
            })

    df = pd.DataFrame(rows)

    # DQ-3: detect incomplete months
    _flag_incomplete_months(df, "date", "Sales")

    dq4 = df["dq_flag"].str.contains("DQ-4", na=False).sum()
    logger.info("Sales register: %d rows, %d DQ-4 GSTIN flags", len(df), dq4)
    return df


# ---------------------------------------------------------------------------
# Table 4: Purchase register
# ---------------------------------------------------------------------------

def parse_purchase_vouchers(
    xml_path: Path,
    name_map: dict[str, str],
) -> pd.DataFrame:
    logger.info("Parsing purchase vouchers: %s", xml_path)
    if not xml_path.exists():
        raise FileNotFoundError(f"Purchases XML not found: {xml_path}")

    tree = ET.parse(xml_path)
    vouchers = _find_vouchers(tree.getroot(), "Purchase")
    rows: list[dict] = []

    for v in vouchers:
        vch_num  = _findtext(v, "VOUCHERNUMBER")
        date_val = _parse_date(_findtext(v, "DATE"))
        guid     = v.get("GUID", "")

        raw_party  = _findtext(v, "PARTYLEDGERNAME")
        party_name = name_map.get(raw_party, raw_party)

        try:
            total = round(float(_findtext(v, "AMOUNT") or "0"), 2)
        except ValueError:
            total = 0.0

        ledger    = _parse_ledger_entries(v)
        inv_lines = _parse_inventory_lines(v)

        unmapped = not party_name or not party_name.strip()
        if unmapped:
            party_name = "UNMAPPED"

        if not inv_lines:
            logger.error("PARSE FAILURE: %s has no inventory lines — "
                         "skipped (investigate XML structure)", vch_num)
            continue

        for line in inv_lines:
            dq_flags: list[str] = []
            rate = line["rate"]

            if unmapped:
                dq_flags.append("DQ-1:UNMAPPED_PARTY")
                logger.warning("DQ-1: Blank party name in %s — mapped to UNMAPPED", vch_num)

            # DQ-2: impute missing rate from base_amount / qty
            if rate is None:
                if line["qty"] > 0 and ledger["base_amount"] > 0:
                    rate = round(ledger["base_amount"] / line["qty"], 2)
                    dq_flags.append("DQ-2:RATE_IMPUTED")
                    logger.debug("DQ-2: Imputed rate %.2f for %s (amount/qty)",
                                 rate, vch_num)
                else:
                    rate = 0.0
                    dq_flags.append("DQ-2:RATE_MISSING")

            if not unmapped and raw_party != party_name:
                dq_flags.append("DQ-1:NAME_DEDUPED")

            rows.append({
                "voucher_number":  vch_num,
                "date":            date_val,
                "guid":            guid,
                "party_name_raw":  raw_party or "",
                "party_name":      party_name,
                "sku_id":          line["sku_id"],
                "qty":             line["qty"],
                "unit_price":      rate,
                "base_amount":     round(ledger["base_amount"], 2),
                "cgst":            round(ledger["cgst"], 2),
                "sgst":            round(ledger["sgst"], 2),
                "igst":            round(ledger["igst"], 2),
                "total_amount":    total,
                "itc_blocked":     ledger["itc_blocked"],
                "fiscal_year":     _fiscal_year(date_val) if date_val else "",
                "dq_flag":         "|".join(dq_flags) if dq_flags else "",
            })

    df = pd.DataFrame(rows)

    _flag_incomplete_months(df, "date", "Purchases")

    dq1 = df["dq_flag"].str.contains("DQ-1", na=False).sum()
    dq2 = df["dq_flag"].str.contains("DQ-2", na=False).sum()
    itc = df["itc_blocked"].sum()
    logger.info("Purchase register: %d rows, %d DQ-1 deduped, %d DQ-2 rate flags, "
                "%d ITC-blocked", len(df), dq1, dq2, itc)
    return df


# ---------------------------------------------------------------------------
# Receipt / Payment voucher parsers
# ---------------------------------------------------------------------------

def parse_receipt_vouchers(
    xml_path: Path, name_map: dict[str, str],
) -> dict[str, list[dict]]:
    """Parse Receipt vouchers → {invoice_ref: [{date, amount, voucher_number}, ...]}."""
    if not xml_path.exists():
        logger.warning("No receipt vouchers file: %s — all invoices treated as open", xml_path)
        return {}

    tree = ET.parse(xml_path)
    vouchers = _find_vouchers(tree.getroot(), "Receipt")
    receipts: dict[str, list[dict]] = {}

    for v in vouchers:
        date_val = _parse_date(_findtext(v, "DATE"))
        vch_num = _findtext(v, "VOUCHERNUMBER")
        try:
            amount = round(float(_findtext(v, "AMOUNT") or "0"), 2)
        except ValueError:
            amount = 0.0

        for bill in _findall_tag(v, "BILLALLOCATIONS.LIST"):
            invoice_ref = _findtext(bill, "NAME")
            if invoice_ref:
                receipts.setdefault(invoice_ref, []).append({
                    "date": date_val,
                    "amount": amount,
                    "voucher_number": vch_num,
                })

    logger.info("Receipts: %d vouchers -> %d invoice references", len(vouchers), len(receipts))
    return receipts


def parse_payment_vouchers(
    xml_path: Path, name_map: dict[str, str],
) -> dict[str, list[dict]]:
    """Parse Payment vouchers → {po_ref: [{date, amount, voucher_number}, ...]}."""
    if not xml_path.exists():
        logger.warning("No payment vouchers file: %s — all POs treated as open", xml_path)
        return {}

    tree = ET.parse(xml_path)
    vouchers = _find_vouchers(tree.getroot(), "Payment")
    payments: dict[str, list[dict]] = {}

    for v in vouchers:
        date_val = _parse_date(_findtext(v, "DATE"))
        vch_num = _findtext(v, "VOUCHERNUMBER")
        try:
            amount = abs(round(float(_findtext(v, "AMOUNT") or "0"), 2))
        except ValueError:
            amount = 0.0

        for bill in _findall_tag(v, "BILLALLOCATIONS.LIST"):
            po_ref = _findtext(bill, "NAME")
            if po_ref:
                payments.setdefault(po_ref, []).append({
                    "date": date_val,
                    "amount": amount,
                    "voucher_number": vch_num,
                })

    logger.info("Payments: %d vouchers -> %d PO references", len(vouchers), len(payments))
    return payments


# ---------------------------------------------------------------------------
# Tables 5 & 6: AR / AP aging (with receipt/payment matching)
# ---------------------------------------------------------------------------

def build_ar_aging(
    sales_df: pd.DataFrame,
    receipts: dict[str, list[dict]],
    ref_date: date = REFERENCE_DATE,
) -> pd.DataFrame:
    rows = []
    for _, inv in sales_df.iterrows():
        vch = inv["voucher_number"]
        inv_date = inv["date"]
        inv_amount = inv["total_amount"]

        receipt_list = receipts.get(vch, [])
        total_received = sum(r["amount"] for r in receipt_list)
        open_balance = round(inv_amount - total_received, 2)

        if receipt_list and open_balance <= 0.01:
            last_receipt = max(receipt_list, key=lambda r: r["date"] or ref_date)
            days = (last_receipt["date"] - inv_date).days if inv_date and last_receipt["date"] else 0
            status = "Paid"
        else:
            days = (ref_date - inv_date).days if inv_date else 0
            status = "Open"
            open_balance = max(0, open_balance) if open_balance > 0.01 else inv_amount

        rows.append({
            "voucher_number": vch,
            "date": inv_date,
            "party_name": inv["party_name"],
            "gstin": inv.get("gstin"),
            "invoice_amount": inv_amount,
            "received_amount": round(total_received, 2),
            "open_balance": round(open_balance, 2),
            "days_outstanding": days,
            "aging_bucket": _aging_bucket(days),
            "status": status,
            "fiscal_year": inv["fiscal_year"],
            "dq_flag": inv.get("dq_flag", ""),
        })

    df = pd.DataFrame(rows)
    n_open = (df["status"] == "Open").sum()
    n_paid = (df["status"] == "Paid").sum()
    logger.info("AR aging: %d rows (%d open, %d paid)", len(df), n_open, n_paid)
    return df


def build_ap_aging(
    purchases_df: pd.DataFrame,
    payments: dict[str, list[dict]],
    ref_date: date = REFERENCE_DATE,
) -> pd.DataFrame:
    rows = []
    for _, po in purchases_df.iterrows():
        vch = po["voucher_number"]
        po_date = po["date"]
        po_amount = po["total_amount"]

        payment_list = payments.get(vch, [])
        total_paid = sum(p["amount"] for p in payment_list)
        open_balance = round(po_amount - total_paid, 2)

        if payment_list and open_balance <= 0.01:
            last_payment = max(payment_list, key=lambda p: p["date"] or ref_date)
            days = (last_payment["date"] - po_date).days if po_date and last_payment["date"] else 0
            status = "Paid"
        else:
            days = (ref_date - po_date).days if po_date else 0
            status = "Open"
            open_balance = max(0, open_balance) if open_balance > 0.01 else po_amount

        rows.append({
            "voucher_number": vch,
            "date": po_date,
            "party_name": po["party_name"],
            "invoice_amount": po_amount,
            "paid_amount": round(total_paid, 2),
            "open_balance": round(open_balance, 2),
            "days_outstanding": days,
            "aging_bucket": _aging_bucket(days),
            "status": status,
            "fiscal_year": po["fiscal_year"],
            "dq_flag": po.get("dq_flag", ""),
        })

    df = pd.DataFrame(rows)
    n_open = (df["status"] == "Open").sum()
    n_paid = (df["status"] == "Paid").sum()
    logger.info("AP aging: %d rows (%d open, %d paid)", len(df), n_open, n_paid)
    return df


# ---------------------------------------------------------------------------
# DQ-3: incomplete-month detector
# ---------------------------------------------------------------------------

def _flag_incomplete_months(df: pd.DataFrame, date_col: str, label: str) -> None:
    """Detect incomplete months and write DQ-3 flag into dq_flag column."""
    if df.empty:
        return
    periods = pd.to_datetime(df[date_col]).dt.to_period("M")
    monthly = periods.value_counts().sort_index()
    median_count = monthly.median()
    incomplete_periods = set()
    for period, count in monthly.items():
        if count < median_count * 0.7:
            incomplete_periods.add(period)
            logger.warning(
                "DQ-3: %s in %s — only %d vouchers (median %.0f) — likely incomplete",
                label, period, count, median_count,
            )
    if incomplete_periods and "dq_flag" in df.columns:
        row_periods = pd.to_datetime(df[date_col]).dt.to_period("M")
        mask = row_periods.isin(incomplete_periods)
        existing = df.loc[mask, "dq_flag"].fillna("")
        new_flag = existing.apply(
            lambda f: f + "|DQ-3:INCOMPLETE_MONTH" if f else "DQ-3:INCOMPLETE_MONTH",
        )
        df.loc[mask, "dq_flag"] = new_flag


# ---------------------------------------------------------------------------
# Main pipeline
# ---------------------------------------------------------------------------

def run_extraction(input_dir: Path, output_dir: Path) -> dict[str, pd.DataFrame]:
    output_dir.mkdir(parents=True, exist_ok=True)

    # ── set up file + console logging ──
    file_handler = logging.FileHandler(output_dir / "extraction.log", mode="w",
                                       encoding="utf-8")
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(logging.Formatter(
        "%(asctime)s  %(levelname)-7s  %(message)s", datefmt="%H:%M:%S"))
    console_handler = logging.StreamHandler()
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(logging.Formatter("  %(message)s"))
    logger.setLevel(logging.DEBUG)
    logger.addHandler(file_handler)
    logger.addHandler(console_handler)

    sep = "=" * 60
    logger.info(sep)
    logger.info("PIP Layer 1 — Tally XML Extraction")
    logger.info(sep)

    scope = ScopeReport("extractor", logger)

    # ── validate inputs (hardened) ──
    # Minimum viable input = ledger + sales + purchases. Missing any of these is a
    # single, clear BLOCKING error — not a raw FileNotFoundError from deep in a parser.
    # tally_stock_items.xml is OPTIONAL: its absence is the supported "no SKU-level
    # data" scenario, handled downstream with a SKU_NONE scope warning.
    for fname in ("tally_ledger_master.xml", "tally_sales.xml", "tally_purchases.xml"):
        p = input_dir / fname
        if not p.exists():
            msg = (f"Required input file missing: {p}. Minimum viable input is "
                   f"tally_ledger_master.xml + tally_sales.xml + tally_purchases.xml "
                   f"in {input_dir}/.")
            scope.blocking(Code.SOURCE_MISSING, msg, affected=[fname])
            scope.write(output_dir)
            raise ValueError(msg)

    # ── legacy-schema detection (Tally 9 / pre-Prime) ──
    is_legacy, why = _detect_tally_legacy(input_dir)
    if is_legacy:
        scope.degraded(
            Code.TALLY_LEGACY,
            f"Export looks like a legacy Tally 9 / pre-Prime schema ({why}). "
            f"Parsing with namespace-tolerant readers; tables that come back empty "
            f"under the legacy schema are surfaced below rather than silently dropped.",
        )

    # ── Table 1: Ledger master ──
    ledger_df = parse_ledger_master(input_dir / "tally_ledger_master.xml")
    ledger_names = ledger_df["party_name"].tolist()
    gstin_lookup = dict(zip(ledger_df["party_name"], ledger_df["gstin"]))

    # ── DQ-1: build canonical name map ──
    # Collect all unique party names from ALL voucher types
    all_raw_names: set[str] = set()
    for xml_file, vch_type in [
        ("tally_purchases.xml", "Purchase"),
        ("tally_sales.xml", "Sales"),
        ("tally_payments.xml", "Payment"),
        ("tally_receipts.xml", "Receipt"),
    ]:
        xml_path = input_dir / xml_file
        if xml_path.exists():
            tree = ET.parse(xml_path)
            for v in _find_vouchers(tree.getroot(), vch_type):
                n = _findtext(v, "PARTYLEDGERNAME")
                if n:
                    all_raw_names.add(n)

    name_map, human_review = build_canonical_name_map(ledger_names, all_raw_names)

    if name_map:
        logger.info("--- DQ-1 dedup summary: %d names auto-merged ---", len(name_map))
        for raw, canon in sorted(name_map.items()):
            logger.info("  '%s' -> '%s'", _mask_pii(raw), _mask_pii(canon))
    else:
        logger.info("DQ-1: No auto-merge name remapping needed.")

    review_path = output_dir / "human_review.csv"
    if human_review:
        logger.info("--- DQ-1 human review: %d borderline matches ---", len(human_review))
        for entry in human_review:
            logger.info("  '%s' -> '%s' (score %.3f) — NEEDS REVIEW",
                        _mask_pii(entry["raw_name"]),
                        _mask_pii(entry["suggested_canonical"]), entry["score"])
        write_csv_verified(pd.DataFrame(human_review), review_path)
    else:
        logger.info("DQ-1: No borderline matches — human_review.csv cleared.")
        if review_path.exists():
            review_path.unlink()

    # ── Table 2: Inventory ──
    inventory_df = parse_stock_items(input_dir / "tally_stock_items.xml")
    if len(inventory_df) == 0:
        scope.degraded(
            Code.SKU_NONE,
            "No SKU-level data (stock-item master absent or empty). inventory.csv is "
            "written headers-only; all inventory/stock ratios are unavailable. "
            "Working capital, AR/AP, DSO and profitability-by-invoice remain valid.",
            affected=["inventory_turnover", "days_inventory", "slob_pct",
                      "zero_cost_sku_check", "negative_cm_leak", "wip_days_leak"],
        )

    # ── Table 3: Sales register ──
    sales_df = parse_sales_vouchers(
        input_dir / "tally_sales.xml", name_map, gstin_lookup,
    )

    # ── Table 4: Purchase register ──
    purchases_df = parse_purchase_vouchers(
        input_dir / "tally_purchases.xml", name_map,
    )

    # ── Parse receipts and payments for aging ──
    receipts = parse_receipt_vouchers(
        input_dir / "tally_receipts.xml", name_map,
    )
    payments = parse_payment_vouchers(
        input_dir / "tally_payments.xml", name_map,
    )

    # ── Table 5: AR aging (with receipt matching) ──
    ar_aging_df = build_ar_aging(sales_df, receipts, REFERENCE_DATE)

    # ── Table 6: AP aging (with payment matching) ──
    ap_aging_df = build_ap_aging(purchases_df, payments, REFERENCE_DATE)

    # ── Export ──
    tables = {
        "ledger":            ledger_df,
        "inventory":         inventory_df,
        "sales_register":    sales_df,
        "purchase_register": purchases_df,
        "ar_aging":          ar_aging_df,
        "ap_aging":          ap_aging_df,
    }
    for name, df in tables.items():
        path = output_dir / f"{name}.csv"
        write_csv_verified(df, path)

    logger.info(sep)
    logger.info("Extraction complete -> %s/", output_dir)
    for name, df in tables.items():
        sz = (output_dir / f"{name}.csv").stat().st_size // 1024
        logger.info("  %s.csv  (%d rows, %d KB)", name, len(df), sz)
    logger.info(sep)

    # ── DQ summary ──
    dq1_count = purchases_df["dq_flag"].str.contains("DQ-1", na=False).sum()
    dq2_count = purchases_df["dq_flag"].str.contains("DQ-2", na=False).sum()
    dq3_sales = sales_df["dq_flag"].str.contains("DQ-3", na=False).sum()
    dq3_purch = purchases_df["dq_flag"].str.contains("DQ-3", na=False).sum()
    dq4_count = sales_df["dq_flag"].str.contains("DQ-4", na=False).sum()
    dq5_count = (inventory_df["standard_cost"] == 0).sum()
    logger.info("DQ-1 vendor name dedup:   %d purchase rows auto-merged "
                "(+ %d borderline -> human_review.csv)", dq1_count, len(human_review))
    logger.info("DQ-2 missing rates:       %d purchase rows (imputed from amount/qty)", dq2_count)
    logger.info("DQ-3 incomplete months:   %d sales + %d purchase rows flagged", dq3_sales, dq3_purch)
    logger.info("DQ-4 GSTIN alerts:        %d sales rows (filled from master, flagged for review)", dq4_count)
    logger.info("DQ-5 zero standard cost:  %d inventory SKUs", dq5_count)

    # ── Under a legacy schema, surface which transactional tables came back empty ──
    if is_legacy:
        empty_legacy = [n for n in ("sales_register", "purchase_register",
                                    "ar_aging", "ap_aging")
                        if len(tables[n]) == 0]
        if empty_legacy:
            scope.degraded(
                Code.TALLY_LEGACY,
                "Legacy Tally schema yielded 0 rows for: "
                + ", ".join(empty_legacy)
                + ". These fields may not exist in the pre-Prime export; review the "
                  "source or re-export from Tally Prime.",
                affected=empty_legacy,
            )

    # ── Write the machine-readable scope report + log summary ──
    scope.log_summary()
    scope.write(output_dir)

    # Clean up handlers to avoid accumulation on repeated calls
    logger.removeHandler(file_handler)
    logger.removeHandler(console_handler)
    file_handler.close()

    return tables


def main() -> None:
    ap = argparse.ArgumentParser(
        description="PIP Layer 1 — Tally Prime XML -> 6 clean standardised tables.",
    )
    ap.add_argument("--input",  default="datasets/messy/",
                    help="Directory containing 4 Tally XML files")
    ap.add_argument("--output", default="extractor_output/",
                    help="Output directory for the 6 CSV tables")
    args = ap.parse_args()
    run_extraction(Path(args.input), Path(args.output))


if __name__ == "__main__":
    main()
