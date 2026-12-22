"""Positionsweise Vollbeleg-Informationszeile in der Ausbildungsstatistik (Temp-DB)."""
import csv
import io
import re
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlencode

import pytest
from openpyxl import load_workbook
from sqlalchemy import event

from statistics_pdf_helpers import assert_operational_tiles, render_statistics_pdf
from test_statistics_collapsible_pdf import _assert_pdf_page_geometry
from test_statistics_multiselect import _block_parser, _block_record
from test_statistics_summary_visibility import _html_top, _pdf_top
from test_statistics_zero_jump_courses import _add_person, _operational_signature
from test_statistics_training_filters import (
    _add_training_entry,
    _add_training_invoice,
    _admin_client,
    _context,
    training_app,
)

D = Decimal
CATEGORY_LABELS = {
    "load": "Load-bezogene Rechnungspositionen",
    "courses": "Ausbildungskurse",
    "deposits": "Anzahlungen",
    "membership": "Mitgliedsbeiträge",
    "manual": "Manuelle Positionen",
}
LINE_HEADER = "Vollständige zugehörige Rechnungen – nur zur Information, nicht addieren"


def _money(value):
    from app.routes.load import _fmt_money_de
    return _fmt_money_de(value) + " €"


def _manual(code, amount, **extra):
    return {"source": "manual", "code": code, "amount": str(amount), **extra}


def _load(entry_id, amount, **extra):
    return {"entry_id": entry_id, "amount": str(amount), **extra}


def _element_text(fragment, attribute):
    match = re.search(re.escape(attribute) + r"[^>]*>(.*?)</span>", fragment, re.S)
    assert match, attribute
    return " ".join(re.sub(r"<[^>]+>", "", match.group(1)).split())


def _assert_valid_context(context):
    assert context["training_position_errors"] == []
    rows = context["related_invoice_rows"] + context["ambiguous_invoice_rows"]
    invoice_ids = {row["invoice_id"] for row in rows}
    assert invoice_ids == context["filtered_invoice_ids"]
    assert context["invoice_count"] == len(invoice_ids)

    total = context["training_position_summary"]
    categories = context["training_position_category_summaries"]
    ambiguous = context["training_position_ambiguous_summary"]
    assert total["saldo_gross"] == context["training_invoice_summary"]["saldo_gross"]
    assert ambiguous["saldo_gross"] == context["training_ambiguous_invoice_summary"]["saldo_gross"]
    assert total["count"] == sum(category["count"] for category in categories.values())
    for field in ("net", "vat", "gross"):
        assert sum((category[f"saldo_{field}"] for category in categories.values()), D("0.00")) == total[f"saldo_{field}"]
    assert sum((category["saldo_gross"] for category in categories.values()), D("0.00")) == context["training_invoice_summary"]["saldo_gross"]

    positions = [position for row in rows for position in row["_position_rows"]]
    item_ids = [position["item_id"] for position in positions]
    assert len(item_ids) == len(set(item_ids)) == total["count"]
    assert sum((D(str(position["gross"])) for position in positions), D("0.00")) == total["saldo_gross"]
    return total, categories, ambiguous


def _assert_line(fragment, context, *, visible=True):
    marker = "data-statistics-training-position-categories"
    if not visible or context["training_position_errors"] or not context["training_position_summary"]["count"]:
        assert marker not in fragment
        return
    assert fragment.count(marker) == 1
    assert LINE_HEADER in fragment
    count_text = _element_text(fragment, "data-training-invoice-count")
    expected_count = f"{context['invoice_count']} {'Rechnung' if context['invoice_count'] == 1 else 'Rechnungen'}"
    assert count_text == expected_count
    saldo_text = _element_text(fragment, "data-training-invoice-saldo")
    assert "Rechnungssaldo brutto:" in saldo_text
    assert _money(context["training_invoice_summary"]["saldo_gross"]) in saldo_text

    for key, label in CATEGORY_LABELS.items():
        category = context["training_position_category_summaries"][key]
        attribute = f'data-training-position-category="{key}"'
        assert (attribute in fragment) == bool(category["count"])
        if category["count"]:
            text = _element_text(fragment, attribute)
            assert label in text
            assert _money(category["saldo_gross"]) in text

    total = context["training_position_summary"]
    for sign in ("positive", "negative"):
        attribute = f'data-training-position-sign="{sign}"'
        assert (attribute in fragment) == bool(total[f"{sign}_count"])
        if total[f"{sign}_count"]:
            text = _element_text(fragment, attribute)
            assert _money(total[f"{sign}_gross"]) in text

    ambiguous = context["training_ambiguous_invoice_summary"]
    attribute = "data-training-position-ambiguous"
    assert (attribute in fragment) == bool(ambiguous["count"])
    if ambiguous["count"]:
        text = _element_text(fragment, attribute)
        assert "davon mehrdeutig" in text
        assert "bereits im Saldo enthalten" in text
        assert _money(ambiguous["saldo_gross"]) in text
    assert "Klärungsbedarf" not in fragment


