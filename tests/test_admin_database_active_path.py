from __future__ import annotations

import os
from pathlib import Path

import pytest


@pytest.fixture()
def admin_app(tmp_path, monkeypatch):
    runtime_home = tmp_path / "runtime"
    runtime_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime_home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime_home / "data" / "manifest.db"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "ProgramData"))

    from app import create_app

    app = create_app()
    app.config.update(TESTING=True)
    return app


def _admin_client(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    return client


def _standard_db_path(tmp_path: Path) -> Path:
    return tmp_path / "ProgramData" / "ManifestFallschirm" / "data" / "manifest.db"


def test_database_page_shows_standard_programdata_database(admin_app, tmp_path):
    from app.routes import admin_database

    standard = _standard_db_path(tmp_path)
    standard.parent.mkdir(parents=True, exist_ok=True)
    admin_app.config["DATABASE_PATH"] = str(standard)
    admin_app.config["MANIFEST_ENV"] = "production"

    with admin_app.app_context():
        info = admin_database._active_db_info()

    assert info["path"] == os.path.abspath(str(standard))
    assert info["is_standard"] is True
    assert info["kind"] == "standard"
    assert info["label"] == "Standarddatenbank (ProgramData)"

    html = _admin_client(admin_app).get("/admin/database/").get_data(as_text=True)
    assert "Aktive Datenbank:" in html
    assert os.path.abspath(str(standard)) in html
    assert "Standarddatenbank (ProgramData)" in html
    assert "Es wird nicht die Standarddatenbank verwendet." not in html


def test_database_page_warns_for_custom_database(admin_app, tmp_path):
    from app.routes import admin_database

    custom = tmp_path / "custom" / "andere_datenbank.db"
    custom.parent.mkdir(parents=True, exist_ok=True)
    admin_app.config["DATABASE_PATH"] = str(custom)
    admin_app.config["MANIFEST_ENV"] = "production"

    with admin_app.app_context():
        info = admin_database._active_db_info()

    assert info["is_standard"] is False
    assert info["kind"] == "custom"
    assert info["label"] == "Benutzerdefinierte Datenbank"
    assert info["standard_path"] == os.path.abspath(str(_standard_db_path(tmp_path)))

    html = _admin_client(admin_app).get("/admin/database/").get_data(as_text=True)
    assert os.path.abspath(str(custom)) in html
    assert "Benutzerdefinierte Datenbank" in html
    assert "Es wird nicht die Standarddatenbank verwendet." in html
    assert "Standard:" in html


def test_database_page_identifies_development_database(admin_app, tmp_path):
    from app.routes import admin_database

    dev_db = tmp_path / "runtime" / "data" / "manifest.db"
    admin_app.config["DATABASE_PATH"] = str(dev_db)
    admin_app.config["MANIFEST_ENV"] = "development"

    with admin_app.app_context():
        info = admin_database._active_db_info()

    assert info["kind"] == "development"
    assert info["label"] == "Entwicklungsdatenbank (Projektordner)"
    assert info["is_standard"] is False

    html = _admin_client(admin_app).get("/admin/database/").get_data(as_text=True)
    assert "Entwicklungsdatenbank (Projektordner)" in html
    assert "Dies ist die Entwicklungsdatenbank." in html


def test_export_uses_active_database_path_even_with_custom_filename(admin_app, tmp_path):
    from app.routes import admin_database

    custom = tmp_path / "custom" / "spezial.db"
    custom.parent.mkdir(parents=True, exist_ok=True)
    custom.write_bytes(b"SQLite format 3\x00testinhalt")
    admin_app.config["DATABASE_PATH"] = str(custom)

    with admin_app.app_context():
        assert admin_database._runtime_db_path() == os.path.abspath(str(custom))
        assert admin_database._runtime_data_dir() == os.path.abspath(str(custom.parent))

    response = _admin_client(admin_app).get("/admin/database/export")
    assert response.status_code == 200
    assert response.data.startswith(b"SQLite format 3\x00")
