"""Zentrale Rechnungslabels in der Statistik – ausschließlich Temp-DB-Fixtures."""
import csv
import io
from datetime import datetime
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import urlencode

from openpyxl import load_workbook

from statistics_pdf_helpers import render_statistics_pdf
from test_statistics_training_filters import (
    _add_training_invoice,
    _admin_client,
    _context,
    training_app,
)

D = Decimal


def _seed_label_invoices(app, fixture):
    alice = fixture["alice_id"]
    ek2_id = _add_training_invoice(app, alice, 180, datetime(2026, 9, 20, 12), [
        {
            "source": "manual", "code": "course_ek2", "amount": "290.00",
            "description": "Einweisungskurs 2",
        },
    ])
    ergaenz_id = _add_training_invoice(app, alice, 66, datetime(2026, 6, 7, 12), [
        {
            "source": "manual", "code": "course_ergaenz", "amount": "310.00",
            "description": "Ergänzungskurs 4",
        },
    ])
    return ek2_id, ergaenz_id


def _row_by_seq(rows, seq):
    return next(row for row in rows if int(row["invoice_seq"]) == seq)


def _financial_signature(context):
    keys = (
        "total_loads", "total_entries", "invoice_count", "filtered_invoice_ids",
        "gross_sum_jumps", "gross_sum_total", "net_sum_total", "vat_sum_total",
        "positions_summary", "training_invoice_summary", "extra_rental_sum_gross",
        "extra_orga_sum_gross", "manual_sum_gross",
    )
    return {key: context[key] for key in keys}


def _csv_rows(response):
    text = response.data.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text), delimiter=";")
    return reader.fieldnames, list(reader)


def _xlsx_rows(response):
    sheet = load_workbook(io.BytesIO(response.data), data_only=True).active
    headers = [cell.value for cell in sheet[1]]
    rows = [
        dict(zip(headers, values))
        for values in sheet.iter_rows(min_row=2, values_only=True)
    ]
    return headers, rows


EXPECTED_EXPORT_COLUMNS = [
    "row_type", "item_type", "item_desc",
    "load_id", "load_number", "load_date", "load_time",
    "airfield", "aircraft", "height_m", "fuel_required",
    "entry_id", "person_id", "person_name", "status_code", "entry_height_m", "gear_rental",
    "invoice_status", "payment_method",
    "invoice_year", "invoice_seq", "invoice_number",
    "gross", "net", "vat", "vat_rate",
    "invoice_id", "invoice_kind", "assignment_status", "assignment_note",
    "mixed_note", "coverage_note", "entry_ids_csv", "course_codes_csv",
]

EXPECTED_XLSX_COLUMNS = [
    "row_type", "item_type", "item_desc",
    "load_id", "load_number", "load_date", "load_time",
    "airfield", "aircraft", "height_m", "fuel_required",
    "person_id", "person_name", "status_code", "entry_height_m", "gear_rental",
    "invoice_status", "payment_method",
    "invoice_year", "invoice_seq", "invoice_number",
    "gross", "net", "vat", "vat_rate",
    "entry_id", "invoice_id", "invoice_kind", "assignment_status", "assignment_note",
    "mixed_note", "coverage_note", "entry_ids_csv", "course_codes_csv",
]

