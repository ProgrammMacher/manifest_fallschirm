import importlib.util
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect, text


def _load_active_only_migration():
    migration_path = (
        Path(__file__).resolve().parents[1]
        / "migrations"
        / "versions"
        / "20261203_special_status_active_only.py"
    )
    spec = importlib.util.spec_from_file_location(
        "pricing_special_status_active_only",
        migration_path,
    )
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    return migration


def test_legacy_archived_special_status_migrates_and_can_toggle_active_state():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            """
            CREATE TABLE pricing_special_status (
                id INTEGER PRIMARY KEY,
                name VARCHAR(100) NOT NULL UNIQUE,
                description VARCHAR(255),
                is_active BOOLEAN NOT NULL DEFAULT 1,
                is_archived BOOLEAN NOT NULL DEFAULT 0,
                CONSTRAINT ck_pricing_special_status_archived_inactive
                    CHECK (is_archived = 0 OR is_active = 0)
            )
            """
        )
        connection.exec_driver_sql(
            "CREATE INDEX ix_pricing_special_status_is_archived "
            "ON pricing_special_status (is_archived)"
        )
        connection.exec_driver_sql(
            "CREATE INDEX ix_pricing_special_status_is_active "
            "ON pricing_special_status (is_active)"
        )
        connection.exec_driver_sql(
            """
            CREATE TABLE load_entry (
                id INTEGER PRIMARY KEY,
                pricing_special_status_id INTEGER
                    REFERENCES pricing_special_status(id) ON DELETE RESTRICT
            )
            """
        )
        connection.exec_driver_sql(
            """
            INSERT INTO pricing_special_status
                (id, name, is_active, is_archived)
            VALUES (1, 'Ju-52', 0, 1), (2, 'Aktiv', 1, 0)
            """
        )
        connection.exec_driver_sql(
            "INSERT INTO load_entry (id, pricing_special_status_id) VALUES (9, 1)"
        )

    migration = _load_active_only_migration()
    with engine.connect() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()

        columns = {
            column["name"]
            for column in inspect(connection).get_columns("pricing_special_status")
        }
        assert "is_active" in columns
        assert "is_archived" not in columns
        assert not inspect(connection).get_check_constraints("pricing_special_status")
        indexes = inspect(connection).get_indexes("pricing_special_status")
        assert [index["name"] for index in indexes] == [
            "ix_pricing_special_status_is_active"
        ]

        rows = connection.execute(
            text("SELECT id, name, is_active FROM pricing_special_status ORDER BY id")
        ).all()
        assert [tuple(row) for row in rows] == [(1, "Ju-52", 0), (2, "Aktiv", 1)]
        assert connection.execute(
            text("SELECT pricing_special_status_id FROM load_entry WHERE id = 9")
        ).scalar_one() == 1

        for is_active in (1, 0, 1):
            connection.execute(
                text(
                    "UPDATE pricing_special_status SET is_active = :is_active "
                    "WHERE id = 1"
                ),
                {"is_active": is_active},
            )
        connection.commit()

        assert connection.execute(
            text("SELECT is_active FROM pricing_special_status WHERE id = 1")
        ).scalar_one() == 1


def test_migration_succeeds_for_fresh_active_only_schema():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.exec_driver_sql(
            """
            CREATE TABLE pricing_special_status (
                id INTEGER PRIMARY KEY,
                name VARCHAR(100) NOT NULL UNIQUE,
                description VARCHAR(255),
                is_active BOOLEAN NOT NULL DEFAULT 1
            )
            """
        )
        connection.exec_driver_sql(
            "CREATE INDEX ix_pricing_special_status_is_active "
            "ON pricing_special_status (is_active)"
        )

    migration = _load_active_only_migration()
    with engine.connect() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        columns = {
            column["name"]
            for column in inspect(connection).get_columns("pricing_special_status")
        }
        assert columns == {"id", "name", "description", "is_active"}
        assert [index["name"] for index in inspect(connection).get_indexes(
            "pricing_special_status"
        )] == ["ix_pricing_special_status_is_active"]


def test_migration_succeeds_when_database_has_no_special_status_table():
    engine = create_engine("sqlite:///:memory:")
    migration = _load_active_only_migration()
    with engine.connect() as connection:
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
        assert not inspect(connection).get_table_names()
