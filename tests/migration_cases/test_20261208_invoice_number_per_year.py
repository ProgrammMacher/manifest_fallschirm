from __future__ import annotations

from contextlib import closing
from pathlib import Path
import sqlite3

import pytest
from alembic import command
from flask import Flask
from flask_migrate import Migrate


ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "tests" / "fixtures" / "upgrade_schemas" / "20261207_invoice_year.sql"
REVISION = "20261208_invoice_number_per_year"
PREVIOUS = "20261207_invoice_year"

UNCHANGED_COLUMNS = (
    "id, seq_number, invoice_year, person_id, created_at, total_amount, stage, is_paid, "
    "payment_method, payment_state, email_sent_ok, email_sent_at, document_type, membership_year"
)


def _migration_app(path):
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
            "INSERT INTO person (id, first_name, last_name, phone, weight_kg) "
            "VALUES (1, 'Test', 'Person', '123', 70)"
        )
        connection.executemany(
            "INSERT INTO invoice (id, person_id, created_at, total_amount, seq_number, invoice_year, stage) "
            "VALUES (?, 1, ?, ?, ?, ?, ?)",
            [
                (10, "2026-01-05 10:00:00", 42.5, 2, 2026, "final"),
                (11, "2026-12-04 21:05:36", 150, 1, 2026, "final"),
                (12, "2026-12-05 08:00:00", 99, None, None, "draft"),
            ],
        )
        connection.commit()


def _invoice_rows(path):
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute(f"SELECT {UNCHANGED_COLUMNS} FROM invoice ORDER BY id").fetchall()


def _seq_index(path):
    with closing(sqlite3.connect(path)) as connection:
        return {row[1]: bool(row[2]) for row in connection.execute("PRAGMA index_list(invoice)")}


def test_global_unique_index_is_replaced_without_touching_invoices(tmp_path):
    path = tmp_path / "existing.db"
    _fixture_database(path)
    before = _invoice_rows(path)
    assert _seq_index(path)["ix_invoice_seq_number"] is True

    app = _migration_app(path)
    try:
        with app.app_context():
            command.upgrade(_config(app), REVISION)

        indexes = _seq_index(path)
        # globale Eindeutigkeit entfaellt, der Index selbst bleibt (nicht eindeutig)
        assert indexes["ix_invoice_seq_number"] is False
        # Eindeutigkeit gilt nur noch je Rechnungsjahr
        assert indexes["ux_invoice_year_seq"] is True
        # id, seq_number, invoice_year und alle Fachspalten bleiben unveraendert
        assert _invoice_rows(path) == before
    finally:
        _dispose(app)


def test_same_number_is_allowed_in_another_year_but_not_twice_in_one_year(tmp_path):
    path = tmp_path / "existing.db"
    _fixture_database(path)
    app = _migration_app(path)
    try:
        with app.app_context():
            command.upgrade(_config(app), REVISION)

        with closing(sqlite3.connect(path)) as connection:
            insert = (
                "INSERT INTO invoice (id, person_id, created_at, total_amount, seq_number, invoice_year, stage) "
                "VALUES (?, 1, '2027-01-02', 1, ?, ?, 'final')"
            )
            connection.execute(insert, (20, 1, 2027))  # 2027 #1 neben 2026 #1
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(insert, (21, 1, 2027))  # 2027 #1 zweimal
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute(insert, (22, 1, 2026))  # 2026 #1 existiert bereits
    finally:
        _dispose(app)


def test_downgrade_is_refused_when_numbers_repeat_across_years(tmp_path):
    path = tmp_path / "existing.db"
    _fixture_database(path)
    app = _migration_app(path)
    try:
        with app.app_context():
            config = _config(app)
            command.upgrade(config, REVISION)
            with closing(sqlite3.connect(path)) as connection:
                connection.execute(
                    "INSERT INTO invoice (id, person_id, created_at, total_amount, seq_number, invoice_year, stage) "
                    "VALUES (20, 1, '2027-01-02', 1, 1, 2027, 'final')"
                )
                connection.commit()
            with pytest.raises(RuntimeError, match="Downgrade nicht moeglich"):
                command.downgrade(config, PREVIOUS)
    finally:
        _dispose(app)


def test_downgrade_restores_global_unique_index_when_numbers_are_unique(tmp_path):
    path = tmp_path / "existing.db"
    _fixture_database(path)
    app = _migration_app(path)
    try:
        with app.app_context():
            config = _config(app)
            command.upgrade(config, REVISION)
            command.downgrade(config, PREVIOUS)
        assert _seq_index(path)["ix_invoice_seq_number"] is True
    finally:
        _dispose(app)
