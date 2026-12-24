from __future__ import annotations

import importlib.util
import os
import py_compile
import shutil
import sqlite3
from contextlib import contextmanager
from types import SimpleNamespace

import pytest


PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
REAL_MIGRATIONS_DIR = os.path.join(PROJECT_ROOT, "migrations")


def _make_app(tmp_path, name: str, monkeypatch):
    runtime_home = tmp_path / name
    runtime_home.mkdir(parents=True, exist_ok=True)
    os.environ["MANIFEST_RUNTIME_HOME"] = str(runtime_home)
    os.environ["MANIFEST_DB_PATH"] = str(runtime_home / "manifest.db")
    os.environ["MANIFEST_ENV"] = "dev"

    from app import create_app
    from app.helpers import upgrade_review

    path = runtime_home / "manifest.db"
    monkeypatch.setattr(
        upgrade_review, "database_candidates",
        lambda *_: [path.resolve()] if path.exists() else [],
    )
    app = create_app()
    app.config.update(TESTING=True)
    return app


def _compile_only_copy(tmp_path):
    """Mirrors tools/build_offline_compiled_installer_zip.ps1: compile every
    .py to a sibling .pyc, then delete the .py (what the real installer ships)."""
    dest = tmp_path / "migrations_compiled"
    shutil.copytree(
        REAL_MIGRATIONS_DIR, dest, ignore=shutil.ignore_patterns("__pycache__")
    )
    for root, _dirs, files in os.walk(dest):
        for filename in files:
            if filename.endswith(".py"):
                py_path = os.path.join(root, filename)
                py_compile.compile(py_path, cfile=py_path + "c", doraise=True)
                os.remove(py_path)
    return dest


def test_alembic_ini_declares_sourceless():
    """Regression guard for Fehler 4: without this, Alembic silently ignores
    every compiled-only (.pyc) migration file, since it only matches *.py
    unless 'sourceless' is enabled."""
    ini_text = (
        open(os.path.join(REAL_MIGRATIONS_DIR, "alembic.ini"), encoding="utf-8").read()
    )
    assert "sourceless = true" in ini_text


def test_compiled_only_migrations_are_discoverable_by_alembic(tmp_path, monkeypatch):
    """Core regression test for Fehler 4: simulate the exact real installer
    packaging (migrations shipped as bare .pyc, .py removed) and verify the
    full revision chain -- including 20260504_add_fuel_required_to_load --
    upgrades a fresh database to heads without 'Can't locate revision'."""
    compiled_dir = _compile_only_copy(tmp_path)
    # Sanity: packaging really produced a sourceless copy (no .py left).
    assert not any(f.endswith(".py") for _r, _d, fs in os.walk(compiled_dir) for f in fs)
    assert any(
        f == "XXXXXXXXXXXX_add_fuel_required_to_load.pyc"
        for _r, _d, fs in os.walk(compiled_dir / "versions")
        for f in fs
    )

    app = _make_app(tmp_path, "fresh_compiled", monkeypatch)
    with app.app_context():
        from flask_migrate import Migrate, upgrade
        from app import db

        if "migrate" not in app.extensions:
            Migrate(app, db)

        # Must not raise (previously: CommandError -> sys.exit(1)).
        upgrade(directory=str(compiled_dir), revision="heads")

        row = db.session.execute(db.text("SELECT version_num FROM alembic_version")).fetchone()
        assert row is not None
        assert row[0]


def test_existing_db_second_start_upgrades_cleanly(tmp_path, monkeypatch):
    """'zweiter Produktionsstart nach DB-Uebernahme': a DB already stamped at
    the historical revision from the real-world bug report must upgrade to
    heads via the compiled-only migrations without error."""
    compiled_dir = _compile_only_copy(tmp_path)
    app = _make_app(tmp_path, "existing_db", monkeypatch)

    with app.app_context():
        from flask_migrate import Migrate, upgrade, stamp
        from app import db

        if "migrate" not in app.extensions:
            Migrate(app, db)

        db.create_all()
        stamp(directory=str(compiled_dir), revision="20260504_add_fuel_required_to_load")

        # Must not raise and must not require dropping/recreating the DB.
        upgrade(directory=str(compiled_dir), revision="heads")

        row = db.session.execute(db.text("SELECT version_num FROM alembic_version")).fetchone()
        assert row is not None
        assert row[0] != "20260504_add_fuel_required_to_load"


