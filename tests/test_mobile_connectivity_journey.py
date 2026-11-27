from __future__ import annotations

from datetime import datetime, timedelta
import re
import socket
from urllib.parse import urlparse

import pytest


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(tmp_path))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(tmp_path / "manifest.db"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")
    from app import create_app, db

    app = create_app()
    app.config.update(TESTING=True)
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


@pytest.mark.parametrize(
    ("base_url", "expected"),
    [
        ("https://192.168.1.7", "https://192.168.1.7/loads/display"),
        ("http://192.168.1.7:8080", "http://192.168.1.7:8080/loads/display"),
        ("http://[fd00::7]", "http://[fd00::7]/loads/display"),
        ("http://[fd00::7]:8080", "http://[fd00::7]:8080/loads/display"),
    ],
)
def test_display_url_preserves_request_origin(app, monkeypatch, base_url, expected):
    from app.helpers import app_settings
    from app.services.display_service import build_display_qr_url

    monkeypatch.setattr(app_settings, "get_published_display", lambda: {})
    with app.test_request_context("/", base_url=base_url):
        assert build_display_qr_url() == (True, expected)


def test_localhost_fallback_and_network_failure(app, monkeypatch):
    from app.helpers import app_settings
    from app.services.display_service import build_display_qr_url

    monkeypatch.setattr(app_settings, "get_published_display", lambda: {})
    monkeypatch.setattr(socket, "gethostbyname", lambda hostname: "192.168.10.3")
    with app.test_request_context("/", base_url="http://localhost:5000"):
        assert build_display_qr_url() == (True, "http://192.168.10.3:5000/loads/display")
    monkeypatch.setattr(socket, "gethostbyname", lambda hostname: "127.0.0.1")
    with app.test_request_context("/", base_url="http://[::1]:5000"):
        assert build_display_qr_url() == (False, "")
    def failed_lookup(hostname):
        raise socket.gaierror("name resolution failed")
    monkeypatch.setattr(socket, "gethostbyname", failed_lookup)
    with app.test_request_context("/", base_url="http://localhost:5000"):
        assert build_display_qr_url() == (False, "")


def test_published_url_and_landscape_target(app, monkeypatch):
    from app.helpers import app_settings
    from app.services.display_service import build_display_qr_url, build_local_qr_url

    monkeypatch.setattr(app_settings, "get_published_display", lambda: {"url": "http://10.0.0.5:8080/loads/display"})
    with app.test_request_context("/"):
        assert build_display_qr_url() == (True, "http://10.0.0.5:8080/loads/display")
        assert build_local_qr_url("loads/display-quer") == (True, "http://10.0.0.5:8080/loads/display-quer")


def test_no_local_address_does_not_create_draft(app, monkeypatch):
    from app import db
    from app.models.mobile_person_intake_draft import MobilePersonIntakeDraft
    from app.routes import person

    monkeypatch.setattr(person, "build_local_qr_url", lambda path: (False, ""))
    response = app.test_client().post("/persons/mobile-intake", data={"mode": "jumper"})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.query(MobilePersonIntakeDraft).count() == 0


def test_qr_generation_failure_does_not_create_draft(app, monkeypatch):
    from app.models.mobile_person_intake_draft import MobilePersonIntakeDraft
    from app.routes import person

    monkeypatch.setattr(person, "build_local_qr_url", lambda path: (True, f"http://10.0.0.1/{path}"))
    def fail_qr(data, size):
        raise ValueError("QR generation failed")
    monkeypatch.setattr(person, "generate_qr_png_buffer", fail_qr)
    with pytest.raises(ValueError, match="QR generation failed"):
        app.test_client().post("/persons/mobile-intake", data={"mode": "jumper"})
    with app.app_context():
        assert MobilePersonIntakeDraft.query.count() == 0


def test_mobile_submission_review_and_expiry(app, monkeypatch):
    from app import db
    from app.models.mobile_person_intake_draft import MobilePersonIntakeDraft
    from app.models.person import Person
    from app.routes import person

    monkeypatch.setattr(
        person, "build_local_qr_url", lambda path: (True, f"http://192.168.1.7/{path}")
    )
    client = app.test_client()
    response = client.post("/persons/mobile-intake", data={"mode": "jumper"})
    assert response.status_code == 200
    url = re.search(rb"http://192\.168\.1\.7/persons/mobile-intake/[\w-]+", response.data)
    assert url is not None
    path = urlparse(url.group().decode()).path
    form = client.get(path)
    assert b'name="first_name"' in form.data
    assert b'Pflichtfelder' in form.data
    assert b'beforeunload' in form.data

    invalid = client.post(path, data={"first_name": "Test"})
    assert invalid.status_code == 400
    assert b'value="Test"' in invalid.data
    assert "Nachname ist erforderlich".encode() in invalid.data
    valid = {"first_name": "Test", "last_name": "Springer", "phone": "0123456789", "weight_kg": "80"}
    assert client.post(path, data=valid).status_code == 200
    assert client.post(path, data=valid).status_code == 410
    with app.app_context():
        draft = MobilePersonIntakeDraft.query.one()
        draft_id = draft.id
        assert draft.status == "submitted"
        assert Person.query.count() == 0
    assert b"Test" in client.get(f"/persons/new?mobile_draft_id={draft_id}").data
    response = client.post("/persons/new", data={**valid, "mobile_draft_id": str(draft_id)})
    assert response.status_code == 302
    with app.app_context():
        assert Person.query.filter_by(first_name="Test", last_name="Springer").count() == 1
        assert db.session.get(MobilePersonIntakeDraft, draft_id).status == "accepted"

    response = client.post("/persons/mobile-intake", data={"mode": "jumper"})
    url = re.search(rb"http://192\.168\.1\.7/persons/mobile-intake/[\w-]+", response.data)
    assert url is not None
    expired_path = urlparse(url.group().decode()).path
    with app.app_context():
        draft = MobilePersonIntakeDraft.query.filter_by(status="open").one()
        draft.expires_at = datetime.utcnow() - timedelta(seconds=1)
        db.session.commit()
    expired = client.get(expired_path)
    assert expired.status_code == 410
    assert b"Manifest" in expired.data


def test_wifi_qr_escapes_special_characters():
    from app.helpers.network_utils import build_wifi_qr_data

    assert build_wifi_qr_data("Open", is_open_network=True) == "WIFI:T:nopass;S:Open;;"
    assert build_wifi_qr_data("A;B", "x:y") == r"WIFI:T:WPA;S:A\;B;P:x\:y;;"


def test_wifi_qr_manual_override_and_missing_password(monkeypatch):
    from app.helpers import network_utils

    monkeypatch.setattr(network_utils, "get_manual_wifi_config", lambda: {
        "ssid": "Manual", "password": "secret", "is_open_network": False
    })
    monkeypatch.setattr(network_utils, "get_wlan_info", lambda: ("Auto", "auto-pass", False))
    assert network_utils.get_wifi_qr_string() == (True, "WIFI:T:WPA;S:Manual;P:secret;;")
    monkeypatch.setattr(network_utils, "get_manual_wifi_config", lambda: None)
    monkeypatch.setattr(network_utils, "get_wlan_info", lambda: ("Auto", None, False))
    assert network_utils.get_wifi_qr_string() == (True, "")


def test_connectivity_and_display_routes(app, monkeypatch):
    from app.routes import pwa

    monkeypatch.setattr(pwa, "build_display_qr_url", lambda: (True, "http://10.0.0.1:5000/loads/display"))
    monkeypatch.setattr(pwa, "build_local_qr_url", lambda path: (True, f"http://10.0.0.1:5000/{path}"))
    monkeypatch.setattr(pwa, "get_wifi_qr_string", lambda: (False, ""))
    monkeypatch.setattr(pwa, "get_wlan_info", lambda: (None, None, False))
    monkeypatch.setattr(pwa, "get_effective_wlan_info", lambda: ("auto", None, None, False))
    monkeypatch.setattr(pwa, "get_network_profile", lambda: None)
    from app.helpers import network_utils
    monkeypatch.setattr(network_utils, "get_all_available_wlans_debug", lambda: {})
    client = app.test_client()
    page = client.get("/pwa/connectivity")
    assert page.status_code == 200
    assert b"loads%2Fdisplay-quer" in page.data or b"loads/display-quer" in page.data
    assert "nicht auf Erreichbarkeit geprüft".encode() in page.data
    for path in ("/loads/display", "/loads/display-quer"):
        response = client.get(path)
        assert response.status_code == 200
        assert b'display_auto_refresh.js' in response.data
    qr = client.get("/loads/qr.png", query_string={"data": "http://10.0.0.1:5000/loads/display-quer", "size": 220})
    assert qr.status_code == 200
    assert qr.mimetype == "image/png"
    assert "no-store" in qr.headers["Cache-Control"]
    assert client.get("/loads/qr.png").status_code == 400
