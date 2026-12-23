from __future__ import annotations

from contextlib import closing
from decimal import Decimal
from pathlib import Path
import sqlite3

import pytest
from alembic import command
from flask import Flask
from flask_migrate import Migrate


ROOT = Path(__file__).resolve().parents[2]
SNAPSHOT = ROOT / "tests" / "fixtures" / "upgrade_schemas" / "20261218_invoice_pricing_period.sql"
REVISION = "20261223_a2_status_cleanup"
PREVIOUS = "20261219_loadentry_aff_single"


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


def _upgrade_atomic(app):
    from app import db
    from sqlalchemy import text

    with app.app_context():
        db.session.execute(text("BEGIN IMMEDIATE"))
        connection = db.session.connection()
        config = _config(app)
        config.attributes["connection"] = connection
        try:
            command.upgrade(config, REVISION)
        except Exception:
            db.session.rollback()
            raise
        else:
            db.session.commit()
        finally:
            config.attributes.pop("connection", None)
            db.session.remove()


def _dispose(app):
    with app.app_context():
        from app import db
        db.session.remove()
        db.engine.dispose()


def _fixture_database(path, *, aff_student_vat=0):
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(SNAPSHOT.read_text(encoding="utf-8"))
        statuses = [
            (6, "TD", "Tandemmaster", 19),
            (14, "TD-Vereins-Schirm", "Tandemmaster (Vereins-Schirm)", 19),
            (22, "AFF-LEHRER", "Legacy AFF teacher", 19),
            (23, "SCHUELER-AFF-1", "Legacy AFF student 1", aff_student_vat),
            (24, "SCHUELER-AFF-2", "Legacy AFF student 2", aff_student_vat),
            (30, "Miete Tandemmaster", "Miete Fallschirm Tandemmaster", 19),
        ]
        connection.executemany(
            "INSERT INTO status_definitions "
            "(id, code, label, sort_order, vat_rate, is_active, valid_from) "
            "VALUES (?, ?, ?, 100, ?, 1, CURRENT_TIMESTAMP)",
            statuses,
        )
        connection.executemany(
            "INSERT INTO billing_price_period "
            "(id, name, valid_from, orga_fee_eur, orga_fee_mode, orga_fee_vat_strategy) "
            "VALUES (?, ?, '2026-01-01', 0, 'period', 'max_status')",
            [(2, "P2"), (6, "P6"), (7, "P7")],
        )

        pairs = [
            (62, 74, "Schueler_Ek1", "Schüler Ek 1"),
            (63, 75, "Schueler_Ek1", "Schüler Ek 1"),
            (64, 76, "Schueler_Ek1", "Schüler Ek 1"),
            (65, 77, "Schueler_Ek2", "Schüler Ek 2"),
            (66, 78, "Schueler_Ek2", "Schüler Ek 2"),
            (67, 79, "Schueler_Ek2", "Schüler Ek 2"),
            (68, 80, "Schueler_Gk6", "Schüler GK 6"),
            (69, 81, "Schueler_Gk6", "Schüler GK 6"),
            (70, 82, "Schueler_Gk6", "Schüler GK 6"),
        ]
        for index, (alias_id, canonical_id, alias, canonical) in enumerate(pairs):
            height = (1500, 3000, 4000)[index % 3]
            for row_id, code in ((alias_id, alias), (canonical_id, canonical)):
                connection.execute(
                    "INSERT INTO billing_price "
                    "(id, period_id, status_code, height_m, price_eur, ku_credit_payout_basis) "
                    "VALUES (?, 2, ?, ?, 0, 'gross')",
                    (row_id, code, height),
                )
        connection.execute(
            "INSERT INTO billing_price "
            "(id, period_id, status_code, height_m, price_eur, ku_credit_payout_basis) "
            "VALUES (83, 2, 'TD', 3000, -75, 'gross')"
        )
        tdv_prices = [
            (150, 6, "Td-Vereins-Schirm", 1500, -50, "gross"),
            (151, 6, "Td-Vereins-Schirm", 3000, -50, "gross"),
            (152, 6, "Td-Vereins-Schirm", 4000, -50, "gross"),
            (177, 2, "TD-Vereins-Schirm", 1500, -50, "gross"),
            (178, 2, "TD-Vereins-Schirm", 3000, -50, "gross"),
            (179, 2, "TD-Vereins-Schirm", 4000, -50, "gross"),
            (275, 7, "TD-Vereins-Schirm", 3000, -59.5, "net"),
            (276, 7, "TD-Vereins-Schirm", 4000, -59.25, "net"),
            (316, 7, "TD-Vereins-Schirm", 3500, -59.5, "net"),
        ]
        connection.executemany(
            "INSERT INTO billing_price "
            "(id, period_id, status_code, height_m, price_eur, ku_credit_payout_basis) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            tdv_prices,
        )
        connection.executemany(
            "INSERT INTO billing_orga_rule (id, period_id, status_code, apply_orga) "
            "VALUES (?, ?, ?, 0)",
            [
                (197, 6, "Td-Vereins-Schirm"),
                (579, 2, "TD-Vereins-Schirm"),
                (1488, 7, "TD-Vereins-Schirm"),
            ],
        )
        connection.commit()


