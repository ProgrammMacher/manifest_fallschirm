from __future__ import annotations

from contextlib import closing
from pathlib import Path
import runpy
import sqlite3

import pytest

from app.helpers import upgrade_review


def _database(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(path))) as connection:
        connection.execute("CREATE TABLE customer_marker (value TEXT)")
        connection.execute("INSERT INTO customer_marker VALUES ('customer')")
        connection.commit()


def test_search_finds_legacy_and_programdata_requires_explicit_choice(tmp_path, monkeypatch):
    project = tmp_path / "program"
    runtime = tmp_path / "runtime"
    programdata = tmp_path / "programdata"
    monkeypatch.setenv("PROGRAMDATA", str(programdata))
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "programfiles"))
    monkeypatch.setenv("PROGRAMFILES(X86)", str(tmp_path / "programfiles86"))
    old = project / "manifest.db"
    current = programdata / "ManifestFallschirm" / "data" / "manifest.db"
    _database(old)
    _database(current)

    with pytest.raises(upgrade_review.DatabaseChoiceRequired) as exc:
        upgrade_review.select_database_path(
            str(project), str(runtime), str(runtime / "data"), str(current)
        )
    assert set(exc.value.candidates) == {old.resolve(), current.resolve()}
    selected = upgrade_review.select_database_path(
        str(project), str(runtime), str(runtime / "data"), str(current), str(old)
    )
    assert Path(selected) == old.resolve()
    assert upgrade_review.review_candidate(old)[0] == "Manuelle Prüfung erforderlich"
    with closing(sqlite3.connect(str(old))) as connection:
        assert connection.execute("SELECT value FROM customer_marker").fetchone() == ("customer",)


def test_existing_legacy_database_prevents_creation_at_missing_explicit_path(tmp_path, monkeypatch):
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "programdata"))
    monkeypatch.delenv("PROGRAMFILES", raising=False)
    monkeypatch.delenv("PROGRAMFILES(X86)", raising=False)
    project = tmp_path / "program"
    runtime = tmp_path / "runtime"
    old = project / "data" / "manifest.db"
    target = runtime / "data" / "manifest.db"
    _database(old)
    with pytest.raises(upgrade_review.DatabaseChoiceRequired) as exc:
        upgrade_review.select_database_path(str(project), str(runtime), str(runtime / "data"), str(target))
    assert exc.value.candidates == [old.resolve()]
    assert not target.exists()


def test_standard_programdata_database_wins_without_explicit_path(tmp_path, monkeypatch):
    project = tmp_path / "project"
    runtime = tmp_path / "runtime"
    programdata = tmp_path / "ProgramData"
    project.mkdir()
    runtime.mkdir()
    monkeypatch.setenv("PROGRAMDATA", str(programdata))
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "programfiles"))
    monkeypatch.setenv("PROGRAMFILES(X86)", str(tmp_path / "programfiles86"))

    legacy = project / "data" / "manifest.db"
    standard = runtime / "data" / "database" / "manifest.db"
    _database(legacy)
    _database(standard)

    selected = upgrade_review.select_database_path(
        str(project), str(runtime), str(runtime / "data"), None
    )

    assert Path(selected) == standard.resolve()


def test_standard_database_priority_keeps_manual_explicit_selection(tmp_path, monkeypatch):
    project = tmp_path / "project"
    runtime = tmp_path / "runtime"
    programdata = tmp_path / "ProgramData"
    project.mkdir()
    runtime.mkdir()
    monkeypatch.setenv("PROGRAMDATA", str(programdata))
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "programfiles"))
    monkeypatch.setenv("PROGRAMFILES(X86)", str(tmp_path / "programfiles86"))

    legacy = project / "data" / "manifest.db"
    standard = runtime / "data" / "database" / "manifest.db"
    _database(legacy)
    _database(standard)

    selected = upgrade_review.select_database_path(
        str(project), str(runtime), str(runtime / "data"), str(legacy), str(legacy)
    )

    assert Path(selected) == legacy.resolve()


def test_existing_legacy_standard_database_prevents_empty_new_standard(tmp_path, monkeypatch):
    project = tmp_path / "project"
    runtime = tmp_path / "runtime"
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "ProgramData"))
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "programfiles"))
    monkeypatch.setenv("PROGRAMFILES(X86)", str(tmp_path / "programfiles86"))
    legacy_standard = runtime / "data" / "manifest.db"
    _database(legacy_standard)

    selected = upgrade_review.select_database_path(
        str(project), str(runtime), str(runtime / "data"), None
    )

    assert Path(selected) == legacy_standard.resolve()
    assert not (runtime / "data" / "database" / "manifest.db").exists()


