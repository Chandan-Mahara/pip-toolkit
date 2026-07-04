"""
extractor/general_ingest.py — GENERAL Excel ingestion (Layer 1, any workbook).

Maps ANY company's .xlsx to the toolkit's 6 standard tables (ledger, inventory,
ar_aging, ap_aging, sales_register, purchase_register) using a per-format MAPPING
SPEC, so the existing engine → report pipeline runs unchanged. This generalises the
hardcoded ClickRight adapter (extractor/excel_ingest.py).

Two phases:

PHASE 1 — deterministic, config-driven (no AI):
    A mapping spec (YAML or JSON, saved under mappings/<name>.yaml) declares which
    sheet/column of THIS workbook feeds each standard field. The transform is applied
    100% deterministically. Missing tables/fields produce partial output + scope
    warnings (common.scope pattern) — never fabricated values, never a crash.

PHASE 2 — AI-assisted mapping proposal (human approves):
    propose_mapping() shows the LLM ONLY sheet names and column HEADERS — never a
    cell value — and asks it to draft a Phase-1 spec. The draft is written with
    approved: false. A HUMAN must review/edit and set approved: true before
    ingest_general() will transform any data (MappingNotApprovedError otherwise).
    With no LLM key the step is skipped deterministically (llm_provider pattern).

HARD RULES
    * Numbers are 100% deterministic — the LLM only matches header names to fields.
    * No ingestion on an unapproved mapping (human gate).
    * Reuses: 6-table schema, common.scope warnings, common.safe_io verified writes.

Mapping spec format (YAML shown; JSON identical):

    name: clickright
    approved: true              # HUMAN gate — must be exactly true
    header_row: 1               # 0-indexed row containing headers (default 0)
    tables:
      sales_register:
        sheet: Sales_Orders
        columns:                # standard_field: header name OR raw column index
          voucher_number: "SO ID"
          party_name: "Distributor Name"
          base_amount: {col: "Invoice Value", op: number}
          date: {col: "Month", op: month_mid}
          status: {col: 11, op: map_values, mapping: {Full: Paid, Partial: Open}}
        constants:              # standard_field: fixed value
          sku_id: "FG-MSE-001"
      ledger:                   # a LIST concatenates several sheet extracts
        - sheet: Vendors_Master
          columns: {party_name: "Vendor Name"}
          constants: {party_type: Vendor}
        - sheet: Distributors_Master
          columns: {party_name: "Distributor Name"}
          constants: {party_type: Customer}

Column refs: header NAME (matched case-insensitively against header_row) or a raw
0-based column INDEX — indexes are essential for workbooks with misaligned headers
(e.g. ClickRight's AR_Receipts).

Ops (the full deterministic vocabulary — nothing else is executed):
    str (default) | number | date | month_mid ('Apr-23' → 15th of month) |
    map_values (explicit mapping dict, unmapped values pass through)

Auto-derives (only when the target field is absent and its source is present):
    fiscal_year  ← date        (Indian FY: Apr–Mar)
    aging_bucket ← days_outstanding  (0-30 / 31-60 / 61-90 / 90+)

Usage:
    python -m extractor.general_ingest --xlsx book.xlsx \
        --mapping mappings/clickright.yaml --output-dir general_output
    python -m extractor.general_ingest --xlsx book.xlsx --propose \
        --out mappings/draft_newclient.yaml
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from datetime import datetime
from pathlib import Path

import pandas as pd

from common.safe_io import write_csv_verified, write_text_verified
from common.scope import ScopeReport, Code

logger = logging.getLogger("pip.general_ingest")

MAPPINGS_DIR = Path(__file__).resolve().parent.parent / "mappings"


class MappingNotApprovedError(PermissionError):
    """Raised when ingestion is attempted with a mapping a human has not approved."""


# ── The 6-table standard schema (field → default for unmapped fields) ─────────
# Mirrors the columns the ratio engine already reads (see clickright_output/*.csv).
STANDARD_SCHEMA: dict[str, dict[str, object]] = {
    "sales_register": {
        "voucher_number": "", "date": "", "guid": "", "party_name": "",
        "gstin": "", "sku_id": "", "qty": 0, "unit_price": 0.0,
        "base_amount": 0.0, "cgst": 0.0, "sgst": 0.0, "igst": 0.0,
        "total_amount": 0.0, "fiscal_year": "", "dq_flag": "",
    },
    "purchase_register": {
        "voucher_number": "", "date": "", "guid": "", "party_name_raw": "",
        "party_name": "", "sku_id": "", "qty": 0, "unit_price": 0.0,
        "base_amount": 0.0, "cgst": 0.0, "sgst": 0.0, "igst": 0.0,
        "total_amount": 0.0, "itc_blocked": False, "fiscal_year": "", "dq_flag": "",
    },
    "ar_aging": {
        "voucher_number": "", "date": "", "party_name": "", "gstin": "",
        "invoice_amount": 0.0, "received_amount": 0.0, "open_balance": 0.0,
        "days_outstanding": 0, "aging_bucket": "", "status": "",
        "fiscal_year": "", "dq_flag": "",
    },
    "ap_aging": {
        "voucher_number": "", "date": "", "party_name": "",
        "invoice_amount": 0.0, "paid_amount": 0.0, "open_balance": 0.0,
        "days_outstanding": 0, "aging_bucket": "", "status": "",
        "fiscal_year": "", "dq_flag": "",
    },
    "inventory": {
        "sku_id": "", "name": "", "category": "", "unit": "Pcs",
        "standard_cost": 0.0, "dq_flag": "",
    },
    "ledger": {
        "party_name": "", "party_type": "", "gstin": "", "state": "",
        "country": "India", "dq_flag": "",
    },
}

# Fields that materially matter per table — defaulting these earns a scope warning.
_KEY_FIELDS = {
    "sales_register": {"date", "party_name", "base_amount", "total_amount", "qty"},
    "purchase_register": {"date", "party_name", "base_amount", "total_amount", "qty"},
    "ar_aging": {"date", "party_name", "invoice_amount", "days_outstanding"},
    "ap_aging": {"date", "party_name", "invoice_amount", "days_outstanding"},
    "inventory": {"sku_id", "name", "standard_cost"},
    "ledger": {"party_name", "party_type"},
}


# ── Mapping spec I/O ──────────────────────────────────────────────────────────

def load_mapping(path: str | Path) -> dict:
    """Load a YAML or JSON mapping spec and structurally validate it."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Mapping spec not found: {path}")
    text = path.read_text(encoding="utf-8")
    if path.suffix.lower() in (".yaml", ".yml"):
        import yaml
        spec = yaml.safe_load(text)
    else:
        spec = json.loads(text)
    if not isinstance(spec, dict) or "tables" not in spec:
        raise ValueError(f"{path} is not a valid mapping spec (missing 'tables').")
    unknown = [t for t in spec["tables"] if t not in STANDARD_SCHEMA]
    if unknown:
        raise ValueError(f"{path} maps unknown table(s) {unknown}; "
                         f"valid: {list(STANDARD_SCHEMA)}")
    return spec