def _snapshot(path):
    with closing(sqlite3.connect(path)) as connection:
        tables = [
            row[0] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' "
                "AND name NOT LIKE 'sqlite_%' ORDER BY name"
            )
        ]
        data = {
            table: connection.execute(f'SELECT * FROM "{table}" ORDER BY rowid').fetchall()
            for table in tables
        }
        schema = connection.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_master "
            "ORDER BY type, name"
        ).fetchall()
        return schema, data


def test_cleanup_success_and_second_run_is_noop(tmp_path):
    path = tmp_path / "cleanup.db"
    _fixture_database(path)
    app = _migration_app(path)
    try:
        _upgrade_atomic(app)

        with closing(sqlite3.connect(path)) as connection:
            assert connection.execute("SELECT version_num FROM alembic_version").fetchone() == (REVISION,)
            assert connection.execute("SELECT COUNT(*) FROM status_definitions").fetchone()[0] == 5
            assert connection.execute("SELECT COUNT(*) FROM billing_price").fetchone()[0] == 10
            assert connection.execute("SELECT COUNT(*) FROM billing_orga_rule").fetchone()[0] == 0
            aff = connection.execute(
                "SELECT id, code, label, vat_rate FROM status_definitions "
                "WHERE id IN (22, 23, 24) ORDER BY id"
            ).fetchall()
            assert aff == [
                (22, "Aff-Lehrer", "AFF-Lehrer", 19),
                (23, "Schueler-Aff-1", "Schüler-AFF-1", 0),
                (24, "Schueler-Aff-2", "Schüler-AFF-2", 0),
            ]
            assert connection.execute(
                "SELECT COUNT(*) FROM billing_price WHERE id BETWEEN 62 AND 70"
            ).fetchone()[0] == 0
            assert connection.execute(
                "SELECT COUNT(*) FROM billing_price WHERE id BETWEEN 74 AND 82"
            ).fetchone()[0] == 9
            assert connection.execute(
                "SELECT COUNT(*) FROM billing_price WHERE id IN "
                "(150,151,152,177,178,179,275,276,316)"
            ).fetchone()[0] == 0
            assert connection.execute(
                "SELECT code, label FROM status_definitions WHERE id = 6"
            ).fetchone() == ("TD", "Tandemmaster")
            assert connection.execute(
                "SELECT price_eur, ku_credit_payout_basis FROM billing_price WHERE id = 83"
            ).fetchone() == (-75, "gross")
            assert connection.execute(
                "SELECT label FROM status_definitions WHERE id = 30"
            ).fetchone() == ("Miete Fallschirm Tandemmaster",)

        before_second = _snapshot(path)
        _upgrade_atomic(app)
        assert _snapshot(path) == before_second
    finally:
        _dispose(app)


def test_historical_aff_vat_is_preserved_without_synchronization(tmp_path):
    path = tmp_path / "historical-vat.db"
    _fixture_database(path, aff_student_vat=19)
    app = _migration_app(path)
    try:
        _upgrade_atomic(app)
        with closing(sqlite3.connect(path)) as connection:
            assert connection.execute(
                "SELECT vat_rate FROM status_definitions WHERE id IN (23, 24) ORDER BY id"
            ).fetchall() == [(19,), (19,)]
    finally:
        _dispose(app)


@pytest.mark.parametrize("conflict", ["aff", "price", "missing", "reference"])
def test_conflicts_roll_back_schema_and_data(tmp_path, conflict):
    path = tmp_path / f"conflict-{conflict}.db"
    _fixture_database(path)
    with closing(sqlite3.connect(path)) as connection:
        if conflict == "aff":
            connection.execute(
                "INSERT INTO status_definitions "
                "(id, code, label, sort_order, vat_rate, is_active, valid_from) "
                "VALUES (99, 'Aff-Lehrer', 'Konflikt', 100, 19, 1, CURRENT_TIMESTAMP)"
            )
        elif conflict == "price":
            connection.execute("UPDATE billing_price SET price_eur = 1 WHERE id = 62")
        elif conflict == "missing":
            connection.execute("DELETE FROM billing_price WHERE id = 74")
        else:
            connection.execute(
                "INSERT INTO course "
                "(id, code, name, jumps, student_status, is_active, sort_order) "
                "VALUES (1, 'course_tdv', 'TD-Vereins-Schirm', 1, "
                "'TD-Vereins-Schirm', 1, 1)"
            )
        connection.commit()
    before = _snapshot(path)
    app = _migration_app(path)
    try:
        with pytest.raises(Exception, match="A2.2 abgebrochen"):
            _upgrade_atomic(app)
        assert _snapshot(path) == before
    finally:
        _dispose(app)
