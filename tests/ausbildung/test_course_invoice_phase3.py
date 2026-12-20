"""Phase 3 â€“ Kursrechnungen und Anzahlungsrechnungen (isolierte Test-DB).

PrÃ¼ft die Erweiterung des bestehenden manuellen Rechnungsformulars um
Ausbildungskurse (vollstÃ¤ndig + Anzahlung) sowie Preisperioden-/Anzahlungslogik.
Es wird ausschlieÃŸlich gegen eine temporÃ¤re Testdatenbank gearbeitet; die reale
Vereinsdatenbank bleibt unberÃ¼hrt.
"""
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
    from app.models.billing_config import BillingConfig, BillingPrice, BillingPricePeriod
    from app.models.status_definition import StatusDefinition
    from app.models.course import Course, CoursePrice
    from app.models.person import Person

    app = create_app()
    app.config.update(TESTING=True)

    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)
        db.drop_all()
        db.create_all()

        db.session.add(BillingConfig(
            company_name="Testverein", street="Weg 1", zip_code="12345", city="Stadt",
        ))
        period = BillingPricePeriod(name="P1", valid_from=date(2020, 1, 1), valid_to=None)
        db.session.add(period)
        db.session.flush()
        db.session.add(StatusDefinition(
            code="Gast", label="Gast", sort_order=10, vat_rate=Decimal("19.00"),
            is_active=True, valid_from=datetime(2020, 1, 1),
        ))
        db.session.add(BillingPrice(
            period_id=period.id, status_code="Gast", height_m=3000,
            price_eur=Decimal("35.00"), ku_credit_payout_basis="gross",
        ))
        for code, name, jumps, student_status, sort in _COURSES:
            db.session.add(Course(
                code=code, name=name, jumps=jumps, student_status=student_status,
                is_active=True, sort_order=sort,
            ))
        db.session.flush()

        courses = {c.code: c for c in Course.query.all()}
        for code, price, vat in _COURSE_PRICES:
            db.session.add(CoursePrice(
                period_id=period.id, course_id=courses[code].id,
                price_eur=Decimal(price), vat_rate=Decimal(vat),
            ))

        person = Person(first_name="Erika", last_name="Kurs", phone="0123", weight_kg=70)
        db.session.add(person)
        db.session.commit()

        app.config["TEST_PERSON_ID"] = person.id
        app.config["TEST_PERIOD_ID"] = period.id

    yield app

    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


def _client(app, *, active_period_id=None):
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["is_admin"] = True
        sess["active_pricing_model_id"] = active_period_id or app.config["TEST_PERIOD_ID"]
    return client


def _line(*, desc="", qty="1,00", unit="", price="0,00", vat="19,00", code=""):
    return {"description": desc, "quantity": qty, "unit": unit,
            "price": price, "vat": vat, "code": code}


def _post_manual(client, app, lines, *, person_id=None, prepaid="",
                 service_date="2026-05-01", title="Manuelle Positionen",
                 draft_invoice_id=None, pricing_period_id=None):
    data = {
        "person_id": str(person_id or app.config["TEST_PERSON_ID"]),
        "service_date": service_date,
        "manual_title": title,
        "prepaid_voucher_amount": prepaid,
        "line_description[]": [line["description"] for line in lines],
        "line_quantity[]": [line["quantity"] for line in lines],
        "line_unit[]": [line["unit"] for line in lines],
        "line_unit_price_gross[]": [line["price"] for line in lines],
        "line_vat_rate[]": [line["vat"] for line in lines],
        "line_position_code[]": [line["code"] for line in lines],
    }
    if draft_invoice_id is not None:
        data["draft_invoice_id"] = str(draft_invoice_id)
    if pricing_period_id is not None:
        data["pricing_period_id"] = str(pricing_period_id)
    return client.post("/billing/manual/new", data=data, follow_redirects=False)


def _invoices(app, person_id=None):
    from app.models.invoice import Invoice
    pid = person_id or app.config["TEST_PERSON_ID"]
    with app.app_context():
        rows = (
            Invoice.query
            .filter_by(person_id=pid)
            .order_by(Invoice.id.asc())
            .all()
        )
        return [{
            "id": inv.id,
            "stage": inv.stage,
            "seq_number": inv.seq_number,
            "invoice_year": inv.invoice_year,
            "pricing_period_id": inv.pricing_period_id,
            "service_date": inv.service_date.isoformat() if inv.service_date else None,
            "total": Decimal(str(inv.total_amount or 0)),
            "prepaid": Decimal(str(inv.prepaid_voucher_amount or 0)),
            "is_paid": bool(inv.is_paid),
            "items": [{
                "code": item.manual_position_code,
                "description": item.description,
                "quantity": Decimal(str(item.quantity or 0)),
                "manual_unit": item.manual_unit,
                "unit_price_gross": Decimal(str(item.unit_price_gross or 0)),
                "vat_rate": Decimal(str(item.vat_rate or 0)),
                "vat_amount": Decimal(str(item.vat_amount or 0)),
                "load_entry_id": item.load_entry_id,
                "item_source": item.item_source,
            } for item in list(inv.items or [])],
        } for inv in rows]


def _latest_invoice(app, person_id=None):
    rows = _invoices(app, person_id)
    return rows[-1] if rows else None