def test_training_labels_html_pdf_and_financial_invariants(training_app, monkeypatch):
    from app import db
    from app.models.invoice import Invoice
    from app.services.invoice_filename_service import build_invoice_pdf_filename
    from app.services.payment_data_service import format_invoice_label

    app, fixture = training_app
    ek2_id, ergaenz_id = _seed_label_invoices(app, fixture)
    args = [("status_code", "__training_classic__"), ("person_id", str(fixture["alice_id"]))]
    context = _context(app, args)

    assert {row["invoice_id"] for row in context["related_invoice_rows"]} == {ek2_id, ergaenz_id}
    assert context["ambiguous_invoice_rows"] == []
    assert context["invoice_count"] == 2
    assert context["total_entries"] == 4
    assert context["gross_sum_jumps"] == D("40.00")
    assert context["gross_sum_total"] == D("40.00")
    assert context["manual_sum_gross"] == D("0.00")
    assert context["positions_summary"]["saldo_gross"] == D("40.00")
    assert context["training_invoice_summary"]["count"] == 2
    assert context["training_invoice_summary"]["saldo_net"] == D("600.00")
    assert context["training_invoice_summary"]["saldo_vat"] == D("0.00")
    assert context["training_invoice_summary"]["saldo_gross"] == D("600.00")

    ek2 = _row_by_seq(context["related_invoice_rows"], 180)
    ergaenz = _row_by_seq(context["related_invoice_rows"], 66)
    assert ek2["invoice_number"] == "2026-Einweisungskurs 2 #180"
    assert ek2["invoice_kind"] == "Vollständige Kursrechnung Einweisungskurs 2"
    assert ergaenz["invoice_number"] == "2026-Ergänzungskurs 4 #66"
    assert ergaenz["invoice_kind"] == "Vollständige Kursrechnung Ergänzungskurs 4"

    with app.app_context():
        invoice = db.session.get(Invoice, ek2_id)
        central_label = format_invoice_label(invoice)
        assert central_label == ek2["invoice_number"]
        assert build_invoice_pdf_filename(invoice) == (
            f"Rechnung {central_label}-{invoice.person.full_name}.pdf"
        )
        assert invoice.seq_number == 180
        assert invoice.total_amount == D("290.00")
        assert invoice.pricing_period_id is None
        assert db.session.get(Invoice, ergaenz_id).pricing_period_id is None

    signature = _financial_signature(context)
    query = urlencode(args)
    html_text = _admin_client(app).get("/loads/statistics?" + query).get_data(as_text=True)
    assert "2026-Einweisungskurs 2 #180" in html_text
    assert "Vollständige Kursrechnung Einweisungskurs 2" in html_text
    assert "2026-Ergänzungskurs 4 #66" in html_text
    assert "Vollständige Kursrechnung Ergänzungskurs 4" in html_text
    assert "2026-manuell #180" not in html_text
    assert "2026-manuell #66" not in html_text

    for compact in (False, True):
        suffix = "&compact=1" if compact else ""
        pdf_html, _document, pdf_bytes = render_statistics_pdf(app, monkeypatch, query + suffix)
        assert pdf_bytes.startswith(b"%PDF")
        assert "2026-Einweisungskurs 2 #180" in pdf_html
        assert "Vollständige Kursrechnung Einweisungskurs 2" in pdf_html
        assert "2026-Ergänzungskurs 4 #66" in pdf_html
        assert "Vollständige Kursrechnung Ergänzungskurs 4" in pdf_html
        assert "2026-manuell #180" not in pdf_html
        assert pdf_html.count('data-statistics-summary="training-invoices"') == 1
        assert pdf_html.count('data-statistics-summary="positions"') == 1

    assert _financial_signature(context) == signature