def test_transactional_b3_upgrade_with_compiled_only_migrations(tmp_path, monkeypatch):
    from app import db
    from app.helpers.db_migrations import run_safe_startup_migrations

    older = "20261219_loadentry_aff_single"
    revision = "20261223_b3_load_pricing_fk"
    compiled_dir = _compile_only_copy(tmp_path)
    app = _make_app(tmp_path, "compiled_b3", monkeypatch)
    path = os.environ["MANIFEST_DB_PATH"]
    with app.app_context():
        assert db.session.execute(
            db.text("SELECT version_num FROM alembic_version")
        ).scalar_one() == revision
        db.session.remove()
        db.engine.dispose()

    migration_path = os.path.join(
        REAL_MIGRATIONS_DIR, "versions", f"{revision}.py"
    )
    spec = importlib.util.spec_from_file_location("compiled_b3_fixture", migration_path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)

    with sqlite3.connect(path) as connection:
        connection.execute("PRAGMA foreign_keys=OFF")
        connection.execute("DROP TABLE load")
        connection.execute(migration.LEGACY_LOAD_DDL)
        for name, columns in migration.EXPECTED_INDEXES.items():
            connection.execute(f"CREATE INDEX {name} ON load ({columns[0]})")
        connection.execute(
            "DELETE FROM status_definitions WHERE id IN (7, 16, 17, 18) "
            "OR code IN ('Video', 'Miete Verein', 'Miete Gast', 'Miete Tandemmaster')"
        )
        connection.executemany(
            "INSERT INTO status_definitions "
            "(id, code, label, sort_order, vat_rate, valid_from, is_active) "
            "VALUES (?, ?, ?, ?, ?, ?, ?)",
            (
                (7, "Video", "Videomann", 70, 19, "2026-01-01 00:00:00", 1),
                (16, "Miete Verein", "Miete Fallschirm Verein (max. 45 €/Tag)", 100, 7, "2026-01-01 00:00:00", 1),
                (17, "Miete Gast", "Miete Fallschirm Gast (max. 60 €/Tag)", 100, 7, "2026-01-01 00:00:00", 1),
                (18, "Miete Tandemmaster", "Miete Fallschirm Tandemmaster (ohne Maximalgrenze)", 100, 19, "2026-01-01 00:00:00", 1),
            ),
        )
        connection.execute(
            "UPDATE alembic_version SET version_num = ?", (older,)
        )
        prices_before = connection.execute(
            "SELECT * FROM billing_price ORDER BY id"
        ).fetchall()
        connection.commit()
        assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []

    try:
        with app.app_context():
            run_safe_startup_migrations(
                path, str(compiled_dir), auto_upgrade=True, auto_create=True
            )
            assert db.session.execute(
                db.text("SELECT version_num FROM alembic_version")
            ).scalar_one() == revision
            foreign_keys = db.session.execute(
                db.text("PRAGMA foreign_key_list(load)")
            ).fetchall()
            assert ("billing_price_period", "pricing_model_id", "id") in {
                (row[2], row[3], row[4]) for row in foreign_keys
            }
            assert db.session.execute(
                db.text("PRAGMA foreign_keys")
            ).scalar_one() == 1
            assert db.session.execute(
                db.text("SELECT * FROM billing_price ORDER BY id")
            ).fetchall() == prices_before
    finally:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()

    backups = list((tmp_path / "compiled_b3" / "data" / "backup").glob("manifest_*.db"))
    assert len(backups) == 1
    with sqlite3.connect(backups[0].resolve().as_uri() + "?mode=ro", uri=True) as backup:
        assert backup.execute("PRAGMA quick_check").fetchone() == ("ok",)
        assert backup.execute("SELECT version_num FROM alembic_version").fetchone() == (older,)


