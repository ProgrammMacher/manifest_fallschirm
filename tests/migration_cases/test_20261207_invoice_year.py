from __future__ import annotations

from contextlib import closing
from pathlib import Path
import sqlite3

from alembic import command
from flask import Flask
from flask_migrate import Migrate


ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "tests" / "fixtures" / "upgrade_schemas" / "20261206_membership_data.sql"
REVISION = "20261207_invoice_year"
PREVIOUS = "20261206_membership_data"

# Alle bisherigen Spalten, die sich durch die Migration nicht aendern duerfen.
UNCHANGED_COLUMNS = (
    "id, seq_number, person_id, created_at, total_amount, stage, is_paid, is_deleted, "
    "payment_method, payment_state, email_sent_ok, email_sent_at, document_type, "
    "membership_year, service_date, billing_address_name"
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
            "INSERT INTO invoice (id, person_id, created_at, total_amount, seq_number, stage) "
            "VALUES (?, 1, ?, ?, ?, ?)",
            [
                (10, "2026-01-05 10:00:00", 42.5, 2, "final"),
                (11, "2026-12-04 21:05:36", 150, 1, "final"),
                (12, "2025-12-30 09:00:00", 10, 5, "final"),
                (13, "2026-12-05 08:00:00", 99, None, "draft"),
            ],
        )
        connection.commit()


def _invoice_rows(path):
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute(
            f"SELECT {UNCHANGED_COLUMNS} FROM invoice ORDER BY id"
        ).fetchall()


def test_invoice_year_is_derived_without_touching_existing_data(tmp_path):
    path = tmp_path / "existing.db"
    _fixture_database(path)
    before = _invoice_rows(path)

    app = _migration_app(path)
    try:
        with app.app_context():
            command.upgrade(_config(app), REVISION)

        with closing(sqlite3.connect(path)) as connection:
            assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (REVISION,)
            years = dict(connection.execute("SELECT id, invoice_year FROM invoice").fetchall())
            index_names = {row[1] for row in connection.execute("PRAGMA index_list(invoice)")}

        # Jahr aus created_at, Entwurf bleibt ohne Jahr
        assert years == {10: 2026, 11: 2026, 12: 2025, 13: None}
        # neuer Index vorhanden, bisheriger globaler Index bleibt bestehen
        assert "ux_invoice_year_seq" in index_names
        assert "ix_invoice_seq_number" in index_names
        # id, seq_number und alle bisherigen Fachspalten sind unveraendert
        assert _invoice_rows(path) == before
    finally:
        _dispose(app)


def test_invoice_year_migration_is_idempotent_and_downgrade_keeps_data(tmp_path):
    path = tmp_path / "existing.db"
    _fixture_database(path)
    before = _invoice_rows(path)

    app = _migration_app(path)
    try:
        with app.app_context():
            config = _config(app)
            command.upgrade(config, REVISION)
            command.downgrade(config, PREVIOUS)
            with closing(sqlite3.connect(path)) as connection:
                index_names = {row[1] for row in connection.execute("PRAGMA index_list(invoice)")}
                year = connection.execute("SELECT invoice_year FROM invoice WHERE id = 10").fetchone()[0]
            # Downgrade entfernt nur den Index, die Spalte und ihre Werte bleiben
            assert "ux_invoice_year_seq" not in index_names
            assert year == 2026
            command.upgrade(config, REVISION)

        with closing(sqlite3.connect(path)) as connection:
            assert connection.execute(
                "SELECT invoice_year FROM invoice ORDER BY id"
            ).fetchall() == [(2026,), (2026,), (2025,), (None,)]
        assert _invoice_rows(path) == before
    finally:
        _dispose(app)


def test_year_and_number_index_rejects_duplicate_pair(tmp_path):
    path = tmp_path / "existing.db"
    _fixture_database(path)

    app = _migration_app(path)
    try:
        with app.app_context():
            command.upgrade(_config(app), REVISION)

        with closing(sqlite3.connect(path)) as connection:
            # (invoice_year, seq_number) = (2026, 1) existiert bereits (Rechnung 11).
            # Hinweis Phase A: Der bisherige globale Index auf seq_number bleibt aktiv,
            # daher ist hier nur geprueft, dass das Paar nicht doppelt vergeben werden kann.
            try:
                connection.execute(
                    "INSERT INTO invoice (id, person_id, created_at, total_amount, seq_number, stage, invoice_year) "
                    "VALUES (20, 1, '2026-12-06', 1, 1, 'final', 2026)"
                )
                raised = False
            except sqlite3.IntegrityError:
                raised = True
            assert raised
    finally:
        _dispose(app)
