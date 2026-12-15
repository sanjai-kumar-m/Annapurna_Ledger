# 3–5 Minute Live Demonstration Plan (ML-05)

## Pre-Demo Preparation (30 seconds before presenting)
1. Start local server: `python run.py` (or `gunicorn wsgi:app`).
2. Confirm browser is at `http://127.0.0.1:5000/login` with your primary admin credentials ready.
3. Have `data/demo/observed_spot_counts_template.csv` (or your team's real 2+ days of observed spot counts CSV) ready on desktop for live upload.

## Minute-by-Minute Script

### Minute 0:00 – 0:45 | Admin Security & Provenance Governance
- Show `/login` (highlight no public sign-up, bcrypt hashing, CSRF protection, and demo-mode isolation).
- Sign in to **Operations Overview (`/`)**. Point out the **Data Provenance Banner** clearly distinguishing `SYNTHETIC_DEMO` vs `OBSERVED_SPOT_COUNT` / `CANTEEN_UPLOADED`.
- Filter by **Service Date** and **Meal Slot**, showing live updates to Prepared, Sold, Leftover, Waste Rate %, and the 28-day Chart.js trend.

### Minute 0:45 – 1:45 | South Indian Menu & Data Reconciliation (FR-01, NFR-03)
- Open **South Indian Menu (`/menu`)**: filter by `Breakfast` / `Lunch` / `Snacks`, show Tamil names (`இட்லி`, `காய்கறி பிரியாணி`), edit a unit cost or shortage penalty, and demonstrate confirming `ILLUSTRATIVE_STARTER` items.
- Open **Data & Reconciliation (`/data-quality`)**:
  - Filter Ledger by `DISCREPANCY` (FR-01) to show flagged rows where `prepared != sold + leftover + other` while raw counts remain untouched.
  - Filter Ledger by `CENSORED` (FR-03 / AT-01) to show sold-out items (`leftover = 0`).
  - Demonstrate marking an **Unusual Closure Day** (NFR-03) and logging a live **Observed Spot Count**.

### Minute 1:45 – 2:45 | Forecasting, Uncertainty & AT-02 Event Sensitivity (FR-02, FR-05)
- Open **Demand Forecasting (`/forecasting`)**:
  - Select `Vegetable Biryani (Lunch)` and view the `[p10, p50, p90]` uncertainty ribbon and the **Chronological Holdout Leaderboard** comparing `Seasonal/Rolling Baseline` vs `Ridge`, `Random Forest`, and `HistGradientBoosting`.
  - Toggle **Next-Service Event** from `1 (Campus Event)` to `0 (No Event)` and click **Update Forecast** to demonstrate **AT-02** live.

### Minute 2:45 – 3:45 | Prep Recommendations, Manager Override & 3-Policy Simulator (FR-04, AT-03)
- Open **Prep & Overrides (`/recommendations`)**:
  - Show Newsvendor critical-ratio rationale and safety/capacity bounds (NFR-01).
  - Click **Confirm / Override**, edit a quantity with a manager reason, and show it immediately recorded in **Persistent Override History**.
- Open **What-If Simulator (`/simulator`)**:
  - Adjust the **Shortage Penalty slider** (AT-03) from low to high and watch the three policies (`Conservative`, `Balanced Newsvendor`, `Service-First`) update expected waste cost vs. shortage cost in real time.

### Minute 3:45 – 4:30 | Acceptance Evidence, Exports & Audit Trail
- Open **Reports & Tests (`/reports`)**:
  - Click **Run Acceptance Suite Now** to show `AT-01`, `AT-02`, and `AT-03` passing live with JSON evidence.
  - Export a filtered **Excel (.xlsx)** or **CSV** report.
- Briefly show **Settings & Audit (`/settings`)** to display timestamped security/override logs and zero-cost local/cloud deployment readiness.
