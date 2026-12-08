from datetime import date, datetime
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict


@pytest.fixture()
def statistics_app(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime / "manifest_test.db"))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")

    from app import create_app, db

    app = create_app()
    app.config["TESTING"] = True
    with app.app_context():
        db.session.remove()
        db.drop_all()
        db.create_all()

    yield app

    with app.app_context():
        db.session.remove()


def _make_person(db, Person, first_name, last_name, *, is_student=False):
    person = Person(
        first_name=first_name,
        last_name=last_name,
        phone="0123456789",
        weight_kg=80,
        is_student=is_student,
    )
    db.session.add(person)
    db.session.flush()
    return person


def _add_manual_invoices(db, Invoice, InvoiceItem, person, count):
    for number in range(1, count + 1):
        invoice = Invoice(
            person_id=person.id,
            stage="final",
            service_date=date.today(),
            invoice_year=date.today().year,
            seq_number=number,
            manual_title="Manuelle Positionen",
        )
        db.session.add(invoice)
        db.session.flush()
        db.session.add(
            InvoiceItem(
                invoice_id=invoice.id,
                load_entry_id=None,
                amount=Decimal("100.00"),
                net_amount=Decimal("84.03"),
                vat_amount=Decimal("15.97"),
                vat_rate=Decimal("19.00"),
                description="Manuelle Rechnungsposition",
                item_source="manual",
            )
        )


def _add_completed_jumps(db, person, count):
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry

    airfield = Flugplatz(name="Testplatz")
    aircraft = Aircraft(type="Cessna", registration="D-RANK", seats=4)
    db.session.add_all([airfield, aircraft])
    db.session.flush()

    for number in range(1, count + 1):
        load = Load(
            load_number=number,
            height_m=4000,
            status="completed",
            actual_time=datetime.combine(date.today(), datetime.min.time()),
            airfield_id=airfield.id,
            aircraft_id=aircraft.id,
        )
        db.session.add(load)
        db.session.flush()
        db.session.add(
            LoadEntry(
                load_id=load.id,
                person_id=person.id,
                height_m=4000,
                status_code="Schüler",
            )
        )


def _statistics_context(app):
    from app.routes.load import _build_statistics_context

    with app.test_request_context("/loads/statistics"):
        return _build_statistics_context(MultiDict())


def test_manual_only_invoices_are_financial_but_not_jumper_ranking(statistics_app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.person import Person

    with statistics_app.app_context():
        person = _make_person(db, Person, "Fallschirmsportverein", "Zerbst")
        _add_manual_invoices(db, Invoice, InvoiceItem, person, count=5)
        person_id = person.id
        db.session.commit()

    context = _statistics_context(statistics_app)

    assert context["manual_item_count"] == 5
    assert context["manual_sum_gross"] == Decimal("500.00")
    assert context["gross_sum_total"] == Decimal("500.00")
    assert sum(row["price_gross"] for row in context["matched_entries"] if row["entry_id"] is None) == Decimal("500.00")
    assert person_id not in {row["person_id"] for row in context["jumper_ranking"]}


def test_manual_positions_do_not_change_real_jump_count_or_status_breakdown(statistics_app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.person import Person

    with statistics_app.app_context():
        person = _make_person(db, Person, "Test", "Springer", is_student=True)
        _add_manual_invoices(db, Invoice, InvoiceItem, person, count=2)
        _add_completed_jumps(db, person, count=3)
        person_id = person.id
        db.session.commit()

    context = _statistics_context(statistics_app)

    ranked_person = next(row for row in context["jumper_ranking"] if row["person_id"] == person_id)
    assert ranked_person["total"] == 3
    assert ranked_person["by_status"] == {"Schüler": 3}
    assert context["manual_item_count"] == 2
    assert context["manual_sum_gross"] == Decimal("200.00")
    assert context["gross_sum_total"] >= context["manual_sum_gross"]