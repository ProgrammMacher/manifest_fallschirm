from __future__ import annotations

from contextlib import closing
from pathlib import Path
import sqlite3

from alembic import command
from flask import Flask
from flask_migrate import Migrate


ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "tests" / "fixtures" / "upgrade_schemas" / "20261217_loadentry_aff_repeat.sql"
REVISION = "20261218_invoice_pricing_period"
PREVIOUS = "20261217_loadentry_aff_repeat"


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
        # Bestehende (historische) Rechnung ohne Preisperiodenkennung.
        connection.execute(
            "INSERT INTO invoice (id, person_id, created_at, total_amount) "
            "VALUES (1, 1, '2026-11-03 09:00:00', 100.00)"
        )
        connection.execute(
            "INSERT INTO billing_price_period (id, name, valid_from) "
            "VALUES (7, 'Testperiode', '2026-01-01')"
        )
        connection.commit()


def _columns(path, table):
    with closing(sqlite3.connect(path)) as connection:
        return {row[1]: row for row in connection.execute(f"PRAGMA table_info({table})")}


def _index_names(path, table):
    with closing(sqlite3.connect(path)) as connection:
        return {row[1] for row in connection.execute(f"PRAGMA index_list({table})")}


def _fk_targets(path, table):
    with closing(sqlite3.connect(path)) as connection:
        return {row[2] for row in connection.execute(f"PRAGMA foreign_key_list({table})")}


def test_pricing_period_column_added_nullable_with_fk_and_index(tmp_path):
    path = tmp_path / "existing.db"
    _fixture_database(path)
    assert "pricing_period_id" not in _columns(path, "invoice")

    app = _migration_app(path)
    try:
        with app.app_context():
            command.upgrade(_config(app), REVISION)

        columns = _columns(path, "invoice")
        assert "pricing_period_id" in columns
        # nullable: NOT NULL flag (index 3) == 0
        assert columns["pricing_period_id"][3] == 0
        assert "ix_invoice_pricing_period_id" in _index_names(path, "invoice")
        assert "billing_price_period" in _fk_targets(path, "invoice")

        with closing(sqlite3.connect(path)) as connection:
            # Bestandsrechnung bleibt unverändert und erhält NULL.
            row = connection.execute(
                "SELECT pricing_period_id, total_amount, created_at FROM invoice WHERE id = 1"
            ).fetchone()
            assert row[0] is None
            assert row[1] == 100.0
            assert row[2] == "2026-11-03 09:00:00"
            # Neue Zuordnung lässt sich speichern.
            connection.execute("UPDATE invoice SET pricing_period_id = 7 WHERE id = 1")
            assert connection.execute(
                "SELECT pricing_period_id FROM invoice WHERE id = 1"
            ).fetchone() == (7,)
    finally:
        _dispose(app)


def test_downgrade_drops_column_and_keeps_invoice_data(tmp_path):
    path = tmp_path / "existing.db"
    _fixture_database(path)
    app = _migration_app(path)
    try:
        with app.app_context():
            config = _config(app)
            command.upgrade(config, REVISION)
            assert "pricing_period_id" in _columns(path, "invoice")
            command.downgrade(config, PREVIOUS)
        assert "pricing_period_id" not in _columns(path, "invoice")
        with closing(sqlite3.connect(path)) as connection:
            row = connection.execute(
                "SELECT id, total_amount, created_at FROM invoice WHERE id = 1"
            ).fetchone()
            assert row == (1, 100.0, "2026-11-03 09:00:00")
    finally:
        _dispose(app)
