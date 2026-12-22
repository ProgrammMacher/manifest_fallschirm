"""Obere Summen in allen Filtermodi und entfernte Filterfelder (Temp-DB)."""
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlencode

import pytest

from statistics_pdf_helpers import assert_operational_tiles, render_statistics_pdf
from test_statistics_collapsible_pdf import _assert_pdf_page_geometry
from test_statistics_multiselect import _block_parser, _block_record
from test_statistics_training_filters import (
    _add_training_entry,
    _add_training_invoice,
    _admin_client,
    _context,
    training_app,
)

D = Decimal


def _money(value):
    from app.routes.load import _fmt_money_de
    return _fmt_money_de(value) + " €"


def _html_top(html):
    start = html.index("Gesamtsumme (Brutto)")
    end = html.index("<!-- Einfache Charts", start)
    return html[start:end]


def _pdf_top(html):
    start = html.index('<div class="summary-grid">')
    end = html.index('<section class="section">', start)
    return html[start:end]


def _assert_financial_invariants(context):
    assert context["gross_sum_total"] == (
        context["gross_sum_jumps"] + context["extra_rental_sum_gross"]
        + context["extra_orga_sum_gross"] + context["manual_sum_gross"]
    )
    assert context["net_sum_total"] == (
        context["net_sum_jumps"] + context["extra_rental_sum_net"]
        + context["extra_orga_sum_net"] + context["manual_sum_net"]
    )
    assert context["vat_sum_total"] == (
        context["vat_sum_jumps"] + context["extra_rental_sum_vat"]
        + context["extra_orga_sum_vat"] + context["manual_sum_vat"]
    )
    assert context["total_amount_summary"]["saldo_gross"] == context["gross_sum_total"]
    assert context["total_amount_summary"]["positive_gross"] + context["total_amount_summary"]["negative_gross"] == context["total_amount_summary"]["saldo_gross"]


def _assert_training_invariants(context):
    from app.routes.load import _build_training_invoice_amount_summaries

    _assert_financial_invariants(context)
    assert context["training_mode"] is True
    assert context["manual_sum_gross"] == D("0.00")
    assert context["manual_category_summaries"]["total"]["count"] == 0
    total, ambiguous = _build_training_invoice_amount_summaries(
        context["related_invoice_rows"], context["ambiguous_invoice_rows"],
    )
    assert context["training_invoice_summary"] == total
    assert context["training_ambiguous_invoice_summary"] == ambiguous


def _assert_summary_text(fragment, context):
    summary = context["total_amount_summary"]
    assert "Positive Beträge" in fragment
    assert "Gesamtsaldo" in fragment or "GESAMTSALDO" in fragment
    assert "Netto gesamt" in fragment or ">Netto</th>" in fragment
    assert "MwSt gesamt" in fragment or ">MwSt</th>" in fragment
    assert _money(summary["positive_gross"]) in fragment
    assert _money(summary["saldo_gross"]) in fragment
    assert _money(context["net_sum_total"]) in fragment
    assert _money(context["vat_sum_total"]) in fragment
    expected_signs = 2 + bool(summary["negative_count"])
    assert fragment.count("data-statistics-total-sign=") == expected_signs
    assert ('data-statistics-total-sign="negative"' in fragment) == bool(summary["negative_count"])
    if summary["negative_count"]:
        assert "Negative Beträge" in fragment
        assert _money(summary["negative_gross"]) in fragment
    assert "data-statistics-manual-categories" not in fragment


def _add_person(app, first_name, last_name):
    from app import db
    from app.models.person import Person

    with app.app_context():
        person = Person(first_name=first_name, last_name=last_name, phone="0", weight_kg=70)
        db.session.add(person)
        db.session.commit()
        return person.id


@pytest.mark.parametrize(
    "args",
    [
        [("status_code", "__training_classic__")],
        [("status_code", "__training_aff__")],
        [("status_code", "__training_student_plain__")],
        [("status_code", "__training_all__")],
        [
            ("status_code", "__training_classic__"),
            ("status_code", "__training_aff__"),
            ("status_code", "__training_student_plain__"),
        ],
        [
            ("status_code", "__training_all__"),
            ("status_code", "__training_classic__"),
            ("status_code", "__training_aff_repeat__"),
        ],
    ],
    ids=("classic", "aff", "plain", "all", "combined", "overlapping"),
)
def test_training_summary_visible_in_all_modes(training_app, monkeypatch, args):
    app, fixture = training_app
    context = _context(app, args)
    _assert_training_invariants(context)
    query = urlencode(args)
    client = _admin_client(app)

    html = client.get("/loads/statistics?" + query).get_data(as_text=True)
    top = _html_top(html)
    _assert_summary_text(top, context)
    assert "2026-AFF-Kurs #1" not in top
    if fixture["manual_invoice_id"] in context["filtered_invoice_ids"]:
        assert "2026-AFF-Kurs #1" in html

    for compact in (False, True):
        suffix = "&compact=1" if compact else ""
        pdf_html, document, pdf_bytes = render_statistics_pdf(
            app, monkeypatch, query + suffix,
        )
        assert pdf_bytes.startswith(b"%PDF")
        top = _pdf_top(pdf_html)
        _assert_summary_text(top, context)
        assert "2026-AFF-Kurs #1" not in top
        assert_operational_tiles(document, expected_invoice_count=context["invoice_count"])
        _assert_pdf_page_geometry(document)


