"""
Manufacturing domain pack - PL1..PL7 as pack checks.

These MIRROR engine/ratio_engine._leak_detection exactly: same input tables, same
columns, same formulas, same thresholds, same leak-dict shape. The validated engine
is the source of truth; tests/test_manufacturing_parity.py proves these checks produce
identical value / annual_impact_inr / detected numbers.

To guarantee parity (not merely approximate it) we reuse the engine's read-only
helpers `_rag`, `_compute_years`, and the `COST_OF_CAPITAL` constant. We NEVER edit the
engine - if a check disagrees with the engine, the CHECK is wrong.

Column-tolerant like the hotel pack: a missing supplementary table/column emits a scope
warning and returns None instead of crashing.
"""
from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from packs.base import LeakResult, scope_warning, table

# Read-only reuse of the engine's shared leak infrastructure (never edited here).
from engine.ratio_engine import _rag, _compute_years, COST_OF_CAPITAL

CATEGORY = "Leak Detection"


def _have(df: pd.DataFrame | None, cols: tuple[str, ...], check_id: str,
          what: str) -> bool:
    """True if df exists and has all cols; else emit a scope warning and False."""
    if df is None:
        scope_warning(check_id, f"required table absent ({what})")
        return False
    missing = [c for c in cols if c not in df.columns]
    if missing:
        scope_warning(check_id, f"missing column(s): {', '.join(missing)}")
        return False
    return True


@dataclass
class WipExcessFinancingCheck:
    id: str = "PL1"
    name: str = "WIP Excess Financing"

    def run(self, tables: dict) -> LeakResult | None:
        wip = table(tables, "wip_inventory")
        if not _have(wip, ("wip_days", "excess_wip"), self.id, "wip_inventory"):
            return None
        wip_days = float(wip["wip_days"].mean())
        excess_wip = float(wip["excess_wip"].mean())
        financing_cost = excess_wip * COST_OF_CAPITAL
        return LeakResult(
            id=self.id, name=self.name, category=CATEGORY,
            value=round(wip_days, 1), metric="WIP Days (avg)",
            annual_impact_inr=round(financing_cost, 0),
            rag=_rag(wip_days, "wip_days"), detected=wip_days > 25)


@dataclass
class NegativeContributionMarginCheck:
    id: str = "PL2"
    name: str = "Negative Contribution Margin SKUs"

    def run(self, tables: dict) -> LeakResult | None:
        fg = table(tables, "fg_skus")
        if not _have(fg, ("has_negative_cm", "list_price", "std_cost", "sku_id"),
                     self.id, "fg_skus"):
            return None
        years = _compute_years(tables)
        neg_cm = fg[fg["has_negative_cm"] == True].copy()      # noqa: E712 (match engine)
        neg_count = len(neg_cm)
        sr = table(tables, "sales_register")
        sku_details = []
        cm_loss = 0.0
        for _, row in neg_cm.iterrows():
            cm_per_unit = float(row["list_price"] - row["std_cost"])   # negative
            annual_qty = 0.0
            if sr is not None:
                annual_qty = float(sr[sr["sku_id"] == row["sku_id"]]["qty"].sum()) / years
            loss = cm_per_unit * annual_qty
            cm_loss += loss
            sku_details.append({
                "sku_id": row["sku_id"], "price": float(row["list_price"]),
                "cost": float(row["std_cost"]), "cm": round(cm_per_unit, 2),
                "annual_qty": round(annual_qty, 0), "annual_cm_loss": round(loss, 0)})
        annual_cm_loss = abs(cm_loss)
        return LeakResult(
            id=self.id, name=self.name, category=CATEGORY,
            value=neg_count, metric="SKU count with CM < 0",
            annual_impact_inr=round(annual_cm_loss, 0),
            rag=_rag(neg_count, "negative_cm_count"), detected=neg_count > 0,
            extra={"skus": sku_details})


@dataclass
class TierCDsoExcessCheck:
    id: str = "PL3"
    name: str = "Tier-C DSO Excess"

    def run(self, tables: dict) -> LeakResult | None:
        ar_pay = table(tables, "ar_payments")
        cust = table(tables, "customers")
        dso_c = None
        if ar_pay is not None and "customer_tier" in ar_pay.columns:
            tier_c = ar_pay[ar_pay["customer_tier"] == "C"]
            if len(tier_c):
                dso_c = float(tier_c["days_outstanding"].mean())
        elif cust is not None:
            ar_aging = table(tables, "ar_aging")
            if ar_aging is not None:
                cust_tier_map = dict(zip(cust["name"], cust["tier"]))
                ar_t = ar_aging.copy()
                ar_t["tier"] = ar_t["party_name"].map(cust_tier_map)
                tier_c = ar_t[ar_t["tier"] == "C"]
                if len(tier_c):
                    dso_c = float(tier_c["days_outstanding"].mean())
        if dso_c is None or cust is None:
            scope_warning(self.id, "no Tier-C receivables data (ar_payments/customers)")
            return None
        years = _compute_years(tables)
        sr = table(tables, "sales_register")
        tier_c_rev = float(
            sr.merge(cust[cust["tier"] == "C"][["name"]],
                     left_on="party_name", right_on="name", how="inner")["base_amount"].sum()
        ) / years
        excess_days = max(dso_c - 45, 0)
        excess_ar = tier_c_rev * excess_days / 365
        financing = excess_ar * COST_OF_CAPITAL
        return LeakResult(
            id=self.id, name=self.name, category=CATEGORY,
            value=round(dso_c, 1), metric="DSO days (Tier C avg)", benchmark=45,
            annual_impact_inr=round(financing, 0),
            rag=_rag(dso_c, "dso_tier_c"), detected=dso_c > 60)