def test_project_development_legacy_database_prevents_empty_new_path(tmp_path):
    project = tmp_path / "program"
    runtime = tmp_path / "runtime"
    legacy_development = project / "data" / "manifest.db"
    _database(legacy_development)

    selected = upgrade_review.select_database_path(
        str(project), str(runtime), str(runtime / "data"), None,
        project_development=True,
    )

    assert Path(selected) == legacy_development.resolve()
    assert not (project / "data" / "database" / "manifest.db").exists()


@pytest.mark.parametrize("project_exists", [False, True])
def test_project_development_start_ignores_other_databases_and_explicit_path(
    tmp_path, monkeypatch, project_exists
):
    project = tmp_path / "program"
    runtime = tmp_path / "runtime"
    programdata = tmp_path / "programdata"
    monkeypatch.setenv("PROGRAMDATA", str(programdata))
    monkeypatch.setenv("PROGRAMFILES", str(tmp_path / "programfiles"))
    monkeypatch.setenv("PROGRAMFILES(X86)", str(tmp_path / "programfiles86"))
    local = project / "data" / "database" / "manifest.db"
    other = programdata / "ManifestFallschirm" / "data" / "database" / "manifest.db"
    _database(other)
    if project_exists:
        _database(local)

    selected = upgrade_review.select_database_path(
        str(project), str(runtime), str(runtime / "data"), str(other),
        project_development=True,
    )
    assert Path(selected) == local
    assert local.exists() is project_exists


def test_in_memory_database_path_does_not_probe_existing_candidates(tmp_path, monkeypatch):
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "programdata"))

    def fail_if_searched(*_args):
        raise AssertionError("In-memory startup must not inspect machine databases")

    monkeypatch.setattr(upgrade_review, "database_candidates", fail_if_searched)
    selected = upgrade_review.select_database_path(
        str(tmp_path / "project"), str(tmp_path / "runtime"),
        str(tmp_path / "runtime" / "data"), ":memory:",
    )
    assert selected == ":memory:"


def test_run_py_requests_project_development_database(monkeypatch):
    import app

    calls = []
    monkeypatch.setattr(app, "create_app", lambda **kwargs: calls.append(kwargs))
    runpy.run_path(str(Path(__file__).resolve().parents[1] / "run.py"), run_name="test_run")
    assert calls == [{"project_development": True}]


def test_read_only_plausibility_checks_warn_without_mutating_data(tmp_path):
    path = tmp_path / "manifest.db"
    with closing(sqlite3.connect(str(path))) as connection:
        connection.executescript("""
            CREATE TABLE status_definitions (id INTEGER, code TEXT, vat_rate NUMERIC, is_active INTEGER);
            CREATE TABLE billing_price (period_id INTEGER, status_code TEXT, height_m INTEGER, price_eur NUMERIC);
            CREATE TABLE billing_price_period (id INTEGER);
            CREATE TABLE billing_orga_rule (period_id INTEGER, status_code TEXT);
            CREATE TABLE pricing_special_status (id INTEGER, name TEXT, is_active INTEGER);
            CREATE TABLE pricing_special_status_price (special_status_id INTEGER, period_id INTEGER, height_m INTEGER, price_eur NUMERIC);
            CREATE TABLE load_entry (status_code TEXT, pricing_special_status_id INTEGER, status_definition_id INTEGER);
            CREATE TABLE billing_config (id INTEGER);
            INSERT INTO billing_price_period VALUES (1);
            INSERT INTO billing_price VALUES (1, 'Unbekannt', 4000, 0);
            INSERT INTO pricing_special_status VALUES (1, 'Spezial', 1);
            INSERT INTO load_entry VALUES ('Unbekannt', NULL, NULL);
        """)
        connection.commit()
        before = list(connection.iterdump())
        classification, warnings, statuses, prices = upgrade_review.review_database(connection)
        assert classification == "Upgradefähig mit Warnung"
        assert any("Sonderstatus ohne Preis" in item for item in warnings)
        assert any("Preis 0 EUR" in item for item in warnings)
        assert any("Unbekannter Statuscode" in item for item in warnings)
        assert any("MwSt.-Definition" in item for item in warnings)
        assert any("Orga-Regel fehlt" in item for item in warnings)
        assert any("Abrechnungskonfiguration fehlt" in item for item in warnings)
        assert "Spezial" in statuses[0]
        assert prices == []
        assert list(connection.iterdump()) == before


def test_corrupt_database_requires_manual_review(tmp_path):
    path = tmp_path / "manifest.db"
    path.write_bytes(b"not a sqlite database")
    classification, warnings = upgrade_review.review_candidate(path)
    assert classification == "Manuelle Prüfung erforderlich"
    assert any("Datenbankprüfung fehlgeschlagen" in item for item in warnings)
    assert path.read_bytes() == b"not a sqlite database"


