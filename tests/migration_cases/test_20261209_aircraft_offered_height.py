from __future__ import annotations

from contextlib import closing
from pathlib import Path
import sqlite3

import pytest
from alembic import command
from flask import Flask
from flask_migrate import Migrate


ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "tests" / "fixtures" / "upgrade_schemas" / "20261208_invoice_number_per_year.sql"
REVISION = "20261209_aircraft_offered_height"
PREVIOUS = "20261208_invoice_number_per_year"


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
            "INSERT INTO aircraft (id, type, registration, seats) VALUES (1, 'Test', 'D-MIG', 4)"
        )
        connection.commit()


def _table_names(path):
    with closing(sqlite3.connect(path)) as connection:
        return {row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}


def test_offered_height_table_is_created_and_aircraft_kept(tmp_path):
    path = tmp_path / "existing.db"
    _fixture_database(path)
    assert "aircraft_offered_height" not in _table_names(path)

    app = _migration_app(path)
    try:
        with app.app_context():
            command.upgrade(_config(app), REVISION)

        assert "aircraft_offered_height" in _table_names(path)
        with closing(sqlite3.connect(path)) as connection:
            # Bestehendes Aircraft bleibt unverändert erhalten.
            assert connection.execute(
                "SELECT registration FROM aircraft WHERE id = 1"
            ).fetchone() == ("D-MIG",)
            # Zuordnung speichert Höhen pro Aircraft, Eindeutigkeit (aircraft, height).
            connection.execute(
                "INSERT INTO aircraft_offered_height (aircraft_id, height_m) VALUES (1, 3500)"
            )
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(
                    "INSERT INTO aircraft_offered_height (aircraft_id, height_m) VALUES (1, 3500)"
                )
    finally:
        _dispose(app)


def test_downgrade_drops_offered_height_table(tmp_path):
    path = tmp_path / "existing.db"
    _fixture_database(path)
    app = _migration_app(path)
    try:
        with app.app_context():
            config = _config(app)
            command.upgrade(config, REVISION)
            assert "aircraft_offered_height" in _table_names(path)
            command.downgrade(config, PREVIOUS)
        assert "aircraft_offered_height" not in _table_names(path)
    finally:
        _dispose(app)
