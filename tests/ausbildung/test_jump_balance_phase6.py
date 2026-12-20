"""Phase 6 – kursbezogene Sprungzählung (isolierte Test-DB)."""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal

import pytest

from app.services.neutral_install_seed import _COURSES


@pytest.fixture()
def app(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    (runtime / "secrets").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime / "manifest_test.db"))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")

    from app import create_app, db

    app = create_app()
    app.config.update(TESTING=True)
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)
        db.drop_all()
        db.create_all()
        from app.models.course import Course
        from app.models.status_definition import StatusDefinition

        for code, name, jumps, status, sort in _COURSES:
            db.session.add(Course(code=code, name=name, jumps=jumps,
                                  student_status=status, is_active=True, sort_order=sort))
        for code, label, order in (
            ("Lehrer", "Lehrer", 10),
            ("Schüler", "Schüler", 20),
            ("Schüler Ek 1", "Schüler (Ek 1)", 30),
            ("Schüler Ek 2", "Schüler (Ek 2)", 40),
            ("Schüler Ergänz 4", "Schüler (Ergänz 4)", 50),
            ("Schüler GK 6", "Schüler (GK 6)", 60),
        ):
            db.session.add(StatusDefinition(
                code=code, label=label, sort_order=order, vat_rate=Decimal("0.00"),
                is_active=True, valid_from=datetime(2020, 1, 1),
            ))
        db.session.commit()
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


def _client(app):
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["is_admin"] = True
    return client


def _person(app, first="Test", last="Person", *, student=False, teacher=False):
    from app import db
    from app.models.person import Person

    with app.app_context():
        p = Person(first_name=first, last_name=last, phone="1", weight_kg=80,
                   is_student=student, is_teacher=teacher)
        db.session.add(p)
        db.session.commit()
        return p.id


def _course_invoice(app, person_id, code, *, stage="final", deleted=False):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem

    with app.app_context():
        inv = Invoice(person_id=person_id, stage=stage, is_deleted=deleted,
                      seq_number=None, invoice_year=None, total_amount=Decimal("290.00"),
                      created_at=datetime(2026, 1, 1))
        db.session.add(inv)
        db.session.flush()
        db.session.add(InvoiceItem(
            invoice_id=inv.id, amount=Decimal("290.00"), vat_rate=Decimal("0.00"),
            net_amount=Decimal("290.00"), vat_amount=Decimal("0.00"),
            description="Kurs", item_source="manual", quantity=Decimal("1"),
            unit_price_gross=Decimal("290.00"), manual_position_code=code,
        ))
        db.session.commit()
        return inv.id


def _entry(app, person_id, status_code, *, load_status="open"):
    import uuid

    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry

    token = uuid.uuid4().hex[:8]
    with app.app_context():
        field = Flugplatz(name=f"Platz-{token}", color="#123456", active=True)
        aircraft = Aircraft(type="Test", registration=f"D-{token}", seats=4, active=True)
        db.session.add_all([field, aircraft])
        db.session.flush()
        load = Load(load_number=1, status=load_status, height_m=3000,
                    airfield=field, aircraft=aircraft,
                    actual_time=datetime(2026, 1, 1, 10, 0))
        db.session.add(load)
        db.session.flush()
        entry = LoadEntry(load_id=load.id, person_id=person_id, seat=1,
                          status_code=status_code, height_m=3000)
        db.session.add(entry)
        db.session.commit()
        return entry.id


def _quota(app, person_id, code="course_ek2"):
    from app.services.jump_balance import get_course_quota

    with app.app_context():
        q = get_course_quota(person_id, code)
        return (q.entitlement, q.consumed, q.remaining, q.available, q.exhausted)


# ---------------------------------------------------------------------------
# Grundkontingente je Kurs
# ---------------------------------------------------------------------------
def test_entitlements_per_course(app):
    pid = _person(app)
    for code, jumps in (("course_ek1", 1), ("course_ek2", 2),
                        ("course_ergaenz", 4), ("course_gk", 6)):
        _course_invoice(app, pid, code)
        ent, consumed, remaining, available, exhausted = _quota(app, pid, code)
        assert ent == jumps
        assert consumed == 0
        assert remaining == jumps
        assert available is True
        assert exhausted is False


