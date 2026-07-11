"""
hotel_report.py - client-ready hotel Profitability Diagnostic (branded PDF).

Reads a hotel workbook, runs the deterministic detection packs, and renders a
polished 1-2 page PDF: executive summary, findings with rupee impact + priority,
recommended actions, and a forward-look on the predictive layer.

Run:  python hotel_report.py --workbook path/to/hotel_dataset.xlsx --out hotel_diagnostic.pdf
Requires: reportlab, pandas, openpyxl.  Detection is deterministic (no ML).
"""
from __future__ import annotations
import argparse
import datetime as _dt
import json
import logging
import re
import pandas as pd

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import mm
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import (SimpleDocTemplate, Paragraph, Spacer, Table,
                                TableStyle, HRFlowable, PageBreak)

from packs.registry import run_checks

NAVY = colors.HexColor("#1F3B5B")
STEEL = colors.HexColor("#41597A")
INK = colors.HexColor("#22303C")
MUTE = colors.HexColor("#6A7885")
LIGHT = colors.HexColor("#EEF2F6")
RAG = {"RED": colors.HexColor("#C0392B"), "AMBER": colors.HexColor("#D68910"),
       "GREEN": colors.HexColor("#1E8449"), "NO_DATA": MUTE}

RECS = {
    "f&b cost": "Introduce recipe costing and portion control; add a mid-month cost review before close.",
    "receivables": "Credit-hold customers past 45 days; weekly AR review; advance payment for high-risk OTA/Corporate accounts.",
    "duplicate vendor": "De-duplicate the vendor master; block payments to vendors sharing a bank account.",
    "duplicate invoice": "Enforce a unique bill-number check at payment; recover the confirmed overpayment.",
    "attendance": "Add a system-enforced attendance-to-payroll gate before salary disbursement.",
    "banquet": "Same-day dual-control cash handover; reconcile signed event orders to posted revenue.",
}


def _rec_for(name: str) -> str:
    n = name.lower()
    for k, v in RECS.items():
        if k in n:
            return v
    return "Investigate and document a corrective control."


def _esc(s):
    return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _rupees(v):
    try:
        return f"Rs {float(v):,.0f}"
    except (TypeError, ValueError):
        return "-"


def _load(path):
    return pd.read_excel(path, sheet_name=None)


logger = logging.getLogger("hotel_report")

# ── optional Claude narrative (prose only; numbers stay deterministic) ─────────

_NARRATIVE_SYSTEM = (
    "You are a senior management consultant writing the executive summary of a hotel "
    "profitability diagnostic for the owner. Write ONE tight paragraph of 3 to 5 "
    "sentences of flowing prose. CRITICAL RULES: (1) You may ONLY use numbers that "
    "appear in the DATA block; never compute, round to new values, estimate, or invent "
    "any figure - if a number is not in the data, do not state one. (2) Explain THIS "
    "hotel's specific leaks, referring to findings by name and using qualitative framing "
    "(e.g. 'the largest leak', 'materially above benchmark'). (3) No markdown, no "
    "bullets, no headings - prose only. Board-ready and specific to this client."
)


def _hotel_findings(results: list[dict]) -> list[dict]:
    """The aggregated findings JSON sent to the model - NO raw ledgers or PII, only the
    already-detected leaks (name/metric/value/impact/benchmark/rag/evidence)."""
    out = []
    for r in results:
        rag = r.get("rag") or {}
        out.append({
            "name": r.get("name"),
            "metric": r.get("metric"),
            "value": r.get("value"),
            "annual_impact_inr": r.get("annual_impact_inr"),
            "benchmark": (rag.get("benchmark") if isinstance(rag, dict) else None)
                         or r.get("benchmark"),
            "benchmark_delta": rag.get("delta") if isinstance(rag, dict) else None,
            "rag": rag.get("flag") if isinstance(rag, dict) else rag,
            "evidence": r.get("evidence"),
        })
    return out


def _allowed_numbers(data: dict) -> set:
    """Every numeric string traceable to the findings JSON, in formats the model might
    emit (mirrors narrative.report_generator's whitelist logic)."""
    allowed: set = set()

    def add(v):
        if v is None or isinstance(v, bool):
            return
        if isinstance(v, (int, float)):
            f = float(v)
            variants = {f"{abs(f):.0f}", f"{abs(f):.1f}", f"{abs(f):.2f}",
                        f"{abs(f):,.0f}", f"{abs(f):,.1f}", f"{abs(f):,.2f}"}
            if abs(f) >= 1e7:
                variants |= {f"{abs(f)/1e7:.0f}", f"{abs(f)/1e7:.1f}", f"{abs(f)/1e7:.2f}"}
            if abs(f) >= 1e5:
                variants |= {f"{abs(f)/1e5:.0f}", f"{abs(f)/1e5:.1f}", f"{abs(f)/1e5:.2f}"}
            allowed.update(x.replace(",", "") for x in variants)
            allowed.update(variants)

    def walk(o):
        if isinstance(o, dict):
            for k, val in o.items():
                walk(k); walk(val)
        elif isinstance(o, list):
            for x in o:
                walk(x)
        elif isinstance(o, (int, float)):
            add(o)
        elif isinstance(o, str):
            for m in re.findall(r"\d[\d,]*\.?\d*", o):
                allowed.add(m); allowed.add(m.replace(",", ""))

    walk(data)
    allowed.update(str(n) for n in range(0, 13))
    allowed.update(str(y) for y in range(2020, 2031))
    return allowed