def test_special_status_price_missing_in_one_period_is_reported(tmp_path):
    with closing(sqlite3.connect(str(tmp_path / "manifest.db"))) as connection:
        connection.executescript("""
            CREATE TABLE status_definitions (id INTEGER, code TEXT, vat_rate NUMERIC, is_active INTEGER);
            CREATE TABLE billing_price (period_id INTEGER, status_code TEXT, height_m INTEGER, price_eur NUMERIC);
            CREATE TABLE billing_price_period (id INTEGER);
            CREATE TABLE billing_orga_rule (period_id INTEGER, status_code TEXT);
            CREATE TABLE pricing_special_status (id INTEGER, name TEXT, is_active INTEGER);
            CREATE TABLE pricing_special_status_price (special_status_id INTEGER, period_id INTEGER, height_m INTEGER, price_eur NUMERIC);
            CREATE TABLE load_entry (status_code TEXT, pricing_special_status_id INTEGER, status_definition_id INTEGER);
            CREATE TABLE billing_config (id INTEGER);
            INSERT INTO billing_price_period VALUES (1), (2);
            INSERT INTO pricing_special_status VALUES (1, 'Spezial', 1);
            INSERT INTO pricing_special_status_price VALUES (1, 1, 4000, 37);
        """)
        connection.commit()
        before = list(connection.iterdump())
        _, warnings, statuses, prices = upgrade_review.review_database(connection)
        assert any("Spezial (Periode 2)" in item for item in warnings)
        assert statuses == ["Spezial (ID 1, aktiv)"]
        assert prices == ["Spezial: Periode 1, 4000 m, 37 EUR"]
        assert list(connection.iterdump()) == before


def test_apparently_complete_masters_still_require_business_review(tmp_path):
    with closing(sqlite3.connect(str(tmp_path / "manifest.db"))) as connection:
        connection.executescript("""
            CREATE TABLE status_definitions (id INTEGER, code TEXT, vat_rate NUMERIC, is_active INTEGER);
            CREATE TABLE billing_price (period_id INTEGER, status_code TEXT, height_m INTEGER, price_eur NUMERIC);
            CREATE TABLE billing_price_period (id INTEGER);
            CREATE TABLE billing_orga_rule (period_id INTEGER, status_code TEXT);
            CREATE TABLE pricing_special_status (id INTEGER, name TEXT, is_active INTEGER);
            CREATE TABLE pricing_special_status_price (special_status_id INTEGER, period_id INTEGER, height_m INTEGER, price_eur NUMERIC);
            CREATE TABLE load_entry (status_code TEXT, pricing_special_status_id INTEGER, status_definition_id INTEGER);
            CREATE TABLE billing_config (id INTEGER);
            INSERT INTO billing_price_period VALUES (1);
            INSERT INTO status_definitions VALUES (1, 'Gast', 7, 1);
            INSERT INTO billing_price VALUES (1, 'Gast', 4000, 37);
            INSERT INTO billing_orga_rule VALUES (1, 'Gast');
            INSERT INTO billing_config VALUES (1);
        """)
        classification, warnings, _, _ = upgrade_review.review_database(connection)
        assert classification == "Upgradefähig mit Warnung"
        assert any("nicht vollständig automatisch überprüfbar" in warning for warning in warnings)


def test_migration_notice_is_pending_once_per_database_and_acknowledged_by_event(tmp_path):
    from app.helpers.migration_notice import (
        acknowledge_migration_notice,
        get_pending_migration_notice,
        queue_migration_notice,
    )

    runtime_home = tmp_path / "ProgramData" / "ManifestFallschirm"
    first_db = tmp_path / "one" / "manifest.db"
    second_db = tmp_path / "two" / "manifest.db"
    event = queue_migration_notice(
        str(runtime_home), str(first_db),
        source_versions=["old"], target_versions=["new"],
        applied_revisions=["revision_1"], app_version="1.3",
        report_path=str(tmp_path / "one" / "upgrade_report.txt"),
    )

    assert get_pending_migration_notice(str(runtime_home), str(first_db)) == event
    assert get_pending_migration_notice(str(runtime_home), str(second_db)) is None
    assert not acknowledge_migration_notice(str(runtime_home), str(first_db), "wrong-event")
    assert get_pending_migration_notice(str(runtime_home), str(first_db)) == event
    assert acknowledge_migration_notice(str(runtime_home), str(first_db), event["event_id"])
    assert get_pending_migration_notice(str(runtime_home), str(first_db)) is None


