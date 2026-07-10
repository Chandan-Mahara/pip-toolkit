"""
go_live.selfcheck - one-command "doctor" that proves the toolkit works end to end.

It (1) checks the runtime environment, (2) generates the synthetic hotel dataset,
(3) runs the full pipeline + cockpit on it in a throwaway temp dir, (4) asserts the
health checks (detection 8/8, validation PASS, all three models ran, a non-empty
diagnostic PDF and cockpit.html), and (5) prints a GREEN/RED report and a verdict.

Exit 0 only if everything passes. Nothing is written to the repo; the temp dir is
removed afterwards. ASCII only.

Run:  python -m go_live.selfcheck
"""
from __future__ import annotations

import argparse
import importlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
GENERATOR = REPO_ROOT / "datasets" / "generate_hotel.py"
GENERATED_WB = "aiaei_hospitality_digital_twin_fy2026.xlsx"

# Packages the deterministic pipeline + predictive layer + PDF need at runtime.
REQUIRED_PACKAGES = [
    ("pandas", "pandas"),
    ("numpy", "numpy"),
    ("openpyxl", "openpyxl"),
    ("scikit-learn", "sklearn"),
    ("reportlab", "reportlab"),
]

EXPECTED_MODELS = {"dso_risk", "demand_forecast", "no_show"}
EXPECTED_CHECKS = 8            # the hotel pack has 8 deterministic checks (S1-S4, H1-H4)
MIN_PDF_BYTES = 1000
MIN_HTML_BYTES = 500


# ── environment ───────────────────────────────────────────────────────────────

def python_version() -> tuple[str, bool]:
    """Return (version_string, meets_recommended>=3.11). Informational only -
    the toolkit runs on 3.10+, and 3.12/3.13 is the recommended target."""
    v = sys.version_info
    return f"{v.major}.{v.minor}.{v.micro}", v[:2] >= (3, 11)


def check_environment() -> list[tuple[str, bool, str]]:
    """Return [(name, ok, detail)] for each REQUIRED package. Never raises on a
    missing package - it is reported as MISSING (ok=False)."""
    rows: list[tuple[str, bool, str]] = []
    for label, module in REQUIRED_PACKAGES:
        try:
            m = importlib.import_module(module)
            ver = getattr(m, "__version__", "?")
            rows.append((label, True, f"v{ver}"))
        except Exception as exc:
            rows.append((label, False, f"MISSING ({type(exc).__name__})"))
    return rows


# ── health assertions over a finished run folder (reused by tests) ────────────

def assess_run(run_dir) -> tuple[bool, list[tuple[str, bool, str]]]:
    """Inspect a completed hotel_run folder and report health. Pure and fast:
    reads manifest.json + checks the two rendered artifacts exist and are non-empty.
    Returns (healthy, [(check, ok, detail)]). Never raises on a bad/partial folder."""
    import json

    run_dir = Path(run_dir)
    checks: list[tuple[str, bool, str]] = []

    manifest = {}
    mpath = run_dir / "manifest.json"
    if mpath.exists():
        try:
            manifest = json.loads(mpath.read_text(encoding="utf-8"))
        except Exception as exc:
            checks.append(("manifest.json readable", False, f"{type(exc).__name__}"))
    else:
        checks.append(("manifest.json present", False, "not found"))

    headline = manifest.get("headline", {}) if isinstance(manifest, dict) else {}
    stages = manifest.get("stages", []) if isinstance(manifest, dict) else []
    det_detail = next((s.get("detail", {}) for s in stages
                       if s.get("stage") == "detection"), {})

    # 1. detection 8/8
    detected = headline.get("leaks_detected", det_detail.get("detected"))
    checks_run = det_detail.get("checks_run")
    det_ok = (detected == EXPECTED_CHECKS and checks_run == EXPECTED_CHECKS)
    checks.append(("detection all checks fired",
                   det_ok, f"{detected}/{checks_run} (expected {EXPECTED_CHECKS}/{EXPECTED_CHECKS})"))

    # 2. validation PASS
    val = str(headline.get("validation", ""))
    val_ok = "PASS" in val.upper() and "FAIL" not in val.upper()
    checks.append(("validation vs answer key PASS", val_ok, val or "-"))

    # 3. all three models ran
    ran = set(headline.get("models_run", []))
    models_ok = EXPECTED_MODELS.issubset(ran)
    missing = ", ".join(sorted(EXPECTED_MODELS - ran)) or "none"
    checks.append(("all 3 predictive models ran", models_ok,
                   f"ran={sorted(ran)} missing={missing}"))

    # 4. diagnostic PDF non-empty
    pdf = run_dir / "hotel_diagnostic.pdf"
    pdf_ok = pdf.exists() and pdf.stat().st_size >= MIN_PDF_BYTES
    checks.append(("diagnostic PDF produced (non-empty)", pdf_ok,
                   f"{pdf.stat().st_size} bytes" if pdf.exists() else "not found"))

    # 5. cockpit HTML non-empty
    html = run_dir / "cockpit.html"
    html_ok = html.exists() and html.stat().st_size >= MIN_HTML_BYTES
    checks.append(("cockpit.html produced (non-empty)", html_ok,
                   f"{html.stat().st_size} bytes" if html.exists() else "not found"))

    healthy = all(ok for _, ok, _ in checks)
    return healthy, checks


