import hmac
import secrets
from datetime import datetime, timedelta, timezone
from functools import wraps
import bcrypt
from flask import current_app, jsonify, redirect, request, session, url_for
from flask_login import LoginManager, current_user, login_user, logout_user

from app.models import AdminUser, AuditLog, db

login_manager = LoginManager()
login_manager.login_view = "pages.login"


@login_manager.user_loader
def load_user(user_id):
    return db.session.get(AdminUser, int(user_id))


@login_manager.unauthorized_handler
def handle_unauthorized():
    if request.path.startswith("/api/"):
        return jsonify({"error": "Authentication required."}), 401
    if AdminUser.query.count() == 0:
        return redirect(url_for("pages.setup"))
    return redirect(url_for("pages.login", next=request.path))


def hash_password(plain_password: str) -> str:
    return bcrypt.hashpw(plain_password.encode("utf-8"), bcrypt.gensalt()).decode(
        "utf-8"
    )


def verify_password(plain_password: str, password_hash: str) -> bool:
    if not plain_password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"), password_hash.encode("utf-8")
        )
    except ValueError:
        return False


def validate_password_strength(password: str) -> tuple[bool, str]:
    if len(password) < 8:
        return False, "Password must be at least 8 characters long."
    if not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password):
        return False, "Password must contain both letters and numbers."
    return True, ""


def get_csrf_token() -> str:
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def verify_csrf_token() -> bool:
    expected = session.get("csrf_token", "")
    provided = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token", "")
    if not expected or not provided:
        return False
    return hmac.compare_digest(expected, provided)


def csrf_protect(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if request.method in ("POST", "PUT", "PATCH", "DELETE"):
            if not verify_csrf_token():
                if request.path.startswith("/api/"):
                    return jsonify({"error": "Invalid or missing CSRF token."}), 403
                return "Invalid or missing CSRF token.", 403
        return fn(*args, **kwargs)

    return wrapper


def log_audit(actor: str, event_type: str, entity: str, details: str = ""):
    entry = AuditLog(
        actor=actor or "system",
        event_type=event_type,
        entity=entity,
        details=details,
    )
    db.session.add(entry)


def ensure_env_admins():
    """Seed initial admin or optional demo account strictly from environment variables."""
    admin_user = current_app.config.get("ADMIN_USERNAME", "")
    admin_pass = current_app.config.get("ADMIN_PASSWORD", "")
    if admin_user and admin_pass:
        existing = AdminUser.query.filter_by(username=admin_user).first()
        if not existing:
            db.session.add(
                AdminUser(
                    username=admin_user,
                    password_hash=hash_password(admin_pass),
                    is_demo_account=False,
                )
            )
            log_audit(
                "system",
                "ADMIN_SEEDED",
                admin_user,
                "Initial admin seeded from environment configuration.",
            )

    if current_app.config.get("ENABLE_DEMO_LOGIN"):
        demo_user = current_app.config.get("DEMO_ADMIN_USERNAME", "")
        demo_pass = current_app.config.get("DEMO_ADMIN_PASSWORD", "")
        if demo_user and demo_pass:
            existing_demo = AdminUser.query.filter_by(username=demo_user).first()
            if not existing_demo:
                db.session.add(
                    AdminUser(
                        username=demo_user,
                        password_hash=hash_password(demo_pass),
                        is_demo_account=True,
                    )
                )
                log_audit(
                    "system",
                    "DEMO_ADMIN_SEEDED",
                    demo_user,
                    "Demo-only evaluation account seeded from environment variables.",
                )

    db.session.commit()


def authenticate_admin(username: str, password: str) -> tuple[bool, str]:
    username = (username or "").strip()
    if not username or not password:
        return False, "Username and password are required."

    user = AdminUser.query.filter_by(username=username).first()
    now = datetime.now(timezone.utc)

    if user and user.locked_until:
        locked_until = user.locked_until
        if locked_until.tzinfo is None:
            locked_until = locked_until.replace(tzinfo=timezone.utc)
        if locked_until > now:
            remaining = int((locked_until - now).total_seconds() // 60) + 1
            return (
                False,
                f"Account temporarily locked after repeated failures. Try again in {remaining} min.",
            )

    if not user or not verify_password(password, user.password_hash):
        if user:
            user.failed_attempts += 1
            if user.failed_attempts >= 5:
                user.locked_until = now + timedelta(minutes=5)
                user.failed_attempts = 0
            log_audit(username, "LOGIN_FAILED", "auth", "Invalid login attempt.")
            db.session.commit()
        else:
            log_audit(username, "LOGIN_FAILED", "auth", "Unknown username login attempt.")
            db.session.commit()
        # Generic error: never disclose whether username or password alone failed
        return False, "Invalid username or password."

    user.failed_attempts = 0
    user.locked_until = None
    user.last_login_at = now
    session.permanent = True
    login_user(user)
    session["csrf_token"] = secrets.token_urlsafe(32)
    log_audit(
        user.username,
        "LOGIN_SUCCESS",
        "auth",
        f"Authenticated (demo={user.is_demo_account}).",
    )
    db.session.commit()
    return True, "Authenticated."


def logout_admin():
    if current_user.is_authenticated:
        log_audit(current_user.username, "LOGOUT", "auth", "Session ended.")
        db.session.commit()
    logout_user()
    session.clear()
