from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.linear_model import Ridge
from sklearn.metrics import mean_absolute_error, root_mean_squared_error
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler

from config import Config

MODEL_ARTIFACT_PATH = Config.MODELS_DIR / "demand_forecaster.joblib"

CATEGORICAL_FEATURES = ["item_id", "meal_slot", "price_band", "day_type"]
NUMERIC_FEATURES = [
    "event_flag",
    "day_of_week",
    "is_weekend",
    "lag_1",
    "lag_7",
    "rolling_mean_7",
    "rolling_mean_14",
    "rolling_std_14",
    "same_weekday_mean",
    "prior_censored_rate_7",
]
ALL_FEATURES = CATEGORICAL_FEATURES + NUMERIC_FEATURES


def prepare_modeling_frame(raw_df: pd.DataFrame) -> pd.DataFrame:
    """
    Build zero-leakage chronological features per (item_id, meal_slot).
    Excludes unusual closure days from demand series so closures do not
    contaminate lag windows or target distributions.
    """
    if raw_df is None or raw_df.empty:
        return pd.DataFrame()

    df = raw_df.copy()
    df["service_date"] = pd.to_datetime(df["service_date"])
    if "is_unusual_closure" in df.columns:
        df = df[~df["is_unusual_closure"]].copy()

    # Aggregate duplicates on same (date, slot, item) conservatively using sum
    group_cols = ["service_date", "meal_slot", "item_id"]
    agg_df = (
        df.sort_values("service_date")
        .groupby(group_cols, as_index=False)
        .agg(
            units_prepared=("units_prepared", "sum"),
            units_sold=("units_sold", "sum"),
            leftover_units=("leftover_units", "sum"),
            price_band=("price_band", "last"),
            event_flag=("event_flag", "max"),
            day_type=("day_type", "last"),
            stockout_censored=("stockout_censored", "max"),
            data_provenance=("data_provenance", "last"),
        )
    )

    agg_df = agg_df.sort_values(["item_id", "meal_slot", "service_date"]).reset_index(
        drop=True
    )

    # Stock-out censoring adjustment (FR-03):
    # Never claim censored units_sold == true demand.
    # Compute item-specific empirical CV from uncensored services to bound uplift (10% - 22%).
    uncensored = agg_df[~agg_df["stockout_censored"]]
    cv_by_item = (
        uncensored.groupby(["item_id", "meal_slot"])["units_sold"]
        .agg(lambda s: float(s.std() / max(s.mean(), 1.0)) if len(s) >= 3 else 0.14)
        .to_dict()
    )

    def _effective_demand(row):
        sold = float(row["units_sold"])
        if not bool(row["stockout_censored"]):
            return sold
        cv = cv_by_item.get((row["item_id"], row["meal_slot"]), 0.14)
        uplift = float(np.clip(0.10 + 0.5 * cv, 0.10, 0.22))
        return round(sold * (1.0 + uplift), 2)

    agg_df["effective_demand"] = agg_df.apply(_effective_demand, axis=1)
    agg_df["day_of_week"] = agg_df["service_date"].dt.weekday
    agg_df["is_weekend"] = (agg_df["day_of_week"] >= 5).astype(int)

    # Strictly shifted lag and rolling features per (item_id, meal_slot)
    frames = []
    for (_, _), grp in agg_df.groupby(["item_id", "meal_slot"], sort=False):
        g = grp.sort_values("service_date").copy()
        s = g["effective_demand"]
        shifted = s.shift(1)

        g["lag_1"] = shifted
        g["lag_7"] = s.shift(7)
        g["rolling_mean_7"] = shifted.rolling(window=7, min_periods=1).mean()
        g["rolling_mean_14"] = shifted.rolling(window=14, min_periods=1).mean()
        g["rolling_std_14"] = (
            shifted.rolling(window=14, min_periods=2).std().fillna(s.expanding().std().shift(1))
        )
        g["prior_censored_rate_7"] = (
            g["stockout_censored"].astype(float).shift(1).rolling(7, min_periods=1).mean()
        )

        # Same-weekday expanding/rolling historical mean strictly prior to current row
        g["same_weekday_mean"] = (
            g.groupby("day_of_week")["effective_demand"]
            .transform(lambda x: x.shift(1).rolling(window=6, min_periods=1).mean())
        )

        # Fill early cold-start rows with strictly prior expanding mean or global prior
        expanding_prior = shifted.expanding(min_periods=1).mean()
        for col in ("lag_1", "lag_7", "rolling_mean_7", "rolling_mean_14", "same_weekday_mean"):
            g[col] = g[col].fillna(expanding_prior)

        g["rolling_std_14"] = g["rolling_std_14"].fillna(0.0)
        g["prior_censored_rate_7"] = g["prior_censored_rate_7"].fillna(0.0)
        frames.append(g)

    featured = pd.concat(frames, ignore_index=True)
    # Drop the very first cold-start observation per item where shifted lag_1 is NaN
    featured = featured.dropna(subset=["lag_1"]).reset_index(drop=True)
    return featured


def compute_baseline_prediction(df: pd.DataFrame) -> np.ndarray:
    """
    Seasonal/Rolling Baseline (FR-02):
    60% same-weekday rolling mean + 40% recent 7-day rolling mean.
    Adjusts mildly for weekend vs weekday already captured in same_weekday_mean.
    """
    pred = 0.60 * df["same_weekday_mean"].values + 0.40 * df["rolling_mean_7"].values
    return np.maximum(0.0, pred)


def _eval_metrics(y_true: np.ndarray, y_pred: np.ndarray) -> dict:
    y_true = np.asarray(y_true, dtype=float)
    y_pred = np.maximum(0.0, np.asarray(y_pred, dtype=float))
    mae = float(mean_absolute_error(y_true, y_pred))
    rmse = float(root_mean_squared_error(y_true, y_pred))
    denom = max(float(np.sum(np.abs(y_true))), 1.0)
    wape = float(np.sum(np.abs(y_true - y_pred)) / denom * 100.0)
    bias = float(np.mean(y_pred - y_true))
    return {
        "mae": round(mae, 2),
        "rmse": round(rmse, 2),
        "wape_pct": round(wape, 2),
        "bias": round(bias, 2),
    }


def _build_preprocessor():
    return ColumnTransformer(
        transformers=[
            (
                "cat",
                OneHotEncoder(handle_unknown="ignore", sparse_output=False),
                CATEGORICAL_FEATURES,
            ),
            ("num", StandardScaler(), NUMERIC_FEATURES),
        ]
    )


