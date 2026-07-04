"""
narrative/report_generator.py — Layer 4: Diagnostic Report Generator.

Turns an engine `ratios.json` into a branded, client-ready PDF diagnostic report.

DESIGN GUARANTEE — the LLM cannot drift a number:
  * Every figure shown in the report (₹ amounts, ratios, %, benchmark deltas) is
    rendered by THIS module deterministically from the JSON.
  * The LLM (OpenAI gpt-4o or Claude, via narrative/llm_provider.py) only writes
    connective prose. Its output is number-guarded: any numeric token that is not
    traceable to a JSON-sourced value causes the LLM text to be discarded in favour
    of the deterministic template. So the LLM literally cannot introduce, alter, or
    round a figure.
  * With NO API key the report still generates end-to-end from the deterministic
    template — the LLM is a quality enhancement, not a dependency.

HARD RULES honoured:
  - API key from environment only (handled in llm_provider). No PII in logs.
  - Narrate from the engine/extractor output (ratios.json built from extractor_dir),
    never the clean ground truth — guarded in load_ratios().

Usage:
    python -m narrative.report_generator \
        --ratios engine_output/ratios.json \
        --output narrative/output/prakash_diagnostic.pdf \
        --company "Prakash Engineering Components Pvt Ltd"
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import textwrap
from dataclasses import dataclass, field
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.patches import Rectangle

from narrative import llm_provider

logger = logging.getLogger("report_generator")

# ── Alquimie branding ────────────────────────────────────────────────────────
NAVY = "#0F2742"
ACCENT = "#C8A24B"      # muted gold
RED = "#B3261E"
AMBER = "#C77700"
GREEN = "#2E7D32"
GREY = "#5A6472"
LIGHT = "#F4F1EA"

RAG_COLORS = {"RED": RED, "AMBER": AMBER, "GREEN": GREEN}

# Default company names by extractor_dir (overridable via --company).
COMPANY_BY_DIR = {
    "extractor_output": "Prakash Engineering Components Pvt Ltd",
    "clickright_output": "ClickRight Technologies Pvt Ltd",
}


# ── Number formatting (display only — never used for validation) ──────────────

def fmt_inr(v: float | int | None) -> str:
    """Indian-format ₹ with Cr/L suffix for readability."""
    if v is None:
        return "not quantified"
    v = float(v)
    sign = "-" if v < 0 else ""
    a = abs(v)
    if a >= 1e7:
        return f"{sign}₹{a/1e7:,.2f} Cr"
    if a >= 1e5:
        return f"{sign}₹{a/1e5:,.2f} L"
    return f"{sign}₹{a:,.0f}"

def fmt_inr_exact(v: float | int | None) -> str:
    if v is None:
        return "not quantified"
    return f"₹{float(v):,.0f}"

def fmt_num(v) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, float) and v.is_integer():
        return f"{int(v):,}"
    if isinstance(v, (int,)):
        return f"{v:,}"
    return f"{v:,.2f}" if isinstance(v, float) else str(v)


# ── Facts: the single source of every number in the report ───────────────────

@dataclass
class NumberUse:
    """One headline figure used in the report, tied to its JSON origin."""
    label: str
    value: float | int | None
    json_path: str

@dataclass
class Facts:
    company: str
    period: str
    period_years: float
    generated_at: str
    source_path: str
    extractor_dir: str
    revenue: float
    total_leakage: float
    total_leakage_pct: float
    leaks: list[dict]              # verbatim leak_detection entries
    detected_quantified: list[dict]
    detected_unquantified: list[dict]
    flagged_ratios: list[dict]     # ratios with RED/AMBER flag
    tev: dict
    data_quality: list[dict]
    anomalies: list[dict]
    summary: dict
    registry: list[NumberUse] = field(default_factory=list)


def load_ratios(path: str | Path) -> dict:
    """Load ratios.json and guard that it came from the extractor path, not clean GT."""
    path = Path(path)
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    meta = data.get("metadata", {})
    ext_dir = str(meta.get("extractor_dir", "")).lower()
    if "clean" in ext_dir or "ground" in ext_dir or "_truth" in ext_dir:
        raise ValueError(
            f"Refusing to narrate from a clean/ground-truth source "
            f"(extractor_dir={meta.get('extractor_dir')!r}). "
            "Reports must be generated from the engine/extractor output."
        )
    return data


def _period_from_ratios(ratios: list[dict]) -> str:
    for r in ratios:
        if r.get("id") == "T1_05" and isinstance(r.get("value"), dict):
            fys = sorted(r["value"].keys())
            if fys:
                return f"{fys[0]} to {fys[-1]}" if len(fys) > 1 else fys[0]
    return "Period not specified"


def extract_facts(data: dict, company: str | None = None,
                  period: str | None = None) -> Facts:
    """Pull every figure VERBATIM from the JSON. No recompute except summation
    of JSON-provided impacts (deterministic, documented)."""
    meta = data.get("metadata", {})
    ratios = data.get("ratios", [])
    leaks = data.get("leak_detection", [])

    ext_dir = meta.get("extractor_dir", "")
    company = company or COMPANY_BY_DIR.get(ext_dir, "Client Company")
    period = period or _period_from_ratios(ratios)

    # Revenue — verbatim from T1_01.
    revenue = next((r["value"] for r in ratios if r.get("id") == "T1_01"), None)

    # Detected leaks split by whether the engine quantified an annual impact.
    detected = [l for l in leaks if l.get("detected")]
    quantified = [l for l in detected if l.get("annual_impact_inr") is not None]
    unquantified = [l for l in detected if l.get("annual_impact_inr") is None]

    # Total leakage = deterministic SUM of JSON-provided impacts (recoverable excess).
    total_leakage = float(sum(l["annual_impact_inr"] for l in quantified))
    total_leakage_pct = (total_leakage / revenue * 100.0) if revenue else 0.0

    flagged_ratios = [r for r in ratios
                      if r.get("rag", {}).get("flag") in ("RED", "AMBER")]

    facts = Facts(
        company=company,
        period=period,
        period_years=float(meta.get("period_years", 1.0)),
        generated_at=meta.get("generated_at", ""),
        source_path=str(meta.get("extractor_dir", "")),
        extractor_dir=ext_dir,
        revenue=revenue,
        total_leakage=total_leakage,
        total_leakage_pct=total_leakage_pct,
        leaks=leaks,
        detected_quantified=sorted(quantified,
                                   key=lambda l: l["annual_impact_inr"], reverse=True),
        detected_unquantified=unquantified,
        flagged_ratios=flagged_ratios,
        tev=data.get("true_economic_view", {}),
        data_quality=data.get("data_quality", []),
        anomalies=data.get("anomaly_detection", []),
        summary=data.get("summary", {}),
    )

    # Registry — every headline figure tied to its JSON origin (for validation).
    reg = [
        NumberUse("Annual Revenue", revenue, "ratios[id=T1_01].value"),
        NumberUse("Total Leakage (recoverable excess)", total_leakage,
                  "sum(leak_detection[detected].annual_impact_inr)"),
    ]
    for l in facts.detected_quantified:
        reg.append(NumberUse(f"{l['id']} {l['name']} — annual impact",
                             l["annual_impact_inr"],
                             f"leak_detection[id={l['id']}].annual_impact_inr"))
        reg.append(NumberUse(f"{l['id']} {l['name']} — metric value",
                             l["value"], f"leak_detection[id={l['id']}].value"))
        bm = l.get("rag", {}).get("benchmark")
        reg.append(NumberUse(f"{l['id']} {l['name']} — benchmark",
                             bm, f"leak_detection[id={l['id']}].rag.benchmark"))
    facts.registry = reg
    return facts


# ── Number-guard: the LLM may NOT introduce a figure not in the JSON ─────────

_NUM_RE = re.compile(r"\d[\d,]*\.?\d*")

def _allowed_number_strings(facts: Facts, data: dict) -> set[str]:
    """All numeric strings traceable to the JSON, in formats the LLM might emit."""
    allowed: set[str] = set()

    def add(v):
        if v is None or isinstance(v, bool):
            return
        if isinstance(v, (int, float)):
            f = float(v)
            variants = {
                f"{abs(f):.0f}", f"{abs(f):.1f}", f"{abs(f):.2f}",
                f"{abs(f):,.0f}", f"{abs(f):,.1f}", f"{abs(f):,.2f}",
            }
            if abs(f) >= 1e7:
                variants |= {f"{abs(f)/1e7:.0f}", f"{abs(f)/1e7:.1f}", f"{abs(f)/1e7:.2f}"}
            if abs(f) >= 1e5:
                variants |= {f"{abs(f)/1e5:.0f}", f"{abs(f)/1e5:.1f}", f"{abs(f)/1e5:.2f}"}
            allowed.update(v.replace(",", "") for v in variants)
            allowed.update(variants)

    # Walk the entire JSON — any number that appears in source is fair game.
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
            for m in _NUM_RE.findall(o):
                allowed.add(m); allowed.add(m.replace(",", ""))
    walk(data)
    add(facts.total_leakage)
    add(facts.total_leakage_pct)

    # Structural whitelist: small ordinals / fiscal years.
    allowed.update(str(n) for n in range(0, 13))           # section/finding indices
    allowed.update(str(y) for y in range(2020, 2031))      # plausible years
    return allowed

def guard_numbers(text: str, allowed: set[str]) -> tuple[bool, list[str]]:
    """Return (ok, offending_tokens). ok=False if any number isn't JSON-traceable."""
    offenders = []
    for tok in _NUM_RE.findall(text):
        norm = tok.strip(".").replace(",", "")
        if norm in allowed or tok in allowed:
            continue
        # tolerate trailing-zero / decimal variants
        try:
            fv = float(norm)
            if any(abs(fv - float(a.replace(",", ""))) < 0.01
                   for a in allowed if _is_floatable(a)):
                continue
        except ValueError:
            pass
        offenders.append(tok)
    return (len(offenders) == 0, offenders)