# ── the full end-to-end self-check ────────────────────────────────────────────

def _generate_dataset(work_dir: Path) -> Path:
    proc = subprocess.run([sys.executable, str(GENERATOR)], cwd=str(work_dir),
                          capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"dataset generation failed:\n{proc.stdout}\n{proc.stderr}")
    wb = work_dir / GENERATED_WB
    if not wb.exists():
        raise RuntimeError("dataset generator did not produce the expected workbook")
    return wb


def run_selfcheck(keep: bool = False) -> int:
    print("=" * 66)
    print("PIP TOOLKIT - GO-LIVE SELF CHECK")
    print("=" * 66)

    pyver, py_recommended = python_version()
    note = "" if py_recommended else "  (recommend 3.12+; runs on 3.10+)"
    print("Environment:")
    print(f"  [INFO] {'python':14s} {pyver}{note}")
    env = check_environment()
    for name, ok, detail in env:
        print(f"  [{'PASS' if ok else 'FAIL'}] {name:14s} {detail}")
    env_ok = all(ok for _, ok, _ in env)
    if not env_ok:
        print("-" * 66)
        print("VERDICT: RED - required packages missing; run "
              "`python -m pip install -r requirements.txt`.")
        print("=" * 66)
        return 1

    work = Path(tempfile.mkdtemp(prefix="pip_selfcheck_"))
    try:
        print("-" * 66)
        print(f"Work dir: {work}")
        print("Step 1/3  generating synthetic hotel dataset ...")
        wb = _generate_dataset(work)

        print("Step 2/3  running the full pipeline ...")
        from hotel_run.__main__ import run as run_pipeline
        manifest = run_pipeline(str(wb), out_dir=str(work / "runs"))
        run_dir = Path(manifest["run_dir"])

        print("Step 3/3  rendering the cockpit ...")
        from hotel_cockpit.__main__ import build_cockpit
        build_cockpit(run_dir)

        print("-" * 66)
        print("Health checks:")
        healthy, checks = assess_run(run_dir)
        for name, ok, detail in checks:
            print(f"  [{'PASS' if ok else 'FAIL'}] {name:34s} {detail}")

        print("-" * 66)
        if healthy:
            print("VERDICT: GREEN - the toolkit is installed and working end to end.")
        else:
            print("VERDICT: RED - see the failed checks above.")
        print("=" * 66)
        return 0 if healthy else 1
    except Exception as exc:
        print("-" * 66)
        print(f"VERDICT: RED - self-check crashed: {type(exc).__name__}: {exc}")
        print("=" * 66)
        return 1
    finally:
        if keep:
            print(f"(kept work dir: {work})")
        else:
            shutil.rmtree(work, ignore_errors=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        prog="go_live.selfcheck",
        description="One-command health check that the PIP toolkit works end to end")
    ap.add_argument("--keep", action="store_true",
                    help="Keep the temp work dir (for debugging)")
    args = ap.parse_args(argv)
    return run_selfcheck(keep=args.keep)


if __name__ == "__main__":
    sys.exit(main())
