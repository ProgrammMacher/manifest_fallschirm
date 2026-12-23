from __future__ import annotations

from pathlib import Path

import pytest


@pytest.fixture()
def guard_paths(tmp_path):
    data_dir = tmp_path / "runtime" / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir, data_dir / "database" / "manifest.db"


def test_existing_installation_markers_detect_backup_report_and_notice(guard_paths):
    from app.helpers import database_creation_guard

    data_dir, database = guard_paths
    assert database_creation_guard.existing_installation_markers(str(database)) == []

    (data_dir / "backup").mkdir()
    assert str(data_dir / "backup") in database_creation_guard.existing_installation_markers(str(database))

    (data_dir / "upgrade_report.txt").write_text("report", encoding="utf-8")
    assert str(data_dir / "upgrade_report.txt") in database_creation_guard.existing_installation_markers(str(database))

    (data_dir / "migration_notice.json").write_text("{}", encoding="utf-8")
    assert str(data_dir / "migration_notice.json") in database_creation_guard.existing_installation_markers(str(database))


def test_fresh_installation_does_not_ask(guard_paths):
    from app.helpers import database_creation_guard

    _data_dir, database = guard_paths
    database_creation_guard.confirm_create_missing_database(
        str(database), confirm=lambda: (_ for _ in ()).throw(AssertionError("must not ask"))
    )


def test_existing_installation_requires_confirmation(guard_paths):
    from app.helpers import database_creation_guard

    data_dir, database = guard_paths
    (data_dir / "backup").mkdir()
    with pytest.raises(database_creation_guard.DatabaseCreationCancelled):
        database_creation_guard.confirm_create_missing_database(
            str(database), confirm=lambda: False
        )
    database_creation_guard.confirm_create_missing_database(
        str(database), confirm=lambda: True
    )


def test_messagebox_yes_is_acceptance_no_and_x_are_rejection():
    from app.helpers import database_creation_guard

    assert database_creation_guard._ask_user("msg", messagebox=lambda *args: 6) is True
    assert database_creation_guard._ask_user("msg", messagebox=lambda *args: 7) is False
    assert database_creation_guard._ask_user("msg", messagebox=lambda *args: 2) is False


def _dispose_database(app):
    from app import db

    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def test_create_app_fresh_database_does_not_show_dialog(tmp_path, monkeypatch):
    runtime_home = tmp_path / "runtime"
    runtime_home.mkdir()
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime_home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime_home / "data" / "manifest.db"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setattr(
        "app.helpers.database_creation_guard._ask_user",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("must not ask")),
    )

    from app import create_app

    app = create_app()
    assert (runtime_home / "data" / "manifest.db").is_file()
    _dispose_database(app)


def test_create_app_existing_database_does_not_show_dialog(tmp_path, monkeypatch):
    runtime_home = tmp_path / "runtime"
    runtime_home.mkdir()
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime_home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime_home / "data" / "manifest.db"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")

    from app import create_app

    create_app()
    monkeypatch.setattr(
        "app.helpers.database_creation_guard._ask_user",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(AssertionError("must not ask")),
    )
    app = create_app()
    assert (runtime_home / "data" / "manifest.db").is_file()
    _dispose_database(app)


def test_create_app_missing_database_with_markers_respects_no(tmp_path, monkeypatch):
    runtime_home = tmp_path / "runtime"
    runtime_home.mkdir()
    database = runtime_home / "data" / "database" / "manifest.db"
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime_home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(database))
    monkeypatch.setenv("MANIFEST_ENV", "dev")

    from app import create_app
    from app.helpers.database_creation_guard import DatabaseCreationCancelled

    create_app_app = create_app()
    _dispose_database(create_app_app)
    (runtime_home / "data" / "backup").mkdir(exist_ok=True)
    database.unlink()

    monkeypatch.setattr("app.helpers.database_creation_guard._ask_user", lambda *_args: False)
    with pytest.raises(DatabaseCreationCancelled):
        create_app()
    assert not database.exists()
    assert not (database.parent / "backup").exists()


def test_create_app_missing_database_with_markers_allows_yes(tmp_path, monkeypatch):
    runtime_home = tmp_path / "runtime"
    runtime_home.mkdir()
    database = runtime_home / "data" / "database" / "manifest.db"
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime_home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(database))
    monkeypatch.setenv("MANIFEST_ENV", "dev")

    from app import create_app

    first_app = create_app()
    _dispose_database(first_app)
    (runtime_home / "data" / "backup").mkdir(exist_ok=True)
    database.unlink()

    monkeypatch.setattr("app.helpers.database_creation_guard._ask_user", lambda *_args: True)
    app = create_app()
    assert database.is_file()
    assert not (database.parent / "backup").exists()
    _dispose_database(app)