def test_training_summary_stays_visible_when_invoice_block_is_collapsed(training_app, monkeypatch):
    app, _fixture = training_app
    args = [
        ("status_code", "__training_classic__"),
        ("status_code", "__training_aff__"),
        ("status_code", "__training_student_plain__"),
        ("collapsed", "invoices"),
        ("compact", "1"),
    ]
    context = _context(app, args)
    _assert_training_invariants(context)
    pdf_html, document, pdf_bytes = render_statistics_pdf(
        app, monkeypatch, urlencode(args),
    )
    assert pdf_bytes.startswith(b"%PDF")
    _assert_summary_text(_pdf_top(pdf_html), context)
    record = _block_record(_block_parser(pdf_html), "invoices")
    assert record["tables"] == record["rows"] == 0
    assert "data-invoice-id=" not in pdf_html
    assert 'data-statistics-summary="training-invoices"' not in pdf_html
    _assert_pdf_page_geometry(document)


def test_zero_priced_jump_and_positive_course_invoice_remain_separate(training_app, monkeypatch):
    app, fixture = training_app
    args = [("status_code", "__training_aff__")]
    before = _context(app, args)
    zero_invoice_id = _add_training_invoice(
        app, fixture["alice_id"], 900, datetime(2026, 3, 1, 12),
        [{"entry_id": fixture["entries"]["aff1_regular"], "amount": "0.00"}],
    )
    context = _context(app, args)
    _assert_training_invariants(context)
    assert context["total_entries"] == before["total_entries"]
    assert context["total_loads"] == before["total_loads"]
    zero_row = next(
        row for row in context["matched_entries"]
        if row["entry_id"] == fixture["entries"]["aff1_regular"]
    )
    assert zero_row["price_gross"] == D("0.00")
    assert context["training_invoice_summary"]["saldo_gross"] == D("100.00")
    assert context["gross_sum_total"] != context["training_invoice_summary"]["saldo_gross"]
    assert zero_invoice_id in context["filtered_invoice_ids"]

    query = urlencode(args)
    client = _admin_client(app)
    html = client.get("/loads/statistics?" + query).get_data(as_text=True)
    top = _html_top(html)
    _assert_summary_text(top, context)
    assert "2026-AFF-Kurs #1" not in top
    assert "2026-AFF-Kurs #1" in html

    for compact in (False, True):
        suffix = "&compact=1" if compact else ""
        pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, query + suffix)
        assert pdf_bytes.startswith(b"%PDF")
        top = _pdf_top(pdf_html)
        _assert_summary_text(top, context)
        assert "2026-AFF-Kurs #1" not in top
        assert "2026-AFF-Kurs #1" in pdf_html
        _assert_pdf_page_geometry(document)


def test_jumpless_ffk_and_refresh_show_zero_operative_but_positive_course_overview(
    training_app, monkeypatch,
):
    app, _fixture = training_app
    person_id = _add_person(app, "Ohne", "Sprung")
    args = [("status_code", "__training_all__"), ("person_id", str(person_id))]
    before = _context(app, args)
    ffk_id = _add_training_invoice(
        app, person_id, 200, datetime(2026, 4, 1, 12),
        [{"source": "manual", "code": "course_ffk", "amount": "230.00"}],
    )
    refresh_id = _add_training_invoice(
        app, person_id, 201, datetime(2026, 4, 2, 12),
        [{"source": "manual", "code": "course_refresh", "amount": "180.00"}],
    )
    context = _context(app, args)
    _assert_training_invariants(context)
    assert context["total_entries"] == before["total_entries"] == 0
    assert context["total_loads"] == before["total_loads"] == 0
    assert context["gross_sum_total"] == D("0.00")
    assert context["net_sum_total"] == context["vat_sum_total"] == D("0.00")
    assert context["total_amount_summary"]["positive_gross"] == D("0.00")
    assert context["total_amount_summary"]["negative_count"] == 0
    assert context["total_amount_summary"]["saldo_gross"] == D("0.00")
    assert context["training_invoice_summary"]["positive_gross"] == D("410.00")
    assert context["training_invoice_summary"]["saldo_gross"] == D("410.00")
    rows = context["related_invoice_rows"] + context["ambiguous_invoice_rows"]
    assert {row["invoice_id"] for row in rows} == {ffk_id, refresh_id}
    assert all(row["entry_ids"] == [] for row in rows)

    query = urlencode(args)
    client = _admin_client(app)
    html = client.get("/loads/statistics?" + query).get_data(as_text=True)
    top = _html_top(html)
    _assert_summary_text(top, context)
    assert "2026-Freifallkurs #200" not in top
    assert "2026-Refresh-Kurs #201" not in top
    assert "2026-Freifallkurs #200" in html
    assert "2026-Refresh-Kurs #201" in html

    for compact in (False, True):
        suffix = "&compact=1" if compact else ""
        pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, query + suffix)
        assert pdf_bytes.startswith(b"%PDF")
        top = _pdf_top(pdf_html)
        _assert_summary_text(top, context)
        assert "2026-Freifallkurs #200" not in top
        assert "2026-Refresh-Kurs #201" not in top
        assert "2026-Freifallkurs #200" in pdf_html
        assert "2026-Refresh-Kurs #201" in pdf_html
        _assert_pdf_page_geometry(document)