def test_general_overview_and_export_labels_keep_schema(training_app):
    app, fixture = training_app
    ek2_id, ergaenz_id = _seed_label_invoices(app, fixture)
    person_args = [("person_id", str(fixture["alice_id"]))]
    general = _context(app, person_args)

    assert general["invoice_count"] == 3
    assert {int(row["invoice_seq"]) for row in general["manual_invoice_rows"]} == {1, 66, 180}
    manual_ek2 = _row_by_seq(general["manual_invoice_rows"], 180)
    manual_ergaenz = _row_by_seq(general["manual_invoice_rows"], 66)
    assert manual_ek2["invoice_number"] == "2026-Einweisungskurs 2 #180"
    assert manual_ergaenz["invoice_number"] == "2026-Ergänzungskurs 4 #66"
    assert manual_ek2["invoice_number"] != "2026-manuell #180"

    overview_ek2 = next(row for row in general["invoice_overview_rows"] if row["invoice_id"] == ek2_id)
    overview_ergaenz = next(row for row in general["invoice_overview_rows"] if row["invoice_id"] == ergaenz_id)
    overview_aff = next(
        row for row in general["invoice_overview_rows"]
        if row["invoice_id"] == fixture["manual_invoice_id"]
    )
    assert overview_ek2["invoice_number"] == "2026-Einweisungskurs 2 #180"
    assert overview_ergaenz["invoice_number"] == "2026-Ergänzungskurs 4 #66"
    assert overview_aff["invoice_number"] == "2026-AFF-Kurs #1"
    assert overview_ek2["invoice_kind"] == "Flugplatzunabhängige Rechnung"
    assert overview_ergaenz["invoice_kind"] == "Flugplatzunabhängige Rechnung"

    args = [("status_code", "__training_classic__"), ("person_id", str(fixture["alice_id"]))]
    query = urlencode(args)
    client = _admin_client(app)
    csv_response = client.get("/loads/statistics/export.csv?" + query)
    xlsx_response = client.get("/loads/statistics/export.xlsx?" + query)
    assert csv_response.status_code == xlsx_response.status_code == 200

    from app.routes.load import STATISTICS_EXPORT_HEADERS_DE

    expected_headers = [
        STATISTICS_EXPORT_HEADERS_DE.get(column, column)
        for column in EXPECTED_EXPORT_COLUMNS
    ]
    expected_xlsx_headers = [
        STATISTICS_EXPORT_HEADERS_DE.get(column, column)
        for column in EXPECTED_XLSX_COLUMNS
    ]
    fieldnames, csv_rows = _csv_rows(csv_response)
    assert fieldnames == expected_headers
    related_csv = [row for row in csv_rows if row["Zeilentyp"] == "related_invoice"]
    assert len(related_csv) == 2
    csv_by_seq = {int(row["Rechnungsnummer"]): row for row in related_csv}
    assert csv_by_seq[180]["Rechnung (Anzeige)"] == "2026-Einweisungskurs 2 #180"
    assert csv_by_seq[180]["Rechnungsart"] == "Vollständige Kursrechnung Einweisungskurs 2"
    assert csv_by_seq[180]["Kurscodes"] == "course_ek2"
    assert csv_by_seq[66]["Rechnung (Anzeige)"] == "2026-Ergänzungskurs 4 #66"
    assert csv_by_seq[66]["Rechnungsart"] == "Vollständige Kursrechnung Ergänzungskurs 4"
    assert csv_by_seq[66]["Kurscodes"] == "course_ergaenz"

    headers, xlsx_rows = _xlsx_rows(xlsx_response)
    assert headers == expected_xlsx_headers
    related_xlsx = [row for row in xlsx_rows if row["Zeilentyp"] == "related_invoice"]
    assert len(related_xlsx) == 2
    xlsx_by_seq = {int(row["Rechnungsnummer"]): row for row in related_xlsx}
    assert xlsx_by_seq[180]["Rechnung (Anzeige)"] == "2026-Einweisungskurs 2 #180"
    assert xlsx_by_seq[180]["Rechnungsart"] == "Vollständige Kursrechnung Einweisungskurs 2"
    assert xlsx_by_seq[66]["Rechnung (Anzeige)"] == "2026-Ergänzungskurs 4 #66"
    assert xlsx_by_seq[66]["Rechnungsart"] == "Vollständige Kursrechnung Ergänzungskurs 4"

    assert {ek2_id, ergaenz_id} == {
        int(row["Rechnungs-ID"]) for row in related_csv
    } == {int(row["Rechnungs-ID"]) for row in related_xlsx}