def _finalize(client, invoice_id, *, prepaid=""):
    return client.post(
        f"/billing/invoice/{invoice_id}/save",
        data={"payment_method": "cash", "prepaid_voucher_amount": prepaid},
        follow_redirects=False,
    )


def _mark_paid(app, invoice_id):
    from app import db
    from app.models.invoice import Invoice
    with app.app_context():
        inv = db.session.get(Invoice, invoice_id)
        inv.mark_paid()
        db.session.commit()


def _suggestion(client, app, course_code="course_ek2", person_id=None):
    pid = person_id or app.config["TEST_PERSON_ID"]
    resp = client.get(
        f"/billing/course/deposit-suggestion?person_id={pid}&course_code={course_code}"
    )
    assert resp.status_code == 200
    return Decimal(str(resp.get_json()["suggested"]))



# ---------------------------------------------------------------------------
# 1) Kursauswahl, Preis-/MwSt.-Ãœbernahme, Kurskennung, Entwurf
# ---------------------------------------------------------------------------
def test_course_selection_takes_price_and_code_from_matrix(app):
    client = _client(app)
    resp = _post_manual(client, app, [
        _line(desc="ignoriert", price="0,00", vat="19,00", code="course_ek2"),
    ])
    assert resp.status_code == 302

    inv = _latest_invoice(app)
    assert inv is not None
    assert inv["stage"] == "draft"
    assert len(inv["items"]) == 1
    item = inv["items"][0]
    assert item["code"] == "course_ek2"
    assert item["description"] == "Einweisungskurs 2"
    assert item["manual_unit"] == "Stück"
    assert item["unit_price_gross"] == Decimal("290.00")
    assert item["vat_rate"] == Decimal("0.00")
    assert inv["total"] == Decimal("290.00")


def test_course_vat_rate_from_matrix(app):
    from app import db
    from app.models.course import Course, CoursePrice

    with app.app_context():
        course = Course.query.filter_by(code="course_ek2").one()
        row = CoursePrice.query.filter_by(course_id=course.id).one()
        row.vat_rate = Decimal("7.00")
        db.session.commit()

    client = _client(app)
    _post_manual(client, app, [
        _line(desc="x", price="0,00", vat="19,00", code="course_ek2"),
    ])
    item = _latest_invoice(app)["items"][0]
    assert item["vat_rate"] == Decimal("7.00")
    assert item["vat_amount"] > Decimal("0.00")


def test_course_invoice_is_draft_without_number(app):
    client = _client(app)
    _post_manual(client, app, [_line(code="course_ek1")])
    inv = _latest_invoice(app)
    assert inv["stage"] == "draft"
    assert inv["seq_number"] is None
    assert inv["invoice_year"] is None


def test_finalized_course_invoice_gets_number(app):
    client = _client(app)
    _post_manual(client, app, [_line(code="course_ek2")])
    inv = _latest_invoice(app)
    resp = _finalize(client, inv["id"])
    assert resp.status_code == 302

    final = _latest_invoice(app)
    assert final["stage"] == "final"
    assert final["seq_number"] is not None
    assert final["invoice_year"] is not None



# ---------------------------------------------------------------------------
# 2) Anzahlungsrechnungen
# ---------------------------------------------------------------------------
def test_deposit_invoice_uses_deposit_code_and_no_jump_entry(app):
    client = _client(app)
    _post_manual(client, app, [
        _line(desc="", price="100,00", vat="0,00", code="course_ek2_deposit"),
    ])
    inv = _latest_invoice(app)
    item = inv["items"][0]
    assert item["code"] == "course_ek2_deposit"
    assert item["description"] == "Anzahlung Einweisungskurs 2"
    assert item["manual_unit"] == "Stück"
    assert item["unit_price_gross"] == Decimal("100.00")
    assert item["load_entry_id"] is None
    assert inv["total"] == Decimal("100.00")


def test_finalized_deposit_is_open_not_received(app):
    client = _client(app)
    _post_manual(client, app, [_line(price="100,00", code="course_ek2_deposit")])
    _finalize(client, _latest_invoice(app)["id"])

    final = _latest_invoice(app)
    assert final["stage"] == "final"
    assert final["is_paid"] is False


def test_open_deposit_not_counted_as_received(app):
    client = _client(app)
    _post_manual(client, app, [_line(price="100,00", code="course_ek2_deposit")])
    _finalize(client, _latest_invoice(app)["id"])

    assert _suggestion(client, app) == Decimal("0.00")


def test_paid_deposit_is_suggested_and_credited(app):
    client = _client(app)
    _post_manual(client, app, [_line(price="100,00", code="course_ek2_deposit")])
    deposit = _latest_invoice(app)
    _finalize(client, deposit["id"])
    _mark_paid(app, deposit["id"])

    assert _suggestion(client, app) == Decimal("100.00")

    _post_manual(client, app, [_line(code="course_ek2")], prepaid="100,00")
    full = _latest_invoice(app)
    _finalize(client, full["id"], prepaid="100,00")

    final = _latest_invoice(app)
    assert final["total"] == Decimal("290.00")
    assert final["prepaid"] == Decimal("100.00")
    assert (final["total"] - final["prepaid"]) == Decimal("190.00")


