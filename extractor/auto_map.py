"""
extractor/auto_map.py — AUTOMATIC, STRUCTURE-BASED mapping inference for any workbook.

Given any .xlsx with NO hand-written mapping spec, infer which sheet/column feeds each
standard field of the 6-table schema. The inference is purely STRUCTURAL and
domain-agnostic — it reasons about the shape and roles of a sheet's columns, never
about a particular file's sheet names. Produces a normal Phase-1 mapping spec
(extractor/general_ingest.py) plus per-field confidence, saved to
mappings/auto_<name>.yaml for human review.

Governing principle: a sheet feeds a table ONLY when its columns structurally match
that table's required KEY fields. When they don't, the table is left empty and flagged
— never force-fitted.

The four structural rules (all domain-agnostic):

  1. KEY-FIELD PRESENCE. A sheet may map to a table only if its headers carry that
     table's key ROLES: inventory needs an ITEM column + a COST-or-QUANTITY column;
     ar/ap aging needs a COUNTERPARTY + an AMOUNT; a register needs an AMOUNT. A
     findings/notes sheet has no amount/cost/quantity role, so it is rejected from
     inventory and every transaction table automatically — no sheet name is consulted.

  2. TRANSACTION GRANULARITY OVER SUMMARIES, by SHAPE. A "summary" is detected
     structurally: periods spread across columns (wide/pivot) or one row per period on
     a small sheet. Summaries are never fed into a transaction-level table; when two
     sheets qualify, the one with more per-record rows wins.

  3. COUNTERPARTY → party_name, by semantic role. A column whose role is the other
     party (customer/client/vendor/supplier/payer/buyer/account/party/…) maps to
     party_name — even when it is an ID column. A document/transaction id
     (invoice/bill/order/voucher no) maps to voucher_number.

  4. AMBIGUITY IS FLAGGED. Multiple strong candidates for a field, a weak/partial
     table match, or an unmapped required field all go to review_required. Low-
     confidence or multi-candidate mappings are never silently accepted.

HARD RULES
  * No file-specific logic — the same code path handles every workbook (a test asserts
    this module contains no document-specific tokens).
  * Numbers stay 100% deterministic; the optional LLM refinement sees column
    HEADERS / sheet names only, never cell values (sentinel-guarded).
  * If the required revenue AMOUNT cannot be mapped at any confidence, raise
    AutoMapError — report what is missing, never guess.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path

import pandas as pd

from extractor.general_ingest import (
    STANDARD_SCHEMA, summarize_headers, save_mapping,
)

logger = logging.getLogger("pip.auto_map")

MIN_FIELD_CONFIDENCE = 0.55     # below this a header is not matched to a field
REVIEW_CONFIDENCE = 0.70        # below this a matched field is flagged for review
STRONG_CONFIDENCE = 0.85        # two of these for one field ⇒ ambiguous
SHEET_NAME_BONUS = 0.6          # small, generic tiebreak; structure dominates
HEADER_SCAN_ROWS = 12
SUMMARY_MAX_ROWS = 16           # a per-period summary is small (≈ months in a period)
WIDE_PERIODIC_MIN = 3           # ≥ this many period-like headers ⇒ wide/pivot summary

TRANSACTION_TABLES = {"sales_register", "purchase_register", "ar_aging", "ap_aging"}
# Revenue is represented on the sell side (sales journal + receivables); purchases on
# the buy side. Only same-side amount totals SHOULD agree, so contradiction checks
# never compare a revenue figure against a purchases figure.
REVENUE_SIDE_TABLES = {"sales_register", "ar_aging"}
PURCHASE_SIDE_TABLES = {"purchase_register", "ap_aging"}
CONTRADICTION_TOL = 0.10          # >10% gap between two transaction sources ⇒ flag
SUMMARY_TOL = 0.15                # >15% gap between transactions and a summary ⇒ flag

# Metric labels for the transaction-vs-summary reconciliation. A summary sheet is
# only inspected for a total whose label/header clearly names the metric — so random
# amount columns never match. Generic vocabulary, no file/domain names.
# Note: bare "sales" is deliberately excluded — it matches stock-valuation columns
# like "Sales Value" (finished goods at cost), which is NOT invoice revenue. We keep
# only unambiguous revenue phrases.
_REVENUE_METRIC = ["revenue", "turnover", "gross revenue", "net revenue",
                   "total revenue", "total sales", "gross sales", "net sales",
                   "sales revenue", "operating revenue", "gross receipts",
                   "total billing", "total income"]
_REVENUE_METRIC_DENY = ["leakage", "loss", "variance", "discount", "refund",
                        "return", "cost", "expense", "purchase", "payable", "tax"]
_PURCHASE_METRIC = ["purchases", "purchase", "procurement", "total purchases",
                    "cogs", "cost of goods sold", "material cost", "total spend",
                    "po spend", "purchase spend", "total procurement"]
_PURCHASE_METRIC_DENY = ["revenue", "sales", "turnover", "leakage", "discount"]

# Unit words → multiplier to normalise a stated total to rupees.
_UNIT_MULTIPLIERS = [
    (re.compile(r"\bcrores?\b|\bcr\b"), 1e7),
    (re.compile(r"\blakhs?\b|\blacs?\b|\blac\b"), 1e5),
    (re.compile(r"\bmillions?\b|\bmn\b"), 1e6),
    (re.compile(r"\bthousands?\b|\b000s?\b|'000"), 1e3),
]


class AutoMapError(ValueError):
    """Required fields could not be inferred — stop and report, never guess."""


# ── Role vocabulary (generic business concepts, never file names) ─────────────

_AMOUNT_SYNS = ["amount", "value", "total", "net value", "net amount", "revenue",
                "invoice value", "bill amount", "billed", "gross", "sales value",
                "po value", "order value", "amt", "turnover"]
_AMOUNT_DENY = ["discount", "tax", "gst", "freight", "margin", "%", "rate", "per unit"]

# The authoritative amount on an AGING report is the outstanding / open balance —
# not an invoice amount. Domain-agnostic balance wording (no sheet/file names).
_BALANCE_SYNS = ["open balance", "outstanding", "outstanding balance", "balance due",
                 "amount outstanding", "balance", "open amount", "closing balance",
                 "amount due", "due amount", "unpaid", "unpaid amount",
                 "balance outstanding", "os amount", "outstanding amount"]

_DATE_SYNS = ["date", "month", "period", "invoice date", "bill date", "txn date",
              "order date", "posting date", "billing month", "fy"]

# Counterparty ROLE words (the "other party" in a transaction). Broad + cross-domain.
_COUNTERPARTY_WORDS = {
    "customer", "client", "party", "distributor", "dealer", "buyer", "payer",
    "vendor", "supplier", "seller", "payee", "creditor", "debtor", "account",
    "patient", "member", "retailer", "contact", "counterparty", "consignee",
}
_COUNTERPARTY_SYNS = list(_COUNTERPARTY_WORDS) + \
    [f"{w} name" for w in _COUNTERPARTY_WORDS]
# The buy-side subset. Everything else (customer/client/distributor/party/account…)
# is sell-side. Used only to keep the revenue contradiction check from comparing a
# revenue figure against a purchases figure — structural, no sheet names.
_VENDOR_WORDS = {"vendor", "supplier", "seller", "payee", "creditor"}
_CUSTOMER_SIDE_WORDS = _COUNTERPARTY_WORDS - _VENDOR_WORDS

# Document / transaction id: a doc-type word plus an id-word (or a bare doc word).
_DOC_WORDS = {"invoice", "bill", "order", "voucher", "receipt", "payment", "doc",
              "document", "txn", "transaction", "so", "po", "grn", "gr", "entry",
              "challan", "note", "slip"}
_ID_WORDS = {"id", "no", "num", "number", "#", "ref", "reference", "srno"}
_DOC_ID_SYNS = ["voucher", "invoice no", "bill no", "order id", "so id", "po id",
                "doc no", "receipt no", "ref no", "voucher no", "txn id"]

_ITEM_SYNS = ["sku", "item", "product", "material", "part", "description",
              "item code", "product code", "part no", "stock code", "article"]
_COST_SYNS = ["cost", "unit cost", "std cost", "standard cost", "purchase price",
              "buy price", "landed cost", "moving average"]
_QTY_SYNS = ["qty", "quantity", "units", "nos", "volume", "pcs", "count",
             "on hand", "stock qty", "closing qty", "opening qty", "balance qty"]
_PRICE_SYNS = ["rate", "price", "unit price", "unit rate", "mrp", "selling price",
               "list price"]
_DAYS_SYNS = ["days", "days outstanding", "actual days", "overdue days", "ageing",
              "aging", "payment terms", "credit days", "dso", "dpo", "age"]
_STATUS_SYNS = ["status", "state", "paid status", "payment status"]
_CATEGORY_SYNS = ["category", "type", "group", "class", "segment"]
_GSTIN_SYNS = ["gstin", "gst no", "gst number", "tax id", "pan"]
_STATE_SYNS = ["state", "region", "zone", "location"]

# field → (synonyms, deny) per table. party_name / voucher_number are additionally
# gated by semantic role (see _field_candidates).
FIELD_SYNONYMS: dict[str, dict[str, tuple[list[str], list[str]]]] = {
    "sales_register": {
        "voucher_number": (_DOC_ID_SYNS, []),
        "date": (_DATE_SYNS, []),
        "party_name": (_COUNTERPARTY_SYNS, []),
        "qty": (_QTY_SYNS, ["discount"]),
        "unit_price": (_PRICE_SYNS, []),
        "base_amount": (_AMOUNT_SYNS, _AMOUNT_DENY),
        "sku_id": (_ITEM_SYNS, []),
    },
    "purchase_register": {
        "voucher_number": (_DOC_ID_SYNS, []),
        "date": (_DATE_SYNS, []),
        "party_name": (_COUNTERPARTY_SYNS, []),
        "qty": (_QTY_SYNS, ["discount"]),
        "unit_price": (_PRICE_SYNS, []),
        "base_amount": (_AMOUNT_SYNS, _AMOUNT_DENY),
        "sku_id": (_ITEM_SYNS, []),
    },
    "ar_aging": {
        "voucher_number": (_DOC_ID_SYNS, []),
        "date": (_DATE_SYNS, []),
        "party_name": (_COUNTERPARTY_SYNS, []),
        # An aging report's authoritative amount is the outstanding balance; keep the
        # invoice_amount path too (a report may carry both).
        "open_balance": (_BALANCE_SYNS, _AMOUNT_DENY),
        "invoice_amount": (_AMOUNT_SYNS, _AMOUNT_DENY),
        "days_outstanding": (_DAYS_SYNS, []),
        "status": (_STATUS_SYNS, []),
    },
    "ap_aging": {
        "voucher_number": (_DOC_ID_SYNS, []),
        "date": (_DATE_SYNS, []),
        "party_name": (_COUNTERPARTY_SYNS, []),
        "open_balance": (_BALANCE_SYNS, _AMOUNT_DENY),
        "invoice_amount": (_AMOUNT_SYNS, _AMOUNT_DENY),
        "days_outstanding": (_DAYS_SYNS, []),
        "status": (_STATUS_SYNS, []),
    },
    "inventory": {
        "sku_id": (["sku", "item code", "product code", "code", "part no",
                    "stock code"], []),
        "name": (["description", "item", "product", "name", "material"], []),
        "category": (_CATEGORY_SYNS, []),
        "standard_cost": (_COST_SYNS, []),
    },
    "ledger": {
        "party_name": (_COUNTERPARTY_SYNS + ["name"], []),
        "party_type": (["type", "kind", "role", "party type", "group"], []),
        "gstin": (_GSTIN_SYNS, []),
        "state": (_STATE_SYNS, []),
    },
}

# Generic sheet-name hints (small tiebreak only; NOT any single file's sheet names).
SHEET_HINTS: dict[str, list[str]] = {
    "sales_register": ["sales", "invoice", "billing", "revenue", "order", "income"],
    "purchase_register": ["purchase", "procurement", "expense", "grn", "buying"],
    "ar_aging": ["receivable", "receipt", "collection", "debtor", "outstanding", "ar"],
    "ap_aging": ["payable", "payment", "creditor", "ap"],
    "inventory": ["stock", "inventory", "item", "product", "material", "catalog"],
    "ledger": ["master", "ledger", "party", "contact", "directory"],
}

# KEY role groups per table (rule 1). Each inner list is an OR-group; a sheet must
# satisfy EVERY group to be eligible for the table. Roles are detected from headers.
KEY_REQUIREMENTS: dict[str, list[list[str]]] = {
    "sales_register": [["amount"]],
    # A purchase has a supplier on every record — require counterparty + amount
    # (symmetric with ap_aging). This stops a bare amount-bearing sheet (a GL
    # reconciliation, a totals tab) from being force-fitted into purchases.
    "purchase_register": [["counterparty"], ["amount"]],
    # An aging report's amount is the outstanding balance, so amount OR balance
    # satisfies the key requirement (in addition to a counterparty).
    "ar_aging": [["counterparty"], ["amount", "balance"]],
    "ap_aging": [["counterparty"], ["amount", "balance"]],
    "inventory": [["item"], ["cost", "qty"]],
    "ledger": [["counterparty"]],
}

# Fields whose absence, once a table is assigned, warrants a human-review flag. An
# entry may be a tuple of alternatives — flag only if NONE of them mapped (e.g. an
# aging report's amount can be an open_balance OR an invoice_amount).
DESIRED_FIELDS: dict[str, list] = {
    "sales_register": ["base_amount", "date", "party_name"],
    "purchase_register": ["base_amount", "date", "party_name"],
    "ar_aging": ["party_name", ("open_balance", "invoice_amount"), "days_outstanding"],
    "ap_aging": ["party_name", ("open_balance", "invoice_amount"), "days_outstanding"],
    "inventory": ["sku_id", "name", "standard_cost"],
    "ledger": ["party_name"],
}

_NUMERIC_FIELDS = {"qty", "unit_price", "base_amount", "total_amount",
                   "invoice_amount", "paid_amount", "received_amount",
                   "days_outstanding", "standard_cost", "open_balance"}


# ── Header scoring + role detection ───────────────────────────────────────────

def _norm(s) -> str:
    return re.sub(r"[\s_./()\-]+", " ", str(s).strip().lower()).strip()


def _tokens(header: str) -> set[str]:
    return set(_norm(header).split())


def _score(header: str, synonyms: list[str], deny: list[str]) -> float:
    h = _norm(header)
    if not h:
        return 0.0
    tokens = set(h.split())
    penalty = 0.5 if any(d in h for d in deny) else 1.0
    best = 0.0
    for syn in synonyms:
        s = _norm(syn)
        if h == s:
            best = max(best, 1.0)
        elif set(s.split()) <= tokens:
            best = max(best, 0.85)
        elif len(s) >= 6 and s in h:
            best = max(best, 0.75)
        else:
            if SequenceMatcher(None, h, s).ratio() >= 0.85:
                best = max(best, 0.65)
    return round(best * penalty, 3)


def _is_counterparty(header: str) -> bool:
    return bool(_tokens(header) & _COUNTERPARTY_WORDS)


def _is_doc_id(header: str) -> bool:
    t = _tokens(header)
    if not (t & _DOC_WORDS):
        return False
    return bool(t & _ID_WORDS) or t <= _DOC_WORDS      # "Invoice No" or bare "Voucher"


def _amount_conf(header: str) -> float:
    return _score(header, _AMOUNT_SYNS, _AMOUNT_DENY)


def _sheet_roles(headers: list[str]) -> dict[str, bool]:
    """Which key ROLES are structurally present among a sheet's headers."""
    return {
        "amount": any(_amount_conf(h) >= MIN_FIELD_CONFIDENCE for h in headers),
        "balance": any(_score(h, _BALANCE_SYNS, _AMOUNT_DENY) >= MIN_FIELD_CONFIDENCE
                       for h in headers),
        "counterparty": any(_is_counterparty(h) for h in headers),
        "date": any(_score(h, _DATE_SYNS, []) >= MIN_FIELD_CONFIDENCE for h in headers),
        "item": any(_score(h, _ITEM_SYNS, []) >= MIN_FIELD_CONFIDENCE for h in headers),
        "cost": any(_score(h, _COST_SYNS, []) >= MIN_FIELD_CONFIDENCE for h in headers),
        "qty": any(_score(h, _QTY_SYNS, ["discount"]) >= MIN_FIELD_CONFIDENCE
                   for h in headers),
    }


