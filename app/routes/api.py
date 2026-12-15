import io
from datetime import date, datetime, timedelta
import pandas as pd
from flask import Blueprint, jsonify, request, send_file
from flask_login import current_user, login_required

from config import Config
from app.auth import (
    csrf_protect,
    hash_password,
    log_audit,
    validate_password_strength,
    verify_password,
)
from app.models import (
    AdminUser,
    AppSetting,
    AuditLog,
    CanteenRecord,
    ClosureDay,
    MenuItem,
    RecommendationOverride,
    db,
)
from app.services.acceptance import run_all_acceptance_tests
from app.services.data_pipeline import (
    ingest_dataframe_records,
    load_records_dataframe,
    read_tabular_file,
    validate_and_parse_dataframe,
)
from app.services.forecasting import (
    forecast_horizon,
    forecast_item_service,
    load_or_train_bundle,
    train_and_evaluate_models,
)
from app.services.optimizer import recommend_preparation_quantity, simulate_three_policies

api_bp = Blueprint("api", __name__)


def _get_setting(key: str, default: str = "") -> str:
    row = db.session.get(AppSetting, key)
    return row.value if row else default


def _set_setting(key: str, value: str):
    row = db.session.get(AppSetting, key)
    if row:
        row.value = str(value)
    else:
        db.session.add(AppSetting(key=key, value=str(value)))


def _parse_date(val: str | None, fallback: date | None = None) -> date | None:
    if not val:
        return fallback
    try:
        return date.fromisoformat(str(val).strip())
    except ValueError:
        return fallback


# ------------------------------------------------------------------
# 1. Dashboard Overview
# ------------------------------------------------------------------
@api_bp.route("/overview", methods=["GET"])
@login_required
def overview():
    provenance = request.args.get("provenance", "ALL")
    meal_slot = request.args.get("meal_slot", "ALL")
    selected_date_str = request.args.get("service_date", "")

    df = load_records_dataframe(provenance_mode=provenance, include_closures=True)
    if df.empty:
        return jsonify({
            "has_data": False,
            "provenance_mode": provenance,
            "available_dates": [],
            "kpis": None,
            "daily_series": [],
            "slot_breakdown": [],
            "top_waste_items": [],
            "alerts": {
                "unconfirmed_menu_items": MenuItem.query.filter_by(
                    approval_status="ILLUSTRATIVE_STARTER", is_active=True
                ).count(),
                "observed_count": CanteenRecord.query.filter(
                    CanteenRecord.data_provenance.in_(["OBSERVED_SPOT_COUNT", "CANTEEN_UPLOADED"])
                ).count(),
                "demo_count": CanteenRecord.query.filter_by(data_provenance="SYNTHETIC_DEMO").count(),
            },
        })

    if meal_slot != "ALL":
        df_slot = df[df["meal_slot"] == meal_slot].copy()
    else:
        df_slot = df.copy()

    available_dates = sorted(df["service_date"].dt.strftime("%Y-%m-%d").unique().tolist())
    selected_date = selected_date_str if selected_date_str in available_dates else (available_dates[-1] if available_dates else None)

    day_df = df_slot[df_slot["service_date"].dt.strftime("%Y-%m-%d") == selected_date] if selected_date else df_slot

    prepared = int(day_df["units_prepared"].sum()) if not day_df.empty else 0
    sold = int(day_df["units_sold"].sum()) if not day_df.empty else 0
    leftover = int(day_df["leftover_units"].sum()) if not day_df.empty else 0
    waste_rate = round((leftover / prepared) * 100.0, 1) if prepared > 0 else 0.0
    discrepancies = int((df_slot["reconciliation_status"] == "DISCREPANCY").sum())
    censored = int(df_slot["stockout_censored"].sum())
    closures_count = ClosureDay.query.count()

    # Recent 28 days aggregate trend
    trend_src = df_slot[~df_slot["is_unusual_closure"]].copy()
    if not trend_src.empty:
        trend_src["service_date_str"] = trend_src["service_date"].dt.strftime("%Y-%m-%d")
        trend_df = (
            trend_src.groupby("service_date_str", as_index=False)
            .agg(
                prepared=("units_prepared", "sum"),
                sold=("units_sold", "sum"),
                leftover=("leftover_units", "sum"),
            )
            .rename(columns={"service_date_str": "service_date"})
            .sort_values("service_date")
            .tail(28)
        )
    else:
        trend_df = pd.DataFrame(columns=["service_date", "prepared", "sold", "leftover"])

    slot_df = (
        day_df.groupby("meal_slot", as_index=False)
        .agg(prepared=("units_prepared", "sum"), sold=("units_sold", "sum"), leftover=("leftover_units", "sum"))
        if not day_df.empty
        else pd.DataFrame(columns=["meal_slot", "prepared", "sold", "leftover"])
    )

    menu_names = {m.item_id: m.name for m in MenuItem.query.all()}
    waste_items_df = (
        df_slot[~df_slot["is_unusual_closure"]]
        .groupby(["item_id", "meal_slot"], as_index=False)
        .agg(
            total_prepared=("units_prepared", "sum"),
            total_leftover=("leftover_units", "sum"),
            censored_days=("stockout_censored", "sum"),
        )
    )
    if not waste_items_df.empty:
        waste_items_df["waste_pct"] = (
            waste_items_df["total_leftover"] / waste_items_df["total_prepared"].clip(lower=1) * 100.0
        ).round(1)
        waste_items_df["item_name"] = waste_items_df["item_id"].map(lambda x: menu_names.get(x, x))
        top_waste = (
            waste_items_df.sort_values("total_leftover", ascending=False)
            .head(7)
            .to_dict(orient="records")
        )
    else:
        top_waste = []

    prov_counts = df["data_provenance"].value_counts().to_dict()
    observed_total = prov_counts.get("OBSERVED_SPOT_COUNT", 0) + prov_counts.get("CANTEEN_UPLOADED", 0)
    demo_total = prov_counts.get("SYNTHETIC_DEMO", 0)

    return jsonify({
        "has_data": True,
        "selected_date": selected_date,
        "available_dates": available_dates,
        "provenance_summary": {
            "demo_rows": int(demo_total),
            "observed_rows": int(observed_total),
            "status_label": (
                "SYNTHETIC_DEMO_ONLY"
                if observed_total == 0
                else ("OBSERVED_DATA" if demo_total == 0 else "MIXED_DEMO_AND_OBSERVED")
            ),
        },
        "kpis": {
            "prepared": prepared,
            "sold": sold,
            "leftover": leftover,
            "waste_rate_pct": waste_rate,
            "discrepancy_count": discrepancies,
            "censored_count": censored,
            "closure_days_count": closures_count,
            "total_records": int(len(df_slot)),
        },
        "daily_series": trend_df.to_dict(orient="records"),
        "slot_breakdown": slot_df.to_dict(orient="records"),
        "top_waste_items": top_waste,
        "alerts": {
            "unconfirmed_menu_items": MenuItem.query.filter_by(
                approval_status="ILLUSTRATIVE_STARTER", is_active=True
            ).count(),
            "observed_count": int(observed_total),
            "demo_count": int(demo_total),
        },
    })


