"""
hotel_cockpit - one-screen HTML "cockpit" rendered from a hotel_run output folder.

Reads a run folder (manifest.json, leaks.json, validation.json, dso_priority.csv,
demand_forecast.csv, no_show_priority.csv - each OPTIONAL) and writes ONE standalone
.html file: all CSS inline, no external/CDN assets, a little vanilla SVG. A hotel
owner or mentor reads this instead of opening five files.

Every panel is INDEPENDENT: a missing/unreadable source renders that panel as
"not available in this run" rather than failing. The page always renders.

READ-ONLY view - it never recomputes anything; it only presents what the run wrote.
Brand palette + wording match hotel_report.py. ASCII source; all data is HTML-escaped.

Run:  python -m hotel_cockpit --run-dir runs_hotel/hotel_<ts> [--out cockpit.html]
"""
from __future__ import annotations

import argparse
import csv
import datetime as _dt
import html
import json
import sys
from pathlib import Path

# Brand palette (matches hotel_report.py).
NAVY = "#1F3B5B"
STEEL = "#41597A"
INK = "#22303C"
MUTE = "#6A7885"
LIGHT = "#EEF2F6"
RAG = {"RED": "#C0392B", "AMBER": "#D68910", "GREEN": "#1E8449", "NO_DATA": MUTE}
TIER = {"HIGH": "#C0392B", "MEDIUM": "#D68910", "LOW": "#1E8449"}

BRAND_UNIT = "AIAEI Hospitality Unit - 30-room hotel - FY2026"
FIRM = "Alquimie Advisors LLP"


# ---- small helpers -----------------------------------------------------------

def _esc(v) -> str:
    return html.escape("" if v is None else str(v), quote=True)


def _num(v):
    """Best-effort float; None on failure."""
    if v is None or v == "":
        return None
    try:
        return float(v)
    except (TypeError, ValueError):
        try:
            return float(str(v).replace(",", "").replace("Rs", "").strip())
        except (TypeError, ValueError):
            return None


def _rupees(v) -> str:
    n = _num(v)
    return f"Rs {n:,.0f}" if n is not None else "-"


def _pct(v) -> str:
    n = _num(v)
    return f"{n:.1f}%" if n is not None else "-"


