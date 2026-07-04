"""
orchestrator/run_store.py — per-run artifact folders + a queryable run index.

Every orchestrator run gets a self-contained folder so runs never clobber each other:

    runs/<CASE>_<YYYY-MM-DD_HHMM>/
        report.pdf
        ratios.json
        mapping.yaml            (when a workbook mapping was used)
        scope_report.json       (engine scope warnings)
        ingest_scope_report.json (when the general Excel adapter ran)
        audit.json
        tables/
            ledger.csv  inventory.csv  ar_aging.csv  ap_aging.csv
            sales_register.csv  purchase_register.csv

The FILES are the source of truth. runs/index.db is a lightweight stdlib-sqlite3
index — one row per successful run — purely for querying across runs; it holds no
data that isn't reproducible from the files.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import sqlite3
from datetime import datetime
from pathlib import Path

from extractor.general_ingest import STANDARD_SCHEMA

logger = logging.getLogger("orchestrator.run_store")

DEFAULT_RUNS_ROOT = Path("runs")
INDEX_DB_NAME = "index.db"
STANDARD_TABLES = list(STANDARD_SCHEMA)

# Columns a --filter may reference (allow-list guards the WHERE clause).
INDEXED_COLUMNS = ("case_id", "timestamp", "workbook", "annual_revenue",
                   "total_leakage", "leakage_pct", "num_findings", "run_dir")


# ── Per-run folder ────────────────────────────────────────────────────────────

def allocate_run_dir(runs_root: str | Path, case_id: str,
                     when: datetime | None = None) -> Path:
    """Create and return a fresh runs/<CASE>_<ts>/ folder. Never reuses one — a
    same-minute collision gets a -2/-3 suffix, so back-to-back runs stay separate."""
    runs_root = Path(runs_root)
    ts = (when or datetime.now()).strftime("%Y-%m-%d_%H%M")
    # Drop '.' so no path-traversal sequence ('..') can survive in a folder name.
    safe_case = re.sub(r"[^A-Za-z0-9_-]+", "-", str(case_id)).strip("-") or "run"
    run_dir = runs_root / f"{safe_case}_{ts}"
    n = 2
    while run_dir.exists():
        run_dir = runs_root / f"{safe_case}_{ts}-{n}"
        n += 1
    run_dir.mkdir(parents=True, exist_ok=False)
    return run_dir


def _copy(src: Path, dst: Path) -> bool:
    src, dst = Path(src), Path(dst)
    if not src.exists():
        return False
    if src.resolve() == dst.resolve():
        return True
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return True


def finalize_run(run_dir: str | Path, ctx, state: dict) -> Path:
    """Collect a run's artefacts into the canonical run-folder layout. Tolerates any
    missing source (a stopped or report-only run simply has fewer files)."""
    run_dir = Path(run_dir)
    run_dir.mkdir(parents=True, exist_ok=True)

    ext = state.get("extractor_dir") or ctx.extractor_dir
    if ext and Path(ext).exists():
        tables_dir = run_dir / "tables"
        for name in STANDARD_TABLES:
            _copy(Path(ext) / f"{name}.csv", tables_dir / f"{name}.csv")
        _copy(Path(ext) / "ingest_scope_report.json",
              run_dir / "ingest_scope_report.json")

    ratios = state.get("ratios_path") or ctx.ratios_path
    if ratios and Path(ratios).exists():
        _copy(ratios, run_dir / "ratios.json")
        _copy(Path(ratios).parent / "scope_report.json",
              run_dir / "scope_report.json")     # engine writes this beside ratios

    report = state.get("report_path") or ctx.report_path
    if report:
        _copy(report, run_dir / "report.pdf")     # also keep the --report copy in place

    mapping = state.get("auto_mapping_path") or ctx.mapping_path
    if mapping:
        _copy(mapping, run_dir / "mapping.yaml")

    if ctx.audit_path:
        _copy(ctx.audit_path, run_dir / "audit.json")

    return run_dir


# ── Run record (derived from the files — the source of truth) ─────────────────

def record_from_ratios(ratios_path: str | Path) -> dict:
    """Pull the headline figures for the index straight out of the run's ratios.json."""
    with open(ratios_path, encoding="utf-8") as f:
        d = json.load(f)
    revenue = next((r["value"] for r in d.get("ratios", []) if r.get("id") == "T1_01"),
                   None)
    detected = [l for l in d.get("leak_detection", [])
                if l.get("detected") and l.get("annual_impact_inr") is not None]
    total = float(sum(l["annual_impact_inr"] for l in detected))
    pct = round(total / revenue * 100, 4) if revenue else None
    return {"annual_revenue": revenue, "total_leakage": total,
            "leakage_pct": pct, "num_findings": len(detected)}


# ── SQLite index ──────────────────────────────────────────────────────────────

def _connect(db_path: str | Path) -> sqlite3.Connection:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_path))
    conn.execute("""
        CREATE TABLE IF NOT EXISTS runs (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            case_id       TEXT,
            timestamp     TEXT,
            workbook      TEXT,
            annual_revenue REAL,
            total_leakage  REAL,
            leakage_pct    REAL,
            num_findings   INTEGER,
            run_dir        TEXT
        )
    """)
    return conn


def index_run(db_path: str | Path, *, case_id: str, workbook: str | None,
              run_dir: str | Path, ratios_path: str | Path,
              timestamp: str | None = None) -> None:
    """Insert one row for a successful run. Figures are read from ratios.json."""
    rec = record_from_ratios(ratios_path)
    conn = _connect(db_path)
    try:
        conn.execute(
            "INSERT INTO runs (case_id, timestamp, workbook, annual_revenue, "
            "total_leakage, leakage_pct, num_findings, run_dir) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (case_id, timestamp or datetime.now().isoformat(timespec="seconds"),
             str(workbook) if workbook else None, rec["annual_revenue"],
             rec["total_leakage"], rec["leakage_pct"], rec["num_findings"],
             str(run_dir)))
        conn.commit()
    finally:
        conn.close()


_FILTER_RE = re.compile(r"^\s*(\w+)\s*(>=|<=|!=|==|=|>|<)\s*(.+?)\s*$")


def _parse_filter(expr: str) -> tuple[str, list]:
    """Turn 'leakage_pct>5' into a safe parameterised WHERE clause. The column must
    be in the allow-list; the value is bound as a parameter (no SQL injection)."""
    m = _FILTER_RE.match(expr or "")
    if not m:
        raise ValueError(f"Cannot parse filter {expr!r} (expected e.g. 'leakage_pct>5')")
    col, op, raw = m.group(1), m.group(2), m.group(3)
    if col not in INDEXED_COLUMNS:
        raise ValueError(f"Unknown filter column {col!r}; allowed: {INDEXED_COLUMNS}")
    op = "=" if op == "==" else op
    try:
        val: object = float(raw)
    except ValueError:
        val = raw.strip("'\"")
    return f"{col} {op} ?", [val]


def list_runs(db_path: str | Path, where: str | None = None) -> list[dict]:
    """Return run rows (newest first), optionally filtered by a single expression."""
    if not Path(db_path).exists():
        return []
    conn = _connect(db_path)
    try:
        sql = "SELECT * FROM runs"
        params: list = []
        if where:
            clause, params = _parse_filter(where)
            sql += f" WHERE {clause}"
        sql += " ORDER BY id DESC"
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute(sql, params).fetchall()]
    finally:
        conn.close()