# ------------------------------------------------------------------
# 2. Menu Management
# ------------------------------------------------------------------
@api_bp.route("/menu", methods=["GET"])
@login_required
def list_menu():
    search = (request.args.get("search") or "").strip().lower()
    slot = request.args.get("meal_slot", "ALL")
    active_only = request.args.get("active_only", "false").lower() == "true"

    query = MenuItem.query
    if slot != "ALL":
        query = query.filter_by(meal_slot=slot)
    if active_only:
        query = query.filter_by(is_active=True)

    items = [m.to_dict() for m in query.order_by(MenuItem.meal_slot, MenuItem.name).all()]
    if search:
        items = [
            m
            for m in items
            if search in m["name"].lower()
            or search in m["local_name"].lower()
            or search in m["item_id"].lower()
            or search in m["category"].lower()
        ]

    return jsonify({
        "items": items,
        "settings": {
            "dinner_enabled": _get_setting("dinner_enabled", "false") == "true",
            "non_veg_enabled": _get_setting("non_veg_enabled", "false") == "true",
        },
    })


@api_bp.route("/menu", methods=["POST"])
@login_required
@csrf_protect
def create_menu_item():
    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    item_id = str(data.get("item_id", "")).strip().upper().replace(" ", "_")
    meal_slot = str(data.get("meal_slot", "")).strip()
    dietary_type = str(data.get("dietary_type", "Veg")).strip()

    if not name or not item_id:
        return jsonify({"error": "Item ID and Name are required."}), 400
    if meal_slot not in Config.ALLOWED_MEAL_SLOTS:
        return jsonify({"error": f"meal_slot must be one of {Config.ALLOWED_MEAL_SLOTS}."}), 400
    if meal_slot == "Dinner" and _get_setting("dinner_enabled", "false") != "true":
        return jsonify({"error": "Dinner slot is currently disabled in Settings."}), 400
    if dietary_type == "Non-Veg" and _get_setting("non_veg_enabled", "false") != "true":
        return jsonify({"error": "Non-Veg items are disabled unless enabled by admin in Settings."}), 400
    if MenuItem.query.filter_by(item_id=item_id).first():
        return jsonify({"error": f"Item ID '{item_id}' already exists."}), 409

    try:
        selling_price = float(data.get("selling_price", 0))
        unit_cost = float(data.get("unit_cost", 0))
        waste_cost = float(data.get("waste_disposal_cost", 1.5))
        shortage_penalty = float(data.get("shortage_penalty", 15))
        perish_hrs = float(data.get("perishability_hours", 4.0))
        max_cap = int(data.get("max_daily_capacity", 300))
    except (TypeError, ValueError):
        return jsonify({"error": "Numeric cost/price/capacity fields contain invalid values."}), 400

    if min(selling_price, unit_cost, waste_cost, shortage_penalty) < 0 or perish_hrs <= 0 or max_cap <= 0:
        return jsonify({"error": "Costs must be non-negative and capacity/shelf-life must be positive."}), 400

    item = MenuItem(
        item_id=item_id,
        name=name,
        local_name=str(data.get("local_name", "")).strip(),
        category=str(data.get("category", "Tiffin")).strip() or "Tiffin",
        dietary_type=dietary_type if dietary_type in ("Veg", "Non-Veg") else "Veg",
        meal_slot=meal_slot,
        price_band=data.get("price_band", "Standard") if data.get("price_band") in Config.ALLOWED_PRICE_BANDS else "Standard",
        selling_price=selling_price,
        unit_cost=unit_cost,
        waste_disposal_cost=waste_cost,
        shortage_penalty=shortage_penalty,
        perishability_hours=perish_hrs,
        max_daily_capacity=max_cap,
        is_active=bool(data.get("is_active", True)),
        approval_status="ADMIN_CONFIRMED",
    )
    db.session.add(item)
    log_audit(current_user.username, "MENU_CREATED", item.item_id, f"Added {item.name} ({item.meal_slot}).")
    db.session.commit()
    return jsonify({"item": item.to_dict(), "message": "Menu item created."}), 201


