"""
Shared deterministic leak checks reusable across domain packs.
"""

from __future__ import annotations

import difflib
import re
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


def _norm_vendor(s) -> str:
    s = re.sub(r"[^a-z0-9 ]", "", str(s).lower())
    return " ".join(sorted(s.split()))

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

        if dup_accts:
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

        # FALLBACK (no shared bank accounts): flag near-identical vendor NAMES - one
        # vendor entered under two spellings (e.g. "Shree Balaji Traders" /
        # "Shri Balaji Trader's"). Runs ONLY when the shared-bank path found nothing,
        # so the synthetic/tested shared-bank result is never altered.
        return self._fuzzy_name_fallback(vm, vendor_col, tables)

    def _fuzzy_name_fallback(self, vm, vendor_col, tables) -> LeakResult:
        name_col = col(vm, "vendor_name") or vendor_col
        names = [str(v).strip() for v in vm[name_col].dropna().tolist() if str(v).strip()]
        uniq = list(dict.fromkeys(names))
        thresh = bench("shared.vendor_name_similarity", 0.90)
        pairs, flagged = [], set()
        for i in range(len(uniq)):
            for j in range(i + 1, len(uniq)):
                a, b = uniq[i], uniq[j]
                if a == b:
                    continue
                ratio = difflib.SequenceMatcher(None, _norm_vendor(a), _norm_vendor(b)).ratio()
                if ratio >= thresh:
                    pairs.append((a, b))
                    flagged.add(a)
                    flagged.add(b)
        at_risk = 0.0
        pr = table(tables, "purchase_register", "purchases", "ap_register")
        if pr is not None and flagged:
            vname = next((c for c in ("vendor_name", "vendor_id", "party_name") if c in pr.columns), None)
            amt = next((c for c in ("amount", "base_amount", "invoice_amount") if c in pr.columns), None)
            if vname and amt:
                at_risk = float(pd.to_numeric(
                    pr[pr[vname].astype(str).str.strip().isin(flagged)][amt],
                    errors="coerce").fillna(0).sum())
        return LeakResult(
            id=self.id,
            name=self.name,
            category="Shared Leak",
            value=len(pairs),
            metric="Near-identical vendor names (possible split vendor)",
            annual_impact_inr=round(at_risk, 0),
            rag=result_rag("RED" if pairs else "GREEN"),
            detected=bool(pairs),
            evidence=evidence_join(sorted(flagged)),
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
            return self._combined_payroll_fallback(tables)
        emp_id, salary_col = emp_cols
        att_id, days_col = att_cols
        merged = att.merge(emp[[emp_id, salary_col]], left_on=att_id, right_on=emp_id, how="left")
        days = pd.to_numeric(merged[days_col], errors="coerce").fillna(0)
        flagged = merged[days <= bench("shared.attendance_near_zero_days", 3)].copy()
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


    def _combined_payroll_fallback(self, tables):
        """FALLBACK for a single combined payroll sheet (days_present + pay in one row),
        used only when separate employees + attendance tables are absent. Flags rows
        paid while attendance is near-zero. The two-table synthetic path is unchanged."""
        pay = table(tables, "payroll", "payroll_summary", "salary_register")
        if pay is None:
            return None
        id_c = col(pay, "employee_id", "emp_id", "employee_name", "name")
        days_c = col(pay, "days_present", "present_days", "attendance_days")
        pay_c = col(pay, "net_paid", "net_pay", "gross", "gross_salary", "salary")
        if not (id_c and days_c and pay_c):
            scope_warning(self.id,
                          "no employees+attendance and no usable combined payroll sheet")
            return None
        days = pd.to_numeric(pay[days_c], errors="coerce").fillna(0)
        paid = pd.to_numeric(pay[pay_c], errors="coerce").fillna(0)
        near = bench("shared.attendance_near_zero_days", 3)
        flagged = pay[(days <= near) & (paid > 0)].copy()
        impact = float(pd.to_numeric(flagged[pay_c], errors="coerce").fillna(0).sum())
        ids = flagged[id_c].astype(str).tolist()
        return LeakResult(
            id=self.id,
            name=self.name,
            category="Shared Leak",
            value=len(flagged),
            metric="Payroll rows: near-zero attendance but paid",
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
        financing = trapped * bench("shared.cost_of_capital", self.cost_of_capital)
        return LeakResult(
            id=self.id,
            name=self.name,
            category="Shared Leak",
            value=round(dso, 1),
            metric="DSO days",
            benchmark=int(bench("shared.dso_benchmark_days", self.benchmark_days)),
            annual_impact_inr=round(financing, 0),
            rag=higher_is_worse_rag(dso, bench("shared.dso_rag_warn_days", 60), bench("shared.dso_rag_bad_days", 90)),
            detected=dso > bench("shared.dso_detect_days", 75),
            evidence=f"Rs {trapped:,.0f} trapped",
        )


def shared_checks() -> list:
    return [
        DuplicateInvoiceCheck(),
        DuplicateVendorCheck(),
        AttendancePayrollMismatchCheck(),
        ReceivablesDsoCheck(),
    ]