def test_no_course_invoice_means_no_quota(app):
    pid = _person(app)
    assert _quota(app, pid, "course_ek2") == (0, 0, 0, False, True)


def test_deposit_invoice_grants_no_jumps(app):
    pid = _person(app)
    _course_invoice(app, pid, "course_ek2_deposit")
    assert _quota(app, pid, "course_ek2")[0] == 0


def test_draft_invoice_grants_no_jumps(app):
    pid = _person(app)
    _course_invoice(app, pid, "course_ek2", stage="draft")
    assert _quota(app, pid, "course_ek2")[0] == 0


def test_deleted_invoice_grants_no_jumps(app):
    pid = _person(app)
    _course_invoice(app, pid, "course_ek2", deleted=True)
    assert _quota(app, pid, "course_ek2")[0] == 0


def test_historical_final_invoice_is_counted(app):
    pid = _person(app)
    _course_invoice(app, pid, "course_gk")  # final, 2026, historische Zuordnung
    assert _quota(app, pid, "course_gk")[0] == 6


# ---------------------------------------------------------------------------
# Verbrauch
# ---------------------------------------------------------------------------
def test_stored_entry_reduces_remaining(app):
    pid = _person(app)
    _course_invoice(app, pid, "course_ek2")
    _entry(app, pid, "Schüler Ek 2", load_status="open")
    assert _quota(app, pid, "course_ek2") == (2, 1, 1, True, False)


def test_completed_load_also_counts(app):
    pid = _person(app)
    _course_invoice(app, pid, "course_ek2")
    _entry(app, pid, "Schüler Ek 2", load_status="completed")
    assert _quota(app, pid, "course_ek2")[1] == 1


def test_editing_same_entry_does_not_double_count(app):
    from app import db
    from app.models.load_entry import LoadEntry

    pid = _person(app)
    _course_invoice(app, pid, "course_ek2")
    entry_id = _entry(app, pid, "Schüler Ek 2")
    with app.app_context():
        e = db.session.get(LoadEntry, entry_id)
        e.height_m = 4000
        e.status_code = "Schüler Ek 2"
        db.session.commit()
    assert _quota(app, pid, "course_ek2")[1] == 1


def test_deleting_entry_updates_consumption(app):
    from app import db
    from app.models.load_entry import LoadEntry

    pid = _person(app)
    _course_invoice(app, pid, "course_ek2")
    entry_id = _entry(app, pid, "Schüler Ek 2")
    assert _quota(app, pid, "course_ek2")[1] == 1
    with app.app_context():
        db.session.delete(db.session.get(LoadEntry, entry_id))
        db.session.commit()
    assert _quota(app, pid, "course_ek2")[1] == 0


def test_status_change_updates_consumption(app):
    from app import db
    from app.models.load_entry import LoadEntry

    pid = _person(app)
    _course_invoice(app, pid, "course_ek2")
    entry_id = _entry(app, pid, "Schüler Ek 2")
    with app.app_context():
        db.session.get(LoadEntry, entry_id).status_code = "Schüler"
        db.session.commit()
    assert _quota(app, pid, "course_ek2")[1] == 0
    with app.app_context():
        db.session.get(LoadEntry, entry_id).status_code = "Schüler Ek 2"
        db.session.commit()
    assert _quota(app, pid, "course_ek2")[1] == 1


def test_ek2_and_ergaenz_remain_separate(app):
    pid = _person(app)
    _course_invoice(app, pid, "course_ek2")
    _course_invoice(app, pid, "course_ergaenz")
    _entry(app, pid, "Schüler Ek 2")
    assert _quota(app, pid, "course_ek2") == (2, 1, 1, True, False)
    assert _quota(app, pid, "course_ergaenz") == (4, 0, 4, True, False)


def test_normal_student_jump_consumes_no_course_quota(app):
    pid = _person(app)
    _course_invoice(app, pid, "course_ek2")
    _entry(app, pid, "Schüler")
    assert _quota(app, pid, "course_ek2")[1] == 0
    assert _quota(app, pid, "course_ergaenz")[1] == 0


