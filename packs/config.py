"""
packs/config.py - externalised, FA-tunable benchmarks/thresholds for the HOTEL and
SHARED detection checks.

The single source of truth for defaults is DEFAULT_BENCHMARKS below - these are the
EXACT values previously hardcoded in the checks, so behaviour is identical when no
config file is present. `config/benchmarks.yaml` (FA-owned) may override any value; a
missing file, a missing key, or a malformed file falls back to the default and never
crashes.

The MANUFACTURING pack does NOT use this module - it stays byte-parity with the
validated ratio engine and reads the engine's own benchmarks. Do not wire it here.

Usage in a check:  from packs.config import bench
                   warn = bench("shared.dso_rag_warn_days", 60)
"""
from __future__ import annotations

import contextlib
import logging
from pathlib import Path

logger = logging.getLogger("packs.config")

# EXACT current hardcoded values (identical-by-default guarantee lives here).
DEFAULT_BENCHMARKS: dict[str, float | int | None] = {
    # ── Hotel (packs/hotel/checks.py) ──
    "hotel.fnb_benchmark_ratio": 0.30,     # F&B cost benchmark (fraction of gross F&B rev)
    "hotel.fnb_detect_ratio": 0.35,        # detect if F&B cost ratio exceeds this
    "hotel.fnb_rag_warn_pct": 35,          # RAG amber cut-off (ratio %)
    "hotel.fnb_rag_bad_pct": 40,           # RAG red cut-off (ratio %)
    "hotel.gst_rate": 0.18,                # GST grossing rate for F&B revenue
    "hotel.banquet_tolerance_inr": 1,      # billed-vs-posted rupee tolerance (H2)
    "hotel.discount_approval_cap_pct": None,  # opt-in fallback approval cap (H4); None = off
    "hotel.discount_share_threshold": 0.30,   # fallback: discount > this share of room charge (H4)
    "hotel.chronic_payer_days_over_benchmark": 200,  # H5: flag a customer whose overdue days exceed
                                                     # the DSO benchmark by this margin (conservative:
                                                     # the synthetic training set is deliberately DSO-heavy)
    # ── Shared (packs/shared/checks.py) ──
    "shared.cost_of_capital": 0.11,        # DSO financing cost (S4)
    "shared.dso_benchmark_days": 91,       # DSO benchmark shown on the finding (S4)
    "shared.dso_rag_warn_days": 60,        # RAG amber cut-off (DSO days)
    "shared.dso_rag_bad_days": 90,         # RAG red cut-off (DSO days)
    "shared.dso_detect_days": 75,          # detect if DSO exceeds this
    "shared.attendance_near_zero_days": 3, # near-zero attendance threshold (S3)
    "shared.vendor_name_similarity": 0.90, # fallback: near-identical vendor-name ratio (S2)
}


def _default_path() -> Path:
    return Path(__file__).resolve().parents[1] / "config" / "benchmarks.yaml"


def _flatten_values(raw) -> dict:
    """Turn nested YAML {section: {key: {value: X, ...}}} into {'section.key': X}.
    A bare scalar entry ({section: {key: X}}) is also accepted."""
    out: dict = {}
    if not isinstance(raw, dict):
        return out
    for section, entries in raw.items():
        if not isinstance(entries, dict):
            continue
        for key, entry in entries.items():
            dotted = f"{section}.{key}"
            if isinstance(entry, dict):
                if "value" in entry:
                    out[dotted] = entry["value"]
            else:
                out[dotted] = entry
    return out


def load_benchmarks(path: str | Path | None = None) -> dict:
    """Return {dotted_key: value}, the defaults overlaid with any values from the
    YAML file. Missing file/key -> default. Malformed file or non-numeric value ->
    warn and keep the default. Never raises."""
    resolved = dict(DEFAULT_BENCHMARKS)
    p = Path(path) if path is not None else _default_path()
    if not p.exists():
        return resolved
    try:
        import yaml
    except Exception:
        logger.warning("PyYAML not available; using default benchmarks")
        return resolved
    try:
        raw = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        logger.warning("could not parse %s (%s); using default benchmarks", p, exc)
        return dict(DEFAULT_BENCHMARKS)
    for key, val in _flatten_values(raw).items():
        if key not in DEFAULT_BENCHMARKS:
            continue                                   # ignore unknown keys
        if val is None or isinstance(val, (int, float)) and not isinstance(val, bool):
            resolved[key] = val
        else:
            logger.warning("benchmark %s has non-numeric value %r; using default",
                           key, val)
    return resolved


# ── active cache (so a run picks up the file once; tests can reload) ──────────
_ACTIVE: dict | None = None


def active_benchmarks() -> dict:
    global _ACTIVE
    if _ACTIVE is None:
        _ACTIVE = load_benchmarks()
    return _ACTIVE


def reload_benchmarks(path: str | Path | None = None) -> dict:
    """Force a reload (used by tests and by callers that edited the file)."""
    global _ACTIVE
    _ACTIVE = load_benchmarks(path)
    return _ACTIVE


@contextlib.contextmanager
def benchmarks_override(source):
    """Temporarily overlay a per-client benchmarks file (path) or dict on top of the
    baked-in defaults for the duration of the block, then restore. `source` None -> a
    strict no-op (today's global behaviour). Scoped and self-restoring, so an override
    used for one run never leaks into another."""
    global _ACTIVE
    if source is None:
        yield
        return
    prev = _ACTIVE
    if isinstance(source, dict):
        merged = dict(DEFAULT_BENCHMARKS)
        merged.update(source)
        _ACTIVE = merged
    else:
        _ACTIVE = load_benchmarks(source)     # reuse the same defaults->file precedence
    try:
        yield
    finally:
        _ACTIVE = prev


def bench(key: str, default=None):
    """Resolve a benchmark: active config -> baked-in default -> call-site default."""
    active = active_benchmarks()
    if key in active and active[key] is not None:
        return active[key]
    if key in DEFAULT_BENCHMARKS and DEFAULT_BENCHMARKS[key] is not None:
        return DEFAULT_BENCHMARKS[key]
    return default