def _assert_html_and_pdf(app, monkeypatch, args, context, *, visible=True):
    _assert_valid_context(context)
    query = urlencode(args)
    html = _admin_client(app).get("/loads/statistics?" + query).get_data(as_text=True)
    _assert_line(_html_top(html), context, visible=visible)
    for compact in (False, True):
        suffix = "&compact=1" if compact else ""
        pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, query + suffix)
        assert pdf_bytes.startswith(b"%PDF")
        _assert_line(_pdf_top(pdf_html), context, visible=visible)
        assert_operational_tiles(document, context["invoice_count"])
        _assert_pdf_page_geometry(document)
    return html


def test_full_invoice_scope_mixed_status_html_pdf(training_app, monkeypatch):
    app, _fixture = training_app
    person_id = _add_person(app, "Testperson", "Ausbildung A")
    day = datetime(2026, 5, 30, 10)
    student_entries = [
        _add_training_entry(app, person_id, "Schüler", day, load_number=550 + index)
        for index in range(3)
    ]
    club_entries = [
        _add_training_entry(app, person_id, "Verein", day, load_number=560 + index)
        for index in range(2)
    ]
    invoice_id = _add_training_invoice(
        app, person_id, 9061, datetime(2026, 5, 30, 12),
        [
            _load(student_entries[0], "59.00"),
            _load(student_entries[1], "79.00"),
            _load(student_entries[2], "59.00"),
            _load(club_entries[0], "22.00"),
            _load(club_entries[1], "32.00"),
        ],
        service_date=day.date(),
    )
    args = [("status_code", "__training_all__"), ("person_id", str(person_id))]
    context = _context(app, args)
    total, categories, _ambiguous = _assert_valid_context(context)

    assert context["total_entries"] == 3
    assert context["total_loads"] == 3
    assert context["gross_sum_jumps"] == D("197.00")
    assert context["gross_sum_total"] == D("197.00")
    assert context["invoice_count"] == 1
    assert context["training_invoice_summary"]["saldo_gross"] == D("251.00")
    assert total["count"] == 5
    assert total["saldo_gross"] == D("251.00")
    assert total["saldo_net"] == D("251.00")
    assert total["saldo_vat"] == D("0.00")
    assert categories["load"]["count"] == 5
    assert categories["load"]["saldo_gross"] == D("251.00")
    assert all(categories[key]["count"] == 0 for key in ("courses", "deposits", "membership", "manual"))

    row = context["related_invoice_rows"][0]
    assert row["invoice_id"] == invoice_id
    assert row["gross"] == D("251.00")
    assert row["mixed_note"] == "Enthält weitere Rechnungspositionen."
    position_item_ids = {position["item_id"] for position in row["_position_rows"]}
    assert len(position_item_ids) == 5
    from app import db
    from app.models.invoice_item import InvoiceItem
    with app.app_context():
        outside_items = InvoiceItem.query.filter(
            InvoiceItem.invoice_id == invoice_id,
            InvoiceItem.load_entry_id.in_(club_entries),
        ).all()
        assert len(outside_items) == 2
        assert sum((D(str(item.amount)) for item in outside_items), D("0.00")) == D("54.00")
        assert {item.id for item in outside_items}.issubset(position_item_ids)
    assert set(club_entries).isdisjoint({row["entry_id"] for row in context["matched_entries"]})
    _assert_html_and_pdf(app, monkeypatch, args, context)


