import re
import threading
import requests
from werkzeug.serving import make_server

from app import create_app
from app.models import db
from app.services.seed_data import (
    seed_default_settings,
    seed_demo_records_if_empty,
    seed_starter_menu,
)
from config import Config


def test_live_http_server_all_pages_and_apis(tmp_path):
    db_file = tmp_path / "live_smoke.db"
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file.as_posix()}",
            "SECRET_KEY": "live-smoke-secret",
            "ENABLE_DEMO_LOGIN": False,
        }
    )
    with app.app_context():
        db.create_all()
        seed_default_settings("TEAM-LIVE", "Mentor-Live")
        seed_starter_menu()
        seed_demo_records_if_empty(Config.DEMO_DATA_DIR)

    server = make_server("127.0.0.1", 0, app)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    base = f"http://127.0.0.1:{port}"
    try:
        sess = requests.Session()
        assert sess.get(f"{base}/api/overview").status_code == 401

        r_setup = sess.post(
            f"{base}/setup",
            data={
                "username": "liveadmin",
                "password": "LivePass123",
                "confirm_password": "LivePass123",
            },
            allow_redirects=True,
        )
        assert r_setup.status_code == 200

        r_login = sess.post(
            f"{base}/login",
            data={"username": "liveadmin", "password": "LivePass123"},
            allow_redirects=True,
        )
        assert r_login.status_code == 200
        match = re.search(r'name="csrf-token"\s+content="([^"]+)"', r_login.text)
        assert match is not None
        csrf = match.group(1)

        for path in [
            "/",
            "/menu",
            "/data-quality",
            "/forecasting",
            "/recommendations",
            "/simulator",
            "/reports",
            "/settings",
        ]:
            resp = sess.get(f"{base}{path}")
            assert resp.status_code == 200, f"Failed on {path}"

        assert sess.get(f"{base}/api/overview").json()["has_data"] is True
        assert sess.get(f"{base}/api/forecast?item_id=TN_BF_IDLI").json()["has_data"] is True
        assert len(sess.get(f"{base}/api/recommendations").json()["recommendations"]) == 25

        r_sim = sess.post(
            f"{base}/api/simulate",
            json={"item_id": "TN_LN_SAMBAR_RICE", "shortage_penalty": 45},
            headers={"X-CSRF-Token": csrf},
        )
        assert r_sim.status_code == 200

        r_at = sess.post(
            f"{base}/api/acceptance/run",
            json={},
            headers={"X-CSRF-Token": csrf},
        )
        assert r_at.status_code == 200
        assert r_at.json()["all_passed"] is True
    finally:
        server.shutdown()
