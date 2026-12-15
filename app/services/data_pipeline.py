import uuid
from datetime import date, datetime, timezone
from pathlib import Path
import pandas as pd

from config import Config
from app.models import AuditLog, CanteenRecord, ClosureDay, db


def compute_derived_flags(
    units_prepared: int,
    units_sold: int,
    leftover_units: int,
    other_movement_units: int = 0,
) -> tuple[int, str, bool]:
    """
    FR-01 & FR-03:
    Validate units_prepared = units_sold + leftover_units + other_movement_units
    without altering raw counts, and detect right-censored stock-out events.
    """
    reconciliation_diff = int(units_prepared) - (
        int(units_sold) + int(leftover_units) + int(other_movement_units)
    )
    reconciliation_status = "MATCH" if reconciliation_diff == 0 else "DISCREPANCY"

    stockout_censored = bool(
        int(units_prepared) > 0
        and int(leftover_units) == 0
        and int(units_sold) >= 0.98 * int(units_prepared)
    )
    return reconciliation_diff, reconciliation_status, stockout_censored


def _normalize_col(col: str) -> str:
    return str(col).strip().lower().replace(" ", "_")


def read_tabular_file(file_obj_or_path, filename: str) -> pd.DataFrame:
    ext = Path(filename).suffix.lower()
    if ext == ".csv":
        try:
            return pd.read_csv(file_obj_or_path)
        except UnicodeDecodeError:
            if hasattr(file_obj_or_path, "seek"):
                file_obj_or_path.seek(0)
            return pd.read_csv(file_obj_or_path, encoding="latin-1")
    elif ext in (".xlsx", ".xlsm"):
        return pd.read_excel(file_obj_or_path, engine="openpyxl")
    else:
        raise ValueError(f"Unsupported file format '{ext}'. Upload .csv or .xlsx.")


