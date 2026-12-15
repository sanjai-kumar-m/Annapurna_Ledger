from datetime import date, timedelta
import pandas as pd

from app.services.forecasting import (
    forecast_item_service,
    prepare_modeling_frame,
    train_and_evaluate_models,
)
from app.services.seed_data import generate_synthetic_demo_dataframe
from app.services.data_pipeline import compute_derived_flags


def _build_enriched_demo():
    df = generate_synthetic_demo_dataframe(num_days=90, seed=7)
    flags = df.apply(
        lambda r: compute_derived_flags(
            r["units_prepared"], r["units_sold"], r["leftover_units"], r["other_movement_units"]
        ),
        axis=1,
    )
    df["reconciliation_diff"] = [f[0] for f in flags]
    df["reconciliation_status"] = [f[1] for f in flags]
    df["stockout_censored"] = [f[2] for f in flags]
    df["is_unusual_closure"] = df["notes"].str.contains("Closure", case=False, na=False)
    df["service_date"] = pd.to_datetime(df["service_date"])
    return df


def test_zero_leakage_lag_and_closure_exclusion():
    raw_df = _build_enriched_demo()
    featured = prepare_modeling_frame(raw_df)
    assert not featured.empty
    # Ensure closure days were excluded from training rows
    closure_dates = set(raw_df[raw_df["is_unusual_closure"]]["service_date"])
    assert not set(featured["service_date"]).intersection(closure_dates)

    # Verify lag_1 strictly equals previous non-closure effective_demand for TN_BF_IDLI
    idli = featured[(featured["item_id"] == "TN_BF_IDLI") & (featured["meal_slot"] == "Breakfast")].sort_values("service_date")
    assert len(idli) > 10
    assert abs(idli.iloc[1]["lag_1"] - idli.iloc[0]["effective_demand"]) < 1e-6


def test_at01_censored_demand_exceeds_observed_sold():
    raw_df = _build_enriched_demo()
    featured = prepare_modeling_frame(raw_df)
    censored = featured[featured["stockout_censored"] == True]
    assert not censored.empty
    assert (censored["effective_demand"] > censored["units_sold"]).all()


def test_at02_event_cancellation_reduces_forecast():
    raw_df = _build_enriched_demo()
    bundle = train_and_evaluate_models(raw_df, save_artifact=False)
    assert bundle["status"] == "READY"
    target = date(2026, 11, 16)
    f_event = forecast_item_service(
        raw_df, bundle, "TN_LN_VEG_BIRYANI", "Lunch", target, event_flag=1, day_type="Weekday", price_band="Premium"
    )
    f_cancel = forecast_item_service(
        raw_df, bundle, "TN_LN_VEG_BIRYANI", "Lunch", target, event_flag=0, day_type="Weekday", price_band="Premium"
    )
    assert f_event["p50"] > f_cancel["p50"]


def test_insufficient_history_falls_back_to_baseline():
    raw_df = _build_enriched_demo()
    bundle = train_and_evaluate_models(raw_df, save_artifact=False)
    short_df = raw_df[raw_df["item_id"] == "TN_BF_IDLI"].tail(5).copy()
    fc = forecast_item_service(
        short_df, bundle, "TN_BF_IDLI", "Breakfast", date(2026, 11, 16), event_flag=0, day_type="Weekday", price_band="Budget"
    )
    assert fc["forecast_mode"] == "BASELINE_FALLBACK"
    assert "trustworthy historical records (<14 minimum)" in fc["trust_warning"]
