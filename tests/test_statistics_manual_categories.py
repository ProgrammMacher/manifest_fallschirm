"""Fachkategorien der manuellen Statistikpositionen, strikt isoliert."""
from collections import Counter
from datetime import datetime
from decimal import Decimal
from html.parser import HTMLParser
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

from statistics_pdf_helpers import assert_operational_tiles, render_statistics_pdf
from test_statistics_collapsible_pdf import (
    _assert_pdf_page_geometry,
    _seed_collapse_data,
    collapsible_app,
)
from test_statistics_invoice_labels import _csv_rows, _xlsx_rows
from test_statistics_multiselect import _block_parser, _block_record
from test_statistics_training_filters import (
    _add_training_invoice,
    _admin_client,
    _context,
    training_app,
)

D = Decimal
CATEGORY_KEYS = ("membership", "courses", "deposits", "manual", "review")


def _model_item(code, *, source="manual", load_entry_id=None):
    return SimpleNamespace(
        manual_position_code=code,
        item_source=source,
        load_entry_id=load_entry_id,
        load_entry=None,
    )


def _model_invoice(items, *, document_type="invoice", pricing_period_id=None):
    return SimpleNamespace(
        document_type=document_type,
        pricing_period_id=pricing_period_id,
        items=items,
    )


@pytest.mark.parametrize(
    ("code", "source", "document_type", "period", "load_entry_id", "expected"),
    [
        ("membership", "manual", "membership", None, None, "membership"),
        ("membership", "manual", "invoice", None, None, "membership"),
        ("course_ergaenz", "manual", "invoice", None, None, "courses"),
        ("course_ffk", "manual", "invoice", 7, None, "courses"),
        ("course_refresh", "manual", "invoice", None, None, "courses"),
        ("course_aff", "manual", "invoice", 7, None, "courses"),
        ("course_gk_deposit", "manual", "invoice", 7, None, "deposits"),
        ("manual", "manual", "invoice", None, None, "manual"),
        ("unknown", "manual", "invoice", None, None, "review"),
        (None, "manual", "invoice", None, None, "review"),
        ("course_ek2", "load", "invoice", None, None, "review"),
        ("course_ek2", "manual", "invoice", None, 99, "review"),
        ("manual", "manual", "invoice", 7, None, "review"),
        ("manual", "manual", "unknown", None, None, "review"),
        (None, "manual", "membership", None, None, "review"),
        ("course_gk", "manual", "membership", 7, None, "review"),
    ],
)
def test_manual_category_classifier_codes_and_conflicts(
    code, source, document_type, period, load_entry_id, expected,
):
    from app.routes.load import _statistics_manual_category

    item = _model_item(code, source=source, load_entry_id=load_entry_id)
    invoice = _model_invoice(
        [item], document_type=document_type, pricing_period_id=period,
    )
    assert _statistics_manual_category(invoice, item) == expected


def test_manual_category_classifier_mixed_invoices():
    from app.routes.load import _statistics_manual_category

    course = _model_item("course_ek2")
    generic = _model_item("manual")
    mixed = _model_invoice([course, generic], pricing_period_id=7)
    assert _statistics_manual_category(mixed, course) == "courses"
    assert _statistics_manual_category(mixed, generic) == "manual"

    membership = _model_item("membership")
    additional = _model_item("manual")
    contribution = _model_invoice(
        [membership, additional], document_type="membership", pricing_period_id=7,
    )
    assert _statistics_manual_category(contribution, membership) == "membership"
    assert _statistics_manual_category(contribution, additional) == "manual"

    conflict_course = _model_item("course_gk")
    conflict_membership = _model_item("membership")
    conflict = _model_invoice(
        [conflict_course, conflict_membership], document_type="membership",
    )
    assert _statistics_manual_category(conflict, conflict_course) == "review"
    assert _statistics_manual_category(conflict, conflict_membership) == "review"

    unknown = _model_item("unknown")
    with_unknown = _model_invoice([course, unknown], pricing_period_id=7)
    assert _statistics_manual_category(with_unknown, course) == "courses"
    assert _statistics_manual_category(with_unknown, unknown) == "review"