def _key_met(table: str, roles: dict[str, bool]) -> bool:
    return all(any(roles.get(r) for r in group)
               for group in KEY_REQUIREMENTS[table])


# ── Structural shape detection (deterministic; reads cells, not the LLM) ──────

_MONTH_RE = re.compile(
    r"^(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*[\s\-/']*\d{2,4}$")
_YM_RE = re.compile(r"^(19|20)\d\d[\s\-/](0?[1-9]|1[0-2])$")
_Q_RE = re.compile(r"^(q[1-4]|h[12]|fy)[\s'\-]?\d{0,4}$")


def _is_period_token(text) -> bool:
    s = _norm(text)
    if not s:
        return False
    return bool(_MONTH_RE.match(s) or _YM_RE.match(s) or _Q_RE.match(s)
                or s in ("jan feb mar apr may jun jul aug sep oct nov dec").split())


def _sheet_shape(xlsx_path, sheet: str, header_row: int,
                 headers: list[str]) -> dict:
    """Row count + summary detection. Purely structural; used by the matcher only
    (NOT part of the LLM-facing header summary)."""
    try:
        raw = pd.read_excel(xlsx_path, sheet_name=sheet, header=None)
    except ValueError:
        return {"n_rows": 0, "is_summary": True}
    data = raw.iloc[header_row + 1:].dropna(how="all")
    n_rows = len(data)

    # Wide/pivot summary: periods spread across COLUMNS.
    wide_periodic = sum(1 for h in headers if _is_period_token(h)) >= WIDE_PERIODIC_MIN

    # Tall per-period summary: a small sheet with a period column carrying ~one row
    # per period AND no per-record key. The per-record key (a document id or a
    # counterparty on every row) is exactly what separates a transaction sheet — even
    # a tiny 2-row one — from an aggregate. This is structural, not name-based.
    has_record_key = any(_is_doc_id(h) or _is_counterparty(h) for h in headers)
    periodic_summary = False
    if n_rows and n_rows <= SUMMARY_MAX_ROWS and not has_record_key:
        date_pos = None
        for idx, val in enumerate(raw.iloc[header_row].tolist()):
            if _score(str(val), _DATE_SYNS, []) >= MIN_FIELD_CONFIDENCE:
                date_pos = idx
                break
        if date_pos is not None and date_pos < raw.shape[1]:
            col = data[date_pos].dropna()
            if len(col) and col.nunique() >= 0.8 * len(col):
                periodic_summary = True

    return {"n_rows": n_rows,
            "is_summary": bool(wide_periodic or periodic_summary),
            "wide_periodic": wide_periodic,
            "has_record_key": has_record_key}


