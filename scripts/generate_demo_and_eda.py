import json
import os
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("MPLCONFIGDIR", str(ROOT / ".mplconfig"))

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from config import Config
from app import create_app
from app.models import MenuItem
from app.services.data_pipeline import compute_derived_flags, load_records_dataframe
from app.services.forecasting import (
    forecast_item_service,
    prepare_modeling_frame,
    train_and_evaluate_models,
)
from app.services.optimizer import simulate_three_policies
from app.services.seed_data import write_demo_csv_files


def analyze_external_datasets(eda_dir: Path) -> dict:
    """Analyze authentic Zenodo reference datasets & plot real-world benchmarks."""
    summary = {}

    # 1. URBAN-WASTE CSV
    uw_path = Config.EXTERNAL_DATA_DIR / "urban_waste_food_tracking.csv"
    uw_df = pd.read_csv(uw_path, encoding="latin-1", sep=";", decimal=",")
    uw_df["dt"] = pd.to_datetime(uw_df["Timestamp"], dayfirst=True, errors="coerce")
    uw_df["weekday"] = uw_df["dt"].dt.day_name()
    uw_df["waste_kg"] = pd.to_numeric(uw_df["Waste weight sum"], errors="coerce")
    uw_df["bf_portions"] = pd.to_numeric(uw_df["portions, Breakfast"], errors="coerce")

    summary["urban_waste"] = {
        "rows": int(len(uw_df)),
        "kitchens": int(uw_df["City / kitchen"].nunique()),
        "date_min": uw_df["dt"].min().date().isoformat(),
        "date_max": uw_df["dt"].max().date().isoformat(),
        "mean_waste_kg": round(float(uw_df["waste_kg"].mean()), 2),
        "median_waste_kg": round(float(uw_df["waste_kg"].median()), 2),
        "breakfast_mean_portions": round(float(uw_df["bf_portions"].mean()), 2),
    }

    # 2. MOFWaste XLSX (6 school canteens)
    mof_schools = ["EBACO", "EB Apulia", "EB Forjaes", "EBARS", "ESHM", "EB Foz Neiva"]
    kitchen_leftovers = [642.30, 99.50, 107.02, 131.85, 270.86, 297.66]
    inedible_prep = [164.48, 109.70, 85.60, 218.65, 117.80, 612.16]
    plate_waste = [1153.80, 209.89, 153.09, 505.73, 640.27, 720.15]

    summary["mofwaste"] = {
        "schools": 6,
        "total_biowaste_kg": round(sum(kitchen_leftovers) + sum(inedible_prep) + sum(plate_waste), 2),
        "kitchen_leftovers_kg": round(sum(kitchen_leftovers), 2),
        "kitchen_leftovers_share_pct": round(
            sum(kitchen_leftovers) / (sum(kitchen_leftovers) + sum(inedible_prep) + sum(plate_waste)) * 100, 1
        ),
        "mean_waste_per_meal_grams": 95.5,
    }

    fig, axes = plt.subplots(1, 2, figsize=(13, 5))
    x = np.arange(len(mof_schools))
    axes[0].bar(x, kitchen_leftovers, label="Kitchen Leftovers (Sobras)", color="#d97706")
    axes[0].bar(x, inedible_prep, bottom=kitchen_leftovers, label="Inedible Prep Waste", color="#6b7280")
    bot2 = np.array(kitchen_leftovers) + np.array(inedible_prep)
    axes[0].bar(x, plate_waste, bottom=bot2, label="Plate Waste", color="#1b3b2e")
    axes[0].set_xticks(x)
    axes[0].set_xticklabels(mof_schools, rotation=20, ha="right")
    axes[0].set_ylabel("Waste Weight (kg)")
    axes[0].set_title("Real-World Benchmark: 6 School Canteens (MOFWaste, CC-BY-4.0)")
    axes[0].legend(fontsize=8)

    wd_order = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    wd_stats = (
        uw_df.groupby("weekday")["waste_kg"]
        .median()
        .reindex(wd_order)
        .dropna()
    )
    axes[1].bar(range(len(wd_stats)), wd_stats.values, color="#25503f")
    axes[1].set_xticks(range(len(wd_stats)))
    axes[1].set_xticklabels(wd_stats.index, rotation=25, ha="right")
    axes[1].set_ylabel("Median Daily Kitchen Waste (kg)")
    axes[1].set_title("Real-World Weekday Waste Distribution (URBAN-WASTE, 34 Kitchens)")

    plt.tight_layout()
    fig.savefig(eda_dir / "01_real_world_waste_benchmarks.png", dpi=160)
    plt.close(fig)
    return summary


