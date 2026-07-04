"""
AR Collections Agent — Message Templates

Tone-matched templates by customer payment history and overdue stage.
Templates are separated from logic for senior consultant review/approval.

Each template has:
- stage: 3, 10, or 30 (days overdue)
- tone: "gentle" (good payers) or "firm" (repeat-late payers)
- channel: "email" or "whatsapp"
- subject: email subject line (email only)
- body: message body with {placeholders}

Placeholders:
  {party_name}      — customer name
  {voucher_number}  — invoice number
  {invoice_amount}  — original invoice amount (INR)
  {open_balance}    — current outstanding balance (INR)
  {days_overdue}    — days past credit terms
  {credit_days}     — agreed credit period
  {due_date}        — payment due date
"""

TEMPLATES: list[dict] = [
    # ── Stage 1: 3 days overdue ──────────────────────────────────────────

    {
        "stage": 3,
        "tone": "gentle",
        "channel": "email",
        "subject": "Payment Reminder — Invoice {voucher_number}",
        "body": (
            "Dear {party_name},\n\n"
            "This is a friendly reminder that invoice {voucher_number} for "
            "INR {open_balance:,.2f} was due on {due_date} and is now "
            "{days_overdue} days past the agreed {credit_days}-day credit period.\n\n"
            "If the payment has already been made, please disregard this message "
            "and share the payment reference for our records.\n\n"
            "Please let us know if you have any queries regarding this invoice.\n\n"
            "Warm regards,\n"
            "Accounts Receivable Team\n"
            "Prakash Engineering Components Pvt Ltd"
        ),
    },
    {
        "stage": 3,
        "tone": "gentle",
        "channel": "whatsapp",
        "body": (
            "Hi {party_name}, this is a gentle reminder that invoice "
            "{voucher_number} (INR {open_balance:,.2f}) is {days_overdue} days "
            "past the {credit_days}-day credit period. If already paid, kindly "
            "share the payment reference. Thank you!"
        ),
    },
    {
        "stage": 3,
        "tone": "firm",
        "channel": "email",
        "subject": "Overdue Payment Notice — Invoice {voucher_number}",
        "body": (
            "Dear {party_name},\n\n"
            "Our records indicate that invoice {voucher_number} for "
            "INR {open_balance:,.2f} was due on {due_date} and remains unpaid "
            "({days_overdue} days past the agreed {credit_days}-day terms).\n\n"
            "We note that previous invoices have also experienced delays. "
            "Kindly arrange payment at the earliest to avoid any impact on "
            "your account terms.\n\n"
            "If the payment has been processed, please share the transaction "
            "reference so we can update our records.\n\n"
            "Regards,\n"
            "Accounts Receivable Team\n"
            "Prakash Engineering Components Pvt Ltd"
        ),
    },
    {
        "stage": 3,
        "tone": "firm",
        "channel": "whatsapp",
        "body": (
            "Dear {party_name}, invoice {voucher_number} (INR {open_balance:,.2f}) "
            "is {days_overdue} days overdue. We notice a pattern of delayed payments "
            "on your account. Kindly arrange payment promptly or share the payment "
            "reference if already settled."
        ),
    },

    # ── Stage 2: 10 days overdue ─────────────────────────────────────────

    {
        "stage": 10,
        "tone": "gentle",
        "channel": "email",
        "subject": "Second Reminder — Invoice {voucher_number} ({days_overdue} days overdue)",
        "body": (
            "Dear {party_name},\n\n"
            "We are following up on our earlier reminder regarding invoice "
            "{voucher_number} for INR {open_balance:,.2f}, now {days_overdue} days "
            "past the agreed {credit_days}-day credit period (due {due_date}).\n\n"
            "We understand that delays can occur and would appreciate an update "
            "on the expected payment date.\n\n"
            "Please feel free to reach out if there are any concerns regarding "
            "this invoice.\n\n"
            "Best regards,\n"
            "Accounts Receivable Team\n"
            "Prakash Engineering Components Pvt Ltd"
        ),
    },
    {
        "stage": 10,
        "tone": "gentle",
        "channel": "whatsapp",
        "body": (
            "Hi {party_name}, following up on invoice {voucher_number} "
            "(INR {open_balance:,.2f}), now {days_overdue} days past the "
            "{credit_days}-day credit terms. Could you share an expected "
            "payment date? Thank you."
        ),
    },
    {
        "stage": 10,
        "tone": "firm",
        "channel": "email",
        "subject": "Urgent: Invoice {voucher_number} — {days_overdue} Days Overdue",
        "body": (
            "Dear {party_name},\n\n"
            "This is our second notice regarding the overdue payment on invoice "
            "{voucher_number} for INR {open_balance:,.2f} (due {due_date}, now "
            "{days_overdue} days past terms).\n\n"
            "Given the recurring delays on your account, we must request "
            "immediate attention to this matter. Continued non-payment may "
            "result in a review of your credit terms.\n\n"
            "Please confirm payment arrangements within 3 business days.\n\n"
            "Regards,\n"
            "Accounts Receivable Team\n"
            "Prakash Engineering Components Pvt Ltd"
        ),
    },
    {
        "stage": 10,
        "tone": "firm",
        "channel": "whatsapp",
        "body": (
            "Dear {party_name}, this is an urgent follow-up on invoice "
            "{voucher_number} (INR {open_balance:,.2f}), now {days_overdue} days "
            "overdue. Given previous delays on your account, please confirm "
            "payment arrangements within 3 business days to avoid a review "
            "of credit terms."
        ),
    },

    # ── Stage 3: 30 days overdue ─────────────────────────────────────────

    {
        "stage": 30,
        "tone": "gentle",
        "channel": "email",
        "subject": "Final Reminder — Invoice {voucher_number} ({days_overdue} days overdue)",
        "body": (
            "Dear {party_name},\n\n"
            "Despite our previous reminders, invoice {voucher_number} for "
            "INR {open_balance:,.2f} remains outstanding — now {days_overdue} days "
            "past the agreed {credit_days}-day terms (due {due_date}).\n\n"
            "We value our business relationship and would like to resolve "
            "this amicably. Please arrange payment or contact us to discuss "
            "a settlement plan.\n\n"
            "If we do not receive payment or a response within 7 days, we may "
            "need to escalate this matter and review your account terms.\n\n"
            "Sincerely,\n"
            "Accounts Receivable Team\n"
            "Prakash Engineering Components Pvt Ltd"
        ),
    },
    {
        "stage": 30,
        "tone": "gentle",
        "channel": "whatsapp",
        "body": (
            "Dear {party_name}, invoice {voucher_number} (INR {open_balance:,.2f}) "
            "is now {days_overdue} days overdue. This is our final reminder. "
            "Please arrange payment or contact us to discuss a plan within "
            "7 days. We value your business and hope to resolve this promptly."
        ),
    },
    {
        "stage": 30,
        "tone": "firm",
        "channel": "email",
        "subject": "Final Notice — Invoice {voucher_number} ({days_overdue} days overdue)",
        "body": (
            "Dear {party_name},\n\n"
            "This is a final notice regarding invoice {voucher_number} for "
            "INR {open_balance:,.2f}, now {days_overdue} days past the agreed "
            "{credit_days}-day credit terms.\n\n"
            "Your account has a history of late payments and this invoice has "
            "been outstanding well beyond acceptable limits. We must now "
            "escalate this matter.\n\n"
            "Unless payment is received or a payment plan agreed within "
            "5 business days, the following actions will be initiated:\n"
            "  - Suspension of further credit on your account\n"
            "  - Escalation to senior management\n\n"
            "Please treat this as a matter of priority.\n\n"
            "Regards,\n"
            "Accounts Receivable Team\n"
            "Prakash Engineering Components Pvt Ltd"
        ),
    },
    {
        "stage": 30,
        "tone": "firm",
        "channel": "whatsapp",
        "body": (
            "FINAL NOTICE — {party_name}, invoice {voucher_number} "
            "(INR {open_balance:,.2f}) is {days_overdue} days overdue. "
            "Given repeated delays, credit suspension and escalation will "
            "begin in 5 business days unless payment or a plan is confirmed. "
            "Contact us immediately."
        ),
    },
]


def get_template(stage: int, tone: str, channel: str) -> dict | None:
    """Look up a template by stage, tone, and channel."""
    for t in TEMPLATES:
        if t["stage"] == stage and t["tone"] == tone and t["channel"] == channel:
            return t
    return None


def render_message(template: dict, context: dict) -> str:
    """Render a template with the given context dict."""
    body = template["body"].format(**context)
    result = {"channel": template["channel"], "body": body}
    if "subject" in template:
        result["subject"] = template["subject"].format(**context)
    return result
