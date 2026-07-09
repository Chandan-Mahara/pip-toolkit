# Hotel domain pack

Standalone, deterministic leak checks for a hotel digital-twin workbook.
Sits alongside the core engine (no changes to `engine/ratio_engine.py`).

- `hotel_leaks.py`   — 6 hotel checks (F&B ratio, Corp/OTA DSO, duplicate
  vendor, duplicate invoice, attendance-payroll, banquet cash). Pure pandas.
- `validate_hotel.py` — reconciles the detector against the workbook's
  "Hidden Answer Key" and prints PASS/FAIL per check (exit 0 = all pass).

## Run (from the project root)
    python hotel/hotel_leaks.py    "path/to/hotel.xlsx"
    python hotel/validate_hotel.py "path/to/hotel.xlsx"
