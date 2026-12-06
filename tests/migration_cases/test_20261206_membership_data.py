from __future__ import annotations

from contextlib import closing
from datetime import date
from decimal import Decimal
from pathlib import Path
import smtplib
import socket
import sqlite3

import pytest
from alembic import command
from flask import Flask
from flask_migrate import Migrate


ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "tests" / "fixtures" / "upgrade_schemas" / "20261205_legacy_archive_payload.sql"
REVISION = "20261206_membership_data"
# Nach einem Upgrade auf "heads" steht die Datenbank auf der aktuellen Head-Revision.
HEAD_REVISION = "20261208_invoice_number_per_year"


@pytest.fixture(autouse=True)
def disable_network_and_mail(monkeypatch):
    def blocked(*_args, **_kwargs):
        raise AssertionError("Network and SMTP are disabled for migration tests")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(smtplib, "SMTP", blocked)
    monkeypatch.setattr(smtplib, "SMTP_SSL", blocked)


def _migration_app(path):
    from app import db

    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{path.as_posix()}"
    db.init_app(app)
    Migrate(app, db)
    return app


def _upgrade(app, revision="heads"):
    with app.app_context():
        config = app.extensions["migrate"].migrate.get_config(str(ROOT / "migrations"))
        command.upgrade(config, revision)


def _fixture_database(path):
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(SNAPSHOT.read_text(encoding="utf-8"))
        connection.execute("ALTER TABLE person ADD COLUMN membership_type VARCHAR(10)")
        connection.execute("ALTER TABLE person ADD COLUMN membership_since DATE")
        connection.executemany(
            "INSERT INTO person "
            "(id, first_name, last_name, phone, weight_kg, is_member, is_student, "
            "membership_type, membership_since) VALUES (?, ?, 'Test', '123', 70, ?, ?, ?, ?)",
            [
                (1, "Existing", 1, 0, None, None),
                (2, "Reduced", 1, 0, "reduced", "2015-03-12"),
                (3, "Student", 1, 1, None, "2020-04-15"),
                (4, "Nonmember", 0, 1, None, None),
                (5, "Partial", 1, 0, "reduced", None),
                (6, "Empty", 1, 0, "", ""),
            ],
        )
        connection.execute(
            "INSERT INTO invoice (id, person_id, created_at, total_amount, seq_number) "
            "VALUES (10, 1, '2026-01-01', 42.50, 23)"
        )
        connection.execute(
            "INSERT INTO billing_price_period (id, name, valid_from) "
            "VALUES (10, 'Period', '2026-01-01')"
        )
        connection.commit()


def test_existing_database_upgrade_preserves_values_and_old_invoices(tmp_path):
    path = tmp_path / "existing.db"
    _fixture_database(path)
    app = _migration_app(path)
    try:
        _upgrade(app)
        with closing(sqlite3.connect(path)) as connection:
            assert connection.execute(
                "SELECT version_num FROM alembic_version"
            ).fetchone() == (HEAD_REVISION,)
            assert connection.execute(
                "SELECT id, membership_type, membership_since FROM person ORDER BY id"
            ).fetchall() == [
                (1, "normal", "2027-01-01"),
                (2, "reduced", "2015-03-12"),
                (3, "normal", "2020-04-15"),
                (4, None, None),
                (5, "reduced", "2027-01-01"),
                (6, "normal", "2027-01-01"),
            ]
            assert connection.execute(
                "SELECT seq_number, total_amount, document_type, membership_year, "
                "membership_type_snapshot, membership_months FROM invoice WHERE id = 10"
            ).fetchone() == (23, 42.5, "invoice", None, None, None)
            assert connection.execute(
                "SELECT name, membership_fee_normal, membership_fee_reduced "
                "FROM billing_price_period WHERE id = 10"
            ).fetchone() == ("Period", None, None)

        with app.app_context():
            config = app.extensions["migrate"].migrate.get_config(str(ROOT / "migrations"))
            command.downgrade(config, "20261205_legacy_archive_payload")
            command.upgrade(config, "heads")
        with closing(sqlite3.connect(path)) as connection:
            assert connection.execute(
                "SELECT membership_type, membership_since FROM person WHERE id = 2"
            ).fetchone() == ("reduced", "2015-03-12")
    finally:
        with app.app_context():
            from app import db
            db.session.remove()
            db.engine.dispose()