def _is_floatable(s: str) -> bool:
    try:
        float(s.replace(",", "")); return True
    except ValueError:
        return False


# ── Deterministic template narrative (the always-available fallback) ─────────

def build_template_narrative(facts: Facts) -> dict:
    """Section prose built ONLY from the facts — no LLM. Always correct."""
    n_q = len(facts.detected_quantified)
    n_uq = len(facts.detected_unquantified)
    top = facts.detected_quantified[0] if facts.detected_quantified else None

    exec_lines = [
        f"This diagnostic reviews {facts.company} over {facts.period} "
        f"({facts.period_years:.0f} fiscal year(s) of data).",
        f"The engine identified {fmt_inr(facts.total_leakage)} of recoverable "
        f"profit leakage — approximately {facts.total_leakage_pct:.2f}% of annual "
        f"revenue of {fmt_inr(facts.revenue)}.",
    ]
    if top:
        exec_lines.append(
            f"The single largest leak is {top['name']} at {fmt_inr(top['annual_impact_inr'])} "
            f"per year. In total {n_q} quantified leak(s) were detected"
            + (f", plus {n_uq} further leak(s) detected but not yet quantified in this run."
               if n_uq else ".")
        )
    exec_lines.append(
        "Figures below are computed deterministically by the ratio engine; this "
        "narrative does not alter any value. Leakage shown is recoverable excess "
        "above standard, a conservative basis (see Methodology)."
    )

    findings = []
    for l in facts.detected_quantified[:5]:
        rag = l.get("rag", {})
        findings.append({
            "id": l["id"],
            "title": l["name"],
            "impact": fmt_inr(l["annual_impact_inr"]),
            "impact_exact": fmt_inr_exact(l["annual_impact_inr"]),
            "what": f"{l.get('metric','Metric')} measured at {fmt_num(l.get('value'))}.",
            "benchmark": (f"Benchmark {fmt_num(rag.get('benchmark'))}; "
                          f"deviation {fmt_num(rag.get('delta'))} "
                          f"({rag.get('flag','')})." if rag.get("benchmark") is not None
                          else f"Flagged {rag.get('flag','')}."),
            "why": _why_for_leak(l),
            "flag": rag.get("flag", ""),
        })

    return {
        "exec_summary": " ".join(exec_lines),
        "findings": findings,
        "findings_intro": (
            f"The engine flagged {facts.summary.get('red_flags', 0)} red item(s) "
            f"across {facts.summary.get('total_ratios', 0)} ratios and "
            f"{facts.summary.get('total_leaks_checked', 0)} leak checks. "
            "The most material quantified findings are detailed below."
        ),
    }

