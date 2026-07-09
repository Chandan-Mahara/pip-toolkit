"""
Shared deterministic leak checks reusable across domain packs.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from packs.base import (
    LeakResult,
    evidence_join,
    higher_is_worse_rag,
    require_cols,
    result_rag,
    scope_warning,
    table,
)

COST_OF_CAPITAL = 0.11
DSO_BENCHMARK = 91


@dataclass
class DuplicateInvoiceCheck:
    id: str = "S1"
    name: str = "Duplicate Invoice / Double Payment"

    def run(self, tables: dict[str, pd.DataFrame]) -> LeakResult | None:
        pr = table(tables, "purchase_register", "purchases", "ap_register")
        cols = require_cols(self.id, pr, ("bill_no", "invoice_no", "voucher_number"), ("amount", "base_amount", "invoice_amount"))
        if cols is None:
            return None
        bill_col, amount_col = cols
        counts = pr[bill_col].astype(str).value_counts()
        dups = counts[counts > 1].index.tolist()
        extra = 0.0
        for bill in dups:
            rows = pr[pr[bill_col].astype(str) == str(bill)]
            extra += float(pd.to_numeric(rows[amount_col], errors="coerce").fillna(0).iloc[0]) * (len(rows) - 1)
        return LeakResult(
            id=self.id,
            name=self.name,
            category="Shared Leak",
            value=len(dups),
            metric="Bill numbers paid more than once",
            annual_impact_inr=round(extra, 0),
            rag=result_rag("RED" if dups else "GREEN"),
            detected=bool(dups),
            evidence=evidence_join(dups),
        )


@dataclass
class DuplicateVendorCheck:
    id: str = "S2"
    name: str = "Duplicate Vendor (shared bank account)"

    def run(self, tables: dict[str, pd.DataFrame]) -> LeakResult | None:
        vm = table(tables, "vendor_master", "vendors", "ledger")
        cols = require_cols(self.id, vm, ("vendor_id", "party_id", "ledger_id"), ("bank_account", "bank_ac", "account_number"))
        if cols is None:
            return None
        vendor_col, bank_col = cols
        work = vm.dropna(subset=[bank_col]).copy()
        work[bank_col] = work[bank_col].astype(str).str.strip()
        work = work[work[bank_col] != ""]
        grp = work.groupby(bank_col)[vendor_col].nunique()
        dup_accts = grp[grp > 1].index.tolist()
        dup_vids = work[work[bank_col].isin(dup_accts)][vendor_col].astype(str).tolist()

        at_risk = 0.0
        pr = table(tables, "purchase_register", "purchases", "ap_register")
        if pr is not None:
            vendor_in_pr = next((c for c in ("vendor_id", "party_id", "ledger_id") if c in pr.columns), None)
            amount_col = next((c for c in ("amount", "base_amount", "invoice_amount") if c in pr.columns), None)
            if vendor_in_pr and amount_col and dup_vids:
                at_risk = float(pd.to_numeric(
                    pr[pr[vendor_in_pr].astype(str).isin(dup_vids)][amount_col],
                    errors="coerce",
                ).fillna(0).sum())

        return LeakResult(
            id=self.id,
            name=self.name,
            category="Shared Leak",
            value=len(dup_accts),
            metric="Bank accounts used by more than one vendor",
            annual_impact_inr=round(at_risk, 0),
            rag=result_rag("RED" if dup_accts else "GREEN"),
            detected=bool(dup_accts),
            evidence=evidence_join(dup_vids),
        )


@dataclass
class AttendancePayrollMismatchCheck:
    id: str = "S3"
    name: str = "Attendance-Payroll Mismatch"

    def run(self, tables: dict[str, pd.DataFrame]) -> LeakResult | None:
        emp = table(tables, "employees", "employee_master")
        att = table(tables, "attendance", "attendance_register")
        emp_cols = require_cols(self.id, emp, ("employee_id", "emp_id"), ("monthly_salary", "salary", "gross_salary"))
        att_cols = require_cols(self.id, att, ("employee_id", "emp_id"), ("days_present", "present_days", "attendance_days"))
        if emp_cols is None or att_cols is None:
            return None
        emp_id, salary_col = emp_cols
        att_id, days_col = att_cols
        merged = att.merge(emp[[emp_id, salary_col]], left_on=att_id, right_on=emp_id, how="left")
        days = pd.to_numeric(merged[days_col], errors="coerce").fillna(0)
        flagged = merged[days <= 3].copy()
        impact = float(pd.to_numeric(flagged[salary_col], errors="coerce").fillna(0).sum())
        ids = flagged[att_id].astype(str).tolist()
        return LeakResult(
            id=self.id,
            name=self.name,
            category="Shared Leak",
            value=len(flagged),
            metric="Employee-months paid vs near-zero attendance",
            annual_impact_inr=round(impact, 0),
            rag=result_rag("RED" if len(flagged) else "GREEN"),
            detected=len(flagged) > 0,
            evidence=evidence_join(ids),
        )


@dataclass
class ReceivablesDsoCheck:
    id: str = "S4"
    name: str = "Receivables DSO Excess"
    benchmark_days: int = DSO_BENCHMARK
    cost_of_capital: float = COST_OF_CAPITAL

    def run(self, tables: dict[str, pd.DataFrame]) -> LeakResult | None:
        ar = table(tables, "ar_aging", "receivables", "accounts_receivable")
        sales = table(tables, "sales_register", "sales")
        ar_cols = require_cols(self.id, ar, ("amount", "open_balance", "balance"),)
        sales_cols = require_cols(self.id, sales, ("amount", "base_amount", "revenue"),)
        if ar_cols is None or sales_cols is None:
            return None
        amount_col = ar_cols[0]
        revenue_col = sales_cols[0]

        ar_work = ar.copy()
        sales_work = sales.copy()
        ar_amount = pd.to_numeric(ar_work[amount_col], errors="coerce").fillna(0)

        channel_col = next((c for c in ("channel", "customer_channel", "segment") if c in sales_work.columns), None)
        customer_col = next((c for c in ("customer_id", "party_name", "customer") if c in ar_work.columns and c in sales_work.columns), None)
        if channel_col:
            sales_mask = sales_work[channel_col].astype(str).str.lower().isin(["corporate", "ota"])
            revenue = float(pd.to_numeric(sales_work.loc[sales_mask, revenue_col], errors="coerce").fillna(0).sum())
            if customer_col:
                target_customers = set(sales_work.loc[sales_mask, customer_col].astype(str))
                ar_amount = pd.to_numeric(
                    ar_work[ar_work[customer_col].astype(str).isin(target_customers)][amount_col],
                    errors="coerce",
                ).fillna(0)
            else:
                scope_warning(self.id, "channel found but no shared customer column; using all AR")
        else:
            revenue = float(pd.to_numeric(sales_work[revenue_col], errors="coerce").fillna(0).sum())

        trapped = float(ar_amount.sum())
        if revenue <= 0:
            scope_warning(self.id, "sales revenue is zero; DSO skipped")
            return None
        dso = trapped / revenue * 365
        financing = trapped * self.cost_of_capital
        return LeakResult(
            id=self.id,
            name=self.name,
            category="Shared Leak",
            value=round(dso, 1),
            metric="DSO days",
            benchmark=self.benchmark_days,
            annual_impact_inr=round(financing, 0),
            rag=higher_is_worse_rag(dso, 60, 90),
            detected=dso > 75,
            evidence=f"Rs {trapped:,.0f} trapped",
        )


def shared_checks() -> list:
    return [
        DuplicateInvoiceCheck(),
        DuplicateVendorCheck(),
        AttendancePayrollMismatchCheck(),
        ReceivablesDsoCheck(),
    ]