def _summary_row(category, invoice_id, gross, *, net=None, vat="0.00"):
    return {
        "manual_category": category,
        "invoice_id": invoice_id,
        "gross": D(str(gross)),
        "net": D(str(net if net is not None else gross)),
        "vat": D(str(vat)),
    }


def _assert_category_reconciliation(context):
    summaries = context["manual_category_summaries"]
    for field, manual_key in (
        ("gross", "manual_sum_gross"),
        ("net", "manual_sum_net"),
        ("vat", "manual_sum_vat"),
    ):
        key = f"saldo_{field}"
        assert sum((summaries[category][key] for category in CATEGORY_KEYS), D("0.00")) == summaries["total"][key]
        assert summaries["total"][key] == context[manual_key]
    assert summaries["total"]["count"] == len(context["manual_invoice_rows"])
    assert summaries["total"]["positive_gross"] + summaries["total"]["negative_gross"] == summaries["total"]["saldo_gross"]
    assert context["gross_sum_total"] == (
        context["gross_sum_jumps"] + context["extra_rental_sum_gross"]
        + context["extra_orga_sum_gross"] + context["manual_sum_gross"]
    )


def test_manual_category_summaries_signs_nulls_and_invoice_overlap():
    from app.routes.load import _build_statistics_manual_category_summaries

    rows = [
        _summary_row("membership", 1, "100.00"),
        _summary_row("courses", 2, "600.00"),
        _summary_row("courses", 3, "-600.00"),
        _summary_row("deposits", 4, "-100.00"),
        _summary_row("manual", 2, "0.00", net="10.00", vat="2.00"),
        _summary_row("manual", 5, "0.00"),
        _summary_row("review", 6, "50.00"),
        _summary_row("review", 6, "-50.00"),
    ]
    summaries = _build_statistics_manual_category_summaries(rows)

    assert summaries["membership"]["positive_count"] == 1
    assert summaries["membership"]["negative_count"] == 0
    assert summaries["membership"]["saldo_gross"] == D("100.00")
    assert summaries["courses"]["positive_count"] == 1
    assert summaries["courses"]["negative_count"] == 1
    assert summaries["courses"]["saldo_gross"] == D("0.00")
    assert summaries["deposits"]["positive_count"] == 0
    assert summaries["deposits"]["negative_count"] == 1
    assert summaries["deposits"]["saldo_gross"] == D("-100.00")
    assert summaries["manual"]["zero_count"] == 2
    assert summaries["manual"]["saldo_gross"] == D("0.00")
    assert summaries["manual"]["saldo_net"] == D("10.00")
    assert summaries["manual"]["saldo_vat"] == D("2.00")
    assert summaries["review"]["positive_count"] == 1
    assert summaries["review"]["negative_count"] == 1
    assert summaries["review"]["saldo_gross"] == D("0.00")
    assert summaries["review"]["invoice_count"] == 1

    assert summaries["total"]["saldo_gross"] == D("0.00")
    assert summaries["total"]["saldo_net"] == D("10.00")
    assert summaries["total"]["saldo_vat"] == D("2.00")
    assert summaries["total"]["invoice_count"] == 6
    assert sum(summaries[key]["invoice_count"] for key in CATEGORY_KEYS) == 7

    empty = _build_statistics_manual_category_summaries([])
    assert all(empty[key]["count"] == 0 for key in (*CATEGORY_KEYS, "total"))


def _manual_item(code, amount, *, net=None, vat="0.00"):
    return {
        "source": "manual",
        "code": code,
        "amount": str(amount),
        "net": str(net if net is not None else amount),
        "vat": str(vat),
        "vat_rate": "0.00",
    }


def _add_category_invoice(
    app, person_id, seq, items, *, document_type="invoice",
    pricing_period_id=None, membership_year=None, service_date=None,
    created_at=None,
):
    from app import db
    from app.models.invoice import Invoice

    created = created_at or datetime(2026, 1, 1 + (seq % 27), 12)
    invoice_id = _add_training_invoice(
        app, person_id, seq, created, items, service_date=service_date,
    )
    with app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        invoice.document_type = document_type
        invoice.pricing_period_id = pricing_period_id
        invoice.membership_year = membership_year
        db.session.commit()
    return invoice_id