def save_mapping(spec: dict, path: str | Path) -> Path:
    """Persist a mapping spec (YAML) via a verified write."""
    import yaml
    path = Path(path)
    text = yaml.safe_dump(spec, sort_keys=False, allow_unicode=True)
    return write_text_verified(text, path)


# ── Deterministic transform primitives ────────────────────────────────────────

_MONTH_FORMATS = ("%b-%y", "%b-%Y", "%B-%y", "%B-%Y", "%Y-%m", "%m-%Y")


def _op_month_mid(v):
    """'Apr-23' / 'Apr-2023' / datetime → ISO date at mid-month (day 15)."""
    if pd.isna(v):
        return ""
    if isinstance(v, datetime):
        return v.replace(day=15).strftime("%Y-%m-%d")
    s = str(v).strip()
    for fmt in _MONTH_FORMATS:
        try:
            return datetime.strptime(s, fmt).replace(day=15).strftime("%Y-%m-%d")
        except ValueError:
            continue
    dt = pd.to_datetime(s, errors="coerce")
    return "" if pd.isna(dt) else dt.replace(day=15).strftime("%Y-%m-%d")


def _op_date(v):
    if pd.isna(v):
        return ""
    dt = pd.to_datetime(v, errors="coerce")
    if pd.isna(dt):
        # A "date" column may still hold month labels ('Apr-24') — fall back to
        # month parsing rather than silently dropping the row's date.
        return _op_month_mid(v)
    return dt.strftime("%Y-%m-%d")


