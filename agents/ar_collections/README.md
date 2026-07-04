# AR Collections Agent — Layer 5

Automated accounts receivable collections reminder agent for the PIP toolkit.
Stages payment reminders at 3, 10, and 30 days overdue with tone-matched
messaging based on customer payment history.

## Architecture

```
ar_aging.csv (mock Zoho Books feed)
        ↓
  ┌─────────────┐
  │ agent.py    │ ← deterministic trigger logic (no ML/LLM)
  │             │ ← classifies payer as good / repeat-late
  │             │ ← selects stage (3/10/30) and tone (gentle/firm)
  └─────┬───────┘
        ↓
  ┌─────────────┐
  │ templates.py│ ← email + WhatsApp message templates
  │             │ ← separated for senior consultant review
  └─────┬───────┘
        ↓
  ┌─────────────┐
  │ APPROVAL    │ ← MANDATORY human sign-off before any send
  │ GATE        │ ← approved=False → staged; True → sent (mock)
  └─────┬───────┘
        ↓
  output/action_log.json ← full audit trail
```

## Hard Scope Boundaries

- **No autonomous external actions.** Every message requires human approval.
- **No ML/LLM.** All logic is deterministic Python.
- **No PII in logs.** Action log contains invoice IDs and customer names only.

## Files

| File | Purpose |
|---|---|
| `agent.py` | Core trigger logic + payer classification |
| `templates.py` | Message templates (email + WhatsApp, gentle + firm, 3 stages) |
| `make_blueprint.json` | Make.com scenario blueprint for production deployment |
| `output/action_log.json` | Agent output from last run |

## How to Run

```bash
# Test harness (no approval — stages only)
python -c "
from agents.ar_collections.agent import run_agent
run_agent(
    ar_aging_path='extractor_output/ar_aging.csv',
    customers_path='datasets/clean/customers.csv',
    output_path='agents/ar_collections/output/action_log.json',
    approved=False,
)
"

# Run tests (5-scenario acceptance)
python -m pytest tests/test_ar_collections.py -v
```

## Trigger Logic

| Days Overdue | Stage | Action |
|---|---|---|
| < 3 | — | No action |
| 3–9 | Stage 3 | First reminder |
| 10–29 | Stage 10 | Second reminder |
| ≥ 30 | Stage 30 | Final notice |

"Days overdue" = days_outstanding − credit_days (per customer terms: A=30d, B=45d, C=60d).

## Tone Selection

| Payment History | Tone | Criteria |
|---|---|---|
| Good payer | Gentle | < 40% of historical invoices were late |
| Repeat-late | Firm | ≥ 40% of historical invoices were late |

## Stage Deduplication

A sent_log (JSON or Google Sheets) tracks which invoice+stage combinations have
already been processed. Once a stage fires for an invoice, it never re-triggers.

## Make.com Production Deployment

See `make_blueprint.json` for the full scenario:

1. **Scheduler** → Mon-Fri 9:00 AM IST
2. **Zoho Books** → Fetch overdue invoices
3. **Compute** → Deterministic stage + tone
4. **Filter** → Skip non-overdue or already-sent
5. **Template** → Select message by stage/tone/channel
6. **APPROVAL GATE** → Email to approver; 24h timeout = skip
7. **Send** → Email + WhatsApp (WATI BSP)
8. **Log** → Google Sheets audit trail

## Test Scenarios (Acceptance Criteria)

| ID | Invoice | Days Outstanding | Credit Days | Days Overdue | Expected Stage | Tone | Result |
|---|---|---|---|---|---|---|---|
| A | INV-A | 35 | 30 | 5 | 3 | gentle | Staged |
| B | INV-B | 55 | 45 | 10 | 10 | gentle | Staged |
| C | INV-C | 92 | 60 | 32 | 30 | gentle | Staged |
| D | INV-D | 20 | 30 | -10 | — | — | No action |
| E | INV-E | 73 | 60 | 13 | 10 | firm | Staged |

All 5 scenarios pass. Zero false positives (INV-D correctly skipped).