def test_aff_invoice_and_status_do_not_touch_phase6_quota(app):
    pid = _person(app)
    _course_invoice(app, pid, "course_aff")
    _entry(app, pid, "Schueler-Aff-2")
    for code in ("course_ek1", "course_ek2", "course_ergaenz", "course_gk"):
        assert _quota(app, pid, code)[0] == 0
        assert _quota(app, pid, code)[1] == 0



# ---------------------------------------------------------------------------
# Serverseitige Speicherprüfung
# ---------------------------------------------------------------------------
def _validate(app, existing, desired):
    from app.services.jump_balance import validate_course_quota_for_save

    with app.app_context():
        return validate_course_quota_for_save(existing, desired)


def test_validation_allows_within_quota(app):
    pid = _person(app)
    _course_invoice(app, pid, "course_ek2")
    assert _validate(app, [], [(1, pid, "Schüler Ek 2")]) is None


def test_validation_blocks_without_invoice(app):
    pid = _person(app)
    msg = _validate(app, [], [(1, pid, "Schüler Ek 2")])
    assert msg and "keine gültige vollständige Kursrechnung" in msg


def test_validation_blocks_exceeding(app):
    pid = _person(app)
    _course_invoice(app, pid, "course_ek2")
    _entry(app, pid, "Schüler Ek 2")
    _entry(app, pid, "Schüler Ek 2")
    msg = _validate(app, [], [(1, pid, "Schüler Ek 2")])
    assert msg and "bereits verbraucht" in msg


def test_validation_allows_already_over_without_increase(app):
    pid = _person(app)
    _course_invoice(app, pid, "course_ek1")  # entitlement 1
    _entry(app, pid, "Schüler Ek 1")
    _entry(app, pid, "Schüler Ek 1")  # historisch bereits über Kontingent
    # Bestehender Eintrag bleibt unverändert -> keine Erhöhung.
    assert _validate(app, [(1, pid, "Schüler Ek 1")], [(1, pid, "Schüler Ek 1")]) is None


def test_validation_blocks_increase_while_over(app):
    pid = _person(app)
    _course_invoice(app, pid, "course_ek1")
    _entry(app, pid, "Schüler Ek 1")
    _entry(app, pid, "Schüler Ek 1")
    msg = _validate(app, [], [(2, pid, "Schüler Ek 1")])
    assert msg


def test_validation_allows_normal_student_and_deposit(app):
    pid = _person(app)
    _course_invoice(app, pid, "course_ek2_deposit")
    assert _validate(app, [], [(1, pid, "Schüler")]) is None


# ---------------------------------------------------------------------------
# Integration save_load()
# ---------------------------------------------------------------------------
def _route_fixture(app):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.person import Person

    with app.app_context():
        teacher = Person(first_name="Lea", last_name="Lehrer", phone="1",
                         weight_kg=80, is_teacher=True)
        student = Person(first_name="Sam", last_name="Schueler", phone="2",
                         weight_kg=80, is_student=True)
        field = Flugplatz(name="Testplatz", color="#123456", active=True)
        aircraft = Aircraft(type="Test", registration="D-ROUTE", seats=2, active=True)
        db.session.add_all([teacher, student, field, aircraft])
        db.session.flush()
        load = Load(load_number=1, status="open", height_m=3000,
                    airfield=field, aircraft=aircraft,
                    actual_time=datetime(2026, 1, 1, 10, 0))
        db.session.add(load)
        db.session.commit()
        return load.id, teacher.id, student.id


def _save_data(teacher_id, student_id, student_status="Schüler Ek 2"):
    return {
        "height_m": "3000",
        "fuel_required": "0",
        "actual_date": "2026-01-01",
        "actual_time_hm": "10:00",
        "extra_seats_ui": "0",
        "seat_1_person": str(teacher_id),
        "seat_1_status_code": "Lehrer",
        "seat_1_height_m": "3000",
        "seat_2_person": str(student_id),
        "seat_2_status_code": student_status,
        "seat_2_height_m": "3000",
    }


def _flashes(client):
    with client.session_transaction() as sess:
        return [m for _cat, m in sess.get("_flashes", [])]


def test_route_blocks_course_status_without_invoice(app):
    from app import db
    from app.models.load_entry import LoadEntry

    load_id, teacher_id, student_id = _route_fixture(app)
    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save",
                       data=_save_data(teacher_id, student_id))
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert any("keine gültige vollständige Kursrechnung" in m for m in msgs)
    with app.app_context():
        assert LoadEntry.query.filter_by(person_id=student_id).count() == 0