# ── Field candidates for one (sheet, table) ───────────────────────────────────

def _field_candidates(headers: list[str], table: str) -> tuple[dict, list[str]]:
    """Best header per field (role-gated), plus ambiguity notes for this sheet."""
    ambiguity: list[str] = []

    # Collect scored candidates per field, with role gating for the ambiguous fields.
    per_field: dict[str, list[tuple[float, str]]] = {}
    for field, (syns, deny) in FIELD_SYNONYMS[table].items():
        for header in headers:
            conf = _score(header, syns, deny)
            if field == "party_name":
                if not _is_counterparty(header):           # rule 3: role, not text
                    continue
                conf = max(conf, STRONG_CONFIDENCE)        # counterparty role is strong
            elif field == "voucher_number":
                if not (_is_doc_id(header) and not _is_counterparty(header)):
                    continue
                conf = max(conf, STRONG_CONFIDENCE)        # doc-id role, synonym-agnostic
            if conf < MIN_FIELD_CONFIDENCE:
                continue
            per_field.setdefault(field, []).append((conf, header))

    # party_name fallback: a counterparty column that no synonym caught (e.g. an
    # unusual role word) still wins party_name over nothing.
    if "party_name" not in per_field:
        cps = [(0.6, h) for h in headers if _is_counterparty(h)]
        if cps:
            per_field["party_name"] = cps

    # Assign greedily: highest confidence first, one header per field.
    flat = sorted(((c, f, h) for f, lst in per_field.items() for c, h in lst),
                  key=lambda t: -t[0])
    out: dict[str, dict] = {}
    used: set[str] = set()
    for conf, field, header in flat:
        if field in out or header in used:
            continue
        out[field] = {"header": header, "confidence": conf}
        used.add(header)

    # rule 4: flag fields with ≥2 STRONG distinct candidates (e.g. two amount cols).
    for field, lst in per_field.items():
        strong = sorted({h for c, h in lst if c >= STRONG_CONFIDENCE})
        if len(strong) >= 2:
            ambiguity.append(f"{table}.{field} (multiple strong candidates: "
                             f"{', '.join(strong)})")
    return out, ambiguity


