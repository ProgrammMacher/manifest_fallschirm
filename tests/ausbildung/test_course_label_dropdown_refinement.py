"""Gezielte Tests: Personendropdown Ausbildungskurse und zentrale Kursbezeichnungen."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
import re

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
        from app.models.billing_config import BillingConfig, BillingPricePeriod
        from app.models.course import Course, CoursePrice

        db.session.add(BillingConfig(company_name="Test", street="S", zip_code="1", city="C"))
        period = BillingPricePeriod(id=7, name="Dessau ab August 2026",
                                    valid_from=date(2026, 1, 1), valid_to=None)
        db.session.add(period)
        db.session.flush()
        for code, name, jumps, student_status, sort in _COURSES:
            db.session.add(Course(code=code, name=name, jumps=jumps,
                                  student_status=student_status, is_active=True,
                                  sort_order=sort))
        db.session.flush()
        courses = {c.code: c for c in Course.query.all()}
        for code, price, vat in _COURSE_PRICES:
            db.session.add(CoursePrice(
                period_id=period.id, course_id=courses[code].id,
                price_eur=Decimal(price), vat_rate=Decimal(vat),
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


def _person(app, first, last, **flags):
    from app import db
    from app.models.person import Person

    with app.app_context():
        p = Person(first_name=first, last_name=last, phone="1", weight_kg=80, **flags)
        db.session.add(p)
        db.session.commit()
        return p.id


def _invoice(app, code, seq, *, year=2026, manual_title=None):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.person import Person

    with app.app_context():
        person = Person.query.first()
        inv = Invoice(person_id=person.id, stage="final", seq_number=seq,
                      invoice_year=year, document_type="manual",
                      total_amount=Decimal("290.00"), manual_title=manual_title,
                      service_date=date(2026, 1, 1),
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


def _dropdown_options(html):
    block = re.search(
        r'<select class="form-select" id="coursePersonSelect".*?</select>',
        html,
        re.S,
    )
    assert block, "Personendropdown fehlt"
    return re.findall(r'<option value="([^"]*)">([^<]*)</option>', block.group(0))


def test_dropdown_lists_only_students_and_aff_students(app):
    _person(app, "Zara", "Zulu", is_student=True)
    _person(app, "Anna", "Alpha", is_aff_student=True)
    _person(app, "Mia", "Mitte", is_student=True, is_aff_student=True)
    _person(app, "Otto", "Ohne", is_teacher=True)
    html = _client(app).get("/billing/courses").get_data(as_text=True)
    options = _dropdown_options(html)
    labels = [label for value, label in options if value]
    # Alphabetisch, keine Doppelung der Doppelkennzeichnung.
    assert labels == ["Anna Alpha", "Mia Mitte", "Zara Zulu"]
    assert "Otto Ohne" not in html
    assert labels.count("Mia Mitte") == 1


def test_dropdown_and_autocomplete_share_hidden_person_id(app):
    _person(app, "Anna", "Alpha", is_student=True)
    html = _client(app).get("/billing/courses").get_data(as_text=True)
    assert html.count('name="person_id"') == 1
    select_block = re.search(
        r'<select class="form-select" id="coursePersonSelect".*?</select>', html, re.S
    ).group(0)
    assert "name=" not in select_block
    assert "syncPersonSelection" in html
    assert 'id="coursePersonId"' in html


def test_all_seven_courses_and_deposits_are_labelled(app):
    from app import db
    from app.models.invoice import Invoice
    from app.services.payment_data_service import format_invoice_label

    _person(app, "Label", "Person", is_student=True)
    for idx, (code, name, *_rest) in enumerate(_COURSES, start=1):
        inv_id = _invoice(app, code, 600 + idx)
        with app.app_context():
            inv = db.session.get(Invoice, inv_id)
            assert format_invoice_label(inv) == f"2026-{name} #{600 + idx}"
        dep_id = _invoice(app, f"{code}_deposit", 700 + idx)
        with app.app_context():
            dep = db.session.get(Invoice, dep_id)
            assert format_invoice_label(dep) == f"2026-Anzahlung {name} #{700 + idx}"


def test_eleven_historical_course_invoices_are_labelled(app):
    from app import db
    from app.models.invoice import Invoice
    from app.services.payment_data_service import format_invoice_label

    _person(app, "Historie", "Person", is_student=True)
    codes = ["course_ek2"] * 6 + ["course_ffk"] * 3 + ["course_gk"] + ["course_ek2_deposit"]
    labels = []
    for idx, code in enumerate(codes):
        inv_id = _invoice(app, code, 800 + idx)
        with app.app_context():
            labels.append(format_invoice_label(db.session.get(Invoice, inv_id)))
    assert len(labels) == 11
    assert sum("Einweisungskurs 2" in label for label in labels) == 7  # 6 + Anzahlung
    assert sum("Freifallkurs" in label for label in labels) == 3
    assert sum("Grundkurs 6" in label for label in labels) == 1
    assert "2026-Anzahlung Einweisungskurs 2 #810" in labels


def test_manual_invoice_label_and_payment_purpose_unchanged(app):
    from app import db
    from app.models.invoice import Invoice
    from app.services.payment_data_service import (
        build_invoice_payment_purpose,
        format_invoice_label,
    )

    _person(app, "Manuell", "Person", is_student=True)
    inv_id = _invoice(app, None, 62, manual_title="Grundkurs")
    with app.app_context():
        inv = db.session.get(Invoice, inv_id)
        assert format_invoice_label(inv) == "2026-manuell #62"
        purpose = build_invoice_payment_purpose(inv)
        assert "2026-Grundkurs-Nr. 62" in purpose


def test_overview_detail_and_pdf_use_same_course_label(app):
    from app import db
    from app.models.invoice import Invoice
    from app.services.invoice_filename_service import build_invoice_pdf_filename

    _person(app, "Detail", "Person", is_student=True)
    inv_id = _invoice(app, "course_ek2", 63)
    client = _client(app)
    overview = client.get("/billing/invoices?invoice_year=2026&period=all").get_data(as_text=True)
    assert "2026-Einweisungskurs 2 #63" in overview
    detail = client.get("/billing/invoice/2026-63")
    assert detail.status_code == 200
    assert "2026-Einweisungskurs 2 #63" in detail.get_data(as_text=True)
    with app.app_context():
        filename = build_invoice_pdf_filename(db.session.get(Invoice, inv_id))
    assert "Einweisungskurs 2" in filename
    assert "2026-Einweisungskurs 2 #63" in filename