def _llm_exec_summary(results: list[dict], total: float):
    """Claude-written executive summary (prose only, number-guarded). Returns None on
    no API key / provider error / guard failure - the caller then uses the deterministic
    template. Only the aggregated findings JSON is sent; the API key comes from an env
    var (handled inside llm_provider), never from code."""
    if not results:
        return None
    try:
        from narrative import llm_provider
        from narrative.report_generator import guard_numbers
    except Exception:
        return None
    data = {"unit": "AIAEI Hospitality Unit", "period": "FY2026", "currency": "INR",
            "total_annual_impact_inr": total, "findings": _hotel_findings(results)}
    user = ("DATA (the ONLY numbers you may cite):\n"
            + json.dumps(data, default=str)
            + "\n\nWrite the executive summary now: 3 to 5 sentences, prose only.")
    try:
        out = llm_provider.generate(_NARRATIVE_SYSTEM, user)
    except Exception as exc:                       # never let the LLM break the report
        logger.warning("hotel narrative LLM call failed (%s); using template",
                       type(exc).__name__)
        return None
    if not out or not out.strip():
        return None
    ok, offenders = guard_numbers(out, _allowed_numbers(data))
    if not ok:
        logger.warning("hotel narrative rejected by number-guard (%s); using template",
                       offenders[:5])
        return None
    return out.strip()