def _add_person(app, first_name, last_name):
    from app import db
    from app.models.person import Person

    with app.app_context():
        person = Person(first_name=first_name, last_name=last_name, phone="0", weight_kg=70)
        db.session.add(person)
        db.session.commit()
        return person.id


def _seed_category_invoices(app, fixture):
    other_person = _add_person(app, "Kategorie", "OhneLoad")
    ids = {
        "membership": _add_category_invoice(
            app, fixture["alice_id"], 100, [_manual_item("membership", "150.00")],
            document_type="membership", membership_year=2027,
            created_at=datetime(2026, 1, 10, 12),
        ),
        "historical": _add_category_invoice(
            app, fixture["alice_id"], 101, [_manual_item("course_ek2", "290.00")],
            created_at=datetime(2026, 2, 1, 12), service_date=datetime(2026, 1, 11).date(),
        ),
        "ffk": _add_category_invoice(
            app, fixture["bob_id"], 102, [_manual_item("course_ffk", "230.00")],
            created_at=datetime(2026, 1, 12, 12),
        ),
        "refresh": _add_category_invoice(
            app, other_person, 103, [_manual_item("course_refresh", "180.00")],
            created_at=datetime(2026, 1, 13, 12),
        ),
        "deposit": _add_category_invoice(
            app, other_person, 104, [_manual_item("course_ek2_deposit", "100.00")],
            created_at=datetime(2026, 1, 14, 12),
        ),
        "manual": _add_category_invoice(
            app, fixture["alice_id"], 105, [_manual_item("manual", "50.00")],
            created_at=datetime(2026, 1, 15, 12),
        ),
        "unknown": _add_category_invoice(
            app, fixture["bob_id"], 106, [_manual_item("unknown", "25.00")],
            created_at=datetime(2026, 1, 16, 12),
        ),
        "conflict": _add_category_invoice(
            app, fixture["bob_id"], 107,
            [_manual_item("course_gk", "600.00"), _manual_item("membership", "60.00")],
            document_type="membership", membership_year=2027,
            created_at=datetime(2026, 1, 17, 12),
        ),
        "mixed": _add_category_invoice(
            app, fixture["alice_id"], 108,
            [_manual_item("course_ek1", "230.00"), _manual_item("manual", "20.00")],
            pricing_period_id=7, created_at=datetime(2026, 1, 18, 12),
        ),
    }
    return ids, other_person


