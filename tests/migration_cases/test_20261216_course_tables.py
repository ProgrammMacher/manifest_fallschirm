from __future__ import annotations

from contextlib import closing
from pathlib import Path
import sqlite3

import pytest
from alembic import command
from flask import Flask
from flask_migrate import Migrate


ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "tests" / "fixtures" / "upgrade_schemas" / "20261209_aircraft_offered_height.sql"
REVISION = "20261216_course_tables"
PREVIOUS = "20261209_aircraft_offered_height"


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


def test_course_tables_created_and_existing_data_kept(tmp_path):
    path = tmp_path / "existing.db"
    _fixture_database(path)
    assert "course" not in _table_names(path)
    assert "course_price" not in _table_names(path)

    app = _migration_app(path)
    try:
        with app.app_context():
            command.upgrade(_config(app), REVISION)

        tables = _table_names(path)
        assert "course" in tables
        assert "course_price" in tables

        with closing(sqlite3.connect(path)) as connection:
            # Bestehendes Aircraft bleibt unverändert erhalten.
            assert connection.execute(
                "SELECT registration FROM aircraft WHERE id = 1"
            ).fetchone() == ("D-MIG",)

            # Kurskennung ist eindeutig.
            connection.execute(
                "INSERT INTO course (code, name, jumps, student_status, is_active, sort_order) "
                "VALUES ('course_ek2', 'Einweisungskurs 2', 2, 'Schüler Ek 2', 1, 20)"
            )
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(
                    "INSERT INTO course (code, name, jumps, student_status, is_active, sort_order) "
                    "VALUES ('course_ek2', 'Doppelt', 2, 'Schüler Ek 2', 1, 20)"
                )

            # Preis je Periode/Kurs ist eindeutig (uq_course_price_period_course).
            connection.execute(
                "INSERT INTO billing_price_period (id, name, valid_from) VALUES (1, 'Test', '2020-01-01')"
            )
            course_id = connection.execute(
                "SELECT id FROM course WHERE code='course_ek2'"
            ).fetchone()[0]
            connection.execute(
                "INSERT INTO course_price (period_id, course_id, price_eur, vat_rate) "
                "VALUES (1, ?, 290.00, 0.00)",
                (course_id,),
            )
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(
                    "INSERT INTO course_price (period_id, course_id, price_eur, vat_rate) "
                    "VALUES (1, ?, 290.00, 0.00)",
                    (course_id,),
                )
    finally:
        _dispose(app)


def test_downgrade_drops_course_tables(tmp_path):
    path = tmp_path / "existing.db"
    _fixture_database(path)
    app = _migration_app(path)
    try:
        with app.app_context():
            config = _config(app)
            command.upgrade(config, REVISION)
            assert "course" in _table_names(path)
            assert "course_price" in _table_names(path)
            command.downgrade(config, PREVIOUS)
        tables = _table_names(path)
        assert "course" not in tables
        assert "course_price" not in tables
    finally:
        _dispose(app)