@api_bp.route("/menu/<int:item_pk>", methods=["PUT"])
@login_required
@csrf_protect
def update_menu_item(item_pk: int):
    item = db.session.get(MenuItem, item_pk)
    if not item:
        return jsonify({"error": "Menu item not found."}), 404

    data = request.get_json(silent=True) or {}
    if "meal_slot" in data:
        ms = str(data["meal_slot"]).strip()
        if ms not in Config.ALLOWED_MEAL_SLOTS:
            return jsonify({"error": "Invalid meal_slot."}), 400
        if ms == "Dinner" and _get_setting("dinner_enabled", "false") != "true" and bool(data.get("is_active", item.is_active)):
            return jsonify({"error": "Enable Dinner slot in Settings before activating Dinner items."}), 400
        item.meal_slot = ms

    if "dietary_type" in data:
        dt = str(data["dietary_type"]).strip()
        if dt == "Non-Veg" and _get_setting("non_veg_enabled", "false") != "true":
            return jsonify({"error": "Enable Non-Veg category in Settings first."}), 400
        if dt in ("Veg", "Non-Veg"):
            item.dietary_type = dt

    for field in ("name", "local_name", "category"):
        if field in data and str(data[field]).strip():
            setattr(item, field, str(data[field]).strip())

    if "price_band" in data and data["price_band"] in Config.ALLOWED_PRICE_BANDS:
        item.price_band = data["price_band"]

    try:
        for num_field in ("selling_price", "unit_cost", "waste_disposal_cost", "shortage_penalty", "perishability_hours"):
            if num_field in data:
                val = float(data[num_field])
                if val < 0 or (num_field == "perishability_hours" and val <= 0):
                    return jsonify({"error": f"Invalid value for {num_field}."}), 400
                setattr(item, num_field, val)
        if "max_daily_capacity" in data:
            cap = int(data["max_daily_capacity"])
            if cap <= 0:
                return jsonify({"error": "max_daily_capacity must be positive."}), 400
            item.max_daily_capacity = cap
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid numeric parameter."}), 400

    if "is_active" in data:
        item.is_active = bool(data["is_active"])
    if data.get("confirm_values"):
        item.approval_status = "ADMIN_CONFIRMED"

    log_audit(
        current_user.username,
        "MENU_UPDATED",
        item.item_id,
        f"Updated menu item (active={item.is_active}, status={item.approval_status}).",
    )
    db.session.commit()
    return jsonify({"item": item.to_dict(), "message": "Menu item updated."})


@api_bp.route("/menu/confirm-all", methods=["POST"])
@login_required
@csrf_protect
def confirm_all_menu():
    pending = MenuItem.query.filter_by(
        approval_status="ILLUSTRATIVE_STARTER", is_active=True
    ).all()
    for m in pending:
        m.approval_status = "ADMIN_CONFIRMED"
    log_audit(
        current_user.username,
        "MENU_BULK_CONFIRMED",
        "menu_items",
        f"Confirmed {len(pending)} active starter menu items.",
    )
    db.session.commit()
    return jsonify({"confirmed_count": len(pending), "message": f"Confirmed {len(pending)} active menu items."})