def test_no_double_credit_after_crediting(app):
    client = _client(app)
    _post_manual(client, app, [_line(price="100,00", code="course_ek2_deposit")])
    deposit = _latest_invoice(app)
    _finalize(client, deposit["id"])
    _mark_paid(app, deposit["id"])

    _post_manual(client, app, [_line(code="course_ek2")], prepaid="100,00")
    full = _latest_invoice(app)
    _finalize(client, full["id"], prepaid="100,00")

    # Die erhaltene Anzahlung gilt jetzt als angerechnet.
    assert _suggestion(client, app) == Decimal("0.00")



# ---------------------------------------------------------------------------
# 3) Zusätzliche Positionen, Preisperiode und Abgrenzung
# ---------------------------------------------------------------------------
def test_extra_manual_line_alongside_course(app):
    client = _client(app)
    _post_manual(client, app, [
        _line(desc="Kurs", code="course_ek2"),
        _line(desc="Prüfgebühr", price="50,00", vat="19,00", code=""),
    ])
    inv = _latest_invoice(app)
    codes = {item["code"] for item in inv["items"]}
    assert codes == {"course_ek2", "manual"}
    assert inv["total"] == Decimal("340.00")
    # Zusätzliche freie Positionen nehmen den Kursbezug nicht weg.
    assert inv["pricing_period_id"] == app.config["TEST_PERIOD_ID"]
    by_code = {item["code"]: item for item in inv["items"]}
    assert by_code["manual"]["unit_price_gross"] == Decimal("50.00")
    assert by_code["manual"]["vat_rate"] == Decimal("19.00")


def test_active_price_period_supplies_course_price(app):
    from app import db
    from app.models.billing_config import BillingPricePeriod
    from app.models.course import Course, CoursePrice

    with app.app_context():
        period2 = BillingPricePeriod(name="P2", valid_from=date(2026, 1, 1), valid_to=None)
        db.session.add(period2)
        db.session.flush()
        course = Course.query.filter_by(code="course_ek2").one()
        db.session.add(CoursePrice(
            period_id=period2.id, course_id=course.id,
            price_eur=Decimal("300.00"), vat_rate=Decimal("0.00"),
        ))
        db.session.commit()
        period2_id = period2.id

    client = _client(app, active_period_id=period2_id)
    _post_manual(client, app, [_line(code="course_ek2")])
    item = _latest_invoice(app)["items"][0]
    assert item["unit_price_gross"] == Decimal("300.00")


def test_missing_course_price_blocks_creation(app):
    from app import db
    from app.models.billing_config import BillingPricePeriod

    with app.app_context():
        period3 = BillingPricePeriod(
            name="Ohne Preise", valid_from=date(2027, 1, 1), valid_to=None,
        )
        db.session.add(period3)
        db.session.commit()
        period3_id = period3.id

    client = _client(app, active_period_id=period3_id)
    resp = _post_manual(client, app, [_line(code="course_ek2")])
    assert resp.status_code == 200  # Formular erneut gerendert, keine Rechnung
    assert _invoices(app) == []


def test_plain_manual_line_keeps_literal_price(app):
    client = _client(app)
    _post_manual(client, app, [
        _line(desc="Sonderposten", price="12,50", vat="19,00", code=""),
    ])
    inv = _latest_invoice(app)
    item = inv["items"][0]
    assert item["code"] == "manual"
    assert item["unit_price_gross"] == Decimal("12.50")
    assert item["vat_rate"] == Decimal("19.00")
    # Reine manuelle Rechnung: keine Preisperiodenzuordnung.
    assert inv["pricing_period_id"] is None



def test_manual_form_renders_course_options(app):
    client = _client(app)
    html = client.get("/billing/manual/new").get_data(as_text=True)
    assert "Ausbildungskurs" in html
    assert "Einweisungskurs 2" in html
    assert "Anzahlung Einweisungskurs 2" in html
    assert 'data-kind="full"' in html
    assert 'data-kind="deposit"' in html


def test_invoice_numbers_continue_without_gaps(app):
    client = _client(app)
    _post_manual(client, app, [_line(code="course_ek1")])
    first = _latest_invoice(app)
    _finalize(client, first["id"])
    _post_manual(client, app, [_line(code="course_ek2")])
    second = _latest_invoice(app)
    _finalize(client, second["id"])

    finals = [inv for inv in _invoices(app) if inv["stage"] == "final"]
    assert len(finals) == 2
    assert finals[1]["seq_number"] == finals[0]["seq_number"] + 1
    assert finals[0]["invoice_year"] == finals[1]["invoice_year"]


def test_existing_manual_invoice_unchanged(app):
    """Bestehende manuelle Rechnungen werden durch die Kursfunktion nicht verändert."""
    from app import db
    from app.models.invoice import Invoice, InvoiceItem

    with app.app_context():
        inv = Invoice(
            person_id=app.config["TEST_PERSON_ID"], stage="final",
            seq_number=900224, invoice_year=2026, total_amount=Decimal("100.00"),
            prepaid_voucher_amount=Decimal("0.00"), payment_state="open",
        )
        db.session.add(inv)
        db.session.flush()
        db.session.add(InvoiceItem(
            invoice_id=inv.id, amount=Decimal("100.00"), vat_rate=Decimal("0.00"),
            net_amount=Decimal("100.00"), vat_amount=Decimal("0.00"),
            description="Anzahlung EK2 (Testbestand)", item_source="manual",
            quantity=Decimal("1"), unit_price_gross=Decimal("100.00"),
            manual_position_code="manual",
        ))
        inv.calculate_total()
        db.session.commit()
        existing_id = inv.id

    client = _client(app)
    _post_manual(client, app, [_line(code="course_ek2")])

    with app.app_context():
        hist = db.session.get(Invoice, existing_id)
        assert hist.stage == "final"
        assert hist.seq_number == 900224
        assert Decimal(str(hist.total_amount)) == Decimal("100.00")
        assert hist.pricing_period_id is None
        assert hist.items[0].manual_position_code == "manual"
        assert hist.items[0].description == "Anzahlung EK2 (Testbestand)"


