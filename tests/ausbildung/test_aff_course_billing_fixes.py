"""Gezielte Tests: Höhenmeldung, AFF ohne Kursrechnung, Ausbildungskurs-Rechnungsseite."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest

from app.services.neutral_install_seed import _COURSES, _COURSE_PRICES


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
        from app.models.billing_config import BillingConfig, BillingPrice, BillingPricePeriod
        from app.models.course import Course, CoursePrice
        from app.models.status_definition import StatusDefinition

        db.session.add(BillingConfig(company_name="Test", street="S", zip_code="1", city="C"))
        period = BillingPricePeriod(id=7, name="Dessau ab August 2026",
                                    valid_from=date(2026, 1, 1), valid_to=None)
        db.session.add(period)
        db.session.flush()
        for status, price in (
            ("Gast", Decimal("35.00")),
            ("Schueler-Aff-1", Decimal("120.00")),
            ("Schueler-Aff-2", Decimal("180.00")),
            ("Aff-Lehrer", Decimal("180.00")),
        ):
            # 1500 ist bewusst NICHT vorhanden (nz).
            for height in (3000, 4000):
                db.session.add(BillingPrice(
                    period_id=period.id, status_code=status, height_m=height,
                    price_eur=price, ku_credit_payout_basis="gross",
                ))
        for code, name, jumps, student_status, sort in _COURSES:
            db.session.add(Course(code=code, name=name, jumps=jumps,
                                  student_status=student_status, is_active=True, sort_order=sort))
        db.session.flush()
        courses = {c.code: c for c in Course.query.all()}
        for code, price, vat in _COURSE_PRICES:
            db.session.add(CoursePrice(
                period_id=period.id, course_id=courses[code].id,
                price_eur=Decimal(price), vat_rate=Decimal(vat),
            ))
        for code, label, order in (
            ("Gast", "Gast", 10),
            ("Aff-Lehrer", "Aff-Lehrer", 20),
            ("Schueler-Aff-1", "AFF-Schüler (1 Lehrer)", 30),
            ("Schueler-Aff-2", "AFF-Schüler (2 Lehrer)", 40),
        ):
            db.session.add(StatusDefinition(
                code=code, label=label, sort_order=order, vat_rate=Decimal("0.00"),
                is_active=True, valid_from=datetime(2020, 1, 1),
            ))
        db.session.commit()
        app.config["TEST_PERIOD_ID"] = period.id
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


def _client(app):
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["is_admin"] = True
        sess["active_pricing_model_id"] = app.config["TEST_PERIOD_ID"]
    return client


def _person(app, first="Test", last="Person", *, aff_student=False, aff_teacher=False,
            is_student=False, is_teacher=False):
    from app import db
    from app.models.person import Person

    with app.app_context():
        p = Person(first_name=first, last_name=last, phone="1", weight_kg=80,
                   is_aff_student=aff_student, is_aff_teacher=aff_teacher,
                   is_student=is_student, is_teacher=is_teacher)
        db.session.add(p)
        db.session.commit()
        return p.id


def _load(app, *, seats=1, height=4000):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load

    with app.app_context():
        field = Flugplatz(name="Fixplatz", color="#123456", active=True)
        aircraft = Aircraft(type="Test", registration="D-FIX1", seats=seats, active=True)
        db.session.add_all([field, aircraft])
        db.session.flush()
        load = Load(load_number=1, status="open", height_m=height,
                    airfield=field, aircraft=aircraft, pricing_model_id=7,
                    actual_time=datetime(2026, 1, 1, 10, 0))
        db.session.add(load)
        db.session.commit()
        return load.id


def _flashes(client):
    with client.session_transaction() as sess:
        return [m for _cat, m in sess.get("_flashes", [])]


def _entries(app, load_id):
    from app.models.load_entry import LoadEntry

    with app.app_context():
        return LoadEntry.query.filter_by(load_id=load_id).all()


def _save_data(load_id, seats, *, height="3000", attempted=""):
    data = {
        "height_m": "4000",
        "fuel_required": "0",
        "actual_date": "2026-01-01",
        "actual_time_hm": "10:00",
        "extra_seats_ui": "0",
    }
    for seat, (person_id, status) in seats.items():
        data[f"seat_{seat}_person"] = str(person_id)
        data[f"seat_{seat}_status_code"] = status
        data[f"seat_{seat}_height_m"] = height
        data[f"seat_{seat}_height_attempted"] = attempted
    return data


# ---------------------------------------------------------------------------
# Höhenvalidierung
# ---------------------------------------------------------------------------
def test_missing_height_message(app):
    load_id = _load(app, seats=1)
    pid = _person(app)
    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save",
                       data=_save_data(load_id, {1: (pid, "Gast")}, height="", attempted=""))
    assert resp.status_code == 302
    assert any("Absprunghöhe fehlt" in m for m in _flashes(client))
    assert _entries(app, load_id) == []


def test_nz_height_message(app):
    load_id = _load(app, seats=1)
    pid = _person(app)
    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save",
                       data=_save_data(load_id, {1: (pid, "Gast")}, height="1500"))
    assert resp.status_code == 302
    assert any("Absprunghöhe 1500 m" in m and "nicht zulässig" in m for m in _flashes(client))
    assert _entries(app, load_id) == []


def test_attempted_nz_height_message(app):
    load_id = _load(app, seats=1)
    pid = _person(app)
    client = _client(app)
    resp = client.post(
        f"/loads/{load_id}/save",
        data=_save_data(load_id, {1: (pid, "Gast")}, height="", attempted="1500"),
    )
    assert resp.status_code == 302
    assert any("Absprunghöhe 1500 m" in m and "nicht zulässig" in m for m in _flashes(client))
    assert _entries(app, load_id) == []


def test_valid_height_saves(app):
    load_id = _load(app, seats=1)
    pid = _person(app)
    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save",
                       data=_save_data(load_id, {1: (pid, "Gast")}, height="3000"))
    assert resp.status_code == 302
    assert any("Load gespeichert" in m for m in _flashes(client))
    entries = _entries(app, load_id)
    assert len(entries) == 1 and entries[0].height_m == 3000


# ---------------------------------------------------------------------------
# AFF ohne Kursrechnung
# ---------------------------------------------------------------------------
def _aff_setup(app):
    load_id = _load(app, seats=3)
    t1 = _person(app, "Tom", "Eins", aff_teacher=True)
    t2 = _person(app, "Tom", "Zwei", aff_teacher=True)
    student = _person(app, "Test", "Aff", aff_student=True, is_student=True)
    return load_id, t1, t2, student


def _aff_data(load_id, t1, t2, student, *, status="Schueler-Aff-2", repeat=False, confirm=False):
    data = _save_data(load_id, {
        1: (t1, "Aff-Lehrer"),
        2: (t2, "Aff-Lehrer"),
        3: (student, status),
    })
    if repeat:
        data["seat_3_is_aff_repeat"] = "1"
    if confirm:
        data["seat_3_aff_confirm"] = "1"
    return data


def test_aff2_without_invoice_requires_confirmation(app):
    load_id, t1, t2, student = _aff_setup(app)
    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save",
                       data=_aff_data(load_id, t1, t2, student))
    assert resp.status_code == 302
    assert any("Kein AFF-Kurs vorhanden" in m for m in _flashes(client))
    assert _entries(app, load_id) == []


def test_aff2_without_invoice_paid_after_confirmation(app):
    from app.services.billing_service import BillingService
    from app.services.jump_balance import get_aff_quota

    load_id, t1, t2, student = _aff_setup(app)
    data = _aff_data(load_id, t1, t2, student, repeat=False, confirm=True)
    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save", data=data)
    assert resp.status_code == 302
    assert any("Load gespeichert" in m for m in _flashes(client))
    entries = _entries(app, load_id)
    assert len(entries) == 3
    student_entry = next(e for e in entries if e.person_id == student)
    assert student_entry.status_code == "Schueler-Aff-2"
    assert bool(student_entry.is_aff_repeat) is False
    assert bool(student_entry.is_aff_single) is True
    entry_id = student_entry.id
    with app.app_context():
        from app import db
        from app.models.load_entry import LoadEntry

        fresh_entry = db.session.get(LoadEntry, entry_id)
        assert BillingService.calculate_price_for_entry(fresh_entry) == Decimal("180.00")
        quota = get_aff_quota(student)
        assert quota.regular_2 == 0 and quota.repeat_2 == 0 and quota.single_2 == 1


def test_aff1_without_invoice_paid_after_confirmation(app):
    from app.services.billing_service import BillingService
    from app.services.jump_balance import get_aff_quota

    load_id, t1, _t2, student = _aff_setup(app)
    data = _aff_data(load_id, t1, t1, student, status="Schueler-Aff-1",
                     repeat=False, confirm=True)
    data["seat_2_person"] = ""  # AFF-1: genau ein AFF-Lehrer
    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save", data=data)
    assert resp.status_code == 302
    assert any("Load gespeichert" in m for m in _flashes(client))
    entries = _entries(app, load_id)
    student_entry = next(e for e in entries if e.person_id == student)
    assert student_entry.status_code == "Schueler-Aff-1"
    assert bool(student_entry.is_aff_repeat) is False
    assert bool(student_entry.is_aff_single) is True
    entry_id = student_entry.id
    with app.app_context():
        from app import db
        from app.models.load_entry import LoadEntry

        fresh_entry = db.session.get(LoadEntry, entry_id)
        assert BillingService.calculate_price_for_entry(fresh_entry) == Decimal("120.00")
        quota = get_aff_quota(student)
        assert quota.regular_1 == 0 and quota.single_1 == 1


def test_aff2_without_invoice_cancel_prevents_save(app):
    load_id, t1, t2, student = _aff_setup(app)
    data = _aff_data(load_id, t1, t2, student, repeat=True, confirm=False)
    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save", data=data)
    assert resp.status_code == 302
    assert any("Kein AFF-Kurs vorhanden" in m for m in _flashes(client))
    assert _entries(app, load_id) == []



# ---------------------------------------------------------------------------
# Ausbildungskurs-Rechnungsseite
# ---------------------------------------------------------------------------
def test_overview_contains_course_link(app):
    html = _client(app).get("/billing/overview").get_data(as_text=True)
    assert "Zu Ausbildungskursen" in html
    assert "/billing/courses" in html


def test_course_page_lists_all_seven_courses(app):
    html = _client(app).get("/billing/courses").get_data(as_text=True)
    for name in ("Einweisungskurs 1", "Einweisungskurs 2", "Ergänzungskurs 4",
                 "Grundkurs 6", "Freifallkurs", "Refresh-Kurs", "AFF-Kurs"):
        assert name in html
    assert "Anzahlung Einweisungskurs 2" in html
    assert "Dessau ab August 2026" in html


def test_manual_form_prefill_full_course(app):
    pid = _person(app)
    client = _client(app)
    html = client.get(
        f"/billing/manual/new?person_id={pid}&course_code=course_ek2&fresh=1"
    ).get_data(as_text=True)
    assert "Einweisungskurs 2" in html
    assert 'value="course_ek2"' in html
    assert "290,00" in html


def test_manual_form_prefill_deposit(app):
    pid = _person(app)
    client = _client(app)
    html = client.get(
        f"/billing/manual/new?person_id={pid}&course_code=course_ek2_deposit"
        "&deposit_amount=100,00&fresh=1"
    ).get_data(as_text=True)
    assert "Anzahlung Einweisungskurs 2" in html
    assert 'value="course_ek2_deposit"' in html
    assert "100,00" in html


def test_prefilled_full_course_invoice_is_created_as_draft(app):
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem

    pid = _person(app)
    client = _client(app)
    resp = client.post("/billing/manual/new", data={
        "person_id": str(pid),
        "service_date": "2026-02-01",
        "manual_title": "Einweisungskurs 2",
        "prepaid_voucher_amount": "",
        "line_description[]": ["Einweisungskurs 2"],
        "line_quantity[]": ["1,00"],
        "line_unit[]": [""],
        "line_unit_price_gross[]": ["290,00"],
        "line_vat_rate[]": ["0,00"],
        "line_position_code[]": ["course_ek2"],
        "fresh": "1",
    })
    assert resp.status_code == 302
    with app.app_context():
        inv = Invoice.query.filter_by(person_id=pid).order_by(Invoice.id.desc()).first()
        assert inv is not None and inv.stage == "draft"
        assert inv.pricing_period_id == 7
        item = InvoiceItem.query.filter_by(invoice_id=inv.id).one()
        assert item.manual_position_code == "course_ek2"
        assert item.unit_price_gross == Decimal("290.00")