@pytest.mark.parametrize(
    ("manual_amount", "expected"),
    [
        ("80.00", {
            "saldo": D("280.00"), "positive_count": 2, "positive": D("380.00"),
            "negative_count": 1, "negative": D("-100.00"), "zero_count": 1,
            "reference_zero": 0,
        }),
        ("-200.00", {
            "saldo": D("0.00"), "positive_count": 1, "positive": D("300.00"),
            "negative_count": 2, "negative": D("-300.00"), "zero_count": 1,
            "reference_zero": 1,
        }),
    ],
    ids=("positive-invoice", "balanced-zero-invoice"),
)
def test_course_manual_positions_signs_and_zero_balance_html_pdf(
    training_app, monkeypatch, manual_amount, expected,
):
    app, fixture = training_app
    args = [("status_code", "__training_classic__"), ("person_id", str(fixture["bob_id"]))]
    _add_training_invoice(
        app, fixture["bob_id"], 300, datetime(2026, 3, 1, 12),
        [
            _manual("course_ek2", "300.00"),
            _manual("course_ek2", "-100.00"),
            _manual("course_ek2", "0.00"),
            _manual("manual", manual_amount),
        ],
    )
    context = _context(app, args)
    total, categories, _ambiguous = _assert_valid_context(context)
    assert context["invoice_count"] == 1
    assert context["training_invoice_summary"]["saldo_gross"] == expected["saldo"]
    assert context["training_invoice_summary"]["zero_count"] == expected["reference_zero"]
    assert total["count"] == 4
    assert total["saldo_gross"] == expected["saldo"]
    assert total["positive_count"] == expected["positive_count"]
    assert total["positive_gross"] == expected["positive"]
    assert total["negative_count"] == expected["negative_count"]
    assert total["negative_gross"] == expected["negative"]
    assert total["zero_count"] == expected["zero_count"]
    assert categories["courses"]["count"] == 3
    assert categories["courses"]["saldo_gross"] == D("200.00")
    assert categories["manual"]["count"] == 1
    assert categories["manual"]["saldo_gross"] == D(manual_amount)
    _assert_html_and_pdf(app, monkeypatch, args, context)


def test_membership_and_manual_positions_in_mixed_invoice_html_pdf(training_app, monkeypatch):
    app, fixture = training_app
    args = [("status_code", "__training_classic__"), ("person_id", str(fixture["bob_id"]))]
    invoice_id = _add_training_invoice(
        app, fixture["bob_id"], 310, datetime(2026, 3, 2, 12),
        [
            _load(fixture["entries"]["ek2_south"], "10.00"),
            _manual("membership", "50.00"),
            _manual("manual", "20.00"),
        ],
    )
    context = _context(app, args)
    total, categories, _ambiguous = _assert_valid_context(context)
    assert context["invoice_count"] == 1
    assert context["training_invoice_summary"]["saldo_gross"] == D("80.00")
    assert total["saldo_gross"] == D("80.00")
    assert categories["load"]["saldo_gross"] == D("10.00")
    assert categories["membership"]["saldo_gross"] == D("50.00")
    assert categories["manual"]["saldo_gross"] == D("20.00")
    assert categories["courses"]["count"] == categories["deposits"]["count"] == 0
    row = context["related_invoice_rows"][0]
    assert row["invoice_id"] == invoice_id
    assert "Rechnungsart nicht eindeutig" in row["assignment_note"]
    _assert_html_and_pdf(app, monkeypatch, args, context)


