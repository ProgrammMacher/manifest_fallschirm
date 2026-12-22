from datetime import date, datetime
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from statistics_pdf_helpers import (
    assert_html_tile,
    assert_operational_tiles,
    render_statistics_pdf,
)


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


def _statistics_context(app, args=()):
    from app.routes.load import _build_statistics_context

    with app.test_request_context("/loads/statistics"):
        return _build_statistics_context(MultiDict(args))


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

    assert context["total_entries"] == 0
    assert context["invoice_count"] == 5
    assert context["status_series"] == []
    assert context["manual_item_count"] == 5
    assert context["manual_sum_gross"] == Decimal("500.00")
    assert context["gross_sum_total"] == Decimal("500.00")
    assert len(context["matched_entries"]) == 5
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
    assert context["total_entries"] == 3
    assert context["invoice_count"] == 2
    assert dict(context["status_series"]) == {"Schüler": 3}
    assert len(context["matched_entries"]) == 5
    assert context["manual_item_count"] == 2
    assert context["manual_sum_gross"] == Decimal("200.00")
    assert context["gross_sum_total"] >= context["manual_sum_gross"]


def test_membership_invoice_with_airfield_and_person_is_not_a_jump(statistics_app, monkeypatch):
    import re

    from app import db
    from app.models.flugplatz import Flugplatz
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.person import Person

    with statistics_app.app_context():
        airfield = Flugplatz(id=1, name="Dessau EDAD", active=True)
        person = Person(
            id=900157,
            first_name="Testperson",
            last_name="Mitglied A",
            phone="0123456789",
            weight_kg=80,
            is_member=True,
        )
        db.session.add_all([airfield, person])
        db.session.flush()
        invoice = Invoice(
            person_id=person.id,
            stage="final",
            service_date=date(2027, 12, 31),
            created_at=datetime(2026, 12, 4, 21, 51, 51),
            invoice_year=2026,
            seq_number=223,
            document_type="membership",
            membership_year=2027,
            manual_title="Mitgliedsbeitrag 2027",
            total_amount=Decimal("60.00"),
        )
        db.session.add(invoice)
        db.session.flush()
        db.session.add(InvoiceItem(
            invoice_id=invoice.id,
            load_entry_id=None,
            item_source="manual",
            manual_position_code="membership",
            description="Mitgliedsbeitrag 2027 (Ermäßigt, 12/12 Monate)",
            amount=Decimal("60.00"),
            net_amount=Decimal("60.00"),
            vat_amount=Decimal("0.00"),
            vat_rate=Decimal("0.00"),
            quantity=Decimal("1.00"),
            unit_price_gross=Decimal("60.00"),
        ))
        invoice_id = invoice.id
        db.session.commit()

    context = _statistics_context(statistics_app, [
        ("airfield_id", "1"),
        ("person_id", "900157"),
    ])

    assert context["total_loads"] == 0
    assert context["total_entries"] == 0
    assert context["invoice_count"] == 1
    assert [row["invoice_id"] for row in context["invoice_overview_rows"]] == [invoice_id]
    assert context["invoice_overview_rows"][0]["gross"] == Decimal("60.00")
    assert context["status_series"] == []
    assert context["day_series"] == []
    assert context["jumper_ranking"] == []
    assert context["manual_invoice_count"] == 1
    assert context["manual_item_count"] == 1
    assert context["manual_sum_gross"] == Decimal("60.00")
    assert context["manual_sum_net"] == Decimal("60.00")
    assert context["manual_sum_vat"] == Decimal("0.00")
    assert context["gross_sum_jumps"] == Decimal("0.00")
    assert context["gross_sum_total"] == Decimal("60.00")
    assert context["net_sum_total"] == Decimal("60.00")
    assert context["vat_sum_total"] == Decimal("0.00")
    assert len(context["matched_entries"]) == 1
    assert context["matched_entries"][0]["entry_id"] is None
    assert context["matched_entries"][0]["person_id"] == 900157
    assert context["manual_invoice_rows"][0]["item_desc"].startswith("Mitgliedsbeitrag 2027")
    assert next(
        tile for tile in context["summary_tiles"]
        if tile["label"] == "Tatsächliche Sprünge"
    )["value"] == 0

    person_only_context = _statistics_context(statistics_app, [("person_id", "900157")])
    assert person_only_context["total_loads"] == 0
    assert person_only_context["total_entries"] == 0
    assert person_only_context["invoice_count"] == 1
    assert [row["invoice_id"] for row in person_only_context["invoice_overview_rows"]] == [invoice_id]
    assert len(person_only_context["filtered_invoice_ids"]) == 1
    assert person_only_context["gross_sum_total"] == Decimal("60.00")

    client = statistics_app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    response = client.get("/loads/statistics?airfield_id=1&person_id=900157")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert re.search(
        r'<div class="text-muted">Sprünge</div>\s*'
        r'<div class="fs-3 fw-bold">0</div>',
        html,
    )
    assert "2026-Beitragsrechnung 2027 #223" in html
    assert "Testperson Mitglied A" in html
    assert "Keine Personen mit Sprüngen im aktuellen Filter." in html

    person_only_response = client.get("/loads/statistics?person_id=900157")
    assert person_only_response.status_code == 200
    person_only_html = person_only_response.get_data(as_text=True)
    assert re.search(
        r'<div class="text-muted">Rechnungen</div>\s*'
        r'<div class="fs-3 fw-bold">1</div>',
        person_only_html,
    )
    assert person_only_html.count('class="col-12 col-sm-6 col-md"') >= 5
    assert f'data-invoice-id="{invoice_id}"' in person_only_html
    assert 'id="generalInvoiceTable"' in person_only_html
    assert_html_tile(
        person_only_html, "Rechnungen", 1, "text-muted", "fs-3 fw-bold",
    )

    for query in ("person_id=900157", "person_id=900157&compact=1"):
        pdf_html, document, _pdf_bytes = render_statistics_pdf(
            statistics_app, monkeypatch, query,
        )
        assert_html_tile(
            pdf_html, "Rechnungen", 1, "summary-label", "summary-value",
        )
        assert f'data-invoice-id="{invoice_id}"' in pdf_html
        assert 'id="generalInvoiceTable"' in pdf_html
        assert "Vollständige Rechnungsbeträge zur Information" in pdf_html
        assert_operational_tiles(document, 1)