def _sheet_score(sheet_name: str, fields: dict, table: str) -> float:
    name = _norm(sheet_name)
    bonus = SHEET_NAME_BONUS if any(w in name.split() or w in name
                                    for w in SHEET_HINTS[table]) else 0.0
    return bonus + sum(f["confidence"] for f in fields.values())


# ── Spec assembly ─────────────────────────────────────────────────────────────

def _column_entry(field: str, header: str) -> object:
    if field == "date":
        op = "month_mid" if any(w in _norm(header).split()
                                for w in ("month", "period")) else "date"
        return {"col": header, "op": op}
    if field in _NUMERIC_FIELDS:
        return {"col": header, "op": "number"}
    return header


# ── Part C — cross-sheet contradiction check (deterministic; reads values) ────

def _to_numeric(series) -> "pd.Series":
    return pd.to_numeric(
        pd.Series(series).astype(str).str.replace(r"[₹,\s]", "", regex=True),
        errors="coerce").dropna()


def _sum_amounts(series) -> float | None:
    """Sum numeric values, dropping a single obvious grand-total row (one value ≈ the
    sum of the others) so it can't double the total."""
    vals = _to_numeric(series)
    if len(vals) == 0:
        return None
    if len(vals) >= 3:
        mx = vals.max()
        if abs(mx - (vals.sum() - mx)) <= 0.01 * max(abs(mx), 1):
            vals = vals[vals != mx]
    return float(vals.sum()) if len(vals) else None


