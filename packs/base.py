"""
packs/base.py - shared contracts for additive domain leak packs.

Domain packs run deterministic pandas checks outside the manufacturing ratio
engine. They emit the same leak dictionary shape used by engine.ratio_engine:
id/name/category/value/metric/annual_impact_inr/rag/detected.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Protocol

import pandas as pd

logger = logging.getLogger("packs")


@dataclass
class LeakResult:
    id: str
    name: str
    category: str
    value: float | int | str | None
    metric: str
    annual_impact_inr: float | int | None
    rag: dict | str
    detected: bool
    benchmark: float | int | str | None = None
    evidence: str | None = None
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        out = {
            "id": self.id,
            "name": self.name,
            "category": self.category,
            "value": self.value,
            "metric": self.metric,
            "annual_impact_inr": self.annual_impact_inr,
            "rag": self.rag,
            "detected": self.detected,
        }
        if self.benchmark is not None:
            out["benchmark"] = self.benchmark
        if self.evidence:
            out["evidence"] = self.evidence
        out.update(self.extra)
        return out


class Check(Protocol):
    id: str
    name: str

    def run(self, tables: dict[str, pd.DataFrame]) -> LeakResult | None:
        """Run a deterministic check. Return None when required inputs are absent."""


def result_rag(flag: str, benchmark=None, delta=None, source: str | None = None) -> dict:
    return {
        "flag": flag.upper(),
        "benchmark": benchmark,
        "delta": delta,
        "source": source,
    }


def higher_is_worse_rag(value: float | None, warn: float, bad: float) -> dict:
    if value is None:
        return result_rag("NO_DATA")
    if value <= warn:
        return result_rag("GREEN")
    if value <= bad:
        return result_rag("AMBER")
    return result_rag("RED")


def scope_warning(check_id: str, message: str) -> None:
    logger.warning("SCOPE_WARNING %s: %s", check_id, message)


def normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    out.columns = [
        str(c).strip().lower().replace(" ", "_").replace("-", "_")
        for c in out.columns
    ]
    return out


def normalize_tables(tables: dict[str, pd.DataFrame]) -> dict[str, pd.DataFrame]:
    return {
        str(name).strip().lower().replace(" ", "_"): normalize_columns(df)
        for name, df in tables.items()
    }


def table(tables: dict[str, pd.DataFrame], *names: str) -> pd.DataFrame | None:
    for name in names:
        df = tables.get(name)
        if df is not None:
            return df
    return None


def col(df: pd.DataFrame, *names: str) -> str | None:
    for name in names:
        key = name.strip().lower().replace(" ", "_").replace("-", "_")
        if key in df.columns:
            return key
    return None


def require_cols(check_id: str, df: pd.DataFrame | None, *aliases: tuple[str, ...]) -> list[str] | None:
    if df is None:
        scope_warning(check_id, "required table is missing")
        return None
    resolved: list[str] = []
    missing: list[str] = []
    for options in aliases:
        found = col(df, *options)
        if found is None:
            missing.append("/".join(options))
        else:
            resolved.append(found)
    if missing:
        scope_warning(check_id, f"missing column(s): {', '.join(missing)}")
        return None
    return resolved


def evidence_join(values, limit: int = 6) -> str | None:
    ids = [str(v) for v in values if pd.notna(v) and str(v).strip()]
    if not ids:
        return None
    return ", ".join(list(dict.fromkeys(ids))[:limit])
