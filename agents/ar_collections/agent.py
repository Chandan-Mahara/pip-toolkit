"""
AR Collections Agent — Deterministic trigger logic + human-approval gate.

Processes open invoices from the extractor's ar_aging output (mock Zoho Books feed).
For each overdue invoice, stages reminder messages at 3, 10, and 30 days past
credit terms. Messages are NEVER sent without explicit human approval.

All computations are deterministic — no ML, no LLM.
"""

import json
import logging
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd

from agents.ar_collections.templates import get_template, render_message
from common.safe_io import write_json_verified
from common.pii import mask_pii

logger = logging.getLogger("ar_collections")

OVERDUE_STAGES = [3, 10, 30]

LATE_PAYER_THRESHOLD = 0.40


def _classify_payer(customer_name: str, payment_history: pd.DataFrame | None) -> str:
    """Classify a customer as 'good' or 'repeat-late' based on payment history.
    A customer is 'repeat-late' if >= 40% of their historical invoices were
    paid after the credit period."""
    if payment_history is None or payment_history.empty:
        return "good"

    cust_hist = payment_history[payment_history["party_name"] == customer_name]
    if cust_hist.empty:
        return "good"

    credit_days = cust_hist["credit_days"].iloc[0] if "credit_days" in cust_hist.columns else 30
    late_count = (cust_hist["days_outstanding"] > credit_days).sum()
    total = len(cust_hist)

    if total > 0 and (late_count / total) >= LATE_PAYER_THRESHOLD:
        return "repeat-late"
    return "good"


def _determine_overdue_stage(days_overdue: int) -> int | None:
    """Return the highest triggered stage for the given days overdue, or None."""
    triggered = None
    for stage in OVERDUE_STAGES:
        if days_overdue >= stage:
            triggered = stage
    return triggered


def _build_payment_history(
    ar_aging: pd.DataFrame,
    customers: pd.DataFrame | None,
) -> pd.DataFrame | None:
    """Build a payment history table from paid invoices for payer classification."""
    paid = ar_aging[ar_aging["status"] == "Paid"].copy()
    if paid.empty:
        return None

    if customers is not None:
        credit_map = dict(zip(customers["name"], customers["credit_days"]))
        paid["credit_days"] = paid["party_name"].map(credit_map).fillna(30).astype(int)
    else:
        paid["credit_days"] = 30

    return paid[["party_name", "days_outstanding", "credit_days"]]


