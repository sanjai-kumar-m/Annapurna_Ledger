import io
import pytest

from app import create_app
from app.auth import hash_password
from app.models import AdminUser, db
from app.services.seed_data import seed_default_settings, seed_demo_records_if_empty, seed_starter_menu
from config import Config


@pytest.fixture()
def client(tmp_path):
    db_file = tmp_path / "test_canteen.db"
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file.as_posix()}",
            "SECRET_KEY": "test-secret-key",
            "ENABLE_DEMO_LOGIN": False,
            "ADMIN_USERNAME": "",
            "ADMIN_PASSWORD": "",
        }
    )
    with app.app_context():
        db.create_all()
        seed_default_settings("TEAM-TEST", "Mentor-Test")
        seed_starter_menu()
        seed_demo_records_if_empty(Config.DEMO_DATA_DIR)
        db.session.add(
            AdminUser(
                username="admin_test",
                password_hash=hash_password("TestPass123"),
                is_demo_account=False,
            )
        )
        db.session.commit()
    with app.test_client() as c:
        yield c


def _login_and_get_csrf(client, username="admin_test", password="TestPass123"):
    resp = client.post("/login", data={"username": username, "password": password}, follow_redirects=True)
    assert resp.status_code == 200
    html = resp.get_data(as_text=True)
    marker = 'name="csrf-token" content="'
    idx = html.find(marker)
    assert idx != -1
    start = idx + len(marker)
    end = html.find('"', start)
    return html[start:end]


def test_unauthenticated_endpoints_blocked(client):
    assert client.get("/api/overview").status_code == 401
    assert client.get("/api/menu").status_code == 401
    r_page = client.get("/", follow_redirects=False)
    assert r_page.status_code == 302
    assert "/login" in r_page.headers["Location"]
    # Setup route locked when primary admin exists
    r_setup = client.get("/setup", follow_redirects=False)
    assert r_setup.status_code == 302


def test_csrf_enforced_and_end_to_end_flows(client):
    csrf = _login_and_get_csrf(client)

    # Missing CSRF rejected
    r_no_csrf = client.post("/api/menu/confirm-all", json={})
    assert r_no_csrf.status_code == 403

    # Confirm starter menu
    r_conf = client.post("/api/menu/confirm-all", json={}, headers={"X-CSRF-Token": csrf})
    assert r_conf.status_code == 200
    assert r_conf.get_json()["confirmed_count"] > 0

    # Add observed spot count
    r_spot = client.post(
        "/api/data/spot-count",
        json={
            "service_date": "2026-12-08",
            "meal_slot": "Breakfast",
            "item_id": "TN_BF_IDLI",
            "units_prepared": 270,
            "units_sold": 265,
            "leftover_units": 5,
            "price_band": "Budget",
            "event_flag": 0,
            "day_type": "Weekday",
            "notes": "Verified spot count test",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r_spot.status_code == 201

    # Save manager override
    r_ov = client.post(
        "/api/recommendations/override",
        json={
            "target_date": "2026-12-09",
            "meal_slot": "Breakfast",
            "item_id": "TN_BF_IDLI",
            "model_forecast_p50": 255.0,
            "uncertainty_p10": 220.0,
            "uncertainty_p90": 290.0,
            "system_recommended_qty": 268,
            "manager_final_qty": 280,
            "action_status": "EDITED",
            "reason": "Orientation batch arriving early",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert r_ov.status_code == 201

    # Export CSV & XLSX
    r_csv = client.get("/api/reports/export?format=csv")
    assert r_csv.status_code == 200
    assert b"service_date" in r_csv.data

    r_xlsx = client.get("/api/reports/export?format=xlsx")
    assert r_xlsx.status_code == 200
    assert r_xlsx.data[:2] == b"PK"

    # Run acceptance tests via API
    r_at = client.post("/api/acceptance/run", json={}, headers={"X-CSRF-Token": csrf})
    assert r_at.status_code == 200
    assert r_at.get_json()["all_passed"] is True
