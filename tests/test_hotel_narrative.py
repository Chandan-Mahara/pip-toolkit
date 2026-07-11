"""
Optional Claude narrative in the hotel PDF (prose only; numbers stay deterministic).

  - no API key -> generate() returns None -> deterministic template exec-summary; PDF
    still builds; no "AI-assisted" note (byte-identical fallback).
  - guard-valid Claude prose -> inserted into the exec-summary; deterministic findings
    table (numbers from run_checks) unchanged.
  - Claude prose containing a fabricated number -> number-guard rejects it -> template.
  - llm_narrative=False -> template, even if a provider is available.
All numbers in the PDF come from packs.run_checks, never from the model.
"""
import subprocess
import sys
import tempfile
from pathlib import Path

import pandas as pd
import pytest

import narrative.llm_provider as llm_provider
from hotel_report import build, _llm_exec_summary
from packs.registry import run_checks

ROOT = Path(__file__).resolve().parent.parent
GEN = ROOT / "datasets" / "generate_hotel.py"
WB_NAME = "aiaei_hospitality_digital_twin_fy2026.xlsx"

# A purely-qualitative narrative (no digit tokens) -> passes the number-guard trivially.
GOOD = ("Hotel Blue Orchid's books surface several profitability leaks this year, led by "
        "F and B cost running materially above benchmark and receivables ageing well past "
        "the DSO benchmark. Duplicate vendor payments and an attendance-versus-payroll gap "
        "point to correctable control weaknesses, while each figure ties back to the source "
        "ledger so the owner can act on named findings rather than aggregates.")

try:
    from pdfminer.high_level import extract_text
    _HAVE_PDFMINER = True
except Exception:
    _HAVE_PDFMINER = False


@pytest.fixture(scope="module")
def wb():
    d = Path(tempfile.mkdtemp())
    proc = subprocess.run([sys.executable, str(GEN)], cwd=str(d),
                          capture_output=True, text=True)
    assert proc.returncode == 0, proc.stderr
    return d / WB_NAME


@pytest.fixture(scope="module")
def results_total(wb):
    tables = pd.read_excel(wb, sheet_name=None)
    res = [r for r in run_checks("hotel", tables) if r.get("detected")]
    return res, sum((r.get("annual_impact_inr") or 0) for r in res)


def test_no_key_fallback_builds_pdf(wb, tmp_path, monkeypatch):
    monkeypatch.setattr(llm_provider, "generate", lambda *a, **k: None)   # simulate no key
    out = build(str(wb), str(tmp_path / "nokey.pdf"))
    data = Path(out).read_bytes()
    assert data[:4] == b"%PDF" and len(data) > 5000
    if _HAVE_PDFMINER:
        txt = extract_text(out)
        assert "deterministic review of twelve months" in txt   # template used
        assert "AI-assisted" not in txt


def test_guard_valid_narrative_is_used(results_total, monkeypatch):
    monkeypatch.setattr(llm_provider, "generate", lambda *a, **k: GOOD)
    res, total = results_total
    out = _llm_exec_summary(res, total)
    assert out is not None and out.startswith("Hotel Blue Orchid")


def test_narrative_inserted_into_pdf(wb, tmp_path, monkeypatch):
    monkeypatch.setattr(llm_provider, "generate", lambda *a, **k: GOOD)
    out = build(str(wb), str(tmp_path / "llm.pdf"))
    if _HAVE_PDFMINER:
        txt = extract_text(out).replace("\n", " ")
        assert "Hotel Blue Orchid's books surface several" in txt
        assert "AI-assisted" in txt
        # deterministic findings table is still present and unchanged
        assert "Cost Ratio" in txt and "GRN" in txt


def test_fabricated_number_is_rejected(results_total, monkeypatch):
    monkeypatch.setattr(llm_provider, "generate",
                        lambda *a, **k: GOOD + " Recovering Rs 9,99,99,999 is feasible.")
    res, total = results_total
    assert _llm_exec_summary(res, total) is None     # guard rejects -> template


def test_llm_narrative_flag_off_uses_template(wb, tmp_path, monkeypatch):
    monkeypatch.setattr(llm_provider, "generate", lambda *a, **k: GOOD)
    out = build(str(wb), str(tmp_path / "off.pdf"), llm_narrative=False)
    if _HAVE_PDFMINER:
        txt = extract_text(out)
        assert "deterministic review of twelve months" in txt
        assert "AI-assisted" not in txt


def test_numbers_come_from_run_checks_not_model(wb, tmp_path, results_total, monkeypatch):
    # inject a narrative; the rupee figures in the report must still equal run_checks
    monkeypatch.setattr(llm_provider, "generate", lambda *a, **k: GOOD)
    res, _ = results_total
    out = build(str(wb), str(tmp_path / "det.pdf"))
    if _HAVE_PDFMINER:
        txt = extract_text(out)
        # H1 F&B impact (deterministic) must appear verbatim
        h1 = next(r for r in res if r["id"] == "H1")
        assert f"{h1['annual_impact_inr']:,.0f}" in txt