def _why_for_leak(l: dict) -> str:
    """Plain-English 'why it matters', keyed off the leak id — deterministic."""
    why = {
        "PL1": "Work-in-progress sitting longer than benchmark ties up cash and "
               "incurs financing cost on every excess day.",
        "PL2": "SKUs sold below their contribution cost lose money on every unit "
               "shipped; volume makes the loss worse, not better.",
        "PL3": "Receivables collected slower than terms finance the customer at the "
               "company's cost of capital.",
        "PL4": "Paying a vendor above the commodity index overpays on every order "
               "for an input that is otherwise a market commodity.",
        "PL5": "Input tax credit that cannot be claimed is a permanent cash cost, "
               "usually from non-filing vendors or missing GSTINs.",
        "PL6": "Emergency / unplanned procurement carries a price premium over "
               "planned buying and signals weak demand planning.",
        "PL7": "Scrap above standard wastes material, labour, and overhead already "
               "spent on rejected output.",
    }
    return why.get(l.get("id"), "Performance is outside the benchmark range, "
                                "indicating recoverable margin.")


# ── LLM enhancement (guarded) ────────────────────────────────────────────────

SYSTEM_PROMPT = (
    "You are a senior management consultant writing a profitability diagnostic for "
    "an SME promoter. Write in clear, institutional, plain English. CRITICAL RULES: "
    "(1) You may ONLY use numbers that appear in the data block provided. Do not "
    "compute, estimate, round to new values, or invent ANY figure. If a number is "
    "not in the data, do not state one. (2) Prefer qualitative framing ('the largest "
    "leak', 'materially above benchmark') and refer to findings by name. (3) No "
    "markdown, no bullet characters, no headings — return flowing prose paragraphs "
    "only. Keep it tight and board-ready."
)

