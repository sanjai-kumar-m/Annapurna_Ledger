import argparse
import getpass
import os
from app import create_app
from app.auth import hash_password, log_audit, validate_password_strength
from app.models import AdminUser, db


def cli_init_admin(app):
    with app.app_context():
        username = input("Enter new admin username: ").strip()
        if len(username) < 4:
            print("Error: Username must be at least 4 characters.")
            return
        if AdminUser.query.filter_by(username=username).first():
            print(f"Error: User '{username}' already exists.")
            return
        password = getpass.getpass("Enter password (min 8 chars, letters + numbers): ")
        confirm = getpass.getpass("Confirm password: ")
        if password != confirm:
            print("Error: Passwords do not match.")
            return
        ok, msg = validate_password_strength(password)
        if not ok:
            print(f"Error: {msg}")
            return
        db.session.add(
            AdminUser(
                username=username,
                password_hash=hash_password(password),
                is_demo_account=False,
            )
        )
        log_audit(username, "ADMIN_CREATED_CLI", username, "Created via run.py --init-admin.")
        db.session.commit()
        print(f"Success: Primary admin '{username}' created.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Smart Canteen Food Waste Planner (ML-05)")
    parser.add_argument("--init-admin", action="store_true", help="Create a primary admin interactively")
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", 5000)))
    args = parser.parse_args()

    application = create_app()
    if args.init_admin:
        cli_init_admin(application)
    else:
        application.run(
            host=args.host,
            port=args.port,
            debug=os.environ.get("FLASK_ENV") != "production",
        )