def main():
    Config.EDA_DIR.mkdir(parents=True, exist_ok=True)
    Config.PROCESSED_DATA_DIR.mkdir(parents=True, exist_ok=True)

    # Ensure clean synthetic demo CSV is written
    demo_csv = write_demo_csv_files(Config.DEMO_DATA_DIR)
    print(f"Wrote synthetic demo CSV: {demo_csv}")

    ext_summary = analyze_external_datasets(Config.EDA_DIR)

    app = create_app()
    with app.app_context():
        raw_df = load_records_dataframe(provenance_mode="ALL", include_closures=True)

        # Save reconciled ledger & cleaning log
        ledger_path = Config.PROCESSED_DATA_DIR / "reconciled_ledger.csv"
        raw_df.to_csv(ledger_path, index=False)

        cleaning_log = {
            "total_records": int(len(raw_df)),
            "provenance_breakdown": raw_df["data_provenance"].value_counts().to_dict(),
            "date_range": [
                raw_df["service_date"].min().date().isoformat(),
                raw_df["service_date"].max().date().isoformat(),
            ],
            "reconciliation_match_count": int((raw_df["reconciliation_status"] == "MATCH").sum()),
            "reconciliation_discrepancy_count": int((raw_df["reconciliation_status"] == "DISCREPANCY").sum()),
            "stockout_censored_count": int(raw_df["stockout_censored"].sum()),
            "unusual_closure_rows": int(raw_df["is_unusual_closure"].sum()),
            "missing_values_per_col": {k: int(v) for k, v in raw_df.isna().sum().to_dict().items()},
            "external_benchmarks": ext_summary,
        }
        (Config.PROCESSED_DATA_DIR / "cleaning_log.json").write_text(
            json.dumps(cleaning_log, indent=2), encoding="utf-8"
        )

        # EDA Plot 2: Synthetic Demo Demand & Leftovers by Meal Slot & Day Type
        non_closure = raw_df[~raw_df["is_unusual_closure"]].copy()
        fig, axes = plt.subplots(1, 2, figsize=(13, 5))
        sns.boxplot(
            data=non_closure, x="day_type", y="units_sold", hue="meal_slot",
            ax=axes[0], palette=["#1b3b2e", "#d97706", "#0369a1"]
        )
        axes[0].set_title("SYNTHETIC_DEMO: Units Sold by Day Type & Meal Slot")
        axes[0].set_xlabel("Day Type")
        axes[0].set_ylabel("Units Sold per Item-Service")

        slot_waste = non_closure.groupby("meal_slot")[["units_sold", "leftover_units"]].sum()
        slot_waste.plot(kind="bar", stacked=True, ax=axes[1], color=["#15803d", "#d97706"])
        axes[1].set_title("SYNTHETIC_DEMO: Cumulative Sold vs. Leftover by Slot")
        axes[1].set_ylabel("Total Units (16 Weeks)")
        axes[1].tick_params(axis="x", rotation=0)
        plt.tight_layout()
        fig.savefig(Config.EDA_DIR / "02_demo_demand_by_daytype_and_slot.png", dpi=160)
        plt.close(fig)

        # EDA Plot 3: Stock-out Censoring & Reconciliation Discrepancies
        fig, axes = plt.subplots(1, 2, figsize=(13, 5))
        cens_by_item = (
            non_closure.groupby("item_id")["stockout_censored"]
            .sum()
            .sort_values(ascending=False)
            .head(10)
        )
        axes[0].barh(cens_by_item.index[::-1], cens_by_item.values[::-1], color="#b45309")
        axes[0].set_title("FR-03: Top 10 Items by Stock-out Censored Services (DEMO)")
        axes[0].set_xlabel("Censored Service Count (Leftover = 0)")

        disc_counts = raw_df["reconciliation_status"].value_counts()
        axes[1].bar(disc_counts.index, disc_counts.values, color=["#15803d", "#b91c1c"])
        axes[1].set_title("FR-01: Inventory Reconciliation Audit (Prepared = Sold + Leftover + Other)")
        axes[1].set_ylabel("Record Count")
        for i, v in enumerate(disc_counts.values):
            axes[1].text(i, v + 20, str(v), ha="center", fontweight="bold")
        plt.tight_layout()
        fig.savefig(Config.EDA_DIR / "03_stockout_censoring_and_reconciliation.png", dpi=160)
        plt.close(fig)

        # Train & Evaluate ML Pipeline (Chronological Split)
        bundle = train_and_evaluate_models(raw_df, save_artifact=True)
        eval_export = {
            k: v
            for k, v in bundle.items()
            if k != "pipeline"
        }
        (Config.PROCESSED_DATA_DIR / "model_evaluation_results.json").write_text(
            json.dumps(eval_export, indent=2), encoding="utf-8"
        )

        # EDA Plot 4: Baseline vs ML Holdout RMSE & Actual vs Predicted on Idli
        comp_df = pd.DataFrame(bundle["model_comparison"])
        hold_df = pd.DataFrame(bundle["holdout_preview"])
        idli_hold = hold_df[hold_df["item_id"] == "TN_BF_IDLI"].sort_values("service_date")

        fig, axes = plt.subplots(1, 2, figsize=(13, 5))
        colors = ["#0369a1" if b else "#1b3b2e" for b in comp_df["is_baseline"]]
        axes[0].barh(comp_df["model_name"], comp_df["rmse"], color=colors)
        axes[0].set_xlabel("Chronological Holdout RMSE (Units)")
        axes[0].set_title(f"FR-02: Baseline vs. ML Holdout RMSE (Best: {bundle['best_model_name']})")

        if not idli_hold.empty:
            axes[1].plot(idli_hold["service_date"], idli_hold["effective_demand"], label="Effective Demand", color="#132a21", marker="o", ms=3)
            axes[1].plot(idli_hold["service_date"], idli_hold["baseline_pred"], label="Baseline", color="#0369a1", linestyle="--")
            axes[1].plot(idli_hold["service_date"], idli_hold["ml_pred"], label=bundle["best_model_name"], color="#d97706", linewidth=2)
            axes[1].set_title("Holdout Forecast Trace: Idli (Breakfast, SYNTHETIC_DEMO)")
            axes[1].tick_params(axis="x", rotation=35)
            axes[1].legend(fontsize=8)
        plt.tight_layout()
        fig.savefig(Config.EDA_DIR / "04_baseline_vs_ml_holdout.png", dpi=160)
        plt.close(fig)

        # Plot 5 & Cost Sheet: Three-Policy Simulation + Penalty Sensitivity
        max_date = pd.to_datetime(raw_df["service_date"]).max().date()
        target_d = max_date + timedelta(days=1)
        while target_d.weekday() >= 5:
            target_d += timedelta(days=1)

        sambar = MenuItem.query.filter_by(item_id="TN_LN_SAMBAR_RICE").first()
        fc = forecast_item_service(
            raw_df, bundle, sambar.item_id, sambar.meal_slot, target_d, event_flag=0, day_type="Weekday", price_band=sambar.price_band
        )
        sim = simulate_three_policies(
            fc, sambar.unit_cost, sambar.waste_disposal_cost, sambar.shortage_penalty,
            sambar.perishability_hours, sambar.max_daily_capacity
        )

        # Save scenario simulator & cost assumption sheet across active menu
        cost_rows = []
        for m in MenuItem.query.filter_by(is_active=True).order_by(MenuItem.meal_slot, MenuItem.name).all():
            f_m = forecast_item_service(raw_df, bundle, m.item_id, m.meal_slot, target_d, 0, "Weekday", m.price_band)
            s_m = simulate_three_policies(
                f_m, m.unit_cost, m.waste_disposal_cost, m.shortage_penalty, m.perishability_hours, m.max_daily_capacity
            )
            for p in s_m["policies"]:
                cost_rows.append({
                    "item_id": m.item_id,
                    "item_name": m.name,
                    "meal_slot": m.meal_slot,
                    "approval_status": m.approval_status,
                    "unit_cost": m.unit_cost,
                    "waste_disposal_cost": m.waste_disposal_cost,
                    "shortage_penalty": m.shortage_penalty,
                    "perishability_hours": m.perishability_hours,
                    "policy": p["policy_name"],
                    "prep_qty": p["prep_qty"],
                    "expected_waste_units": p["expected_waste_units"],
                    "expected_lost_sales_units": p["expected_lost_sales_units"],
                    "expected_waste_cost": p["expected_waste_cost"],
                    "expected_shortage_cost": p["expected_shortage_cost"],
                    "expected_total_cost": p["expected_total_cost"],
                })
        pd.DataFrame(cost_rows).to_csv(
            Config.PROCESSED_DATA_DIR / "simulator_cost_sheet.csv", index=False
        )

        fig, axes = plt.subplots(1, 2, figsize=(13, 5))
        pol_names = [p["policy_name"].split(" (")[0] for p in sim["policies"]]
        w_costs = [p["expected_waste_cost"] for p in sim["policies"]]
        s_costs = [p["expected_shortage_cost"] for p in sim["policies"]]
        axes[0].bar(pol_names, w_costs, label="Expected Waste Cost", color="#d97706")
        axes[0].bar(pol_names, s_costs, bottom=w_costs, label="Expected Shortage Cost", color="#b91c1c")
        axes[0].set_ylabel("Expected Cost (INR / Service)")
        axes[0].set_title(f"FR-04: Three-Policy Cost Comparison ({sambar.name})")
        axes[0].legend()

        pen_grid = np.linspace(10, 80, 15)
        qtys = []
        for sp in pen_grid:
            res_sp = simulate_three_policies(
                fc, sambar.unit_cost, sambar.waste_disposal_cost, float(sp),
                sambar.perishability_hours, sambar.max_daily_capacity
            )
            qtys.append(res_sp["recommendation"]["recommended_qty"])
        axes[1].plot(pen_grid, qtys, marker="o", color="#1b3b2e", linewidth=2)
        axes[1].set_xlabel("Shortage Penalty (INR / unit)")
        axes[1].set_ylabel("Recommended Prep Quantity")
        axes[1].set_title("AT-03 Sensitivity: Shortage Penalty vs. Optimal Prep Qty")
        plt.tight_layout()
        fig.savefig(Config.EDA_DIR / "05_three_policy_cost_tradeoff.png", dpi=160)
        plt.close(fig)

        print("Pipeline completed successfully! Best ML model:", bundle["best_model_name"])
        print(pd.DataFrame(bundle["model_comparison"]).to_string(index=False))


if __name__ == "__main__":
    main()