def test_suggestion_endpoint_rejects_unknown_course(app):
    client = _client(app)
    resp = client.get(
        f"/billing/course/deposit-suggestion?person_id={app.config['TEST_PERSON_ID']}"
        "&course_code=course_unknown"
    )
    assert resp.status_code == 200
    assert Decimal(str(resp.get_json()["suggested"])) == Decimal("0.00")



# ---------------------------------------------------------------------------
# 4) Preisperiodenzuordnung (Invoice.pricing_period_id)
# ---------------------------------------------------------------------------
def _used_codes(app, period_id):
    from app.routes.pricing import _used_course_codes_for_period

    with app.app_context():
        return _used_course_codes_for_period(period_id)


def _create_period(app, name="P2", price="300.00", vat="0.00", valid_from=date(2026, 1, 1)):
    from app import db
    from app.models.billing_config import BillingPrice, BillingPricePeriod
    from app.models.course import Course, CoursePrice

    with app.app_context():
        period = BillingPricePeriod(name=name, valid_from=valid_from, valid_to=None)
        db.session.add(period)
        db.session.flush()
        # Mindestens ein Sprungpreis macht die Periode auf der Preismatrix wählbar.
        db.session.add(BillingPrice(
            period_id=period.id, status_code="Gast", height_m=3000,
            price_eur=Decimal("35.00"), ku_credit_payout_basis="gross",
        ))
        course = Course.query.filter_by(code="course_ek2").one()
        db.session.add(CoursePrice(
            period_id=period.id, course_id=course.id,
            price_eur=Decimal(price), vat_rate=Decimal(vat),
        ))
        db.session.commit()
        return period.id


def test_new_course_invoice_stores_pricing_period(app):
    period_a = app.config["TEST_PERIOD_ID"]
    client = _client(app)
    _post_manual(client, app, [_line(code="course_ek2")])
    inv = _latest_invoice(app)
    assert inv["pricing_period_id"] == period_a


def test_deposit_invoice_stores_pricing_period(app):
    period_a = app.config["TEST_PERIOD_ID"]
    client = _client(app)
    _post_manual(client, app, [_line(price="100,00", code="course_ek2_deposit")])
    inv = _latest_invoice(app)
    assert inv["pricing_period_id"] == period_a


def test_two_periods_keep_separate_assignment(app):
    period_a = app.config["TEST_PERIOD_ID"]
    period_b = _create_period(app, name="P2", price="300.00")

    client_a = _client(app, active_period_id=period_a)
    _post_manual(client_a, app, [_line(code="course_ek2")])
    inv_a = _latest_invoice(app)
    assert inv_a["pricing_period_id"] == period_a
    assert inv_a["items"][0]["unit_price_gross"] == Decimal("290.00")
    _finalize(client_a, inv_a["id"])

    client_b = _client(app, active_period_id=period_b)
    _post_manual(client_b, app, [_line(code="course_ek2")])
    inv_b = _latest_invoice(app)
    assert inv_b["pricing_period_id"] == period_b
    assert inv_b["items"][0]["unit_price_gross"] == Decimal("300.00")
    assert inv_b["id"] != inv_a["id"]


def test_draft_edit_keeps_original_period_despite_changed_active_matrix(app):
    period_a = app.config["TEST_PERIOD_ID"]
    period_b = _create_period(app, name="P2", price="300.00")

    client = _client(app, active_period_id=period_a)
    _post_manual(client, app, [_line(code="course_ek2")])
    draft = _latest_invoice(app)
    assert draft["pricing_period_id"] == period_a

    # Session zeigt inzwischen auf Periode B; Entwurf wird mit seinem gebundenen
    # Periodenwert erneut gespeichert (wie das Formular ihn überträgt).
    client_b = _client(app, active_period_id=period_b)
    _post_manual(client_b, app, [_line(code="course_ek2")],
                 draft_invoice_id=draft["id"], pricing_period_id=period_a)

    edited = _latest_invoice(app)
    assert edited["id"] == draft["id"]
    assert edited["pricing_period_id"] == period_a
    assert edited["items"][0]["unit_price_gross"] == Decimal("290.00")


def test_draft_edit_without_period_field_does_not_switch_silently(app):
    period_a = app.config["TEST_PERIOD_ID"]
    period_b = _create_period(app, name="P2", price="300.00")

    client = _client(app, active_period_id=period_a)
    _post_manual(client, app, [_line(code="course_ek2")])
    draft = _latest_invoice(app)

    client_b = _client(app, active_period_id=period_b)
    _post_manual(client_b, app, [_line(code="course_ek2")], draft_invoice_id=draft["id"])

    edited = _latest_invoice(app)
    assert edited["pricing_period_id"] == period_a
    assert edited["items"][0]["unit_price_gross"] == Decimal("290.00")


