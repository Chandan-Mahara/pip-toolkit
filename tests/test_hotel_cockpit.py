"""
Tests for hotel_cockpit - the one-screen HTML view rendered from a hotel_run folder.

Uses synthetic run folders (fast, and it is the renderer under test):
  - full folder  -> cockpit.html is written, non-empty, carries the KPI numbers, the
    finding names, and a panel per model (collections / no-show / demand SVG).
  - partial folder (only manifest + leaks.json) -> still renders; the three model
    panels degrade to "not available"; no exception; the page is complete.
"""
import json
from pathlib import Path

import pytest

from hotel_cockpit.__main__ import build_cockpit


def _write_full_run(d: Path) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    manifest = {
        "workbook": "/some/path/hotel_dataset.xlsx",
        "run_dir": str(d),
        "started_at": "2026-07-10T21:00:00",
        "finished_at": "2026-07-10T21:00:05",
        "stages": [
            {"stage": "detection", "status": "ok",
             "detail": {"checks_run": 3, "detected": 3,
                        "total_leakage_inr": 250000.0, "validation": "3/3 PASS"}},
            {"stage": "dso_risk", "status": "ok"},
            {"stage": "demand_forecast", "status": "ok"},
            {"stage": "no_show", "status": "ok"},
            {"stage": "report_pdf", "status": "ok"},
        ],
        "headline": {"leaks_detected": 3, "total_leakage_inr": 250000.0,
                     "validation": "3/3 PASS",
                     "models_run": ["dso_risk", "demand_forecast", "no_show"],
                     "models_skipped": []},
    }
    (d / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    leaks = [
        {"id": "S1", "name": "Duplicate Invoice / Double Payment", "category": "Shared",
         "value": 1, "metric": "Bills paid twice", "annual_impact_inr": 100000,
         "rag": {"flag": "RED"}, "detected": True, "evidence": "BIL001"},
        {"id": "H1", "name": "F&B Cost Ratio Excess", "category": "Hotel",
         "value": 41.6, "metric": "F&B cost pct", "annual_impact_inr": 90000,
         "rag": {"flag": "AMBER"}, "detected": True},
        {"id": "H2", "name": "Banquet Cash Not Fully Recorded", "category": "Hotel",
         "value": 2, "metric": "Events short", "annual_impact_inr": 60000,
         "rag": {"flag": "GREEN"}, "detected": True},
    ]
    (d / "leaks.json").write_text(json.dumps(leaks), encoding="utf-8")
    (d / "validation.json").write_text(json.dumps(
        {"validated": True, "all_pass": True, "pass": 3, "total": 3, "rows": []}),
        encoding="utf-8")

    (d / "dso_priority.csv").write_text(
        "invoice_no,customer_id,channel,amount,risk_pct,tier,action\n"
        "INV900,CUST-C06,Corporate,491876.61,92.1,HIGH,call today\n"
        "INV901,CUST-O01,OTA,239150.09,90.5,HIGH,call today\n", encoding="utf-8")
    (d / "no_show_priority.csv").write_text(
        "booking_id,arrival_date,channel,lead_time_days,deposit_paid,risk_pct,tier,action\n"
        "BKG720,2025-02-16,OTA,176,0,52.5,MEDIUM,partial deposit\n"
        "BKG721,2025-03-15,OTA,126,0,47.3,MEDIUM,partial deposit\n", encoding="utf-8")
    (d / "demand_forecast.csv").write_text(
        "date,occupancy_actual,occupancy_forecast,segment\n"
        "2026-08-25,86.7,83.6,backtest\n"
        "2026-08-26,83.3,83.9,backtest\n"
        "2026-09-01,,84.2,forecast\n"
        "2026-09-02,,85.0,forecast\n", encoding="utf-8")
    return d


def _write_partial_run(d: Path) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    (d / "manifest.json").write_text(json.dumps({
        "workbook": "hotel_dataset.xlsx", "run_dir": str(d),
        "stages": [{"stage": "detection", "status": "ok",
                    "detail": {"checks_run": 2, "detected": 1,
                               "validation": "not validated (no Hidden Answer Key sheet)"}}],
        "headline": {"leaks_detected": 1, "total_leakage_inr": 100000.0,
                     "validation": "not validated (no Hidden Answer Key sheet)",
                     "models_run": [], "models_skipped": ["dso_risk"]},
    }), encoding="utf-8")
    (d / "leaks.json").write_text(json.dumps([
        {"id": "S1", "name": "Duplicate Invoice / Double Payment", "category": "Shared",
         "value": 1, "metric": "Bills paid twice", "annual_impact_inr": 100000,
         "rag": {"flag": "RED"}, "detected": True}]), encoding="utf-8")
    return d


def test_full_run_folder_renders_everything(tmp_path):
    run_dir = _write_full_run(tmp_path / "hotel_2026-07-10_2100")
    out = build_cockpit(run_dir)
    assert out.exists()
    html = out.read_text(encoding="utf-8")
    assert len(html) > 1000

    # KPI numbers
    assert "Rs 250,000" in html
    assert "3/3" in html
    assert "PASS" in html
    # finding names
    assert "Duplicate Invoice / Double Payment" in html
    assert "F&amp;B Cost Ratio Excess" in html      # ampersand is HTML-escaped
    # a panel per model
    assert "Collections priority" in html
    assert "No-show" in html
    assert "Occupancy forecast" in html
    assert "<svg" in html and html.count("<polyline") == 2
    # rupee formatting in collections + footer + branding
    assert "Rs 491,877" in html or "Rs 491,876" in html
    assert "source of truth" in html
    assert "Alquimie Advisors LLP" in html
    # fully offline: no external assets
    assert "http://" not in html and "https://" not in html
    assert "cdn" not in html.lower()


def test_partial_run_folder_degrades_gracefully(tmp_path):
    run_dir = _write_partial_run(tmp_path / "hotel_partial")
    out = build_cockpit(run_dir)          # must not raise
    html = out.read_text(encoding="utf-8")
    # detection still renders
    assert "Duplicate Invoice / Double Payment" in html
    # the three model panels degrade
    assert html.count("not available in this run") >= 3
    # page is still complete + branded
    assert "Profitability Cockpit" in html
    assert "</html>" in html


def test_missing_run_dir_raises(tmp_path):
    with pytest.raises(FileNotFoundError):
        build_cockpit(tmp_path / "does_not_exist")


def test_html_escapes_injection(tmp_path):
    d = _write_full_run(tmp_path / "hotel_inj")
    leaks = json.loads((d / "leaks.json").read_text())
    leaks[0]["name"] = "<script>alert(1)</script>"
    (d / "leaks.json").write_text(json.dumps(leaks), encoding="utf-8")
    html = build_cockpit(d).read_text(encoding="utf-8")
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html