_NUM_JUNK = re.compile(r"[₹,\s]")


def _op_number(v):
    if pd.isna(v):
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    s = _NUM_JUNK.sub("", str(v))
    try:
        return float(s)
    except ValueError:
        return 0.0


def _op_str(v):
    return "" if pd.isna(v) else str(v).strip()


_OPS = {"str": _op_str, "number": _op_number, "date": _op_date,
        "month_mid": _op_month_mid}


def _fiscal_year(date_str: str) -> str:
    if not date_str:
        return ""
    dt = pd.to_datetime(date_str, errors="coerce")
    if pd.isna(dt):
        return ""
    y = dt.year if dt.month >= 4 else dt.year - 1
    return f"FY{y}-{str(y + 1)[2:]}"


def _aging_bucket(days) -> str:
    try:
        d = float(days)
    except (TypeError, ValueError):
        return ""
    if d <= 30:
        return "0-30"
    if d <= 60:
        return "31-60"
    if d <= 90:
        return "61-90"
    return "90+"


# ── Sheet reading / column resolution ─────────────────────────────────────────

def _read_raw(xlsx_path: str | Path, sheet: str) -> pd.DataFrame:
    """Read a sheet with NO header interpretation; columns are raw 0-based ints."""
    return pd.read_excel(xlsx_path, sheet_name=sheet, header=None)


def _header_positions(raw: pd.DataFrame, header_row: int) -> dict[str, int]:
    """Map lower-cased, stripped header text → raw column index."""
    out: dict[str, int] = {}
    if header_row >= len(raw):
        return out
    for idx, val in enumerate(raw.iloc[header_row].tolist()):
        if pd.isna(val):
            continue
        key = str(val).strip().lower()
        if key and key not in out:          # first occurrence wins
            out[key] = idx
    return out


def _resolve_ref(ref, headers: dict[str, int]) -> int | None:
    """Column ref → raw index. Accepts an int index or a header name."""
    if isinstance(ref, bool):
        return None
    if isinstance(ref, int):
        return ref
    key = str(ref).strip().lower()
    return headers.get(key)


def _extract_one(xlsx_path, table: str, spec: dict, scope: ScopeReport,
                 default_header_row: int) -> pd.DataFrame | None:
    """Apply one sheet-spec → partial standard table (columns only, no defaults)."""
    sheet = spec.get("sheet")
    if not sheet:
        scope.degraded(Code.XLS_SHEET_MISSING,
                       f"{table}: mapping entry has no 'sheet' — table skipped.",
                       affected=[table])
        return None
    try:
        raw = _read_raw(xlsx_path, sheet)
    except ValueError:                       # sheet not in workbook
        scope.degraded(Code.XLS_SHEET_MISSING,
                       f"{table}: sheet '{sheet}' not found in workbook — "
                       "table produced as empty stub.", affected=[table])
        return None

    header_row = int(spec.get("header_row", default_header_row))
    headers = _header_positions(raw, header_row)
    data = raw.iloc[header_row + 1:].reset_index(drop=True)
    data = data.dropna(how="all")
    if data.empty:
        scope.degraded(Code.XLS_NO_STRUCTURE,
                       f"{table}: sheet '{sheet}' has headers but no data rows.",
                       affected=[table])
        return None

    out = pd.DataFrame(index=data.index)
    for field, ref in (spec.get("columns") or {}).items():
        if field not in STANDARD_SCHEMA[table]:
            scope.info(Code.XLS_NO_STRUCTURE,
                       f"{table}: mapping names unknown field '{field}' — ignored.")
            continue
        op_name, mapping = "str", None
        col_ref = ref
        if isinstance(ref, dict):
            col_ref = ref.get("col")
            op_name = ref.get("op", "str")
            mapping = ref.get("mapping")
        pos = _resolve_ref(col_ref, headers)
        if pos is None or pos >= raw.shape[1]:
            scope.degraded(Code.XLS_NO_STRUCTURE,
                           f"{table}.{field}: column {col_ref!r} not found in "
                           f"sheet '{sheet}' — field defaulted.",
                           affected=[f"{table}.{field}"])
            continue
        series = data[pos]
        if op_name == "map_values":
            m = {str(k).strip().lower(): v for k, v in (mapping or {}).items()}
            out[field] = series.map(
                lambda v: m.get(str(v).strip().lower(), _op_str(v)))
        elif op_name in _OPS:
            out[field] = series.map(_OPS[op_name])
        else:
            raise ValueError(f"{table}.{field}: unknown op {op_name!r}; "
                             f"allowed: {sorted(_OPS) + ['map_values']}")

    for field, value in (spec.get("constants") or {}).items():
        if field in STANDARD_SCHEMA[table]:
            out[field] = value

    return out if len(out.columns) else None


