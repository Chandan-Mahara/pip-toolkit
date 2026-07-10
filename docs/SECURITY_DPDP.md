# Security & DPDP Sign-off Checklist

A short, mandatory checklist the **engagement lead signs before starting** any client
engagement. It is drawn directly from the hard rules in `CLAUDE.md`. Tick every box; if
any box cannot be ticked, do not begin processing client data until it can.

Client / engagement: ____________________________    Date: ____________

Signed (engagement lead): ____________________________

---

## 1. Client data isolation

- [ ] Client data is processed **only** in the client's own environment or a dedicated
      isolated instance - never in a shared environment.
- [ ] The client workbook is stored **outside the repository** (never copied into the repo
      tree).
- [ ] **No client data is committed to git.** `.gitignore` excludes client workbooks
      (`*.xlsx`), run outputs (`runs_hotel/`, `*_output/`), generated CSVs, and `.env`.
- [ ] Ingestion is **file-based only** (no live ERP/API connection) for the first three
      months of the programme.

## 2. Logs, errors, and PII

- [ ] **No client data in logs.** No PII appears in log files, console output, or error
      messages (the toolkit scrubs PII on the logging path; confirm nothing else prints
      raw client records).
- [ ] Scope warnings and error messages reference **column/sheet names and IDs only**, not
      personal data values.
- [ ] Any exported working files (CSV/JSON) are stored on approved, access-controlled
      storage, not emailed in the clear.

## 3. Secrets and keys

- [ ] **All API keys live in environment variables / a local `.env`** - never hard-coded in
      source.
- [ ] `.env` is **git-ignored** and has never been committed (check history if unsure).
- [ ] The only approved LLM provider is the **Claude API**; using any other provider by
      default is a documented deviation requiring IT Lead + senior consultant sign-off.
- [ ] The narrative/LLM path is optional at runtime and is **not** required to produce the
      deterministic numbers.

## 4. Data deletion (DPDP)

- [ ] A **documented data-deletion step** exists for this engagement: on request or at
      close-out, the client workbook, all run folders, exported CSV/JSON, generated PDFs,
      and any temp files are deleted from all working locations.
- [ ] Deletion owner and timeline are recorded: owner ____________  by ____________.

## 5. Nature of the outputs (set client expectations)

- [ ] The **deterministic figures are the source of truth** - all ratios, leak totals, and
      rupee impacts are computed by pandas formulae (no ML, no LLM in the numbers).
- [ ] The **predictive outputs are advisory work-orders, not accounting numbers.** The
      collections (DSO), no-show, and demand models are a separate, read-only layer; they
      never alter or feed the deterministic figures.
- [ ] Any agent action with an external side effect (email / WhatsApp / PO) requires a
      **human approval step** before it is taken.

---

### Notes / exceptions (attach sign-off for any deviation)

_________________________________________________________________

_________________________________________________________________