@dataclass
class VendorOverchargingCheck:
    id: str = "PL4"
    name: str = "Vendor Overcharging"

    def run(self, tables: dict) -> LeakResult | None:
        purch_clean = table(tables, "purchases_clean")
        rm = table(tables, "rm_skus")
        if not _have(purch_clean, ("sku_id", "vendor_id", "unit_price", "amount"),
                     self.id, "purchases_clean"):
            return None
        if not _have(rm, ("sku_id", "commodity_index_price"), self.id, "rm_skus"):
            return None
        years = _compute_years(tables)
        merged = purch_clean.merge(rm[["sku_id", "commodity_index_price"]], on="sku_id")
        merged["price_dev"] = merged["unit_price"] / merged["commodity_index_price"] - 1
        vendor_dev = merged.groupby("vendor_id")["price_dev"].mean()
        worst_vendor = vendor_dev.idxmax()
        worst_dev_pct = float(vendor_dev.max()) * 100
        worst_annual_spend = float(
            purch_clean[purch_clean["vendor_id"] == worst_vendor]["amount"].sum()) / years
        overcharge_annual = worst_annual_spend * float(vendor_dev.max())
        return LeakResult(
            id=self.id, name=self.name, category=CATEGORY,
            value=round(worst_dev_pct, 1),
            metric=f"Price deviation % ({worst_vendor})",
            annual_impact_inr=round(overcharge_annual, 0),
            rag=_rag(worst_dev_pct, "vendor_price_dev_pct"),
            detected=worst_dev_pct > 5.0)


@dataclass
class BlockedItcCheck:
    id: str = "PL5"
    name: str = "Blocked GST Input Tax Credit"

    def run(self, tables: dict) -> LeakResult | None:
        purch_ext = table(tables, "purchase_register")
        if not _have(purch_ext, ("itc_blocked", "base_amount"), self.id,
                     "purchase_register"):
            return None
        years = _compute_years(tables)
        itc_blocked = purch_ext[purch_ext["itc_blocked"] == True]   # noqa: E712
        blocked_annual = float(itc_blocked["base_amount"].sum()) / years * 0.18
        vendors = table(tables, "vendors")
        vendor_count = None
        if vendors is not None and "is_gst_non_filer" in vendors.columns:
            vendor_count = int(vendors["is_gst_non_filer"].sum())
        return LeakResult(
            id=self.id, name=self.name, category=CATEGORY,
            value=round(blocked_annual, 0), metric="Annual blocked ITC (INR)",
            annual_impact_inr=round(blocked_annual, 0),
            rag=_rag(blocked_annual, "blocked_itc_annual"),
            detected=blocked_annual > 200_000,
            extra={"vendor_count": vendor_count})


@dataclass
class EmergencyProcurementCheck:
    id: str = "PL6"
    name: str = "Emergency Procurement Premium"

    def run(self, tables: dict) -> LeakResult | None:
        purch_clean = table(tables, "purchases_clean")
        if not _have(purch_clean, ("is_emergency", "amount"), self.id,
                     "purchases_clean"):
            return None
        years = _compute_years(tables)
        emg = purch_clean[purch_clean["is_emergency"]]
        emg_pct = len(emg) / len(purch_clean) * 100
        emg_premium = float(emg["amount"].sum()) / years * 0.08
        return LeakResult(
            id=self.id, name=self.name, category=CATEGORY,
            value=round(emg_pct, 1), metric="Emergency PO %",
            annual_impact_inr=round(emg_premium, 0),
            rag=_rag(emg_pct, "emergency_pct"), detected=emg_pct > 8.0)


@dataclass
class ExcessScrapCheck:
    id: str = "PL7"
    name: str = "Excess Production Scrap"

    def run(self, tables: dict) -> LeakResult | None:
        scrap = table(tables, "scrap_log")
        if not _have(scrap, ("actual_scrap_pct", "excess_scrap_value"), self.id,
                     "scrap_log"):
            return None
        years = _compute_years(tables)
        scrap_rate = float(scrap["actual_scrap_pct"].mean()) * 100
        excess_annual = float(scrap["excess_scrap_value"].sum()) / years
        return LeakResult(
            id=self.id, name=self.name, category=CATEGORY,
            value=round(scrap_rate, 2), metric="Actual scrap rate %",
            annual_impact_inr=round(excess_annual, 0),
            rag=_rag(scrap_rate, "scrap_rate_pct"), detected=scrap_rate > 2.5)


def manufacturing_checks() -> list:
    return [
        WipExcessFinancingCheck(),
        NegativeContributionMarginCheck(),
        TierCDsoExcessCheck(),
        VendorOverchargingCheck(),
        BlockedItcCheck(),
        EmergencyProcurementCheck(),
        ExcessScrapCheck(),
    ]
