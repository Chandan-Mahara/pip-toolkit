"""
scale_benchmark.py — throughput / memory benchmark for a large workbook.

Times each ingestion stage separately so you can see WHERE the cost is
(Excel parsing vs the auto-mapper's repeated reads vs the engine), and reports
peak memory. Business numbers are IGNORED — this is a load test, not a
correctness test.

Usage:
    pip install psutil        # one-time, for the memory numbers
    python -m scripts.scale_benchmark "D:\\Data\\big_manufacturing_test.xlsx"

What it does:
    stage 0  open workbook read-only, list sheet dimensions        (cheap)
    stage 1  auto-map: infer_mapping()                             (suspected bottleneck)
    stage 2  general ingest -> 6 tables in a temp dir
    stage 3  ratio engine over those tables
Each stage prints wall-clock seconds; at the end you get a table + peak RAM.
"""

from __future__ import annotations

import sys
import time
import tempfile
from pathlib import Path

try:
    import psutil
    _PROC = psutil.Process()
    def _peak_mb() -> float:
        return _PROC.memory_info().rss / 1048576
except Exception:                       # psutil not installed
    _PROC = None
    def _peak_mb() -> float:
        return float("nan")


def _fmt(sec: float) -> str:
    return f"{sec:6.1f}s" if sec < 90 else f"{sec/60:5.1f}m"


def main() -> None:
    if len(sys.argv) < 2:
        print("usage: python -m scripts.scale_benchmark <workbook.xlsx>")
        sys.exit(1)
    wb = Path(sys.argv[1])
    if not wb.exists():
        print(f"file not found: {wb}")
        sys.exit(1)

    size_mb = wb.stat().st_size / 1048576
    print(f"\nWorkbook: {wb.name}  ({size_mb:.1f} MB on disk)\n")
    results: list[tuple[str, float, float]] = []   # (stage, seconds, rss_after_mb)
    peak = 0.0

    def record(stage: str, t0: float) -> None:
        nonlocal peak
        dt = time.perf_counter() - t0
        rss = _peak_mb()
        peak = max(peak, rss if rss == rss else 0.0)   # ignore NaN
        results.append((stage, dt, rss))
        print(f"  [{stage:22}] {_fmt(dt)}   rss={rss:8.0f} MB" if rss == rss
              else f"  [{stage:22}] {_fmt(dt)}")

    # ── stage 0: read-only dimensions ─────────────────────────────────────────
    t0 = time.perf_counter()
    import openpyxl
    _wb = openpyxl.load_workbook(wb, read_only=True)
    dims = [(ws.title, ws.max_row, ws.max_column) for ws in _wb.worksheets]
    _wb.close()
    record("0 open + dimensions", t0)
    for name, r, c in dims:
        print(f"        {name}: {r:,} rows x {c} cols")

    # ── stage 1: auto-map (infer_mapping) ─────────────────────────────────────
    from extractor.auto_map import infer_mapping
    t0 = time.perf_counter()
    spec = infer_mapping(str(wb), name="scale_bench", use_llm=False)
    record("1 auto-map infer", t0)
    print(f"        tables mapped: {len(spec.get('tables', {}))}/6  "
          f"contradictions: {len(spec.get('contradictions', []))}")

    # ── stage 2: general ingest -> 6 tables ───────────────────────────────────
    from extractor.general_ingest import ingest_general
    out_tables = Path(tempfile.mkdtemp(prefix="scale_tables_"))
    spec["approved"] = True
    t0 = time.perf_counter()
    ingest_general(str(wb), spec, out_tables)
    record("2 general ingest", t0)

    # ── stage 3: ratio engine ─────────────────────────────────────────────────
    from engine.ratio_engine import run_engine
    empty_clean = Path(tempfile.mkdtemp(prefix="scale_noclean_"))
    ratios_out = out_tables / "ratios.json"
    t0 = time.perf_counter()
    try:
        run_engine(out_tables, empty_clean, ratios_out)
        record("3 ratio engine", t0)
    except Exception as e:
        record("3 ratio engine FAILED", t0)
        print(f"        engine error (ok for random data): {type(e).__name__}: {e}")

    # ── summary ───────────────────────────────────────────────────────────────
    total = sum(dt for _, dt, _ in results)
    print("\n" + "=" * 52)
    print(f"{'stage':24}{'time':>10}{'rss MB':>12}")
    print("-" * 52)
    for stage, dt, rss in results:
        print(f"{stage:24}{_fmt(dt):>10}{(f'{rss:,.0f}' if rss == rss else '—'):>12}")
    print("-" * 52)
    print(f"{'TOTAL':24}{_fmt(total):>10}{(f'{peak:,.0f}' if peak else '—'):>12}  (peak)")
    print("=" * 52)
    print(f"\nVs the project's <15 min target: "
          f"{'PASS' if total < 900 else 'OVER'} ({_fmt(total)}).")
    if not _PROC:
        print("Install psutil (pip install psutil) to get the memory column.")
    print("Reminder: ignore any leak/ratio numbers — the data is random.\n")


if __name__ == "__main__":
    main()