def validate_and_parse_dataframe(
    raw_df: pd.DataFrame, default_provenance: str = "CANTEEN_UPLOADED"
) -> dict:
    """
    Validate uploaded canteen records against ML-05 schema.
    Returns parsed clean rows, row-level errors, and non-blocking warnings.
    Never modifies original numeric counts.
    """
    if raw_df is None or raw_df.empty:
        return {
            "valid_rows": [],
            "errors": [{"row": 0, "message": "Uploaded file contains zero rows."}],
            "warnings": [],
            "summary": {"total_rows": 0, "valid_count": 0, "error_count": 1, "warning_count": 0},
        }

    df = raw_df.copy()
    df.columns = [_normalize_col(c) for c in df.columns]

    missing_cols = [c for c in Config.REQUIRED_COLUMNS if c not in df.columns]
    if missing_cols:
        return {
            "valid_rows": [],
            "errors": [
                {
                    "row": 0,
                    "message": f"Missing required columns: {', '.join(missing_cols)}",
                }
            ],
            "warnings": [],
            "summary": {
                "total_rows": len(df),
                "valid_count": 0,
                "error_count": 1,
                "warning_count": 0,
            },
        }

    valid_rows = []
    errors = []
    warnings = []

    slot_map = {s.lower(): s for s in Config.ALLOWED_MEAL_SLOTS}
    band_map = {b.lower(): b for b in Config.ALLOWED_PRICE_BANDS}
    day_map = {d.lower(): d for d in Config.ALLOWED_DAY_TYPES}

    for idx, row in df.iterrows():
        row_num = int(idx) + 2  # 1-indexed + header row

        # 1. service_date
        raw_date = row.get("service_date")
        parsed_date = pd.to_datetime(raw_date, errors="coerce")
        if pd.isna(parsed_date):
            errors.append({"row": row_num, "message": f"Invalid service_date '{raw_date}'."})
            continue
        s_date = parsed_date.date()

        # 2. meal_slot
        raw_slot = str(row.get("meal_slot", "")).strip()
        meal_slot = slot_map.get(raw_slot.lower())
        if not meal_slot:
            errors.append(
                {
                    "row": row_num,
                    "message": f"Invalid meal_slot '{raw_slot}'. Allowed: {Config.ALLOWED_MEAL_SLOTS}.",
                }
            )
            continue

        # 3. item_id
        item_id = str(row.get("item_id", "")).strip()
        if not item_id or item_id.lower() == "nan":
            errors.append({"row": row_num, "message": "Missing item_id."})
            continue

        # 4. Quantities (non-negative integers)
        qty_fields = {}
        qty_invalid = False
        for qf in ("units_prepared", "units_sold", "leftover_units"):
            val = pd.to_numeric(row.get(qf), errors="coerce")
            if pd.isna(val) or val < 0 or int(val) != float(val):
                errors.append(
                    {
                        "row": row_num,
                        "message": f"Field '{qf}' must be a non-negative integer (got '{row.get(qf)}').",
                    }
                )
                qty_invalid = True
                break
            qty_fields[qf] = int(val)
        if qty_invalid:
            continue

        other_val = row.get("other_movement_units", 0)
        if pd.isna(other_val) or str(other_val).strip() == "":
            other_movement = 0
        else:
            parsed_other = pd.to_numeric(other_val, errors="coerce")
            if pd.isna(parsed_other):
                errors.append(
                    {
                        "row": row_num,
                        "message": f"Invalid other_movement_units '{other_val}'.",
                    }
                )
                continue
            other_movement = int(parsed_other)

        # 5. price_band
        raw_band = str(row.get("price_band", "")).strip()
        price_band = band_map.get(raw_band.lower())
        if not price_band:
            errors.append(
                {
                    "row": row_num,
                    "message": f"Invalid price_band '{raw_band}'. Allowed: {Config.ALLOWED_PRICE_BANDS}.",
                }
            )
            continue

        # 6. event_flag
        ev = pd.to_numeric(row.get("event_flag"), errors="coerce")
        if pd.isna(ev) or int(ev) not in (0, 1):
            errors.append(
                {
                    "row": row_num,
                    "message": f"event_flag must be 0 or 1 (got '{row.get('event_flag')}').",
                }
            )
            continue
        event_flag = int(ev)

        # 7. day_type
        raw_day = str(row.get("day_type", "")).strip()
        day_type = day_map.get(raw_day.lower())
        if not day_type:
            errors.append(
                {
                    "row": row_num,
                    "message": f"Invalid day_type '{raw_day}'. Allowed: {Config.ALLOWED_DAY_TYPES}.",
                }
            )
            continue

        prov = str(row.get("data_provenance", "")).strip()
        if prov not in Config.ALLOWED_PROVENANCE:
            prov = default_provenance

        diff, status, censored = compute_derived_flags(
            qty_fields["units_prepared"],
            qty_fields["units_sold"],
            qty_fields["leftover_units"],
            other_movement,
        )

        if status == "DISCREPANCY":
            warnings.append(
                {
                    "row": row_num,
                    "type": "RECONCILIATION_DISCREPANCY",
                    "message": (
                        f"{s_date} {meal_slot} {item_id}: prepared ({qty_fields['units_prepared']}) "
                        f"!= sold+leftover+other ({qty_fields['units_sold'] + qty_fields['leftover_units'] + other_movement}), diff={diff}."
                    ),
                }
            )
        if censored:
            warnings.append(
                {
                    "row": row_num,
                    "type": "STOCKOUT_CENSORED",
                    "message": (
                        f"{s_date} {meal_slot} {item_id}: sold out ({qty_fields['units_sold']}/{qty_fields['units_prepared']}); "
                        "observed sales may underestimate true demand."
                    ),
                }
            )

        notes_raw = row.get("notes", "")
        notes = "" if pd.isna(notes_raw) else str(notes_raw)[:250]

        valid_rows.append(
            {
                "service_date": s_date,
                "meal_slot": meal_slot,
                "item_id": item_id,
                "units_prepared": qty_fields["units_prepared"],
                "units_sold": qty_fields["units_sold"],
                "leftover_units": qty_fields["leftover_units"],
                "other_movement_units": other_movement,
                "price_band": price_band,
                "event_flag": event_flag,
                "day_type": day_type,
                "data_provenance": prov,
                "reconciliation_diff": diff,
                "reconciliation_status": status,
                "stockout_censored": censored,
                "notes": notes,
            }
        )

    return {
        "valid_rows": valid_rows,
        "errors": errors,
        "warnings": warnings,
        "summary": {
            "total_rows": len(df),
            "valid_count": len(valid_rows),
            "error_count": len(errors),
            "warning_count": len(warnings),
            "discrepancy_count": sum(1 for r in valid_rows if r["reconciliation_status"] == "DISCREPANCY"),
            "censored_count": sum(1 for r in valid_rows if r["stockout_censored"]),
        },
    }


