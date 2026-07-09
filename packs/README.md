# packs/ — domain-pack leak framework

Additive, deterministic leak checks organised as reusable packs. **Does not touch
`engine/ratio_engine.py`** or the 7 manufacturing leaks — it runs alongside them.
Pure pandas, ASCII-only output. This is the canonical home for the hotel checks
(it supersedes the earlier standalone `hotel/` scripts).

## The model: shared + domain

- **`shared/`** — universal checks that apply to almost any business: duplicate
  invoice, duplicate vendor (shared bank account), attendance-payroll mismatch,
  receivables DSO. ~70-80% of leakage detection lives here.
- **`hotel/`** — domain-specific checks: F&B cost ratio, banquet cash shortfall,
  plus column-tolerant GRN cut-off and unauthorized-discount checks (they skip with
  a scope warning if the workbook lacks the needed columns).

`registry.py` maps a domain name to its checks; the shared checks are always
included, and the domain adds its own. So a "domain" is just: shared pack + a
handful of special checks.

## Run

```bash
# Detect only:
python -m packs --domain hotel --workbook path/to/hotel.xlsx

# Detect + reconcile against the workbook's "Hidden Answer Key" sheet
# (exit 0 only if every check passes):
python -m packs --domain hotel --workbook path/to/hotel.xlsx --validate
```

## Add a new domain (e.g. healthcare) in a few checks

1. Create `packs/healthcare/checks.py` with functions that return a `LeakResult`
   (see `base.py` for the contract: id / name / value / metric / annual_impact_inr /
   rag / detected). Reuse the shared checks for free.
2. Register the domain in `registry.py` (shared checks are added automatically).
3. Add `tests/test_packs_healthcare.py` with in-memory fixtures asserting each
   check's `detected` flag and value.

Only build a new domain pack when you have real data and a real use case for it.

## Tests

```bash
python -B -m pytest tests/test_packs_shared.py tests/test_packs_hotel.py -q
```