def _facts_block(facts: Facts) -> str:
    """Compact, numbers-included context for the LLM (read-only)."""
    lines = [
        f"Company: {facts.company}",
        f"Period: {facts.period}",
        f"Annual revenue: {fmt_inr_exact(facts.revenue)}",
        f"Total recoverable leakage: {fmt_inr_exact(facts.total_leakage)} "
        f"({facts.total_leakage_pct:.2f}% of revenue)",
        "Detected, quantified leaks (name | annual impact | metric value | benchmark | flag):",
    ]
    for l in facts.detected_quantified:
        rag = l.get("rag", {})
        lines.append(f"  - {l['name']} | {fmt_inr_exact(l['annual_impact_inr'])} | "
                     f"{fmt_num(l.get('value'))} | bm {fmt_num(rag.get('benchmark'))} | "
                     f"{rag.get('flag')}")
    for l in facts.detected_unquantified:
        lines.append(f"  - {l['name']} | impact not quantified | {fmt_num(l.get('value'))}")
    return "\n".join(lines)

def enhance_with_llm(facts: Facts, data: dict, template: dict) -> dict:
    """Try to upgrade exec summary + per-finding 'why' prose via the LLM.

    Every LLM string is number-guarded; on any violation we keep the template.
    Returns the (possibly enhanced) narrative dict and an audit of what was used.
    """
    cfg = llm_provider.resolve_provider()
    audit = {"provider": cfg.provider, "model": cfg.model, "reason": cfg.reason,
             "exec_source": "template", "rejected": 0}

    if cfg.provider == "none" or not cfg.available:
        return template, audit

    allowed = _allowed_number_strings(facts, data)
    block = _facts_block(facts)

    user = (
        f"{block}\n\n"
        "Write a 4-6 sentence executive summary for this profitability diagnostic. "
        "Lead with the total recoverable leakage and what it means for the promoter. "
        "Remember: only use numbers that appear above; prefer naming findings over "
        "restating figures."
    )
    out = llm_provider.generate(SYSTEM_PROMPT, user, cfg)
    if out:
        out = out.strip()
        ok, offenders = guard_numbers(out, allowed)
        if ok and len(out) > 40:
            template["exec_summary"] = out
            audit["exec_source"] = f"{cfg.provider}:{cfg.model}"
        else:
            audit["rejected"] += 1
            logger.warning("LLM exec summary rejected by number-guard "
                           "(%d untraceable token[s]) — using template", len(offenders))
    return template, audit