def _load_json(path: Path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return None


def _load_csv(path: Path):
    """Return (fieldnames, rows) or (None, None) if unreadable."""
    try:
        with open(path, encoding="utf-8", newline="") as f:
            reader = csv.DictReader(f)
            rows = list(reader)
            return reader.fieldnames or [], rows
    except Exception:
        return None, None


def _chip(text: str, color: str) -> str:
    return (f'<span class="chip" style="background:{color}">{_esc(text)}</span>')


def _panel(title: str, inner: str, subtitle: str = "") -> str:
    sub = f'<div class="psub">{_esc(subtitle)}</div>' if subtitle else ""
    return (f'<section class="panel"><h2>{_esc(title)}</h2>{sub}{inner}</section>')


def _unavailable(title: str, why: str = "not available in this run") -> str:
    return _panel(title, f'<div class="na">{_esc(why)}</div>')


# ---- panels ------------------------------------------------------------------

def _header(manifest: dict, title: str = "Profitability Cockpit",
            unit: str = BRAND_UNIT) -> str:
    workbook = ""
    if isinstance(manifest, dict):
        workbook = Path(str(manifest.get("workbook", ""))).name
    today = _dt.date.today().strftime("%d %b %Y")
    wb_line = f'<div class="hwb">source: {_esc(workbook)}</div>' if workbook else ""
    return (
        '<header class="brand">'
        '<div class="hleft">'
        f'<div class="htitle">{_esc(title)}</div>'
        f'<div class="hsub">{_esc(unit)}</div>'
        f'{wb_line}'
        '</div>'
        '<div class="hright">'
        f'<div class="hfirm">{_esc(FIRM)}</div>'
        f'<div class="hdate">{_esc(today)}</div>'
        '</div>'
        '</header>'
    )


def _kpis(manifest: dict, leaks: list) -> str:
    headline = (manifest or {}).get("headline", {}) if isinstance(manifest, dict) else {}
    # totals
    total = headline.get("total_leakage_inr")
    if total is None and isinstance(leaks, list):
        total = sum((_num(l.get("annual_impact_inr")) or 0)
                    for l in leaks if l.get("detected"))
    # detected / checks
    detected = headline.get("leaks_detected")
    checks = None
    for st in (manifest or {}).get("stages", []) if isinstance(manifest, dict) else []:
        if st.get("stage") == "detection":
            checks = st.get("detail", {}).get("checks_run")
            if detected is None:
                detected = st.get("detail", {}).get("detected")
    if detected is None and isinstance(leaks, list):
        detected = sum(1 for l in leaks if l.get("detected"))
    leaks_str = f"{detected}/{checks}" if (detected is not None and checks) else \
        (str(detected) if detected is not None else "-")
    # validation
    val = headline.get("validation") or "-"
    val_color = STEEL
    if "PASS" in str(val).upper():
        val_color = RAG["GREEN"]
    elif "FAIL" in str(val).upper():
        val_color = RAG["RED"]
    # models
    models = headline.get("models_run") or []
    models_str = ", ".join(models) if models else "-"

    def card(label, value, big=True, color=INK):
        cls = "kval big" if big else "kval"
        return (f'<div class="kpi"><div class="klabel">{_esc(label)}</div>'
                f'<div class="{cls}" style="color:{color}">{value}</div></div>')

    return (
        '<section class="kpis">'
        + card("Annual leakage / exposure", _esc(_rupees(total)), color=NAVY)
        + card("Leaks detected", _esc(leaks_str), color=RAG["RED"] if detected else INK)
        + card("Validation vs answer key", _esc(str(val)), color=val_color)
        + card("Predictive models run", _esc(models_str), big=False)
        + '</section>'
    )


def _detection_panel(leaks) -> str:
    if not isinstance(leaks, list) or not leaks:
        return _unavailable("Detected leaks")
    rows = [l for l in leaks if l.get("detected")]
    if not rows:
        return _panel("Detected leaks", '<div class="na">no leaks detected</div>')
    rows.sort(key=lambda l: (_num(l.get("annual_impact_inr")) or 0), reverse=True)
    body = []
    for l in rows:
        rag = l.get("rag")
        flag = (rag.get("flag") if isinstance(rag, dict) else rag) or "NO_DATA"
        color = RAG.get(str(flag).upper(), MUTE)
        metric = f'{_esc(l.get("metric",""))}: <b>{_esc(l.get("value",""))}</b>'
        ev = l.get("evidence")
        if ev:
            metric += f'<div class="ev">{_esc(ev)}</div>'
        body.append(
            "<tr>"
            f'<td>{_esc(l.get("name",""))}</td>'
            f'<td>{metric}</td>'
            f'<td class="num">{_esc(_rupees(l.get("annual_impact_inr")))}</td>'
            f'<td>{_chip(flag, color)}</td>'
            "</tr>")
    table = (
        '<table><thead><tr>'
        '<th>Finding</th><th>Detail</th><th class="num">Annual impact</th><th>RAG</th>'
        '</tr></thead><tbody>' + "".join(body) + '</tbody></table>')
    return _panel("Detected leaks", table,
                  subtitle="deterministic detection, sorted by rupee impact")


def _csv_table_panel(title: str, path: Path, columns, subtitle: str = "",
                     limit: int = 10) -> str:
    if not path.exists():
        return _unavailable(title)
    fields, rows = _load_csv(path)
    if rows is None:
        return _unavailable(title, "file present but could not be read")
    if not rows:
        return _panel(title, '<div class="na">no rows to show</div>')
    head = "".join(f'<th class="{c.get("cls","")}">{_esc(c["label"])}</th>'
                   for c in columns)
    body = []
    for r in rows[:limit]:
        tds = []
        for c in columns:
            raw = r.get(c["key"], "")
            kind = c.get("kind")
            if kind == "rupees":
                cell = _esc(_rupees(raw))
            elif kind == "pct":
                cell = _esc(_pct(raw))
            elif kind == "tier":
                cell = _chip(str(raw).upper(), TIER.get(str(raw).upper(), MUTE))
            else:
                cell = _esc(raw)
            tds.append(f'<td class="{c.get("cls","")}">{cell}</td>')
        body.append("<tr>" + "".join(tds) + "</tr>")
    table = (f'<table><thead><tr>{head}</tr></thead><tbody>'
             + "".join(body) + '</tbody></table>')
    note = f"top {min(limit, len(rows))} of {len(rows)}"
    return _panel(title, table, subtitle=(subtitle + f" ({note})") if subtitle else note)


def _demand_panel(path: Path) -> str:
    if not path.exists():
        return _unavailable("Occupancy forecast")
    fields, rows = _load_csv(path)
    if rows is None:
        return _unavailable("Occupancy forecast", "file present but could not be read")
    if not rows:
        return _panel("Occupancy forecast", '<div class="na">no rows to show</div>')

    actual, forecast = [], []
    for r in rows:
        a = _num(r.get("occupancy_actual"))
        f = _num(r.get("occupancy_forecast"))
        actual.append(a)
        forecast.append(f)
    n = len(rows)
    ys = [v for v in actual + forecast if v is not None]
    if not ys:
        return _panel("Occupancy forecast", '<div class="na">no numeric occupancy</div>')
    lo = max(0.0, min(ys) - 5)
    hi = min(100.0, max(ys) + 5)
    if hi <= lo:
        hi = lo + 1

    W, H = 760, 220
    PADL, PADR, PADT, PADB = 44, 12, 12, 26
    plot_w = W - PADL - PADR
    plot_h = H - PADT - PADB

    def X(i):
        return PADL + (plot_w * (i / (n - 1)) if n > 1 else 0)

    def Y(v):
        return PADT + plot_h * (1 - (v - lo) / (hi - lo))

    def polyline(series, color, dash=""):
        pts = [f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(series) if v is not None]
        if len(pts) < 2:
            return ""
        d = f' stroke-dasharray="{dash}"' if dash else ""
        return (f'<polyline fill="none" stroke="{color}" stroke-width="2"{d} '
                f'points="{" ".join(pts)}"/>')

    # gridlines + y labels (lo, mid, hi)
    grid = []
    for gv in (lo, (lo + hi) / 2, hi):
        gy = Y(gv)
        grid.append(f'<line x1="{PADL}" y1="{gy:.1f}" x2="{W-PADR}" y2="{gy:.1f}" '
                    f'stroke="#D3DAE2" stroke-width="1"/>')
        grid.append(f'<text x="{PADL-6}" y="{gy+3:.1f}" text-anchor="end" '
                    f'class="axis">{gv:.0f}%</text>')
    # x end labels (first/last date)
    x0 = _esc(rows[0].get("date", ""))
    x1 = _esc(rows[-1].get("date", ""))
    xlabels = (f'<text x="{PADL}" y="{H-8}" class="axis">{x0}</text>'
               f'<text x="{W-PADR}" y="{H-8}" text-anchor="end" class="axis">{x1}</text>')

    svg = (
        f'<svg viewBox="0 0 {W} {H}" width="100%" role="img" '
        f'aria-label="occupancy actual vs forecast">'
        + "".join(grid)
        + polyline(forecast, STEEL, dash="5,4")
        + polyline(actual, NAVY)
        + xlabels
        + '</svg>')
    legend = (f'<div class="legend">'
              f'<span><i style="background:{NAVY}"></i>actual (backtest)</span>'
              f'<span><i style="background:{STEEL}"></i>forecast</span></div>')
    return _panel("Occupancy forecast", svg + legend,
                  subtitle="daily occupancy %, actual vs model (read-only)")


def _footer() -> str:
    return ('<footer>Read-only view - deterministic figures are the source of truth. '
            'Predictive tiers are advisory work-orders, not accounting numbers.</footer>')


# ---- assembly ----------------------------------------------------------------

_CSS = """
:root{color-scheme:light}
*{box-sizing:border-box}
body{margin:0;background:#F4F6F9;color:%(ink)s;
 font-family:Segoe UI,Helvetica,Arial,sans-serif;font-size:14px;line-height:1.45}
.wrap{max-width:980px;margin:0 auto;padding:0 16px 40px}
.brand{display:flex;justify-content:space-between;align-items:flex-start;
 background:%(navy)s;color:#fff;padding:18px 22px;border-radius:0 0 8px 8px}
.htitle{font-size:22px;font-weight:700}
.hsub{font-size:12.5px;opacity:.9;margin-top:2px}
.hwb{font-size:11px;opacity:.7;margin-top:4px}
.hright{text-align:right}
.hfirm{font-weight:600}
.hdate{font-size:12px;opacity:.85;margin-top:2px}
.kpis{display:flex;flex-wrap:wrap;gap:12px;margin:16px 0}
.kpi{flex:1 1 180px;background:#fff;border:1px solid #E1E6EC;border-radius:8px;padding:12px 14px}
.klabel{font-size:11.5px;color:%(mute)s;text-transform:uppercase;letter-spacing:.03em}
.kval{font-size:16px;font-weight:600;margin-top:4px}
.kval.big{font-size:22px}
.panel{background:#fff;border:1px solid #E1E6EC;border-radius:8px;padding:14px 16px;margin:14px 0}
.panel h2{margin:0;color:%(navy)s;font-size:15px}
.psub{color:%(mute)s;font-size:11.5px;margin:2px 0 8px}
.two-col{display:flex;gap:14px;flex-wrap:wrap}
.two-col .panel{flex:1 1 420px;margin:0}
.two-col{margin:14px 0}
table{width:100%%;border-collapse:collapse;font-size:13px}
th,td{text-align:left;padding:7px 8px;border-bottom:1px solid #EDF1F5;vertical-align:top}
th{color:%(steel)s;font-size:11.5px;text-transform:uppercase;letter-spacing:.02em}
td.num,th.num{text-align:right;white-space:nowrap}
.chip{display:inline-block;color:#fff;font-size:11px;font-weight:700;
 padding:2px 8px;border-radius:10px}
.ev{color:%(mute)s;font-size:11px;margin-top:2px}
.na{color:%(mute)s;font-style:italic;padding:10px 2px}
.axis{fill:%(mute)s;font-size:10px}
.legend{display:flex;gap:16px;margin-top:6px;font-size:12px;color:%(ink)s}
.legend i{display:inline-block;width:12px;height:3px;border-radius:2px;margin-right:5px;vertical-align:middle}
footer{color:%(mute)s;font-size:11.5px;text-align:center;margin-top:18px;
 padding-top:12px;border-top:1px solid #E1E6EC}
""" % {"navy": NAVY, "steel": STEEL, "ink": INK, "mute": MUTE}


def build_cockpit(run_dir, out=None, title: str = "Profitability Cockpit",
                  unit: str = BRAND_UNIT) -> Path:
    """Render a run folder into one standalone HTML file. Returns the output path.
    Never raises on missing panels; only a missing run_dir is an error."""
    run_dir = Path(run_dir)
    if not run_dir.exists() or not run_dir.is_dir():
        raise FileNotFoundError(f"run folder not found: {run_dir}")
    out = Path(out) if out else run_dir / "cockpit.html"

    manifest = _load_json(run_dir / "manifest.json") or {}
    leaks = _load_json(run_dir / "leaks.json")

    def safe(fn, title, *a):
        try:
            return fn(*a)
        except Exception as exc:                       # a panel must never break the page
            return _unavailable(title, f"panel error: {type(exc).__name__}")

    header = safe(_header, "Header", manifest, title, unit)
    kpis = safe(_kpis, "Summary", manifest, leaks)
    detection = safe(_detection_panel, "Detected leaks", leaks)
    collections = safe(
        _csv_table_panel, "Collections priority (DSO)",
        "Collections priority", run_dir / "dso_priority.csv",
        [{"key": "invoice_no", "label": "Invoice"},
         {"key": "customer_id", "label": "Customer"},
         {"key": "channel", "label": "Channel"},
         {"key": "amount", "label": "Amount", "kind": "rupees", "cls": "num"},
         {"key": "risk_pct", "label": "Risk", "kind": "pct", "cls": "num"},
         {"key": "tier", "label": "Tier", "kind": "tier"}],
        "customers most worth chasing first")
    no_show = safe(
        _csv_table_panel, "No-show / cancellation risk",
        "No-show risk", run_dir / "no_show_priority.csv",
        [{"key": "booking_id", "label": "Booking"},
         {"key": "channel", "label": "Channel"},
         {"key": "lead_time_days", "label": "Lead (d)", "cls": "num"},
         {"key": "deposit_paid", "label": "Deposit", "cls": "num"},
         {"key": "risk_pct", "label": "Risk", "kind": "pct", "cls": "num"},
         {"key": "tier", "label": "Tier", "kind": "tier"}],
        "bookings likely to cancel / no-show")
    demand = safe(_demand_panel, "Occupancy forecast", run_dir / "demand_forecast.csv")

    doc = (
        "<!DOCTYPE html>\n<html lang=\"en\"><head><meta charset=\"utf-8\">"
        "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
        f"<title>{_esc(title)} - {_esc(unit)}</title>"
        f"<style>{_CSS}</style></head><body><div class=\"wrap\">"
        + header + kpis + detection
        + '<div class="two-col">' + collections + no_show + '</div>'
        + demand + _footer()
        + "</div></body></html>\n"
    )
    out.write_text(doc, encoding="utf-8")
    return out


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="hotel_cockpit",
        description="Render a hotel_run output folder into one standalone HTML cockpit")
    ap.add_argument("--run-dir", required=True, help="A hotel_run run folder")
    ap.add_argument("--out", default=None,
                    help="Output HTML path (default: <run-dir>/cockpit.html)")
    args = ap.parse_args(argv)
    try:
        path = build_cockpit(args.run_dir, args.out)
    except FileNotFoundError as exc:
        print(f"ERROR: {exc}")
        return 1
    print(f"Cockpit written: {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
