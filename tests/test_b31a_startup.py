"""B3/B4.1: Startup-Upgrades mit Legacy- und Zielschema, nur mit Temp-DBs."""
from __future__ import annotations

from contextlib import closing
from datetime import date, datetime
import hashlib
import importlib
import importlib.util
from pathlib import Path
import pkgutil
import sqlite3

import pytest
from alembic import command
from flask import Flask
from flask_migrate import Migrate

from app import db
import app.models as models


ROOT = Path(__file__).resolve().parents[1]
OLDER = "20261219_loadentry_aff_single"
A2_STATUS = "20261223_a2_status_cleanup"
PREVIOUS = "20261223_a2_4_4_label_cleanup"
REVISION = "20261223_b3_load_pricing_fk"
MIGRATION_PATH = ROOT / "migrations" / "versions" / f"{REVISION}.py"
SPEC = importlib.util.spec_from_file_location("b31a_startup_migration", MIGRATION_PATH)
migration = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(migration)

for module in pkgutil.iter_modules(models.__path__):
    importlib.import_module(f"app.models.{module.name}")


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
)
"""
LOAD_INDEXES = (
    ("ix_load_airfield_id", "airfield_id"),
    ("ix_load_aircraft_id", "aircraft_id"),
    ("ix_load_load_number", "load_number"),
    ("ix_load_pricing_model_id", "pricing_model_id"),
)


def _dispose(app: Flask) -> None:
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def _create_legacy_database(
    path: Path, *, revision: str = PREVIOUS, with_a2_data: bool = False
) -> Path:
    """Vollständiges synthetisches Schema, nur load auf bekanntem Legacy-Stand."""
    path.parent.mkdir(parents=True, exist_ok=True)
    app = Flask(f"b31a-fixture-{path.stem}")
    app.config.update(
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{path.as_posix()}",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )
    db.init_app(app)
    with app.app_context():
        db.create_all()
    _dispose(app)

    with closing(sqlite3.connect(path)) as connection:
        connection.execute("PRAGMA foreign_keys=OFF")
        connection.execute("DROP TABLE load")
        connection.execute(LEGACY_LOAD_DDL)
        for name, column in LOAD_INDEXES:
            connection.execute(f"CREATE INDEX {name} ON load ({column})")
        connection.execute("DROP TABLE IF EXISTS alembic_version")
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.execute("INSERT INTO alembic_version VALUES (?)", (revision,))
        if with_a2_data:
            connection.executemany(
                "INSERT INTO status_definitions "
                "(id, code, label, sort_order, vat_rate, valid_from, is_active) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    (7, "Video", "Videomann", 70, 19, "2026-01-01 00:00:00", 1),
                    (11, "Aff-Lehrer", "AFF-Lehrer", 41, 19, "2026-01-01 00:00:00", 1),
                    (14, "Schueler-Aff-2", "Schüler-AFF-2", 61, 19, "2026-01-01 00:00:00", 1),
                    (15, "Schueler-Aff-1", "Schüler-AFF-1", 62, 19, "2026-01-01 00:00:00", 1),
                    (16, "Miete Verein", "Miete Fallschirm Verein (max. 45 €/Tag)", 100, 7, "2026-01-01 00:00:00", 1),
                    (17, "Miete Gast", "Miete Fallschirm Gast (max. 60 €/Tag)", 100, 7, "2026-01-01 00:00:00", 1),
                    (18, "Miete Tandemmaster", "Miete Fallschirm Tandemmaster (ohne Maximalgrenze)", 100, 19, "2026-01-01 00:00:00", 1),
                ),
            )
        connection.commit()
        assert connection.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
    return path


def _snapshot(path: Path) -> dict:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        return {
            "sha256": digest,
            "dump": tuple(connection.iterdump()),
            "version": connection.execute("SELECT version_num FROM alembic_version").fetchall(),
            "load_fks": connection.execute("PRAGMA foreign_key_list(load)").fetchall(),
        }


def _start_app(path: Path, monkeypatch: pytest.MonkeyPatch) -> Flask:
    runtime = path.parent / "runtime"
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(path))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime / "secrets" / "auth.json"))
    monkeypatch.setenv("MANIFEST_SECRET_KEY", "b31a-test-secret")
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "1")

    from app import create_app
    from app.helpers import upgrade_review

    monkeypatch.setattr(upgrade_review, "database_candidates", lambda *_: [path.resolve()])
    app = create_app()
    app.config.update(TESTING=True)
    return app


def _migration_app(path: Path) -> Flask:
    app = Flask(f"b31a-migration-{path.stem}")
    app.config.update(
        SQLALCHEMY_DATABASE_URI=f"sqlite:///{path.as_posix()}",
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )
    db.init_app(app)
    Migrate(app, db)
    return app


def _add_business_data(path: Path) -> None:
    app = _migration_app(path)
    try:
        with app.app_context():
            from app.models.aircraft import Aircraft
            from app.models.billing_config import BillingPrice, BillingPricePeriod
            from app.models.flugplatz import Flugplatz
            from app.models.invoice import Invoice
            from app.models.invoice_item import InvoiceItem
            from app.models.load import Load
            from app.models.load_entry import LoadEntry
            from app.models.person import Person

            db.session.add_all((
                Flugplatz(id=1, name="Testplatz", color="#123456", active=True),
                Aircraft(id=1, type="Cessna", registration="D-TEST", seats=4, active=True),
                Person(id=1, first_name="Bestand", last_name="Person", phone="123", weight_kg=80),
                BillingPricePeriod(id=1, name="Bestandsmatrix", valid_from=date(2026, 1, 1)),
            ))
            db.session.flush()
            db.session.add_all((
                Load(
                    id=1, load_number=1, status="open", height_m=3000,
                    airfield_id=1, aircraft_id=1, pricing_model_id=1,
                    created_at=datetime(2026, 1, 1, 8, 0),
                ),
                BillingPrice(
                    id=1, period_id=1, status_code="Gast", height_m=3000,
                    price_eur=35, ku_credit_payout_basis="gross",
                ),
            ))
            db.session.flush()
            db.session.add_all((
                LoadEntry(
                    id=1, load_id=1, person_id=1, status_code="Gast",
                    seat=1, height_m=3000,
                    created_at=datetime(2026, 1, 1, 9, 0),
                ),
                Invoice(
                    id=1, person_id=1, created_at=datetime(2026, 1, 2, 10, 0),
                    stage="final", seq_number=1, invoice_year=2026,
                    payment_state="open", total_amount=35,
                ),
            ))
            db.session.flush()
            db.session.add(InvoiceItem(
                id=1, invoice_id=1, load_entry_id=1, amount=35,
                net_amount=35, vat_amount=0, vat_rate=0,
                description="Bestandsposition",
            ))
            db.session.commit()
    finally:
        _dispose(app)


def _business_rows(path: Path) -> dict:
    tables = (
        "person", "flugplatz", "aircraft", "load", "load_entry",
        "invoice", "invoice_item", "billing_price_period", "billing_price",
    )
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
        return {
            table: connection.execute(f"SELECT * FROM {table} ORDER BY id").fetchall()
            for table in tables
        }


def _backups(path: Path) -> list[Path]:
    directory = path.parent / "runtime" / "data" / "backup"
    return sorted(directory.glob(f"{path.stem}_*.db"))


def _assert_same_logical_snapshot(before: dict, after: dict) -> None:
    assert after["dump"] == before["dump"]
    assert after["version"] == before["version"]
    assert after["load_fks"] == before["load_fks"]


def test_legacy_start_upgrades_with_backup_and_target_restart_is_noop(tmp_path, monkeypatch):
    path = _create_legacy_database(tmp_path / "legacy.db")
    _add_business_data(path)
    before = _snapshot(path)
    business_before = _business_rows(path)

    app = _start_app(path, monkeypatch)
    try:
        migrated = _snapshot(path)
        assert migrated["version"] == [(REVISION,)]
        assert ("billing_price_period", "pricing_model_id", "id") in {
            (row[2], row[3], row[4]) for row in migrated["load_fks"]
        }
        assert _business_rows(path) == business_before
        assert not any(
            "B3-Migration wurde nicht ausgeführt" in item
            for item in app.config.get("DATABASE_UPGRADE_WARNINGS", [])
        )
        with app.app_context():
            assert db.session.execute(db.text("PRAGMA foreign_keys")).scalar_one() == 1

        backups = _backups(path)
        assert len(backups) == 1
        _assert_same_logical_snapshot(before, _snapshot(backups[0]))
        with closing(sqlite3.connect(backups[0].resolve().as_uri() + "?mode=ro", uri=True)) as backup:
            assert backup.execute("PRAGMA quick_check").fetchone() == ("ok",)
    finally:
        _dispose(app)

    app = _start_app(path, monkeypatch)
    try:
        assert _snapshot(path) == migrated
    finally:
        _dispose(app)


def test_older_start_runs_a2_then_b3_and_preserves_business_data(tmp_path, monkeypatch):
    path = _create_legacy_database(
        tmp_path / "older.db", revision=OLDER, with_a2_data=True
    )
    _add_business_data(path)
    before = _snapshot(path)
    business_before = _business_rows(path)

    app = _start_app(path, monkeypatch)
    try:
        migrated = _snapshot(path)
        assert migrated["version"] == [(REVISION,)]
        assert ("billing_price_period", "pricing_model_id", "id") in {
            (row[2], row[3], row[4]) for row in migrated["load_fks"]
        }
        assert _business_rows(path) == business_before

        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as connection:
            labels = dict(connection.execute(
                "SELECT id, label FROM status_definitions WHERE id IN (7, 16, 17, 18)"
            ).fetchall())
        assert labels == {
            7: "Video",
            16: "Fallschirmmiete Verein",
            17: "Fallschirmmiete Gast",
            18: "Fallschirmmiete Tandemmaster",
        }

        event = app.config["DATABASE_MIGRATION_EVENT"]
        assert event["applied_revisions"] == [A2_STATUS, PREVIOUS, REVISION]
        report = Path(app.config["DATABASE_UPGRADE_REPORT"]).read_text(encoding="utf-8")
        assert "Phase A" in report and "Phase B" in report
        assert "keine gemeinsame Gesamttransaktion" in report

        backups = _backups(path)
        assert len(backups) == 1
        _assert_same_logical_snapshot(before, _snapshot(backups[0]))
    finally:
        _dispose(app)


def test_phase_a_failure_rolls_back_and_preserves_original_backup(tmp_path, monkeypatch):
    path = _create_legacy_database(
        tmp_path / "phase-a.db", revision=OLDER, with_a2_data=True
    )
    _add_business_data(path)
    before = _snapshot(path)
    business_before = _business_rows(path)
    real_upgrade = command.upgrade

    def fail_phase_a(config, revision):
        assert revision == PREVIOUS
        real_upgrade(config, A2_STATUS)
        raise RuntimeError("injected phase A failure")

    monkeypatch.setattr(command, "upgrade", fail_phase_a)
    with pytest.raises(RuntimeError, match="injected phase A failure"):
        _start_app(path, monkeypatch)

    _assert_same_logical_snapshot(before, _snapshot(path))
    assert _business_rows(path) == business_before
    backups = _backups(path)
    assert len(backups) == 1
    _assert_same_logical_snapshot(before, _snapshot(backups[0]))


def test_phase_b_failure_preserves_phase_a_and_restart_resumes(tmp_path, monkeypatch):
    path = _create_legacy_database(
        tmp_path / "phase-b.db", revision=OLDER, with_a2_data=True
    )
    _add_business_data(path)
    before = _snapshot(path)
    business_before = _business_rows(path)
    real_upgrade = command.upgrade

    def fail_phase_b(config, revision):
        if revision == REVISION:
            raise RuntimeError("injected phase B failure")
        return real_upgrade(config, revision)

    monkeypatch.setattr(command, "upgrade", fail_phase_b)
    with pytest.raises(RuntimeError, match="Upgrade-Phase A ist committed"):
        _start_app(path, monkeypatch)

    intermediate = _snapshot(path)
    assert intermediate["version"] == [(PREVIOUS,)]
    assert ("billing_price_period", "pricing_model_id", "id") not in {
        (row[2], row[3], row[4]) for row in intermediate["load_fks"]
    }
    assert _business_rows(path) == business_before
    backups = _backups(path)
    assert len(backups) == 1
    _assert_same_logical_snapshot(before, _snapshot(backups[0]))
    original_backup = _snapshot(backups[0])

    monkeypatch.setattr(command, "upgrade", real_upgrade)
    app = _start_app(path, monkeypatch)
    try:
        migrated = _snapshot(path)
        assert migrated["version"] == [(REVISION,)]
        assert ("billing_price_period", "pricing_model_id", "id") in {
            (row[2], row[3], row[4]) for row in migrated["load_fks"]
        }
        assert _business_rows(path) == business_before
        assert app.config["DATABASE_MIGRATION_EVENT"]["applied_revisions"] == [REVISION]
        with app.app_context():
            assert db.session.execute(db.text("PRAGMA foreign_keys")).scalar_one() == 1
            assert db.session.execute(db.text("PRAGMA foreign_key_check")).fetchall() == []
        assert len(_backups(path)) == 2
        assert _snapshot(backups[0]) == original_backup
    finally:
        _dispose(app)


def test_dedicated_runner_migrates_and_target_start_is_noop(tmp_path, monkeypatch):
    path = _create_legacy_database(tmp_path / "target.db")
    app = _migration_app(path)
    try:
        with app.app_context():
            config = app.extensions["migrate"].migrate.get_config(str(ROOT / "migrations"))
            connection = db.engine.connect()
            try:
                result = migration.run_dedicated_upgrade(config, connection, str(path))
                assert result["rebuild"] is True
                assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
            finally:
                connection.close()
                db.session.remove()
    finally:
        _dispose(app)

    migrated = _snapshot(path)
    assert migrated["version"] == [(REVISION,)]
    assert ("billing_price_period", "pricing_model_id", "id") in {
        (row[2], row[3], row[4]) for row in migrated["load_fks"]
    }

    app = _start_app(path, monkeypatch)
    try:
        warnings = app.config.get("DATABASE_UPGRADE_WARNINGS", [])
        assert not any("B3-Migration wurde nicht ausgeführt" in item for item in warnings)
        assert _snapshot(path) == migrated
    finally:
        _dispose(app)


def test_unexpected_legacy_schema_is_controlled_hard_stop(tmp_path, monkeypatch):
    path = _create_legacy_database(tmp_path / "unexpected.db")
    with closing(sqlite3.connect(path)) as connection:
        connection.execute("CREATE INDEX ix_load_unexpected ON load (status)")
        connection.commit()
    before = _snapshot(path)

    with pytest.raises(RuntimeError, match="unerwartete load-Indizes"):
        _start_app(path, monkeypatch)
    assert _snapshot(path) == before
    assert before["version"] == [(PREVIOUS,)]


def test_legacy_app_routes_work_with_isolated_data(tmp_path, monkeypatch):
    path = _create_legacy_database(tmp_path / "routes.db")
    app = _start_app(path, monkeypatch)
    try:
        from app.models.billing_config import BillingConfig, BillingPricePeriod
        from app.models.invoice import Invoice
        from app.models.load import Load
        from app.models.load_entry import LoadEntry
        from app.models.person import Person
        from app.services.neutral_install_seed import seed_neutral_installation

        with app.app_context():
            assert seed_neutral_installation() is True
            db.session.add(BillingConfig(
                company_name="Testverein",
                street="Flugplatz 1",
                zip_code="06842",
                city="Dessau",
            ))
            person = Person(
                first_name="Max",
                last_name="Muster",
                phone="0123456789",
                email="max@example.invalid",
                weight_kg=80,
            )
            db.session.add(person)
            db.session.flush()
            period = BillingPricePeriod.query.filter_by(id=1).one()
            load = Load(
                airfield_id=1,
                aircraft_id=6,
                load_number=1,
                height_m=3000,
                status="open",
                pricing_model_id=period.id,
                created_at=datetime(2026, 12, 1, 8, 0),
            )
            db.session.add(load)
            db.session.flush()
            db.session.add(LoadEntry(
                load_id=load.id,
                person_id=person.id,
                status_code="Gast",
                seat=1,
                height_m=3000,
            ))
            db.session.add(Invoice(
                person_id=person.id,
                created_at=datetime(2026, 12, 1, 10, 0),
                stage="final",
                seq_number=1,
                invoice_year=2026,
                payment_state="open",
                total_amount=35,
            ))
            db.session.commit()
            assert load.pricing_model_id == period.id

        client = app.test_client()
        with client.session_transaction() as session:
            session["is_admin"] = True
        for url in (
            "/loads/?show=active",
            "/pricing/",
            "/billing/invoices",
            "/loads/statistics",
        ):
            response = client.get(url)
            assert response.status_code == 200, url
    finally:
        _dispose(app)
