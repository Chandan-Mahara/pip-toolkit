"""
Tests for automatic, STRUCTURE-BASED mapping inference (extractor/auto_map.py).

Generality is the point: one code path must handle structurally different workbooks
with no per-file logic. The fixtures below use DIVERSE vocabularies and shapes — none
of them the hospital's names — and each targets one structural rule:

  * findings/notes sheet must NOT become inventory          (rule 1: key-field presence)
  * monthly-summary sheet must NOT become a transaction table (rule 2: granularity)
  * two revenue columns in different units must be flagged   (rule 4: ambiguity)
  * a counterparty that is an ID column must land in party_name (rule 3: role)

Plus: required-field STOP, anti-hardcoding guard, known-answer reconciliation, and the
one-command orchestrator path.
"""

import json
from pathlib import Path

import pandas as pd
import pytest
from openpyxl import Workbook

from extractor import auto_map as am
from extractor.auto_map import infer_mapping, AutoMapError
from extractor.general_ingest import ingest_general

ROOT = Path(__file__).resolve().parent.parent
CLICKRIGHT_XLSX = Path(
    "C:/Users/Chandan Singh Mahara/Downloads/clickright_sample_dataset.xlsx")


def _cols(sheet_spec):
    return {f: (c["col"] if isinstance(c, dict) else c)
            for f, c in sheet_spec["columns"].items()}


def _save(wb, tmp_path, name):
    p = tmp_path / f"{name}.xlsx"
    wb.save(p)
    return p


# ── Aging tables keyed on an outstanding/open BALANCE, not an invoice amount ──

class TestAgingBalanceAmount:
    """Structural, not pattern-matched: an aging sheet whose amount is an
    outstanding/open balance (any wording, any sheet name) must still map to
    ar_aging / ap_aging and ingest non-empty — the balance is the authoritative
    aging amount and lands in the standard `open_balance` column."""

    def _book(self, tmp_path):
        wb = Workbook()
        # AR aging — deliberately UNUSUAL sheet name + balance wording.
        ar = wb.create_sheet("Debtor Position 2024")
        ar.append(["Ref", "Debtor", "Bill Date", "Amount Outstanding",
                   "Ageing Days", "Status"])
        for i in range(25):
            ar.append([f"R{i}", f"Debtor {i % 5}", "2024-04-%02d" % ((i % 28) + 1),
                       1000 + i, (i % 6) * 15, "Open"])
        # AP aging — different wording again ("Balance Due").
        ap = wb.create_sheet("Supplier Dues")
        ap.append(["Ref", "Supplier", "Bill Date", "Balance Due", "Overdue Days"])
        for i in range(18):
            ap.append([f"P{i}", f"Supplier {i % 4}", "2024-04-%02d" % ((i % 28) + 1),
                       500 + i, (i % 5) * 20])
        # A real sales sheet so revenue exists (sales_register must still map).
        sal = wb.create_sheet("Sales")
        sal.append(["Inv No", "Inv Date", "Customer", "Amount"])
        for i in range(30):
            sal.append([f"S{i}", "2024-04-%02d" % ((i % 28) + 1), f"Cust {i % 6}", 100_000])
        wb.remove(wb["Sheet"])
        return _save(wb, tmp_path, "aging_book")

    def test_balance_worded_aging_sheets_map_and_ingest(self, tmp_path):
        book = self._book(tmp_path)
        spec = infer_mapping(book, use_llm=False)
        assert "ar_aging" not in spec["unmapped_tables"]
        assert "ap_aging" not in spec["unmapped_tables"]
        assert _cols(spec["tables"]["ar_aging"])["open_balance"] == "Amount Outstanding"
        assert _cols(spec["tables"]["ap_aging"])["open_balance"] == "Balance Due"
        tables = ingest_general(book, spec, tmp_path / "out")
        assert len(tables["ar_aging"]) == 25
        assert len(tables["ap_aging"]) == 18
        assert tables["ar_aging"]["open_balance"].sum() > 0
        assert tables["ap_aging"]["open_balance"].sum() > 0

    def test_sales_register_still_maps_amount_not_balance(self, tmp_path):
        # Regression guard: sales/purchase still use base_amount (no balance leak).
        book = self._book(tmp_path)
        spec = infer_mapping(book, use_llm=False)
        assert _cols(spec["tables"]["sales_register"])["base_amount"] == "Amount"