def test_finalize_preserves_pricing_period(app):
    period_a = app.config["TEST_PERIOD_ID"]
    client = _client(app)
    _post_manual(client, app, [_line(code="course_ek2")])
    draft = _latest_invoice(app)
    _finalize(client, draft["id"])

    final = _latest_invoice(app)
    assert final["stage"] == "final"
    assert final["pricing_period_id"] == period_a



# ---------------------------------------------------------------------------
# 5) Periodegenaue Kurspreissperre
# ---------------------------------------------------------------------------
def test_final_course_invoice_locks_course_price_in_its_period(app):
    period_a = app.config["TEST_PERIOD_ID"]
    client = _client(app)
    _post_manual(client, app, [_line(code="course_ek2")])
    _finalize(client, _latest_invoice(app)["id"])

    assert "course_ek2" in _used_codes(app, period_a)


def test_other_period_remains_editable(app):
    period_a = app.config["TEST_PERIOD_ID"]
    period_b = _create_period(app, name="P2", price="300.00")

    client = _client(app, active_period_id=period_a)
    _post_manual(client, app, [_line(code="course_ek2")])
    _finalize(client, _latest_invoice(app)["id"])

    assert "course_ek2" in _used_codes(app, period_a)
    assert "course_ek2" not in _used_codes(app, period_b)


def test_deposit_invoice_does_not_lock_course_price(app):
    period_a = app.config["TEST_PERIOD_ID"]
    client = _client(app)
    _post_manual(client, app, [_line(price="100,00", code="course_ek2_deposit")])
    _finalize(client, _latest_invoice(app)["id"])

    assert _used_codes(app, period_a) == set()


def test_draft_does_not_lock_course_price(app):
    period_a = app.config["TEST_PERIOD_ID"]
    client = _client(app)
    _post_manual(client, app, [_line(code="course_ek2")])

    assert _latest_invoice(app)["stage"] == "draft"
    assert _used_codes(app, period_a) == set()


def test_deleted_invoice_does_not_lock_course_price(app):
    from app import db
    from app.models.invoice import Invoice

    period_a = app.config["TEST_PERIOD_ID"]
    client = _client(app)
    _post_manual(client, app, [_line(code="course_ek2")])
    inv_id = _latest_invoice(app)["id"]
    _finalize(client, inv_id)
    assert "course_ek2" in _used_codes(app, period_a)

    with app.app_context():
        inv = db.session.get(Invoice, inv_id)
        inv.is_deleted = True
        db.session.commit()

    assert "course_ek2" not in _used_codes(app, period_a)


def test_invoice_without_period_does_not_lock(app):
    from app import db
    from app.models.invoice import Invoice, InvoiceItem

    period_a = app.config["TEST_PERIOD_ID"]
    with app.app_context():
        inv = Invoice(
            person_id=app.config["TEST_PERSON_ID"], stage="final",
            seq_number=900140, invoice_year=2026, total_amount=Decimal("600.00"),
            prepaid_voucher_amount=Decimal("0.00"), payment_state="open",
            pricing_period_id=None,  # Rechnungen ohne Periodenzuordnung: NULL
        )
        db.session.add(inv)
        db.session.flush()
        db.session.add(InvoiceItem(
            invoice_id=inv.id, amount=Decimal("600.00"), vat_rate=Decimal("0.00"),
            net_amount=Decimal("600.00"), vat_amount=Decimal("0.00"),
            description="Grundkurs 6 (Testbestand)", item_source="manual",
            quantity=Decimal("1"), unit_price_gross=Decimal("600.00"),
            manual_position_code="course_gk",
        ))
        inv.calculate_total()
        db.session.commit()

    # Rechnung ohne Periodenzuordnung sperrt nichts.
    assert "course_gk" not in _used_codes(app, period_a)


def test_mellenthin_like_period_and_orga_rules_unchanged(app):
    from app import db
    from app.models.billing_config import BillingPricePeriod

    with app.app_context():
        mellenthin = BillingPricePeriod(
            name="Mellenthin", valid_from=date(2024, 1, 1), valid_to=date(2025, 12, 31),
            orga_fee_eur=Decimal("5.00"), orga_fee_mode="load", orga_fee_vat_strategy="max_status",
        )
        db.session.add(mellenthin)
        db.session.commit()
        mellenthin_id = mellenthin.id

    period_a = app.config["TEST_PERIOD_ID"]
    client = _client(app, active_period_id=period_a)
    _post_manual(client, app, [_line(code="course_ek2")])
    _finalize(client, _latest_invoice(app)["id"])

    with app.app_context():
        mellenthin = db.session.get(BillingPricePeriod, mellenthin_id)
        assert Decimal(str(mellenthin.orga_fee_eur)) == Decimal("5.00")
        assert mellenthin.orga_fee_mode == "load"
        assert mellenthin.orga_fee_vat_strategy == "max_status"
        assert not mellenthin.prices

    assert _used_codes(app, mellenthin_id) == set()



