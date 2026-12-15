from flask import Flask
from config import Config
from app.auth import ensure_env_admins, get_csrf_token, login_manager
from app.models import db
from app.services.seed_data import (
    seed_default_settings,
    seed_demo_records_if_empty,
    seed_starter_menu,
)


def create_app(test_config: dict | None = None) -> Flask:
    app = Flask(
        __name__,
        template_folder="templates",
        static_folder="static",
    )
    app.config.from_object(Config)
    if test_config:
        app.config.update(test_config)

    # Ensure runtime directories exist
    (Config.ARTIFACTS_DIR / "eda").mkdir(parents=True, exist_ok=True)
    Config.MODELS_DIR.mkdir(parents=True, exist_ok=True)
    Config.DEMO_DATA_DIR.mkdir(parents=True, exist_ok=True)
    Config.PROCESSED_DATA_DIR.mkdir(parents=True, exist_ok=True)
    (app.instance_path and __import__("pathlib").Path(app.instance_path).mkdir(parents=True, exist_ok=True))

    db.init_app(app)
    login_manager.init_app(app)

    @app.context_processor
    def inject_globals():
        return {
            "csrf_token": get_csrf_token,
            "app_name": "Annapurna Ledger",
            "app_subtitle": "Smart Canteen Food Waste Planner (ML-05)",
        }

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    from app.routes.pages import pages_bp
    from app.routes.api import api_bp

    app.register_blueprint(pages_bp)
    app.register_blueprint(api_bp, url_prefix="/api")

    with app.app_context():
        db.create_all()
        if not app.config.get("TESTING"):
            ensure_env_admins()
            seed_default_settings(
                team_id=app.config.get("TEAM_ID", "UNASSIGNED"),
                mentor_name=app.config.get("MENTOR_NAME", "UNASSIGNED"),
            )
            seed_starter_menu()
            seed_demo_records_if_empty(Config.DEMO_DATA_DIR)

    return app
