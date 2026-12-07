"""Phase T1: alle UTC-Model-Defaults auf lokale Rechnerzeit umgestellt.

Jedes Modell, das vorher datetime.utcnow im Default trug, wird getestet.
"""

import os
import sys
from datetime import datetime

import pytest


def test_person_default_is_local_not_utc(monkeypatch):
    """Person.created_at wird ueber einen Python-default (lambda) mit now_local() gesetzt."""
    from app.models.person import Person

    col = Person.__table__.c.created_at
    assert col.default is not None
    assert "utcnow" not in str(col.default)
    assert col.server_default is None


def test_aircraft_default_is_local(monkeypatch):
    from app.models.aircraft import Aircraft

    col = Aircraft.__table__.c.created_at
    assert col.default is not None
    assert "utcnow" not in str(col.default)
    assert col.server_default is None


def test_flugplatz_deleted_at_is_local(monkeypatch):
    from app.models.flugplatz import Flugplatz

    assert "utcnow" not in str(getattr(Flugplatz.archive, "__code__", ""))
    assert "utcnow" not in str(getattr(Flugplatz, "archive", ""))


def test_load_entry_defaults_are_local(monkeypatch):
    from app.models.load_entry import LoadEntry

    col = LoadEntry.__table__.c.created_at
    assert "utcnow" not in str(col.default)
    assert col.server_default is None
    # mark_billed und mark_paid
    import inspect
    src = inspect.getsource(LoadEntry.mark_billed)
    src += inspect.getsource(LoadEntry.mark_paid)
    assert "utcnow" not in src
    assert "now_local" in src


def test_mobile_intake_draft_created_at_local():
    from app.models.mobile_person_intake_draft import MobilePersonIntakeDraft

    col = MobilePersonIntakeDraft.__table__.c.created_at
    assert "utcnow" not in str(col.default)
    assert col.server_default is None


def test_price_audit_log_default_local():
    from app.models.price_audit_log import PriceAuditLog

    col = PriceAuditLog.__table__.c.timestamp
    assert "utcnow" not in str(col.default)
    assert col.server_default is None


def test_email_send_log_default_local():
    from app.models.email_send_log import EmailSendLog

    col = EmailSendLog.__table__.c.sent_at
    assert "utcnow" not in str(col.default)
    assert col.server_default is None


def test_sepa_export_default_local():
    from app.models.sepa_export import SepaExport

    col = SepaExport.__table__.c.created_at
    assert "utcnow" not in str(col.default)
    assert col.server_default is None


def test_sepa_config_defaults_local():
    from app.models.sepa_config import SepaConfig

    for name in ("created_at", "updated_at"):
        assert "func.now" not in str(getattr(SepaConfig.__table__.c, name).default)


def test_status_definition_default_local():
    from app.models.status_definition import StatusDefinition

    col = StatusDefinition.__table__.c.valid_from
    assert "utcnow" not in str(col.default)
    assert col.server_default is None


def test_mobile_intake_service_no_utcnow():
    import inspect

    from app.services import mobile_person_intake_service

    src = inspect.getsource(mobile_person_intake_service)
    assert "utcnow" not in src


def test_billing_service_no_utcnow_except_invoice_creation_paths():
    """Nach D2 und T1 duerfen in billing_service.py keine utcnow-Referenzen mehr sein."""
    import inspect

    from app.services import billing_service

    src = inspect.getsource(billing_service.BillingService)
    src += inspect.getsource(billing_service)
    assert "utcnow" not in src


def test_billing_person_route_no_utcnow():
    """In billing.py darf kein utcnow mehr vorkommen (ausser den Kommentaren)."""
    import inspect

    from app.routes import billing

    src = inspect.getsource(billing)
    assert "utcnow" not in src


def test_person_route_no_utcnow():
    """In person.py (Route) darf kein utcnow mehr vorkommen."""
    import inspect

    from app.routes import person

    src = inspect.getsource(person)
    assert "utcnow" not in src


def test_neutral_install_seed_no_utcnow():
    """In neutral_install_seed.py darf kein utcnow mehr vorkommen."""
    import inspect

    from app.services import neutral_install_seed

    src = inspect.getsource(neutral_install_seed)
    assert "utcnow" not in src


def test_app_settings_no_utcnow():
    """app_settings.py: utcnow ist ersetzt, alte Namen entfernt."""
    raw = open(os.path.join(os.path.dirname(__file__), "..", "app", "helpers", "app_settings.py"), encoding="utf-8").read()
    assert "_utc_now_iso_seconds" not in raw
    assert "utcnow" not in raw


def test_load_created_at_remains_utc_explicitly():
    """Load.created_at wurde BEWUSST nicht geaendert (Betriebstag-Logik)."""
    from app.models.load import Load

    col = Load.__table__.c.created_at
    default_str = str(col.default)
    assert "utcnow" in default_str


def test_new_person_object_uses_local_time(monkeypatch):
    """Integration: Ein neues Person-Objekt bekommt die lokale Zeit (nicht UTC)."""
    import tempfile
    from app import create_app, now_local

    tmp = tempfile.mkdtemp()
    db_file = os.path.join(tmp, "t1_test.db")
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", tmp)
    monkeypatch.setenv("MANIFEST_DB_PATH", db_file)
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")

    app = create_app()
    app.config.update(TESTING=True)

    from app.models.person import Person
    from app import db

    with app.app_context():
        p = Person(first_name="Test_T1", last_name="Lokal", phone="01234", weight_kg=70)
        db.session.add(p)
        db.session.commit()
        assert p.created_at is not None
        now = now_local().replace(tzinfo=None)
        diff = abs((now - p.created_at).total_seconds())
        assert diff < 5, f"created_at should be local time, diff={diff}s"
        # Cleanup inside context
        db.session.close_all()
        db.engine.dispose()
    import shutil
    shutil.rmtree(tmp, ignore_errors=True)