def _build_table(xlsx_path, table: str, table_spec, scope: ScopeReport,
                 default_header_row: int) -> pd.DataFrame:
    """Build one full standard table (spec may be a dict or list of dicts)."""
    specs = table_spec if isinstance(table_spec, list) else [table_spec]
    parts = [p for s in specs
             if (p := _extract_one(xlsx_path, table, s, scope,
                                   default_header_row)) is not None]
    schema = STANDARD_SCHEMA[table]
    if not parts:
        return pd.DataFrame(columns=list(schema))
    df = pd.concat(parts, ignore_index=True)

    # Summary-row filter: report-style sheets end with TOTAL rows (no voucher, no
    # party, no date — just the summed amount). Ingesting one double-counts revenue.
    # Deterministic and generic: drop rows whose identity fields are all blank, or
    # whose text says total/subtotal.
    id_cols = [c for c in ("voucher_number", "party_name", "date")
               if c in df.columns]
    if id_cols:
        def _blank(s: pd.Series) -> pd.Series:
            return s.astype(str).str.strip().str.lower().isin(["", "nan", "none", "nat"])
        all_ids_blank = pd.concat([_blank(df[c]) for c in id_cols], axis=1).all(axis=1)
        total_text = pd.Series(False, index=df.index)
        for c in ("voucher_number", "party_name"):
            if c in df.columns:
                total_text |= df[c].astype(str).str.strip().str.lower().str.fullmatch(
                    r"(grand\s+|sub\s*)?totals?", na=False)
        drop = all_ids_blank | total_text
        if drop.any():
            scope.info(Code.XLS_NO_STRUCTURE,
                       f"{table}: {int(drop.sum())} summary/total row(s) dropped "
                       "(no voucher/party/date — would double-count amounts).")
            df = df[~drop].reset_index(drop=True)

    # Auto-derives — only from mapped sources, never invented.
    if "fiscal_year" in schema and "fiscal_year" not in df.columns and "date" in df.columns:
        df["fiscal_year"] = df["date"].map(_fiscal_year)
    if "aging_bucket" in schema and "aging_bucket" not in df.columns \
            and "days_outstanding" in df.columns:
        df["aging_bucket"] = df["days_outstanding"].map(_aging_bucket)

    # Fill unmapped fields with schema defaults; warn once per table on key gaps.
    defaulted = [f for f in schema if f not in df.columns]
    key_gaps = sorted(set(defaulted) & _KEY_FIELDS[table])
    if key_gaps:
        scope.degraded(Code.XLS_NO_STRUCTURE,
                       f"{table}: no source mapped for key field(s) {key_gaps} — "
                       "defaults used; dependent ratios will be limited.",
                       affected=[f"{table}.{f}" for f in key_gaps])
    elif defaulted:
        scope.info(Code.XLS_NO_STRUCTURE,
                   f"{table}: non-key field(s) {sorted(defaulted)} defaulted.")
    for f in defaulted:
        df[f] = schema[f]
    return df[list(schema)]


# ── PHASE 1 — deterministic ingestion ─────────────────────────────────────────