# ------------------------------------------------------------------
# 3. Data Upload, Spot Counts, Reconciliation Ledger & Closures
# ------------------------------------------------------------------
@api_bp.route("/data/upload", methods=["POST"])
@login_required
@csrf_protect
def upload_data():
    if "file" not in request.files:
        return jsonify({"error": "No file part provided."}), 400
    f = request.files["file"]
    if not f.filename:
        return jsonify({"error": "Empty filename."}), 400

    provenance = request.form.get("provenance", "CANTEEN_UPLOADED")
    if provenance not in ("CANTEEN_UPLOADED", "OBSERVED_SPOT_COUNT"):
        provenance = "CANTEEN_UPLOADED"

    try:
        raw_df = read_tabular_file(f.stream, f.filename)
    except Exception as exc:
        return jsonify({"error": f"Unable to read file: {exc}"}), 400

    parsed = validate_and_parse_dataframe(raw_df, default_provenance=provenance)
    if parsed["summary"]["valid_count"] == 0:
        return jsonify({"error": "No valid rows found.", **parsed}), 400

    result = ingest_dataframe_records(
        parsed, actor_username=current_user.username, filename=f.filename
    )
    return jsonify({"message": f"Uploaded {result['inserted_count']} validated records.", **result})


@api_bp.route("/data/spot-count", methods=["POST"])
@login_required
@csrf_protect
def add_spot_count():
    data = request.get_json(silent=True) or {}
    row_df = pd.DataFrame(
        [
            {
                "service_date": data.get("service_date"),
                "meal_slot": data.get("meal_slot"),
                "item_id": data.get("item_id"),
                "units_prepared": data.get("units_prepared"),
                "units_sold": data.get("units_sold"),
                "leftover_units": data.get("leftover_units"),
                "other_movement_units": data.get("other_movement_units", 0),
                "price_band": data.get("price_band", "Standard"),
                "event_flag": data.get("event_flag", 0),
                "day_type": data.get("day_type", "Weekday"),
                "notes": data.get("notes", "Observed spot count"),
            }
        ]
    )
    parsed = validate_and_parse_dataframe(row_df, default_provenance="OBSERVED_SPOT_COUNT")
    if parsed["errors"]:
        return jsonify({"error": parsed["errors"][0]["message"], "errors": parsed["errors"]}), 400

    result = ingest_dataframe_records(
        parsed, actor_username=current_user.username, filename="spot_count_form"
    )
    return jsonify({"message": "Observed spot count logged.", **result}), 201


@api_bp.route("/data/ledger", methods=["GET"])
@login_required
def data_ledger():
    status_filter = request.args.get("status", "ALL")
    slot_filter = request.args.get("meal_slot", "ALL")
    prov_filter = request.args.get("provenance", "ALL")
    limit = min(int(request.args.get("limit", 150)), 500)

    df = load_records_dataframe(provenance_mode=prov_filter, include_closures=True)
    if df.empty:
        return jsonify({
            "rows": [],
            "counts": {"total": 0, "match": 0, "discrepancy": 0, "censored": 0, "observed": 0},
            "closures": [c.to_dict() for c in ClosureDay.query.order_by(ClosureDay.closure_date.desc()).all()],
        })

    counts = {
        "total": int(len(df)),
        "match": int((df["reconciliation_status"] == "MATCH").sum()),
        "discrepancy": int((df["reconciliation_status"] == "DISCREPANCY").sum()),
        "censored": int(df["stockout_censored"].sum()),
        "observed": int(df["data_provenance"].isin(["OBSERVED_SPOT_COUNT", "CANTEEN_UPLOADED"]).sum()),
    }

    if slot_filter != "ALL":
        df = df[df["meal_slot"] == slot_filter]
    if status_filter == "MATCH":
        df = df[df["reconciliation_status"] == "MATCH"]
    elif status_filter == "DISCREPANCY":
        df = df[df["reconciliation_status"] == "DISCREPANCY"]
    elif status_filter == "CENSORED":
        df = df[df["stockout_censored"] == True]

    rows = (
        df.sort_values(["service_date", "id"], ascending=[False, False])
        .head(limit)
        .assign(service_date=lambda x: x["service_date"].dt.strftime("%Y-%m-%d"))
        .to_dict(orient="records")
    )
    closures = [c.to_dict() for c in ClosureDay.query.order_by(ClosureDay.closure_date.desc()).all()]
    return jsonify({"rows": rows, "counts": counts, "closures": closures})


@api_bp.route("/closures", methods=["POST"])
@login_required
@csrf_protect
def add_closure():
    data = request.get_json(silent=True) or {}
    c_date = _parse_date(data.get("closure_date"))
    slot = str(data.get("meal_slot", "ALL")).strip()
    reason = str(data.get("reason", "")).strip()

    if not c_date or not reason:
        return jsonify({"error": "Valid closure_date and reason are required."}), 400
    if slot not in (["ALL"] + Config.ALLOWED_MEAL_SLOTS):
        return jsonify({"error": "Invalid meal_slot."}), 400

    existing = ClosureDay.query.filter_by(closure_date=c_date, meal_slot=slot).first()
    if existing:
        existing.reason = reason
        existing.marked_by = current_user.username
    else:
        db.session.add(
            ClosureDay(
                closure_date=c_date,
                meal_slot=slot,
                reason=reason,
                marked_by=current_user.username,
            )
        )
    log_audit(current_user.username, "CLOSURE_MARKED", c_date.isoformat(), f"Slot={slot}: {reason}")
    db.session.commit()
    return jsonify({"message": f"Closure recorded for {c_date.isoformat()} ({slot})."}), 201