def test_deposit_selection_and_prepaid_amount_remain_unchanged(training_app, monkeypatch):
    app, fixture = training_app
    args = [("status_code", "__training_classic__"), ("person_id", str(fixture["bob_id"]))]
    full_id = _add_training_invoice(
        app, fixture["bob_id"], 320, datetime(2026, 1, 10, 12),
        [_manual("course_ek2", "290.00")], prepaid=D("100.00"),
    )
    deposit_id = _add_training_invoice(
        app, fixture["bob_id"], 321, datetime(2026, 1, 11, 12),
        [_manual("course_ek2_deposit", "100.00")],
    )
    context = _context(app, args)
    total, categories, _ambiguous = _assert_valid_context(context)
    assert context["invoice_count"] == 2
    assert context["filtered_invoice_ids"] == {full_id, deposit_id}
    assert context["training_invoice_summary"]["saldo_gross"] == D("390.00")
    assert total["saldo_gross"] == D("390.00")
    assert categories["courses"]["saldo_gross"] == D("290.00")
    assert categories["deposits"]["saldo_gross"] == D("100.00")
    rows = {row["invoice_id"]: row for row in context["related_invoice_rows"]}
    assert rows[full_id]["gross"] == D("290.00")
    assert rows[deposit_id]["gross"] == D("100.00")
    from app import db
    from app.models.invoice import Invoice
    with app.app_context():
        assert db.session.get(Invoice, full_id).prepaid_voucher_amount == D("100.00")
    _assert_html_and_pdf(app, monkeypatch, args, context)

    second_deposit_id = _add_training_invoice(
        app, fixture["bob_id"], 322, datetime(2026, 1, 12, 12),
        [_manual("course_ek2_deposit", "100.00")],
    )
    nonunique = _context(app, args)
    total, categories, _ambiguous = _assert_valid_context(nonunique)
    assert nonunique["invoice_count"] == 1
    assert nonunique["filtered_invoice_ids"] == {full_id}
    assert deposit_id not in nonunique["filtered_invoice_ids"]
    assert second_deposit_id not in nonunique["filtered_invoice_ids"]
    assert total["saldo_gross"] == D("290.00")
    assert categories["deposits"]["count"] == 0
    html = _admin_client(app).get("/loads/statistics?" + urlencode(args)).get_data(as_text=True)
    _assert_line(_html_top(html), nonunique)


def test_ambiguous_invoices_show_subset_once_and_deduplicate_positions(training_app, monkeypatch):
    from app.routes.load import (
        _build_training_invoice_amount_summaries,
        _build_training_invoice_position_summaries,
    )

    app, fixture = training_app
    args = [("status_code", "__training_classic__"), ("person_id", str(fixture["bob_id"]))]
    first_id = _add_training_invoice(
        app, fixture["bob_id"], 330, datetime(2026, 1, 10, 12),
        [_manual("course_ek2", "290.00")],
    )
    second_id = _add_training_invoice(
        app, fixture["bob_id"], 331, datetime(2026, 1, 11, 12),
        [_manual("course_ek2", "290.00")],
    )
    context = _context(app, args)
    total, categories, ambiguous = _assert_valid_context(context)
    assert context["related_invoice_rows"] == []
    assert {row["invoice_id"] for row in context["ambiguous_invoice_rows"]} == {first_id, second_id}
    assert context["invoice_count"] == 2
    assert context["training_invoice_summary"]["saldo_gross"] == D("580.00")
    assert context["training_ambiguous_invoice_summary"]["saldo_gross"] == D("580.00")
    assert total["count"] == ambiguous["count"] == 2
    assert total["saldo_gross"] == ambiguous["saldo_gross"] == D("580.00")
    assert categories["courses"]["saldo_gross"] == D("580.00")

    # Dieselben Zeilen in beiden Listen: mehrdeutig hat Vorrang, IDs werden nicht doppelt summiert.
    duplicated_related = list(context["ambiguous_invoice_rows"])
    reference_total, reference_ambiguous = _build_training_invoice_amount_summaries(
        duplicated_related, context["ambiguous_invoice_rows"],
    )
    dedup_total, _dedup_categories, dedup_ambiguous, errors = _build_training_invoice_position_summaries(
        duplicated_related,
        context["ambiguous_invoice_rows"],
        context["filtered_invoice_ids"],
        context["invoice_count"],
        reference_total,
        reference_ambiguous,
    )
    assert errors == []
    assert dedup_total["count"] == dedup_ambiguous["count"] == 2
    assert dedup_total["saldo_gross"] == dedup_ambiguous["saldo_gross"] == D("580.00")
    _assert_html_and_pdf(app, monkeypatch, args, context)