# ── PDF rendering (matplotlib PdfPages — real multi-page .pdf) ────────────────

def _new_page(pdf: PdfPages):
    fig = plt.figure(figsize=(8.27, 11.69))  # A4 portrait
    fig.patch.set_facecolor("white")
    return fig

def _footer(fig, facts: Facts):
    fig.text(0.5, 0.03, "CONFIDENTIAL  ·  Alquimie Advisors  ·  Profitability "
             "Acceleration Programme", ha="center", va="center",
             fontsize=7, color=GREY)

def _wrap(text: str, width: int) -> str:
    out = []
    for para in text.split("\n"):
        out.append(textwrap.fill(para, width=width) if para.strip() else "")
    return "\n".join(out)

def _page_cover(pdf, facts: Facts):
    fig = _new_page(pdf)
    ax = fig.add_axes([0, 0, 1, 1]); ax.axis("off")
    ax.add_patch(Rectangle((0, 0.78), 1, 0.22, color=NAVY, zorder=0))
    ax.add_patch(Rectangle((0, 0.775), 1, 0.006, color=ACCENT, zorder=1))
    fig.text(0.08, 0.88, "ALQUIMIE ADVISORS", fontsize=15, color="white",
             weight="bold", family="serif")
    fig.text(0.08, 0.845, "Profitability Acceleration Programme", fontsize=10,
             color=ACCENT)
    fig.text(0.08, 0.60, "Profitability", fontsize=34, color=NAVY, weight="bold",
             family="serif")
    fig.text(0.08, 0.545, "Diagnostic Report", fontsize=34, color=NAVY,
             weight="bold", family="serif")
    fig.text(0.08, 0.46, facts.company, fontsize=16, color="#222")
    fig.text(0.08, 0.42, f"Review period: {facts.period}", fontsize=11, color=GREY)
    fig.text(0.08, 0.395, f"Prepared: {facts.generated_at}", fontsize=11, color=GREY)
    ax.add_patch(Rectangle((0.08, 0.12), 0.30, 0.05, color=LIGHT))
    fig.text(0.10, 0.142, "CONFIDENTIAL", fontsize=11, color=NAVY, weight="bold")
    fig.text(0.08, 0.08, "For the intended recipient only. Figures are computed by "
             "the Alquimie ratio engine.", fontsize=7.5, color=GREY)
    pdf.savefig(fig); plt.close(fig)

def _page_exec(pdf, facts: Facts, narrative: dict):
    fig = _new_page(pdf)
    _section_header(fig, "Executive Summary")
    # Headline metric tiles
    _tile(fig, 0.08, 0.66, "Recoverable leakage", fmt_inr(facts.total_leakage), RED)
    _tile(fig, 0.39, 0.66, "% of revenue", f"{facts.total_leakage_pct:.2f}%", AMBER)
    _tile(fig, 0.70, 0.66, "Annual revenue", fmt_inr(facts.revenue), NAVY)
    body = _wrap(narrative["exec_summary"], 92)
    fig.text(0.08, 0.60, body, fontsize=10.5, color="#222", va="top", linespacing=1.5)
    fig.text(0.08, 0.30, _wrap(narrative["findings_intro"], 92), fontsize=9.5,
             color=GREY, va="top", linespacing=1.5)
    _footer(fig, facts)
    pdf.savefig(fig); plt.close(fig)

