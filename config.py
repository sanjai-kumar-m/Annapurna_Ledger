import os
import secrets
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _database_uri() -> str:
    raw = os.environ.get(
        "DATABASE_URL",
        f"sqlite:///{(BASE_DIR / 'instance' / 'canteen.db').as_posix()}",
    )
    if raw.startswith("postgres://"):
        raw = raw.replace("postgres://", "postgresql://", 1)
    return raw


class Config:
    """Application configuration loaded from environment variables."""

    SECRET_KEY = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
    SQLALCHEMY_DATABASE_URI = _database_uri()
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Session & Cookie Hardening
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = os.environ.get("FLASK_ENV") == "production"
    PERMANENT_SESSION_LIFETIME = 60 * 60 * 8  # 8 hours

    # Initial Admin Setup from Env (never hardcode real passwords)
    ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "").strip()
    ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "")

    # Optional Demo-Only Account (explicitly flagged in UI)
    ENABLE_DEMO_LOGIN = os.environ.get("ENABLE_DEMO_LOGIN", "true").lower() == "true"
    DEMO_ADMIN_USERNAME = os.environ.get("DEMO_ADMIN_USERNAME", "demo_manager").strip()
    DEMO_ADMIN_PASSWORD = os.environ.get("DEMO_ADMIN_PASSWORD", "")

    # Team / Mentor defaults
    TEAM_ID = os.environ.get("TEAM_ID", "UNASSIGNED").strip()
    MENTOR_NAME = os.environ.get("MENTOR_NAME", "UNASSIGNED").strip()

    # Paths
    DATA_DIR = BASE_DIR / "data"
    EXTERNAL_DATA_DIR = DATA_DIR / "external"
    DEMO_DATA_DIR = DATA_DIR / "demo"
    PROCESSED_DATA_DIR = DATA_DIR / "processed"
    ARTIFACTS_DIR = BASE_DIR / "artifacts"
    EDA_DIR = ARTIFACTS_DIR / "eda"
    MODELS_DIR = ARTIFACTS_DIR / "models"

    # Required Canonical Columns (ML-05)
    REQUIRED_COLUMNS = [
        "service_date",
        "meal_slot",
        "item_id",
        "units_prepared",
        "units_sold",
        "leftover_units",
        "price_band",
        "event_flag",
        "day_type",
    ]
    ALLOWED_MEAL_SLOTS = ["Breakfast", "Lunch", "Snacks", "Dinner"]
    ALLOWED_PRICE_BANDS = ["Budget", "Standard", "Premium"]
    ALLOWED_DAY_TYPES = ["Weekday", "Weekend", "Exam", "Holiday", "Rainy"]
    ALLOWED_PROVENANCE = [
        "SYNTHETIC_DEMO",
        "OBSERVED_SPOT_COUNT",
        "CANTEEN_UPLOADED",
    ]