@api_bp.route("/closures/<int:closure_id>", methods=["DELETE"])
@login_required
@csrf_protect
def delete_closure(closure_id: int):
    row = db.session.get(ClosureDay, closure_id)
    if not row:
        return jsonify({"error": "Closure entry not found."}), 404
    info = f"{row.closure_date.isoformat()} ({row.meal_slot})"
    db.session.delete(row)
    log_audit(current_user.username, "CLOSURE_REMOVED", info, "Manual closure tag removed.")
    db.session.commit()
    return jsonify({"message": f"Removed closure {info}."})


# ------------------------------------------------------------------
# 4. Demand Forecasting & Model Retraining
# ------------------------------------------------------------------
@api_bp.route("/forecast", methods=["GET"])
@login_required
def get_forecast():
    item_id = request.args.get("item_id", "TN_BF_IDLI")
    horizon = min(max(int(request.args.get("horizon", 7)), 1), 14)
    event_flag = int(request.args.get("event_flag", 0))
    day_type = request.args.get("day_type", "")
    provenance = request.args.get("provenance", "ALL")

    menu_item = MenuItem.query.filter_by(item_id=item_id).first()
    if not menu_item:
        return jsonify({"error": f"Unknown item_id '{item_id}'."}), 404

    raw_df = load_records_dataframe(provenance_mode=provenance, include_closures=True)
    if raw_df.empty:
        return jsonify({
            "has_data": False,
            "message": "No canteen records available for the selected provenance filter.",
        })

    bundle = load_or_train_bundle(raw_df)

    max_hist_date = pd.to_datetime(raw_df["service_date"]).max().date()
    target_date = _parse_date(request.args.get("target_date"), max_hist_date + timedelta(days=1))

    forecasts = forecast_horizon(
        raw_df=raw_df,
        bundle=bundle,
        item_id=menu_item.item_id,
        meal_slot=menu_item.meal_slot,
        start_date=target_date,
        horizon_days=horizon,
        event_flag=event_flag,
        day_type_override=day_type if day_type in Config.ALLOWED_DAY_TYPES else None,
        price_band=menu_item.price_band,
    )

    hist_df = raw_df[
        (raw_df["item_id"] == menu_item.item_id)
        & (raw_df["meal_slot"] == menu_item.meal_slot)
        & (~raw_df["is_unusual_closure"])
    ].sort_values("service_date").tail(28)

    history_series = [
        {
            "date": r["service_date"].strftime("%Y-%m-%d"),
            "units_prepared": int(r["units_prepared"]),
            "units_sold": int(r["units_sold"]),
            "stockout_censored": bool(r["stockout_censored"]),
            "day_type": r["day_type"],
            "event_flag": int(r["event_flag"]),
        }
        for _, r in hist_df.iterrows()
    ]

    return jsonify({
        "has_data": True,
        "item": menu_item.to_dict(),
        "history": history_series,
        "forecasts": forecasts,
        "model_info": {
            "status": bundle.get("status"),
            "best_model_name": bundle.get("best_model_name", "Baseline"),
            "train_rows": bundle.get("train_rows", 0),
            "holdout_rows": bundle.get("holdout_rows", 0),
            "train_date_range": bundle.get("train_date_range", []),
            "holdout_date_range": bundle.get("holdout_date_range", []),
            "model_comparison": bundle.get("model_comparison", []),
            "subset_errors": bundle.get("subset_errors", []),
            "trained_at": bundle.get("trained_at"),
        },
    })


@api_bp.route("/model/retrain", methods=["POST"])
@login_required
@csrf_protect
def retrain_model():
    raw_df = load_records_dataframe(provenance_mode="ALL", include_closures=True)
    bundle = train_and_evaluate_models(raw_df, save_artifact=True)
    log_audit(
        current_user.username,
        "MODEL_RETRAINED",
        "demand_forecaster",
        f"Status={bundle.get('status')}, Best={bundle.get('best_model_name', 'N/A')}",
    )
    db.session.commit()
    return jsonify({
        "message": "Forecasting models retrained on current non-closure dataset.",
        "status": bundle.get("status"),
        "best_model_name": bundle.get("best_model_name"),
        "model_comparison": bundle.get("model_comparison", []),
    })


