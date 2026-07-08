# PIP Toolkit Status

Last updated: 2026-07-08

## Current checkpoint

Deliverable 1 is implemented and tested:

- `narrative/llm_provider.py` now auto-selects only Claude via `ANTHROPIC_API_KEY`.
- OpenAI is never selected in `auto` mode, even when `OPENAI_API_KEY` is present.
- Explicit OpenAI use requires both `LLM_PROVIDER=openai` and `ALLOW_OPENAI_LLM=true`.
- Added `tests/test_llm_provider.py` for provider-resolution compliance.

## Verification

- `.\.venv\Scripts\python.exe -B -m pytest tests\test_llm_provider.py -q`
  passed: 3 tests.
- Full suite command requested: `python -B -m pytest -q`.
  In this shell, `python` is not on PATH and `py` reports no installed Python.
- Full suite via the project venv did run with escalation:
  `.\.venv\Scripts\python.exe -B -m pytest -q`.
  Result: 254 passed, 2 skipped, 7 failed. All 7 failures are in
  `tests/test_report_generator.py` for missing
  `clickright_output/ratios.json`. The repo has `run_clickright.py`, but it
  requires an external `clickright_sample_dataset.xlsx` path that is not present
  in the workspace, so I could not regenerate the fixture from tracked files.

## How to run

```powershell
python -B -m pytest -q
```

If the project virtual environment gives `Access is denied`, use a normal Python
interpreter on PATH or recreate the venv:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -B -m pytest -q
```

## Decisions and assumptions

- `CLAUDE.md` is authoritative for LLM policy.
- All leak and ratio math remains deterministic pandas. `engine/ratio_engine.py`
  has not been changed.
- Existing uncommitted files not touched by this work are user-owned and left as-is.

## Next deliverable

Build the additive `packs/` framework and migrate the hotel leak checks without
touching the manufacturing ratio engine.
