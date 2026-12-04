from __future__ import annotations

import ast
from contextlib import closing
from pathlib import Path
import sqlite3

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine


ROOT = Path(__file__).resolve().parents[1]
SNAPSHOTS = ROOT / "tests" / "fixtures" / "upgrade_schemas"
MIGRATION_CASES = ROOT / "tests" / "migration_cases"
BASELINE = "20261205_legacy_archive_payload"


@pytest.fixture
def migration_app(tmp_path, monkeypatch):
    from app import create_app, db
    from app.helpers import upgrade_review

    home = tmp_path / "app"
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(home / "manifest.db"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setattr(upgrade_review, "database_candidates", lambda *_: [])
    app = create_app()
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def _migration_config(app):
    return app.extensions["migrate"].migrate.get_config(str(ROOT / "migrations"))


def _compare_server_default(context, column, metadata_column, inspected, metadata, rendered):
    if inspected == "('')" and rendered == "":
        return False
    return None


def test_new_revisions_have_tests_and_predecessor_snapshots(migration_app):
    with migration_app.app_context():
        scripts = ScriptDirectory.from_config(_migration_config(migration_app))
    heads = scripts.get_heads()
    assert len(heads) == 1, f"Expected exactly one Alembic head, got {heads}"
    revisions = list(scripts.iterate_revisions(heads[0], BASELINE))
    for revision in revisions:
        path = MIGRATION_CASES / f"test_{revision.revision}.py"
        assert path.is_file(), f"Missing dedicated migration test: {path.name}"
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        assert any(
            isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
            and node.name.startswith("test_")
            for node in tree.body
        ), f"No test function in {path.name}"

    level = {heads[0]}
    for _ in range(2):
        parents = set()
        for revision_id in level:
            parent = scripts.get_revision(revision_id).down_revision
            if isinstance(parent, str):
                parents.add(parent)
            elif parent:
                parents.update(parent)
        assert parents, "At least two previous revisions must be available"
        for revision_id in parents:
            assert (SNAPSHOTS / f"{revision_id}.sql").is_file(), (
                f"Missing frozen predecessor schema: {revision_id}"
            )
        level = parents


@pytest.mark.parametrize("snapshot", sorted(SNAPSHOTS.glob("*.sql")), ids=lambda path: path.stem)
def test_frozen_database_upgrades_without_startup_repairs(migration_app, tmp_path, snapshot):
    from app import db

    path = tmp_path / "customer.db"
    with closing(sqlite3.connect(str(path))) as connection:
        connection.executescript(snapshot.read_text(encoding="utf-8"))
        actual = connection.execute("SELECT version_num FROM alembic_version").fetchone()
        assert actual == (snapshot.stem,)
        connection.execute(
            "INSERT INTO aircraft (id, type, registration, seats) VALUES (999, 'Test', 'TEST-999', 4)"
        )
        connection.execute(
            "INSERT INTO billing_price_period (id, name, valid_from) VALUES (999, 'Test', '2020-01-01')"
        )
        connection.execute(
            "INSERT INTO billing_price (id, period_id, status_code, height_m, price_eur) "
            "VALUES (999, 999, 'Gast', 4000, 37)"
        )
        connection.commit()

    engine = create_engine(f"sqlite:///{path.as_posix()}")
    try:
        with migration_app.app_context(), engine.connect() as connection:
            connection.exec_driver_sql("BEGIN IMMEDIATE")
            config = _migration_config(migration_app)
            config.attributes["connection"] = connection
            command.upgrade(config, "heads")
            assert set(MigrationContext.configure(connection).get_current_heads()) == set(
                ScriptDirectory.from_config(config).get_heads()
            )
            differences = compare_metadata(
                MigrationContext.configure(
                    connection, opts={
                        "compare_type": True, "compare_server_default": _compare_server_default,
                    }
                ), db.metadata
            )
            assert not differences, f"Model/schema mismatch after Alembic upgrade: {differences}"
            assert connection.exec_driver_sql(
                "SELECT registration FROM aircraft WHERE id = 999"
            ).scalar_one() == "TEST-999"
            assert connection.exec_driver_sql(
                "SELECT price_eur FROM billing_price WHERE id = 999"
            ).scalar_one() == 37
            connection.commit()
    finally:
        engine.dispose()


def test_model_change_without_migration_is_detected(migration_app, tmp_path):
    from app import db
    from sqlalchemy import Column, Index, Integer, MetaData, Table

    path = tmp_path / "customer.db"
    with closing(sqlite3.connect(str(path))) as connection:
        connection.executescript((SNAPSHOTS / f"{BASELINE}.sql").read_text(encoding="utf-8"))
    engine = create_engine(f"sqlite:///{path.as_posix()}")
    metadata = MetaData()
    for existing in db.metadata.sorted_tables:
        existing.to_metadata(metadata)
    table = Table("unmigrated_contract_probe", metadata, Column("id", Integer, primary_key=True))
    aircraft = metadata.tables["aircraft"]
    aircraft.append_column(Column("new_payload_kg", Integer))
    Index("ix_unmigrated_registration", aircraft.c.registration)
    try:
        with engine.connect() as connection:
            differences = compare_metadata(MigrationContext.configure(connection), metadata)
            assert any(
                item[0] == "add_table" and item[1].name == table.name
                for item in differences if isinstance(item, tuple)
            )
            assert any(item[0] == "add_column" and item[3].name == "new_payload_kg"
                       for item in differences if isinstance(item, tuple))
            assert any(item[0] == "add_index" and item[1].name == "ix_unmigrated_registration"
                       for item in differences if isinstance(item, tuple))
    finally:
        engine.dispose()


def test_outdated_database_cannot_start_with_upgrades_disabled(tmp_path, monkeypatch):
    from app import create_app
    from app.helpers import upgrade_review

    home = tmp_path / "customer"
    home.mkdir()
    path = home / "manifest.db"
    with closing(sqlite3.connect(str(path))) as connection:
        connection.executescript(
            (SNAPSHOTS / "20261203_special_status_active_only.sql").read_text(encoding="utf-8")
        )
        before = list(connection.iterdump())
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(path))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setattr(upgrade_review, "database_candidates", lambda *_: [path.resolve()])

    with pytest.raises(RuntimeError, match="Datenbankversion entspricht nicht der Anwendung"):
        create_app()
    with closing(sqlite3.connect(str(path))) as connection:
        assert list(connection.iterdump()) == before
