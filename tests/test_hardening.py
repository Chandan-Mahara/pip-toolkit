"""
Edge-case hardening acceptance tests (Oct Wk 3-4).

Proves the contract in docs/edge_case_hardening.md: for each degraded input the
tools produce useful partial output with the expected scope warning and DO NOT
crash. Fixtures are derived in tmp from the standard training data, so these
tests need only datasets/messy/ + extractor_output/ to be present.

Usage:
    python -m pytest tests/test_hardening.py -v
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

import pandas as pd
import pytest

from extractor.data_extractor import run_extraction
from extractor.excel_ingest import ingest_excel
from engine.ratio_engine import run_engine
from common.scope import Code, DEGRADED

ROOT = Path(__file__).resolve().parent.parent
MESSY = ROOT / "datasets" / "messy"
EXTRACTED = ROOT / "extractor_output"
CLEAN = ROOT / "datasets" / "clean"


def _inject_legacy_marker(text: str) -> str:
    """Insert a Tally-9 version marker WITHOUT breaking the XML declaration."""
    marker = "<!-- Exported from Tally 9 Release 9 -->\n"
    if text.lstrip().startswith("<?xml"):
        i = text.find("?>")
        return text[:i + 2] + "\n" + marker + text[i + 2:]
    return marker + text


def _scope(output_dir: Path) -> dict:
    return json.loads((output_dir / "scope_report.json").read_text())


# ───────────────────────────────────────────────────────
# Scenario 1 — No SKU-level data
# ───────────────────────────────────────────────────────
class TestNoSku:
    @pytest.fixture(scope="class")
    def run(self, tmp_path_factory):
        indir = tmp_path_factory.mktemp("nosku_in")
        for f in MESSY.glob("*.xml"):
            if "stock_items" not in f.name:
                shutil.copy(f, indir / f.name)
        exdir = tmp_path_factory.mktemp("nosku_ex")
        tables = run_extraction(indir, exdir)
        engine_out = tmp_path_factory.mktemp("nosku_eng")
        result = run_engine(exdir, CLEAN, engine_out / "ratios.json")
        return tables, exdir, result, engine_out

    def test_extractor_does_not_crash_and_writes_all_tables(self, run):
        tables, exdir, *_ = run
        for name in ["ledger", "inventory", "sales_register",
                     "purchase_register", "ar_aging", "ap_aging"]:
            assert (exdir / f"{name}.csv").exists()

    def test_inventory_is_headers_only(self, run):
        tables, *_ = run
        assert len(tables["inventory"]) == 0
        # schema preserved so downstream code can address columns
        assert "standard_cost" in tables["inventory"].columns

    def test_non_inventory_tables_still_populated(self, run):
        tables, *_ = run
        assert len(tables["sales_register"]) > 0
        assert len(tables["ar_aging"]) > 0

    def test_extractor_emits_sku_none(self, run):
        _, exdir, *_ = run
        assert Code.SKU_NONE in [w["code"] for w in _scope(exdir)["warnings"]]

    def test_engine_flags_inventory_empty(self, run):
        *_, result, engine_out = run
        codes = [w["code"] for w in result["scope_report"]["warnings"]]
        assert Code.INVENTORY_EMPTY in codes
        assert (engine_out / "scope_report.json").exists()

    def test_annualised_ratios_marked_insufficient(self, run):
        *_, result, _ = run
        stock_ratios = [r for r in result["ratios"] if r["id"] in ("T2_08", "T2_09")]
        assert stock_ratios
        assert all(r.get("data_confidence") == "INSUFFICIENT_DATA"
                   for r in stock_ratios)

    def test_working_capital_ratios_still_valid(self, run):
        *_, result, _ = run
        # DSO (a non-inventory ratio) should still be present and numeric
        dso = [r for r in result["ratios"] if "DSO" in r["name"].upper()]
        assert dso and dso[0]["value"] is not None


# ───────────────────────────────────────────────────────
# Scenario 2 — Less than 12 months of history
# ───────────────────────────────────────────────────────
class TestShortHistory:
    @pytest.fixture(scope="class")
    def run(self, tmp_path_factory):
        exdir = tmp_path_factory.mktemp("short_ex")
        for name in ["sales_register", "purchase_register", "ar_aging", "ap_aging"]:
            df = pd.read_csv(EXTRACTED / f"{name}.csv", parse_dates=["date"])
            cutoff = df["date"].min() + pd.Timedelta(days=120)
            df[df["date"] < cutoff].to_csv(exdir / f"{name}.csv", index=False)
        for name in ["ledger", "inventory"]:
            shutil.copy(EXTRACTED / f"{name}.csv", exdir / f"{name}.csv")
        engine_out = tmp_path_factory.mktemp("short_eng")
        result = run_engine(exdir, CLEAN, engine_out / "ratios.json")
        return result, engine_out

    def test_engine_does_not_crash(self, run):
        result, _ = run
        assert result["summary"]["total_ratios"] > 0

    def test_reports_short_history(self, run):
        result, _ = run
        assert result["metadata"]["period_months"] < 12
        codes = [w["code"] for w in result["scope_report"]["warnings"]]
        assert Code.HISTORY_SHORT in codes

    def test_annualised_ratios_flagged(self, run):
        result, _ = run
        stock_ratios = [r for r in result["ratios"] if r["id"] in ("T2_08", "T2_09")]
        assert all(r.get("data_confidence") == "INSUFFICIENT_DATA"
                   for r in stock_ratios)

    def test_point_in_time_ratios_still_computed(self, run):
        result, _ = run
        # a ratio-of-totals metric (gross margin / DSO) should still have a value
        valued = [r for r in result["ratios"] if r["value"] is not None]
        assert len(valued) > 0


class TestVeryShortHistorySkipsAnomaly:
    def test_two_months_skips_anomaly(self, tmp_path):
        exdir = tmp_path / "ex"
        exdir.mkdir()
        for name in ["sales_register", "purchase_register", "ar_aging", "ap_aging"]:
            df = pd.read_csv(EXTRACTED / f"{name}.csv", parse_dates=["date"])
            cutoff = df["date"].min() + pd.Timedelta(days=45)  # ~2 months
            df[df["date"] < cutoff].to_csv(exdir / f"{name}.csv", index=False)
        for name in ["ledger", "inventory"]:
            shutil.copy(EXTRACTED / f"{name}.csv", exdir / f"{name}.csv")
        result = run_engine(exdir, CLEAN, tmp_path / "r.json")
        codes = [w["code"] for w in result["scope_report"]["warnings"]]
        assert Code.ANOMALY_SKIPPED in codes
        assert result["summary"]["total_anomalies"] == 0


# ───────────────────────────────────────────────────────
# Scenario 3 — Tally 9 (legacy) export
# ───────────────────────────────────────────────────────
class TestTally9Legacy:
    @pytest.fixture(scope="class")
    def run(self, tmp_path_factory):
        indir = tmp_path_factory.mktemp("t9_in")
        for f in MESSY.glob("*.xml"):
            (indir / f.name).write_text(
                _inject_legacy_marker(f.read_text(encoding="utf-8", errors="ignore")),
                encoding="utf-8")
        exdir = tmp_path_factory.mktemp("t9_ex")
        tables = run_extraction(indir, exdir)
        return tables, exdir

    def test_does_not_crash(self, run):
        tables, exdir = run
        assert (exdir / "scope_report.json").exists()

    def test_emits_legacy_warning(self, run):
        _, exdir = run
        assert Code.TALLY_LEGACY in [w["code"] for w in _scope(exdir)["warnings"]]

    def test_still_extracts_what_it_can(self, run):
        tables, _ = run
        # the injected marker doesn't change the payload, so rows still parse
        assert len(tables["sales_register"]) > 0


# ───────────────────────────────────────────────────────
# Scenario 4 — No-structure Excel
# ───────────────────────────────────────────────────────
class TestNoStructureExcel:
    @pytest.fixture(scope="class")
    def run(self, tmp_path_factory):
        wb = tmp_path_factory.mktemp("xls_in") / "junk.xlsx"
        with pd.ExcelWriter(wb) as w:
            pd.DataFrame({"a": [1, 2], "b": ["x", "y"]}).to_excel(
                w, sheet_name="RandomExport", index=False)
        outdir = tmp_path_factory.mktemp("xls_out")
        tables = ingest_excel(wb, outdir)
        return tables, outdir

    def test_does_not_crash_writes_six_stubs(self, run):
        tables, outdir = run
        for name in tables:
            assert (outdir / f"{name}.csv").exists()
            assert len(tables[name]) == 0  # headers-only

    def test_emits_no_structure_warning(self, run):
        _, outdir = run
        assert Code.XLS_NO_STRUCTURE in [w["code"] for w in _scope(outdir)["warnings"]]

    def test_stub_csvs_are_engine_readable(self, run):
        _, outdir = run
        # headers-only CSVs must still parse (schema preserved)
        for name in ["sales_register", "inventory"]:
            df = pd.read_csv(outdir / f"{name}.csv")
            assert isinstance(df, pd.DataFrame)


class TestPartialExcelStubsMissingTables:
    def test_present_but_malformed_sheet_does_not_crash(self, tmp_path):
        wb = tmp_path / "partial.xlsx"
        with pd.ExcelWriter(wb) as w:
            pd.DataFrame({"x": [1]}).to_excel(w, sheet_name="Sales_Orders", index=False)
            pd.DataFrame({"y": [1]}).to_excel(w, sheet_name="Products_BOM", index=False)
        outdir = tmp_path / "out"
        tables = ingest_excel(wb, outdir)
        assert all((outdir / f"{n}.csv").exists() for n in tables)
        codes = [w["code"] for w in _scope(outdir)["warnings"]]
        assert Code.XLS_SHEET_MISSING in codes


# ───────────────────────────────────────────────────────
# Blocking case — missing required input is a clean error, not a stack trace
# ───────────────────────────────────────────────────────
class TestBlockingInputs:
    def test_missing_required_file_raises_valueerror(self, tmp_path):
        indir = tmp_path / "in"
        indir.mkdir()
        # only ledger present; sales + purchases missing
        shutil.copy(MESSY / "tally_ledger_master.xml", indir / "tally_ledger_master.xml")
        outdir = tmp_path / "out"
        with pytest.raises(ValueError):
            run_extraction(indir, outdir)
        # a BLOCKING scope report is still written for the record
        assert (outdir / "scope_report.json").exists()