# ------------------------------------------------------------------
# 5. Preparation Recommendations & Manager Overrides
# ------------------------------------------------------------------
@api_bp.route("/recommendations", methods=["GET"])
@login_required
def get_recommendations():
    slot = request.args.get("meal_slot", "ALL")
    event_flag = int(request.args.get("event_flag", 0))
    day_type = request.args.get("day_type", "Weekday")
    if day_type not in Config.ALLOWED_DAY_TYPES:
        day_type = "Weekday"

    raw_df = load_records_dataframe(provenance_mode="ALL", include_closures=True)
    default_target = (
        pd.to_datetime(raw_df["service_date"]).max().date() + timedelta(days=1)
        if not raw_df.empty
        else date.today() + timedelta(days=1)
    )
    target_date = _parse_date(request.args.get("target_date"), default_target)

    bundle = load_or_train_bundle(raw_df) if not raw_df.empty else {"status": "NO_DATA"}

    query = MenuItem.query.filter_by(is_active=True)
    if slot != "ALL":
        query = query.filter_by(meal_slot=slot)
    items = query.order_by(MenuItem.meal_slot, MenuItem.name).all()

    existing_overrides = {
        (o.item_id, o.meal_slot): o
        for o in RecommendationOverride.query.filter_by(target_date=target_date)
        .order_by(RecommendationOverride.created_at.asc())
        .all()
    }

    recs = []
    for m in items:
        fc = forecast_item_service(
            raw_df=raw_df,
            bundle=bundle,
            item_id=m.item_id,
            meal_slot=m.meal_slot,
            target_date=target_date,
            event_flag=event_flag,
            day_type=day_type,
            price_band=m.price_band,
        )
        opt = recommend_preparation_quantity(
            forecast=fc,
            unit_cost=m.unit_cost,
            waste_disposal_cost=m.waste_disposal_cost,
            shortage_penalty=m.shortage_penalty,
            perishability_hours=m.perishability_hours,
            max_daily_capacity=m.max_daily_capacity,
        )
        ov = existing_overrides.get((m.item_id, m.meal_slot))
        recs.append({
            "item": m.to_dict(),
            "forecast": fc,
            "recommendation": opt,
            "override": ov.to_dict() if ov else None,
        })

    history = [
        o.to_dict()
        for o in RecommendationOverride.query.order_by(RecommendationOverride.created_at.desc())
        .limit(50)
        .all()
    ]
    return jsonify({
        "target_date": target_date.isoformat(),
        "recommendations": recs,
        "override_history": history,
    })


@api_bp.route("/recommendations/override", methods=["POST"])
@login_required
@csrf_protect
def save_override():
    data = request.get_json(silent=True) or {}
    target_date = _parse_date(data.get("target_date"))
    item_id = str(data.get("item_id", "")).strip()
    meal_slot = str(data.get("meal_slot", "")).strip()
    action_status = str(data.get("action_status", "")).strip().upper()
    reason = str(data.get("reason", "")).strip()

    if not target_date or not item_id or meal_slot not in Config.ALLOWED_MEAL_SLOTS:
        return jsonify({"error": "Invalid target_date, item_id, or meal_slot."}), 400
    if action_status not in ("CONFIRMED", "EDITED", "CANCELLED"):
        return jsonify({"error": "action_status must be CONFIRMED, EDITED, or CANCELLED."}), 400
    if not reason:
        return jsonify({"error": "A manager reason is required for all overrides and confirmations."}), 400

    try:
        final_qty = 0 if action_status == "CANCELLED" else int(data.get("manager_final_qty", 0))
        sys_qty = int(data.get("system_recommended_qty", 0))
        p50 = float(data.get("model_forecast_p50", 0.0))
        p10 = float(data.get("uncertainty_p10", 0.0))
        p90 = float(data.get("uncertainty_p90", 0.0))
    except (TypeError, ValueError):
        return jsonify({"error": "Numeric quantity fields are invalid."}), 400

    if final_qty < 0:
        return jsonify({"error": "Final quantity cannot be negative."}), 400

    menu_item = MenuItem.query.filter_by(item_id=item_id).first()
    if menu_item and final_qty > menu_item.max_daily_capacity:
        return jsonify({
            "error": f"Final quantity ({final_qty}) exceeds manager-approved kitchen capacity ({menu_item.max_daily_capacity})."
        }), 400

    ov = RecommendationOverride(
        target_date=target_date,
        meal_slot=meal_slot,
        item_id=item_id,
        model_forecast_p50=p50,
        uncertainty_p10=p10,
        uncertainty_p90=p90,
        system_recommended_qty=sys_qty,
        manager_final_qty=final_qty,
        action_status=action_status,
        reason=reason,
        admin_username=current_user.username,
    )
    db.session.add(ov)
    log_audit(
        current_user.username,
        f"RECOMMENDATION_{action_status}",
        f"{item_id} ({target_date.isoformat()})",
        f"System={sys_qty}, Final={final_qty}, Reason={reason}",
    )
    db.session.commit()
    return jsonify({"override": ov.to_dict(), "message": f"Saved {action_status} decision for {item_id}."}), 201


