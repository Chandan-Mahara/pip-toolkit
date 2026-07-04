"""
Tests for per-run artefact folders + the SQLite run index (orchestrator/run_store.py).

Proves multi-run safety: two runs produce two separate, self-contained folders (no
overwrite) and the index gains a row per successful run.
"""

import sqlite3
from datetime import datetime
from pathlib import Path

import pytest

from orchestrator import DiagnosticOrchestrator, CaseContext, Status
from orchestrator import run_store

ROOT = Path(__file__).resolve().parent.parent
FAB_RATIOS = ROOT / "engine_output" / "ratios.json"

EXPECTED_ARTEFACTS = {"report.pdf", "ratios.json", "audit.json"}
STANDARD_TABLE_FILES = {f"{t}.csv" for t in run_store.STANDARD_TABLES}


@pytest.fixture(scope="module", autouse=True)
def _fresh_fab_ratios():
    """Guarantee the fabricated ratios.json exists (order-independent)."""
    from engine.ratio_engine import run_engine
    from narrative.report_generator import load_ratios
    ok = False
    if FAB_RATIOS.exists():
        try:
            d = load_ratios(FAB_RATIOS)
            ok = len([l for l in d.get("leak_detection", [])
                      if l.get("detected") and l.get("annual_impact_inr")]) == 7
        except Exception:
            ok = False
    if not ok:
        run_engine(ROOT / "extractor_output", ROOT / "datasets" / "clean", FAB_RATIOS)
    yield


def _run(case, runs_root, report=None):
    ctx = CaseContext(case_id=case, ratios_path=FAB_RATIOS, runs_root=runs_root,
                      report_path=report, use_llm=False)
    return DiagnosticOrchestrator().run(ctx)


# ── Allocation ────────────────────────────────────────────────────────────────

class TestAllocation:
    def test_same_minute_runs_get_distinct_folders(self, tmp_path):
        when = datetime(2026, 7, 1, 9, 30)
        a = run_store.allocate_run_dir(tmp_path, "ACME", when=when)
        b = run_store.allocate_run_dir(tmp_path, "ACME", when=when)
        assert a != b and a.exists() and b.exists()

    def test_case_id_is_sanitised(self, tmp_path):
        d = run_store.allocate_run_dir(tmp_path, "ACME/../weird id", when=datetime.now())
        assert ".." not in d.name and "/" not in d.name


# ── Two runs → two folders, index has two rows ───────────────────────────────

class TestTwoRunsNoOverwrite:
    def test_two_runs_two_folders_and_two_index_rows(self, tmp_path):
        runs_root = tmp_path / "runs"
        r1 = _run("ACME01", runs_root)
        r2 = _run("ACME01", runs_root)

        assert r1.status == Status.OK and r2.status == Status.OK
        assert r1.run_dir and r2.run_dir
        assert r1.run_dir != r2.run_dir                       # no overwrite
        assert Path(r1.run_dir).exists() and Path(r2.run_dir).exists()

        # Each folder is self-contained.
        for rd in (r1.run_dir, r2.run_dir):
            present = {p.name for p in Path(rd).iterdir()}
            assert EXPECTED_ARTEFACTS <= present, f"missing artefacts in {rd}: {present}"
            tables = {p.name for p in (Path(rd) / "tables").iterdir()} \
                if (Path(rd) / "tables").exists() else set()
            # report-only path has no fresh tables; that's fine — report/ratios exist.
            assert (Path(rd) / "report.pdf").read_bytes()[:4] == b"%PDF"

        # Index has exactly two rows, both pointing at the two folders.
        rows = run_store.list_runs(runs_root / "index.db")
        assert len(rows) == 2
        assert {r["run_dir"] for r in rows} == {str(r1.run_dir), str(r2.run_dir)}
        assert all(r["num_findings"] == 7 for r in rows)      # fabricated dataset
        assert all(r["case_id"] == "ACME01" for r in rows)

    def test_folder_ratios_and_report_are_real_copies(self, tmp_path):
        runs_root = tmp_path / "runs"
        r = _run("BETA", runs_root)
        rd = Path(r.run_dir)
        # ratios.json in the folder parses and matches the fabricated figures.
        rec = run_store.record_from_ratios(rd / "ratios.json")
        assert rec["num_findings"] == 7
        assert rec["annual_revenue"] > 0 and rec["leakage_pct"] > 0


# ── Full workbook path bundles tables/ + mapping.yaml + scope_report ─────────

class TestWorkbookRunBundle:
    def test_excel_run_bundles_tables_and_mapping(self, tmp_path):
        from openpyxl import Workbook
        wb = Workbook()
        ws = wb.active
        ws.title = "Sales"
        ws.append(["Invoice No", "Invoice Date", "Customer", "Net Amount"])
        for i in range(6):
            ws.append([f"INV{i}", "2024-04-0%d" % (i + 1), f"Cust {i}", 1000 + i])
        book = tmp_path / "book.xlsx"
        wb.save(book)

        runs_root = tmp_path / "runs"
        ctx = CaseContext(case_id="XLS01", workbook_path=book, auto_map=True,
                          runs_root=runs_root, use_llm=False)
        r = DiagnosticOrchestrator().run(ctx)
        assert r.status == Status.OK
        rd = Path(r.run_dir)
        assert (rd / "tables" / "sales_register.csv").exists()
        assert (rd / "mapping.yaml").exists()                 # inferred mapping copied
        assert (rd / "scope_report.json").exists()            # engine scope warnings
        assert (rd / "report.pdf").exists()


# ── Report copied to --report AND into the run folder ────────────────────────

class TestExplicitReportAlsoCopied:
    def test_report_written_to_given_path_and_run_folder(self, tmp_path):
        runs_root = tmp_path / "runs"
        given = tmp_path / "given" / "diag.pdf"
        r = _run("GAMMA", runs_root, report=given)
        assert given.exists()                                 # honoured --report
        assert (Path(r.run_dir) / "report.pdf").exists()      # also in the folder


# ── Index query / filter ─────────────────────────────────────────────────────

class TestIndexQuery:
    def test_filter_by_leakage_pct(self, tmp_path):
        runs_root = tmp_path / "runs"
        _run("HI", runs_root)
        db = runs_root / "index.db"
        assert len(run_store.list_runs(db, where="leakage_pct>1")) == 1
        assert len(run_store.list_runs(db, where="leakage_pct>99")) == 0

    def test_filter_by_case_id(self, tmp_path):
        runs_root = tmp_path / "runs"
        _run("AAA", runs_root)
        _run("BBB", runs_root)
        db = runs_root / "index.db"
        assert len(run_store.list_runs(db, where="case_id=AAA")) == 1

    def test_unknown_column_rejected(self, tmp_path):
        runs_root = tmp_path / "runs"
        _run("Z", runs_root)
        with pytest.raises(ValueError, match="Unknown filter column"):
            run_store.list_runs(runs_root / "index.db", where="drop_table>0")

    def test_missing_db_returns_empty(self, tmp_path):
        assert run_store.list_runs(tmp_path / "nope" / "index.db") == []


# ── A stopped run bundles what it has but is NOT indexed ─────────────────────

class TestStoppedRunNotIndexed:
    def test_data_insufficient_run_is_not_indexed(self, tmp_path):
        runs_root = tmp_path / "runs"
        ctx = CaseContext(case_id="NODATA", ratios_path=tmp_path / "absent.json",
                          runs_root=runs_root, use_llm=False)
        r = DiagnosticOrchestrator().run(ctx)
        assert r.status == Status.DATA_INSUFFICIENT
        assert run_store.list_runs(runs_root / "index.db") == []   # no index row
