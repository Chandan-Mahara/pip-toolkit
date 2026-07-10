"""
Fast tests for go_live.selfcheck's reusable health-assertion function.

We do NOT run the full 3,800-row pipeline here. Instead we build a slim synthetic
run folder (manifest + a non-empty PDF + a non-empty cockpit.html) and check that
assess_run() reports healthy=True, and that deliberately broken inputs report
healthy=False. check_environment() is also exercised (must not raise).
"""
import json
from pathlib import Path

from go_live.selfcheck import assess_run, check_environment, python_version


def _healthy_run(d: Path) -> Path:
    d.mkdir(parents=True, exist_ok=True)
    manifest = {
        "run_dir": str(d),
        "stages": [{"stage": "detection", "status": "ok",
                    "detail": {"checks_run": 8, "detected": 8,
                               "validation": "8/8 PASS"}}],
        "headline": {"leaks_detected": 8, "total_leakage_inr": 3132402.0,
                     "validation": "8/8 PASS",
                     "models_run": ["dso_risk", "demand_forecast", "no_show"],
                     "models_skipped": []},
    }
    (d / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    # Non-empty stand-ins for the two rendered artifacts.
    (d / "hotel_diagnostic.pdf").write_bytes(b"%PDF-1.4\n" + b"x" * 2000)
    (d / "cockpit.html").write_text("<html>" + "y" * 1000 + "</html>", encoding="utf-8")
    return d


def test_assess_run_healthy(tmp_path):
    run_dir = _healthy_run(tmp_path / "good")
    healthy, checks = assess_run(run_dir)
    assert healthy is True
    assert all(ok for _, ok, _ in checks)
    # the five named checks are present
    names = [c[0] for c in checks]
    assert any("detection" in n for n in names)
    assert any("validation" in n for n in names)
    assert any("models" in n for n in names)
    assert any("PDF" in n for n in names)
    assert any("cockpit" in n for n in names)


def test_assess_run_validation_fail(tmp_path):
    d = _healthy_run(tmp_path / "valfail")
    m = json.loads((d / "manifest.json").read_text())
    m["headline"]["validation"] = "7/8 FAIL"
    (d / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    healthy, checks = assess_run(d)
    assert healthy is False
    assert any((not ok) and "validation" in name for name, ok, _ in checks)


def test_assess_run_missing_cockpit(tmp_path):
    d = _healthy_run(tmp_path / "nocp")
    (d / "cockpit.html").unlink()
    healthy, checks = assess_run(d)
    assert healthy is False
    assert any((not ok) and "cockpit" in name for name, ok, _ in checks)


def test_assess_run_incomplete_detection(tmp_path):
    d = _healthy_run(tmp_path / "det")
    m = json.loads((d / "manifest.json").read_text())
    m["headline"]["leaks_detected"] = 6
    m["stages"][0]["detail"]["detected"] = 6
    (d / "manifest.json").write_text(json.dumps(m), encoding="utf-8")
    healthy, checks = assess_run(d)
    assert healthy is False


def test_assess_run_empty_folder_is_unhealthy(tmp_path):
    d = tmp_path / "empty"
    d.mkdir()
    healthy, checks = assess_run(d)          # must not raise
    assert healthy is False


def test_check_environment_runs(tmp_path):
    rows = check_environment()               # must not raise
    assert rows and all(len(r) == 3 for r in rows)
    ver, _rec = python_version()
    assert isinstance(ver, str) and ver.count(".") == 2