def test_manual_category_context_amounts_and_invoice_overlap(training_app):
    app, fixture = training_app
    before = _context(app)
    _assert_category_reconciliation(before)
    ids, _other_person = _seed_category_invoices(app, fixture)
    after = _context(app)
    _assert_category_reconciliation(after)
    summaries = after["manual_category_summaries"]

    assert summaries["membership"]["saldo_gross"] == D("150.00")
    assert summaries["courses"]["saldo_gross"] == D("1030.00")
    assert summaries["deposits"]["saldo_gross"] == D("100.00")
    assert summaries["manual"]["saldo_gross"] == D("70.00")
    assert summaries["review"]["saldo_gross"] == D("685.00")
    assert summaries["total"]["saldo_gross"] == D("2035.00")
    assert summaries["total"]["saldo_net"] == D("2035.00")
    assert summaries["total"]["saldo_vat"] == D("0.00")

    assert summaries["membership"]["count"] == 1
    assert summaries["courses"]["count"] == 5
    assert summaries["deposits"]["count"] == 1
    assert summaries["manual"]["count"] == 2
    assert summaries["review"]["count"] == 3
    assert summaries["review"]["invoice_count"] == 2
    assert summaries["total"]["count"] == 12
    assert summaries["total"]["invoice_count"] == 10
    assert sum(summaries[key]["invoice_count"] for key in CATEGORY_KEYS) == 11

    assert after["manual_sum_gross"] - before["manual_sum_gross"] == D("1935.00")
    assert after["manual_sum_net"] - before["manual_sum_net"] == D("1935.00")
    assert after["manual_sum_vat"] == before["manual_sum_vat"] == D("0.00")
    assert after["gross_sum_total"] - before["gross_sum_total"] == D("1935.00")
    assert after["net_sum_total"] - before["net_sum_total"] == D("1935.00")
    assert after["vat_sum_total"] == before["vat_sum_total"]
    assert after["total_amount_summary"]["positive_gross"] - before["total_amount_summary"]["positive_gross"] == D("1935.00")
    assert after["total_amount_summary"]["negative_gross"] == before["total_amount_summary"]["negative_gross"]
    assert after["total_amount_summary"]["saldo_gross"] - before["total_amount_summary"]["saldo_gross"] == D("1935.00")
    assert after["total_entries"] == before["total_entries"]
    assert after["total_loads"] == before["total_loads"]
    assert after["gross_sum_jumps"] == before["gross_sum_jumps"]
    assert after["extra_rental_sum_gross"] == before["extra_rental_sum_gross"]
    assert after["extra_orga_sum_gross"] == before["extra_orga_sum_gross"]

    historical_row = next(
        row for row in after["manual_invoice_rows"]
        if row["invoice_id"] == ids["historical"]
    )
    assert historical_row["manual_category"] == "courses"
    mixed_rows = [
        row for row in after["manual_invoice_rows"]
        if row["invoice_id"] == ids["mixed"]
    ]
    assert {row["manual_category"] for row in mixed_rows} == {"courses", "manual"}


def test_manual_category_person_and_date_filters(training_app):
    from app import db
    from app.models.invoice import Invoice

    app, fixture = training_app
    ids, other_person = _seed_category_invoices(app, fixture)
    alice = fixture["alice_id"]
    bob = fixture["bob_id"]

    alice_context = _context(app, [("person_id", str(alice))])
    _assert_category_reconciliation(alice_context)
    summaries = alice_context["manual_category_summaries"]
    assert summaries["membership"]["saldo_gross"] == D("150.00")
    assert summaries["courses"]["saldo_gross"] == D("620.00")
    assert summaries["manual"]["saldo_gross"] == D("70.00")
    assert summaries["deposits"]["count"] == 0
    assert summaries["review"]["count"] == 0

    combined_args = [("person_id", str(alice)), ("person_id", str(bob))]
    combined = _context(app, combined_args)
    repeated = _context(app, [combined_args[0], combined_args[0], combined_args[1], combined_args[0]])
    assert repeated["manual_category_summaries"] == combined["manual_category_summaries"]
    assert combined["manual_category_summaries"]["courses"]["saldo_gross"] == D("850.00")
    assert combined["manual_category_summaries"]["review"]["saldo_gross"] == D("685.00")
    assert combined["manual_category_summaries"]["deposits"]["count"] == 0

    service_day = _context(app, [("from", "2026-01-11"), ("to", "2026-01-11")])
    assert service_day["manual_category_summaries"]["total"]["count"] == 1
    assert service_day["manual_category_summaries"]["courses"]["saldo_gross"] == D("290.00")
    created_day = _context(app, [("from", "2026-02-01"), ("to", "2026-02-01")])
    assert created_day["manual_category_summaries"]["total"]["count"] == 0

    with app.app_context():
        invoice = db.session.get(Invoice, ids["historical"])
        invoice.service_date = None
        db.session.commit()
    fallback = _context(app, [("from", "2026-02-01"), ("to", "2026-02-01")])
    assert fallback["manual_category_summaries"]["total"]["count"] == 1
    assert fallback["manual_category_summaries"]["courses"]["saldo_gross"] == D("290.00")
    no_service_date = _context(app, [("from", "2026-01-11"), ("to", "2026-01-11")])
    assert no_service_date["manual_category_summaries"]["total"]["count"] == 0

    # Die Auswahl bleibt personenbezogen; andere Personen werden nicht durch
    # deren Sprünge oder Rechnungen in die Kategorien gezogen.
    other_only = _context(app, [("person_id", str(other_person))])
    assert other_only["manual_category_summaries"]["courses"]["saldo_gross"] == D("180.00")
    assert other_only["manual_category_summaries"]["deposits"]["saldo_gross"] == D("100.00")
    assert other_only["manual_category_summaries"]["membership"]["count"] == 0


