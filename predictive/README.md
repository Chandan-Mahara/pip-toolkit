# predictive/ - the forecasting layer (Phase 2)

A SEPARATE, read-only predictive layer that moves the toolkit from "what is wrong
now" (detection) to "what is likely next" (prediction). It outputs probabilistic
risk tags for operational teams and **never alters, feeds, or recomputes any number
the deterministic engine produces.** The deterministic leak figures remain the sole
source of truth; predictions sit on top as work-orders.

Unlike the detection layers, this layer MAY use ML (scikit-learn) — that is the whole
point of Phase 2. The ML lives only here; the ratio engine and packs stay ML-free.

## Phase A (built): dso_risk
Collection-delay risk. Trains on settled invoices (`sales_register.payment_date` /
`days_to_pay` label), scores open/new invoices, and outputs a ranked "collect these
first" list with actions. Extends the deterministic Corp/OTA DSO leak.

Run:
    python -m predictive.dso_risk --workbook path/to/hotel_dataset.xlsx

Requires the dataset to carry `payment_date` + `days_to_pay` on sales_register
(added by the generator). Needs scikit-learn:  pip install scikit-learn

## Phase B (built): demand_forecast
Daily occupancy forecast. Explainable seasonal model (calendar features + linear
trend, Ridge) trained on the `daily_occupancy` history; backtests on held-out months
and exports a CSV (actual vs forecast + a 30-day forward forecast). A new anticipatory
capability. Prophet / StatsForecast are the documented upgrade for probabilistic bands.

Run:
    python -m predictive.demand_forecast --workbook path/to/hotel_dataset.xlsx --out demand_forecast.csv

Needs the `daily_occupancy` sheet (added by the generator) + scikit-learn.

## Roadmap (remaining — all data-gated)
- Banquet-shortfall risk, F&B cost-ratio escalation: need event_type/pax/
  advance_collected + daily cover counts. Also very few rows -> likely rules, not models.
- Cancellation / no-show: needs a booking-level PMS feed.
