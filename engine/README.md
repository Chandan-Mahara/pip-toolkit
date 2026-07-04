# engine/ — Layer 2: Normalisation & Ratio Engine

Computes True Economic View adjustments, 21 financial ratios across 3 tiers,
7 profit-leak detection checks, 6 data-quality metrics, and MoM anomaly detection.
All computations are deterministic pandas formulae — no ML, no LLM.

## Quick Start

```bash
# From repo root:
python engine/ratio_engine.py \
  --extractor-dir extractor_output/ \
  --clean-dir datasets/clean/ \
  --output engine_output/ratios.json

# Run tests:
python -m pytest tests/test_ratio_engine.py -v
```

## Input

- **6 extractor output tables** from `extractor_output/` (Layer 1)
- **Supplementary clean CSVs** from `datasets/clean/` (WIP, scrap, emergency flag,
  commodity prices, customer tiers — data not yet in Tally XML extraction)

## Output

`engine_output/ratios.json` containing:

| Section | Contents |
|---|---|
| `true_economic_view` | 4 TEV adjustments (EBITDA proxy, owner salary gap, inventory revaluation, exceptionals gap) |
| `ratios` | 21 ratios: Tier 1 Financial Health (6), Tier 2 Operational Efficiency (11), Tier 3 Strategic Value (4) |
| `leak_detection` | 7 planted leak checks (PL1–PL7), each with value, RAG flag, and annual ₹ impact |
| `data_quality` | 6 DQ metrics (DQ-1 through DQ-6) |
| `anomaly_detection` | All months with >20% MoM change in revenue, purchases, or DSO |
| `summary` | Totals: ratios, leaks detected, anomalies, RED flags, pending benchmarks |

## RAG Flags

- **GREEN/AMBER/RED** — only applied where a benchmark is documented (ground truth thresholds)
- **PENDING_BENCHMARK** — ratio computed but no benchmark available yet (awaits PILIE data)
- No benchmarks are invented. Source is cited for every documented benchmark.

## WIP Benchmark Note

Ground truth specifies 14 days; the PAP deck case study uses 15. Engine uses **14**
(the ground truth value). Discrepancy noted in metadata.

## Dependencies

- Python 3.11+
- pandas (pinned in repo `requirements.txt`)