def test_manual_category_status_location_extra_and_training_filters(training_app):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.person import Person

    app, fixture = training_app
    baseline_classic = _context(app, [("status_code", "__training_classic__")])
    baseline_all = _context(app, [("status_code", "__training_all__")])
    ids, _other_person = _seed_category_invoices(app, fixture)
    alice = fixture["alice_id"]

    with app.app_context():
        person = db.session.get(Person, alice)
        person.is_member = True
        db.session.commit()
        aircraft_id = Aircraft.query.first().id

    alice_context = _context(app, [("person_id", str(alice))])
    status_context = _context(app, [("status_code", "Verein")])
    assert status_context["manual_category_summaries"] == alice_context["manual_category_summaries"]

    for dimension, value in (("airfield_id", fixture["nord_id"]), ("aircraft_id", aircraft_id)):
        without_person = _context(app, [(dimension, str(value))])
        assert without_person["manual_category_summaries"]["total"]["count"] == 0
        assert without_person["manual_sum_gross"] == D("0.00")
        with_person = _context(app, [(dimension, str(value)), ("person_id", str(alice))])
        assert with_person["manual_category_summaries"]["membership"]["saldo_gross"] == D("150.00")
        assert with_person["manual_category_summaries"]["total"]["count"] > 0

    for extra_type in ("orga", "schirmmiete"):
        context = _context(app, [("extra_type", extra_type)])
        assert context["manual_category_summaries"]["total"]["count"] == 0
        assert context["manual_sum_gross"] == D("0.00")

    classic = _context(app, [("status_code", "__training_classic__")])
    all_training = _context(app, [("status_code", "__training_all__")])
    assert classic["manual_category_summaries"]["total"]["count"] == 0
    assert all_training["manual_category_summaries"]["total"]["count"] == 0
    assert classic["total_entries"] == baseline_classic["total_entries"]
    assert all_training["total_entries"] == baseline_all["total_entries"]
    assert classic["manual_sum_gross"] == all_training["manual_sum_gross"] == D("0.00")

    zero_jump_rows = [
        row
        for row in all_training["related_invoice_rows"] + all_training["ambiguous_invoice_rows"]
        if {ids["ffk"], ids["refresh"]}.intersection({row["invoice_id"]})
    ]
    assert {row["invoice_id"] for row in zero_jump_rows} == {ids["ffk"], ids["refresh"]}
    assert all(row["entry_ids"] == [] for row in zero_jump_rows)
    assert all(
        {"course_ffk", "course_refresh"}.intersection(row["course_codes"])
        for row in zero_jump_rows
    )

    html = _admin_client(app).get(
        "/loads/statistics?" + urlencode([("status_code", "__training_all__")])
    ).get_data(as_text=True)
    assert 'data-statistics-manual-categories' not in html


def _seed_sign_categories(app, ids):
    alice = ids["anna_id"]
    _add_category_invoice(
        app, alice, 110, [_manual_item("membership", "101.00")],
        document_type="membership", membership_year=2027,
    )
    _add_category_invoice(
        app, alice, 111, [_manual_item("membership", "-101.00")],
        document_type="membership", membership_year=2027,
    )
    _add_category_invoice(app, alice, 112, [_manual_item("course_ek2", "-202.00")])
    _add_category_invoice(app, alice, 113, [_manual_item("course_ffk_deposit", "0.00")])
    _add_category_invoice(app, alice, 114, [_manual_item("manual", "303.00")])
    _add_category_invoice(app, alice, 115, [_manual_item("manual", "-303.00")])
    _add_category_invoice(app, alice, 116, [_manual_item("unknown", "404.00")])