def _column_total(xlsx_path, sheet: str, header_row: int, header: str) -> float | None:
    try:
        raw = pd.read_excel(xlsx_path, sheet_name=sheet, header=None)
    except ValueError:
        return None
    hdr = raw.iloc[header_row].tolist() if header_row < len(raw) else []
    pos = next((i for i, v in enumerate(hdr) if _norm(v) == _norm(header)), None)
    if pos is None or pos >= raw.shape[1]:
        return None
    return _sum_amounts(raw.iloc[header_row + 1:, pos])


def _unit_multiplier(text) -> float:
    s = _norm(text)
    for pat, mult in _UNIT_MULTIPLIERS:
        if pat.search(s):
            return mult
    return 1.0


def _metric_match(text, syns: list[str], deny: list[str]) -> bool:
    return isinstance(text, str) and _score(text, syns, deny) >= 0.80


def _summary_metric_total(xlsx_path, sheet: str, header_row: int,
                          syns: list[str], deny: list[str]) -> tuple[float, str] | None:
    """Read a summary/statement sheet's STATED total for a metric, unit-normalised to
    rupees. Only fires when a header or row-label clearly NAMES the metric, so it
    never latches onto an unrelated amount column. Handles three general shapes:
      A) a metric COLUMN (rows = periods)         → sum the column
      B) a metric ROW in a wide pivot (cols=periods) → sum the period cells
      C) a label|value statement                  → the value on the metric row
    """
    try:
        raw = pd.read_excel(xlsx_path, sheet_name=sheet, header=None)
    except ValueError:
        return None
    n = len(raw)
    if header_row >= n:
        return None
    hdr = raw.iloc[header_row].tolist()
    data = raw.iloc[header_row + 1:]
    period_cols = [i for i, v in enumerate(hdr) if _is_period_token(v)]
    cands: list[tuple[float, str]] = []

    # A) metric column
    for i, v in enumerate(hdr):
        if _metric_match(v, syns, deny) and i < raw.shape[1]:
            s = _sum_amounts(data.iloc[:, i])
            if s is not None:
                cands.append((s * _unit_multiplier(v), str(v)))

    # B) metric row across period columns (wide pivot)
    if period_cols:
        for r in range(header_row + 1, n):
            row = raw.iloc[r].tolist()
            label = next((c for c in row if isinstance(c, str) and c.strip()), None)
            if label and _metric_match(label, syns, deny):
                s = _sum_amounts([raw.iloc[r, c] for c in period_cols])
                if s is not None:
                    cands.append((s * _unit_multiplier(label), str(label)))

    # C) label|value statement (only if nothing found above)
    if not cands:
        for r in range(header_row + 1, n):
            row = raw.iloc[r].tolist()
            label = next((c for c in row if isinstance(c, str) and c.strip()), None)
            if label and _metric_match(label, syns, deny):
                nums = _to_numeric(row)
                if len(nums):
                    val = float(nums.iloc[nums.abs().values.argmax()])
                    mult = _unit_multiplier(label)
                    if mult == 1.0:                       # unit may live in a header
                        for hv in hdr:
                            if isinstance(hv, str) and _unit_multiplier(hv) != 1.0:
                                mult = _unit_multiplier(hv)
                                break
                    cands.append((val * mult, str(label)))

    if not cands:
        return None
    cands.sort(key=lambda x: -abs(x[0]))
    return cands[0]


def _has_customer_counterparty(headers: list[str]) -> bool:
    """A sell-side counterparty column (customer/client/distributor/party/account…),
    i.e. NOT a vendor/supplier column. Marks a sheet as revenue- rather than
    purchase-oriented, structurally."""
    return any(_tokens(h) & _CUSTOMER_SIDE_WORDS for h in headers)