# ---------------------------------------------------------------------------
# 6) Sperrdarstellung auf der Preismatrix (echter Rechnungsweg)
# ---------------------------------------------------------------------------
def _pricing_segment(html, code="course_ek2"):
    marker = f'name="course_price_{code}"'
    idx = html.find(marker)
    if idx < 0:
        return ""
    return html[max(0, idx - 400): idx + 800]


def test_pricing_page_locks_course_after_final_course_invoice(app):
    period_a = app.config["TEST_PERIOD_ID"]
    client = _client(app, active_period_id=period_a)
    _post_manual(client, app, [_line(code="course_ek2")])
    _finalize(client, _latest_invoice(app)["id"])

    html = client.get(f"/pricing/?period_id={period_a}").get_data(as_text=True)
    segment = _pricing_segment(html)
    assert segment, "Kurszeile course_ek2 muss auf der Preismatrix erscheinen"
    assert "pricing-locked-input" in segment
    assert "readonly" in segment
    assert "Bereits in Rechnung verwendet" in html
    assert "bg-danger" in html


def test_pricing_page_other_period_not_locked(app):
    period_a = app.config["TEST_PERIOD_ID"]
    period_b = _create_period(app, name="P2", price="300.00")

    client = _client(app, active_period_id=period_a)
    _post_manual(client, app, [_line(code="course_ek2")])
    _finalize(client, _latest_invoice(app)["id"])

    html_b = client.get(f"/pricing/?period_id={period_b}").get_data(as_text=True)
    segment_b = _pricing_segment(html_b)
    assert segment_b, "Kurszeile course_ek2 muss auch in Periode B erscheinen"
    assert "pricing-locked-input" not in segment_b
    assert "readonly" not in segment_b



# ---------------------------------------------------------------------------
# 7) Freie manuelle Rechnung vs. preisgebundene Kursrechnung
# ---------------------------------------------------------------------------
def _client_without_active_period(app):
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["is_admin"] = True
        sess.pop("active_pricing_model_id", None)
    return client


def test_free_manual_invoice_uses_arbitrary_price_and_vat(app):
    period_a = app.config["TEST_PERIOD_ID"]
    client = _client(app)
    _post_manual(client, app, [
        _line(desc="Material", price="100,00", vat="7,00", code=""),
    ])
    inv = _latest_invoice(app)
    assert inv["pricing_period_id"] is None
    assert inv["total"] == Decimal("100.00")
    item = inv["items"][0]
    assert item["code"] == "manual"
    assert item["vat_rate"] == Decimal("7.00")
    assert item["vat_amount"] == Decimal("6.54")   # 100 / 1.07
    assert item["unit_price_gross"] == Decimal("100.00")


def test_free_manual_invoice_without_active_matrix(app):
    from app import db
    from app.models.billing_config import BillingPrice

    with app.app_context():
        # Keine Periode mit Sprungpreisen -> keine aktive Preismatrix auflösbar.
        BillingPrice.query.delete()
        db.session.commit()

    client = _client_without_active_period(app)
    resp = _post_manual(client, app, [
        _line(desc="Freie Leistung", price="42,00", vat="19,00", code=""),
    ])
    assert resp.status_code == 302

    inv = _latest_invoice(app)
    assert inv is not None
    assert inv["pricing_period_id"] is None
    assert inv["total"] == Decimal("42.00")
    assert inv["items"][0]["vat_rate"] == Decimal("19.00")


def test_draft_converted_from_course_to_free_manual_clears_period(app):
    period_a = app.config["TEST_PERIOD_ID"]
    client = _client(app)
    _post_manual(client, app, [_line(code="course_ek2")])
    draft = _latest_invoice(app)
    assert draft["pricing_period_id"] == period_a

    # Gleicher Entwurf, nun nur noch freie Position (Formular überträgt die
    # gebundene Periode weiterhin im hidden-Feld).
    _post_manual(client, app, [
        _line(desc="Nur freie Position", price="20,00", vat="19,00", code=""),
    ], draft_invoice_id=draft["id"], pricing_period_id=period_a)

    edited = _latest_invoice(app)
    assert edited["id"] == draft["id"]
    assert edited["pricing_period_id"] is None
    assert {item["code"] for item in edited["items"]} == {"manual"}


def test_draft_from_free_manual_to_course_gets_period(app):
    period_a = app.config["TEST_PERIOD_ID"]
    client = _client(app)
    _post_manual(client, app, [
        _line(desc="Nur freie Position", price="20,00", vat="19,00", code=""),
    ])
    draft = _latest_invoice(app)
    assert draft["pricing_period_id"] is None

    _post_manual(client, app, [_line(code="course_ek2")], draft_invoice_id=draft["id"])

    edited = _latest_invoice(app)
    assert edited["pricing_period_id"] == period_a
    assert edited["items"][0]["code"] == "course_ek2"
    assert edited["items"][0]["unit_price_gross"] == Decimal("290.00")


def test_finalized_free_manual_invoice_keeps_null_period(app):
    client = _client(app)
    _post_manual(client, app, [
        _line(desc="Freie Leistung", price="15,00", vat="19,00", code=""),
    ])
    inv = _latest_invoice(app)
    _finalize(client, inv["id"])

    final = _latest_invoice(app)
    assert final["stage"] == "final"
    assert final["pricing_period_id"] is None