# ------------------------------------------------------------------
# 6. Three-Policy & What-If Simulator
# ------------------------------------------------------------------
@api_bp.route("/simulate", methods=["POST"])
@login_required
@csrf_protect
def simulate():
    data = request.get_json(silent=True) or {}
    item_id = str(data.get("item_id", "TN_LN_SAMBAR_RICE")).strip()
    menu_item = MenuItem.query.filter_by(item_id=item_id).first()
    if not menu_item:
        return jsonify({"error": f"Unknown item_id '{item_id}'."}), 404

    raw_df = load_records_dataframe(provenance_mode="ALL", include_closures=True)
    default_target = (
        pd.to_datetime(raw_df["service_date"]).max().date() + timedelta(days=1)
        if not raw_df.empty
        else date.today() + timedelta(days=1)
    )
    target_date = _parse_date(data.get("target_date"), default_target)
    bundle = load_or_train_bundle(raw_df) if not raw_df.empty else {"status": "NO_DATA"}

    event_flag = int(data.get("event_flag", 0))
    day_type = data.get("day_type", "Weekday")
    if day_type not in Config.ALLOWED_DAY_TYPES:
        day_type = "Weekday"

    try:
        demand_mult = float(data.get("demand_multiplier", 1.0))
        unit_cost = float(data.get("unit_cost", menu_item.unit_cost))
        waste_cost = float(data.get("waste_disposal_cost", menu_item.waste_disposal_cost))
        shortage_pen = float(data.get("shortage_penalty", menu_item.shortage_penalty))
        custom_qty = data.get("custom_qty")
        custom_qty = int(custom_qty) if custom_qty not in (None, "") else None
    except (TypeError, ValueError):
        return jsonify({"error": "Invalid simulation parameter."}), 400

    fc = forecast_item_service(
        raw_df=raw_df,
        bundle=bundle,
        item_id=menu_item.item_id,
        meal_slot=menu_item.meal_slot,
        target_date=target_date,
        event_flag=event_flag,
        day_type=day_type,
        price_band=menu_item.price_band,
    )

    sim_result = simulate_three_policies(
        forecast=fc,
        unit_cost=max(0.0, unit_cost),
        waste_disposal_cost=max(0.0, waste_cost),
        shortage_penalty=max(0.0, shortage_pen),
        perishability_hours=menu_item.perishability_hours,
        max_daily_capacity=menu_item.max_daily_capacity,
        demand_multiplier=max(0.2, min(2.5, demand_mult)),
        custom_qty=custom_qty,
    )

    return jsonify({
        "is_simulation": True,
        "item": menu_item.to_dict(),
        "forecast": fc,
        **sim_result,
    })


# ------------------------------------------------------------------
# 7. Reports, Exports (CSV & Excel) & Acceptance Tests
# ------------------------------------------------------------------
@api_bp.route("/reports/records", methods=["GET"])
@login_required
def report_records():
    start_d = _parse_date(request.args.get("start_date"))
    end_d = _parse_date(request.args.get("end_date"))
    slot = request.args.get("meal_slot", "ALL")
    item_id = request.args.get("item_id", "ALL")
    provenance = request.args.get("provenance", "ALL")

    df = load_records_dataframe(provenance_mode=provenance, include_closures=True)
    if df.empty:
        return jsonify({"rows": [], "summary": {"count": 0, "prepared": 0, "sold": 0, "leftover": 0}})

    if start_d:
        df = df[df["service_date"].dt.date >= start_d]
    if end_d:
        df = df[df["service_date"].dt.date <= end_d]
    if slot != "ALL":
        df = df[df["meal_slot"] == slot]
    if item_id != "ALL":
        df = df[df["item_id"] == item_id]

    summary = {
        "count": int(len(df)),
        "prepared": int(df["units_prepared"].sum()),
        "sold": int(df["units_sold"].sum()),
        "leftover": int(df["leftover_units"].sum()),
        "waste_rate_pct": round(float(df["leftover_units"].sum()) / max(float(df["units_prepared"].sum()), 1.0) * 100.0, 1),
    }

    rows = (
        df.sort_values("service_date", ascending=False)
        .head(200)
        .assign(service_date=lambda x: x["service_date"].dt.strftime("%Y-%m-%d"))
        .to_dict(orient="records")
    )
    return jsonify({"rows": rows, "summary": summary})


