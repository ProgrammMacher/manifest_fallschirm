from __future__ import annotations

import os
import re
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
    return tmp_path / "ProgramData" / "ManifestFallschirm" / "data" / "database" / "manifest.db"


def _active_status_html(html: str) -> str:
    return html.split("<!-- AKTIVE DATENBANK", 1)[1].split("<!-- STATUS", 1)[0]


def _database_content(html: str) -> str:
    return html.split('<div class="container-fluid py-2 database-admin">', 1)[1].split(
        "<!-- ✅ Bestätigungsdialog", 1
    )[0]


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
    status_html = _active_status_html(html)
    assert "Aktive Datenbank:" in html
    assert os.path.abspath(str(standard)) in html
    assert "Standarddatenbank (ProgramData)" in html
    assert "Standarddatenbank (ProgramData) wird verwendet." in status_html
    assert "border-success" in status_html
    assert "text-bg-success" in status_html
    assert "Es wird nicht die Standarddatenbank verwendet." not in status_html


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
    status_html = _active_status_html(html)
    assert os.path.abspath(str(custom)) in html
    assert "Benutzerdefinierte Datenbank" in html
    assert "Es wird nicht die Standarddatenbank verwendet." in status_html
    assert "Standard:" in status_html
    assert "border-danger" in status_html
    assert "text-bg-danger" in status_html
    assert "alert-danger" in status_html


def test_database_page_identifies_development_database(admin_app, tmp_path):
    from app.routes import admin_database

    dev_db = tmp_path / "runtime" / "data" / "database" / "manifest.db"
    admin_app.config["DATABASE_PATH"] = str(dev_db)
    admin_app.config["MANIFEST_ENV"] = "development"

    with admin_app.app_context():
        info = admin_database._active_db_info()

    assert info["kind"] == "development"
    assert info["label"] == "Entwicklungsdatenbank (Projektordner)"
    assert info["is_standard"] is False

    html = _admin_client(admin_app).get("/admin/database/").get_data(as_text=True)
    status_html = _active_status_html(html)
    assert "Entwicklungsdatenbank (Projektordner)" in status_html
    assert "Dies ist die Entwicklungsdatenbank." in status_html
    assert "Es wird nicht die Standarddatenbank verwendet." in status_html
    assert os.path.abspath(str(_standard_db_path(tmp_path))) in status_html
    assert "border-warning" in status_html
    assert "text-bg-warning" in status_html
    assert "alert-warning" in status_html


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


def test_database_page_preserves_forms_paths_and_import_confirmation(admin_app):
    active_path = admin_app.config["DATABASE_PATH"]
    active_path = str(Path(active_path).parent / "database" / "manifest.db")
    admin_app.config["DATABASE_PATH"] = active_path

    response = _admin_client(admin_app).get("/admin/database/")
    assert response.status_code == 200
    html = response.get_data(as_text=True)

    assert '<form method="post" action="/admin/database/backup">' in html
    assert '<form method="post" action="/admin/database/archive"' in html
    assert 'href="/admin/database/export"' in html
    import_tag = re.search(r'<form\b[^>]*id="dbImportForm"[^>]*>', html).group(0)
    assert 'method="post"' in import_tag
    assert 'action="/admin/database/import"' in import_tag
    assert 'enctype="multipart/form-data"' in import_tag

    year_input = re.search(r'<input\b[^>]*type="number"[^>]*>', html).group(0)
    assert 'name="year"' in year_input
    assert "required" in year_input
    file_input = re.search(r'<input\b[^>]*type="file"[^>]*>', html).group(0)
    assert 'name="db_file"' in file_input
    assert 'accept=".db"' in file_input
    assert "required" in file_input

    assert os.path.abspath(active_path) in html
    assert html.count(os.path.abspath(active_path)) >= 2
    assert r"data\manifest.db" not in html
    assert "Achtung: Die aktive Datenbank wird ersetzt. Vorher wird automatisch eine Sicherung erstellt." in html
    assert "Aktueller Pfad:" in html
    assert 'const form = document.getElementById("dbImportForm");' in html
    assert 'form.addEventListener("submit"' in html
    assert "const ok = confirm(" in html
    assert "e.preventDefault();" in html

    for label in ("Jetzt sichern", "Exportieren", "Archiv erstellen", "Datenbank laden"):
        assert label in html


def test_database_page_info_buttons_are_independent_and_accessible(admin_app, monkeypatch):
    monkeypatch.setattr(
        "app.routes.admin_database.get_last_backup",
        lambda: {"file": "backup.db"},
    )
    monkeypatch.setattr(
        "app.routes.admin_database.get_last_archive",
        lambda: {"year": 2026, "file": "archive.db"},
    )
    monkeypatch.setattr(
        "app.routes.admin_database.get_last_import",
        lambda: {"status": "success"},
    )

    html = _admin_client(admin_app).get("/admin/database/").get_data(as_text=True)
    content = _database_content(html)
    targets = re.findall(r'data-bs-target="#([^"]+)"', content)
    expected = {
        "dbBackupFileDetails",
        "dbArchiveFileDetails",
        "dbBackupInfo",
        "dbExportInfo",
        "dbArchiveInfo",
        "dbImportInfo",
    }

    assert expected.issubset(set(targets))
    assert len(targets) == len(set(targets))
    assert "data-bs-parent" not in content
    buttons = re.findall(r'<button\b[^>]*data-bs-toggle="collapse"[^>]*>', content)
    assert len(buttons) >= len(expected)
    for button in buttons:
        assert 'type="button"' in button
        assert 'aria-expanded="false"' in button
        assert "aria-label=" in button
        assert "aria-controls=" in button

    for target in expected:
        assert f'aria-controls="{target}"' in content
        assert f'id="{target}" class="collapse' in content
        assert f'class="collapse show"' not in content

    assert "Erstellt eine Kopie der aktuellen Datenbank im Sicherungsordner." in content
    assert "Lädt die vollständige Datenbank herunter." in content
    assert "Erstellt eine separate Archivdatenbank für das ausgewählte Jahr." in content
    assert "Mit dieser Funktion kann eine Datenbank von einem anderen Rechner übernommen werden." in content


def test_database_page_missing_status_and_responsive_markup(admin_app, monkeypatch):
    monkeypatch.setattr("app.routes.admin_database.get_last_backup", lambda: None)
    monkeypatch.setattr("app.routes.admin_database.get_last_archive", lambda: None)
    monkeypatch.setattr("app.routes.admin_database.get_last_import", lambda: None)
    admin_app.config["DATABASE_PATH"] = (
        r"C:\sehr\langer\pfad\mit\vielen\unterordnern\database\manifest.db"
    )

    response = _admin_client(admin_app).get("/admin/database/")
    assert response.status_code == 200
    content = _database_content(response.get_data(as_text=True))

    assert "Keine Sicherung vorhanden" in content
    assert "Kein Jahresarchiv vorhanden" in content
    assert "Kein Import vorhanden" in content
    assert content.count("col-12 col-md-4") == 3
    assert content.count("col-12 col-lg-6 d-flex") == 2
    assert "col-12 col-sm-4 col-md-3 col-lg-2" in content
    assert "col-12 col-lg-9" in content
    assert "col-12 col-lg-3" in content

    assert "overflow-wrap: anywhere" in content
    assert "word-break: break-word" in content
    assert "min-width: 0" in content
    assert "@media (max-width: 575.98px)" in content
    assert ".database-admin .db-action-button { width: 100%; }" in content
    assert content.count("db-path") >= 3
    assert "mb-4" not in content
