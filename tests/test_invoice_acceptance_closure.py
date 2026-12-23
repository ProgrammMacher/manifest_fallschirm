"""Integrative Abnahme Abschnitt 2: normale Rechnungen, Zustände und PDF.

Ausschließlich künstliche Daten in strikt isolierten tmp_path-Datenbanken.
Keine Versandfunktionen und keine externen Ressourcen.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
import uuid

import pytest

from app.services.neutral_install_seed import _COURSES, _COURSE_PRICES


@pytest.fixture()
def acceptance_app(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    (runtime / "secrets").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime / "manifest_test.db"))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")

    from app import create_app, db
    from app.models.billing_config import (
        BillingConfig, BillingOrgaRule, BillingPrice, BillingPricePeriod,
    )
    from app.models.course import Course, CoursePrice
    from app.models.status_definition import StatusDefinition

    app = create_app()
    app.config.update(TESTING=True)
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)
        db.drop_all()
        db.create_all()

        db.session.add(BillingConfig(
            company_name="Abnahmeverein", street="Testweg 1", zip_code="12345",
            city="Teststadt", tax_number="123/456", vat_id="DE123456789",
            payment_methods_text="Barzahlung / Überweisung",
            bank_name="Testbank", iban="DE02100100100006820101", bic="TESTDEFF",
            payment_terms="Zahlbar sofort",
            canopy_rent_member_eur=Decimal("10.00"),
            canopy_rent_member_max_count=3,
            canopy_rent_member_vat_rate=Decimal("7.00"),
            canopy_rent_partner_member_eur=Decimal("12.00"),
            canopy_rent_partner_member_max_count=3,
            canopy_rent_partner_member_vat_rate=Decimal("7.00"),
            canopy_rent_guest_eur=Decimal("20.00"),
            canopy_rent_guest_max_count=3,
            canopy_rent_guest_vat_rate=Decimal("7.00"),
            canopy_rent_tm_eur=Decimal("25.00"),
            canopy_rent_tm_max_count=3,
            canopy_rent_tm_vat_rate=Decimal("19.00"),
        ))
        period = BillingPricePeriod(
            id=1, name="Abnahme A", valid_from=date(2026, 1, 1),
            valid_to=date(2026, 12, 31), orga_fee_eur=Decimal("5.00"),
            orga_fee_mode="period", orga_fee_vat_strategy="max_status",
        )
        other_period = BillingPricePeriod(
            id=2, name="Abnahme B", valid_from=date(2026, 6, 1),
            valid_to=None, orga_fee_eur=Decimal("0.00"),
            orga_fee_mode="period", orga_fee_vat_strategy="max_status",
        )
        db.session.add_all([period, other_period])
        db.session.flush()

        status_specs = {
            "Verein": (Decimal("19.00"), Decimal("100.00")),
            "Gast": (Decimal("7.00"), Decimal("80.00")),
            "Partner-Verein": (Decimal("19.00"), Decimal("90.00")),
            "Schüler": (Decimal("0.00"), Decimal("60.00")),
            "Lehrer": (Decimal("19.00"), Decimal("70.00")),
            "Schueler-Aff-1": (Decimal("0.00"), Decimal("120.00")),
            "Schueler-Aff-2": (Decimal("0.00"), Decimal("180.00")),
            "Aff-Lehrer": (Decimal("0.00"), Decimal("180.00")),
        }
        for order, (code, (vat_rate, price)) in enumerate(status_specs.items(), start=1):
            db.session.add(StatusDefinition(
                code=code, label=code, sort_order=order, vat_rate=vat_rate,
                is_active=True, valid_from=datetime(2020, 1, 1),
            ))
            db.session.add(BillingPrice(
                period_id=1, status_code=code, height_m=3000,
                price_eur=price, ku_credit_payout_basis="gross",
            ))
            # Ein späterer Tarif darf den am Load fixierten Periodenpreis nicht ersetzen.
            db.session.add(BillingPrice(
                period_id=2, status_code=code, height_m=3000,
                price_eur=Decimal("999.00"), ku_credit_payout_basis="gross",
            ))
            db.session.add(BillingOrgaRule(
                period_id=1, status_code=code,
                apply_orga=code in {"Verein", "Gast"},
            ))

        for code, name, jumps, student_status, sort in _COURSES:
            db.session.add(Course(
                code=code, name=name, jumps=jumps, student_status=student_status,
                is_active=True, sort_order=sort,
            ))
        db.session.flush()
        courses = {course.code: course for course in Course.query.all()}
        for code, price, vat in _COURSE_PRICES:
            db.session.add(CoursePrice(
                period_id=1, course_id=courses[code].id,
                price_eur=Decimal(price), vat_rate=Decimal(vat),
            ))
        db.session.commit()
        app.config["ACCEPTANCE_PERIOD_ID"] = period.id
        app.config["ACCEPTANCE_OTHER_PERIOD_ID"] = other_period.id

    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


def _acceptance_client(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
        session["active_pricing_model_id"] = app.config["ACCEPTANCE_PERIOD_ID"]
    return client


def _acceptance_person(app, first_name, last_name, **flags):
    from app import db
    from app.models.person import Person

    with app.app_context():
        person = Person(
            first_name=first_name, last_name=last_name,
            phone=str(uuid.uuid4().int)[:12], weight_kg=80, **flags,
        )
        db.session.add(person)
        db.session.commit()
        return person.id


def _acceptance_load(app, person_id, specs):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.status_definition import StatusDefinition

    with app.app_context():
        status_ids = {
            row.code: row.id for row in StatusDefinition.query.all()
        }
        token = uuid.uuid4().hex[:10]
        field = Flugplatz(name=f"Abnahmeplatz {token}", color="#123456", active=True)
        aircraft = Aircraft(
            type="Abnahmeflugzeug", registration=f"D-{token}",
            seats=max(1, len(specs)), default_height=3000, active=True,
        )
        db.session.add_all([field, aircraft])
        db.session.flush()
        load = Load(
            load_number=1, status="completed", height_m=3000,
            airfield=field, aircraft=aircraft,
            pricing_model_id=app.config["ACCEPTANCE_PERIOD_ID"],
            actual_time=datetime(2026, 1, 15, 10, 0),
        )
        db.session.add(load)
        db.session.flush()
        entry_ids = []
        for seat, spec in enumerate(specs, start=1):
            status = spec["status"]
            entry = LoadEntry(
                load_id=load.id,
                person_id=spec.get("person_id", person_id),
                seat=seat, status_code=status,
                status_definition_id=status_ids[status], height_m=3000,
                gear_rental=spec.get("gear", False),
                is_aff_repeat=spec.get("repeat", False),
                is_aff_single=spec.get("single", False),
                created_at=datetime(2026, 1, 15, 10, 0),
            )
            db.session.add(entry)
            db.session.flush()
            entry_ids.append(entry.id)
        db.session.commit()
        return load.id, entry_ids


def _acceptance_create_draft(app, person_id):
    from app import db
    from app.services.billing_service import BillingService

    with app.app_context():
        invoice = BillingService.create_invoice_for_person(person_id)
        assert invoice is not None
        db.session.commit()
        return invoice.id


def _acceptance_finalize(client, invoice_id):
    response = client.post(
        f"/billing/invoice/{invoice_id}/save",
        data={"payment_method": "cash"}, follow_redirects=False,
    )
    assert response.status_code == 302


def _acceptance_create_final(app, client, person_id):
    invoice_id = _acceptance_create_draft(app, person_id)
    _acceptance_finalize(client, invoice_id)
    return invoice_id


def _acceptance_assert_amount(item, gross, vat_rate):
    from app.services.billing_service import BillingService

    gross = Decimal(str(gross))
    vat_rate = Decimal(str(vat_rate))
    net, vat = BillingService.split_gross_into_net_and_vat(
        gross=gross, vat_rate=vat_rate,
    )
    assert Decimal(str(item.amount)) == gross
    assert Decimal(str(item.vat_rate)) == vat_rate
    assert Decimal(str(item.net_amount)) == net
    assert Decimal(str(item.vat_amount)) == vat


def _acceptance_assert_standard_items(
    invoice, *, jump_price, jump_vat, rent=0, orga=0, orga_vat=0,
):
    jump_price = Decimal(str(jump_price))
    rent = Decimal(str(rent))
    orga = Decimal(str(orga))
    items = list(invoice.items)
    jumps = [item for item in items if (item.description or "").startswith("Sprung")]
    rents = [item for item in items if (item.description or "").startswith("Fallschirmmiete")]
    orgas = [item for item in items if (item.description or "").startswith("Organisationspauschale")]
    assert len(jumps) == 1
    assert len(rents) == (1 if rent else 0)
    assert len(orgas) == (1 if orga else 0)
    assert len(items) == 1 + len(rents) + len(orgas)
    _acceptance_assert_amount(jumps[0], jump_price, jump_vat)
    if rent:
        _acceptance_assert_amount(rents[0], rent, jump_vat)
    if orga:
        _acceptance_assert_amount(orgas[0], orga, orga_vat)
    assert sum((Decimal(str(item.amount)) for item in items), Decimal("0.00")) == Decimal(str(invoice.total_amount))


@pytest.mark.parametrize(
    ("status", "jump_vat", "jump_price", "rent", "orga", "orga_vat", "expected_total"),
    [
        ("Verein", Decimal("19.00"), Decimal("100.00"), Decimal("10.00"), Decimal("5.00"), Decimal("19.00"), Decimal("115.00")),
        ("Gast", Decimal("7.00"), Decimal("80.00"), Decimal("20.00"), Decimal("5.00"), Decimal("7.00"), Decimal("105.00")),
        ("Partner-Verein", Decimal("19.00"), Decimal("90.00"), Decimal("12.00"), Decimal("0.00"), Decimal("0.00"), Decimal("102.00")),
        ("Schüler", Decimal("0.00"), Decimal("60.00"), Decimal("0.00"), Decimal("0.00"), Decimal("0.00"), Decimal("60.00")),
        ("Lehrer", Decimal("19.00"), Decimal("70.00"), Decimal("10.00"), Decimal("0.00"), Decimal("0.00"), Decimal("80.00")),
    ],
)
def test_acceptance_normal_invoice_chain(
    acceptance_app, status, jump_vat, jump_price, rent, orga, orga_vat, expected_total,
):
    from app import db, now_local
    from app.models.billing_config import BillingPrice
    from app.models.invoice import Invoice
    from app.models.load_entry import LoadEntry
    from app.services.billing_service import BillingService

    flags = {}
    if status == "Verein":
        flags["is_member"] = True
    elif status == "Partner-Verein":
        flags["is_partner_verein"] = True
    elif status == "Schüler":
        flags["is_student"] = True
    elif status == "Lehrer":
        flags["is_teacher"] = True
        flags["is_member"] = True
    person_id = _acceptance_person(acceptance_app, "Normal", status, **flags)
    load_id, entry_ids = _acceptance_load(
        acceptance_app, person_id, [{"status": status, "gear": True}],
    )
    entry_id = entry_ids[0]
    with acceptance_app.app_context():
        entry = db.session.get(LoadEntry, entry_id)
        assert entry.load.id == load_id
        assert entry.load.pricing_model_id == acceptance_app.config["ACCEPTANCE_PERIOD_ID"]
        matrix = BillingPrice.query.filter_by(
            period_id=acceptance_app.config["ACCEPTANCE_PERIOD_ID"],
            status_code=status, height_m=3000,
        ).one()
        other = BillingPrice.query.filter_by(
            period_id=acceptance_app.config["ACCEPTANCE_OTHER_PERIOD_ID"],
            status_code=status, height_m=3000,
        ).one()
        assert Decimal(str(matrix.price_eur)) == jump_price
        assert Decimal(str(other.price_eur)) == Decimal("999.00")
        assert BillingService.calculate_price_for_entry(entry) == jump_price

    invoice_id = _acceptance_create_draft(acceptance_app, person_id)
    with acceptance_app.app_context():
        draft = db.session.get(Invoice, invoice_id)
        entry = db.session.get(LoadEntry, entry_id)
        assert draft.stage == "draft"
        assert draft.seq_number is None
        assert Decimal(str(draft.total_amount)) == expected_total
        assert entry.billed is False and entry.billed_at is None
        _acceptance_assert_standard_items(
            draft, jump_price=jump_price, jump_vat=jump_vat,
            rent=rent, orga=orga, orga_vat=orga_vat,
        )

    client = _acceptance_client(acceptance_app)
    _acceptance_finalize(client, invoice_id)
    with acceptance_app.app_context():
        final = db.session.get(Invoice, invoice_id)
        first_seq = final.seq_number
        first_item_ids = {item.id for item in final.items}
        entry = db.session.get(LoadEntry, entry_id)
        first_billed_at = entry.billed_at
        assert final.stage == "final"
        assert first_seq is not None
        assert final.invoice_year == now_local().year
        assert Decimal(str(final.total_amount)) == expected_total
        assert entry.billed is True and first_billed_at is not None

    _acceptance_finalize(client, invoice_id)
    with acceptance_app.app_context():
        final = db.session.get(Invoice, invoice_id)
        entry = db.session.get(LoadEntry, entry_id)
        assert final.seq_number == first_seq
        assert {item.id for item in final.items} == first_item_ids
        assert entry.billed_at == first_billed_at
        assert BillingService.create_invoice_for_person(person_id) is None
        assert Invoice.query.filter_by(person_id=person_id).count() == 1


def test_acceptance_mixed_statuses_share_member_rent_and_single_orga(acceptance_app):
    from app import db
    from app.models.invoice import Invoice
    from app.services.billing_service import BillingService

    person_id = _acceptance_person(
        acceptance_app, "Gemischt", "Person",
        is_student=True, is_teacher=True, is_member=True,
    )
    statuses = ("Verein", "Gast", "Partner-Verein", "Schüler", "Lehrer")
    _load_id, entry_ids = _acceptance_load(
        acceptance_app, person_id, [{"status": status, "gear": True} for status in statuses],
    )
    assert len(entry_ids) == 5
    invoice_id = _acceptance_create_draft(acceptance_app, person_id)
    with acceptance_app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        jumps = [item for item in invoice.items if (item.description or "").startswith("Sprung")]
        rents = [item for item in invoice.items if (item.description or "").startswith("Fallschirmmiete")]
        orgas = [item for item in invoice.items if (item.description or "").startswith("Organisationspauschale")]
        assert len(jumps) == 5
        assert sum((Decimal(str(item.amount)) for item in jumps), Decimal("0.00")) == Decimal("400.00")
        assert len(rents) == 2
        assert sum((Decimal(str(item.amount)) for item in rents), Decimal("0.00")) == Decimal("30.00")
        rents_by_vat = {Decimal(str(item.vat_rate)): item for item in rents}
        assert set(rents_by_vat) == {Decimal("7.00"), Decimal("19.00")}
        _acceptance_assert_amount(rents_by_vat[Decimal("7.00")], Decimal("10.00"), Decimal("7.00"))
        _acceptance_assert_amount(rents_by_vat[Decimal("19.00")], Decimal("20.00"), Decimal("19.00"))
        assert "1 × 10,00" in rents_by_vat[Decimal("7.00")].description
        assert "2 × 10,00" in rents_by_vat[Decimal("19.00")].description
        assert all("Fallschirmmiete Verein" in item.description for item in rents)
        assert len(orgas) == 1
        _acceptance_assert_amount(orgas[0], Decimal("5.00"), Decimal("19.00"))
        assert len(invoice.items) == 8
        assert Decimal(str(invoice.total_amount)) == Decimal("435.00")

    client = _acceptance_client(acceptance_app)
    _acceptance_finalize(client, invoice_id)
    with acceptance_app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        assert invoice.stage == "final"
        assert len(invoice.items) == 8
        assert Decimal(str(invoice.total_amount)) == Decimal("435.00")
        assert BillingService.create_invoice_for_person(person_id) is None


def test_acceptance_draft_edit_discard_and_billed_flags(acceptance_app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load_entry import LoadEntry
    from app.services.billing_service import BillingService

    person_id = _acceptance_person(acceptance_app, "Draft", "Person")
    _load_id, entry_ids = _acceptance_load(
        acceptance_app, person_id, [{"status": "Verein", "gear": False}],
    )
    entry_id = entry_ids[0]
    invoice_id = _acceptance_create_draft(acceptance_app, person_id)
    client = _acceptance_client(acceptance_app)
    with acceptance_app.app_context():
        draft = db.session.get(Invoice, invoice_id)
        entry = db.session.get(LoadEntry, entry_id)
        assert draft.stage == "draft"
        assert Decimal(str(draft.total_amount)) == Decimal("105.00")
        assert len(draft.items) == 2
        assert entry.billed is False and entry.billed_at is None

    response = client.post(
        f"/billing/invoice/{invoice_id}/manual_item/add",
        data={
            "manual_item_description": "Theoriekurs",
            "manual_item_quantity": "1",
            "manual_item_unit": "Stück",
            "manual_item_unit_price_gross": "10,00",
            "manual_item_vat_rate": "19,00",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302
    with acceptance_app.app_context():
        draft = db.session.get(Invoice, invoice_id)
        entry = db.session.get(LoadEntry, entry_id)
        assert Decimal(str(draft.total_amount)) == Decimal("115.00")
        assert len(draft.items) == 3
        assert entry.billed is False and entry.billed_at is None

    response = client.post(
        f"/billing/invoice/{invoice_id}/discard", data={}, follow_redirects=False,
    )
    assert response.status_code == 302
    with acceptance_app.app_context():
        assert db.session.get(Invoice, invoice_id) is None
        assert InvoiceItem.query.filter_by(invoice_id=invoice_id).count() == 0
        entry = db.session.get(LoadEntry, entry_id)
        assert entry.billed is False and entry.billed_at is None
        assert entry_id in {row.id for row in BillingService.get_open_entries_for_person(person_id)}

    # Nach dem Verwerfen bleibt der Sprung abrechenbar; erst Save setzt die Flags.
    new_invoice_id = _acceptance_create_draft(acceptance_app, person_id)
    _acceptance_finalize(client, new_invoice_id)
    with acceptance_app.app_context():
        final = db.session.get(Invoice, new_invoice_id)
        entry = db.session.get(LoadEntry, entry_id)
        assert final.stage == "final"
        assert final.seq_number is not None
        assert entry.billed is True and entry.billed_at is not None


def test_acceptance_soft_delete_rebilling_has_single_active_invoice(acceptance_app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load_entry import LoadEntry
    from app.services.billing_service import BillingService

    person_id = _acceptance_person(acceptance_app, "Soft", "Storno")
    _load_id, entry_ids = _acceptance_load(
        acceptance_app, person_id, [{"status": "Gast", "gear": True}],
    )
    entry_id = entry_ids[0]
    client = _acceptance_client(acceptance_app)
    old_invoice_id = _acceptance_create_final(acceptance_app, client, person_id)
    with acceptance_app.app_context():
        old_invoice = db.session.get(Invoice, old_invoice_id)
        old_seq = old_invoice.seq_number
        old_item_ids = {item.id for item in old_invoice.items}
        entry = db.session.get(LoadEntry, entry_id)
        old_billed_at = entry.billed_at
        assert old_seq is not None and old_billed_at is not None

    response = client.post(
        f"/billing/invoice/{old_invoice_id}/soft_delete", data={}, follow_redirects=False,
    )
    assert response.status_code == 302
    with acceptance_app.app_context():
        old_invoice = db.session.get(Invoice, old_invoice_id)
        entry = db.session.get(LoadEntry, entry_id)
        assert old_invoice.is_deleted is True
        assert old_invoice.deleted_at is not None
        assert old_invoice.seq_number == old_seq
        assert {item.id for item in old_invoice.items} == old_item_ids
        assert entry.billed is False
        assert entry.billed_at == old_billed_at  # Bestehende Regel erhält den Zeitstempel.
        assert entry.paid is False
        assert entry_id in {row.id for row in BillingService.get_open_entries_for_person(person_id)}

    new_invoice_id = _acceptance_create_draft(acceptance_app, person_id)
    assert new_invoice_id != old_invoice_id
    _acceptance_finalize(client, new_invoice_id)
    with acceptance_app.app_context():
        new_invoice = db.session.get(Invoice, new_invoice_id)
        assert new_invoice.stage == "final"
        assert new_invoice.seq_number is not None
        assert new_invoice.seq_number != old_seq
        active_count = (
            Invoice.query.join(InvoiceItem)
            .filter(
                InvoiceItem.load_entry_id == entry_id,
                Invoice.stage == "final",
                Invoice.is_deleted.is_(False),
            )
            .distinct()
            .count()
        )
        assert active_count == 1
        assert Invoice.query.filter_by(person_id=person_id).count() == 2
        assert BillingService.create_invoice_for_person(person_id) is None


def test_acceptance_hard_delete_dev_rebilling_has_single_active_invoice(acceptance_app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load_entry import LoadEntry
    from app.services.billing_service import BillingService

    person_id = _acceptance_person(acceptance_app, "Hard", "Storno")
    _load_id, entry_ids = _acceptance_load(
        acceptance_app, person_id, [{"status": "Partner-Verein", "gear": True}],
    )
    entry_id = entry_ids[0]
    client = _acceptance_client(acceptance_app)
    old_invoice_id = _acceptance_create_final(acceptance_app, client, person_id)
    with acceptance_app.app_context():
        old_invoice = db.session.get(Invoice, old_invoice_id)
        old_seq = old_invoice.seq_number
        entry = db.session.get(LoadEntry, entry_id)
        old_billed_at = entry.billed_at

    # MANIFEST_ENV=dev: vorhandene DEV-Regel ausdrücklich prüfen, nicht ausweichen.
    response = client.post(
        f"/billing/invoice/{old_invoice_id}/hard_delete", data={}, follow_redirects=False,
    )
    assert response.status_code == 302
    with acceptance_app.app_context():
        assert db.session.get(Invoice, old_invoice_id) is None
        assert InvoiceItem.query.filter_by(invoice_id=old_invoice_id).count() == 0
        entry = db.session.get(LoadEntry, entry_id)
        assert entry.billed is False
        assert entry.billed_at == old_billed_at
        assert entry_id in {row.id for row in BillingService.get_open_entries_for_person(person_id)}

    new_invoice_id = _acceptance_create_draft(acceptance_app, person_id)
    _acceptance_finalize(client, new_invoice_id)
    with acceptance_app.app_context():
        new_invoice = db.session.get(Invoice, new_invoice_id)
        new_seq = new_invoice.seq_number
        assert new_invoice.stage == "final"
        assert new_seq is not None
        active_count = (
            Invoice.query.join(InvoiceItem)
            .filter(
                InvoiceItem.load_entry_id == entry_id,
                Invoice.stage == "final",
                Invoice.is_deleted.is_(False),
            )
            .distinct()
            .count()
        )
        assert active_count == 1
        assert Invoice.query.filter_by(person_id=person_id).count() == 1
        assert BillingService.create_invoice_for_person(person_id) is None
        print(f"ACCEPTANCE_HARD_DELETE_SEQ old={old_seq} new={new_seq}")


def _pdf_read_objects(pdf_bytes):
    """Liest normale Objekte, Streams und ObjStm aus WeasyPrint-PDFs (stdlib)."""
    import re
    import zlib

    objects = {}
    streams = {}
    for match in re.finditer(rb"(\d+)\s+0\s+obj\s*(.*?)endobj", pdf_bytes, re.S):
        number = int(match.group(1))
        body = match.group(2)
        if b"stream" not in body:
            objects[number] = body.strip()
            continue
        header, rest = body.split(b"stream", 1)
        rest = rest.lstrip(b"\r\n")
        length = re.search(rb"/Length\s+(\d+)", header)
        if length:
            raw = rest[: int(length.group(1))]
        else:
            raw = rest.split(b"endstream", 1)[0].rstrip(b"\r\n")
        try:
            data = zlib.decompress(raw)
        except zlib.error:
            data = raw
        objects[number] = header.strip()
        streams[number] = data

    for number, data in list(streams.items()):
        header = objects[number]
        if b"/ObjStm" not in header:
            continue
        count = int(re.search(rb"/N\s+(\d+)", header).group(1))
        first = int(re.search(rb"/First\s+(\d+)", header).group(1))
        values = [int(value) for value in data[:first].split()]
        pairs = values[: count * 2]
        for index in range(count):
            object_id = pairs[index * 2]
            start = first + pairs[index * 2 + 1]
            end = (
                first + pairs[index * 2 + 3]
                if index + 1 < count else len(data)
            )
            objects[object_id] = data[start:end].strip()
    return objects, streams


def _pdf_utf16(hex_text):
    raw = bytes.fromhex(hex_text)
    if len(raw) % 2:
        raw += b"\x00"
    return raw.decode("utf-16-be", errors="replace")


def _pdf_parse_cmap(data):
    import re

    text = data.decode("latin-1")
    mapping = {}
    for block in re.findall(r"beginbfchar(.*?)endbfchar", text, re.S):
        for source, target in re.findall(
            r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block
        ):
            mapping[int(source, 16)] = _pdf_utf16(target)
    for block in re.findall(r"beginbfrange(.*?)endbfrange", text, re.S):
        for first, last, target in re.findall(
            r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>",
            block,
        ):
            start = int(first, 16)
            stop = int(last, 16)
            base = int(target, 16)
            for code in range(start, stop + 1):
                mapping[code] = _pdf_utf16(f"{base + code - start:04X}")
    return mapping


def _pdf_literal(token):
    value = token[1:-1]
    value = value.replace(b"\\(", b"(").replace(b"\\)", b")")
    value = value.replace(b"\\\\", b"\\")
    if value.startswith(b"\xfe\xff"):
        return value[2:].decode("utf-16-be", errors="replace")
    return value.decode("latin-1", errors="replace")


def _extract_pdf_text(pdf_bytes):
    """Extrahiert Text direkt aus PDF-Contentstreams und ToUnicode-CMaps."""
    import re

    objects, streams = _pdf_read_objects(pdf_bytes)
    cmaps = {}
    for object_id, body in objects.items():
        if not re.search(rb"/Type\s*/Font\b", body):
            continue
        base = re.search(rb"/BaseFont\s*/([A-Za-z0-9]+)\+", body)
        reference = re.search(rb"/ToUnicode\s+(\d+)\s+0\s+R", body)
        if not base or not reference:
            continue
        cmap_id = int(reference.group(1))
        if cmap_id in streams:
            cmaps[base.group(1).decode("ascii")] = _pdf_parse_cmap(streams[cmap_id])

    lines = []
    for object_id in sorted(streams):
        data = streams[object_id]
        if b"BT" not in data:
            continue
        current_font = None
        for raw_line in data.splitlines():
            line = raw_line.strip()
            font = re.search(rb"/([A-Za-z0-9]+)\s+[-0-9.]+\s+Tf", line)
            if font:
                current_font = font.group(1).decode("ascii")
            if not re.search(rb"\bT[Jj]\b", line):
                continue
            cmap = cmaps.get(current_font, {})
            fragments = []
            for hex_text in re.findall(rb"<([0-9A-Fa-f]+)>", line):
                raw = bytes.fromhex(hex_text.decode("ascii"))
                for index in range(0, len(raw), 2):
                    code = int.from_bytes(raw[index:index + 2], "big")
                    fragments.append(cmap.get(code, "\ufffd"))
            for literal in re.findall(rb"\((?:\\.|[^\\()])*\)", line):
                fragments.append(_pdf_literal(literal))
            text = "".join(fragments)
            if text:
                lines.append(text)
    return "\n".join(lines)


def _pdf_compact(value):
    import re

    return re.sub(r"\s+", "", str(value))


@pytest.fixture()
def acceptance_pdf_guard(monkeypatch):
    from urllib.parse import urlsplit
    from weasyprint import URLFetcher

    original_fetch = URLFetcher.fetch

    def guarded_fetch(self, url, *args, **kwargs):
        if urlsplit(url).scheme.lower() in {"http", "https", "ftp"}:
            raise AssertionError(f"Externer PDF-Ressourcenaufruf blockiert: {url}")
        return original_fetch(self, url, *args, **kwargs)

    monkeypatch.setattr(URLFetcher, "fetch", guarded_fetch)


def test_acceptance_pdf_extractor_smoke(acceptance_app, tmp_path, acceptance_pdf_guard):
    from weasyprint import HTML

    with acceptance_app.app_context():
        pdf = HTML(
            string="<html><head><meta charset='utf-8'></head><body>"
                   "<h1>Rechnung ÄÖÜ 2026-1</h1>"
                   "<p>Einweisungskurs 2 – 290,00 EUR</p></body></html>",
            base_url=str(tmp_path),
        ).write_pdf()
    pdf_path = tmp_path / "extractor_smoke.pdf"
    pdf_path.write_bytes(pdf)
    text = _extract_pdf_text(pdf)
    (tmp_path / "extractor_smoke.txt").write_text(text, encoding="utf-8")
    assert _pdf_compact("Rechnung ÄÖÜ 2026-1") in _pdf_compact(text)
    assert _pdf_compact("Einweisungskurs 2 – 290,00 EUR") in _pdf_compact(text)


def test_acceptance_pdf_visual_runtime(acceptance_app, tmp_path, acceptance_pdf_guard):
    from weasyprint import HTML

    with acceptance_app.app_context():
        pdf = HTML(
            string="<html><head><meta charset='utf-8'></head><body>Visuelle Abnahme</body></html>",
            base_url=str(tmp_path),
        ).write_pdf()
    (tmp_path / "visual_runtime.pdf").write_bytes(pdf)
    try:
        import pymupdf as fitz
    except ImportError:
        try:
            import fitz
        except ImportError:
            pytest.skip(
                "Keine In-Process-PDF-Rasterbibliothek installiert; "
                "visuelle Prüfung ohne externen Prozess nicht möglich."
            )
    document = fitz.open(stream=pdf, filetype="pdf")
    pixmap = document[0].get_pixmap()
    output = tmp_path / "visual_runtime.png"
    pixmap.save(output)
    assert output.read_bytes().startswith(b"\x89PNG")


def _acceptance_manual_course_draft(app, person_id, course_code, *, deposit=False, prepaid=Decimal("0.00")):
    from app import db
    from app.models.course import Course, CoursePrice
    from app.services.billing_service import BillingService

    with app.app_context():
        course = Course.query.filter_by(code=course_code).one()
        course_price = CoursePrice.query.filter_by(
            period_id=app.config["ACCEPTANCE_PERIOD_ID"], course_id=course.id,
        ).one()
        description = f"Anzahlung {course.name}" if deposit else course.name
        gross = Decimal("37.25") if deposit else Decimal(str(course_price.price_eur))
        position_code = f"{course_code}_deposit" if deposit else course_code
        invoice = BillingService.create_manual_invoice(
            person_id=person_id,
            service_date=date(2026, 1, 15),
            manual_title=description,
            manual_lines=[{
                "description": description,
                "quantity": Decimal("1"),
                "manual_unit": "Stück",
                "unit_price_gross": gross,
                "vat_rate": Decimal(str(course_price.vat_rate)),
                "manual_position_code": position_code,
            }],
            prepaid_voucher_amount=prepaid,
        )
        assert invoice is not None
        invoice.pricing_period_id = app.config["ACCEPTANCE_PERIOD_ID"]
        db.session.commit()
        return invoice.id


def _acceptance_finalize_prepaid(client, invoice_id, amount):
    response = client.post(
        f"/billing/invoice/{invoice_id}/save",
        data={
            "payment_method": "cash",
            "prepaid_voucher_amount": f"{Decimal(str(amount)):.2f}".replace(".", ","),
        },
        follow_redirects=False,
    )
    assert response.status_code == 302


def _acceptance_pdf_scenario(app, client, variant):
    from app import db
    from app.models.invoice import Invoice

    person_id = _acceptance_person(app, "Pdf", variant)
    if variant in {"aff_course", "ek2_course", "course_deposit"}:
        if variant == "ek2_course":
            deposit_id = _acceptance_manual_course_draft(
                app, person_id, "course_ek2", deposit=True,
            )
            _acceptance_finalize(client, deposit_id)
            with app.app_context():
                deposit = db.session.get(Invoice, deposit_id)
                deposit.mark_paid()
                db.session.commit()
            invoice_id = _acceptance_manual_course_draft(
                app, person_id, "course_ek2", prepaid=Decimal("37.25"),
            )
            _acceptance_finalize_prepaid(client, invoice_id, Decimal("37.25"))
            return invoice_id
        course_code = "course_aff" if variant == "aff_course" else "course_ek2"
        invoice_id = _acceptance_manual_course_draft(
            app, person_id, course_code, deposit=variant == "course_deposit",
        )
        _acceptance_finalize(client, invoice_id)
        return invoice_id

    status_by_variant = {
        "verein": ("Verein", False),
        "gast": ("Gast", True),
        "partner": ("Partner-Verein", True),
        "schueler": ("Schüler", True),
        "rent_orga": ("Verein", True),
        "storniert": ("Gast", True),
    }
    status, gear = status_by_variant[variant]
    _load_id, _entry_ids = _acceptance_load(
        app, person_id, [{"status": status, "gear": gear}],
    )
    invoice_id = _acceptance_create_final(app, client, person_id)
    if variant == "storniert":
        response = client.post(
            f"/billing/invoice/{invoice_id}/soft_delete",
            data={}, follow_redirects=False,
        )
        assert response.status_code == 302
    return invoice_id


def _acceptance_format_eur(value):
    value = Decimal(str(value))
    return f"{value:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _acceptance_render_and_extract(app, invoice_id, tmp_path, variant):
    import json

    from app import db
    from app.models.billing_config import BillingConfig
    from app.models.invoice import Invoice
    from app.services.billing_service import BillingService
    from app.services.payment_data_service import (
        build_invoice_payment_purpose, format_invoice_label,
    )

    with app.test_request_context(f"/billing/invoice/{invoice_id}"):
        invoice = db.session.get(Invoice, invoice_id)
        purpose = build_invoice_payment_purpose(invoice)
        pdf = BillingService.render_invoice_pdf(
            invoice,
            billing_config=BillingConfig.query.one(),
            invoice_purpose=purpose,
        )
        items = list(invoice.items)
        total_net = sum((Decimal(str(item.net_amount or 0)) for item in items), Decimal("0.00"))
        total_vat = sum((Decimal(str(item.vat_amount or 0)) for item in items), Decimal("0.00"))
        amounts = {_acceptance_format_eur(value) for value in (
            invoice.total_amount, total_net, total_vat,
        )}
        for item in items:
            amounts.update({
                _acceptance_format_eur(item.amount),
                _acceptance_format_eur(item.net_amount),
                _acceptance_format_eur(item.vat_amount),
            })
            if item.item_source == "manual":
                amounts.add(_acceptance_format_eur(item.unit_price_gross))
        expected = {
            "label": format_invoice_label(invoice),
            "purpose": purpose,
            "date": invoice.created_at.strftime("%d.%m.%Y"),
            "person": invoice.person.full_name,
            "descriptions": [
                item.description for item in items
                if item.description and not item.description.startswith("Sprung")
            ],
            "statuses": [
                item.load_entry.status_code for item in items
                if item.description and item.description.startswith("Sprung")
                and item.load_entry is not None
            ],
            "amounts": sorted(amounts),
            "vat_rates": sorted({
                "0%" if Decimal(str(item.vat_rate or 0)) == 0
                else f"{Decimal(str(item.vat_rate or 0)):.2f}%"
                for item in items
            }),
            "manual_units": [
                {
                    "quantity": _acceptance_format_eur(item.quantity or 1),
                    "unit": item.manual_unit,
                }
                for item in items
                if item.item_source == "manual" and item.manual_unit
            ],
            "prepaid": (
                _acceptance_format_eur(invoice.prepaid_voucher_amount)
                if Decimal(str(invoice.prepaid_voucher_amount or 0)) > 0 else None
            ),
            "storno": bool(invoice.is_deleted),
            "labels": [
                "Rechnungsnummer:", "Rechnungsdatum:", "Verwendungszweck",
                "Netto:", "MwSt:", "Brutto", "Gesamtsumme",
            ],
        }

    artifact_dir = tmp_path / "pdf_artifacts"
    artifact_dir.mkdir(parents=True, exist_ok=True)
    pdf_path = artifact_dir / f"{variant}.pdf"
    pdf_path.write_bytes(pdf)
    text = _extract_pdf_text(pdf)
    (artifact_dir / f"{variant}.txt").write_text(text, encoding="utf-8")
    (artifact_dir / f"{variant}.expectations.json").write_text(
        json.dumps(expected, ensure_ascii=False, indent=2), encoding="utf-8",
    )
    return expected, text, pdf_path


@pytest.mark.parametrize(
    "variant",
    [
        "aff_course", "ek2_course", "course_deposit", "verein", "gast",
        "partner", "schueler", "rent_orga", "storniert",
    ],
)
def test_acceptance_representative_pdf_text(
    acceptance_app, tmp_path, acceptance_pdf_guard, variant,
):
    client = _acceptance_client(acceptance_app)
    invoice_id = _acceptance_pdf_scenario(acceptance_app, client, variant)
    expected, text, pdf_path = _acceptance_render_and_extract(
        acceptance_app, invoice_id, tmp_path, variant,
    )
    compact = _pdf_compact(text)

    def assert_pdf_value(value, category):
        assert _pdf_compact(value) in compact, f"{variant}: {category} fehlt im PDF-Text: {value}"

    assert pdf_path.read_bytes().startswith(b"%PDF-")
    assert len(text) > 100
    for key in ("label", "purpose", "date", "person"):
        assert_pdf_value(expected[key], key)
    for value in expected["descriptions"] + expected["statuses"]:
        assert_pdf_value(value, "Position")
    for value in expected["amounts"]:
        assert_pdf_value(value, "Betrag")
    for value in expected["vat_rates"]:
        assert_pdf_value(value, "MwSt-Satz")
    for value in expected["labels"]:
        assert_pdf_value(value, "Beschriftung")
    for entry in expected["manual_units"]:
        assert_pdf_value(entry["quantity"], "Menge")
        assert_pdf_value(entry["unit"], "Einheit")
    if expected["prepaid"]:
        assert_pdf_value("Vorkasse / Gutschein", "Anzahlungsanrechnung")
        assert_pdf_value(expected["prepaid"], "Anzahlungsbetrag")
    if expected["storno"]:
        assert_pdf_value("STORNIERT", "Stornodarstellung")