@pytest.mark.parametrize("failure_point", ["alembic", "legacy"])
def test_failed_startup_migration_rolls_back_ddl_and_preserves_backup(
    tmp_path, monkeypatch, failure_point
):
    from app import create_app, db
    from app.helpers import db_migrations
    from alembic import command
    from sqlalchemy import text

    home = tmp_path / "customer"
    home.mkdir()
    path = home / "manifest.db"
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(path))
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "1")
    app = create_app()
    with app.app_context():
        db.session.remove()
        db.engine.dispose()

    def dump(db_path):
        with sqlite3.connect(str(db_path)) as connection:
            return list(connection.iterdump())

    before = dump(path)

    if failure_point == "alembic":
        def fail_upgrade(config, revision):
            config.attributes["connection"].exec_driver_sql("CREATE TABLE failed_upgrade (id INTEGER)")
            raise RuntimeError("injected migration failure")
        monkeypatch.setattr(command, "upgrade", fail_upgrade)
    else:
        def fail_legacy():
            db.session.execute(text("CREATE TABLE failed_upgrade (id INTEGER)"))
            db.session.flush()
            raise RuntimeError("injected migration failure")
        monkeypatch.setattr(db_migrations, "run_startup_migrations", fail_legacy)

    with pytest.raises(RuntimeError, match="injected migration failure"):
        create_app()

    backups = list((home / "backup").glob("manifest_*.db"))
    assert len(backups) == 1
    assert dump(backups[0]) == before
    assert dump(path) == before


@pytest.mark.parametrize("revision", [
    "20261201_pricing_special",
    "20261203_special_status_active_only",
])
def test_historical_schema_startup_migrates_with_backup(tmp_path, monkeypatch, revision):
    from app import create_app, db
    from app.models.aircraft import Aircraft
    from flask_migrate import downgrade
    from sqlalchemy import inspect

    home = tmp_path / "customer"
    home.mkdir()
    path = home / "manifest.db"
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(path))
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "1")
    app = create_app()
    with app.app_context():
        aircraft = Aircraft.query.first()
        aircraft.registration = "TEST-CUSTOMER"
        db.session.commit()
        downgrade(directory=REAL_MIGRATIONS_DIR, revision=revision)
        db.session.remove()
        db.engine.dispose()

    updated = create_app()
    with updated.app_context():
        assert Aircraft.query.filter_by(registration="TEST-CUSTOMER").one()
        inspector = inspect(db.engine)
        assert "max_payload_kg" in {c["name"] for c in inspector.get_columns("aircraft")}
        assert "pricing_special_status" in inspector.get_table_names()
        assert "pricing_special_status_id" in {
            c["name"] for c in inspector.get_columns("invoice_item")
        }
        db.session.remove()
        db.engine.dispose()
    backups = list((home / "backup").glob("manifest_*.db"))
    assert len(backups) == 1
    with sqlite3.connect(str(backups[0])) as connection:
        assert connection.execute(
            "SELECT registration FROM aircraft WHERE registration = 'TEST-CUSTOMER'"
        ).fetchone()


def test_backup_includes_committed_wal_data(tmp_path, monkeypatch):
    from app import create_app, db

    home = tmp_path / "customer"
    home.mkdir()
    path = home / "manifest.db"
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(path))
    app = create_app()
    with app.app_context():
        db.session.remove()
        db.engine.dispose()

    connection = sqlite3.connect(str(path))
    try:
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute(
            "UPDATE aircraft SET registration = 'WAL-CUSTOMER' WHERE id = 1"
        )
        connection.commit()
        updated = create_app()
        with updated.app_context():
            db.session.remove()
            db.engine.dispose()
        backup = next((home / "backup").glob("manifest_*.db"))
        with sqlite3.connect(str(backup)) as saved:
            assert saved.execute(
                "SELECT registration FROM aircraft WHERE id = 1"
            ).fetchone() == ("WAL-CUSTOMER",)
    finally:
        connection.close()