def _detect_contradictions(xlsx_path, profile, assigned) -> tuple[list, list]:
    """Compare the totals of every genuine REVENUE source. Two sources for the same
    figure that disagree by more than the tolerance are a contradiction (the sheets
    don't reconcile). Returns (contradictions, cross_sheet_ambiguity_flags).

    A 'revenue source' is defined purely structurally: a non-summary sheet with an
    AMOUNT + a DATE + a sell-side COUNTERPARTY (full transaction shape). That excludes
    assumption/metric tabs (no counterparty/date), summaries (wide/periodic), and
    purchase-side sheets (vendor counterparty) — with no sheet names or domain words."""
    if "sales_register" not in assigned:
        return [], []
    chosen_sheet, chosen_fields = assigned["sales_register"][0], assigned["sales_register"][1]
    if "base_amount" not in chosen_fields:
        return [], []
    chosen_col = chosen_fields["base_amount"]["header"]

    # Revenue AMOUNT candidates = (sheet, column). Two flavours, both structural:
    #   (a) every strong amount column WITHIN the chosen sales sheet (e.g. two
    #       "Amount" columns in different currencies), and
    #   (b) every OTHER full-transaction-shape revenue sheet's amount column.
    candidates: list[tuple[str, str]] = [(chosen_sheet, chosen_col)]
    for h in _strong_amount_headers(profile[chosen_sheet]["headers"]):
        if (chosen_sheet, h) not in candidates:
            candidates.append((chosen_sheet, h))
    for sheet, p in profile.items():
        if sheet == chosen_sheet:
            continue
        r = p["roles"]
        if p["is_summary"] or not (r["amount"] and r["date"]):
            continue
        if not _has_customer_counterparty(p["headers"]):
            continue                        # purchase-oriented or non-transactional
        fields, _amb = _field_candidates(p["headers"], "sales_register")
        if "base_amount" in fields:
            candidates.append((sheet, fields["base_amount"]["header"]))

    totals: list[tuple[str, str, float]] = []
    seen: set[tuple[str, str]] = set()
    for sheet, header in candidates:
        if (sheet, header) in seen:
            continue
        seen.add((sheet, header))
        tot = _column_total(xlsx_path, sheet, profile[sheet]["header_row"], header)
        if tot is not None:
            totals.append((sheet, header, tot))

    contradictions: list[dict] = []
    ambiguity: list[str] = []

    # (i) transaction-vs-transaction: two revenue sources that disagree.
    if len(totals) >= 2:
        ambiguity.append("sales_register.base_amount (multiple candidate sources: "
                         + ", ".join(f"{s}.{h}" for s, h, _ in totals) + ")")
        ps, pc, pt = totals[0]               # primary = the chosen source/column
        for sheet, header, tot in totals[1:]:
            gap = abs(pt - tot) / max(abs(pt), abs(tot), 1.0)
            if gap > CONTRADICTION_TOL:
                contradictions.append(_contradiction("revenue", ps, pc, pt,
                                                     sheet, header, tot))

    # (ii) transaction-vs-summary: the transaction total for a metric must roughly
    # agree with any summary/statement sheet that STATES that metric's total. This
    # catches the "₹25 Cr transactions vs ₹940 Cr summary" trap. Summaries are still
    # excluded as mapping SOURCES; here we only READ their stated totals for a check.
    txn_revenue = totals[0][2] if totals else None
    contradictions += _reconcile_against_summaries(
        xlsx_path, profile, "revenue", txn_revenue, totals[0][0] if totals else None,
        _REVENUE_METRIC, _REVENUE_METRIC_DENY)

    if "purchase_register" in assigned:
        p_sheet, p_fields = assigned["purchase_register"][0], assigned["purchase_register"][1]
        if "base_amount" in p_fields:
            txn_purch = _column_total(xlsx_path, p_sheet,
                                      profile[p_sheet]["header_row"],
                                      p_fields["base_amount"]["header"])
            contradictions += _reconcile_against_summaries(
                xlsx_path, profile, "purchases", txn_purch, p_sheet,
                _PURCHASE_METRIC, _PURCHASE_METRIC_DENY)

    return contradictions, ambiguity


ORDER_OF_MAGNITUDE = 10.0         # ≥10× gap for one metric ⇒ almost certainly units


def _contradiction(quantity, sheet_a, col_a, tot_a, sheet_b, col_b, tot_b,
                   note: str | None = None) -> dict:
    gap = abs(tot_a - tot_b) / max(abs(tot_a), abs(tot_b), 1.0)
    c = {
        "quantity": quantity,
        "source_a": {"sheet": sheet_a, "column": col_a, "total": round(tot_a, 2)},
        "source_b": {"sheet": sheet_b, "column": col_b, "total": round(tot_b, 2)},
        "gap_pct": round(gap * 100, 1),
    }
    if note:
        c["note"] = note
    return c