def ingest_general(xlsx_path: str | Path, mapping: dict | str | Path,
                   output_dir: str | Path) -> dict[str, pd.DataFrame]:
    """Apply an APPROVED mapping spec to a workbook → 6 standard CSVs + scope report.

    Raises MappingNotApprovedError unless mapping['approved'] is exactly True —
    this is the human gate (an LLM-proposed spec is always approved: false).
    """
    logging.basicConfig(level=logging.INFO, format="  %(message)s")
    if not isinstance(mapping, dict):
        mapping = load_mapping(mapping)
    if mapping.get("approved") is not True:
        raise MappingNotApprovedError(
            f"Mapping '{mapping.get('name', '?')}' is not human-approved "
            "(approved: true required). Review the spec, set approved: true, "
            "and re-run. No data was read or transformed.")

    xlsx_path = Path(xlsx_path)
    if not xlsx_path.exists():
        raise FileNotFoundError(f"Workbook not found: {xlsx_path}")
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    scope = ScopeReport("general_ingest", logger)
    default_header_row = int(mapping.get("header_row", 0))
    tables_spec = mapping["tables"]

    logger.info("General Excel ingestion — mapping '%s' (approved)",
                mapping.get("name", "?"))

    tables: dict[str, pd.DataFrame] = {}
    for table in STANDARD_SCHEMA:
        if table in tables_spec:
            df = _build_table(xlsx_path, table, tables_spec[table], scope,
                              default_header_row)
        else:
            scope.degraded(Code.XLS_SHEET_MISSING,
                           f"{table}: not covered by mapping '{mapping.get('name')}' "
                           "— written as empty stub.", affected=[table])
            df = pd.DataFrame(columns=list(STANDARD_SCHEMA[table]))
        write_csv_verified(df, output_dir / f"{table}.csv")
        tables[table] = df
        logger.info("  %s — %d rows", table, len(df))

    # Cross-sheet contradiction warnings carried by an auto-inferred mapping: two
    # candidate sources for a figure whose totals don't reconcile. Surface, never hide.
    for c in (mapping.get("contradictions") or []):
        a, b = c.get("source_a", {}), c.get("source_b", {})
        tail = c.get("note") or ("the sheets do not reconcile — verify which source "
                                 "is authoritative")
        scope.degraded(
            Code.CONTRADICTION,
            f"{c.get('quantity', 'figure')} disagrees across sources: "
            f"'{a.get('sheet')}'.{a.get('column')} total {a.get('total'):,} vs "
            f"'{b.get('sheet')}'.{b.get('column')} total {b.get('total'):,} "
            f"(gap {c.get('gap_pct')}%) — {tail}.",
            affected=[a.get("sheet"), b.get("sheet")])

    # Distinct filename: the engine writes its own scope_report.json next to
    # ratios.json, which may be the same directory — don't let it clobber ours.
    scope.write(output_dir, filename="ingest_scope_report.json")
    logger.info("Ingestion complete: 6 tables + ingest_scope_report.json → %s",
                output_dir)
    return tables


# ── PHASE 2 — AI-assisted mapping proposal (headers only, human approves) ─────

def summarize_headers(xlsx_path: str | Path,
                      max_header_scan_rows: int = 5) -> dict[str, dict]:
    """Sheet names + detected header row + header TEXTS only. NEVER cell values.

    This is the ONLY workbook content propose_mapping() may show the LLM.
    """
    out: dict[str, dict] = {}
    xl = pd.ExcelFile(xlsx_path)
    for sheet in xl.sheet_names:
        raw = pd.read_excel(xlsx_path, sheet_name=sheet, header=None,
                            nrows=max_header_scan_rows)
        header_row, headers = 0, []
        for r in range(min(max_header_scan_rows, len(raw))):
            row = raw.iloc[r].tolist()
            texts = [str(v).strip() for v in row
                     if not pd.isna(v) and isinstance(v, str) and str(v).strip()]
            if len(texts) >= 2:
                header_row, headers = r, texts
                break
        out[sheet] = {"header_row": header_row, "headers": headers}
    return out