def test_synthetic_ffk_refresh_and_deposit_labels_only(training_app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.person import Person
    from app.routes.load import _training_invoice_kind_label
    from app.services.payment_data_service import format_invoice_label

    app, _fixture = training_app
    with app.app_context():
        person = Person(
            first_name="Synthetisch", last_name="Kurs", phone="0", weight_kg=70,
            is_student=True,
        )
        db.session.add(person)
        db.session.commit()
        person_id = person.id

    ffk_id = _add_training_invoice(app, person_id, 141, datetime(2026, 7, 12, 12), [
        {"source": "manual", "code": "course_ffk", "amount": "230.00", "description": "Freifallkurs"},
    ])
    refresh_id = _add_training_invoice(app, person_id, 150, datetime(2026, 8, 1, 12), [
        {"source": "manual", "code": "course_refresh", "amount": "50.00", "description": "Refresh-Kurs"},
    ])
    deposit_id = _add_training_invoice(app, person_id, 151, datetime(2026, 8, 2, 12), [
        {"source": "manual", "code": "course_ffk_deposit", "amount": "100.00", "description": "Anzahlung Freifallkurs"},
    ])

    # Nur Labelprüfung: Diese Testfälle verändern nicht die Auswahl aus Schritt B.
    context = _context(app, [("person_id", str(person_id))])
    assert context["invoice_count"] == 3
    expected = {
        141: "2026-Freifallkurs #141",
        150: "2026-Refresh-Kurs #150",
        151: "2026-Anzahlung Freifallkurs #151",
    }
    overview_by_id = {row["invoice_id"]: row for row in context["invoice_overview_rows"]}
    for invoice_id, seq in ((ffk_id, 141), (refresh_id, 150), (deposit_id, 151)):
        label = expected[seq]
        assert _row_by_seq(context["manual_invoice_rows"], seq)["invoice_number"] == label
        assert overview_by_id[invoice_id]["invoice_number"] == label

    with app.app_context():
        cases = (
            (ffk_id, "course_full", "course_ffk", False, "Vollständige Kursrechnung Freifallkurs"),
            (refresh_id, "course_full", "course_refresh", False, "Vollständige Kursrechnung Refresh-Kurs"),
            (deposit_id, "course_deposit", "course_ffk", True, "Anzahlung Freifallkurs"),
        )
        for invoice_id, kind, code, has_deposit, expected_kind in cases:
            invoice = db.session.get(Invoice, invoice_id)
            assert invoice.pricing_period_id is None
            seq = invoice.seq_number
            assert format_invoice_label(invoice) == expected[seq]
            rel = {"kinds": {kind}, "course_codes": {code}, "direct_entry_ids": set()}
            assert _training_invoice_kind_label(
                invoice, rel, {}, "course", has_deposit,
            ) == expected_kind

def test_slim_label_helpers_use_constant_queries_and_fallback(training_app):
    from sqlalchemy import event

    from app import db
    from app.routes.load import (
        _build_invoice_info_by_entry,
        _build_invoice_info_by_person,
        _format_statistics_invoice_label,
    )

    app, fixture = training_app
    alice = fixture["alice_id"]
    bob = fixture["bob_id"]
    ek1_entry = fixture["entries"]["ek1"]
    ek2_entry = fixture["entries"]["ek2"]
    _add_training_invoice(app, alice, 170, datetime(2027, 1, 1, 12), [
        {
            "entry_id": ek1_entry, "source": "manual", "code": "course_ek2",
            "amount": "10.00", "description": "Einweisungskurs 2",
        },
    ])
    _add_training_invoice(app, alice, 171, datetime(2027, 1, 2, 12), [
        {
            "entry_id": ek2_entry, "source": "manual", "code": "course_ergaenz",
            "amount": "10.00", "description": "Ergänzungskurs 4",
        },
    ])

    statements = []

    def before_cursor_execute(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    def counted(callback):
        del statements[:]
        result = callback()
        return result, len(statements)

    with app.app_context():
        event.listen(db.engine, "before_cursor_execute", before_cursor_execute)
        try:
            by_entry_one, entry_count_one = counted(
                lambda: _build_invoice_info_by_entry([ek1_entry]),
            )
            by_entry_two, entry_count_two = counted(
                lambda: _build_invoice_info_by_entry([ek1_entry, ek2_entry]),
            )
            by_person_one, person_count_one = counted(
                lambda: _build_invoice_info_by_person([alice]),
            )
            by_person_two, person_count_two = counted(
                lambda: _build_invoice_info_by_person([alice, bob]),
            )
        finally:
            event.remove(db.engine, "before_cursor_execute", before_cursor_execute)

    # Konstante Modell-/Eager-Load-Abfragen, keine Skalierung pro Entry oder Person.
    assert entry_count_one == entry_count_two <= 3, (entry_count_one, entry_count_two)
    assert person_count_one == person_count_two <= 3, (person_count_one, person_count_two)
    assert by_entry_one[ek1_entry]["invoice_number"] == "2027-Einweisungskurs 2 #170"
    assert by_entry_two[ek1_entry]["invoice_number"] == "2027-Einweisungskurs 2 #170"
    assert by_entry_two[ek2_entry]["invoice_number"] == "2027-Ergänzungskurs 4 #171"
    assert by_person_one[alice]["invoice_number"] == "2027-Ergänzungskurs 4 #171"
    assert by_person_two[alice]["invoice_number"] == "2027-Ergänzungskurs 4 #171"

    missing = SimpleNamespace(
        seq_number=None, invoice_year=2026, created_at=datetime(2026, 1, 1),
        document_type="invoice", membership_year=None, items=[],
    )
    assert _format_statistics_invoice_label(missing) == "noch nicht abgerechnet"
    manual = SimpleNamespace(
        seq_number=62, invoice_year=2026, created_at=datetime(2026, 1, 1),
        document_type="invoice", membership_year=None,
        items=[SimpleNamespace(item_source="manual", load_entry=None, manual_position_code="")],
    )
    assert _format_statistics_invoice_label(manual) == "2026-manuell #62"