def test_unknown_position_marker_hides_only_information_line(training_app, monkeypatch):
    app, fixture = training_app
    args = [("status_code", "__training_classic__"), ("person_id", str(fixture["bob_id"]))]
    invoice_id = _add_training_invoice(
        app, fixture["bob_id"], 340, datetime(2026, 3, 3, 12),
        [
            _load(fixture["entries"]["ek2_south"], "10.00"),
            _manual("unknown", "99.00"),
        ],
    )
    context = _context(app, args)
    assert context["training_position_errors"]
    assert context["training_invoice_summary"]["saldo_gross"] == D("109.00")
    assert context["gross_sum_jumps"] == D("10.00")
    from app import db
    from app.models.invoice_item import InvoiceItem
    with app.app_context():
        unknown = InvoiceItem.query.filter_by(
            invoice_id=invoice_id, manual_position_code="unknown",
        ).one()
        unknown_id = unknown.id
    error_text = "\n".join(context["training_position_errors"])
    assert str(invoice_id) in error_text
    assert str(unknown_id) in error_text
    assert "unknown" in error_text

    from types import SimpleNamespace
    from app.routes.load import _training_invoice_position_category
    conflict = SimpleNamespace(
        load_entry_id=fixture["entries"]["ek2_south"],
        load_entry=None,
        item_source="load",
        manual_position_code="manual",
    )
    category, conflict_error = _training_invoice_position_category(None, conflict)
    assert category is None
    assert "Positionscode=manual" in conflict_error

    warnings = []
    monkeypatch.setattr(
        app.logger, "warning",
        lambda message, *args: warnings.append(message % args if args else message),
    )
    query = urlencode(args)
    html = _admin_client(app).get("/loads/statistics?" + query).get_data(as_text=True)
    assert "data-statistics-training-position-categories" not in _html_top(html)
    assert 'id="trainingInvoiceTable"' in html
    assert f'data-invoice-id="{invoice_id}"' in html
    logged = "\n".join(warnings)
    assert "Statistik-Rechnungspositionszeile ausgeblendet" in logged
    assert str(invoice_id) in logged and str(unknown_id) in logged

    for compact in (False, True):
        suffix = "&compact=1" if compact else ""
        pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, query + suffix)
        assert pdf_bytes.startswith(b"%PDF")
        assert "data-statistics-training-position-categories" not in _pdf_top(pdf_html)
        assert f'data-invoice-id="{invoice_id}"' in pdf_html
        _assert_pdf_page_geometry(document)


@pytest.mark.parametrize(
    ("args", "visible", "expected_invoices"),
    [
        ([("status_code", "__training_classic__")], False, 0),
        ([("status_code", "__training_aff__")], True, 1),
        ([("status_code", "__training_student_plain__")], False, 0),
        ([("status_code", "__training_all__")], True, 1),
        ([
            ("status_code", "__training_classic__"),
            ("status_code", "__training_aff__"),
            ("status_code", "__training_student_plain__"),
        ], True, 1),
        ([
            ("status_code", "__training_all__"),
            ("status_code", "__training_classic__"),
            ("status_code", "__training_aff_repeat__"),
        ], True, 1),
    ],
    ids=("classic", "aff", "plain", "all", "combined", "overlapping"),
)
def test_training_filters_show_or_hide_line_without_changing_operatives(
    training_app, args, visible, expected_invoices,
):
    app, _fixture = training_app
    context = _context(app, args)
    assert context["training_position_errors"] == []
    assert context["invoice_count"] == expected_invoices
    assert context["manual_sum_gross"] == D("0.00")
    assert context["gross_sum_total"] == (
        context["gross_sum_jumps"] + context["extra_rental_sum_gross"]
        + context["extra_orga_sum_gross"] + context["manual_sum_gross"]
    )
    assert context["total_amount_summary"]["saldo_gross"] == context["gross_sum_total"]
    if visible:
        total, categories, _ambiguous = _assert_valid_context(context)
        assert total["saldo_gross"] == D("100.00")
        assert categories["courses"]["saldo_gross"] == D("100.00")
    else:
        assert context["training_position_summary"]["count"] == 0
        assert context["related_invoice_rows"] == []
        assert context["ambiguous_invoice_rows"] == []
    html = _admin_client(app).get("/loads/statistics?" + urlencode(args)).get_data(as_text=True)
    _assert_line(_html_top(html), context, visible=visible)


