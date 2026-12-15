# Smart Canteen Food Waste Planner (ML-05) — Architecture & UI/UX Design Plan

## 1. Requirements Traceability & System Architecture

The application solves the campus canteen daily preparation planning problem (**ML-05**): predicting next-service demand for individual food items and recommending cost-optimal, shelf-life-safe preparation quantities while transparently distinguishing **verified public reference data**, **clearly labelled synthetic/demo data**, and **manager-uploaded observed records / spot counts**.

### Technology Stack (100% Zero-Cost, Open Source)
- **Backend & Auth:** Python 3.13, Flask 3.1, Flask-Login, SQLAlchemy 2.0, SQLite (`instance/canteen.db`), `bcrypt` password hashing, server-side CSRF tokens.
- **ML & Analytics:** Pandas, NumPy, Scikit-learn (`Ridge`, `RandomForestRegressor`, `HistGradientBoostingRegressor`), SciPy, Joblib, Matplotlib & Seaborn (for reproducible offline reports/EDA plots).
- **Frontend:** Responsive HTML5/CSS3 + Modular Vanilla JS + Chart.js 4.4.7 (MIT, vendored locally in `app/static/vendor/` so charts run 100% offline).
- **Reporting & Deliverables:** ReportLab (`SRS.pdf`, `final_report.pdf`), OpenPyXL (`.xlsx` upload & `.xlsx` report export), Pytest (automated unit, integration, security & acceptance tests).

### Modular Layering
1. **Authentication & Security Layer (`app/auth.py`):** Protected admin-only routes (`@login_required`), no public signup, `.env` or one-time `/setup` admin initialization, brute-force attempt throttling, and server-side CSRF validation on every mutating endpoint.
2. **Data Quality & Ledger Engine (`app/services/data_pipeline.py`):** Immutable raw record storage, CSV/XLSX schema & type validation, FR-01 inventory reconciliation (`units_prepared = units_sold + leftover_units`), FR-03 stock-out censoring detection (`leftover_units == 0` when `units_sold >= 0.98 * units_prepared`), and NFR-03 unusual closure day flagging.
3. **Forecasting & Uncertainty Engine (`app/services/forecasting.py`):** Zero-leakage chronological feature builder (lags, rolling same-weekday/slot stats, event flag, day type, price band, censoring-aware target adjustment), Seasonal/Rolling Baseline vs ML models evaluated on a strict time-ordered holdout split, plus empirical conformal/quantile prediction intervals (`[p10, p50, p90]`).
4. **Decision & Simulation Engine (`app/services/optimizer.py`):** Newsvendor critical-ratio preparation recommendation bounded by manager-approved capacity and shelf-life safety constraints (NFR-01 — zero automated food-safety judgments), plus three-policy cost simulation (`Waste-Min`, `Balanced Newsvendor`, `Service-First`) with declared assumptions (NFR-02).

---

## 2. Visual Direction, Page Structure & Interaction Plan

### Visual Direction: *"Culinary Ledger"*
- **Aesthetic Concept:** A warm, high-contrast operational analytics workspace inspired by modern kitchen prep ledgers and precision SaaS telemetry—distinctive, grounded, and legible on tablets in a busy campus canteen office as well as desktop monitors.
- **Color Palette:**
  - Primary Ink / Sidebar: Deep Curry-Leaf Forest (`#132A21`, `#1B3B2E`)
  - Canvas / Surface: Warm Parchment (`#F7F4EE`) and Crisp Ivory Cards (`#FFFFFF`) with subtle stone borders (`#E4DDD1`)
  - Primary Accent: Turmeric Amber (`#D97706`) & Terracotta (`#B45309`)
  - Semantic Status: Fresh Mint (`#15803D` for reconciled/confirmed), Saffron Warning (`#CA8A04` for stock-out censored / illustrative demo), Crimson Alert (`#B91C1C` for ledger discrepancy / high waste)
- **Typography:** Clean geometric sans (`'Inter', 'Segoe UI', system-ui`) paired with tabular monospace (`'JetBrains Mono', 'Consolas', monospace`) for all quantities, currency (`₹`), RMSE/MAE metrics, and dates.
- **Motion & Feedback:** Restrained 180–240ms cubic-bezier transitions on page/tab switches, card hover elevation, animated KPI count-ups, loading spinners during ML re-training/uploads, and non-blocking toast notifications for every mutation.

### Page Structure & End-to-End Interactions
1. **`/login` & `/setup` (Admin Access):** Single-column split card with server-side validation, password visibility toggle, zero public registration, and explicit demo-mode notice when `ENABLE_DEMO_LOGIN=true`.
2. **`/` Dashboard (Operations Overview):** Top provenance banner (`SYNTHETIC DEMO` vs `OBSERVED DATA` vs `MIXED`), date & meal-slot filter bar, 5 live KPI cards (Prepared, Sold, Leftover, Waste Rate %, Data Quality & Stock-out Alerts), interactive daily demand vs waste Chart.js visualization, and immediate action queue (unconfirmed menu items, pending discrepancies).
3. **`/menu` (Tamil Nadu / South Indian Menu Catalog):** Searchable, slot-filterable table & drawer editor to add, edit, activate/deactivate items, toggle optional Dinner slot & Veg/Non-Veg category, edit unit cost/price/perishability/penalties, and explicitly **Confirm Starter Values** (`ILLUSTRATIVE_STARTER` -> `ADMIN_CONFIRMED`).
4. **`/data-quality` (Upload, Reconciliation & Closure Days):** Drag-and-drop CSV/XLSX uploader with row-level error/warning breakdown, Spot Count quick-entry form (to log genuine 2+ observed days & surprising demand days), FR-01 Reconciliation Ledger filterable by status (`MATCH`, `DISCREPANCY`, `CENSORED`), and NFR-03 Unusual Closure Day marker.
5. **`/forecasting` (Demand Forecasting & Model Comparison):** Item + meal-slot + forecast date/horizon selector, interactive Forecast vs Actual + `[p10, p90]` uncertainty ribbon chart, Baseline vs ML model leaderboard (MAE, RMSE, WAPE, Bias), Stock-out censoring adjustment toggle/indicator, and insufficient-history fallback notice.
6. **`/recommendations` (Prep Quantities & Manager Overrides):** Per-item recommendation table showing Forecast `p50`, Uncertainty Range, Safety/Shelf-life Cap, Suggested Prep Qty, and Rationale. Inline **Confirm / Edit Qty / Cancel** workflow requiring a reason code/note, persisting immediately to the Override History log.
7. **`/simulator` (Three-Policy & What-If Simulator):** Live sliders for Demand Multiplier, Shortage Penalty (`₹/unit`), Waste Cost (`₹/unit`), and Event Toggle (`Scheduled` vs `Cancelled`). Dynamically recalculates and charts Waste Cost, Lost-Sales Cost, and Total Expected Cost across all three policies (`Conservative`, `Balanced Newsvendor`, `Service-First`).
8. **`/reports` (Filterable Reports, Exports & Acceptance Tests):** Date-range, slot, and item filters; live preview table; real **Export CSV** and **Export Excel (.xlsx)** downloads; plus an interactive **Acceptance Test Suite (AT-01, AT-02, AT-03)** runner displaying reproducible backend verification outputs.
9. **`/settings` (Constraints, Team Variant & Audit Trail):** Admin-approved safety limits (max kitchen capacity, zero carryover for perishable cooked items), Team/Student ID & Mentor Variant fields, Password change, and full chronological Audit Trail of logins, uploads, closures, menu confirmations, and overrides.