def train_and_evaluate_models(
    raw_df: pd.DataFrame, save_artifact: bool = True
) -> dict:
    """
    Train baseline and candidate ML models with strict chronological holdout split.
    Compute per-item empirical residual quantiles for uncertainty bands.
    """
    featured = prepare_modeling_frame(raw_df)
    if featured.empty or featured["service_date"].nunique() < 10:
        return {
            "status": "INSUFFICIENT_HISTORY",
            "message": "At least 10 service dates are required to train and validate ML models.",
            "model_comparison": [],
            "holdout_rows": 0,
        }

    unique_dates = np.sort(featured["service_date"].unique())
    split_idx = max(1, int(len(unique_dates) * 0.80))
    cutoff_date = pd.Timestamp(unique_dates[split_idx])

    train_df = featured[featured["service_date"] < cutoff_date].copy()
    test_df = featured[featured["service_date"] >= cutoff_date].copy()

    if train_df.empty or test_df.empty:
        return {
            "status": "INSUFFICIENT_HISTORY",
            "message": "Chronological split produced an empty train or holdout partition.",
            "model_comparison": [],
            "holdout_rows": 0,
        }

    X_train = train_df[ALL_FEATURES]
    y_train = train_df["effective_demand"].values
    X_test = test_df[ALL_FEATURES]
    y_test = test_df["effective_demand"].values

    # 1. Seasonal / Rolling Baseline
    baseline_pred = compute_baseline_prediction(test_df)
    baseline_metrics = _eval_metrics(y_test, baseline_pred)

    comparison = [
        {"model_name": "Seasonal/Rolling Baseline", "is_baseline": True, **baseline_metrics}
    ]

    # 2. Candidate ML Models
    candidates = {
        "Ridge Regression": Ridge(alpha=2.0),
        "Random Forest": RandomForestRegressor(
            n_estimators=150, max_depth=10, min_samples_leaf=3, random_state=42, n_jobs=1
        ),
        "HistGradientBoosting": HistGradientBoostingRegressor(
            max_iter=200, max_depth=6, learning_rate=0.06, min_samples_leaf=5, random_state=42
        ),
    }

    trained_pipelines = {}
    holdout_preds = {}

    for name, estimator in candidates.items():
        pipe = Pipeline([("prep", _build_preprocessor()), ("reg", estimator)])
        pipe.fit(X_train, y_train)
        preds = np.maximum(0.0, pipe.predict(X_test))
        metrics = _eval_metrics(y_test, preds)
        comparison.append({"model_name": name, "is_baseline": False, **metrics})
        trained_pipelines[name] = pipe
        holdout_preds[name] = preds

    # Select best ML model by holdout RMSE
    ml_rows = [c for c in comparison if not c["is_baseline"]]
    best_ml = min(ml_rows, key=lambda r: r["rmse"])
    best_name = best_ml["model_name"]
    best_pred = holdout_preds[best_name]

    # Residual quantiles (conformal empirical uncertainty on holdout set)
    test_eval = test_df[
        ["service_date", "item_id", "meal_slot", "day_type", "event_flag", "units_sold", "effective_demand", "stockout_censored"]
    ].copy()
    test_eval["baseline_pred"] = np.round(baseline_pred, 2)
    test_eval["ml_pred"] = np.round(best_pred, 2)
    test_eval["residual"] = test_eval["effective_demand"] - test_eval["ml_pred"]
    test_eval["abs_error"] = np.abs(test_eval["residual"])

    global_q10 = float(np.quantile(test_eval["residual"], 0.10))
    global_q90 = float(np.quantile(test_eval["residual"], 0.90))
    global_std = float(np.std(test_eval["residual"]))

    item_quantiles = {}
    for item_id, grp in test_eval.groupby("item_id"):
        if len(grp) >= 5:
            q10 = float(np.quantile(grp["residual"], 0.10))
            q90 = float(np.quantile(grp["residual"], 0.90))
            std = float(np.std(grp["residual"]))
        else:
            q10, q90, std = global_q10, global_q90, global_std
        item_quantiles[item_id] = {
            "q10": round(q10, 2),
            "q90": round(q90, 2),
            "residual_std": round(max(std, 2.0), 2),
            "holdout_mae": round(float(grp["abs_error"].mean()), 2),
            "holdout_rmse": round(float(np.sqrt(np.mean(grp["residual"] ** 2))), 2),
            "n_holdout": int(len(grp)),
        }

    # Subset error analysis (Weekday vs Weekend vs Exam vs Event)
    subset_errors = []
    for label, mask in [
        ("Weekday", test_eval["day_type"] == "Weekday"),
        ("Weekend", test_eval["day_type"] == "Weekend"),
        ("Exam", test_eval["day_type"] == "Exam"),
        ("Rainy", test_eval["day_type"] == "Rainy"),
        ("Event (flag=1)", test_eval["event_flag"] == 1),
        ("Stock-out Censored", test_eval["stockout_censored"] == True),
    ]:
        sub = test_eval[mask]
        if len(sub) > 0:
            m_ml = _eval_metrics(sub["effective_demand"], sub["ml_pred"])
            m_base = _eval_metrics(sub["effective_demand"], sub["baseline_pred"])
            subset_errors.append(
                {
                    "subset": label,
                    "count": int(len(sub)),
                    "baseline_mae": m_base["mae"],
                    "baseline_rmse": m_base["rmse"],
                    "ml_mae": m_ml["mae"],
                    "ml_rmse": m_ml["rmse"],
                }
            )

    # Retrain chosen ML pipeline on 100% of historical series for forward forecasting
    full_pipe = Pipeline([("prep", _build_preprocessor()), ("reg", candidates[best_name])])
    full_pipe.fit(featured[ALL_FEATURES], featured["effective_demand"].values)

    provenance_counts = raw_df["data_provenance"].value_counts().to_dict()
    history_counts = featured.groupby(["item_id", "meal_slot"]).size().to_dict()

    bundle = {
        "status": "READY",
        "best_model_name": best_name,
        "pipeline": full_pipe,
        "model_comparison": comparison,
        "subset_errors": subset_errors,
        "item_quantiles": item_quantiles,
        "global_quantiles": {
            "q10": round(global_q10, 2),
            "q90": round(global_q90, 2),
            "residual_std": round(max(global_std, 2.0), 2),
        },
        "train_rows": int(len(train_df)),
        "holdout_rows": int(len(test_df)),
        "train_date_range": [
            train_df["service_date"].min().date().isoformat(),
            train_df["service_date"].max().date().isoformat(),
        ],
        "holdout_date_range": [
            test_df["service_date"].min().date().isoformat(),
            test_df["service_date"].max().date().isoformat(),
        ],
        "history_counts": {f"{k[0]}|{k[1]}": int(v) for k, v in history_counts.items()},
        "provenance_counts": provenance_counts,
        "holdout_preview": test_eval.assign(
            service_date=test_eval["service_date"].dt.strftime("%Y-%m-%d")
        )
        .tail(150)
        .to_dict(orient="records"),
        "trained_at": datetime.now(timezone.utc).isoformat(),
    }

    if save_artifact:
        Config.MODELS_DIR.mkdir(parents=True, exist_ok=True)
        joblib.dump(bundle, MODEL_ARTIFACT_PATH)

    return bundle