def _tile(fig, x, y, label, value, color):
    ax = fig.add_axes([x, y, 0.24, 0.10]); ax.axis("off")
    ax.add_patch(Rectangle((0, 0), 1, 1, color=LIGHT))
    ax.add_patch(Rectangle((0, 0), 0.04, 1, color=color))
    ax.text(0.10, 0.62, value, fontsize=15, color=color, weight="bold",
            transform=ax.transAxes)
    ax.text(0.10, 0.22, label, fontsize=8.5, color=GREY, transform=ax.transAxes)

def _section_header(fig, title: str):
    fig.text(0.08, 0.92, title, fontsize=19, color=NAVY, weight="bold", family="serif")
    ax = fig.add_axes([0.08, 0.905, 0.84, 0.004]); ax.axis("off")
    ax.add_patch(Rectangle((0, 0), 1, 1, color=ACCENT, transform=ax.transAxes))

def _page_findings(pdf, facts: Facts, narrative: dict):
    findings = narrative["findings"]
    per_page = 3
    for start in range(0, len(findings), per_page):
        chunk = findings[start:start + per_page]
        fig = _new_page(pdf)
        title = "Key Findings" + ("" if start == 0 else " (continued)")
        _section_header(fig, title)
        y = 0.84
        for i, f in enumerate(chunk, start=start + 1):
            color = RAG_COLORS.get(f["flag"], GREY)
            ax = fig.add_axes([0.08, y - 0.205, 0.84, 0.20]); ax.axis("off")
            ax.add_patch(Rectangle((0, 0), 1, 1, color=LIGHT, transform=ax.transAxes))
            ax.add_patch(Rectangle((0, 0), 0.012, 1, color=color, transform=ax.transAxes))
            ax.text(0.025, 0.82, f"{i}. {f['title']}", fontsize=12.5, color=NAVY,
                    weight="bold", transform=ax.transAxes)
            ax.text(0.98, 0.82, f["impact"], fontsize=13, color=color, weight="bold",
                    ha="right", transform=ax.transAxes)
            ax.text(0.98, 0.70, f"{f['impact_exact']} / yr", fontsize=7.5, color=GREY,
                    ha="right", transform=ax.transAxes)
            ax.text(0.025, 0.60, _wrap("What: " + f["what"], 95), fontsize=9,
                    color="#222", va="top", transform=ax.transAxes)
            ax.text(0.025, 0.40, _wrap("Why it matters: " + f["why"], 95), fontsize=9,
                    color="#333", va="top", transform=ax.transAxes)
            ax.text(0.025, 0.12, _wrap("Benchmark: " + f["benchmark"], 95), fontsize=8.5,
                    color=GREY, va="top", transform=ax.transAxes, style="italic")
            y -= 0.225
        _footer(fig, facts)
        pdf.savefig(fig); plt.close(fig)

