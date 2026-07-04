"""
Smart Reorder Agent — Deterministic reorder trigger + human-approval gate.

Monitors raw-material stock levels against vendor lead times. When
days_of_stock_remaining < (lead_time_days + 14-day safety buffer), drafts
a purchase order for approval. POs are NEVER raised without explicit human
approval.

SKUs missing any required input (consumption history, lead time, or stock
on hand) are flagged DATA_INSUFFICIENT and never staged as stockouts.

All computations are deterministic — no ML, no LLM.
"""

import json
import logging
from datetime import datetime
from pathlib import Path

from common.safe_io import write_json_verified

import pandas as pd
import numpy as np

logger = logging.getLogger("smart_reorder")

SAFETY_BUFFER_DAYS = 14


def _derive_consumption(purchases: pd.DataFrame, days_span: float) -> pd.DataFrame:
    """Derive average daily consumption per RM SKU from purchase/issue history."""
    sku_total = purchases.groupby("sku_id")["qty"].sum().reset_index()
    sku_total.columns = ["sku_id", "total_consumed"]
    sku_total["avg_daily_consumption"] = (sku_total["total_consumed"] / days_span).round(2)
    return sku_total


def _derive_lead_time(purchases: pd.DataFrame, vendors: pd.DataFrame) -> pd.DataFrame:
    """Map each RM SKU to its primary vendor and that vendor's lead_time_days.

    Requires a real lead_time_days column in the vendors DataFrame — will NOT
    fall back to payment_terms_days or any other proxy.
    """
    sku_vendor = (
        purchases.groupby(["sku_id", "vendor_id"])["qty"]
        .sum()
        .reset_index()
        .sort_values("qty", ascending=False)
        .drop_duplicates("sku_id")
    )

    vendor_cols = ["vendor_id", "name"]
    if "lead_time_days" in vendors.columns:
        vendor_cols.append("lead_time_days")
    if "min_order_qty" in vendors.columns:
        vendor_cols.append("min_order_qty")

    sku_vendor = sku_vendor.merge(
        vendors[[c for c in vendor_cols if c in vendors.columns]],
        on="vendor_id",
        how="left",
    )
    sku_vendor = sku_vendor.rename(columns={"name": "vendor_name"})

    out_cols = ["sku_id", "vendor_id", "vendor_name"]
    if "lead_time_days" in sku_vendor.columns:
        out_cols.append("lead_time_days")
    if "min_order_qty" in sku_vendor.columns:
        out_cols.append("min_order_qty")
    return sku_vendor[out_cols]


def _derive_min_order_qty(purchases: pd.DataFrame) -> pd.DataFrame:
    """Derive minimum order quantity per SKU from median historical order size."""
    moq = purchases.groupby("sku_id")["qty"].median().reset_index()
    moq.columns = ["sku_id", "min_order_qty"]
    moq["min_order_qty"] = moq["min_order_qty"].apply(lambda x: max(int(np.ceil(x)), 1))
    return moq