@api_bp.route("/reports/export", methods=["GET"])
@login_required
def export_report():
    fmt = request.args.get("format", "csv").lower()
    start_d = _parse_date(request.args.get("start_date"))
    end_d = _parse_date(request.args.get("end_date"))
    slot = request.args.get("meal_slot", "ALL")
    item_id = request.args.get("item_id", "ALL")
    provenance = request.args.get("provenance", "ALL")

    df = load_records_dataframe(provenance_mode=provenance, include_closures=True)
    if not df.empty:
        if start_d:
            df = df[df["service_date"].dt.date >= start_d]
        if end_d:
            df = df[df["service_date"].dt.date <= end_d]
        if slot != "ALL":
            df = df[df["meal_slot"] == slot]
        if item_id != "ALL":
            df = df[df["item_id"] == item_id]
        df["service_date"] = df["service_date"].dt.strftime("%Y-%m-%d")

    log_audit(current_user.username, "REPORT_EXPORTED", f"format={fmt}", f"Rows={len(df)}")
    db.session.commit()

    if fmt == "xlsx":
        buf = io.BytesIO()
        overrides_df = pd.DataFrame([o.to_dict() for o in RecommendationOverride.query.all()])
        with pd.ExcelWriter(buf, engine="openpyxl") as writer:
            df.to_excel(writer, sheet_name="Service_Ledger", index=False)
            overrides_df.to_excel(writer, sheet_name="Manager_Overrides", index=False)
        buf.seek(0)
        return send_file(
            buf,
            as_attachment=True,
            download_name="smart_canteen_report.xlsx",
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    csv_bytes = df.to_csv(index=False).encode("utf-8")
    return send_file(
        io.BytesIO(csv_bytes),
        as_attachment=True,
        download_name="smart_canteen_report.csv",
        mimetype="text/csv",
    )


@api_bp.route("/acceptance/run", methods=["POST"])
@login_required
@csrf_protect
def api_run_acceptance():
    results = run_all_acceptance_tests()
    log_audit(
        current_user.username,
        "ACCEPTANCE_TESTS_RUN",
        "AT-01..AT-03",
        f"all_passed={results.get('all_passed')}",
    )
    db.session.commit()
    return jsonify(results)


# ------------------------------------------------------------------
# 8. Settings & Audit Trail
# ------------------------------------------------------------------
@api_bp.route("/settings", methods=["GET"])
@login_required
def get_settings():
    return jsonify({
        "settings": {
            "dinner_enabled": _get_setting("dinner_enabled", "false") == "true",
            "non_veg_enabled": _get_setting("non_veg_enabled", "false") == "true",
            "safety_carryover_allowed": _get_setting("safety_carryover_allowed", "false") == "true",
            "default_horizon_days": int(_get_setting("default_horizon_days", "1")),
            "team_id": _get_setting("team_id", "UNASSIGNED"),
            "mentor_name": _get_setting("mentor_name", "UNASSIGNED"),
        },
        "current_user": {
            "username": current_user.username,
            "is_demo_account": current_user.is_demo_account,
            "has_demo_in_db": AdminUser.query.filter_by(is_demo_account=True).count() > 0,
            "has_primary_in_db": AdminUser.query.filter_by(is_demo_account=False).count() > 0,
        },
    })


@api_bp.route("/settings", methods=["POST"])
@login_required
@csrf_protect
def update_settings():
    data = request.get_json(silent=True) or {}
    dinner_en = bool(data.get("dinner_enabled", False))
    nonveg_en = bool(data.get("non_veg_enabled", False))
    team_id = str(data.get("team_id", "UNASSIGNED")).strip()[:64] or "UNASSIGNED"
    mentor_name = str(data.get("mentor_name", "UNASSIGNED")).strip()[:64] or "UNASSIGNED"

    _set_setting("dinner_enabled", "true" if dinner_en else "false")
    _set_setting("non_veg_enabled", "true" if nonveg_en else "false")
    _set_setting("team_id", team_id)
    _set_setting("mentor_name", mentor_name)

    # Sync Dinner item activation if Dinner slot toggled
    for d_item in MenuItem.query.filter_by(meal_slot="Dinner").all():
        d_item.is_active = dinner_en

    log_audit(
        current_user.username,
        "SETTINGS_UPDATED",
        "app_settings",
        f"dinner={dinner_en}, non_veg={nonveg_en}, team_id={team_id}, mentor={mentor_name}",
    )
    db.session.commit()
    return jsonify({"message": "Settings saved."})


@api_bp.route("/settings/password", methods=["POST"])
@login_required
@csrf_protect
def change_password():
    data = request.get_json(silent=True) or {}
    cur_pw = data.get("current_password", "")
    new_pw = data.get("new_password", "")

    if not verify_password(cur_pw, current_user.password_hash):
        return jsonify({"error": "Current password is incorrect."}), 400
    ok, msg = validate_password_strength(new_pw)
    if not ok:
        return jsonify({"error": msg}), 400

    current_user.password_hash = hash_password(new_pw)
    log_audit(current_user.username, "PASSWORD_CHANGED", current_user.username, "Admin password updated.")
    db.session.commit()
    return jsonify({"message": "Password updated successfully."})


@api_bp.route("/settings/disable-demo", methods=["POST"])
@login_required
@csrf_protect
def disable_demo_account():
    if current_user.is_demo_account:
        return jsonify({"error": "Sign in with a primary admin account before removing the demo account."}), 400
    demos = AdminUser.query.filter_by(is_demo_account=True).all()
    for d in demos:
        db.session.delete(d)
    log_audit(current_user.username, "DEMO_ACCOUNT_REMOVED", "admin_users", f"Removed {len(demos)} demo account(s).")
    db.session.commit()
    return jsonify({"message": f"Removed {len(demos)} demo-only account(s)."})


@api_bp.route("/audit-logs", methods=["GET"])
@login_required
def list_audit_logs():
    logs = [a.to_dict() for a in AuditLog.query.order_by(AuditLog.created_at.desc()).limit(100).all()]
    return jsonify({"logs": logs})