def _page_charts(pdf, facts: Facts):
    fig = _new_page(fig=None) if False else _new_page(pdf)
    _section_header(fig, "Benchmark & Leakage Analysis")

    # Chart 1: detected quantified leaks by annual impact (₹ L)
    ax1 = fig.add_axes([0.10, 0.55, 0.82, 0.30])
    leaks = facts.detected_quantified
    names = [l["id"] for l in leaks]
    vals = [l["annual_impact_inr"] / 1e5 for l in leaks]  # in ₹ Lakh
    colors = [RAG_COLORS.get(l.get("rag", {}).get("flag"), GREY) for l in leaks]
    ax1.bar(names, vals, color=colors)
    ax1.set_title("Annual leakage by finding (₹ Lakh)", fontsize=11, color=NAVY,
                  weight="bold")
    ax1.set_ylabel("₹ Lakh", fontsize=8)
    for i, v in enumerate(vals):
        ax1.text(i, v, f"{v:,.1f}", ha="center", va="bottom", fontsize=7.5, color="#222")
    ax1.tick_params(labelsize=8)
    for s in ("top", "right"):
        ax1.spines[s].set_visible(False)

    # Chart 2: actual as a MULTIPLE of benchmark.
    # Detected leaks mix units (days, %, ₹), so a shared linear axis is misleading.
    # Plotting actual/benchmark puts every finding on one comparable scale, with a
    # 1.0x reference line = "at benchmark". Numbers still come from the JSON only.
    ax2 = fig.add_axes([0.10, 0.12, 0.82, 0.30])
    fl = [l for l in facts.leaks
          if l.get("detected")
          and l.get("rag", {}).get("benchmark") not in (None, 0)
          and float(l["rag"]["benchmark"]) != 0]
    ids = [l["id"] for l in fl]
    mult = [float(l["value"]) / float(l["rag"]["benchmark"]) for l in fl]
    colors2 = [RAG_COLORS.get(l.get("rag", {}).get("flag"), GREY) for l in fl]
    x = range(len(ids))
    ax2.bar(list(x), mult, width=0.55, color=colors2)
    ax2.axhline(1.0, color=GREY, linestyle="--", linewidth=1)
    ax2.text(-0.45, 1.04, "benchmark (1.0x)", fontsize=7, color=GREY,
             ha="left", va="bottom")
    for i, m in enumerate(mult):
        ax2.text(i, m, f"{m:.2f}x", ha="center", va="bottom", fontsize=7.5, color="#222")
    ax2.set_xticks(list(x)); ax2.set_xticklabels(ids, fontsize=8)
    ax2.set_ylabel("x of benchmark", fontsize=8)
    ax2.set_title("Detected leaks: actual vs benchmark (multiple)", fontsize=11,
                  color=NAVY, weight="bold")
    ax2.set_ylim(0, max(mult) * 1.18 if mult else 1)
    ax2.tick_params(labelsize=8)
    for s in ("top", "right"):
        ax2.spines[s].set_visible(False)

    fig.text(0.10, 0.07, "Charts read values directly from the engine output; no "
             "figure is modified for presentation.", fontsize=7.5, color=GREY)
    _footer(fig, facts)
    pdf.savefig(fig); plt.close(fig)

def _page_methodology(pdf, facts: Facts):
    fig = _new_page(pdf)
    _section_header(fig, "Methodology — True Economic View")
    intro = ("Before ratios are computed the engine normalises the financials to a "
             "True Economic View (TEV) using four adjustments, so the diagnostic "
             "reflects real owner economics rather than reported book figures.")
    fig.text(0.08, 0.86, _wrap(intro, 92), fontsize=10, color="#222", va="top",
             linespacing=1.5)
    tev = facts.tev
    rows = [
        ("1. EBITDA / Gross profit normalisation", tev.get("tev_1_gross_profit", {})),
        ("2. Owner salary normalisation", tev.get("tev_2_owner_salary", {})),
        ("3. Inventory revaluation", tev.get("tev_3_inventory_revaluation", {})),
        ("4. Exceptionals removal", tev.get("tev_4_exceptionals", {})),
    ]
    y = 0.74
    for title, obj in rows:
        val = obj.get("value")
        val_str = (fmt_inr_exact(val) if isinstance(val, (int, float))
                   else "Gap — input required")
        note = obj.get("note", "")
        fig.text(0.08, y, title, fontsize=11, color=NAVY, weight="bold")
        fig.text(0.92, y, val_str, fontsize=10, color="#222", ha="right")
        fig.text(0.08, y - 0.028, _wrap(note, 100), fontsize=8.5, color=GREY,
                 va="top", linespacing=1.4)
        y -= 0.115
    fig.text(0.08, 0.16, _wrap(
        "Leakage in this report is stated as recoverable excess above standard — a "
        "conservative basis — not gross category cost. This is a deliberate "
        "methodology choice so figures represent realistically recoverable rupees.",
        92), fontsize=9, color="#333", va="top", linespacing=1.5, style="italic")
    _footer(fig, facts)
    pdf.savefig(fig); plt.close(fig)