def _add_person_invoice_entry(app, person_id, status, amount, sequence, load_number):
    entry_id = _add_training_entry(
        app, person_id, status, datetime(2026, 4, 1, 10),
        load_number=load_number,
    )
    invoice_id = _add_training_invoice(
        app, person_id, sequence, datetime(2026, 4, 2, 12),
        [{"entry_id": entry_id, "amount": str(amount)}],
    )
    return entry_id, invoice_id


@pytest.mark.parametrize("case", ("positive", "negative", "balanced"))
def test_training_summary_positive_negative_and_zero_saldo(
    training_app, monkeypatch, case,
):
    app, _fixture = training_app
    if case == "balanced":
        person_id = _add_person(app, "Ausgeglichen", "Salden")
        _add_person_invoice_entry(
            app, person_id, "Schüler Ek 1", D("20.00"), 210, 810,
        )
        _add_person_invoice_entry(
            app, person_id, "Schüler Ek 2", D("-20.00"), 211, 811,
        )
        expected = (D("20.00"), D("-20.00"), D("0.00"), 2)
    else:
        person_id = _add_person(app, case.capitalize(), "Betrag")
        amount = D("20.00") if case == "positive" else D("-20.00")
        _add_person_invoice_entry(
            app, person_id, "Schüler Ek 1", amount, 212, 812,
        )
        positive = max(amount, D("0.00"))
        negative = min(amount, D("0.00"))
        expected = (positive, negative, amount, 1)

    args = [
        ("status_code", "__training_classic__"),
        ("person_id", str(person_id)),
    ]
    context = _context(app, args)
    _assert_training_invariants(context)
    positive, negative, saldo, entry_count = expected
    summary = context["total_amount_summary"]
    assert context["total_entries"] == entry_count
    assert summary["positive_gross"] == positive
    assert summary["negative_gross"] == negative
    assert summary["saldo_gross"] == saldo == context["gross_sum_total"]
    assert bool(summary["negative_count"]) == (negative != 0)
    assert context["manual_category_summaries"]["total"]["count"] == 0

    query = urlencode(args)
    client = _admin_client(app)
    html = client.get("/loads/statistics?" + query).get_data(as_text=True)
    _assert_summary_text(_html_top(html), context)

    for compact in (False, True):
        suffix = "&compact=1" if compact else ""
        pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, query + suffix)
        assert pdf_bytes.startswith(b"%PDF")
        _assert_summary_text(_pdf_top(pdf_html), context)
        _assert_pdf_page_geometry(document)


def test_training_summary_respects_person_multiselect_without_duplicate_amounts(training_app):
    app, fixture = training_app
    base = [
        ("status_code", "__training_classic__"),
        ("person_id", str(fixture["alice_id"])),
        ("person_id", str(fixture["bob_id"])),
    ]
    repeated = base + [
        ("person_id", str(fixture["alice_id"])),
        ("person_id", str(fixture["alice_id"])),
        ("person_id", str(fixture["bob_id"])),
    ]
    single = _context(app, base)
    multiple = _context(app, repeated)
    _assert_training_invariants(single)
    _assert_training_invariants(multiple)
    assert set(multiple["selected_person_ids"]) == {fixture["alice_id"], fixture["bob_id"]}
    assert len(multiple["selected_person_ids"]) == 2
    keys = (
        "total_loads", "total_entries", "invoice_count", "matched_entries",
        "gross_sum_jumps", "gross_sum_total", "net_sum_total", "vat_sum_total",
        "total_amount_summary", "manual_sum_gross", "training_invoice_summary",
    )
    assert {key: single[key] for key in keys} == {key: multiple[key] for key in keys}

    html = _admin_client(app).get(
        "/loads/statistics?" + urlencode(repeated)
    ).get_data(as_text=True)
    _assert_summary_text(_html_top(html), multiple)