def compute_reorder_status(
    purchases: pd.DataFrame,
    vendors: pd.DataFrame,
    rm_skus: pd.DataFrame,
    stock_override: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Compute days_remaining and reorder flag for every RM SKU.

    SKUs missing consumption, lead_time, or stock are marked data_sufficient=False.
    """
    purchases = purchases.copy()
    purchases["po_date"] = pd.to_datetime(purchases["po_date"])
    days_span = (purchases["po_date"].max() - purchases["po_date"].min()).days
    if days_span <= 0:
        days_span = 365.0

    consumption = _derive_consumption(purchases, float(days_span))
    lead_times = _derive_lead_time(purchases, vendors)

    if stock_override is not None:
        stock = stock_override
    else:
        stock = pd.DataFrame(columns=["sku_id", "stock_on_hand"])

    price_col = "benchmark_price" if "benchmark_price" in rm_skus.columns else "unit_cost"
    if price_col not in rm_skus.columns:
        rm_skus = rm_skus.copy()
        rm_skus["_price"] = 0
        price_col = "_price"

    df = rm_skus[["sku_id", "name"]].copy()
    if price_col in rm_skus.columns:
        df["unit_price"] = rm_skus[price_col]
    else:
        df["unit_price"] = 0
    df = df.rename(columns={"name": "sku_name"})

    df = df.merge(stock, on="sku_id", how="left")
    df = df.merge(consumption[["sku_id", "avg_daily_consumption"]], on="sku_id", how="left")
    df = df.merge(lead_times, on="sku_id", how="left")

    # MOQ: prefer vendor-supplied, fall back to purchase-derived
    if "min_order_qty" not in df.columns:
        moq = _derive_min_order_qty(purchases)
        df = df.merge(moq, on="sku_id", how="left")

    if "lead_time_days" not in df.columns:
        df["lead_time_days"] = np.nan

    has_consumption = df["avg_daily_consumption"].notna() & (df["avg_daily_consumption"] > 0)
    has_lead_time = df["lead_time_days"].notna()
    has_stock = df["stock_on_hand"].notna()
    df["data_sufficient"] = has_consumption & has_lead_time & has_stock

    df["stock_on_hand"] = df["stock_on_hand"].fillna(0).astype(int)
    df["avg_daily_consumption"] = df["avg_daily_consumption"].fillna(0)
    df["min_order_qty"] = df["min_order_qty"].fillna(100).astype(int)
    df["unit_price"] = df["unit_price"].fillna(0)

    df["days_remaining"] = np.where(
        df["avg_daily_consumption"] > 0,
        (df["stock_on_hand"] / df["avg_daily_consumption"]).round(1),
        np.inf,
    )

    df["lead_time_days"] = df["lead_time_days"].fillna(0).astype(int)
    df["threshold"] = df["lead_time_days"] + SAFETY_BUFFER_DAYS
    df["needs_reorder"] = df["data_sufficient"] & (df["days_remaining"] < df["threshold"])

    cover_days = df["lead_time_days"] + SAFETY_BUFFER_DAYS
    df["suggested_qty"] = np.where(
        df["needs_reorder"],
        np.maximum(
            (df["avg_daily_consumption"] * cover_days - df["stock_on_hand"]).apply(
                lambda x: int(np.ceil(max(x, 0)))
            ),
            df["min_order_qty"],
        ),
        0,
    )
    df["suggested_qty"] = df["suggested_qty"].astype(int)
    df["estimated_value"] = (df["suggested_qty"] * df["unit_price"]).round(2)

    return df


def process_skus(
    purchases: pd.DataFrame,
    vendors: pd.DataFrame,
    rm_skus: pd.DataFrame,
    stock_override: pd.DataFrame | None = None,
    pending_pos: dict | None = None,
    approved: bool = False,
) -> list[dict]:
    """Process all RM SKUs and return a list of action dicts.

    SKUs with insufficient data are flagged DATA_INSUFFICIENT — never staged.
    """
    if pending_pos is None:
        pending_pos = {}

    status_df = compute_reorder_status(purchases, vendors, rm_skus, stock_override)

    actions = []
    for _, row in status_df.iterrows():
        sku_id = row["sku_id"]

        if not row["data_sufficient"]:
            missing = []
            if row["avg_daily_consumption"] <= 0:
                missing.append("consumption")
            if row["lead_time_days"] <= 0:
                missing.append("lead_time")
            if row["stock_on_hand"] <= 0 and not row.get("_stock_was_provided", True):
                missing.append("stock")
            actions.append({
                "sku_id": sku_id,
                "sku_name": row["sku_name"],
                "action": "data_insufficient",
                "reason": f"missing: {', '.join(missing) if missing else 'required fields'}",
                "stock_on_hand": int(row["stock_on_hand"]),
                "days_remaining": None,
                "threshold": None,
                "draft_po": None,
            })
            continue

        if not row["needs_reorder"]:
            actions.append({
                "sku_id": sku_id,
                "sku_name": row["sku_name"],
                "action": "no_action",
                "reason": "sufficient_stock",
                "stock_on_hand": int(row["stock_on_hand"]),
                "days_remaining": float(row["days_remaining"]) if np.isfinite(row["days_remaining"]) else None,
                "threshold": int(row["threshold"]),
                "draft_po": None,
            })
            continue

        if sku_id in pending_pos:
            actions.append({
                "sku_id": sku_id,
                "sku_name": row["sku_name"],
                "action": "already_pending",
                "reason": f"PO {pending_pos[sku_id]} already pending",
                "stock_on_hand": int(row["stock_on_hand"]),
                "days_remaining": float(row["days_remaining"]),
                "threshold": int(row["threshold"]),
                "draft_po": None,
            })
            continue

        action_type = "sent" if approved else "staged"
        status = "sent_for_approval" if approved else "staged_pending_approval"

        draft = {
            "sku_id": sku_id,
            "sku_name": row["sku_name"],
            "vendor_id": row["vendor_id"],
            "vendor_name": row["vendor_name"],
            "suggested_qty": int(row["suggested_qty"]),
            "unit_price": float(row["unit_price"]),
            "estimated_value": float(row["estimated_value"]),
            "lead_time_days": int(row["lead_time_days"]),
            "status": status,
        }

        actions.append({
            "sku_id": sku_id,
            "sku_name": row["sku_name"],
            "action": action_type,
            "reason": f"days_remaining={row['days_remaining']:.1f} < threshold={int(row['threshold'])}",
            "stock_on_hand": int(row["stock_on_hand"]),
            "days_remaining": float(row["days_remaining"]),
            "threshold": int(row["threshold"]),
            "draft_po": draft,
        })

    return actions


def run_agent(
    purchases_path: str | Path,
    vendors_path: str | Path,
    rm_skus_path: str | Path,
    output_path: str | Path,
    stock_override: pd.DataFrame | None = None,
    pending_pos: dict | None = None,
    approved: bool = False,
) -> list[dict]:
    """End-to-end runner: load data, process, write action log."""
    logging.basicConfig(level=logging.INFO, format="  %(message)s")

    purchases = pd.read_csv(purchases_path)
    vendors = pd.read_csv(vendors_path)
    rm_skus = pd.read_csv(rm_skus_path)

    actions = process_skus(purchases, vendors, rm_skus, stock_override, pending_pos, approved)

    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    staged = [a for a in actions if a["action"] == "staged"]
    sent = [a for a in actions if a["action"] == "sent"]
    no_action = [a for a in actions if a["action"] == "no_action"]
    pending = [a for a in actions if a["action"] == "already_pending"]
    insufficient = [a for a in actions if a["action"] == "data_insufficient"]

    log = {
        "generated_at": datetime.now().isoformat(),
        "approved": approved,
        "summary": {
            "total_skus": len(actions),
            "reorder_triggered": len(staged) + len(sent),
            "no_action": len(no_action),
            "already_pending": len(pending),
            "data_insufficient": len(insufficient),
        },
        "actions": actions,
    }

    write_json_verified(log, output_path)

    logger.info("Smart Reorder Agent: %d SKUs processed", len(actions))
    logger.info("  Reorder triggered:  %d", len(staged) + len(sent))
    logger.info("  No action needed:   %d", len(no_action))
    logger.info("  Already pending:    %d", len(pending))
    logger.info("  Data insufficient:  %d", len(insufficient))
    logger.info("  Output: %s", output_path)

    return actions