def ingest_dataframe_records(
    parsed: dict, actor_username: str, filename: str = "manual_entry"
) -> dict:
    """Persist validated rows into CanteenRecord without mutating existing records."""
    valid_rows = parsed.get("valid_rows", [])
    batch_id = f"BATCH_{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}_{uuid.uuid4().hex[:6]}"
    inserted = 0

    objects = []
    for r in valid_rows:
        objects.append(
            CanteenRecord(
                service_date=r["service_date"],
                meal_slot=r["meal_slot"],
                item_id=r["item_id"],
                units_prepared=r["units_prepared"],
                units_sold=r["units_sold"],
                leftover_units=r["leftover_units"],
                other_movement_units=r["other_movement_units"],
                price_band=r["price_band"],
                event_flag=r["event_flag"],
                day_type=r["day_type"],
                data_provenance=r["data_provenance"],
                upload_batch_id=batch_id,
                reconciliation_diff=r["reconciliation_diff"],
                reconciliation_status=r["reconciliation_status"],
                stockout_censored=r["stockout_censored"],
                notes=r["notes"],
            )
        )
        inserted += 1

    if objects:
        db.session.bulk_save_objects(objects)
        db.session.add(
            AuditLog(
                actor=actor_username,
                event_type="DATA_UPLOAD",
                entity=filename,
                details=(
                    f"Batch {batch_id}: inserted {inserted} rows "
                    f"(discrepancies={parsed['summary']['discrepancy_count']}, "
                    f"censored={parsed['summary']['censored_count']})."
                ),
            )
        )
        db.session.commit()

    return {
        "batch_id": batch_id,
        "inserted_count": inserted,
        "summary": parsed["summary"],
        "errors": parsed["errors"][:100],
        "warnings": parsed["warnings"][:100],
    }


def load_records_dataframe(
    provenance_mode: str = "ALL", include_closures: bool = True
) -> pd.DataFrame:
    """Load database records as a Pandas DataFrame annotated with closure status."""
    query = CanteenRecord.query
    if provenance_mode == "OBSERVED_ONLY":
        query = query.filter(
            CanteenRecord.data_provenance.in_(
                ["OBSERVED_SPOT_COUNT", "CANTEEN_UPLOADED"]
            )
        )
    elif provenance_mode == "DEMO_ONLY":
        query = query.filter(CanteenRecord.data_provenance == "SYNTHETIC_DEMO")

    records = query.order_by(CanteenRecord.service_date.asc(), CanteenRecord.id.asc()).all()
    if not records:
        return pd.DataFrame()

    df = pd.DataFrame([r.to_dict() for r in records])
    df["service_date"] = pd.to_datetime(df["service_date"])

    closures = ClosureDay.query.all()
    closure_pairs = {(c.closure_date, c.meal_slot) for c in closures}
    all_day_closures = {c.closure_date for c in closures if c.meal_slot == "ALL"}

    df["is_unusual_closure"] = df.apply(
        lambda r: (r["service_date"].date() in all_day_closures)
        or ((r["service_date"].date(), r["meal_slot"]) in closure_pairs),
        axis=1,
    )

    if not include_closures:
        df = df[~df["is_unusual_closure"]].copy()

    return df
