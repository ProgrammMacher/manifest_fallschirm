from __future__ import annotations

from contextlib import closing
from pathlib import Path
import sqlite3

import pytest
from alembic import command
from flask import Flask
from flask_migrate import Migrate


ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "tests" / "fixtures" / "upgrade_schemas" / "20261216_course_tables.sql"
REVISION = "20261217_loadentry_aff_repeat"
PREVIOUS = "20261216_course_tables"


def _migration_app(path):
    import sys

    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from app import db

    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{path.as_posix()}"
    db.init_app(app)
    Migrate(app, db)
    return app


def _config(app):
    return app.extensions["migrate"].migrate.get_config(str(ROOT / "migrations"))


def _dispose(app):
    with app.app_context():
        from app import db

        db.session.remove()
        db.engine.dispose()


def _fixture_database(path):
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(SNAPSHOT.read_text(encoding="utf-8"))
        # Bestehender Load-Eintrag OHNE is_aff_repeat (Spalte existiert noch nicht).
        connection.execute(
            "INSERT INTO load_entry (id, load_id, person_id, status_code) "
            "VALUES (1, 1, 1, 'Schueler-Aff-1')"
        )
        connection.commit()


def _columns(path, table):
    with closing(sqlite3.connect(path)) as connection:
        return {row[1] for row in connection.execute(f"PRAGMA table_info({table})")}


def test_is_aff_repeat_column_added_with_default_false(tmp_path):
    path = tmp_path / "existing.db"
    _fixture_database(path)
    assert "is_aff_repeat" not in _columns(path, "load_entry")

    app = _migration_app(path)
    try:
        with app.app_context():
            command.upgrade(_config(app), REVISION)

        assert "is_aff_repeat" in _columns(path, "load_entry")
        with closing(sqlite3.connect(path)) as connection:
            # Bestandszeile erhält Standardwert 0 (regular), wird nicht umklassifiziert.
            assert connection.execute(
                "SELECT is_aff_repeat FROM load_entry WHERE id = 1"
            ).fetchone() == (0,)
            # Neue Zeile ohne Angabe ebenfalls 0.
            connection.execute(
                "INSERT INTO load_entry (id, load_id, person_id, status_code) "
                "VALUES (2, 1, 1, 'Schueler-Aff-2')"
            )
            assert connection.execute(
                "SELECT is_aff_repeat FROM load_entry WHERE id = 2"
            ).fetchone() == (0,)
    finally:
        _dispose(app)


def test_downgrade_drops_column_and_keeps_rows(tmp_path):
    path = tmp_path / "existing.db"
    _fixture_database(path)
    app = _migration_app(path)
    try:
        with app.app_context():
            config = _config(app)
            command.upgrade(config, REVISION)
            assert "is_aff_repeat" in _columns(path, "load_entry")
            command.downgrade(config, PREVIOUS)
        assert "is_aff_repeat" not in _columns(path, "load_entry")
        with closing(sqlite3.connect(path)) as connection:
            # Datenzeile bleibt erhalten.
            assert connection.execute(
                "SELECT id, status_code FROM load_entry WHERE id = 1"
            ).fetchone() == (1, "Schueler-Aff-1")
    finally:
        _dispose(app)