def load_or_train_bundle(raw_df: pd.DataFrame, force_retrain: bool = False) -> dict:
    if not force_retrain and MODEL_ARTIFACT_PATH.exists():
        try:
            bundle = joblib.load(MODEL_ARTIFACT_PATH)
            if bundle.get("status") == "READY":
                return bundle
        except Exception:
            pass
    return train_and_evaluate_models(raw_df, save_artifact=True)


def forecast_item_service(
    raw_df: pd.DataFrame,
    bundle: dict,
    item_id: str,
    meal_slot: str,
    target_date: date,
    event_flag: int = 0,
    day_type: str = "Weekday",
    price_band: str = "Standard",
) -> dict:
    """
    Produce next-service point forecast (p50), baseline forecast, and uncertainty interval [p10, p90].
    Falls back explicitly to baseline/demo notice when history < 14 services.
    """
    df = raw_df.copy()
    if not df.empty:
        df["service_date"] = pd.to_datetime(df["service_date"])
        if "is_unusual_closure" in df.columns:
            df = df[~df["is_unusual_closure"]]
        item_hist = df[
            (df["item_id"] == item_id) & (df["meal_slot"] == meal_slot)
        ].sort_values("service_date")
    else:
        item_hist = pd.DataFrame()

    n_hist = len(item_hist)
    prov_list = (
        item_hist["data_provenance"].unique().tolist() if not item_hist.empty else []
    )
    if not prov_list:
        provenance_label = "NO_HISTORY_DEMO_FALLBACK"
    elif set(prov_list) == {"SYNTHETIC_DEMO"}:
        provenance_label = "SYNTHETIC_DEMO"
    elif "SYNTHETIC_DEMO" in prov_list:
        provenance_label = "MIXED_DEMO_AND_OBSERVED"
    else:
        provenance_label = "OBSERVED_DATA"

    if n_hist == 0:
        return {
            "item_id": item_id,
            "meal_slot": meal_slot,
            "target_date": target_date.isoformat(),
            "forecast_mode": "NO_HISTORY_FALLBACK",
            "trust_warning": "No historical records found for this item and slot. Upload data or use illustrative menu capacity cautiously.",
            "provenance": provenance_label,
            "history_count": 0,
            "baseline_p50": 50.0,
            "ml_p50": 50.0,
            "p10": 30.0,
            "p50": 50.0,
            "p90": 75.0,
            "uncertainty_std": 18.0,
            "recent_censored_rate": 0.0,
        }

    # Build censoring-adjusted historical series for lag computation
    item_hist = item_hist.copy()
    item_hist["eff"] = np.where(
        item_hist["stockout_censored"],
        item_hist["units_sold"] * 1.15,
        item_hist["units_sold"],
    )

    target_wd = target_date.weekday()
    lag_1 = float(item_hist["eff"].iloc[-1])
    lag_7 = float(item_hist["eff"].iloc[-7]) if n_hist >= 7 else float(item_hist["eff"].mean())
    rolling_7 = float(item_hist["eff"].tail(7).mean())
    rolling_14 = float(item_hist["eff"].tail(14).mean())
    rolling_std_14 = float(item_hist["eff"].tail(14).std()) if n_hist >= 2 else max(5.0, rolling_7 * 0.15)
    same_wd_rows = item_hist[item_hist["service_date"].dt.weekday == target_wd]
    same_wd_mean = float(same_wd_rows["eff"].tail(6).mean()) if not same_wd_rows.empty else rolling_14
    prior_censored_rate = float(item_hist["stockout_censored"].tail(7).mean())

    baseline_p50 = max(0.0, 0.60 * same_wd_mean + 0.40 * rolling_7)

    feature_row = pd.DataFrame(
        [
            {
                "item_id": item_id,
                "meal_slot": meal_slot,
                "price_band": price_band,
                "day_type": day_type,
                "event_flag": int(event_flag),
                "day_of_week": target_wd,
                "is_weekend": int(target_wd >= 5),
                "lag_1": lag_1,
                "lag_7": lag_7,
                "rolling_mean_7": rolling_7,
                "rolling_mean_14": rolling_14,
                "rolling_std_14": 0.0 if np.isnan(rolling_std_14) else rolling_std_14,
                "same_weekday_mean": same_wd_mean,
                "prior_censored_rate_7": prior_censored_rate,
            }
        ]
    )

    insufficient = n_hist < 14 or bundle.get("status") != "READY"
    if insufficient:
        p50 = baseline_p50
        ml_p50 = baseline_p50
        std_est = max(6.0, rolling_std_14 if not np.isnan(rolling_std_14) else baseline_p50 * 0.18)
        p10 = max(0.0, p50 - 1.28 * std_est)
        p90 = p50 + 1.28 * std_est
        mode = "BASELINE_FALLBACK"
        warning = (
            f"Only {n_hist} trustworthy historical records (<14 minimum); "
            "using Seasonal/Rolling Baseline fallback rather than claiming a reliable ML forecast."
        )
    else:
        pipe = bundle["pipeline"]
        ml_p50 = float(max(0.0, pipe.predict(feature_row[ALL_FEATURES])[0]))
        q_info = bundle["item_quantiles"].get(item_id, bundle["global_quantiles"])
        q10_res = float(q_info["q10"])
        q90_res = float(q_info["q90"])
        std_est = float(q_info["residual_std"])

        p50 = ml_p50
        p10 = max(0.0, min(p50, p50 + q10_res))
        p90 = max(p50 + 1.0, p50 + q90_res)
        mode = f"ML ({bundle['best_model_name']})"
        warning = (
            "Forecast generated on SYNTHETIC_DEMO history — upload canteen records before live deployment."
            if provenance_label == "SYNTHETIC_DEMO"
            else ""
        )

    return {
        "item_id": item_id,
        "meal_slot": meal_slot,
        "target_date": target_date.isoformat(),
        "forecast_mode": mode,
        "trust_warning": warning,
        "provenance": provenance_label,
        "history_count": int(n_hist),
        "baseline_p50": round(baseline_p50, 1),
        "ml_p50": round(ml_p50, 1),
        "p10": round(p10, 1),
        "p50": round(p50, 1),
        "p90": round(p90, 1),
        "uncertainty_std": round(std_est, 1),
        "recent_censored_rate": round(prior_censored_rate, 2),
    }


def forecast_horizon(
    raw_df: pd.DataFrame,
    bundle: dict,
    item_id: str,
    meal_slot: str,
    start_date: date,
    horizon_days: int = 7,
    event_flag: int = 0,
    day_type_override: str | None = None,
    price_band: str = "Standard",
) -> list[dict]:
    """Generate multi-day horizon forecasts cleanly without leaking future actuals."""
    results = []
    for d_off in range(horizon_days):
        t_date = start_date + timedelta(days=d_off)
        if day_type_override:
            dt = day_type_override
        else:
            dt = "Weekend" if t_date.weekday() >= 5 else "Weekday"
        ev = event_flag if d_off == 0 else 0
        res = forecast_item_service(
            raw_df,
            bundle,
            item_id=item_id,
            meal_slot=meal_slot,
            target_date=t_date,
            event_flag=ev,
            day_type=dt,
            price_band=price_band,
        )
        results.append(res)
    return results
