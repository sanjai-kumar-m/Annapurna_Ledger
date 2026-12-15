# Project Progress Checklist & Requirement-to-Test Traceability Matrix (ML-05)

## 1. Workflow Stage Progress Checklist

| Stage | Description | Status | Evidence / Output |
|---|---|---|---|
| 1 | Requirements analysis, architecture & UI/UX design plan | Completed | `docs/architecture_and_ui_plan.md` |
| 2 | Authentic dataset acquisition & source manifest | Completed | `data/external/urban_waste_food_tracking.csv`, `data/external/mofwaste_school_canteens.xlsx`, `docs/dataset_manifest_and_dictionary.md` |
| 3 | Data cleaning, FR-01 reconciliation & FR-03 censoring | Completed | `app/services/data_pipeline.py`, `data/processed/reconciled_ledger.csv`, `data/processed/cleaning_log.json` |
| 4 | EDA with 5 labelled visualizations | Completed | `artifacts/eda/01_*.png` .. `05_*.png` |
| 5 | Zero-leakage preprocessing & feature engineering | Completed | `app/services/forecasting.py` (`prepare_modeling_frame`) |
| 6 | Baseline vs. Candidate ML model development | Completed | `Seasonal/Rolling Baseline`, `Ridge`, `Random Forest`, `HistGradientBoosting` |
| 7 | Chronological evaluation, subset error analysis & uncertainty | Completed | `data/processed/model_evaluation_results.json` |
| 8 | Stock-out censoring uplift & Newsvendor prep decision engine | Completed | `app/services/optimizer.py` |
| 9 | Three-policy cost simulator & sensitivity analysis | Completed | `data/processed/simulator_cost_sheet.csv`, `/simulator` |
| 10 | Protected manager web app with Tamil Nadu menu & overrides | Completed | `app/` (Flask + SQLite + Chart.js UI) |
| 11 | Model serialization & live app integration | Completed | `artifacts/models/demand_forecaster.joblib` |
| 12 | Unit, integration, security & acceptance tests (AT-01..AT-03) | Completed | `tests/*.py`, `data/processed/acceptance_test_evidence.json` |
| 13 | Error detection & resolution log | Completed | `docs/issue_and_resolution_log.md` |
| 14 | Final deliverables (`SRS.pdf`, `final_report.pdf`, `README.md`, deployment) | Completed | `SRS.pdf`, `final_report.pdf`, `README.md`, `Procfile`, `wsgi.py` |

---

## 2. Requirement-to-Test Traceability Matrix

| Requirement ID | Requirement Summary | Implementing Module / Route | Automated Test / Evidence |
|---|---|---|---|
| **FR-01** | Check `prepared = sold + leftover (+ other)` without modifying raw records | `app/services/data_pipeline.py` (`compute_derived_flags`) | `tests/test_reconciliation.py::test_reconciliation_match_and_documented_movement`, `test_reconciliation_discrepancy_and_stockout_censoring` |
| **FR-02** | Seasonal/rolling baseline vs. candidate ML models with chronological split | `app/services/forecasting.py` (`train_and_evaluate_models`) | `tests/test_forecasting_and_censoring.py::test_zero_leakage_lag_and_closure_exclusion` |
| **FR-03** | Safe quantity rules & stock-out censoring detection/adjustment | `app/services/data_pipeline.py`, `app/services/forecasting.py` | `tests/test_forecasting_and_censoring.py::test_at01_censored_demand_exceeds_observed_sold` |
| **FR-04** | Simulate waste & lost-sales costs under three policies | `app/services/optimizer.py` (`simulate_three_policies`) | `tests/test_optimizer_and_simulator.py::test_three_policies_ordered_quantities` |
| **FR-05** | Per-item uncertainty intervals + manager override with reason & history | `app/routes/api.py` (`/api/recommendations/override`) | `tests/test_auth_and_api.py::test_csrf_enforced_and_end_to_end_flows` |
| **NFR-01** | Never ignore food-safety / shelf-life / capacity constraints | `app/services/optimizer.py` (`recommend_preparation_quantity`) | `tests/test_optimizer_and_simulator.py::test_nfr01_capacity_and_perishability_clamp` |
| **NFR-02** | Declare costs, assumptions & horizon for every estimate | `app/services/optimizer.py` (`declared_assumptions`) | `tests/test_optimizer_and_simulator.py`, `/simulator` UI |
| **NFR-03** | Manual correction of unusual closure days without raw mutation | `app/routes/api.py` (`/api/closures`), `data_pipeline.py` | `tests/test_forecasting_and_censoring.py::test_zero_leakage_lag_and_closure_exclusion` |
| **AT-01** | Sold-out best seller not treated as unconstrained demand | `app/services/acceptance.py` | `scripts/run_acceptance_tests.py`, `test_at01_censored_demand_exceeds_observed_sold` |
| **AT-02** | Cancelled event updates forecast & prep recommendation | `app/services/acceptance.py` | `scripts/run_acceptance_tests.py`, `test_at02_event_cancellation_reduces_forecast` |
| **AT-03** | Shortage penalty change shifts quantity & cost trade-off | `app/services/acceptance.py` | `scripts/run_acceptance_tests.py`, `test_at03_shortage_penalty_increases_qty_and_reduces_lost_sales` |
| **SEC-01** | Admin-only auth, bcrypt, CSRF, no public signup | `app/auth.py`, `app/routes/pages.py`, `app/routes/api.py` | `tests/test_auth_and_api.py::test_unauthenticated_endpoints_blocked`, `test_csrf_enforced_and_end_to_end_flows` |