def test_missing_legacy_archive_and_payload_columns_are_added(tmp_path, monkeypatch):
    from app import create_app, db
    from sqlalchemy import inspect

    home = tmp_path / "customer"
    home.mkdir()
    path = home / "manifest.db"
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(path))
    app = create_app()
    with app.app_context():
        db.session.remove()
        db.engine.dispose()
    with sqlite3.connect(str(path)) as connection:
        for table, column in (
            ("aircraft", "deleted_at"), ("aircraft", "deleted_reason"),
            ("flugplatz", "deleted_at"), ("flugplatz", "deleted_reason"),
            ("load", "max_payload_kg"), ("load_entry", "payload_kg"),
        ):
            connection.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
        connection.execute(
            "UPDATE alembic_version SET version_num = '20261204_aircraft_payload'"
        )

    updated = create_app()
    with updated.app_context():
        inspector = inspect(db.engine)
        for table, column in (
            ("aircraft", "deleted_at"), ("aircraft", "deleted_reason"),
            ("flugplatz", "deleted_at"), ("flugplatz", "deleted_reason"),
            ("load", "max_payload_kg"), ("load_entry", "payload_kg"),
        ):
            assert column in {item["name"] for item in inspector.get_columns(table)}
        assert db.session.execute(db.text("SELECT COUNT(*) FROM aircraft")).scalar() == 9
        db.session.remove()
        db.engine.dispose()


def test_legacy_pricing_table_is_not_dropped_when_it_contains_data():
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import create_engine

    path = os.path.join(
        REAL_MIGRATIONS_DIR, "versions", "71bde9ba21f0_add_default_height_to_aircraft.py"
    )
    spec = importlib.util.spec_from_file_location("legacy_aircraft_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE pricing (id INTEGER, price NUMERIC)")
        connection.exec_driver_sql("INSERT INTO pricing VALUES (1, 42)")
        with Operations.context(MigrationContext.configure(connection)):
            with pytest.raises(RuntimeError, match="alte Tabelle pricing"):
                migration.upgrade()
        assert connection.exec_driver_sql("SELECT price FROM pricing").scalar_one() == 42


@contextmanager
def _isolated_alembic(migrations_dir):
    from alembic.config import Config
    from flask import Flask
    from sqlalchemy import MetaData, create_engine

    config = Config(os.path.join(migrations_dir, "alembic.ini"))
    config.set_main_option("script_location", str(migrations_dir))
    engine = create_engine("sqlite:///:memory:")
    app = Flask("alembic_graph_probe")
    app.extensions["migrate"] = SimpleNamespace(
        db=SimpleNamespace(engine=engine, metadata=MetaData()), configure_args={}
    )
    try:
        with app.app_context(), engine.connect() as connection:
            config.attributes["connection"] = connection
            yield config, connection
    finally:
        engine.dispose()


@pytest.mark.parametrize("compiled", [False, True])
def test_vat_branch_runs_after_invoice_creation(tmp_path, compiled):
    from alembic import command
    from sqlalchemy import inspect

    migrations_dir = _compile_only_copy(tmp_path) if compiled else REAL_MIGRATIONS_DIR
    with _isolated_alembic(migrations_dir) as (config, connection):
        applied = []

        def record(ctx, step, heads, run_args):
            applied.extend(revision.revision for revision in step.up_revisions)

        config.attributes["on_version_apply"] = record
        with pytest.raises(KeyError, match="is_active"):
            command.upgrade(config, "heads")

        assert applied.index("0f44ab004d0d") < applied.index("9c3a1b2d4e5f")
        columns = {column["name"] for column in inspect(connection).get_columns("invoice_item")}
        assert {"vat_rate", "net_amount", "vat_amount"} <= columns


@pytest.mark.parametrize("compiled", [False, True])
def test_vat_branch_downgrades_before_invoice_table(tmp_path, compiled):
    from alembic import command
    from sqlalchemy import inspect

    migrations_dir = _compile_only_copy(tmp_path) if compiled else REAL_MIGRATIONS_DIR
    with _isolated_alembic(migrations_dir) as (config, connection):
        command.upgrade(config, "9c3a1b2d4e5f")
        assert "net_amount" in {column["name"] for column in inspect(connection).get_columns("invoice_item")}
        command.downgrade(config, "201e783c2508")
        assert not inspect(connection).has_table("invoice_item")
        assert connection.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == "201e783c2508"
        command.upgrade(config, "9c3a1b2d4e5f")
        assert "net_amount" in {column["name"] for column in inspect(connection).get_columns("invoice_item")}