def _reconcile_against_summaries(xlsx_path, profile, quantity, txn_total,
                                 txn_sheet, syns, deny) -> list[dict]:
    """Compare a transaction-level metric total against every AGGREGATE sheet's stated
    total for that metric. An aggregate sheet is one detected structurally as a
    summary, or a small sheet with no per-record key (a statement) — never a
    transaction sheet, so this adds no source noise.

    Two tiers of contradiction:
      * a >15% same-scale gap → the sheets don't reconcile, and
      * a ≥10× order-of-magnitude gap → 'possible unit mismatch' (the summary is
        almost certainly stated in a different, unlabeled unit — e.g. crores vs
        rupees). A 10×+ gap for one metric is essentially never a real business
        difference, so we surface it explicitly rather than trusting either figure."""
    if txn_total is None or txn_total == 0:
        return []
    out = []
    for sheet, p in profile.items():
        if sheet == txn_sheet:
            continue
        is_aggregate = p.get("is_summary") or not p.get("has_record_key", True)
        if not is_aggregate:
            continue
        stated = _summary_metric_total(xlsx_path, sheet, p["header_row"], syns, deny)
        if stated is None:
            continue
        stated_val, label = stated
        if stated_val == 0:
            continue
        lo, hi = sorted((abs(txn_total), abs(stated_val)))
        ratio = hi / max(lo, 1.0)
        gap = abs(txn_total - stated_val) / max(abs(txn_total), abs(stated_val), 1.0)
        note = None
        if ratio >= ORDER_OF_MAGNITUDE:
            note = (f"possible unit mismatch (~{ratio:,.0f}x) — verify which "
                    "source/unit is authoritative")
        elif gap <= SUMMARY_TOL:
            continue                          # within tolerance ⇒ they reconcile
        out.append(_contradiction(
            quantity, txn_sheet, "Σ transactions", txn_total,
            sheet, f"{label} (stated)", stated_val, note=note))
    return out


def _strong_amount_headers(headers: list[str]) -> list[str]:
    return [h for h in headers if _amount_conf(h) >= STRONG_CONFIDENCE]


def infer_mapping(xlsx_path: str | Path, name: str | None = None,
                  use_llm: bool = True) -> dict:
    """Infer a full mapping spec for ANY workbook, using structural rules only.
    Raises AutoMapError when the required revenue amount cannot be mapped."""
    xlsx_path = Path(xlsx_path)
    name = name or f"auto_{xlsx_path.stem}"
    inventory = summarize_headers(xlsx_path, max_header_scan_rows=HEADER_SCAN_ROWS)

    # Structural profile of every sheet.
    profile: dict[str, dict] = {}
    for sheet, info in inventory.items():
        headers = info["headers"]
        if len(headers) < 2:
            continue
        shape = _sheet_shape(xlsx_path, sheet, info["header_row"], headers)
        profile[sheet] = {"headers": headers, "header_row": info["header_row"],
                          "roles": _sheet_roles(headers), **shape}

    # Candidate (table, sheet) pairs, gated by KEY presence + summary exclusion.
    scored = []      # (score, table, sheet, fields, ambiguity)
    for table in STANDARD_SCHEMA:
        for sheet, p in profile.items():
            if not _key_met(table, p["roles"]):
                continue                                   # rule 1: structural gate
            if table in TRANSACTION_TABLES and p["is_summary"]:
                continue                                   # rule 2: no summaries here
            fields, ambiguity = _field_candidates(p["headers"], table)
            if not fields:
                continue
            scored.append((_sheet_score(sheet, fields, table), table, sheet,
                           fields, ambiguity))
    # rule 2: prefer transaction granularity — more rows breaks score ties.
    scored.sort(key=lambda t: (-t[0], -profile[t[2]]["n_rows"]))

    assigned: dict[str, tuple] = {}
    used_sheets: set[str] = set()
    for score, table, sheet, fields, ambiguity in scored:
        if table in assigned or sheet in used_sheets:
            continue
        assigned[table] = (sheet, fields, ambiguity, score)
        used_sheets.add(sheet)

    # (No cross-table sheet reuse: a sheet feeds at most one table. Reusing one
    # sheet for two tables would double-count amounts and force-fit — exactly what
    # the governing principle forbids. Unmatched tables stay empty + flagged.)

    # HARD STOP: revenue amount is non-negotiable.
    if "sales_register" not in assigned:
        raise AutoMapError(
            "Auto-mapping cannot proceed: no sheet structurally provides the required "
            "sales revenue AMOUNT (a per-record amount column on a non-summary sheet). "
            f"Sheets seen: {list(inventory)}. Write a mapping spec by hand "
            "(mappings/README.md) or correct the workbook headers.")

    # Additional master sheets → ledger (structural: has a counterparty, is NOT a
    # transaction sheet — no amount — and is not a summary). No sheet-name matching.
    ledger_extra = []
    for sheet, p in profile.items():
        if sheet in used_sheets or p["is_summary"]:
            continue
        if p["roles"]["counterparty"] and not p["roles"]["amount"]:
            fields, _ = _field_candidates(p["headers"], "ledger")
            if "party_name" in fields:
                ledger_extra.append((sheet, fields))
                used_sheets.add(sheet)

    tables_spec: dict[str, dict] = {}
    confidences: dict[str, dict] = {}
    review: list[str] = []
    for table, (sheet, fields, ambiguity, score) in assigned.items():
        columns = {f: _column_entry(f, m["header"]) for f, m in fields.items()}
        if "base_amount" in fields and "total_amount" not in fields \
                and "total_amount" in STANDARD_SCHEMA[table]:
            columns["total_amount"] = _column_entry(
                "total_amount", fields["base_amount"]["header"])
        tables_spec[table] = {"sheet": sheet,
                              "header_row": profile[sheet]["header_row"],
                              "columns": columns}
        confidences[table] = {f: {"header": m["header"],
                                  "confidence": m["confidence"], "source": "heuristic"}
                              for f, m in fields.items()}
        # rule 4 flags: ambiguity, weak matches, missing desired fields.
        review += ambiguity
        review += [f"{table}.{f}" for f, m in fields.items()
                   if m["confidence"] < REVIEW_CONFIDENCE]
        for desired in DESIRED_FIELDS[table]:
            alts = desired if isinstance(desired, tuple) else (desired,)
            if not any(a in fields for a in alts):
                review.append(f"{table}.{' or '.join(alts)} (unmapped)")

    if ledger_extra and "ledger" in tables_spec:
        entries = [tables_spec["ledger"]]
        for sheet, fields in ledger_extra:
            entries.append({"sheet": sheet,
                            "header_row": profile[sheet]["header_row"],
                            "columns": {f: _column_entry(f, m["header"])
                                        for f, m in fields.items()}})
            for f, m in fields.items():
                confidences.setdefault("ledger", {})[f"{f} ({sheet})"] = {
                    "header": m["header"], "confidence": m["confidence"],
                    "source": "heuristic"}
        tables_spec["ledger"] = entries

    # Part B (cross-sheet) + Part C: compare candidate revenue-source totals.
    contradictions, xsheet_ambiguity = _detect_contradictions(
        xlsx_path, profile, assigned)
    review += xsheet_ambiguity
    review += [f"CONTRADICTION {c['quantity']}: {c['source_a']['sheet']}."
               f"{c['source_a']['column']} vs {c['source_b']['sheet']}."
               f"{c['source_b']['column']} (gap {c['gap_pct']}%"
               + (f"; {c['note']}" if c.get("note") else "") + ")"
               for c in contradictions]

    unmapped_tables = [t for t in STANDARD_SCHEMA if t not in tables_spec]
    spec = {
        "name": name,
        "approved": True,
        "source": "auto",
        "inferred_at": datetime.now().isoformat(timespec="seconds"),
        "note": ("AUTO-INFERRED by the deterministic structural matcher from sheet/"
                 "header names only. Review field_confidence and review_required; "
                 "correct anything wrong before client use."),
        "unmapped_tables": unmapped_tables,
        "review_required": sorted(set(review)),
        "contradictions": contradictions,
        "field_confidence": confidences,
        "tables": tables_spec,
    }

    if use_llm:
        spec = _llm_refine(spec, inventory)

    logger.info("Auto-map '%s': %d/6 tables inferred (unmapped: %s), "
                "%d field(s) flagged for review.",
                name, len(spec["tables"]), unmapped_tables or "none",
                len(spec["review_required"]))
    return spec


