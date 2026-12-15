from datetime import datetime, timezone
from flask_login import UserMixin
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


def utcnow():
    return datetime.now(timezone.utc)


class AdminUser(UserMixin, db.Model):
    """Protected administrator account (no public registration)."""

    __tablename__ = "admin_users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    is_demo_account = db.Column(db.Boolean, default=False, nullable=False)
    failed_attempts = db.Column(db.Integer, default=0, nullable=False)
    locked_until = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)
    last_login_at = db.Column(db.DateTime(timezone=True), nullable=True)


class MenuItem(db.Model):
    """Configurable Tamil Nadu / South Indian canteen menu item."""

    __tablename__ = "menu_items"

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(db.String(64), unique=True, nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    local_name = db.Column(db.String(120), default="", nullable=False)
    category = db.Column(db.String(64), nullable=False)
    dietary_type = db.Column(db.String(20), default="Veg", nullable=False)
    meal_slot = db.Column(db.String(32), nullable=False, index=True)
    price_band = db.Column(db.String(32), default="Budget", nullable=False)

    # Illustrative / Manager-confirmed economic & safety parameters
    selling_price = db.Column(db.Float, nullable=False)
    unit_cost = db.Column(db.Float, nullable=False)
    waste_disposal_cost = db.Column(db.Float, default=2.0, nullable=False)
    shortage_penalty = db.Column(db.Float, nullable=False)
    perishability_hours = db.Column(db.Float, default=4.0, nullable=False)
    max_daily_capacity = db.Column(db.Integer, default=400, nullable=False)

    is_active = db.Column(db.Boolean, default=True, nullable=False)
    approval_status = db.Column(
        db.String(32), default="ILLUSTRATIVE_STARTER", nullable=False
    )  # ILLUSTRATIVE_STARTER | ADMIN_CONFIRMED
    updated_at = db.Column(
        db.DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    def to_dict(self):
        return {
            "id": self.id,
            "item_id": self.item_id,
            "name": self.name,
            "local_name": self.local_name,
            "category": self.category,
            "dietary_type": self.dietary_type,
            "meal_slot": self.meal_slot,
            "price_band": self.price_band,
            "selling_price": round(self.selling_price, 2),
            "unit_cost": round(self.unit_cost, 2),
            "waste_disposal_cost": round(self.waste_disposal_cost, 2),
            "shortage_penalty": round(self.shortage_penalty, 2),
            "perishability_hours": round(self.perishability_hours, 1),
            "max_daily_capacity": self.max_daily_capacity,
            "is_active": self.is_active,
            "approval_status": self.approval_status,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
        }


class CanteenRecord(db.Model):
    """Immutable daily service record with derived reconciliation & censoring flags."""

    __tablename__ = "canteen_records"

    id = db.Column(db.Integer, primary_key=True)
    service_date = db.Column(db.Date, nullable=False, index=True)
    meal_slot = db.Column(db.String(32), nullable=False, index=True)
    item_id = db.Column(db.String(64), nullable=False, index=True)
    units_prepared = db.Column(db.Integer, nullable=False)
    units_sold = db.Column(db.Integer, nullable=False)
    leftover_units = db.Column(db.Integer, nullable=False)
    other_movement_units = db.Column(db.Integer, default=0, nullable=False)
    price_band = db.Column(db.String(32), nullable=False)
    event_flag = db.Column(db.Integer, default=0, nullable=False)
    day_type = db.Column(db.String(32), nullable=False)

    # Provenance & Derived Quality Metadata
    data_provenance = db.Column(
        db.String(32), default="SYNTHETIC_DEMO", nullable=False, index=True
    )
    upload_batch_id = db.Column(db.String(64), nullable=True)
    reconciliation_diff = db.Column(db.Integer, default=0, nullable=False)
    reconciliation_status = db.Column(db.String(24), default="MATCH", nullable=False)
    stockout_censored = db.Column(db.Boolean, default=False, nullable=False)
    notes = db.Column(db.String(255), default="", nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "service_date": self.service_date.isoformat(),
            "meal_slot": self.meal_slot,
            "item_id": self.item_id,
            "units_prepared": self.units_prepared,
            "units_sold": self.units_sold,
            "leftover_units": self.leftover_units,
            "other_movement_units": self.other_movement_units,
            "price_band": self.price_band,
            "event_flag": self.event_flag,
            "day_type": self.day_type,
            "data_provenance": self.data_provenance,
            "upload_batch_id": self.upload_batch_id,
            "reconciliation_diff": self.reconciliation_diff,
            "reconciliation_status": self.reconciliation_status,
            "stockout_censored": self.stockout_censored,
            "notes": self.notes,
        }


class ClosureDay(db.Model):
    """Manual correction for unusual closure days (NFR-03) without mutating raw logs."""

    __tablename__ = "closure_days"

    id = db.Column(db.Integer, primary_key=True)
    closure_date = db.Column(db.Date, nullable=False, index=True)
    meal_slot = db.Column(db.String(32), default="ALL", nullable=False)
    reason = db.Column(db.String(200), nullable=False)
    marked_by = db.Column(db.String(80), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "closure_date": self.closure_date.isoformat(),
            "meal_slot": self.meal_slot,
            "reason": self.reason,
            "marked_by": self.marked_by,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class RecommendationOverride(db.Model):
    """Manager confirmation, edit, or cancellation of preparation quantities (FR-05)."""

    __tablename__ = "recommendation_overrides"

    id = db.Column(db.Integer, primary_key=True)
    target_date = db.Column(db.Date, nullable=False, index=True)
    meal_slot = db.Column(db.String(32), nullable=False)
    item_id = db.Column(db.String(64), nullable=False, index=True)
    model_forecast_p50 = db.Column(db.Float, nullable=False)
    uncertainty_p10 = db.Column(db.Float, nullable=False)
    uncertainty_p90 = db.Column(db.Float, nullable=False)
    system_recommended_qty = db.Column(db.Integer, nullable=False)
    manager_final_qty = db.Column(db.Integer, nullable=False)
    action_status = db.Column(
        db.String(24), nullable=False
    )  # CONFIRMED | EDITED | CANCELLED
    reason = db.Column(db.String(255), nullable=False)
    admin_username = db.Column(db.String(80), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "target_date": self.target_date.isoformat(),
            "meal_slot": self.meal_slot,
            "item_id": self.item_id,
            "model_forecast_p50": round(self.model_forecast_p50, 1),
            "uncertainty_p10": round(self.uncertainty_p10, 1),
            "uncertainty_p90": round(self.uncertainty_p90, 1),
            "system_recommended_qty": self.system_recommended_qty,
            "manager_final_qty": self.manager_final_qty,
            "action_status": self.action_status,
            "reason": self.reason,
            "admin_username": self.admin_username,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


class AppSetting(db.Model):
    """Persistent application settings & team/mentor configuration."""

    __tablename__ = "app_settings"

    key = db.Column(db.String(64), primary_key=True)
    value = db.Column(db.String(255), nullable=False)
    updated_at = db.Column(
        db.DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class AuditLog(db.Model):
    """Timestamped audit trail for authentication, uploads, overrides & settings."""

    __tablename__ = "audit_logs"

    id = db.Column(db.Integer, primary_key=True)
    actor = db.Column(db.String(80), nullable=False)
    event_type = db.Column(db.String(64), nullable=False, index=True)
    entity = db.Column(db.String(120), nullable=False)
    details = db.Column(db.Text, default="", nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utcnow, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "actor": self.actor,
            "event_type": self.event_type,
            "entity": self.entity,
            "details": self.details,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }
