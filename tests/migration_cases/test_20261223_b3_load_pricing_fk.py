"""B3.1: Ausschließlich isolierte Tests für den load-Matrix-FK."""
from __future__ import annotations

from contextlib import closing
import importlib.util
from pathlib import Path
import sqlite3

import pytest
from alembic import command
from flask import Flask
from sqlalchemy.exc import SQLAlchemyError
from flask_migrate import Migrate

ROOT = Path(__file__).resolve().parents[2]
MIGRATION_PATH = ROOT / "migrations" / "versions" / "20261223_b3_load_pricing_fk.py"
SPEC = importlib.util.spec_from_file_location("b3_load_pricing_fk_under_test", MIGRATION_PATH)
migration = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(migration)

REVISION = "20261223_b3_load_pricing_fk"
PREVIOUS = "20261223_a2_4_4_label_cleanup"
TEMP_TABLE = "_b3_load_pricing_fk_new"

# Unabhängiges Testorakel: exakte Legacy-Spaltenreihenfolge aus dem Bestand.
LEGACY_LOAD_DDL = """
CREATE TABLE load (
    id INTEGER NOT NULL,
    airfield_id INTEGER NOT NULL,
    aircraft_id INTEGER NOT NULL,
    load_number INTEGER NOT NULL,
    height_m INTEGER NOT NULL,
    scheduled_time DATETIME,
    actual_time DATETIME,
    status VARCHAR(30) DEFAULT 'open' NOT NULL,
    max_payload_kg FLOAT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL,
    pricing_model_id INTEGER,
    fuel_required INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (id),
    FOREIGN KEY(airfield_id) REFERENCES flugplatz (id),
    FOREIGN KEY(aircraft_id) REFERENCES aircraft (id)
);
"""

SCHEMA = """
CREATE TABLE flugplatz (id INTEGER PRIMARY KEY, name TEXT);
CREATE TABLE aircraft (id INTEGER PRIMARY KEY, registration TEXT);
CREATE TABLE billing_price_period (
    id INTEGER PRIMARY KEY,
    name VARCHAR(100) NOT NULL,
    valid_from DATE NOT NULL
);
""" + LEGACY_LOAD_DDL + """
CREATE INDEX ix_load_airfield_id ON load (airfield_id);
CREATE INDEX ix_load_aircraft_id ON load (aircraft_id);
CREATE INDEX ix_load_load_number ON load (load_number);
CREATE INDEX ix_load_pricing_model_id ON load (pricing_model_id);
CREATE TABLE load_entry (
    id INTEGER PRIMARY KEY,
    load_id INTEGER NOT NULL REFERENCES load(id),
    person_id INTEGER,
    status_code VARCHAR(50),
    payload_kg FLOAT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL
);
CREATE TABLE invoice (
    id INTEGER PRIMARY KEY,
    person_id INTEGER,
    created_at DATETIME,
    total_amount NUMERIC(10,2),
    seq_number INTEGER,
    invoice_year INTEGER,
    stage VARCHAR(10)
);
CREATE TABLE invoice_item (
    id INTEGER PRIMARY KEY,
    invoice_id INTEGER REFERENCES invoice(id),
    load_entry_id INTEGER REFERENCES load_entry(id),
    amount NUMERIC(10,2),
    net_amount NUMERIC(10,2),
    vat_amount NUMERIC(10,2),
    vat_rate NUMERIC(5,2),
    description TEXT
);
CREATE TABLE billing_price (
    id INTEGER PRIMARY KEY,
    period_id INTEGER REFERENCES billing_price_period(id),
    status_code TEXT,
    height_m INTEGER,
    price_eur NUMERIC(10,2)
);
CREATE TABLE billing_orga_rule (
    id INTEGER PRIMARY KEY,
    period_id INTEGER REFERENCES billing_price_period(id),
    status_code TEXT,
    apply_orga BOOLEAN
);
CREATE TABLE billing_orga_config (
    id INTEGER PRIMARY KEY,
    period_id INTEGER REFERENCES billing_price_period(id),
    orga_fee_eur NUMERIC(10,2)
);
CREATE TABLE course_price (
    id INTEGER PRIMARY KEY,
    period_id INTEGER REFERENCES billing_price_period(id),
    course_id INTEGER,
    price_eur NUMERIC(10,2),
    vat_rate NUMERIC(5,2)
);
CREATE TABLE pricing_special_status_price (
    id INTEGER PRIMARY KEY,
    period_id INTEGER REFERENCES billing_price_period(id),
    special_status_id INTEGER,
    height_m INTEGER,
    price_eur NUMERIC(10,2)
);
CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL);
"""

LOAD_COLUMNS = (
    "id", "airfield_id", "aircraft_id", "load_number", "height_m",
    "scheduled_time", "actual_time", "status", "max_payload_kg",
    "created_at", "pricing_model_id", "fuel_required",
)
PROTECTED_TABLES = (
    "load", "load_entry", "invoice", "invoice_item", "billing_price_period",
    "billing_price", "billing_orga_rule", "billing_orga_config", "course_price",
    "pricing_special_status_price",
)


def _fixture_database(path: Path, *, invalid_pricing=False) -> None:
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        connection.executescript(SCHEMA)
        connection.executemany(
            "INSERT INTO flugplatz (id,name) VALUES (?,?)", [(1, "Home"), (2, "Other")]
        )
        connection.execute("INSERT INTO aircraft (id,registration) VALUES (1,'D-TEST')")
        connection.executemany(
            "INSERT INTO billing_price_period (id,name,valid_from) VALUES (?,?, '2026-01-01')",
            [(2, "Matrix 2"), (7, "Matrix 7")],
        )
        rows = [
            (10, 1, 1, 42, 3000, "2026-01-01 08:00:00", "2026-01-01 09:00:00",
             "open", 123.5, "2026-01-01 07:00:00", 2, 0),
            (20, 2, 1, 43, 4000, "2026-01-02 08:00:00", None,
             "completed", None, "2026-01-02 07:00:00", None, 1),
        ]
        if invalid_pricing:
            rows[0] = rows[0][:-2] + (999, rows[0][-1])
        connection.executemany(
            "INSERT INTO load (" + ",".join(LOAD_COLUMNS) + ") "
            "VALUES (" + ",".join("?" for _ in LOAD_COLUMNS) + ")", rows
        )
        connection.executemany(
            "INSERT INTO load_entry (id,load_id,person_id,status_code,payload_kg,created_at) "
            "VALUES (?,?,?,?,?,?)",
            [(100, 10, 1, "Gast", 80.0, "2026-01-01 09:01:00"),
             (101, 20, 2, "Verein", 75.0, "2026-01-02 09:01:00")],
        )
        connection.execute(
            "INSERT INTO invoice (id,person_id,created_at,total_amount,seq_number,invoice_year,stage) "
            "VALUES (500,1,'2026-01-03 10:00:00',119.00,7,2026,'final')"
        )
        connection.execute(
            "INSERT INTO invoice_item "
            "(id,invoice_id,load_entry_id,amount,net_amount,vat_amount,vat_rate,description) "
            "VALUES (900,500,100,119.00,100.00,19.00,19.00,'Sprung')"
        )
        connection.execute(
            "INSERT INTO billing_price (id,period_id,status_code,height_m,price_eur) "
            "VALUES (1,2,'Gast',3000,35.00)"
        )
        connection.execute(
            "INSERT INTO billing_orga_rule (id,period_id,status_code,apply_orga) "
            "VALUES (1,2,'Gast',1)"
        )
        connection.execute(
            "INSERT INTO billing_orga_config (id,period_id,orga_fee_eur) VALUES (1,2,10.00)"
        )
        connection.execute(
            "INSERT INTO course_price (id,period_id,course_id,price_eur,vat_rate) "
            "VALUES (1,2,1,50.00,19.00)"
        )
        connection.execute(
            "INSERT INTO pricing_special_status_price "
            "(id,period_id,special_status_id,height_m,price_eur) VALUES (1,2,1,3000,20.00)"
        )
        connection.execute("INSERT INTO alembic_version (version_num) VALUES (?)", (PREVIOUS,))
        connection.commit()


def _q(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _snapshot(path: Path) -> dict:
    """Unabhängiger logischer Snapshot inklusive Schema und aller Zeilen."""
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA foreign_keys=ON")
        objects = connection.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_master "
            "WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name"
        ).fetchall()
        tables = [row[0] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )]
        data = {}
        for table in tables:
            columns = [row[1] for row in connection.execute(
                f"PRAGMA table_info({_q(table)})"
            )]
            column_sql = ",".join(_q(column) for column in columns)
            data[table] = connection.execute(
                f"SELECT {column_sql} FROM {_q(table)} ORDER BY rowid"
            ).fetchall()
        return {
            "objects": objects,
            "data": data,
            "version": connection.execute("SELECT version_num FROM alembic_version").fetchall(),
            "fk_check": connection.execute("PRAGMA foreign_key_check").fetchall(),
            "integrity": connection.execute("PRAGMA integrity_check").fetchall(),
            "index_order": connection.execute('PRAGMA index_list("load")').fetchall(),
            "index_creation_order": connection.execute(
                "SELECT name FROM sqlite_master WHERE type='index' "
                "AND tbl_name='load' ORDER BY rowid"
            ).fetchall(),
        }


def _migration_app(path: Path) -> Flask:
    from app import db

    app = Flask(f"b3-test-{path.stem}")
    app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{path.as_posix()}"
    app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    db.init_app(app)
    Migrate(app, db)
    return app


def _config(app: Flask):
    return app.extensions["migrate"].migrate.get_config(str(ROOT / "migrations"))


def _dispose(app: Flask) -> None:
    from app import db

    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def _run_migration(app: Flask, path: Path, *, authorizer=None, expected_path=None, fk_states=None):
    """Ruft den Runner und liest FK auf derselben Verbindung vor dem Schließen."""
    from app import db

    with app.app_context():
        connection = db.engine.connect()
        raw = connection.connection.driver_connection
        if authorizer is not None:
            raw.set_authorizer(authorizer)
        try:
            result = migration.run_dedicated_upgrade(
                _config(app), connection, str(expected_path or path)
            )
            result["fk_after"] = connection.exec_driver_sql(
                "PRAGMA foreign_keys"
            ).scalar_one()
            return result
        finally:
            if fk_states is not None:
                try:
                    fk_states.append(connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one())
                except Exception:
                    fk_states.append(None)
            raw.set_authorizer(None)
            connection.close()
            db.session.remove()


def _assert_only_allowed_changes(before: dict, after: dict, *, rebuild: bool) -> None:
    assert after["version"] == [(REVISION,)]
    assert after["fk_check"] == []
    assert after["integrity"] == [("ok",)]
    for table in PROTECTED_TABLES:
        assert after["data"][table] == before["data"][table], table
    before_objects = [row for row in before["objects"] if row[:2] != ("table", "load")]
    after_objects = [row for row in after["objects"] if row[:2] != ("table", "load")]
    assert after_objects == before_objects
    assert after["index_order"] == before["index_order"]
    assert after["index_creation_order"] == before["index_creation_order"]
    if not rebuild:
        assert after["objects"] == before["objects"]


def _fk_rows(path: Path, table: str = "load"):
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute(f"PRAGMA foreign_key_list({_q(table)})").fetchall()


def _version(path: Path) -> str:
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute("SELECT version_num FROM alembic_version").fetchone()[0]


def test_legacy_upgrade_preserves_data_references_indexes_and_version(tmp_path):
    path = tmp_path / "legacy.db"
    _fixture_database(path)
    before = _snapshot(path)
    app = _migration_app(path)
    try:
        result = _run_migration(app, path)
        after = _snapshot(path)
        assert result["rebuild"] is True
        assert result["committed"] is True
        assert result["fk_after"] == 1
        assert _version(path) == REVISION
        _assert_only_allowed_changes(before, after, rebuild=True)
        target = [row for row in _fk_rows(path) if row[2] == "billing_price_period"]
        assert len(target) == 1
        assert target[0][3:5] == ("pricing_model_id", "id")
        assert {row[2] for row in _fk_rows(path)} == {
            "flugplatz", "aircraft", "billing_price_period"
        }
        assert {row[1] for row in _snapshot(path)["objects"] if row[0] == "index"} >= {
            "ix_load_airfield_id", "ix_load_aircraft_id", "ix_load_load_number",
            "ix_load_pricing_model_id",
        }
        assert after["data"]["load_entry"] == before["data"]["load_entry"]
        assert after["data"]["invoice_item"] == before["data"]["invoice_item"]
        with closing(sqlite3.connect(path)) as connection:
            connection.execute("PRAGMA foreign_keys=ON")
            with pytest.raises(sqlite3.IntegrityError):
                connection.execute("UPDATE load SET pricing_model_id=999 WHERE id=10")
            connection.rollback()
            connection.execute("UPDATE load SET pricing_model_id=7 WHERE id=20")
            connection.commit()
            assert connection.execute(
                "SELECT pricing_model_id FROM load WHERE id=20"
            ).fetchone()[0] == 7
    finally:
        _dispose(app)


def test_already_correct_fk_is_noop_without_table_rebuild(tmp_path):
    path = tmp_path / "noop.db"
    _fixture_database(path)
    app = _migration_app(path)
    try:
        first = _run_migration(app, path)
        assert first["rebuild"] is True
        # Fachlich bereits korrekt, aber Alembic noch auf dem Ausgangsstand:
        # Dadurch wird der No-op-Zweig der Revision selbst durchlaufen.
        with closing(sqlite3.connect(path)) as connection:
            connection.execute("UPDATE alembic_version SET version_num=?", (PREVIOUS,))
            connection.commit()
        before = _snapshot(path)
        statements = []

        def deny_ddl(action, arg1, arg2, database, source):
            if action in {
                sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_DROP_TABLE,
                sqlite3.SQLITE_ALTER_TABLE, sqlite3.SQLITE_CREATE_INDEX,
            }:
                statements.append((action, arg1, arg2))
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        second = _run_migration(app, path, authorizer=deny_ddl)
        after = _snapshot(path)
        assert second["rebuild"] is False
        assert second["fk_after"] == 1
        assert statements == []
        _assert_only_allowed_changes(before, after, rebuild=False)
        # Auch ein erneuter Lauf auf bereits aktueller Revision ändert nichts.
        third_before = _snapshot(path)
        third = _run_migration(app, path)
        assert third["rebuild"] is False
        assert _snapshot(path) == third_before
    finally:
        _dispose(app)


def test_invalid_existing_pricing_reference_aborts_before_changes(tmp_path):
    path = tmp_path / "invalid.db"
    _fixture_database(path, invalid_pricing=True)
    before = _snapshot(path)
    app = _migration_app(path)
    try:
        with pytest.raises(RuntimeError, match="pricing_model_id"):
            _run_migration(app, path)
        assert _snapshot(path) == before
        assert _version(path) == PREVIOUS
    finally:
        _dispose(app)


@pytest.mark.parametrize("change", ["column", "index", "trigger"])
def test_unexpected_schema_aborts_without_changes(tmp_path, change):
    path = tmp_path / f"unexpected-{change}.db"
    _fixture_database(path)
    with closing(sqlite3.connect(path)) as connection:
        if change == "column":
            connection.execute("ALTER TABLE load ADD COLUMN unexpected TEXT")
        elif change == "index":
            connection.execute("CREATE INDEX ix_load_fuel_required ON load(fuel_required)")
        else:
            connection.execute(
                "CREATE TRIGGER unexpected_load_trigger AFTER UPDATE ON load "
                "BEGIN SELECT 1; END"
            )
        connection.commit()
    before = _snapshot(path)
    app = _migration_app(path)
    try:
        with pytest.raises(RuntimeError, match="B3.1 abgebrochen"):
            _run_migration(app, path)
        assert _snapshot(path) == before
        assert _version(path) == PREVIOUS
    finally:
        _dispose(app)