def test_zero_jump_courses_person_date_location_and_multiselect(training_app, monkeypatch):
    app, fixture = training_app
    person_id = _add_person(app, "Ohne", "Sprung")
    service_date = datetime(2026, 7, 12, 12)
    ffk_id = _add_training_invoice(
        app, person_id, 141, service_date,
        [_manual("course_ffk", "230.00")], service_date=service_date.date(),
    )
    refresh_id = _add_training_invoice(
        app, person_id, 150, service_date,
        [_manual("course_refresh", "180.00")], service_date=service_date.date(),
    )
    args = [("status_code", "__training_classic__"), ("person_id", str(person_id))]
    context = _context(app, args)
    total, categories, _ambiguous = _assert_valid_context(context)
    assert context["total_loads"] == context["total_entries"] == 0
    assert context["gross_sum_total"] == D("0.00")
    assert context["filtered_invoice_ids"] == {ffk_id, refresh_id}
    assert context["invoice_count"] == 2
    assert total["saldo_gross"] == D("410.00")
    assert categories["courses"]["saldo_gross"] == D("410.00")
    assert all(row["entry_ids"] == [] for row in context["related_invoice_rows"])
    _assert_html_and_pdf(app, monkeypatch, args, context)

    repeated = _context(app, args + [("person_id", str(person_id)), ("person_id", str(person_id))])
    assert repeated["filtered_invoice_ids"] == context["filtered_invoice_ids"]
    assert repeated["invoice_count"] == 2
    assert repeated["training_position_summary"]["saldo_gross"] == D("410.00")

    other_person_id = _add_person(app, "Zweite", "Person")
    other_id = _add_training_invoice(
        app, other_person_id, 142, service_date,
        [_manual("course_ffk", "230.00")], service_date=service_date.date(),
    )
    multiple = _context(app, [
        ("status_code", "__training_classic__"),
        ("person_id", str(person_id)),
        ("person_id", str(other_person_id)),
        ("person_id", str(person_id)),
    ])
    assert multiple["filtered_invoice_ids"] == {ffk_id, refresh_id, other_id}
    assert multiple["invoice_count"] == 3
    assert multiple["training_position_summary"]["saldo_gross"] == D("640.00")

    from app.models.aircraft import Aircraft
    with app.app_context():
        aircraft_id = Aircraft.query.first().id
    for dimension, value in (
        ("airfield_id", fixture["nord_id"]),
        ("aircraft_id", aircraft_id),
    ):
        located_args = args + [(dimension, str(value))]
        located = _context(app, located_args)
        assert located["invoice_count"] == 0
        assert located["training_position_summary"]["count"] == 0
        html = _admin_client(app).get("/loads/statistics?" + urlencode(located_args)).get_data(as_text=True)
        _assert_line(_html_top(html), located, visible=False)

    outside_date = _context(app, args + [("from", "2026-07-13"), ("to", "2026-07-13")])
    assert outside_date["invoice_count"] == 0
    matching_date = _context(app, args + [("from", "2026-07-12"), ("to", "2026-07-12")])
    assert matching_date["filtered_invoice_ids"] == {ffk_id, refresh_id}
    assert matching_date["training_position_summary"]["saldo_gross"] == D("410.00")


