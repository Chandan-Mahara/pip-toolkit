# Go-Live Kit - Operator Runbook

Stand up the PIP hotel toolkit on a new client in under an hour, with no prior
knowledge of the codebase. Follow this top to bottom.

The toolkit is **file-based and deterministic**: you feed it one Excel workbook, it
produces a diagnostic (leaks, priorities, forecast) plus two client-ready artifacts
(a branded PDF and a one-screen HTML cockpit). No live ERP connection is required.

---

## 0. Prerequisites

- Python **3.12 or 3.13** recommended (runs on 3.10+).
- The client's accounting export as a single **`.xlsx`** workbook.
- ~1 GB free disk, no internet required at run time.

> **Renamed-folder caveat.** If the repo folder was renamed/moved, the old
> `.venv\Scripts\pip.exe` / `pytest.exe` shims can point at a stale path. Always call
> tools **through the interpreter**: `python -m pip ...`, `python -m pytest ...`,
> `python -m hotel_run ...`. This is the single most common source of "it works on my
> machine" failures.

---

## 1. One-time setup (~10 min)

```bash
# from the repo root
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
source .venv/bin/activate

python -m pip install -r requirements.txt

# prove the install works end to end (generates synthetic data, runs the whole
# pipeline + cockpit in a temp dir, checks health, cleans up):
python -m go_live.selfcheck
```

A healthy result ends with:

```
VERDICT: GREEN - the toolkit is installed and working end to end.
```

If it prints **RED**, fix the reported item first (usually a missing package -> re-run
`python -m pip install -r requirements.txt`) before onboarding a client.

Optional deeper confidence check:

```bash
python -B -m pytest -q
```

---

## 2. Onboard a NEW client (~15 min)

1. **Get their Excel export.** One `.xlsx` workbook. Ideal sheets: `ledger`,
   `sales_register`, `purchase_register`, `ar_aging`, `ap_aging`, `banquet_events`,
   `daily_occupancy`, `bookings`. Missing sheets are OK - the tool degrades gracefully.
2. **Put it somewhere accessible**, e.g. `C:\clients\acme\acme_export.xlsx`. Do **not**
   copy it into the repo (client data never lives in the repo - see `SECURITY_DPDP.md`).
3. **Run the pipeline + cockpit in one command:**

   ```bash
   python -m hotel_run --workbook "C:\clients\acme\acme_export.xlsx" --cockpit --out-dir runs_hotel
   ```

4. **Read the one-screen summary** the command prints. Every stage is listed as
   `[ok]`, `[skip]`, or `[ERR]` with a reason. It ends with the run folder path.

### What each output is (inside the run folder `runs_hotel/hotel_<timestamp>/`)

| File | What it is | Give to client? |
|---|---|---|
| `manifest.json` | machine summary: which stages ran/skipped, headline numbers | internal |
| `leaks.json` | every detected leak: metric, value, rupee impact, RAG, evidence IDs | internal |
| `validation.json` | detection vs the answer key (only when the client sheet has one) | internal |
| `dso_priority.csv` | collections work-list: which invoices to chase first, by risk | internal / ops |
| `no_show_priority.csv` | bookings likely to cancel/no-show, by risk tier | internal / ops |
| `demand_forecast.csv` | daily occupancy actual vs forecast | internal / ops |
| `hotel_diagnostic.pdf` | **branded diagnostic report** | **yes - hand to client** |
| `cockpit.html` | **one-screen dashboard** (open by double-clicking; fully offline) | **yes - hand to client** |
| `*.log` | per-model run logs | internal (debug) |

### How to read scope warnings / SKIPs

- **`SCOPE_WARNING ...`** in the console is **expected and healthy** on messy data. It
  means a check couldn't run on a missing column/sheet and was skipped safely - the rest
  still ran.
- **A stage marked `[skip]`** with a reason (e.g. "no daily_occupancy sheet") means that
  input wasn't present; the other stages still produced output.
- **A stage marked `[ERR]`** is caught and recorded, never a crash - note it, but the run
  still completes and writes a manifest.

### What to hand the client

The **`hotel_diagnostic.pdf`** and **`cockpit.html`**. Both are self-contained. The CSVs
and JSON are internal working files for your team.

---

## 3. What "good" looks like

- All five stages `[ok]`.
- `detection`: 8 of 8 checks fired (on a complete workbook).
- `validation`: **8/8 PASS** - but only when the workbook contains a "Hidden Answer Key"
  sheet (the synthetic training set does; real client files usually do not, so you will
  see "not validated" - that is normal, not a failure).
- All three predictive models ran and wrote their CSVs.
- A non-empty PDF and cockpit were produced.

**A partial run is still useful.** If some sheets are missing, you get partial output with
clear scope warnings rather than nothing. Tell the client which inputs would unlock the
skipped panels (e.g. "share a bookings export to enable no-show scoring").

---

## 4. Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `pip`/`pytest` "cannot find path" or wrong version | repo folder was renamed; stale venv shim | use `python -m pip` / `python -m pytest` / `python -m hotel_run` |
| `ModuleNotFoundError` (pandas, sklearn, reportlab...) | deps not installed in the active venv | activate the venv, `python -m pip install -r requirements.txt`, re-run `selfcheck` |
| `ERROR: not an .xlsx workbook` | wrong file type given | export/convert to `.xlsx` |
| `ERROR: could not read workbook ... File is not a zip file` | file is corrupt or still open in Excel | close Excel; re-save/re-export the file |
| stage `[skip]` "no `<sheet>` sheet" | that sheet isn't in the client's export | expected; request the sheet if you need that panel |
| many `SCOPE_WARNING` lines | messy/partial columns | expected on real data; the run still completes |
| `validation: not validated` | client file has no answer-key sheet | normal for real clients; validation only applies to the training set |
| `selfcheck` VERDICT RED | a required package missing or version too old | follow the failed line; reinstall requirements |

---

## 4b. Tuning detection benchmarks (FA-owned)

To change a hotel or shared benchmark/threshold (e.g. the F&B cost benchmark, the
DSO target/RAG bands, the discount approval cap), **edit `config/benchmarks.yaml`
- no code change is needed.** Each entry has a `value:` plus a `status:`
(FA_VALIDATED / PENDING_FA) and a `source:` note. A missing/edited file falls back
to the built-in defaults, so a typo can never crash a run. The manufacturing pack
is not configured here (it stays byte-parity with the validated engine).

## 5. Under-1-hour deployment checklist

- [ ] Python 3.12/3.13 available (`python --version`).
- [ ] venv created and **activated**.
- [ ] `python -m pip install -r requirements.txt` completed cleanly.
- [ ] `python -m go_live.selfcheck` prints **GREEN**.
- [ ] Client `.xlsx` received and stored **outside** the repo.
- [ ] `python -m hotel_run --workbook <file> --cockpit` run; summary reviewed.
- [ ] `hotel_diagnostic.pdf` opens and reads correctly.
- [ ] `cockpit.html` opens (double-click) with all available panels.
- [ ] Scope warnings / skips understood and, if needed, missing inputs requested.
- [ ] Data-privacy sign-off complete (`docs/SECURITY_DPDP.md`).
- [ ] PDF + cockpit handed to the client; internal files retained per policy.