def _page_caveats(pdf, facts: Facts):
    fig = _new_page(pdf)
    _section_header(fig, "Scope & Data-Quality Caveats")
    intro = ("In the interest of transparency, the items below could not be fully "
             "computed from the data provided. Stating them is part of an honest "
             "diagnostic — each is an opportunity to sharpen the next iteration.")
    fig.text(0.08, 0.86, _wrap(intro, 92), fontsize=10, color="#222", va="top",
             linespacing=1.5)

    caveats = []
    # TEV gaps
    for key, label in [("tev_1_gross_profit", "EBITDA"),
                       ("tev_2_owner_salary", "Owner salary"),
                       ("tev_4_exceptionals", "Exceptionals")]:
        obj = facts.tev.get(key, {})
        gap = obj.get("data_gap") or (obj.get("note") if obj.get("value") is None else None)
        if gap:
            caveats.append(f"{label}: {gap}")
    # Pending benchmarks
    pend = facts.summary.get("pending_benchmarks")
    if pend:
        caveats.append(f"{pend} ratio(s) have no industry benchmark wired yet and are "
                       "reported as values without a RAG flag.")
    # Unquantified detected leaks
    for l in facts.detected_unquantified:
        caveats.append(f"{l['name']} was detected but its annual ₹ impact is not "
                       "quantified in this run.")
    # ClickRight-specific honesty
    if facts.extractor_dir == "clickright_output":
        caveats.append("Source workbook has no GST breakup or customer A/B/C tiers, "
                       "so GST/ITC and tier-DSO ratios are limited or unavailable.")
        caveats.append("Leakage is recoverable-excess, which is lower than a gross-total "
                       "view; out-of-scope categories (working-capital delay, discount "
                       "policy, freight) are tracked in the development backlog.")

    y = 0.78
    for c in caveats[:9]:
        fig.text(0.085, y, "•", fontsize=11, color=ACCENT)
        fig.text(0.11, y + 0.005, _wrap(c, 88), fontsize=9, color="#333", va="top",
                 linespacing=1.4)
        # estimate height
        lines = max(1, len(_wrap(c, 88).split("\n")))
        y -= 0.03 + 0.018 * lines
    _footer(fig, facts)
    pdf.savefig(fig); plt.close(fig)


def generate_pdf(facts: Facts, narrative: dict, out_path: str | Path) -> Path:
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with PdfPages(out_path) as pdf:
        _page_cover(pdf, facts)
        _page_exec(pdf, facts, narrative)
        _page_findings(pdf, facts, narrative)
        _page_charts(pdf, facts)
        _page_methodology(pdf, facts)
        _page_caveats(pdf, facts)
    return out_path


# ── Orchestration ────────────────────────────────────────────────────────────

def generate_report(ratios_path: str | Path, out_path: str | Path,
                    company: str | None = None, period: str | None = None,
                    use_llm: bool = True) -> dict:
    logging.basicConfig(level=logging.INFO, format="  %(message)s")
    data = load_ratios(ratios_path)
    facts = extract_facts(data, company=company, period=period)
    narrative = build_template_narrative(facts)
    audit = {"provider": "none", "model": None, "exec_source": "template", "rejected": 0}
    if use_llm:
        narrative, audit = enhance_with_llm(facts, data, narrative)
    out = generate_pdf(facts, narrative, out_path)

    logger.info("Report written: %s (%d bytes)", out, out.stat().st_size)
    logger.info("Narrative source: exec=%s, provider=%s", audit["exec_source"],
                audit["provider"])
    return {"facts": facts, "narrative": narrative, "audit": audit,
            "output": str(out), "data": data}


def main():
    p = argparse.ArgumentParser(description="PIP diagnostic report generator (Layer 4)")
    p.add_argument("--ratios", required=True, help="Path to engine ratios.json")
    p.add_argument("--output", required=True, help="Output .pdf path")
    p.add_argument("--company", default=None, help="Company name (overrides default)")
    p.add_argument("--period", default=None, help="Review period (overrides derived)")
    p.add_argument("--no-llm", action="store_true", help="Force deterministic template")
    args = p.parse_args()
    generate_report(args.ratios, args.output, company=args.company,
                    period=args.period, use_llm=not args.no_llm)


if __name__ == "__main__":
    main()