def _deny_phase(phase: str):
    """SQLite-Authorizer für einen Fehler genau in einer Umbauphase."""
    def authorizer(action, arg1, arg2, database, source):
        denied = False
        if phase == "copy":
            denied = action == sqlite3.SQLITE_INSERT and arg1 == TEMP_TABLE
        elif phase == "drop":
            denied = action == sqlite3.SQLITE_DROP_TABLE and arg1 == "load"
        elif phase == "rename":
            denied = action == sqlite3.SQLITE_ALTER_TABLE and arg2 == TEMP_TABLE
        elif phase == "index":
            denied = action == sqlite3.SQLITE_CREATE_INDEX and arg1 == "ix_load_airfield_id"
        return sqlite3.SQLITE_DENY if denied else sqlite3.SQLITE_OK
    return authorizer


@pytest.mark.parametrize("phase", ["copy", "drop", "rename", "index"])
def test_errors_in_each_rebuild_phase_roll_back_schema_data_version_and_fk(tmp_path, phase):
    path = tmp_path / f"rollback-{phase}.db"
    _fixture_database(path)
    before = _snapshot(path)
    app = _migration_app(path)
    fk_states = []
    try:
        with pytest.raises(sqlite3.DatabaseError):
            _run_migration(app, path, authorizer=_deny_phase(phase), fk_states=fk_states)
        assert fk_states == [1]
        after = _snapshot(path)
        assert after == before
        assert _version(path) == PREVIOUS
        assert after["fk_check"] == []
        assert after["integrity"] == [("ok",)]
        assert TEMP_TABLE not in after["data"]
    finally:
        _dispose(app)


def test_alembic_version_update_error_rolls_back_everything(tmp_path):
    path = tmp_path / "rollback-version.db"
    _fixture_database(path)
    before = _snapshot(path)
    app = _migration_app(path)
    fk_states = []

    def deny_version_update(action, arg1, arg2, database, source):
        if action == sqlite3.SQLITE_UPDATE and arg1 == "alembic_version":
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK

    try:
        with pytest.raises((sqlite3.DatabaseError, SQLAlchemyError)):
            _run_migration(
                app, path, authorizer=deny_version_update, fk_states=fk_states
            )
        assert fk_states == [1]
        assert _snapshot(path) == before
        assert _version(path) == PREVIOUS
    finally:
        _dispose(app)


def test_normal_alembic_run_without_dedicated_marker_cannot_rebuild_legacy(tmp_path):
    path = tmp_path / "unguarded.db"
    _fixture_database(path)
    before = _snapshot(path)
    app = _migration_app(path)
    try:
        with app.app_context():
            with pytest.raises(RuntimeError, match="dedizierten Verbindung|dedicated"):
                command.upgrade(_config(app), REVISION)
        assert _snapshot(path) == before
        assert _version(path) == PREVIOUS
    finally:
        _dispose(app)


def test_normal_alembic_noop_for_existing_target_fk(tmp_path):
    path = tmp_path / "normal-noop.db"
    _fixture_database(path)
    app = _migration_app(path)
    try:
        assert _run_migration(app, path)["rebuild"] is True
        with closing(sqlite3.connect(path)) as connection:
            connection.execute("UPDATE alembic_version SET version_num=?", (PREVIOUS,))
            connection.commit()
        before = _snapshot(path)
        with app.app_context():
            command.upgrade(_config(app), REVISION)
        after = _snapshot(path)
        assert after["version"] == [(REVISION,)]
        assert after["objects"] == before["objects"]
        assert after["data"].keys() == before["data"].keys()
        for table in before["data"]:
            if table != "alembic_version":
                assert after["data"][table] == before["data"][table], table
    finally:
        _dispose(app)


def test_target_path_mismatch_is_hard_stop(tmp_path):
    path = tmp_path / "actual.db"
    other = tmp_path / "other.db"
    _fixture_database(path)
    _fixture_database(other)
    before = _snapshot(path)
    app = _migration_app(path)
    try:
        with pytest.raises(RuntimeError, match="Zielpfad"):
            _run_migration(app, path, expected_path=other)
        assert _snapshot(path) == before
        assert _version(path) == PREVIOUS
    finally:
        _dispose(app)
