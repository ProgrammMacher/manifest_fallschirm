from __future__ import annotations

from contextlib import closing
from pathlib import Path
import sqlite3

from alembic import command
from flask import Flask
from flask_migrate import Migrate


ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "tests" / "fixtures" / "upgrade_schemas" / "20261218_invoice_pricing_period.sql"
REVISION = "20261219_loadentry_aff_single"
PREVIOUS = "20261218_invoice_pricing_period"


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
        connection.execute(
            "INSERT INTO load_entry (id, load_id, person_id, status_code) "
            "VALUES (1, 1, 1, 'Schueler-Aff-2')"
        )
        connection.execute(
            "INSERT INTO invoice (id, person_id, created_at, total_amount, stage, "
            "is_deleted, seq_number, invoice_year) "
            "VALUES (1, 1, '2026-01-01 10:00:00', 290, 'final', 0, 63, 2026)"
        )
        connection.commit()


def _invoice_row(path):
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute(
            "SELECT person_id, total_amount, stage, seq_number, invoice_year "
            "FROM invoice WHERE id = 1"
        ).fetchone()


def _columns(path, table):
    with closing(sqlite3.connect(path)) as connection:
        return {row[1]: row for row in connection.execute(f"PRAGMA table_info({table})")}


def test_aff_single_column_added_nullable_without_default(tmp_path):
    path = tmp_path / "existing.db"
    _fixture_database(path)
    assert "is_aff_single" not in _columns(path, "load_entry")

    app = _migration_app(path)
    try:
        with app.app_context():
            command.upgrade(_config(app), REVISION)
        columns = _columns(path, "load_entry")
        assert "is_aff_single" in columns
        # nullable (NOT NULL flag == 0), kein Default erzwungen
        assert columns["is_aff_single"][3] == 0
        assert columns["is_aff_single"][4] is None
        with closing(sqlite3.connect(path)) as connection:
            assert connection.execute(
                "SELECT is_aff_single, status_code FROM load_entry WHERE id = 1"
            ).fetchone() == (None, "Schueler-Aff-2")
        assert _invoice_row(path) == (1, 290, "final", 63, 2026)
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
            assert "is_aff_single" in _columns(path, "load_entry")
            command.downgrade(config, PREVIOUS)
        assert "is_aff_single" not in _columns(path, "load_entry")
        with closing(sqlite3.connect(path)) as connection:
            assert connection.execute(
                "SELECT id, status_code FROM load_entry WHERE id = 1"
            ).fetchone() == (1, "Schueler-Aff-2")
        assert _invoice_row(path) == (1, 290, "final", 63, 2026)
    finally:
        _dispose(app)