def test_route_allows_course_status_with_invoice(app):
    from app import db
    from app.models.load_entry import LoadEntry

    load_id, teacher_id, student_id = _route_fixture(app)
    _course_invoice(app, student_id, "course_ek2")
    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save",
                       data=_save_data(teacher_id, student_id))
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert any("Load gespeichert" in m for m in msgs), msgs
    with app.app_context():
        entries = LoadEntry.query.filter_by(person_id=student_id).all()
        assert len(entries) == 1
        assert entries[0].status_code == "Schüler Ek 2"


def test_route_normal_student_status_allowed_after_confirmation(app):
    from app import db
    from app.models.load_entry import LoadEntry

    load_id, teacher_id, student_id = _route_fixture(app)
    client = _client(app)
    data = _save_data(teacher_id, student_id, "Schüler")
    data["seat_2_student_confirm"] = "1"
    resp = client.post(f"/loads/{load_id}/save", data=data)
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert any("Load gespeichert" in m for m in msgs), msgs
    with app.app_context():
        assert LoadEntry.query.filter_by(person_id=student_id).count() == 1



def test_route_blocks_exceeding_quota(app):
    from app import db
    from app.models.load_entry import LoadEntry

    load_id, teacher_id, student_id = _route_fixture(app)
    _course_invoice(app, student_id, "course_ek1")  # 1 Sprung verfügbar
    _entry(app, student_id, "Schüler Ek 1")          # bereits 1 verbraucht
    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save",
                       data=_save_data(teacher_id, student_id, "Schüler Ek 1"))
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert any("bereits verbraucht" in m for m in msgs), msgs
    with app.app_context():
        entries = LoadEntry.query.filter_by(person_id=student_id).all()
        assert len(entries) == 1  # keine neue Teiländerung im bearbeiteten Load


def test_acceptance_course_soft_delete_below_consumed_quota(app):
    """Dokumentiert den bestehenden Übergang bei Entitlement < Verbrauch."""
    from app import db
    from app.models.invoice import Invoice
    from app.models.load_entry import LoadEntry
    from app.routes.billing import _finalize_invoice_for_billing
    from app.services.jump_balance import (
        classic_status_course_map, classic_status_is_available, get_course_quotas,
    )

    person_id = _person(app, "Kurs", "Storno")
    invoice_id = _course_invoice(app, person_id, "course_ek1")
    with app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        _finalize_invoice_for_billing(invoice)
        db.session.commit()
        assert invoice.stage == "final"
        assert invoice.seq_number is not None

    first_entry_id = _entry(app, person_id, "Schüler Ek 1")
    second_entry_id = _entry(app, person_id, "Schüler Ek 1")
    assert _quota(app, person_id, "course_ek1") == (1, 2, 0, False, True)

    response = _client(app).post(
        f"/billing/invoice/{invoice_id}/soft_delete", data={}, follow_redirects=False,
    )
    assert response.status_code == 302
    with app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        assert invoice.is_deleted is True
        assert invoice.deleted_at is not None
        assert LoadEntry.query.filter(
            LoadEntry.id.in_([first_entry_id, second_entry_id])
        ).count() == 2

    # Entitlement 0, Verbrauch 2, Rest 0: kein negativer Restwert.
    assert _quota(app, person_id, "course_ek1") == (0, 2, 0, False, True)
    with app.app_context():
        quotas = get_course_quotas(person_id)
        status_map = classic_status_course_map()
        assert classic_status_is_available(quotas, "Schüler Ek 1", status_map) is False
        # Bestehende Normal-Schülerregel nach Entfall aller Kursentitlements dokumentieren.
        assert classic_status_is_available(quotas, "Schüler", status_map) is True

    status = "Schüler Ek 1"
    existing = [(1, person_id, status), (2, person_id, status)]
    # Unveränderte historische Einträge bleiben speicherbar.
    assert _validate(app, existing, existing) is None
    # Eine zusätzliche Erhöhung wird serverseitig blockiert.
    message = _validate(app, existing, existing + [(3, person_id, status)])
    assert message
