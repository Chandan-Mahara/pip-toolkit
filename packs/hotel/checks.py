"""
Hotel-specific deterministic leak checks.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from packs.config import bench
from packs.base import (
    LeakResult,
    col,
    evidence_join,
    higher_is_worse_rag,
    require_cols,
    result_rag,
    scope_warning,
    table,
)

FNB_BENCHMARK = 0.30
GST_RATE = 0.18


@dataclass
class FnbCostRatioCheck:
    id: str = "H1"
    name: str = "F&B Cost Ratio Excess"

    def run(self, tables: dict[str, pd.DataFrame]) -> LeakResult | None:
        ledger = table(tables, "ledger", "general_ledger")
        cols = require_cols(self.id, ledger, ("account_code", "account"), ("debit",), ("credit",))
        if cols is None:
            return None
        code_col, debit_col, credit_col = cols
        code = ledger[code_col].astype(str).str.strip()
        if "account_name" in ledger.columns:
            name = ledger["account_name"].astype(str).str.lower()
        else:
            name = ledger[code_col].astype(str).str.lower()
        debit = pd.to_numeric(ledger[debit_col], errors="coerce").fillna(0)
        credit = pd.to_numeric(ledger[credit_col], errors="coerce").fillna(0)

        if "account_code" in ledger.columns:
            # canonical: match F&B by account code (synthetic path - unchanged)
            cost_mask = (code == "5001") | name.str.contains("f&b cost|food cost", regex=True)
            rev_mask = code.isin(["4002", "4003"]) | name.str.contains("restaurant rev|banquet rev", regex=True)
        else:
            # FALLBACK: no account codes -> match F&B by account NAME (e.g. a real GL with
            # "Purchases - F&B" / "F&B Sales"). Fires only when codes are absent.
            fnb = name.str.contains("f&b", regex=False) | name.str.contains("food", regex=False)
            cost_mask = fnb & (name.str.contains("purchase", regex=False)
                               | name.str.contains("cost", regex=False)
                               | name.str.contains("expense", regex=False))
            revkw = (fnb | name.str.contains("restaurant", regex=False)
                     | name.str.contains("banquet", regex=False))
            rev_mask = revkw & (name.str.contains("sale", regex=False)
                                | name.str.contains("revenue", regex=False)
                                | name.str.contains("income", regex=False))
        fnb_cost = float((debit[cost_mask] - credit[cost_mask]).sum())
        fnb_rev_net = float((credit[rev_mask] - debit[rev_mask]).sum())
        fnb_rev_gross = fnb_rev_net * (1 + bench("hotel.gst_rate", GST_RATE))
        if fnb_rev_gross <= 0 or fnb_cost <= 0:
            scope_warning(self.id, "F&B cost or revenue is zero; ratio skipped")
            return None

        ratio = fnb_cost / fnb_rev_gross
        fnb_benchmark = bench("hotel.fnb_benchmark_ratio", FNB_BENCHMARK)
        excess = max(ratio - fnb_benchmark, 0) * fnb_rev_gross
        return LeakResult(
            id=self.id,
            name=self.name,
            category="Hotel Leak",
            value=round(ratio * 100, 1),
            metric="F&B cost as % of GST-inclusive F&B revenue",
            benchmark=fnb_benchmark * 100,
            annual_impact_inr=round(excess, 0),
            rag=higher_is_worse_rag(ratio * 100, bench("hotel.fnb_rag_warn_pct", 35), bench("hotel.fnb_rag_bad_pct", 40)),
            detected=ratio > bench("hotel.fnb_detect_ratio", 0.35),
            extra={"note": "GST-inclusive F&B revenue convention; net-vs-gross is an FA choice."},
        )


@dataclass
class BanquetCashShortfallCheck:
    id: str = "H2"
    name: str = "Banquet Cash Not Fully Recorded"

    def run(self, tables: dict[str, pd.DataFrame]) -> LeakResult | None:
        bq = table(tables, "banquet_events", "banquets")
        cols = require_cols(
            self.id,
            bq,
            ("event_id", "booking_id"),
            ("billed_amount", "bill_amount"),
            ("revenue_posted", "posted_revenue", "cash_recorded"),
        )
        if cols is None:
            return None
        event_col, billed_col, posted_col = cols
        billed = pd.to_numeric(bq[billed_col], errors="coerce").fillna(0)
        posted = pd.to_numeric(bq[posted_col], errors="coerce").fillna(0)
        short = bq[billed > posted + bench("hotel.banquet_tolerance_inr", 1)].copy()
        impact = float((billed.loc[short.index] - posted.loc[short.index]).sum())
        return LeakResult(
            id=self.id,
            name=self.name,
            category="Hotel Leak",
            value=len(short),
            metric="Events billed above revenue posted",
            annual_impact_inr=round(impact, 0),
            rag=result_rag("RED" if len(short) else "GREEN"),
            detected=len(short) > 0,
            evidence=evidence_join(short[event_col].astype(str).tolist()),
        )


@dataclass
class GrnCutoffCheck:
    id: str = "H3"
    name: str = "GRN Cutoff Mismatch"

    def run(self, tables: dict[str, pd.DataFrame]) -> LeakResult | None:
        grn = table(tables, "grn_register", "purchase_register", "goods_receipt")
        cols = require_cols(
            self.id,
            grn,
            ("bill_no", "invoice_no", "voucher_number", "grn_id"),
            ("invoice_date", "bill_date", "voucher_date"),
            ("grn_date", "receipt_date", "goods_received_date"),
            ("amount", "base_amount", "invoice_amount"),
        )
        if cols is None:
            return None
        id_col, inv_date_col, grn_date_col, amount_col = cols
        inv_date = pd.to_datetime(grn[inv_date_col], errors="coerce")
        grn_date = pd.to_datetime(grn[grn_date_col], errors="coerce")
        amount = pd.to_numeric(grn[amount_col], errors="coerce").fillna(0)
        flagged = grn[inv_date < grn_date].copy()
        impact = float(amount.loc[flagged.index].sum())
        return LeakResult(
            id=self.id,
            name=self.name,
            category="Hotel Leak",
            value=len(flagged),
            metric="Invoices dated before goods receipt",
            annual_impact_inr=round(impact, 0),
            rag=result_rag("RED" if len(flagged) else "GREEN"),
            detected=len(flagged) > 0,
            evidence=evidence_join(flagged[id_col].astype(str).tolist()),
        )


@dataclass
class UnauthorizedDiscountCheck:
    id: str = "H4"
    name: str = "Unauthorized Discount Leakage"

    def run(self, tables: dict[str, pd.DataFrame]) -> LeakResult | None:
        sales = table(tables, "sales_register", "folios", "room_sales")
        cols = require_cols(
            self.id,
            sales,
            ("invoice_id", "bill_no", "voucher_number", "folio_id"),
            ("amount", "base_amount", "gross_amount", "room_revenue"),
            ("discount_pct", "discount_percent", "discount_rate"),
        )
        if cols is None:
            return self._absolute_discount_fallback(sales)
        id_col, amount_col, discount_col = cols
        amount = pd.to_numeric(sales[amount_col], errors="coerce").fillna(0)
        discount = pd.to_numeric(sales[discount_col], errors="coerce").fillna(0)

        approved_col = next((c for c in ("approved_discount_pct", "authorized_discount_pct") if c in sales.columns), None)
        status_col = next((c for c in ("approval_status", "approved", "authorization_status") if c in sales.columns), None)
        if approved_col:
            approved = pd.to_numeric(sales[approved_col], errors="coerce").fillna(0)
            excess_pct = (discount - approved).clip(lower=0)
            flagged = sales[excess_pct > 0].copy()
            impact = float((amount.loc[flagged.index] * excess_pct.loc[flagged.index] / 100.0).sum())
        elif status_col:
            status = sales[status_col].astype(str).str.lower()
            flagged = sales[(discount > 0) & ~status.isin(["approved", "yes", "true", "1"])].copy()
            impact = float((amount.loc[flagged.index] * discount.loc[flagged.index] / 100.0).sum())
        else:
            cap = bench("hotel.discount_approval_cap_pct", None)
            if cap is None:
                scope_warning(self.id, "missing approved discount or approval status column")
                return None
            excess_pct = (discount - cap).clip(lower=0)
            flagged = sales[excess_pct > 0].copy()
            impact = float((amount.loc[flagged.index] * excess_pct.loc[flagged.index] / 100.0).sum())

        return LeakResult(
            id=self.id,
            name=self.name,
            category="Hotel Leak",
            value=len(flagged),
            metric="Bills with discounts above approval",
            annual_impact_inr=round(impact, 0),
            rag=result_rag("RED" if len(flagged) else "GREEN"),
            detected=len(flagged) > 0,
            evidence=evidence_join(flagged[id_col].astype(str).tolist()),
        )



    def _absolute_discount_fallback(self, sales):
        """FALLBACK when there is no discount_pct column: flag outsized ABSOLUTE-Rs
        discounts (a large share of the gross room charge) with no approval reference.
        Runs only when the canonical discount_pct path is unavailable, so the synthetic
        pct+approval result is untouched."""
        if sales is None:
            return None
        id_c = col(sales, "invoice_id", "bill_no", "voucher_number", "folio_id")
        disc_c = col(sales, "discount_amount", "discount", "discount_rs")
        gross_c = col(sales, "room_charge", "rate", "gross_amount", "amount", "room_revenue")
        if not (id_c and disc_c and gross_c):
            scope_warning(self.id, "no discount_pct and no absolute-discount columns")
            return None
        disc = pd.to_numeric(sales[disc_c], errors="coerce").fillna(0)
        gross = pd.to_numeric(sales[gross_c], errors="coerce").fillna(0)
        nights_c = col(sales, "room_nights", "nights")
        if nights_c is not None:
            nights = pd.to_numeric(sales[nights_c], errors="coerce").fillna(1)
            gross = gross * nights.where(nights > 0, 1)
        share = disc / gross.where(gross > 0)
        thresh = bench("hotel.discount_share_threshold", 0.30)
        flagged = sales[(share > thresh) & (disc > 0)].copy()
        impact = float(disc.loc[flagged.index].sum())
        return LeakResult(
            id=self.id,
            name=self.name,
            category="Hotel Leak",
            value=len(flagged),
            metric="Bills with outsized unapproved discount (share of room charge)",
            annual_impact_inr=round(impact, 0),
            rag=result_rag("RED" if len(flagged) else "GREEN"),
            detected=len(flagged) > 0,
            evidence=evidence_join(flagged[id_c].astype(str).tolist()),
        )


@dataclass
class ChronicLatePayerCheck:
    """H5 - names the individual customers who are chronically overdue (attributes S4's
    aggregate DSO excess). HOTEL-ONLY on purpose: it must never run on the manufacturing
    domain, whose 7-leak count is a locked parity contract. Returns None when nothing is
    flagged - that is what keeps the synthetic hotel at 8/8 (the synthetic training data is
    deliberately DSO-heavy, so the default margin is conservative)."""
    id: str = "H5"
    name: str = "Chronic Late Payer (per-customer)"

    _NAME = ("party_name", "customer_name", "customer", "guest_name", "guest",
             "party", "debtor_name", "name")
    _DAYS = ("days_outstanding", "days_overdue", "overdue_days", "ageing_days",
             "aging_days", "age_days", "days")
    _AMT = ("amount", "open_balance", "outstanding", "balance", "invoice_amount")

    def run(self, tables: dict[str, pd.DataFrame]) -> LeakResult | None:
        benchmark = bench("shared.dso_benchmark_days", 91)
        margin = bench("hotel.chronic_payer_days_over_benchmark", 200)
        threshold = benchmark + margin
        coc = bench("shared.cost_of_capital", 0.11)

        ar = table(tables, "ar_aging", "debtors_ageing", "receivables",
                   "accounts_receivable")
        if ar is not None:
            name_c = col(ar, *self._NAME)
            days_c = col(ar, *self._DAYS)
            amt_c = col(ar, *self._AMT)
            if name_c and days_c and amt_c:
                return self._flag(ar, name_c, days_c, amt_c, threshold, coc)
            # ar_aging is present but unusable -> per the strict order, do NOT fall to sales
            scope_warning(self.id,
                          "ar_aging present but missing name/overdue-days/amount column")
            return None

        # FALLBACK: no ar_aging -> per-customer average days-to-pay from sales_register
        sales = table(tables, "sales_register", "sales", "folios")
        if sales is not None:
            name_c = col(sales, *self._NAME)
            pay_c = col(sales, "payment_date", "paid_date", "receipt_date")
            inv_c = col(sales, "invoice_date", "date", "bill_date")
            amt_c = col(sales, "amount", "base_amount", "gross_amount", "room_revenue")
            if name_c and pay_c and inv_c and amt_c:
                d = sales.copy()
                paid = pd.to_datetime(d[pay_c], errors="coerce")
                inv = pd.to_datetime(d[inv_c], errors="coerce")
                d = d.assign(_days=(paid - inv).dt.days).dropna(subset=["_days"])
                return self._flag(d, name_c, "_days", amt_c, threshold, coc,
                                  trapped_scale=True)

        scope_warning(self.id, "no ar_aging overdue data and no sales payment dates")
        return None

    def _flag(self, df, name_c, days_c, amt_c, threshold, coc, trapped_scale=False):
        d = df.copy()
        d["_days"] = pd.to_numeric(d[days_c], errors="coerce")
        d["_amt"] = pd.to_numeric(d[amt_c], errors="coerce").fillna(0)
        d["_name"] = d[name_c].astype(str).str.strip()
        d = d[(d["_name"] != "") & d["_days"].notna()]
        if d.empty:
            return None
        g = d.groupby("_name").agg(mean_days=("_days", "mean"),
                                   trapped=("_amt", "sum")).reset_index()
        if trapped_scale:
            # sales-derived: approximate trapped capital = revenue * avg days / 365
            g["trapped"] = g["trapped"] * g["mean_days"].clip(lower=0) / 365.0
        flagged = g[(g["mean_days"] > threshold) & (g["trapped"] > 0)]             .sort_values("trapped", ascending=False)
        if flagged.empty:
            return None
        impact = float((flagged["trapped"] * coc).sum())
        worst_days = float(flagged["mean_days"].max())
        top = flagged.head(5)
        evidence = "; ".join(
            f"{r['_name']}: Rs {r['trapped']:,.0f} @ {r['mean_days']:.0f}d"
            for _, r in top.iterrows())
        return LeakResult(
            id=self.id,
            name=self.name,
            category="Hotel Leak",
            value=round(worst_days, 1),
            metric="Chronic late payers over DSO benchmark",
            benchmark=round(threshold, 0),
            annual_impact_inr=round(impact, 0),
            rag=result_rag("RED"),
            detected=True,
            evidence=evidence,
        )


def hotel_checks() -> list:
    return [
        FnbCostRatioCheck(),
        BanquetCashShortfallCheck(),
        GrnCutoffCheck(),
        UnauthorizedDiscountCheck(),
        ChronicLatePayerCheck(),
    ]