def test_acknowledged_migration_event_is_not_requeued_on_normal_start(tmp_path):
    from app.helpers.migration_notice import (
        acknowledge_migration_notice,
        get_pending_migration_notice,
        queue_migration_notice,
    )

    runtime_home = tmp_path / "ProgramData" / "ManifestFallschirm"
    database = tmp_path / "manifest.db"
    event_args = {
        "source_versions": ["old"],
        "target_versions": ["new"],
        "applied_revisions": ["revision_1"],
        "app_version": "1.3",
        "report_path": str(tmp_path / "upgrade_report.txt"),
    }
    first = queue_migration_notice(str(runtime_home), str(database), **event_args)
    assert acknowledge_migration_notice(str(runtime_home), str(database), first["event_id"])

    queue_migration_notice(str(runtime_home), str(database), **event_args)
    assert get_pending_migration_notice(str(runtime_home), str(database)) is None


def test_multiple_unacknowledged_migrations_are_preserved_in_order(tmp_path):
    from app.helpers.migration_notice import (
        acknowledge_migration_notice,
        get_pending_migration_notice,
        queue_migration_notice,
    )

    runtime_home = tmp_path / "ProgramData" / "ManifestFallschirm"
    database = tmp_path / "manifest.db"
    common = {"app_version": "1.3", "report_path": str(tmp_path / "upgrade_report.txt")}
    first = queue_migration_notice(
        str(runtime_home), str(database), source_versions=["a"], target_versions=["b"],
        applied_revisions=["r1"], **common,
    )
    second = queue_migration_notice(
        str(runtime_home), str(database), source_versions=["b"], target_versions=["c"],
        applied_revisions=["r2"], **common,
    )

    assert get_pending_migration_notice(str(runtime_home), str(database)) == first
    assert acknowledge_migration_notice(str(runtime_home), str(database), first["event_id"])
    assert get_pending_migration_notice(str(runtime_home), str(database)) == second


def test_startup_upgrade_writes_report_and_preserves_customer_masters(tmp_path, monkeypatch):
    from app import create_app, db
    from app.models.billing_config import BillingPrice, BillingPricePeriod
    from app.models.pricing_special_status import PricingSpecialStatus, PricingSpecialStatusPrice
    from flask_migrate import downgrade

    home = tmp_path / "home"
    data_dir = home / "data"
    path = data_dir / "database" / "manifest.db"
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(path))
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "1")
    monkeypatch.setattr(
        upgrade_review, "database_candidates",
        lambda *_args: [path.resolve()] if path.is_file() else [],
    )
    app = create_app()
    with app.app_context():
        period = BillingPricePeriod.query.first()
        special = PricingSpecialStatus(name="Kundenspezial", is_active=True)
        db.session.add(special)
        db.session.flush()
        db.session.add(PricingSpecialStatusPrice(
            special_status_id=special.id, period_id=period.id, height_m=4000, price_eur=0
        ))
        BillingPrice.query.filter_by(status_code="Partner-Verein").delete()
        db.session.commit()
        downgrade(directory=str(Path(__file__).resolve().parents[1] / "migrations"),
                  revision="20261203_special_status_active_only")
        db.session.remove()
        db.engine.dispose()

    updated = create_app()
    with updated.app_context():
        assert BillingPrice.query.filter_by(status_code="Partner-Verein").count() == 0
        assert PricingSpecialStatus.query.filter_by(name="Kundenspezial").count() == 1
        assert updated.config["DATABASE_UPGRADE_CLASSIFICATION"] == "Upgradefähig mit Warnung"
        migration_event = updated.config["DATABASE_MIGRATION_EVENT"]
        assert migration_event is not None
        assert migration_event["applied_revisions"]
        from app.helpers.migration_notice import get_pending_migration_notice
        assert get_pending_migration_notice(str(home), str(path)) == migration_event
        db.session.remove()
        db.engine.dispose()
    report_path = data_dir / "upgrade_report.txt"
    report = report_path.read_text(encoding="utf-8")
    assert "Ursprungsversion: 20261203_special_status_active_only" in report
    assert "Zielversion: 20261219_loadentry_aff_single" in report
    assert "20261204_aircraft_payload" in report
    assert "20261205_legacy_archive_payload" in report
    assert "20261208_invoice_number_per_year" in report
    assert "Kundenspezial" in report and "Sonderpreis 0 EUR" in report
    assert len(list((data_dir / "backup").glob("*.db"))) == 1
    assert not (path.parent / "backup").exists()
    assert not (path.parent / "upgrade_report.txt").exists()
    restarted = create_app()
    with restarted.app_context():
        assert restarted.config["PENDING_DATABASE_MIGRATION_NOTICE"] == migration_event
        assert restarted.config["DATABASE_MIGRATION_EVENT"] is None
        db.session.remove()
        db.engine.dispose()
    history = report_path.read_text(encoding="utf-8")
    assert history.startswith(report.rstrip())
    assert history.count("MANIFeST OU - Upgrade-Protokoll") == 2
    assert "20261204_aircraft_payload" in history
    assert len(list((data_dir / "backup").glob("*.db"))) == 2