def build(workbook: str, out: str, domain: str = "hotel",
          title: str = "Profitability Diagnostic",
          subtitle: str = "AIAEI Hospitality Unit  -  30-room hotel  -  FY2026",
          tables: dict | None = None, benchmarks=None,
          llm_narrative: bool = True) -> str:
    tables = _load(workbook) if tables is None else tables
    results = [r for r in run_checks(domain, tables, benchmarks) if r.get("detected")]
    results.sort(key=lambda r: (r.get("annual_impact_inr") or 0), reverse=True)
    total = sum((r.get("annual_impact_inr") or 0) for r in results)

    styles = getSampleStyleSheet()
    body = ParagraphStyle("body", parent=styles["Normal"], fontName="Helvetica",
                          fontSize=9.5, leading=13, textColor=INK)
    small = ParagraphStyle("small", parent=body, fontSize=8, textColor=MUTE)
    h2 = ParagraphStyle("h2", parent=styles["Heading2"], fontName="Helvetica-Bold",
                        fontSize=12, textColor=NAVY, spaceBefore=10, spaceAfter=4)
    cellL = ParagraphStyle("cellL", parent=body, fontSize=9, leading=11.5)
    cellW = ParagraphStyle("cellW", parent=cellL, textColor=colors.white)

    def header_footer(canvas, doc):
        canvas.saveState()
        canvas.setFillColor(NAVY)
        canvas.rect(0, A4[1] - 30 * mm, A4[0], 30 * mm, fill=1, stroke=0)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 16)
        canvas.drawString(18 * mm, A4[1] - 15 * mm, title)
        canvas.setFont("Helvetica", 9.5)
        canvas.drawString(18 * mm, A4[1] - 21 * mm, subtitle)
        canvas.setFont("Helvetica", 8)
        canvas.drawRightString(A4[0] - 18 * mm, A4[1] - 15 * mm, "Alquimie Advisors LLP")
        canvas.drawRightString(A4[0] - 18 * mm, A4[1] - 21 * mm,
                               _dt.date.today().strftime("%d %b %Y"))
        canvas.setFillColor(MUTE)
        canvas.setFont("Helvetica", 7.5)
        canvas.drawString(18 * mm, 10 * mm,
                          "Confidential - prepared for management review. "
                          "Figures are deterministic, traceable to source ledgers.")
        canvas.drawRightString(A4[0] - 18 * mm, 10 * mm, f"Page {doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(out, pagesize=A4, topMargin=36 * mm, bottomMargin=16 * mm,
                            leftMargin=18 * mm, rightMargin=18 * mm)
    story = []

    # Executive summary band. Deterministic template by default; optionally upgraded
    # to a Claude-written narrative (prose only - numbers stay deterministic and are
    # number-guarded). No API key -> template fallback -> byte-identical output.
    template_summary = (
        f"A deterministic review of twelve months of transaction data identified "
        f"<b>{len(results)} profitability leaks</b> with a combined quantified impact / "
        f"exposure of <b>{_rupees(total)}</b> per year. The largest levers are "
        f"structural (F&amp;B cost and receivables ageing); the remainder are "
        f"correctable control gaps. Each figure below traces to the source ledger.")
    narrative = _llm_exec_summary(results, total) if llm_narrative else None
    story.append(Paragraph("Executive summary", h2))
    story.append(Paragraph(_esc(narrative) if narrative else template_summary, body))
    if narrative:
        story.append(Paragraph(
            "AI-assisted narrative (Claude). Every figure in this report is deterministic "
            "and traceable to the source ledgers.", small))
    story.append(Spacer(1, 4))

    tot = Table([[Paragraph("Identified annual impact / exposure", cellW),
                  Paragraph(f"<b>{_rupees(total)}</b>", cellW)]],
                colWidths=[110 * mm, 64 * mm])
    tot.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), STEEL),
                             ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                             ("TOPPADDING", (0, 0), (-1, -1), 7),
                             ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                             ("LEFTPADDING", (0, 0), (-1, -1), 10),
                             ("ALIGN", (1, 0), (1, 0), "RIGHT"),
                             ("RIGHTPADDING", (1, 0), (1, 0), 10)]))
    story.append(tot)
    story.append(Spacer(1, 10))

    # Findings table
    story.append(Paragraph("Findings", h2))
    head = [Paragraph(f"<b>{h}</b>", cellW) for h in
            ["Finding", "Detail", "Annual impact", "Priority"]]
    data = [head]
    stylerows = [("BACKGROUND", (0, 0), (-1, 0), NAVY),
                 ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                 ("LINEBELOW", (0, 0), (-1, -1), 0.4, colors.HexColor("#D3DAE2")),
                 ("TOPPADDING", (0, 0), (-1, -1), 6),
                 ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                 ("LEFTPADDING", (0, 0), (-1, -1), 8),
                 ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, LIGHT])]
    for i, r in enumerate(results, start=1):
        flag = (r.get("rag") or {}).get("flag", "NO_DATA") if isinstance(r.get("rag"), dict) else str(r.get("rag"))
        detail = f"{_esc(r.get('metric',''))}: <b>{_esc(r.get('value',''))}</b>"
        ev = r.get("evidence")
        if ev:
            detail += f"<br/><font size=7 color='#6A7885'>{_esc(ev)}</font>"
        data.append([
            Paragraph(_esc(r.get("name", "")), cellL),
            Paragraph(detail, cellL),
            Paragraph(f"<b>{_rupees(r.get('annual_impact_inr'))}</b>", cellL),
            Paragraph(f"<b>{flag}</b>", ParagraphStyle("p", parent=cellL,
                      textColor=RAG.get(flag, MUTE))),
        ])
    ft = Table(data, colWidths=[46 * mm, 74 * mm, 32 * mm, 22 * mm], repeatRows=1)
    ft.setStyle(TableStyle(stylerows))
    story.append(ft)
    story.append(PageBreak())

    # Recommendations
    story.append(Paragraph("Recommended actions", h2))
    rec_rows = [[Paragraph(f"<b>{_esc(r.get('name',''))}</b>", cellL),
                 Paragraph(_rec_for(r.get("name", "")), cellL)] for r in results]
    rt = Table(rec_rows, colWidths=[46 * mm, 128 * mm])
    rt.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("TOPPADDING", (0, 0), (-1, -1), 4),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                            ("LINEBELOW", (0, 0), (-1, -1), 0.3, colors.HexColor("#E1E6EC"))]))
    story.append(rt)
    story.append(Spacer(1, 12))

    # Forward look
    story.append(HRFlowable(width="100%", thickness=0.6, color=colors.HexColor("#D3DAE2")))
    story.append(Paragraph("Forward look - from detection to anticipation", h2))
    if domain == "hotel":
        _fwd = (
            "Beyond the issues above (what is wrong now), a separate predictive layer "
            "anticipates <b>collection-delay risk</b>: it learns each customer's payment "
            "behaviour from settled invoices and scores every open Corporate/OTA invoice for "
            "the likelihood of paying late, producing a ranked 'collect first' list with "
            "actions. On a held-out time test it reached ~92% precision on its top-ranked "
            "invoices. It is read-only and never alters the deterministic figures above.")
    else:
        _fwd = (
            "Beyond the issues above (what is wrong now), a separate, read-only predictive "
            "layer can be added to anticipate emerging risk. It never alters the "
            "deterministic figures above, which remain the source of truth.")
    story.append(Paragraph(_fwd, body))
    story.append(Spacer(1, 4))
    story.append(Paragraph(
        "Note: this diagnostic runs on a synthetic 12-month digital-twin dataset; it "
        "demonstrates the methodology and would be re-run on a client's own ledgers.", small))

    doc.build(story, onFirstPage=header_footer, onLaterPages=header_footer)
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Hotel profitability diagnostic PDF")
    ap.add_argument("--workbook", required=True)
    ap.add_argument("--out", default="hotel_diagnostic.pdf")
    path = build(ap.parse_args().workbook, ap.parse_args().out)
    print(f"Report written: {path}")