class _CategoryParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.current = None
        self.depth = 0
        self.parts = {}

    def handle_starttag(self, tag, attrs):
        category = dict(attrs).get("data-manual-category")
        if category:
            self.current = category
            self.depth = 1
            self.parts.setdefault(category, [])
        elif self.current:
            self.depth += 1

    def handle_endtag(self, tag):
        if not self.current:
            return
        self.depth -= 1
        if self.depth == 0:
            self.current = None

    def handle_data(self, data):
        if self.current:
            self.parts[self.current].append(data)

    def text(self, category):
        return " ".join("".join(self.parts.get(category, [])).split())


def _assert_category_display(html, context):
    from app.routes.load import _fmt_money_de

    summaries = context["manual_category_summaries"]
    assert html.count("data-statistics-manual-categories") == 1
    assert "Rechnungen ohne LoadEntry gesamt" in html
    assert _fmt_money_de(context["manual_sum_gross"]) + " €" in html
    parser = _CategoryParser()
    parser.feed(html)
    labels = {
        "membership": "Mitgliedsbeiträge",
        "courses": "Ausbildungskurse",
        "deposits": "Anzahlungen",
        "manual": "Manuelle Positionen",
        "review": "Klärungsbedarf",
    }
    for key, label in labels.items():
        category = summaries[key]
        if not category["count"]:
            assert key not in parser.parts
            continue
        text = parser.text(key)
        assert label in text, (key, text)
        assert _fmt_money_de(category["saldo_gross"]) + " €" in text, (key, text)
        if category["positive_count"] and category["negative_count"]:
            assert "+" + _fmt_money_de(category["positive_gross"]) + " €" in text
            assert _fmt_money_de(category["negative_gross"]) + " €" in text
            assert "/" in text
        else:
            assert "/" not in text, (key, text)


def _assert_global_sign_visibility(html, context):
    summary = context["total_amount_summary"]
    expected = 2 + bool(summary["negative_count"])
    assert html.count("data-statistics-total-sign=") == expected
    assert ('data-statistics-total-sign="negative"' in html) == bool(summary["negative_count"])


def test_manual_category_html_pdf_signs_collapse_and_positive_visibility(
    collapsible_app, monkeypatch,
):
    app = collapsible_app
    ids = _seed_collapse_data(app)
    _seed_sign_categories(app, ids)
    context = _context(app)
    _assert_category_reconciliation(context)
    summaries = context["manual_category_summaries"]

    assert summaries["membership"]["saldo_gross"] == D("0.00")
    assert summaries["membership"]["positive_count"] == 1
    assert summaries["membership"]["negative_count"] == 1
    assert summaries["courses"]["saldo_gross"] == D("-202.00")
    assert summaries["courses"]["positive_count"] == 0
    assert summaries["courses"]["negative_count"] == 1
    assert summaries["deposits"]["zero_count"] == 1
    assert summaries["deposits"]["saldo_gross"] == D("0.00")
    assert summaries["manual"]["saldo_gross"] == D("12.00")
    assert summaries["manual"]["positive_count"] == 2
    assert summaries["manual"]["negative_count"] == 1
    assert summaries["review"]["saldo_gross"] == D("404.00")
    assert summaries["total"]["saldo_gross"] == D("214.00")
    assert summaries["total"]["positive_gross"] == D("820.00")
    assert summaries["total"]["negative_gross"] == D("-606.00")
    assert context["total_amount_summary"]["negative_gross"] == D("-606.00")
    assert context["total_amount_summary"]["saldo_gross"] == context["gross_sum_total"]

    client = _admin_client(app)
    response = client.get("/loads/statistics")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    _assert_category_display(html, context)
    _assert_global_sign_visibility(html, context)
    assert "Manuelle Rechnungen" not in html

    for compact in (False, True):
        query = "compact=1" if compact else ""
        pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, query)
        assert pdf_bytes.startswith(b"%PDF")
        _assert_category_display(pdf_html, context)
        _assert_global_sign_visibility(pdf_html, context)
        assert "Brutto manuelle Rechnungen" not in pdf_html
        assert_operational_tiles(document, expected_invoice_count=context["invoice_count"])
        _assert_pdf_page_geometry(document)

    collapsed_query = urlencode([("collapsed", "invoices"), ("compact", "1")])
    pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, collapsed_query)
    assert pdf_bytes.startswith(b"%PDF")
    _assert_category_display(pdf_html, context)
    _assert_global_sign_visibility(pdf_html, context)
    record = _block_record(_block_parser(pdf_html), "invoices")
    assert record["tables"] == record["rows"] == 0
    assert "data-invoice-id=" not in pdf_html
    _assert_pdf_page_geometry(document)

    positive_person = _add_person(app, "Nur", "Positiv")
    _add_category_invoice(
        app, positive_person, 117, [_manual_item("membership", "50.00")],
        document_type="membership", membership_year=2027,
        created_at=datetime(2026, 8, 1, 12),
    )
    positive_args = [("person_id", str(positive_person))]
    positive = _context(app, positive_args)
    _assert_category_reconciliation(positive)
    assert positive["total_amount_summary"]["negative_count"] == 0
    assert positive["manual_category_summaries"]["membership"]["saldo_gross"] == D("50.00")
    assert positive["manual_category_summaries"]["total"]["saldo_gross"] == D("50.00")

    positive_html = client.get("/loads/statistics?" + urlencode(positive_args)).get_data(as_text=True)
    _assert_category_display(positive_html, positive)
    _assert_global_sign_visibility(positive_html, positive)
    positive_query = urlencode(positive_args + [("compact", "1")])
    pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, positive_query)
    assert pdf_bytes.startswith(b"%PDF")
    _assert_category_display(pdf_html, positive)
    _assert_global_sign_visibility(pdf_html, positive)
    _assert_pdf_page_geometry(document)