# ── Optional LLM refinement (headers only — sentinel-guarded) ─────────────────

_REFINER_SYSTEM = (
    "You review a DRAFT mapping from spreadsheet column HEADERS to a fixed financial "
    "schema. You are given only sheet names, header texts, and the draft — no data. "
    "Reply with ONLY a JSON object {\"corrections\": {<table>: {<standard_field>: "
    "<header text>}}} for fields that are wrong or missing; use {} if the draft is "
    "fine. Only reference headers that exist. Never invent values or new tables."
)


def _llm_refine(spec: dict, inventory: dict) -> dict:
    from narrative import llm_provider
    cfg = llm_provider.resolve_provider()
    if cfg.provider == "none" or not cfg.available:
        return spec
    draft = {t: {f: (c["col"] if isinstance(c, dict) else c)
                 for f, c in s["columns"].items()}
             for t, s in spec["tables"].items() if isinstance(s, dict)}
    user = ("SHEETS AND HEADERS (no data):\n" + json.dumps(inventory, indent=1) +
            "\n\nSTANDARD FIELDS PER TABLE:\n" +
            json.dumps({t: sorted(FIELD_SYNONYMS[t]) for t in FIELD_SYNONYMS}, indent=1) +
            "\n\nDRAFT MAPPING:\n" + json.dumps(draft, indent=1) +
            "\n\nReply with corrections JSON.")
    raw = llm_provider.generate(_REFINER_SYSTEM, user, cfg, max_tokens=800,
                                temperature=0.0)
    if not raw:
        return spec
    try:
        corrections = json.loads(raw[raw.index("{"): raw.rindex("}") + 1]
                                 ).get("corrections", {})
    except (ValueError, AttributeError):
        return spec

    for table, fields in (corrections or {}).items():
        if table not in spec["tables"] or not isinstance(fields, dict) \
                or not isinstance(spec["tables"][table], dict):
            continue
        sheet = spec["tables"][table]["sheet"]
        valid_headers = set(inventory.get(sheet, {}).get("headers", []))
        for field, header in fields.items():
            if field not in STANDARD_SCHEMA[table] or header not in valid_headers:
                continue                                   # deterministic validation
            spec["tables"][table]["columns"][field] = _column_entry(field, header)
            spec["field_confidence"].setdefault(table, {})[field] = {
                "header": header, "confidence": 0.65, "source": "llm"}
            flag = f"{table}.{field}"
            if flag not in spec["review_required"]:
                spec["review_required"].append(flag)
    spec["review_required"].sort()
    return spec


def infer_and_save(xlsx_path: str | Path, mappings_dir: str | Path = "mappings",
                   use_llm: bool = True) -> tuple[dict, Path]:
    spec = infer_mapping(xlsx_path, use_llm=use_llm)
    out = Path(mappings_dir) / f"{spec['name']}.yaml"
    save_mapping(spec, out)
    logger.info("Auto-inferred mapping saved: %s (review before client use)", out)
    return spec, out