# ---------------------------------------------------------------------------
# 8) Leistungsdatum: Anzahlung und vollständige Kursrechnung sind unabhängig
# ---------------------------------------------------------------------------
def test_deposit_and_full_course_service_dates_are_independent(app):
    client = _client(app)

    # Anzahlung mit (vorläufigem) Leistungsdatum anlegen und als bezahlt markieren.
    deposit_svc = "2027-06-12"
    _post_manual(client, app, [_line(price="100,00", code="course_ek2_deposit")],
                 service_date=deposit_svc)
    deposit = _latest_invoice(app)
    _finalize(client, deposit["id"])
    _mark_paid(app, deposit["id"])

    # Vollständige Kursrechnung zu einem abweichenden tatsächlichen Kursdatum.
    full_svc = "2027-07-01"
    _post_manual(client, app, [_line(code="course_ek2")],
                 prepaid="100,00", service_date=full_svc)
    full = _latest_invoice(app)
    _finalize(client, full["id"], prepaid="100,00")

    rows = _invoices(app)
    # Keine automatische Erstellung weiterer Rechnungen.
    assert len(rows) == 2
    deposit_after = next(r for r in rows if r["id"] == deposit["id"])
    full_after = next(r for r in rows if r["id"] == full["id"])

    # Leistungsdaten bleiben unabhängig und unverändert.
    assert deposit_after["service_date"] == deposit_svc
    assert full_after["service_date"] == full_svc

    # Vollständige Rechnung trägt den vollen Kurswert, Anzahlung wird angerechnet.
    assert full_after["total"] == Decimal("290.00")
    assert full_after["prepaid"] == Decimal("100.00")
    assert (full_after["total"] - full_after["prepaid"]) == Decimal("190.00")
    assert full_after["items"][0]["code"] == "course_ek2"

    # Anzahlung bleibt eigenständig, bezahlt und ohne Sprungkontingent.
    assert deposit_after["is_paid"] is True
    assert deposit_after["items"][0]["code"] == "course_ek2_deposit"
    assert deposit_after["items"][0]["load_entry_id"] is None

    # Bereits angerechnete Anzahlung wird nicht erneut vorgeschlagen.

# ---------------------------------------------------------------------------
# Einheit "Stück" für Kurs-/Anzahlungsrechnungen (nur Neuerstellung)
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("course_code", [course[0] for course in _COURSES])
def test_all_course_types_create_unit_stueck(app, course_code):
    client = _client(app)
    _post_manual(client, app, [_line(code=course_code, unit="")])
    item = _latest_invoice(app)["items"][0]
    assert item["code"] == course_code
    assert item["manual_unit"] == "Stück"


@pytest.mark.parametrize("course_code", [course[0] for course in _COURSES])
def test_all_deposit_types_create_unit_stueck(app, course_code):
    client = _client(app)
    _post_manual(client, app, [
        _line(price="50,00", vat="0,00", code=f"{course_code}_deposit", unit=""),
    ])
    item = _latest_invoice(app)["items"][0]
    assert item["code"] == f"{course_code}_deposit"
    assert item["manual_unit"] == "Stück"


def test_course_prefill_shows_unit_stueck(app):
    client = _client(app)
    html = client.get(
        f"/billing/manual/new?person_id={app.config['TEST_PERSON_ID']}"
        "&course_code=course_ek2&fresh=1"
    ).get_data(as_text=True)
    assert 'name="line_unit[]" value="Stück"' in html


def test_deposit_prefill_shows_unit_stueck(app):
    client = _client(app)
    html = client.get(
        f"/billing/manual/new?person_id={app.config['TEST_PERSON_ID']}"
        "&course_code=course_ek2_deposit&deposit_amount=100,00&fresh=1"
    ).get_data(as_text=True)
    assert 'name="line_unit[]" value="Stück"' in html


def test_course_draft_update_keeps_unit_stueck(app):
    client = _client(app)
    _post_manual(client, app, [_line(code="course_ek2", unit="")])
    draft = _latest_invoice(app)
    _post_manual(
        client, app,
        [_line(code="course_ek2", unit="")],
        draft_invoice_id=draft["id"],
    )
    inv = _latest_invoice(app)
    assert len(inv["items"]) == 1
    assert inv["items"][0]["manual_unit"] == "Stück"


def test_normal_manual_invoice_and_issued_invoice_keep_empty_unit(app):
    from app import db
    from app.models.invoice import Invoice

    client = _client(app)
    _post_manual(client, app, [
        _line(desc="Freie Position", qty="1,00", unit="", price="10,00"),
    ])
    draft = _latest_invoice(app)
    assert draft["items"][0]["manual_unit"] is None
    _finalize(client, draft["id"])
    final = _latest_invoice(app)
    assert final["stage"] == "final"
    client.get(f"/billing/invoice/{final['invoice_year']}-{final['seq_number']}")
    with app.app_context():
        item = db.session.get(Invoice, final["id"]).items[0]
        assert item.manual_unit is None

    assert _suggestion(client, app) == Decimal("0.00")