def _counted_context(app, args):
    from app import db

    statements = []

    def _before_cursor_execute(_conn, _cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    with app.app_context():
        event.listen(db.engine, "before_cursor_execute", _before_cursor_execute)
        try:
            context = _context(app, args)
        finally:
            event.remove(db.engine, "before_cursor_execute", _before_cursor_execute)
    return context, len(statements)


def test_sql_count_stays_constant_when_positions_grow(training_app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem

    app, fixture = training_app
    args = [("status_code", "__training_all__")]
    _context(app, args)  # Warmup für Mapper und zentrale Kursnamen.
    before, before_sql = _counted_context(app, args)
    assert before["training_position_summary"]["saldo_gross"] == D("100.00")

    with app.app_context():
        invoice = db.session.get(Invoice, fixture["manual_invoice_id"])
        for index in range(5):
            db.session.add(InvoiceItem(
                invoice_id=invoice.id,
                load_entry_id=None,
                item_source="manual",
                manual_position_code="manual",
                amount=D("1.00"),
                net_amount=D("1.00"),
                vat_amount=D("0.00"),
                vat_rate=D("0.00"),
                quantity=D("1"),
                unit_price_gross=D("1.00"),
                description=f"Zusatz {index}",
            ))
        invoice.calculate_total()
        db.session.commit()

    after, after_sql = _counted_context(app, args)
    total, categories, _ambiguous = _assert_valid_context(after)
    assert before_sql == after_sql
    assert total["count"] == before["training_position_summary"]["count"] + 5
    assert total["saldo_gross"] == D("105.00")
    assert categories["courses"]["saldo_gross"] == D("100.00")
    assert categories["manual"]["count"] == 5
    assert categories["manual"]["saldo_gross"] == D("5.00")


def test_general_mode_and_export_schemas_remain_unchanged(training_app):
    from app.routes.load import STATISTICS_EXPORT_HEADERS_DE

    app, _fixture = training_app
    context = _context(app, [])
    assert context["training_mode"] is False
    assert context["training_position_summary"]["count"] == 0
    assert context["training_position_errors"] == []
    assert context["gross_sum_jumps"] == D("130.00")
    assert context["gross_sum_total"] == D("230.00")
    assert context["manual_sum_gross"] == D("100.00")

    client = _admin_client(app)
    html = client.get("/loads/statistics").get_data(as_text=True)
    assert "data-statistics-training-position-categories" not in _html_top(html)
    assert "data-statistics-manual-categories" in _html_top(html)

    csv_response = client.get("/loads/statistics/export.csv")
    assert csv_response.status_code == 200
    csv_rows = list(csv.reader(io.StringIO(csv_response.data.decode("utf-8-sig")), delimiter=";"))
    csv_columns = [
        "row_type", "item_type", "item_desc",
        "load_id", "load_number", "load_date", "load_time",
        "airfield", "aircraft", "height_m", "fuel_required",
        "entry_id", "person_id", "person_name", "status_code",
        "entry_height_m", "gear_rental", "invoice_status", "payment_method",
        "invoice_year", "invoice_seq", "invoice_number",
        "gross", "net", "vat", "vat_rate",
    ]
    xlsx_columns = [column for column in csv_columns if column != "entry_id"]
    expected_csv = [STATISTICS_EXPORT_HEADERS_DE.get(key, key) for key in csv_columns]
    assert csv_rows[0] == expected_csv

    xlsx_response = client.get("/loads/statistics/export.xlsx")
    assert xlsx_response.status_code == 200
    workbook = load_workbook(io.BytesIO(xlsx_response.data), read_only=True, data_only=True)
    sheet = workbook.active
    actual_xlsx = [cell.value for cell in next(sheet.iter_rows(min_row=1, max_row=1))]
    expected_xlsx = [STATISTICS_EXPORT_HEADERS_DE.get(key, key) for key in xlsx_columns]
    assert actual_xlsx == expected_xlsx
    assert all("position_rows" not in str(value) for value in actual_xlsx)
    workbook.close()


def test_collapse_keeps_information_line_and_operational_signature(training_app, monkeypatch):
    app, _fixture = training_app
    args = [("status_code", "__training_all__")]
    collapsed_args = args + [("collapsed", "invoices"), ("collapsed", "invoices")]
    baseline = _context(app, args)
    collapsed = _context(app, collapsed_args)
    assert _operational_signature(collapsed) == _operational_signature(baseline)
    assert collapsed["training_position_summary"] == baseline["training_position_summary"]
    assert collapsed["training_position_category_summaries"] == baseline["training_position_category_summaries"]
    assert collapsed["training_position_ambiguous_summary"] == baseline["training_position_ambiguous_summary"]

    html = _admin_client(app).get("/loads/statistics?" + urlencode(collapsed_args)).get_data(as_text=True)
    _assert_line(_html_top(html), collapsed)
    pdf_html, document, pdf_bytes = render_statistics_pdf(
        app, monkeypatch, urlencode(collapsed_args + [("compact", "1")]),
    )
    assert pdf_bytes.startswith(b"%PDF")
    _assert_line(_pdf_top(pdf_html), collapsed)
    record = _block_record(_block_parser(pdf_html), "invoices")
    assert record["tables"] == record["rows"] == 0
    assert "data-invoice-id=" not in pdf_html
    assert_operational_tiles(document, collapsed["invoice_count"])
    _assert_pdf_page_geometry(document)