def test_manual_category_exports_keep_schema_and_existing_rows(collapsible_app):
    from app.routes.load import STATISTICS_EXPORT_HEADERS_DE

    app = collapsible_app
    ids = _seed_collapse_data(app)
    client = _admin_client(app)
    before_csv = _csv_rows(client.get("/loads/statistics/export.csv"))
    before_xlsx = _xlsx_rows(client.get("/loads/statistics/export.xlsx"))
    before_context = _context(app)

    _seed_sign_categories(app, ids)
    after_csv_response = client.get("/loads/statistics/export.csv")
    after_xlsx_response = client.get("/loads/statistics/export.xlsx")
    assert after_csv_response.status_code == after_xlsx_response.status_code == 200
    after_csv = _csv_rows(after_csv_response)
    after_xlsx = _xlsx_rows(after_xlsx_response)
    after_context = _context(app)
    _assert_category_reconciliation(after_context)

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
    expected_csv = [STATISTICS_EXPORT_HEADERS_DE.get(column, column) for column in csv_columns]
    expected_xlsx = [STATISTICS_EXPORT_HEADERS_DE.get(column, column) for column in xlsx_columns]
    assert before_csv[0] == after_csv[0] == expected_csv
    assert before_xlsx[0] == after_xlsx[0] == expected_xlsx
    assert "manual_category" not in after_csv[0]
    assert "manual_category" not in after_xlsx[0]
    assert "Rechnungen ohne LoadEntry" not in after_csv[0]
    assert "Rechnungen ohne LoadEntry" not in after_xlsx[0]

    def row_counter(rows):
        return Counter(
            tuple(row.items()) for row in rows
            if row["Zeilentyp"] != "summe"
        )

    assert not (row_counter(before_csv[1]) - row_counter(after_csv[1]))
    assert not (row_counter(before_xlsx[1]) - row_counter(after_xlsx[1]))
    assert len(after_csv[1]) > len(before_csv[1])
    assert len(after_xlsx[1]) > len(before_xlsx[1])
    assert after_context["manual_sum_gross"] - before_context["manual_sum_gross"] == D("202.00")
    assert after_context["gross_sum_total"] - before_context["gross_sum_total"] == D("202.00")
    assert after_context["net_sum_total"] - before_context["net_sum_total"] == D("202.00")
    assert after_context["vat_sum_total"] == before_context["vat_sum_total"]