@pytest.mark.parametrize("course_code", [course[0] for course in _COURSES])
def test_acceptance_course_full_deposit_period_vat_and_duplicate_submit(app, course_code):
    """Abnahme Abschnitt 2: jede Kursvariante über den echten Formularweg."""
    from app import db, now_local
    from app.models.course import Course, CoursePrice
    from app.models.person import Person
    from app.services.billing_service import BillingService

    course_name = next(row[1] for row in _COURSES if row[0] == course_code)
    expected_price = Decimal(dict((row[0], row[1]) for row in _COURSE_PRICES)[course_code])
    period_id = app.config["TEST_PERIOD_ID"]
    with app.app_context():
        course = Course.query.filter_by(code=course_code).one()
        course_price = CoursePrice.query.filter_by(
            period_id=period_id, course_id=course.id
        ).one()
        # Ein Nicht-Null-Satz verhindert, dass ein hart codierter 0%-Fallback besteht.
        course_price.vat_rate = Decimal("7.00")
        second_person = Person(
            first_name="Zweite", last_name="Kursperson", phone="999", weight_kg=75
        )
        db.session.add(second_person)
        db.session.commit()
        second_person_id = second_person.id

    client = _client(app)
    full_line = _line(code=course_code)

    # Ein Browser-Submit mit versteckter Draft-ID aktualisiert denselben Datensatz.
    _post_manual(client, app, [full_line])
    first_draft_id = _latest_invoice(app)["id"]
    _post_manual(client, app, [full_line], draft_invoice_id=first_draft_id)
    assert [row["id"] for row in _invoices(app)] == [first_draft_id]
    assert len(_latest_invoice(app)["items"]) == 1

    # Ein weiterer Roh-Submit ersetzt ungespeicherte Drafts gemäß Bestandslogik.
    # Es darf trotzdem nur ein aktiver Datensatz mit einer Kursposition bleiben.
    _post_manual(client, app, [full_line])
    rows = _invoices(app)
    assert len(rows) == 1
    assert len(rows[0]["items"]) == 1
    full_draft_id = rows[0]["id"]

    _finalize(client, full_draft_id)
    _finalize(client, full_draft_id)  # wiederholte Finalisierung bleibt idempotent
    full = _latest_invoice(app)
    assert full["stage"] == "final"
    assert full["seq_number"] is not None
    assert full["invoice_year"] == now_local().year
    assert full["pricing_period_id"] == period_id
    assert full["total"] == expected_price
    assert len(full["items"]) == 1
    full_item = full["items"][0]
    assert full_item["code"] == course_code
    assert full_item["description"] == course_name
    assert full_item["quantity"] == Decimal("1")
    assert full_item["manual_unit"] == "Stück"
    assert full_item["unit_price_gross"] == expected_price
    assert full_item["vat_rate"] == Decimal("7.00")
    assert full_item["vat_amount"] == BillingService.split_gross_into_net_and_vat(
        gross=expected_price, vat_rate=Decimal("7.00")
    )[1]
    full_seq = full["seq_number"]

    # Anzahlung für eine zweite künstliche Person: zunächst unbezahlt.
    deposit_line = _line(price="37,25", code=f"{course_code}_deposit")
    _post_manual(client, app, [deposit_line], person_id=second_person_id)
    deposit_draft = _latest_invoice(app, second_person_id)
    _post_manual(
        client, app, [deposit_line], person_id=second_person_id,
        draft_invoice_id=deposit_draft["id"],
    )
    assert len(_invoices(app, second_person_id)) == 1
    assert len(_latest_invoice(app, second_person_id)["items"]) == 1
    _finalize(client, deposit_draft["id"])
    deposit = _latest_invoice(app, second_person_id)
    assert deposit["stage"] == "final"
    assert deposit["seq_number"] is not None
    assert deposit["seq_number"] != full_seq
    assert deposit["invoice_year"] == now_local().year
    assert deposit["pricing_period_id"] == period_id
    assert deposit["total"] == Decimal("37.25")
    deposit_item = deposit["items"][0]
    assert deposit_item["code"] == f"{course_code}_deposit"
    assert deposit_item["description"] == f"Anzahlung {course_name}"
    assert deposit_item["quantity"] == Decimal("1")
    assert deposit_item["manual_unit"] == "Stück"
    assert deposit_item["unit_price_gross"] == Decimal("37.25")
    assert deposit_item["vat_rate"] == Decimal("7.00")
    assert _suggestion(client, app, course_code, second_person_id) == Decimal("0.00")

    # Erst die Bezahlung macht die Anzahlung anrechenbar; zweite Anrechnung bleibt 0.
    _mark_paid(app, deposit["id"])
    assert _suggestion(client, app, course_code, second_person_id) == Decimal("37.25")
    _post_manual(
        client, app, [full_line], person_id=second_person_id, prepaid="37,25"
    )
    credit_draft = _latest_invoice(app, second_person_id)
    _finalize(client, credit_draft["id"], prepaid="37,25")
    credited = _latest_invoice(app, second_person_id)
    assert credited["total"] == expected_price
    assert credited["prepaid"] == Decimal("37.25")
    assert credited["total"] - credited["prepaid"] == expected_price - Decimal("37.25")
    assert credited["pricing_period_id"] == period_id
    assert len(credited["items"]) == 1
    assert _suggestion(client, app, course_code, second_person_id) == Decimal("0.00")
    assert _suggestion(client, app, course_code, second_person_id) == Decimal("0.00")
    assert len(_invoices(app, second_person_id)) == 2
    assert len({full_seq, deposit["seq_number"], credited["seq_number"]}) == 3