def process_invoices(
    ar_aging: pd.DataFrame,
    customers: pd.DataFrame | None = None,
    sent_log: dict | None = None,
    approved: bool = False,
) -> list[dict]:
    """Process open invoices and stage collection messages.

    Args:
        ar_aging: Full AR aging table (Open + Paid invoices).
        customers: Customer master with credit_days and tier.
        sent_log: Dict of {voucher_number: [stages already sent]}.
                  Prevents re-triggering the same stage for an invoice.
        approved: If True, messages are marked as "sent" (mock).
                  If False, messages are "staged" awaiting approval.
                  NOTHING is sent without this flag — hard scope boundary.

    Returns:
        List of action dicts, one per staged/sent message.
    """
    if sent_log is None:
        sent_log = {}

    credit_map = {}
    if customers is not None:
        credit_map = dict(zip(customers["name"], customers["credit_days"]))

    payment_history = _build_payment_history(ar_aging, customers)

    open_invoices = ar_aging[ar_aging["status"] == "Open"].copy()
    actions = []

    for _, inv in open_invoices.iterrows():
        voucher = inv["voucher_number"]
        party = inv["party_name"]
        credit_days = credit_map.get(party, 30)
        days_outstanding = int(inv["days_outstanding"])
        days_overdue = days_outstanding - credit_days

        if days_overdue < OVERDUE_STAGES[0]:
            actions.append({
                "voucher_number": voucher,
                "party_name": party,
                "days_outstanding": days_outstanding,
                "credit_days": credit_days,
                "days_overdue": days_overdue,
                "action": "no_action",
                "reason": "not overdue" if days_overdue < 0 else "overdue < 3 days",
                "stage": None,
                "messages": [],
            })
            continue

        stage = _determine_overdue_stage(days_overdue)
        already_sent = sent_log.get(voucher, [])
        if stage in already_sent:
            actions.append({
                "voucher_number": voucher,
                "party_name": party,
                "days_outstanding": days_outstanding,
                "credit_days": credit_days,
                "days_overdue": days_overdue,
                "action": "already_staged",
                "reason": f"stage {stage} already processed",
                "stage": stage,
                "messages": [],
            })
            continue

        payer_type = _classify_payer(party, payment_history)
        tone = "firm" if payer_type == "repeat-late" else "gentle"

        invoice_date = pd.to_datetime(inv["date"])
        due_date = invoice_date + timedelta(days=credit_days)

        context = {
            "party_name": party,
            "voucher_number": voucher,
            "invoice_amount": float(inv["invoice_amount"]),
            "open_balance": float(inv["open_balance"]),
            "days_overdue": days_overdue,
            "credit_days": credit_days,
            "due_date": due_date.strftime("%d-%b-%Y"),
        }

        messages = []
        for channel in ["email", "whatsapp"]:
            tmpl = get_template(stage, tone, channel)
            if tmpl:
                rendered = render_message(tmpl, context)
                rendered["tone"] = tone
                rendered["stage"] = stage
                rendered["status"] = "sent" if approved else "staged_pending_approval"
                messages.append(rendered)

        action_type = "sent" if approved else "staged"
        actions.append({
            "voucher_number": voucher,
            "party_name": party,
            "days_outstanding": days_outstanding,
            "credit_days": credit_days,
            "days_overdue": days_overdue,
            "action": action_type,
            "reason": f"stage {stage} triggered ({tone} tone, {payer_type} payer)",
            "stage": stage,
            "messages": messages,
        })

        logger.info(
            "Invoice %s | %s | %d days overdue | stage %d | tone: %s | action: %s",
            voucher, mask_pii(party), days_overdue, stage, tone, action_type,
        )

    return actions


def run_agent(
    ar_aging_path: str | Path,
    customers_path: str | Path | None = None,
    sent_log_path: str | Path | None = None,
    output_path: str | Path | None = None,
    approved: bool = False,
) -> list[dict]:
    """Run the AR Collections Agent end-to-end.

    Args:
        ar_aging_path: Path to extractor ar_aging.csv.
        customers_path: Path to customers.csv (for credit days + tier).
        sent_log_path: Path to JSON file tracking previously sent stages.
        output_path: Where to write the action log JSON.
        approved: Human approval flag — must be True to "send".
    """
    logging.basicConfig(level=logging.INFO, format="  %(message)s")

    ar_aging = pd.read_csv(ar_aging_path)
    customers = pd.read_csv(customers_path) if customers_path else None

    sent_log = {}
    if sent_log_path and Path(sent_log_path).exists():
        with open(sent_log_path) as f:
            sent_log = json.load(f)

    logger.info("AR Collections Agent — processing %d invoices (%d open)",
                len(ar_aging), len(ar_aging[ar_aging["status"] == "Open"]))
    logger.info("Approval status: %s", "APPROVED" if approved else "PENDING")

    actions = process_invoices(ar_aging, customers, sent_log, approved)

    staged = [a for a in actions if a["action"] == "staged"]
    sent = [a for a in actions if a["action"] == "sent"]
    skipped = [a for a in actions if a["action"] == "no_action"]
    already = [a for a in actions if a["action"] == "already_staged"]

    logger.info("Results: %d staged, %d sent, %d no_action, %d already_processed",
                len(staged), len(sent), len(skipped), len(already))

    if output_path:
        write_json_verified(actions, output_path)
        logger.info("Action log written + verified: %s", output_path)

    return actions
