# Smart Canteen Food Waste Planner (`Annapurna Ledger` — ML-05)

A zero-cost, open-source ML demand forecasting, inventory reconciliation, and Newsvendor preparation planning web application designed for campus canteens.

## Key Features Implemented
- **Protected Admin Access (`app/auth.py`):** Server-side `bcrypt` password hashing, HTTP-only session cookies, CSRF protection on all mutating endpoints, brute-force attempt locking, one-time `/setup` initialization, and zero public sign-up.
- **Tamil Nadu / South Indian Starter Menu (`app/services/seed_data.py`):** Configurable starter items across Breakfast, Lunch, Snacks, and optional Dinner slots (with Tamil local names, Veg-default / optional Non-Veg toggle, and explicit `ILLUSTRATIVE_STARTER` -> `ADMIN_CONFIRMED` governance).
- **Inventory Reconciliation & Data Quality (`app/services/data_pipeline.py`):** CSV/XLSX upload with row-level validation, immutable raw counts, FR-01 `units_prepared = units_sold + leftover_units + other_movement_units` checks, FR-03 stock-out censoring detection, and NFR-03 unusual closure day marking.
- **Zero-Leakage Forecasting & Uncertainty (`app/services/forecasting.py`):** Strict chronological 80/20 evaluation comparing a `Seasonal/Rolling Baseline` against `Ridge Regression`, `Random Forest`, and `HistGradientBoosting`, conformal `[p10, p50, p90]` uncertainty intervals, censoring-adjusted training targets, and explicit `<14` history baseline fallback.
- **Preparation Optimizer & Three-Policy Simulator (`app/services/optimizer.py`):** Newsvendor critical-ratio recommendations bounded by manager-approved shelf-life and capacity caps (NFR-01 — zero automated food-safety judgments), plus `Conservative`, `Balanced`, and `Service-First` cost simulations (NFR-02).
- **Manager Overrides, Reports & Exports:** Confirm/Edit/Cancel workflow with mandatory reason and persistent override history, CSV & Excel (`.xlsx`) exports, timestamped audit log, and live Acceptance Test Runner (`AT-01`, `AT-02`, `AT-03`).

---

## Dataset Provenance & Limitations
1. **Verified Real-World Public Reference Datasets (`data/external/`):**
   - **URBAN-WASTE Food Tracking Device Dataset:** Zenodo DOI [`10.5281/zenodo.3355300`](https://doi.org/10.5281/zenodo.3355300), License `CC-BY-4.0` (3,321 kitchen rows across 34 kitchens; used for real-world weekday waste/portion benchmarking).
   - **MOFWaste School Canteen Dataset:** Zenodo DOI [`10.5281/zenodo.14999782`](https://doi.org/10.5281/zenodo.14999782), License `CC-BY-4.0` (6 school canteens; kitchen leftovers average 24.7% of biowaste, mean 95.5 g/meal).
2. **Clearly Labelled Synthetic Demo Data (`data/demo/demo_south_indian_canteen.csv`):**
   - 16-week (`112` days, `2,800` rows) `SYNTHETIC_DEMO` South Indian canteen dataset created strictly for reproducible pipeline demonstration—never presented as observed canteen counts.
3. **Observed Spot Counts & Team/Mentor Inputs:**
   - Upload your team's real 2+ days of observed spot counts, 1 surprising demand day, and mentor-assigned cost matrix / holdout CSV via `/data-quality` or `/menu`, and set your Team/Student ID & Mentor Name in `/settings`.

---

## Local Setup & Execution (Zero-Cost)

### 1. Install Dependencies
```bash
python -m venv .venv
# Windows PowerShell:
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. Configure Environment & Admin Account
```bash
copy .env.example .env
```
Edit `.env` to set a strong `SECRET_KEY`. Choose **one** of these initial admin setup options:
- **Recommended (One-Time Setup UI):** Leave `ADMIN_PASSWORD=` blank in `.env` and `ENABLE_DEMO_LOGIN=false`, start the server, and open `http://127.0.0.1:5000/setup` to create your primary admin.
- **CLI Setup:** Run `python run.py --init-admin`.
- **Environment Variable Seed:** Set `ADMIN_USERNAME` and `ADMIN_PASSWORD` in `.env` before first run.
- **Demo-Only Evaluation Mode:** If `ENABLE_DEMO_LOGIN=true` and `DEMO_ADMIN_PASSWORD` is set in `.env`, a clearly flagged `DEMO-ONLY` account (`demo_manager`) is created. **Change or disable this via `ENABLE_DEMO_LOGIN=false` and Settings before deployment.**

### 3. Run Pipeline, Acceptance Tests & Web App
```bash
python scripts/generate_demo_and_eda.py
python scripts/run_acceptance_tests.py
python scripts/generate_pdfs.py
pytest -v
python run.py
```
Open `http://127.0.0.1:5000`.

---

## Free Cloud Deployment Notes
The application requires zero paid APIs or GPUs and runs cleanly with `gunicorn wsgi:app` (see `Procfile`). Free PaaS tiers (such as **Render Web Service Free**, **PythonAnywhere Free**, or **Railway Trial**) can host small Flask + SQLite prototypes, though note that ephemeral free-tier filesystems reset SQLite on redeploy unless mounted to persistent storage or switched to a free managed Postgres URL via `DATABASE_URL`. For zero-cost, persistent institutional demonstrations, local deployment (`python run.py` or `waitress`/`gunicorn`) is fully supported offline.

---

## Deliverables Index
- `SRS.pdf` & `final_report.pdf` (150–200 word abstract + embedded EDA/holdout charts)
- `docs/architecture_and_ui_plan.md`
- `docs/dataset_manifest_and_dictionary.md`
- `docs/issue_and_resolution_log.md`
- `docs/progress_and_rtm.md`
- `docs/demo_plan_3_5_min.md`
- `notebooks/01_canteen_eda_and_modeling.ipynb`
- `data/processed/reconciled_ledger.csv`, `cleaning_log.json`, `model_evaluation_results.json`, `simulator_cost_sheet.csv`, `acceptance_test_evidence.json`
