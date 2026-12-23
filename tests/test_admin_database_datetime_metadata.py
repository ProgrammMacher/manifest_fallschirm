from __future__ import annotations

import json
from datetime import datetime

import pytest


@pytest.fixture()
def database_admin_app(tmp_path, monkeypatch):
    runtime_home = tmp_path / "runtime"
    runtime_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime_home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(tmp_path / "manifest.db"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")

    from app import create_app

    app = create_app()
    app.config.update(TESTING=True)
    return app


@pytest.fixture()
def settings_metadata_dir(tmp_path, monkeypatch):
    from app.helpers import app_settings

    monkeypatch.setattr(app_settings, "_SETTINGS_DIR", str(tmp_path))
    return tmp_path


def test_database_operation_metadata_are_parsed_from_iso_json(settings_metadata_dir):
    from app.helpers import app_settings

    metadata = {
        "database_operations": {
            "last_backup": {"created_at": "2026-12-07T11:05:31", "file": "backup.db"},
            "last_archive": {"created_at": "2026-12-06T10:04:03Z", "file": "archive.db"},
            "last_import": {"finished_at": "2026-12-05T09:03:02", "status": "success"},
        }
    }
    (settings_metadata_dir / "app_settings.json").write_text(
        json.dumps(metadata), encoding="utf-8"
    )

    backup = app_settings.get_last_backup()
    archive = app_settings.get_last_archive()
    imported = app_settings.get_last_import()

    assert backup["created_at"] == datetime(2026, 12, 7, 11, 5, 31)
    assert archive["created_at"].isoformat() == "2026-12-06T10:04:03+00:00"
    assert imported["finished_at"] == datetime(2026, 12, 5, 9, 3, 2)

    stored = json.loads((settings_metadata_dir / "app_settings.json").read_text(encoding="utf-8"))
    assert stored["database_operations"]["last_backup"]["created_at"] == "2026-12-07T11:05:31"
    assert isinstance(stored["database_operations"]["last_backup"]["created_at"], str)


def test_admin_database_page_renders_backup_archive_and_import_dates(
    database_admin_app, settings_metadata_dir
):
    metadata = {
        "database_operations": {
            "last_backup": {"created_at": "2026-12-07T11:05:31", "file": "backup.db"},
            "last_archive": {"year": 2026, "created_at": "2026-12-06T10:04:03"},
            "last_import": {"status": "success", "finished_at": "2026-12-05T09:03:02"},
        }
    }
    (settings_metadata_dir / "app_settings.json").write_text(
        json.dumps(metadata), encoding="utf-8"
    )

    with database_admin_app.test_client() as client:
        with client.session_transaction() as session:
            session["is_admin"] = True
        response = client.get("/admin/database/")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "07.12.2026 um 11:05" in body
    assert "06.12.2026 um 10:04" in body
    assert "05.12.2026 um 09:03" in body
    assert "backup.db" in body
    assert "2026" in body
    assert "success" in body
    assert 'id="dbBackupFileDetails" class="collapse' in body
    assert 'data-bs-target="#dbBackupFileDetails"' in body


def test_local_datetime_filter_handles_iso_and_invalid_strings(database_admin_app):
    from app import _to_local

    with database_admin_app.app_context():
        display = database_admin_app.jinja_env.filters["datetimeformat_display"]
        assert display("2026-12-07T11:05:31") == "07.12.2026 um 11:05"
        assert display("not-a-date") == ""
        assert _to_local("2026-12-07T11:05:31").tzinfo is not None
        assert _to_local("not-a-date") is None