def test_existing_members_are_initialized_when_columns_are_absent(tmp_path):
    path = tmp_path / "old.db"
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(SNAPSHOT.read_text(encoding="utf-8"))
        connection.executemany(
            "INSERT INTO person (id, first_name, last_name, phone, weight_kg, is_member) "
            "VALUES (?, 'Test', 'Person', '123', 70, ?)",
            [(1, 1), (2, 0)],
        )
        connection.commit()
    app = _migration_app(path)
    try:
        _upgrade(app)
        with closing(sqlite3.connect(path)) as connection:
            assert connection.execute(
                "SELECT membership_type, membership_since FROM person ORDER BY id"
            ).fetchall() == [("normal", "2027-01-01"), (None, None)]
    finally:
        with app.app_context():
            from app import db
            db.session.remove()
            db.engine.dispose()


def test_new_database_initialization_uses_current_schema(tmp_path, monkeypatch):
    from app import create_app, db
    from app.helpers import upgrade_review
    from app.models.person import Person

    home = tmp_path / "new"
    home.mkdir()
    path = home / "manifest.db"
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(path))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "1")
    monkeypatch.setattr(upgrade_review, "database_candidates", lambda *_: [])
    app = create_app()
    try:
        with app.app_context():
            assert db.session.execute(db.text("SELECT version_num FROM alembic_version")).scalar_one() == HEAD_REVISION
            new_member = Person(
                first_name="New", last_name="Member", phone="123", weight_kg=70, is_member=True
            )
            db.session.add(new_member)
            db.session.commit()
            assert new_member.membership_type is None
            assert new_member.membership_since is None
            columns = {
                row[1] for row in db.session.execute(db.text("PRAGMA table_info(invoice)"))
            }
            assert {"document_type", "membership_year", "membership_type_snapshot", "membership_months"} <= columns
    finally:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()


@pytest.mark.parametrize("fail_upgrade", [False, True])
def test_startup_upgrade_preserves_backup_and_rolls_back_on_failure(
    tmp_path, monkeypatch, fail_upgrade
):
    from app import create_app, db
    from app.helpers import upgrade_review

    home = tmp_path / "existing"
    home.mkdir()
    path = home / "manifest.db"
    _fixture_database(path)
    if fail_upgrade:
        with closing(sqlite3.connect(path)) as connection:
            connection.execute(
                "CREATE TRIGGER fail_membership BEFORE UPDATE OF membership_type ON person "
                "BEGIN SELECT RAISE(ABORT, 'test migration failure'); END"
            )
            connection.commit()
    with closing(sqlite3.connect(path)) as connection:
        before = list(connection.iterdump())

    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(path))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "1")
    monkeypatch.setattr(upgrade_review, "database_candidates", lambda *_: [path.resolve()])

    if fail_upgrade:
        with pytest.raises(RuntimeError, match="test migration failure"):
            create_app()
        with closing(sqlite3.connect(path)) as connection:
            assert list(connection.iterdump()) == before
    else:
        app = create_app()
        try:
            with app.app_context():
                from app.services.billing_service import BillingService

                assert db.session.execute(
                    db.text("SELECT version_num FROM alembic_version")
                ).scalar_one() == HEAD_REVISION
                assert db.session.execute(
                    db.text("SELECT membership_type, membership_since FROM person WHERE id = 2")
                ).one() == ("reduced", "2015-03-12")
                invoice = BillingService.create_manual_invoice(
                    person_id=4,
                    service_date=date(2027, 1, 1),
                    manual_lines=[{
                        "description": "Test",
                        "quantity": Decimal("1"),
                        "unit_price_gross": Decimal("25"),
                        "vat_rate": Decimal("19"),
                    }],
                )
                assert invoice is not None
                db.session.commit()
                assert invoice.document_type == "invoice"
                assert invoice.total_amount == Decimal("25.00")
                assert db.session.execute(
                    db.text("SELECT total_amount FROM invoice WHERE id = 10")
                ).scalar_one() == 42.5
        finally:
            with app.app_context():
                db.session.remove()
                db.engine.dispose()

    backups = list((home / "backup").glob("*.db"))
    assert len(backups) == 1
    with closing(sqlite3.connect(backups[0])) as connection:
        assert list(connection.iterdump()) == before