# ── Fixture A: findings/notes sheet must NOT become inventory (rule 1) ────────

@pytest.fixture()
def workbook_with_notes(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Billing Ledger"
    ws.append(["Doc Ref", "Txn Date", "Client", "Qty", "Rate", "Net Billed"])
    for i in range(6):
        ws.append([f"D{i}", "2024-04-0%d" % (i + 1), f"Client {i}", i + 1, 100,
                   (i + 1) * 100])
    # A findings/notes sheet: prose columns, NO cost/quantity/item → not inventory.
    notes = wb.create_sheet("Observations")
    notes.append(["Finding", "Severity", "Recommendation"])
    notes.append(["Late filings", "High", "Automate reminders"])
    notes.append(["Manual posting", "Medium", "Adopt rule engine"])
    return _save(wb, tmp_path, "notes_book")


class TestRule1KeyFieldPresence:
    def test_findings_sheet_not_mapped_to_inventory(self, workbook_with_notes):
        spec = infer_mapping(workbook_with_notes, use_llm=False)
        # Inventory has no item+cost/qty anywhere → left unmapped, flagged.
        assert "inventory" not in spec["tables"]
        assert "inventory" in spec["unmapped_tables"]
        # And certainly the Observations sheet feeds nothing transactional.
        used = {s["sheet"] for s in spec["tables"].values() if isinstance(s, dict)}
        used |= {e["sheet"] for s in spec["tables"].values()
                 if isinstance(s, list) for e in s}
        assert "Observations" not in used

    def test_partial_output_ingests_without_crash(self, workbook_with_notes, tmp_path):
        spec = infer_mapping(workbook_with_notes, use_llm=False)
        tables = ingest_general(workbook_with_notes, spec, tmp_path / "out")
        assert tables["inventory"].empty                 # graceful partial
        assert tables["sales_register"]["base_amount"].sum() == sum(
            (i + 1) * 100 for i in range(6))


# ── Fixture B: monthly-summary must NOT become a transaction table (rule 2) ───

@pytest.fixture()
def workbook_with_summary(tmp_path):
    wb = Workbook()
    tx = wb.active
    tx.title = "Sales Journal"
    tx.append(["Entry No", "Entry Date", "Buyer", "Amount"])
    for i in range(40):                                  # 40 per-record rows
        tx.append([f"E{i}", "2024-0%d-15" % ((i % 9) + 1), f"Buyer {i % 5}",
                   1000 + i])
    # A per-period summary: 12 rows, one per month, aggregate columns, no record key.
    mis = wb.create_sheet("Monthly Rollup")
    mis.append(["Month", "Total Sales", "Total Purchases", "Units Sold"])
    for m in ["Apr-24", "May-24", "Jun-24", "Jul-24", "Aug-24", "Sep-24",
              "Oct-24", "Nov-24", "Dec-24", "Jan-25", "Feb-25", "Mar-25"]:
        mis.append([m, 999999, 888888, 500])
    return _save(wb, tmp_path, "summary_book")


class TestRule2Granularity:
    def test_summary_sheet_flagged_and_transaction_sheet_chosen(
            self, workbook_with_summary):
        spec = infer_mapping(workbook_with_summary, use_llm=False)
        # The transaction sheet (40 rows) feeds sales, not the 12-row rollup.
        assert spec["tables"]["sales_register"]["sheet"] == "Sales Journal"

    def test_summary_never_feeds_transaction_even_if_alone(self, tmp_path):
        wb = Workbook()
        mis = wb.active
        mis.title = "Monthly Rollup"
        mis.append(["Month", "Total Sales", "Units Sold"])
        for m in ["Apr-24", "May-24", "Jun-24", "Jul-24"]:
            mis.append([m, 100000, 500])
        path = _save(wb, tmp_path, "summary_only")
        # No per-record revenue anywhere → STOP, don't force-fit the summary.
        with pytest.raises(AutoMapError):
            infer_mapping(path, use_llm=False)


# ── Fixture C: two revenue columns in different units → flagged (rule 4) ──────

@pytest.fixture()
def workbook_two_amounts(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Export Invoices"
    ws.append(["Invoice No", "Invoice Date", "Customer", "Amount USD", "Amount INR"])
    for i in range(8):
        ws.append([f"INV{i}", "2024-05-1%d" % i, f"Cust {i}", 100 + i, 8300 + i])
    return _save(wb, tmp_path, "twoamt_book")


class TestRule4Ambiguity:
    def test_two_amount_columns_flagged(self, workbook_two_amounts):
        spec = infer_mapping(workbook_two_amounts, use_llm=False)
        flags = " ".join(spec["review_required"])
        assert "sales_register.base_amount" in flags
        assert "Amount USD" in flags and "Amount INR" in flags
        # It still picks one deterministically so ingestion can proceed.
        assert "base_amount" in spec["tables"]["sales_register"]["columns"]

    def test_two_amount_columns_raise_contradiction(self, workbook_two_amounts):
        """Part C: two revenue columns in different units whose totals disagree."""
        spec = infer_mapping(workbook_two_amounts, use_llm=False)
        assert len(spec["contradictions"]) == 1
        c = spec["contradictions"][0]
        assert c["quantity"] == "revenue"
        cols = {c["source_a"]["column"], c["source_b"]["column"]}
        assert cols == {"Amount USD", "Amount INR"}
        assert c["gap_pct"] > 10
        assert any("CONTRADICTION" in r for r in spec["review_required"])


# ── Part C across sheets: two revenue sheets in different units ───────────────

@pytest.fixture()
def workbook_two_revenue_sheets(tmp_path):
    wb = Workbook()
    a = wb.active
    a.title = "Billing"
    a.append(["Bill No", "Bill Date", "Client", "Billed"])
    for i in range(10):
        a.append([f"B{i}", "2024-04-0%d" % ((i % 9) + 1), f"Client {i}", 1000 + i])
    # Same revenue restated in another unit on a second sheet — totals won't reconcile.
    b = wb.create_sheet("Revenue Recap")
    b.append(["Ref", "Date", "Customer", "Turnover"])
    for i in range(10):
        b.append([f"R{i}", "2024-04-0%d" % ((i % 9) + 1), f"Client {i}", (1000 + i) * 83])
    return _save(wb, tmp_path, "tworev_book")


class TestPartCCrossSheetContradiction:
    def test_two_revenue_sheets_flagged_and_contradiction(self, workbook_two_revenue_sheets):
        spec = infer_mapping(workbook_two_revenue_sheets, use_llm=False)
        # Both sheets recognised as revenue sources → ambiguity flag.
        assert any("multiple candidate sources" in r for r in spec["review_required"])
        # Totals differ ~83× → a contradiction naming both sheets.
        assert len(spec["contradictions"]) >= 1
        sheets = {s for c in spec["contradictions"]
                  for s in (c["source_a"]["sheet"], c["source_b"]["sheet"])}
        assert {"Billing", "Revenue Recap"} <= sheets

    def test_ingest_emits_contradiction_scope_warning(self, workbook_two_revenue_sheets,
                                                     tmp_path):
        spec = infer_mapping(workbook_two_revenue_sheets, use_llm=False)
        ingest_general(workbook_two_revenue_sheets, spec, tmp_path / "out")
        report = json.loads(
            (tmp_path / "out" / "ingest_scope_report.json").read_text("utf-8"))
        codes = [w["code"] for w in report["warnings"]]
        assert "CONTRADICTION" in codes
        msg = " ".join(w["message"] for w in report["warnings"]
                       if w["code"] == "CONTRADICTION")
        assert "do not reconcile" in msg


class TestNoFalseContradictionOnCleanSingleSource:
    def test_single_revenue_source_has_no_contradiction(self, workbook_with_notes):
        # One revenue sheet + a findings sheet ⇒ no second revenue source ⇒ no flag.
        spec = infer_mapping(workbook_with_notes, use_llm=False)
        assert spec["contradictions"] == []


# ── Part C (2): transaction-vs-summary reconciliation (different units) ───────

def _txn_plus_summary(tmp_path, summary_rows, summary_header,
                      txn_row_amount=1_000_000, n=10):
    """Transaction sheet summing to n*txn_row_amount + a summary/statement sheet."""
    wb = Workbook()
    tx = wb.active
    tx.title = "Ledger"
    tx.append(["Doc No", "Date", "Customer", "Amount"])
    for i in range(n):
        tx.append([f"D{i}", "2024-04-0%d" % ((i % 9) + 1), f"Cust {i}", txn_row_amount])
    fin = wb.create_sheet("Financials")
    fin.append(summary_header)
    for r in summary_rows:
        fin.append(r)
    return _save(wb, tmp_path, "txn_summary")


class TestTransactionVsSummaryReconciliation:
    def test_summary_in_crores_is_unit_normalised_and_flagged(self, tmp_path):
        # Transactions sum to ₹1 Cr (10 × 1,000,000); summary STATES 30 (₹ Cr) = ₹30 Cr.
        book = _txn_plus_summary(
            tmp_path, [["Total Revenue", 30], ["Total Purchases", 12]],
            ["Line Item", "FY24 (₹ Cr)"])
        spec = infer_mapping(book, use_llm=False)
        rev = [c for c in spec["contradictions"] if c["quantity"] == "revenue"]
        assert len(rev) == 1
        c = rev[0]
        assert c["source_a"]["sheet"] == "Ledger"           # transaction total
        assert c["source_b"]["sheet"] == "Financials"       # stated summary total
        assert c["source_a"]["total"] == 10_000_000         # ₹1 Cr
        assert c["source_b"]["total"] == 300_000_000        # 30 × (unit-normalised)
        assert c["gap_pct"] > 15
        assert any("CONTRADICTION" in r for r in spec["review_required"])

    def test_ingest_emits_reconciliation_scope_warning(self, tmp_path):
        book = _txn_plus_summary(
            tmp_path, [["Total Revenue", 30]], ["Line Item", "FY24 (₹ Cr)"])
        spec = infer_mapping(book, use_llm=False)
        ingest_general(book, spec, tmp_path / "out")
        report = json.loads(
            (tmp_path / "out" / "ingest_scope_report.json").read_text("utf-8"))
        contradictions = [w for w in report["warnings"] if w["code"] == "CONTRADICTION"]
        assert contradictions
        joined = " ".join(w["message"] for w in contradictions)
        assert "verify which source" in joined                # authoritative-source prompt
        assert "unit mismatch" in joined                       # 30× ⇒ flagged as units

    def test_monthly_summary_column_reconciles_when_totals_agree(self, tmp_path):
        # A monthly-summary sheet whose Revenue column SUMS to the transaction total
        # (same units) must NOT raise a contradiction — no false positive.
        wb = Workbook()
        tx = wb.active
        tx.title = "Ledger"
        tx.append(["Doc No", "Date", "Customer", "Amount"])
        for i in range(12):
            tx.append([f"D{i}", "2024-%02d-15" % (i + 1), f"C{i}", 1_000_000])
        mis = wb.create_sheet("Monthly Summary")
        mis.append(["Month", "Revenue", "Purchases"])
        for i in range(12):
            mis.append(["2024-%02d" % (i + 1), 1_000_000, 400_000])  # sums to 12,000,000
        book = _save(wb, tmp_path, "agree")
        spec = infer_mapping(book, use_llm=False)
        assert [c for c in spec["contradictions"] if c["quantity"] == "revenue"] == []

    def test_unlabeled_monthly_crores_column_flags_unit_mismatch(self, tmp_path):
        """Mirrors the real hospital shape: a monthly Revenue COLUMN in UNLABELED
        crores (~20-32/month, 36 rows ⇒ ~₹900 Cr) vs per-record revenue in rupees.
        The stated column is summed (not a single Total cell) and the ≥10× gap is
        labelled a possible unit mismatch."""
        wb = Workbook()
        tx = wb.active
        tx.title = "Admissions"
        tx.append(["Adm ID", "Adm Date", "Patient", "Revenue"])
        for i in range(200):                                   # ₹1.2 Cr in rupees
            tx.append([f"A{i}", "2024-%02d-15" % ((i % 12) + 1), f"P{i}", 60_000])
        fin = wb.create_sheet("Financials")
        fin.append(["Month", "Revenue", "Procurement"])        # unlabeled crores
        for i in range(36):
            fin.append(["20%02d-%02d" % (23 + i // 12, (i % 12) + 1), 25, 5])  # 36×25=900
        book = _save(wb, tmp_path, "unlabeled_cr")
        spec = infer_mapping(book, use_llm=False)
        rev = [c for c in spec["contradictions"] if c["quantity"] == "revenue"]
        assert len(rev) == 1
        assert rev[0]["source_a"]["sheet"] == "Admissions"     # rupee transactions
        assert rev[0]["source_b"]["sheet"] == "Financials"     # crores column, summed
        assert rev[0]["source_b"]["total"] == 900              # column summed
        assert "unit mismatch" in rev[0].get("note", "")

    def test_summary_disagreement_beyond_tolerance_fires(self, tmp_path):
        wb = Workbook()
        tx = wb.active
        tx.title = "Ledger"
        tx.append(["Doc No", "Date", "Customer", "Amount"])
        for i in range(12):
            tx.append([f"D{i}", "2024-%02d-15" % (i + 1), f"C{i}", 1_000_000])
        mis = wb.create_sheet("Monthly Summary")
        mis.append(["Month", "Revenue"])
        for i in range(12):
            mis.append(["2024-%02d" % (i + 1), 5_000_000])          # 60M vs 12M
        book = _save(wb, tmp_path, "disagree")
        spec = infer_mapping(book, use_llm=False)
        rev = [c for c in spec["contradictions"] if c["quantity"] == "revenue"]
        assert len(rev) == 1 and rev[0]["gap_pct"] > 15


# ── Fixture D: counterparty is an ID column → party_name (rule 3) ─────────────

@pytest.fixture()
def workbook_counterparty_id(tmp_path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Sales Orders"
    # The only counterparty column is an ID ("Account No"); the document id is a
    # separate column ("Order No"). Rule 3: counterparty role wins party_name even
    # though it is an ID, while the document id maps to voucher_number.
    ws.append(["Order No", "Order Date", "Account No", "Net Value"])
    for i in range(6):
        ws.append([f"SO{i}", "2024-06-0%d" % (i + 1), f"ACC{i:03d}", 500 + i])
    return _save(wb, tmp_path, "cpid_book")


class TestRule3CounterpartyRole:
    def test_counterparty_id_maps_to_party_name(self, workbook_counterparty_id):
        spec = infer_mapping(workbook_counterparty_id, use_llm=False)
        cols = _cols(spec["tables"]["sales_register"])
        assert cols["party_name"] == "Account No"        # ID column, counterparty role
        assert cols.get("voucher_number") == "Order No"  # document id
        assert cols["base_amount"] == "Net Value"


# ── Required field STOP ───────────────────────────────────────────────────────

class TestRequiredFieldStop:
    def test_no_amount_anywhere_raises(self, tmp_path):
        wb = Workbook()
        ws = wb.active
        ws.title = "Notes"
        ws.append(["Topic", "Comment"])
        ws.append(["hello", "world"])
        path = _save(wb, tmp_path, "norev")
        with pytest.raises(AutoMapError, match="AMOUNT"):
            infer_mapping(path, use_llm=False)


# ── Anti-hardcoding guard ─────────────────────────────────────────────────────

class TestNoFileSpecificLogic:
    def test_module_contains_no_document_specific_tokens(self):
        src = (ROOT / "extractor" / "auto_map.py").read_text(encoding="utf-8").lower()
        forbidden = [
            "clickright", "clicktech", "dhanvantri", "prakash", "hospital",
            # specific sheet names of real files must never be matched:
            "sales_orders", "ar_receipts", "products_bom", "monthly_mis",
            "root cause", "signals", "financials", "retail sales data",
            "patient billing", "invoice register",
        ]
        for token in forbidden:
            assert token not in src, f"file-specific token {token!r} in auto_map.py"


# ── Known-answer reconciliation (same code path) ─────────────────────────────

class TestKnownAnswerReconciliation:
    def test_fabricated_style_workbook_reconciles(self, tmp_path):
        src = pd.read_csv(ROOT / "extractor_output" / "sales_register.csv").head(50)
        wb = Workbook()
        ws = wb.active
        ws.title = "Invoice Register"
        ws.append(["Invoice No", "Invoice Date", "Customer", "Units", "Rate",
                   "Net Amount"])
        for _, r in src.iterrows():
            ws.append([r["voucher_number"], str(r["date"])[:10], r["party_name"],
                       int(r["qty"]), float(r["unit_price"]), float(r["base_amount"])])
        path = _save(wb, tmp_path, "fab")
        spec = infer_mapping(path, use_llm=False)
        tables = ingest_general(path, spec, tmp_path / "out")
        assert tables["sales_register"]["base_amount"].sum() == \
            pytest.approx(src["base_amount"].sum(), abs=0.01)

    @pytest.mark.skipif(not CLICKRIGHT_XLSX.exists(),
                        reason="ClickRight workbook not on this machine")
    def test_clickright_auto_map_reconciles(self, tmp_path):
        spec = infer_mapping(CLICKRIGHT_XLSX, use_llm=False)
        tables = ingest_general(CLICKRIGHT_XLSX, spec, tmp_path / "out")
        assert tables["sales_register"]["base_amount"].sum() == \
            pytest.approx(75_460_609.56, abs=0.01)
        assert tables["purchase_register"]["base_amount"].sum() == \
            pytest.approx(4_774_544.92, abs=0.01)


# ── LLM refinement guard (headers only) ──────────────────────────────────────

class TestLLMRefinementGuard:
    def test_refiner_sees_headers_only_and_is_validated(self, workbook_two_amounts,
                                                        monkeypatch):
        from narrative import llm_provider
        captured = {}

        def fake_resolve():
            return llm_provider.ProviderConfig("openai", "gpt-4o", True, "test")

        def fake_generate(system, user, cfg=None, **kw):
            captured["user"] = user
            return json.dumps({"corrections": {"sales_register": {
                "voucher_number": "Invoice No",
                "base_amount": "Totally Invented Column"}}})

        monkeypatch.setattr(llm_provider, "resolve_provider", fake_resolve)
        monkeypatch.setattr(llm_provider, "generate", fake_generate)

        spec = infer_mapping(workbook_two_amounts, use_llm=True)
        # Prompt carries headers, never data values.
        assert "Amount USD" in captured["user"]
        assert "Cust 0" not in captured["user"]
        assert "8300" not in captured["user"]
        # Valid correction applied + flagged; invented header rejected.
        cols = _cols(spec["tables"]["sales_register"])
        assert cols["voucher_number"] == "Invoice No"
        assert cols["base_amount"] != "Totally Invented Column"


# ── One-command orchestrator path ────────────────────────────────────────────

class TestOrchestratorAutoMap:
    def test_one_command_path_end_to_end(self, workbook_with_notes, tmp_path):
        from orchestrator import DiagnosticOrchestrator, CaseContext, Status
        ctx = CaseContext(case_id="auto-1", workbook_path=workbook_with_notes,
                          auto_map=True, extractor_dir=tmp_path / "ext",
                          ratios_path=tmp_path / "ratios.json",
                          report_path=tmp_path / "diag.pdf", use_llm=False)
        r = DiagnosticOrchestrator().run(ctx)
        assert r.status == Status.OK
        assert r.path.value == "excel_diagnostic"
        assert Path(r.report_path).exists()
        auto_yaml = ROOT / "mappings" / f"auto_{workbook_with_notes.stem}.yaml"
        assert auto_yaml.exists()
        # Best-effort cleanup: the mapping was created (asserted above), which is
        # what this test verifies. Removing the throw-away artifact must not fail
        # the test if the filesystem forbids unlink (read-only/locked mounts);
        # auto_*.yaml is gitignored, so a lingering file cannot pollute the repo.
        try:
            auto_yaml.unlink()
        except OSError:
            pass

    def test_missing_revenue_stops_gracefully(self, tmp_path):
        from orchestrator import DiagnosticOrchestrator, CaseContext, Status
        wb = Workbook()
        ws = wb.active
        ws.title = "Notes"
        ws.append(["Topic", "Comment"])
        ws.append(["a", "b"])
        path = _save(wb, tmp_path, "norev2")
        ctx = CaseContext(case_id="auto-2", workbook_path=path, auto_map=True,
                          extractor_dir=tmp_path / "ext", use_llm=False)
        r = DiagnosticOrchestrator().run(ctx)
        assert r.status == Status.DATA_INSUFFICIENT
        assert "amount" in r.message.lower()
