from flask import Blueprint, current_app, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.auth import (
    authenticate_admin,
    csrf_protect,
    hash_password,
    log_audit,
    logout_admin,
    validate_password_strength,
)
from app.models import AdminUser, AppSetting, db

pages_bp = Blueprint("pages", __name__)


def _has_primary_admin() -> bool:
    return AdminUser.query.filter_by(is_demo_account=False).count() > 0


@pages_bp.route("/setup", methods=["GET", "POST"])
def setup():
    """One-time initial primary admin creation (disabled once a primary admin exists)."""
    if _has_primary_admin():
        return redirect(url_for("pages.login"))

    error = None
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        confirm = request.form.get("confirm_password") or ""

        if len(username) < 4:
            error = "Username must be at least 4 characters."
        elif AdminUser.query.filter_by(username=username).first():
            error = "That username already exists."
        elif password != confirm:
            error = "Passwords do not match."
        else:
            ok, msg = validate_password_strength(password)
            if not ok:
                error = msg
            else:
                user = AdminUser(
                    username=username,
                    password_hash=hash_password(password),
                    is_demo_account=False,
                )
                db.session.add(user)
                log_audit(username, "ADMIN_CREATED", username, "Primary admin initialized via /setup.")
                db.session.commit()
                return redirect(url_for("pages.login", setup="success"))

    return render_template("setup.html", error=error)


@pages_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("pages.dashboard"))

    if AdminUser.query.count() == 0:
        return redirect(url_for("pages.setup"))

    error = None
    notice = (
        "Primary admin account created. Please sign in below."
        if request.args.get("setup") == "success"
        else None
    )

    if request.method == "POST":
        username = request.form.get("username", "")
        password = request.form.get("password", "")
        ok, msg = authenticate_admin(username, password)
        if ok:
            next_url = request.args.get("next")
            if next_url and next_url.startswith("/") and not next_url.startswith("//"):
                return redirect(next_url)
            return redirect(url_for("pages.dashboard"))
        error = msg

    demo_enabled = bool(
        current_app.config.get("ENABLE_DEMO_LOGIN")
        and AdminUser.query.filter_by(is_demo_account=True).count() > 0
    )
    demo_username = current_app.config.get("DEMO_ADMIN_USERNAME", "") if demo_enabled else ""

    return render_template(
        "login.html",
        error=error,
        notice=notice,
        has_primary_admin=_has_primary_admin(),
        demo_enabled=demo_enabled,
        demo_username=demo_username,
    )


@pages_bp.route("/logout", methods=["POST"])
@login_required
@csrf_protect
def logout():
    logout_admin()
    return redirect(url_for("pages.login"))


def _common_page_context(active_page: str) -> dict:
    team_setting = db.session.get(AppSetting, "team_id")
    mentor_setting = db.session.get(AppSetting, "mentor_name")
    return {
        "active_page": active_page,
        "team_id": team_setting.value if team_setting else "UNASSIGNED",
        "mentor_name": mentor_setting.value if mentor_setting else "UNASSIGNED",
        "is_demo_user": bool(getattr(current_user, "is_demo_account", False)),
    }


@pages_bp.route("/")
@login_required
def dashboard():
    return render_template("dashboard.html", **_common_page_context("dashboard"))


@pages_bp.route("/menu")
@login_required
def menu():
    return render_template("menu.html", **_common_page_context("menu"))


@pages_bp.route("/data-quality")
@login_required
def data_quality():
    return render_template("data_quality.html", **_common_page_context("data_quality"))


@pages_bp.route("/forecasting")
@login_required
def forecasting():
    return render_template("forecasting.html", **_common_page_context("forecasting"))


@pages_bp.route("/recommendations")
@login_required
def recommendations():
    return render_template("recommendations.html", **_common_page_context("recommendations"))


@pages_bp.route("/simulator")
@login_required
def simulator():
    return render_template("simulator.html", **_common_page_context("simulator"))


@pages_bp.route("/reports")
@login_required
def reports():
    return render_template("reports.html", **_common_page_context("reports"))


@pages_bp.route("/settings")
@login_required
def settings():
    return render_template("settings.html", **_common_page_context("settings"))
