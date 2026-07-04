"""
Tests for the GENERAL Excel ingestion layer (extractor/general_ingest.py).

Covers the four required behaviours:
  1. Deterministic mapping applied correctly on a sample workbook.
  2. Graceful partial output (scope warnings, no crash) when a table's data is absent.
  3. AI-mapping guard: the LLM prompt contains ONLY sheet/header names, never values.
  4. Human-approval gate: no ingestion on an unapproved mapping.
Plus: ClickRight reconciliation (general path == hardcoded adapter numbers) and
orchestrator registration.
"""

import json
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import Workbook

from extractor import general_ingest as gi
from extractor.general_ingest import (
    ingest_general, MappingNotApprovedError, summarize_headers, propose_mapping,
)

ROOT = Path(__file__).resolve().parent.parent
CLICKRIGHT_XLSX = Path(
    "C:/Users/Chandan Singh Mahara/Downloads/clickright_sample_dataset.xlsx")

# Sentinels planted in DATA rows of the sample workbook — the AI-mapping guard
# asserts these never reach the LLM prompt.
SENTINEL_PARTY = "SecretParty Industries"
SENTINEL_VALUE = 987654


@pytest.fixture()
def sample_xlsx(tmp_path):
    """Tiny two-sheet workbook: Sales (headers row 0) + Masters."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Sales"
    ws.append(["Inv No", "Inv Date", "Party", "Units", "Rate", "Net Value"])
    ws.append(["INV-1", "Apr-23", SENTINEL_PARTY, 10, 100, 1000])
    ws.append(["INV-2", "May-23", "Beta Traders", 5, 200, SENTINEL_VALUE])
    ws2 = wb.create_sheet("Masters")
    ws2.append(["Name", "Kind"])
    ws2.append([SENTINEL_PARTY, "Customer"])
    ws2.append(["Beta Traders", "Customer"])
    path = tmp_path / "sample.xlsx"
    wb.save(path)
    return path


@pytest.fixture()
def sample_mapping():
    return {
        "name": "sample",
        "approved": True,
        "header_row": 0,
        "tables": {
            "sales_register": {
                "sheet": "Sales",
                "columns": {
                    "voucher_number": "Inv No",
                    "date": {"col": "Inv Date", "op": "month_mid"},
                    "party_name": "Party",
                    "qty": {"col": "Units", "op": "number"},
                    "unit_price": {"col": "Rate", "op": "number"},
                    "base_amount": {"col": "Net Value", "op": "number"},
                    "total_amount": {"col": "Net Value", "op": "number"},
                },
            },
            "ledger": {
                "sheet": "Masters",
                "columns": {"party_name": "Name", "party_type": "Kind"},
            },
        },
    }


# ── 1. Deterministic mapping ─────────────────────────────────────────────────

class TestDeterministicMapping:
    def test_values_dates_and_fy_mapped_correctly(self, sample_xlsx, sample_mapping,
                                                  tmp_path):
        out = tmp_path / "out"
        tables = ingest_general(sample_xlsx, sample_mapping, out)
        sr = tables["sales_register"]
        assert len(sr) == 2
        assert sr["base_amount"].sum() == 1000 + SENTINEL_VALUE
        assert list(sr["date"]) == ["2023-04-15", "2023-05-15"]
        assert list(sr["fiscal_year"]) == ["FY2023-24", "FY2023-24"]  # auto-derived
        assert set(sr.columns) == set(gi.STANDARD_SCHEMA["sales_register"])
        # verified writes landed on disk
        assert (out / "sales_register.csv").exists()
        back = pd.read_csv(out / "sales_register.csv")
        assert back["base_amount"].sum() == 1000 + SENTINEL_VALUE

    def test_all_six_tables_written(self, sample_xlsx, sample_mapping, tmp_path):
        out = tmp_path / "out"
        ingest_general(sample_xlsx, sample_mapping, out)
        for t in gi.STANDARD_SCHEMA:
            assert (out / f"{t}.csv").exists(), f"{t}.csv missing"
        assert (out / "ingest_scope_report.json").exists()

    def test_unknown_op_rejected(self, sample_xlsx, sample_mapping, tmp_path):
        sample_mapping["tables"]["sales_register"]["columns"]["qty"] = {
            "col": "Units", "op": "eval"}   # not in the deterministic vocabulary
        with pytest.raises(ValueError, match="unknown op"):
            ingest_general(sample_xlsx, sample_mapping, tmp_path / "out")


# ── 2. Graceful partial output ───────────────────────────────────────────────

class TestGracefulPartial:
    def test_missing_sheet_stubs_table_and_warns(self, sample_xlsx, sample_mapping,
                                                 tmp_path):
        sample_mapping["tables"]["purchase_register"] = {
            "sheet": "Purchases",   # does not exist in the workbook
            "columns": {"party_name": "Vendor"},
        }
        out = tmp_path / "out"
        tables = ingest_general(sample_xlsx, sample_mapping, out)   # must NOT crash
        assert tables["purchase_register"].empty
        report = json.loads((out / "ingest_scope_report.json").read_text("utf-8"))
        codes = [w["code"] for w in report["warnings"]]
        assert "XLS_SHEET_MISSING" in codes
        # the mapped table still came through fine
        assert len(tables["sales_register"]) == 2

    def test_unmapped_tables_become_stubs_with_warnings(self, sample_xlsx,
                                                        sample_mapping, tmp_path):
        out = tmp_path / "out"
        tables = ingest_general(sample_xlsx, sample_mapping, out)
        for t in ("ar_aging", "ap_aging", "inventory", "purchase_register"):
            assert tables[t].empty
            assert list(tables[t].columns) == list(gi.STANDARD_SCHEMA[t])

    def test_summary_total_rows_dropped(self, tmp_path, sample_mapping):
        """A TOTAL row (blank ids, summed amount) must not double-count revenue."""
        wb = Workbook()
        ws = wb.active
        ws.title = "Sales"
        ws.append(["Inv No", "Inv Date", "Party", "Units", "Rate", "Net Value"])
        ws.append(["INV-1", "Apr-23", "Alpha", 1, 100, 100])
        ws.append(["INV-2", "Apr-23", "Beta", 2, 200, 400])
        ws.append([None, None, "Total", None, None, 500])       # labelled total
        ws.append([None, None, None, None, None, 500])          # bare total
        path = tmp_path / "totals.xlsx"
        wb.save(path)
        sample_mapping["tables"].pop("ledger", None)
        tables = ingest_general(path, sample_mapping, tmp_path / "out")
        sr = tables["sales_register"]
        assert len(sr) == 2
        assert sr["base_amount"].sum() == 500                    # not 1500

    def test_missing_column_defaults_and_warns(self, sample_xlsx, sample_mapping,
                                               tmp_path):
        sample_mapping["tables"]["sales_register"]["columns"]["base_amount"] = \
            {"col": "No Such Column", "op": "number"}
        out = tmp_path / "out"
        tables = ingest_general(sample_xlsx, sample_mapping, out)
        assert (tables["sales_register"]["base_amount"] == 0).all()  # default, not invented
        report = json.loads((out / "ingest_scope_report.json").read_text("utf-8"))
        assert any("base_amount" in str(w) for w in report["warnings"])


# ── 3. AI-mapping guard: headers only, never values ──────────────────────────

class TestAIMappingGuard:
    def test_summarize_headers_contains_no_data_values(self, sample_xlsx):
        inv = summarize_headers(sample_xlsx)
        blob = json.dumps(inv)
        assert "Inv No" in blob and "Net Value" in blob      # headers present
        assert SENTINEL_PARTY not in blob                     # data rows absent
        assert str(SENTINEL_VALUE) not in blob
        assert "INV-1" not in blob

    def test_llm_prompt_gets_headers_only_and_draft_is_unapproved(
            self, sample_xlsx, monkeypatch):
        from narrative import llm_provider
        captured = {}

        def fake_resolve():
            return llm_provider.ProviderConfig("openai", "gpt-4o", True, "test")

        def fake_generate(system, user, cfg=None, **kw):
            captured["system"], captured["user"] = system, user
            return json.dumps({"tables": {"sales_register": {
                "sheet": "Sales", "columns": {"party_name": "Party"}}}})

        monkeypatch.setattr(llm_provider, "resolve_provider", fake_resolve)
        monkeypatch.setattr(llm_provider, "generate", fake_generate)

        spec = propose_mapping(sample_xlsx, name="draft")
        # Guard: prompt contains headers, NEVER data values.
        assert "Party" in captured["user"]
        assert SENTINEL_PARTY not in captured["user"]
        assert str(SENTINEL_VALUE) not in captured["user"]
        assert SENTINEL_PARTY not in captured["system"]
        # Hard rule: an LLM draft is never approved.
        assert spec["approved"] is False

    def test_no_llm_key_skips_deterministically(self, sample_xlsx, monkeypatch):
        from narrative import llm_provider
        monkeypatch.setattr(
            llm_provider, "resolve_provider",
            lambda: llm_provider.ProviderConfig("none", None, False, "no key"))
        assert propose_mapping(sample_xlsx) is None


# ── 4. Human-approval gate ───────────────────────────────────────────────────

class TestApprovalGate:
    def test_unapproved_mapping_refused(self, sample_xlsx, sample_mapping, tmp_path):
        sample_mapping["approved"] = False
        out = tmp_path / "out"
        with pytest.raises(MappingNotApprovedError):
            ingest_general(sample_xlsx, sample_mapping, out)
        assert not (out / "sales_register.csv").exists()   # nothing transformed

    def test_truthy_but_not_true_refused(self, sample_xlsx, sample_mapping, tmp_path):
        sample_mapping["approved"] = "yes"   # must be exactly True
        with pytest.raises(MappingNotApprovedError):
            ingest_general(sample_xlsx, sample_mapping, tmp_path / "out")

    def test_orchestrator_surfaces_gate_as_human_review(self, sample_xlsx,
                                                        sample_mapping, tmp_path):
        import yaml
        from orchestrator.registry import get_tool
        from orchestrator.contracts import CaseContext, Status
        sample_mapping["approved"] = False
        mpath = tmp_path / "m.yaml"
        mpath.write_text(yaml.safe_dump(sample_mapping), encoding="utf-8")
        ctx = CaseContext(case_id="t", workbook_path=sample_xlsx,
                          mapping_path=mpath, extractor_dir=tmp_path / "out")
        res = get_tool("run_general_ingest").func(ctx, {})
        assert res.status == Status.NEEDS_HUMAN_REVIEW


# ── Orchestrator registration ────────────────────────────────────────────────

class TestOrchestratorRegistration:
    def test_tool_registered_and_path_defined(self):
        from orchestrator.registry import TOOL_REGISTRY
        from orchestrator.contracts import DiagnosticPath, DIAGNOSTIC_PATHS
        assert "run_general_ingest" in TOOL_REGISTRY
        assert DIAGNOSTIC_PATHS[DiagnosticPath.EXCEL_DIAGNOSTIC] == \
            ["run_general_ingest", "run_engine"]


# ── ClickRight reconciliation (needs the local workbook) ────────────────────

@pytest.mark.skipif(not CLICKRIGHT_XLSX.exists(),
                    reason="ClickRight workbook not present on this machine")
class TestClickRightReconciliation:
    def test_general_path_reproduces_hardcoded_numbers(self, tmp_path):
        mapping = gi.load_mapping(ROOT / "mappings" / "clickright.yaml")
        tables = ingest_general(CLICKRIGHT_XLSX, mapping, tmp_path / "out")
        # Known-good figures from the hardcoded ClickRight adapter.
        assert tables["sales_register"]["base_amount"].sum() == \
            pytest.approx(75_460_609.56, abs=0.01)      # ₹7.55 Cr revenue
        assert tables["purchase_register"]["base_amount"].sum() == \
            pytest.approx(4_774_544.92, abs=0.01)       # ₹0.48 Cr purchases
        assert len(tables["sales_register"]) == 210
        assert len(tables["purchase_register"]) == 116