_PROPOSER_SYSTEM = (
    "You map spreadsheet column HEADERS to a fixed financial schema. You are given "
    "only sheet names and header texts — no data. Reply with ONLY a JSON object "
    "(no prose, no markdown) of the form {\"tables\": {<table>: {\"sheet\": <sheet>, "
    "\"columns\": {<standard_field>: <header text>}}}}. Use only the standard tables "
    "and fields provided. Map a field only when a header clearly corresponds; omit "
    "anything uncertain. Never invent sheets, headers, fields, or values."
)


def propose_mapping(xlsx_path: str | Path, name: str = "proposed",
                    out_path: str | Path | None = None) -> dict | None:
    """Ask the LLM to DRAFT a mapping spec from headers only. Human must approve.

    Returns the draft spec (approved: false) or None when no LLM is available /
    the reply is unusable — the deterministic Phase-1 path is unaffected either way.
    """
    from narrative import llm_provider

    cfg = llm_provider.resolve_provider()
    if cfg.provider == "none" or not cfg.available:
        logger.info("propose_mapping: no LLM available — skipping (write a "
                    "mapping spec by hand instead).")
        return None

    inventory = summarize_headers(xlsx_path)
    schema_desc = {t: sorted(f for f in fields) for t, fields in STANDARD_SCHEMA.items()}
    user = (
        "STANDARD TABLES AND FIELDS:\n" + json.dumps(schema_desc, indent=1) +
        "\n\nWORKBOOK SHEETS AND COLUMN HEADERS (headers only — no data):\n" +
        json.dumps(inventory, indent=1) +
        "\n\nPropose the mapping JSON."
    )
    raw = llm_provider.generate(_PROPOSER_SYSTEM, user, cfg, max_tokens=1500,
                                temperature=0.0)
    if not raw:
        return None
    try:
        start, end = raw.index("{"), raw.rindex("}") + 1
        proposed = json.loads(raw[start:end])
        tables = {t: s for t, s in proposed.get("tables", {}).items()
                  if t in STANDARD_SCHEMA}
    except (ValueError, AttributeError, TypeError):
        logger.warning("propose_mapping: LLM reply was not parseable JSON — "
                       "discarded (no mapping produced).")
        return None
    if not tables:
        return None

    # Attach detected header rows; force the human gate shut.
    for t, s in tables.items():
        specs = s if isinstance(s, list) else [s]
        for one in specs:
            sheet = one.get("sheet")
            if sheet in inventory:
                one["header_row"] = inventory[sheet]["header_row"]
    spec = {
        "name": name,
        "approved": False,   # HARD RULE: a human must flip this after review
        "proposed_by": f"{cfg.provider}:{cfg.model}",
        "proposed_at": datetime.now().isoformat(timespec="seconds"),
        "note": "LLM-DRAFTED from sheet/header names only (no cell values read). "
                "Review every line, correct it, then set approved: true.",
        "tables": tables,
    }
    if out_path:
        save_mapping(spec, out_path)
        logger.info("Draft mapping written to %s (approved: false — review it).",
                    out_path)
    return spec


# ── CLI ───────────────────────────────────────────────────────────────────────

def main():
    ap = argparse.ArgumentParser(
        description="General Excel → 6-table ingestion (mapping-spec driven)")
    ap.add_argument("--xlsx", required=True, type=Path)
    ap.add_argument("--mapping", type=Path, help="Approved mapping spec (.yaml/.json)")
    ap.add_argument("--output-dir", type=Path, default=Path("general_output"))
    ap.add_argument("--propose", action="store_true",
                    help="Draft a mapping via the LLM (headers only) instead of ingesting")
    ap.add_argument("--out", type=Path, default=None,
                    help="Where to write the drafted mapping (with --propose)")
    args = ap.parse_args()

    if args.propose:
        spec = propose_mapping(args.xlsx, out_path=args.out)
        if spec is None:
            raise SystemExit("No draft produced (no LLM key or unusable reply). "
                             "Write a mapping spec by hand — see module docstring.")
        return
    if not args.mapping:
        raise SystemExit("--mapping is required unless --propose is used.")
    ingest_general(args.xlsx, args.mapping, args.output_dir)


if __name__ == "__main__":
    main()