def test_invoice_count_deduplicates_ids_and_respects_validity_and_person_filter(statistics_app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    with statistics_app.app_context():
        person = _make_person(db, Person, "Max", "Mustermann")
        _add_completed_jumps(db, person, count=2)
        entries = (
            LoadEntry.query
            .filter_by(person_id=person.id)
            .order_by(LoadEntry.id)
            .all()
        )
        other_person = _make_person(db, Person, "andere", "Person")
        _add_manual_invoices(db, Invoice, InvoiceItem, other_person, count=1)

        def add_invoice(seq, *, stage="final", deleted=False, items=()):

            invoice = Invoice(
                person_id=person.id,
                stage=stage,
                is_deleted=deleted,
                service_date=date(2026, 1, 1),
                invoice_year=2026,
                seq_number=seq,
                manual_title="Testrechnung",
            )
            db.session.add(invoice)
            db.session.flush()
            for entry_index, source in items:
                db.session.add(InvoiceItem(
                    invoice_id=invoice.id,
                    load_entry_id=(
                        entries[entry_index].id if entry_index is not None else None
                    ),
                    item_source=source,
                    description="Testposition",
                    amount=Decimal("10.00"),
                    net_amount=Decimal("10.00"),
                    vat_amount=Decimal("0.00"),
                    vat_rate=Decimal("0.00"),
                ))
            return invoice.id

        first_id = add_invoice(10, items=[
            (0, "load"),
            (1, "load"),
            (None, "manual"),
        ])
        second_id = add_invoice(11, items=[(0, "load")])
        draft_id = add_invoice(12, stage="draft", items=[(0, "load")])
        deleted_id = add_invoice(13, deleted=True, items=[(0, "load")])
        person_id = person.id
        db.session.commit()

    context = _statistics_context(statistics_app, [("person_id", str(person_id))])

    assert context["filtered_invoice_ids"] == {first_id, second_id}
    assert context["invoice_count"] == 2
    overview_ids = [row["invoice_id"] for row in context["invoice_overview_rows"]]
    assert len(overview_ids) == len(set(overview_ids)) == 2
    assert set(overview_ids) == {first_id, second_id}
    gross_by_id = {
        row["invoice_id"]: row["gross"]
        for row in context["invoice_overview_rows"]
    }
    assert gross_by_id[first_id] == Decimal("30.00")
    assert gross_by_id[second_id] == Decimal("10.00")
    assert context["total_entries"] == 2
    assert context["manual_item_count"] == 1
    assert len(context["matched_entries"]) == 3
    assert draft_id not in context["filtered_invoice_ids"]
    assert deleted_id not in context["filtered_invoice_ids"]


def test_pdf_invoice_count_zero_compact_and_normal(statistics_app, monkeypatch):
    for query in ("", "compact=1"):
        pdf_html, document, _pdf_bytes = render_statistics_pdf(
            statistics_app, monkeypatch, query,
        )
        assert_html_tile(
            pdf_html, "Rechnungen", 0, "summary-label", "summary-value",
        )
        assert_operational_tiles(document, 0)


def test_pdf_invoice_count_multiple_positions_same_invoice(statistics_app, monkeypatch):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    with statistics_app.app_context():
        person = _make_person(db, Person, "Max", "Mustermann")
        _add_completed_jumps(db, person, count=2)
        entries = (
            LoadEntry.query
            .filter_by(person_id=person.id)
            .order_by(LoadEntry.id)
            .all()
        )
        invoice = Invoice(
            person_id=person.id,
            stage="final",
            service_date=date(2026, 1, 1),
            invoice_year=2026,
            seq_number=1,
            manual_title="Eine Rechnung mit mehreren Positionen",
            total_amount=Decimal("30.00"),
        )
        db.session.add(invoice)
        db.session.flush()
        for entry, source in (
            (entries[0], "load"),
            (entries[1], "load"),
            (None, "manual"),
        ):
            db.session.add(InvoiceItem(
                invoice_id=invoice.id,
                load_entry_id=entry.id if entry is not None else None,
                item_source=source,
                description="Position derselben Rechnung",
                amount=Decimal("10.00"),
                net_amount=Decimal("10.00"),
                vat_amount=Decimal("0.00"),
                vat_rate=Decimal("0.00"),
            ))
        person_id = person.id
        db.session.commit()

    context = _statistics_context(statistics_app, [("person_id", str(person_id))])
    assert context["invoice_count"] == 1
    assert context["total_entries"] == 2
    assert context["manual_item_count"] == 1

    for query in (
        f"person_id={person_id}",
        f"person_id={person_id}&compact=1",
    ):
        pdf_html, document, _pdf_bytes = render_statistics_pdf(
            statistics_app, monkeypatch, query,
        )
        assert_html_tile(
            pdf_html, "Rechnungen", 1, "summary-label", "summary-value",
        )
        assert_operational_tiles(document, 1)
