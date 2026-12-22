"""Vorzeichen- und Saldensummen der Statistik, ausschließlich in Temp-DBs."""
import csv
import io
from datetime import date, datetime, timedelta
from decimal import Decimal
from html.parser import HTMLParser
from urllib.parse import urlencode

import pytest

from statistics_pdf_helpers import render_statistics_pdf
from test_statistics_collapsible_pdf import collapsible_app, _seed_collapse_data
from test_statistics_pdf_invoice_kpis import kpi_app, _seed_kpi_data
from test_statistics_training_filters import (
    ALL_TRAINING_KEYS,
    _add_training_entry,
    _add_training_invoice,
    _admin_client,
    _context,
    training_app,
)

D = Decimal
ZERO = D("0.00")


def _money_text(value):
    return f"{D(str(value)):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".") + " €"


def _amount_row(invoice_id, gross, *, net=None, vat="0.00"):
    gross = D(str(gross))
    net = D(str(gross if net is None else net))
    vat = D(str(vat))
    return {
        "invoice_id": invoice_id,
        "net": net, "vat": vat, "gross": gross,
        "price_net": net, "price_vat": vat, "price_gross": gross,
    }


def _invoice_summary(rows):
    from app.routes.load import _build_statistics_amount_summary

    return _build_statistics_amount_summary(
        rows, net_key="net", vat_key="vat", gross_key="gross", unique_key="invoice_id",
    )


def _position_summary(rows):
    from app.routes.load import _build_statistics_amount_summary

    return _build_statistics_amount_summary(
        rows, net_key="price_net", vat_key="price_vat", gross_key="price_gross",
    )


def _assert_amounts(summary, prefix, *, net, vat, gross):
    assert summary[f"{prefix}_net"] == D(str(net))
    assert summary[f"{prefix}_vat"] == D(str(vat))
    assert summary[f"{prefix}_gross"] == D(str(gross))


def _assert_zero_summary(summary):
    assert summary["count"] == 0
    for prefix in ("positive", "negative", "saldo"):
        _assert_amounts(summary, prefix, net=0, vat=0, gross=0)


class _SummaryParser(HTMLParser):
    """Liest nur die eigens markierten Summenzeilen aus HTML und PDF-HTML."""

    def __init__(self):
        super().__init__()
        self.summaries = {}
        self._summary_id = None
        self._summary_tag = None
        self._row = None
        self._field = None
        self._parts = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        summary_id = attributes.get("data-statistics-summary")
        if summary_id and self._summary_id is None:
            self._summary_id = summary_id
            self._summary_tag = tag
            self.summaries[summary_id] = {}
            return
        row = attributes.get("data-summary-row")
        if row and self._summary_id:
            self._row = row
            self.summaries[self._summary_id][row] = {}
            return
        field = attributes.get("data-summary-value")
        if field and self._row:
            self._field = field
            self._parts = []

    def handle_data(self, data):
        if self._field:
            self._parts.append(data)

    def handle_endtag(self, tag):
        if self._field and tag in ("td", "th"):
            value = " ".join("".join(self._parts).split())
            self.summaries[self._summary_id][self._row][self._field] = value
            self._field = None
            self._parts = []
        if self._row and tag == "tr":
            self._row = None
        if self._summary_id and tag == self._summary_tag:
            self._summary_id = None
            self._summary_tag = None


def _summaries(html):
    parser = _SummaryParser()
    parser.feed(html)
    return parser.summaries


def _expected_rows(summary):
    if not summary["count"]:
        return {}
    return {
        prefix: {
            field: _money_text(summary[f"{prefix}_{field}"])
            for field in ("net", "vat", "gross")
        }
        for prefix in ("positive", "negative", "saldo")
        if prefix == "saldo" or summary[f"{prefix}_count"]
    }


def _assert_summary_document(document, summary_id):
    matches = []
    seen_elements = set()
    for page_index, page in enumerate(document.pages):
        for box in page._page_box.descendants():
            element = getattr(box, "element", None)
            if (
                element is not None
                and element.get("data-statistics-summary") == summary_id
                and id(element) not in seen_elements
            ):
                seen_elements.add(id(element))
                matches.append((page_index, box, page))
            text = getattr(box, "text", None)
            if text and text.strip():
                assert box.position_x >= -1, text
                assert box.position_y >= -1, text
                assert box.position_x + box.width <= page.width + 1, text
                assert box.position_y + box.height <= page.height + 1, text
    assert len(matches) == 1, (summary_id, len(matches))


def _xlsx_signature(data):
    from openpyxl import load_workbook

    workbook = load_workbook(io.BytesIO(data), data_only=False)
    return [
        (
            sheet.title,
            tuple(
                tuple((cell.value, cell.number_format) for cell in row)
                for row in sheet.iter_rows()
            ),
        )
        for sheet in workbook.worksheets
    ]


def test_position_summary_separates_signs_and_keeps_zero_out_of_sums():
    rows = [
        _amount_row(1, "100.00", net="80.00", vat="20.00"),
        _amount_row(2, "-30.00", net="-25.00", vat="-5.00"),
        _amount_row(3, "0.00"),
    ]
    summary = _position_summary(rows)
    assert summary["count"] == 3
    assert summary["positive_count"] == 1
    assert summary["negative_count"] == 1
    assert summary["zero_count"] == 1
    _assert_amounts(summary, "positive", net="80.00", vat="20.00", gross="100.00")
    _assert_amounts(summary, "negative", net="-25.00", vat="-5.00", gross="-30.00")
    _assert_amounts(summary, "saldo", net="55.00", vat="15.00", gross="70.00")


def test_invoice_summary_deduplicates_ids_and_uses_full_invoice_gross():
    rows = [
        _amount_row(1, "100.00"),
        _amount_row(1, "999.00"),
        _amount_row(2, "-20.00"),
        _amount_row(3, "0.00"),
        _amount_row(4, "50.00"),  # Positionen +80/-30, vollständiges Rechnungsbrutto +50.
    ]
    summary = _invoice_summary(rows)
    assert summary["count"] == 4
    assert summary["positive_count"] == 2
    assert summary["negative_count"] == 1
    assert summary["zero_count"] == 1
    _assert_amounts(summary, "positive", net="150.00", vat=0, gross="150.00")
    _assert_amounts(summary, "negative", net="-20.00", vat=0, gross="-20.00")
    _assert_amounts(summary, "saldo", net="130.00", vat=0, gross="130.00")


def test_training_summary_counts_overlap_only_as_ambiguous_once():
    from app.routes.load import _build_training_invoice_amount_summaries

    related = [_amount_row(1, "10.00"), _amount_row(1, "10.00")]
    ambiguous = [_amount_row(1, "10.00"), _amount_row(2, "-5.00")]
    total, ambiguous_summary = _build_training_invoice_amount_summaries(related, ambiguous)
    assert total["count"] == 2
    assert ambiguous_summary["count"] == 2
    _assert_amounts(total, "positive", net="10.00", vat=0, gross="10.00")
    _assert_amounts(total, "negative", net="-5.00", vat=0, gross="-5.00")
    _assert_amounts(total, "saldo", net="5.00", vat=0, gross="5.00")
    assert ambiguous_summary == total


def test_extra_summary_uses_displayed_values_and_empty_summary_is_zero():
    summary = _invoice_summary([
        _amount_row(1, "20.00", net="18.00", vat="2.00"),
        _amount_row(2, "-5.00", net="-4.00", vat="-1.00"),
        _amount_row(3, "0.00"),
    ])
    _assert_amounts(summary, "positive", net="18.00", vat="2.00", gross="20.00")
    _assert_amounts(summary, "negative", net="-4.00", vat="-1.00", gross="-5.00")
    _assert_amounts(summary, "saldo", net="14.00", vat="1.00", gross="15.00")
    _assert_zero_summary(_position_summary([]))


def _seed_tandem_reference(app, fixture):
    """47 synthetische 1:1-Fälle exakt auf die dokumentierten Referenzsummen."""
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.billing_config import BillingPrice
    from app.models.flugplatz import Flugplatz
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person
    from app.models.status_definition import StatusDefinition

    with app.app_context():
        person = Person(
            first_name="Tandem", last_name="Referenz", phone="47", weight_kg=80,
            is_tandem_guest=True,
        )
        db.session.add(person)
        db.session.flush()
        for code, sort_order in (("G-TD", 70), ("G-TD-Video", 71)):
            db.session.add(StatusDefinition(
                code=code, label=code, sort_order=sort_order,
                vat_rate=D("19.00"), is_active=True,
                valid_from=datetime(2020, 1, 1),
            ))
            db.session.add(BillingPrice(
                period_id=fixture["period_id"], status_code=code, height_m=3000,
                price_eur=D("258.30"), ku_credit_payout_basis="gross",
            ))
        load = Load(
            load_number=990047, status="completed", height_m=3000,
            actual_time=datetime(2026, 3, 1, 10),
            airfield_id=Flugplatz.query.first().id,
            aircraft_id=Aircraft.query.first().id,
            pricing_model_id=fixture["period_id"],
        )
        db.session.add(load)
        db.session.flush()
        for index in range(1, 48):
            status = "G-TD" if index <= 27 else "G-TD-Video"
            entry = LoadEntry(
                load_id=load.id, person_id=person.id, seat=index,
                status_code=status, height_m=3000, gear_rental=False,
            )
            db.session.add(entry)
            db.session.flush()
            gross = D("258.30") if index < 47 else D("258.20")
            net = D("217.00") if index < 47 else D("219.49")
            vat = gross - net
            invoice = Invoice(
                person_id=person.id, stage="final", service_date=date(2026, 3, 1),
                created_at=datetime(2026, 3, 2, 12) + timedelta(minutes=index),
                invoice_year=2026, seq_number=5000 + index,
                total_amount=gross, payment_state="open", is_paid=False,
            )
            db.session.add(invoice)
            db.session.flush()
            db.session.add(InvoiceItem(
                invoice_id=invoice.id, load_entry_id=entry.id, item_source="load",
                amount=gross, net_amount=net, vat_amount=vat, vat_rate=D("19.00"),
                quantity=D("1"), unit_price_gross=gross,
                description=f"Tandemreferenz {index}",
            ))
        db.session.commit()


def test_tandem_reference_html_pdf_and_exports(training_app, monkeypatch):
    app, fixture = training_app
    _seed_tandem_reference(app, fixture)
    args = [
        ("status_code", "G-TD"), ("status_code", "G-TD-Video"),
        ("show_net", "1"), ("show_vat", "1"), ("show_gross", "1"),
    ]
    context = _context(app, args)
    assert len(context["matched_entries"]) == 47
    assert context["invoice_count"] == len(context["invoice_overview_rows"]) == 47
    for key in ("positions_summary", "invoice_overview_summary"):
        summary = context[key]
        assert summary["count"] == summary["positive_count"] == 47
        assert summary["negative_count"] == summary["zero_count"] == 0
        _assert_amounts(summary, "positive", net="10201.49", vat="1938.51", gross="12140.00")
        _assert_amounts(summary, "negative", net=0, vat=0, gross=0)
        _assert_amounts(summary, "saldo", net="10201.49", vat="1938.51", gross="12140.00")
    assert context["gross_sum_jumps"] == D("12140.00")
    assert context["net_sum_jumps"] == D("10201.49")
    assert context["vat_sum_jumps"] == D("1938.51")
    assert context["gross_sum_total"] == (
        context["gross_sum_jumps"] + context["extra_rental_sum_gross"]
        + context["extra_orga_sum_gross"] + context["manual_sum_gross"]
    )

    query = urlencode(args)
    client = _admin_client(app)
    csv_before = client.get("/loads/statistics/export.csv?" + query)
    xlsx_before = client.get("/loads/statistics/export.xlsx?" + query)
    assert csv_before.status_code == xlsx_before.status_code == 200
    html_response = client.get("/loads/statistics?" + query)
    assert html_response.status_code == 200
    html_text = html_response.get_data(as_text=True)
    html_summaries = _summaries(html_text)
    expected = {
        "positive": {"net": "10.201,49 €", "vat": "1.938,51 €", "gross": "12.140,00 €"},
        "saldo": {"net": "10.201,49 €", "vat": "1.938,51 €", "gross": "12.140,00 €"},
    }
    for summary_id in ("positions", "general-invoices"):
        assert html_summaries[summary_id] == expected
        assert "negative" not in html_summaries[summary_id]
        assert html_text.count(f'data-statistics-summary="{summary_id}"') == 1

    for compact in (False, True):
        suffix = "&compact=1" if compact else ""
        pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, query + suffix)
        assert pdf_bytes.startswith(b"%PDF")
        assert "<tfoot" not in pdf_html
        pdf_summaries = _summaries(pdf_html)
        for summary_id in ("positions", "general-invoices"):
            assert pdf_summaries[summary_id] == expected == html_summaries[summary_id]
            assert "negative" not in pdf_summaries[summary_id]
            assert pdf_html.count(f'data-statistics-summary="{summary_id}"') == 1
            _assert_summary_document(document, summary_id)

    csv_after = client.get("/loads/statistics/export.csv?" + query)
    xlsx_after = client.get("/loads/statistics/export.xlsx?" + query)
    assert csv_after.data == csv_before.data
    assert _xlsx_signature(xlsx_after.data) == _xlsx_signature(xlsx_before.data)
    assert "Positive Rechnungsbeträge" not in csv_after.get_data(as_text=True)


def test_membership_and_outside_invoice_position_remain_distinct(kpi_app, monkeypatch):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load_entry import LoadEntry
    from app.models.person import Person
    import app.routes.load as load_routes

    app = kpi_app
    with app.app_context():
        _seed_kpi_data(db)
        anna = Person.query.filter_by(first_name="Anna").one()
        bernd = Person.query.filter_by(first_name="Bernd").one()
        anna_invoice = Invoice.query.filter_by(seq_number=1).one()
        membership_invoice = Invoice.query.filter_by(seq_number=4).one()
        membership_invoice.document_type = "membership"
        membership_invoice.membership_year = 2027
        bernd_entry = LoadEntry.query.filter_by(person_id=bernd.id).one()
        anna_invoice.total_amount = D("160.00")
        db.session.add(InvoiceItem(
            invoice_id=anna_invoice.id, load_entry_id=bernd_entry.id, item_source="load",
            amount=D("40.00"), net_amount=D("40.00"), vat_amount=ZERO, vat_rate=ZERO,
            quantity=D("1"), unit_price_gross=D("40.00"),
            description="Position außerhalb des Personenfilters",
        ))
        db.session.commit()
        anna_id = anna.id

    args = [("person_id", str(anna_id)), ("show_net", "1"), ("show_vat", "1")]
    context = _context(app, args)
    assert context["total_entries"] == 1
    assert len(context["matched_entries"]) == 2
    assert context["manual_item_count"] == 1
    assert not context["manual_invoice_rows"][0]["entry_id"]
    assert context["positions_summary"]["count"] == 2
    _assert_amounts(context["positions_summary"], "saldo", net="220.00", vat=0, gross="220.00")
    assert context["invoice_overview_summary"]["count"] == 2
    _assert_amounts(context["invoice_overview_summary"], "saldo", net="260.00", vat=0, gross="260.00")
    assert context["gross_sum_jumps"] == D("120.00")
    assert context["manual_sum_gross"] == D("100.00")
    assert context["gross_sum_total"] == D("250.00")  # 120 Sprung + 30 Orga + 100 Beitrag.

    query = urlencode(args)
    client = _admin_client(app)
    html_text = client.get("/loads/statistics?" + query).get_data(as_text=True)
    captured = {}

    def fake_pdf(html, **_kwargs):
        captured["html"] = html
        return b"%PDF-1.4 test", None

    monkeypatch.setattr(load_routes, "generate_pdf_from_html", fake_pdf)
    assert client.get("/loads/statistics/report.pdf?" + query).status_code == 200
    html_summaries = _summaries(html_text)
    pdf_summaries = _summaries(captured["html"])
    for summary_id, context_key in (
        ("positions", "positions_summary"),
        ("general-invoices", "invoice_overview_summary"),
    ):
        expected = _expected_rows(context[context_key])
        assert html_summaries[summary_id] == expected
        assert pdf_summaries[summary_id] == expected
    assert "vollständige Belege" in html_text
    assert "nicht zwingend der gefilterten Positionssumme" in html_text


def test_mixed_sign_invoice_and_zero_invoice_use_document_gross(kpi_app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    app = kpi_app
    with app.app_context():
        _seed_kpi_data(db)
        anna = Person.query.filter_by(first_name="Anna").one()
        bernd = Person.query.filter_by(first_name="Bernd").one()
        mixed_invoice = Invoice.query.filter_by(seq_number=1).one()
        bernd_entry = LoadEntry.query.filter_by(person_id=bernd.id).one()
        mixed_invoice.total_amount = D("90.00")  # +120 und -30, voller Beleg also positiv.
        db.session.add(InvoiceItem(
            invoice_id=mixed_invoice.id, load_entry_id=bernd_entry.id, item_source="load",
            amount=D("-30.00"), net_amount=D("-30.00"), vat_amount=ZERO, vat_rate=ZERO,
            quantity=D("1"), unit_price_gross=D("-30.00"),
            description="Negative Position außerhalb des Filters",
        ))
        zero_invoice = Invoice(
            person_id=anna.id, stage="final", service_date=date(2026, 6, 1),
            invoice_year=2026, seq_number=5, total_amount=ZERO,
            manual_title="Nullrechnung", payment_state="open", is_paid=False,
        )
        db.session.add(zero_invoice)
        db.session.flush()
        db.session.add(InvoiceItem(
            invoice_id=zero_invoice.id, load_entry_id=None, item_source="manual",
            manual_position_code="manual", amount=ZERO, net_amount=ZERO,
            vat_amount=ZERO, vat_rate=ZERO, quantity=D("1"), unit_price_gross=ZERO,
            description="Sichtbare Nullrechnung",
        ))
        db.session.commit()
        anna_id = anna.id
        mixed_id = mixed_invoice.id
        zero_id = zero_invoice.id

    args = [("person_id", str(anna_id)), ("show_net", "1"), ("show_vat", "1")]
    context = _context(app, args)
    assert context["invoice_count"] == len(context["invoice_overview_rows"]) == 3
    positions = context["positions_summary"]
    assert positions["count"] == 3
    assert positions["positive_count"] == 2
    assert positions["zero_count"] == 1
    _assert_amounts(positions, "positive", net="220.00", vat=0, gross="220.00")
    _assert_amounts(positions, "negative", net=0, vat=0, gross=0)
    _assert_amounts(positions, "saldo", net="220.00", vat=0, gross="220.00")

    invoices = context["invoice_overview_summary"]
    assert invoices["count"] == 3
    assert invoices["positive_count"] == 2
    assert invoices["negative_count"] == 0
    assert invoices["zero_count"] == 1
    _assert_amounts(invoices, "positive", net="190.00", vat=0, gross="190.00")
    _assert_amounts(invoices, "negative", net=0, vat=0, gross=0)
    _assert_amounts(invoices, "saldo", net="190.00", vat=0, gross="190.00")
    assert context["gross_sum_total"] == D("250.00")
    total = context["total_amount_summary"]
    assert total["count"] == 4
    assert (total["positive_count"], total["negative_count"], total["zero_count"]) == (3, 0, 1)
    assert total["positive_gross"] == D("250.00")
    assert total["negative_gross"] == ZERO
    assert total["saldo_gross"] == context["gross_sum_total"]
    assert total["saldo_net"] == context["net_sum_total"]
    assert total["saldo_vat"] == context["vat_sum_total"]
    assert total["saldo_gross"] != invoices["saldo_gross"]
    mixed_row = next(row for row in context["invoice_overview_rows"] if row["invoice_id"] == mixed_id)
    zero_row = next(row for row in context["invoice_overview_rows"] if row["invoice_id"] == zero_id)
    assert mixed_row["gross"] == D("90.00")
    assert mixed_row["coverage_note"]
    assert zero_row["gross"] == ZERO

    html_text = _admin_client(app).get(
        "/loads/statistics?" + urlencode(args)
    ).get_data(as_text=True)
    assert html_text.count("data-statistics-total-sign=") == 2 + bool(total["negative_count"])
    assert "Positive Beträge" in html_text
    if total["negative_count"]:
        assert 'data-statistics-total-sign="negative"' in html_text
    else:
        assert 'data-statistics-total-sign="negative"' not in html_text
    assert "Gesamtsaldo (Brutto)" in html_text
    assert html_text.count(f'data-invoice-id="{zero_id}"') == 1
    summaries = _summaries(html_text)
    assert summaries["positions"] == _expected_rows(positions)
    assert summaries["general-invoices"] == _expected_rows(invoices)


def _assert_context_summaries_match_displayed_rows(context):
    position_rows = context["matched_entries"]
    positions = context["positions_summary"]
    assert positions["count"] == len(position_rows)
    assert positions["zero_count"] == sum(
        D(str(row["price_gross"])) == 0 for row in position_rows
    )
    for field in ("net", "vat", "gross"):
        expected = sum(
            (D(str(row[f"price_{field}"])) for row in position_rows
             if D(str(row["price_gross"])) != 0),
            ZERO,
        )
        assert positions[f"saldo_{field}"] == expected
        assert positions[f"positive_{field}"] + positions[f"negative_{field}"] == expected

    displayed = {}
    for row in context["ambiguous_invoice_rows"] + context["related_invoice_rows"]:
        displayed.setdefault(str(row["invoice_id"]), row)
    training = context["training_invoice_summary"]
    assert training["count"] == len(displayed)
    for field in ("net", "vat", "gross"):
        expected = sum(
            (D(str(row[field])) for row in displayed.values() if D(str(row["gross"])) != 0),
            ZERO,
        )
        assert training[f"saldo_{field}"] == expected
        assert training[f"positive_{field}"] + training[f"negative_{field}"] == expected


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
            ("status_code", "Schüler Ek 1"),
            ("status_code", "__training_aff_repeat__"),
        ],
    ],
    ids=("classic", "aff", "plain", "all", "combined", "overlapping"),
)
def test_training_filter_variants_keep_selection_and_summary_basis(training_app, args):
    app, _fixture = training_app
    context = _context(app, args)
    assert context["training_mode"] is True
    assert context["manual_item_count"] == 0
    _assert_context_summaries_match_displayed_rows(context)


def test_repeated_person_airfield_and_aircraft_filters_keep_summary_basis(training_app):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.load import Load

    app, fixture = training_app
    with app.app_context():
        first_aircraft = Aircraft.query.first()
        second_aircraft = Aircraft(
            type="Zweitflugzeug", registration="D-TRAIN2", seats=8,
            default_height=3000, active=True,
        )
        db.session.add(second_aircraft)
        db.session.flush()
        Load.query.filter_by(load_number=3).one().aircraft_id = second_aircraft.id
        db.session.commit()
        aircraft_ids = (first_aircraft.id, second_aircraft.id)

    args = [
        ("status_code", "__training_all__"),
        ("airfield_id", str(fixture["nord_id"])),
        ("airfield_id", str(fixture["sued_id"])),
        ("airfield_id", str(fixture["nord_id"])),
        ("aircraft_id", str(aircraft_ids[0])),
        ("aircraft_id", str(aircraft_ids[1])),
        ("aircraft_id", str(aircraft_ids[0])),
        ("person_id", str(fixture["alice_id"])),
        ("person_id", str(fixture["bob_id"])),
        ("person_id", str(fixture["alice_id"])),
    ]
    context = _context(app, args)
    actual_ids = {row["entry_id"] for row in context["matched_entries"]}
    expected_ids = {fixture["entries"][key] for key in ALL_TRAINING_KEYS}
    assert actual_ids == expected_ids
    assert len(actual_ids) == context["total_entries"] == len(ALL_TRAINING_KEYS)
    assert context["total_loads"] == 3
    _assert_context_summaries_match_displayed_rows(context)


def test_course_with_open_jumps_zero_jump_and_deposit(training_app, monkeypatch):
    import app.routes.load as load_routes

    app, fixture = training_app
    bob = fixture["bob_id"]
    normal_id = fixture["entries"]["normal_south"]
    ek2_id = fixture["entries"]["ek2_south"]
    direct_id = _add_training_invoice(app, bob, 200, datetime(2026, 3, 1, 12), [
        {"entry_id": normal_id, "amount": "59.00"},
        {"entry_id": ek2_id, "amount": "0.00"},
        {"entry_id": normal_id, "amount": "30.00"},
    ])
    full_id = _add_training_invoice(app, bob, 201, datetime(2026, 1, 10, 12), [
        {"source": "manual", "code": "course_ek2", "amount": "290.00"},
    ])
    deposit_id = _add_training_invoice(app, bob, 202, datetime(2026, 1, 11, 12), [
        {"source": "manual", "code": "course_ek2_deposit", "amount": "100.00"},
    ])
    _add_training_entry(app, bob, "Schüler Ek 2", datetime(2026, 3, 15, 10), load_number=903)
    args = [
        ("status_code", "__training_classic__"), ("person_id", str(bob)),
        ("from", "2026-02-01"), ("to", "2026-02-28"),
        ("show_net", "1"), ("show_vat", "1"),
    ]
    context = _context(app, args)
    assert {row["invoice_id"] for row in context["related_invoice_rows"]} == {
        direct_id, full_id, deposit_id,
    }
    assert context["positions_summary"]["count"] == 1
    assert context["positions_summary"]["zero_count"] == 1
    _assert_amounts(context["positions_summary"], "saldo", net=0, vat=0, gross=0)
    assert context["training_invoice_summary"]["count"] == 3
    _assert_amounts(context["training_invoice_summary"], "saldo", net="479.00", vat=0, gross="479.00")
    deposit = next(row for row in context["related_invoice_rows"] if row["invoice_id"] == deposit_id)
    full = next(row for row in context["related_invoice_rows"] if row["invoice_id"] == full_id)
    assert deposit["invoice_kind"] == "Anzahlung Einweisungskurs 2"
    assert full["coverage_note"]

    query = urlencode(args)
    client = _admin_client(app)
    html_text = client.get("/loads/statistics?" + query).get_data(as_text=True)
    captured = {}

    def fake_pdf(html, **_kwargs):
        captured["html"] = html
        return b"%PDF-1.4 test", None

    monkeypatch.setattr(load_routes, "generate_pdf_from_html", fake_pdf)
    assert client.get("/loads/statistics/report.pdf?" + query).status_code == 200
    expected = _expected_rows(context["training_invoice_summary"])
    assert _summaries(html_text)["training-invoices"] == expected
    assert _summaries(captured["html"])["training-invoices"] == expected
    assert "training-invoices-ambiguous" not in html_text
    assert "Anzahlung" in html_text
    assert "Mehrdeutige Zuordnungen und Anzahlungen sind gesondert zu beachten." in html_text


def _seed_ambiguous_negative(app, fixture):
    bob = fixture["bob_id"]
    direct_id = _add_training_invoice(
        app, bob, 210, datetime(2026, 2, 1, 12),
        [{"entry_id": fixture["entries"]["ek2_south"], "amount": "20.00"}],
    )
    positive_id = _add_training_invoice(app, bob, 211, datetime(2026, 1, 10, 12), [
        {"source": "manual", "code": "course_ek2", "amount": "290.00"},
    ])
    negative_id = _add_training_invoice(app, bob, 212, datetime(2026, 1, 11, 12), [
        {"source": "manual", "code": "course_ek2", "amount": "-50.00"},
    ])
    return direct_id, positive_id, negative_id


def test_ambiguous_negative_training_html_pdf_collapse_and_csv(training_app, monkeypatch):
    app, fixture = training_app
    direct_id, positive_id, negative_id = _seed_ambiguous_negative(app, fixture)
    args = [
        ("status_code", "__training_classic__"), ("person_id", str(fixture["bob_id"])),
        ("show_net", "1"), ("show_vat", "1"), ("show_gross", "1"),
    ]
    context = _context(app, args)
    assert {row["invoice_id"] for row in context["related_invoice_rows"]} == {direct_id}
    assert {row["invoice_id"] for row in context["ambiguous_invoice_rows"]} == {
        positive_id, negative_id,
    }
    assert context["training_invoice_summary"]["count"] == 3
    _assert_amounts(context["training_invoice_summary"], "positive", net="310.00", vat=0, gross="310.00")
    _assert_amounts(context["training_invoice_summary"], "negative", net="-50.00", vat=0, gross="-50.00")
    _assert_amounts(context["training_invoice_summary"], "saldo", net="260.00", vat=0, gross="260.00")
    ambiguous = context["training_ambiguous_invoice_summary"]
    assert ambiguous["count"] == 2
    _assert_amounts(ambiguous, "positive", net="290.00", vat=0, gross="290.00")
    _assert_amounts(ambiguous, "negative", net="-50.00", vat=0, gross="-50.00")
    _assert_amounts(ambiguous, "saldo", net="240.00", vat=0, gross="240.00")
    _assert_amounts(context["positions_summary"], "saldo", net="20.00", vat=0, gross="20.00")

    query = urlencode(args)
    client = _admin_client(app)
    html_text = client.get("/loads/statistics?" + query).get_data(as_text=True)
    html_summaries = _summaries(html_text)
    expected_total = _expected_rows(context["training_invoice_summary"])
    expected_ambiguous = _expected_rows(ambiguous)
    assert html_summaries["training-invoices"] == expected_total
    assert html_summaries["training-invoices-ambiguous"] == expected_ambiguous
    assert "bereits im Saldo enthalten" in html_text
    assert "Die Rechnungssummen können von den Sprungsummen abweichen" in html_text

    for compact in (False, True):
        suffix = "&compact=1" if compact else ""
        pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, query + suffix)
        assert pdf_bytes.startswith(b"%PDF")
        assert "<tfoot" not in pdf_html
        pdf_summaries = _summaries(pdf_html)
        assert pdf_summaries["training-invoices"] == expected_total == html_summaries["training-invoices"]
        assert pdf_summaries["training-invoices-ambiguous"] == expected_ambiguous
        for summary_id in ("training-invoices", "training-invoices-ambiguous"):
            assert pdf_html.count(f'data-statistics-summary="{summary_id}"') == 1
            _assert_summary_document(document, summary_id)

    from test_statistics_multiselect import _block_parser, _block_record

    collapsed_query = urlencode(args + [
        ("compact", "1"), ("collapsed", "positions"), ("collapsed", "invoices"),
    ])
    collapsed_html, document, _ = render_statistics_pdf(app, monkeypatch, collapsed_query)
    assert 'data-statistics-summary="positions"' not in collapsed_html
    assert 'data-statistics-summary="training-invoices"' not in collapsed_html
    assert 'data-statistics-summary="training-invoices-ambiguous"' not in collapsed_html
    parser = _block_parser(collapsed_html)
    assert _block_record(parser, "positions")["tables"] == 0
    assert _block_record(parser, "invoices")["tables"] == 0

    csv_response = client.get("/loads/statistics/export.csv?" + query)
    csv_text = csv_response.data.decode("utf-8-sig")
    rows = list(csv.DictReader(io.StringIO(csv_text), delimiter=";"))
    assert len([row for row in rows if row["Zeilentyp"] == "related_invoice"]) == 1
    assert len([row for row in rows if row["Zeilentyp"] == "ambiguous_invoice"]) == 2
    assert "Positive Rechnungsbeträge" not in csv_text
    assert "Rechnungssaldo" not in csv_text


def test_multiple_invoices_per_entry_and_unbilled_jump(training_app):
    app, fixture = training_app
    bob = fixture["bob_id"]
    normal_id = fixture["entries"]["normal_south"]
    first_id = _add_training_invoice(app, bob, 220, datetime(2026, 3, 1, 12), [
        {"entry_id": normal_id, "amount": "59.00"},
    ])
    second_id = _add_training_invoice(app, bob, 221, datetime(2026, 4, 1, 12), [
        {"entry_id": normal_id, "amount": "-20.00"},
    ])
    draft_id = _add_training_invoice(app, bob, 222, datetime(2026, 4, 2, 12), [
        {"entry_id": normal_id, "amount": "999.00"},
    ], stage="draft")
    deleted_id = _add_training_invoice(app, bob, 223, datetime(2026, 4, 3, 12), [
        {"entry_id": normal_id, "amount": "999.00"},
    ], deleted=True)
    april_id = _add_training_entry(
        app, bob, "Schüler", datetime(2026, 4, 15, 10), load_number=904,
    )
    args = [("status_code", "__training_student_plain__"), ("person_id", str(bob))]
    context = _context(app, args)
    assert {row["entry_id"] for row in context["matched_entries"]} == {normal_id, april_id}
    assert {row["invoice_id"] for row in context["related_invoice_rows"]} == {first_id, second_id}
    assert draft_id not in context["filtered_invoice_ids"]
    assert deleted_id not in context["filtered_invoice_ids"]
    positions = context["positions_summary"]
    assert positions["count"] == 2
    _assert_amounts(positions, "positive", net="10.00", vat=0, gross="10.00")
    _assert_amounts(positions, "negative", net="-20.00", vat=0, gross="-20.00")
    _assert_amounts(positions, "saldo", net="-10.00", vat=0, gross="-10.00")
    training = context["training_invoice_summary"]
    assert training["count"] == 2
    _assert_amounts(training, "positive", net="59.00", vat=0, gross="59.00")
    _assert_amounts(training, "negative", net="-20.00", vat=0, gross="-20.00")
    _assert_amounts(training, "saldo", net="39.00", vat=0, gross="39.00")

    april = _context(app, args + [("from", "2026-04-01"), ("to", "2026-04-30")])
    assert [row["entry_id"] for row in april["matched_entries"]] == [april_id]
    assert april["related_invoice_rows"] == []
    _assert_amounts(april["positions_summary"], "saldo", net="10.00", vat=0, gross="10.00")
    _assert_zero_summary(april["training_invoice_summary"])


def test_course_without_jumps_follows_existing_selection_and_empty_results(training_app):
    from app import db
    from app.models.person import Person

    app, _fixture = training_app
    with app.app_context():
        person = Person(first_name="Ohne", last_name="Sprung", phone="0", weight_kg=70)
        db.session.add(person)
        db.session.commit()
        person_id = person.id
    _add_training_invoice(app, person_id, 230, datetime(2026, 1, 10, 12), [
        {"source": "manual", "code": "course_ek2", "amount": "500.00"},
    ])

    training = _context(app, [
        ("status_code", "__training_classic__"), ("person_id", str(person_id)),
    ])
    assert training["matched_entries"] == []
    assert training["related_invoice_rows"] == []
    assert training["ambiguous_invoice_rows"] == []
    assert training["invoice_count"] == 0
    _assert_zero_summary(training["positions_summary"])
    _assert_zero_summary(training["training_invoice_summary"])

    # Dieselbe Kursrechnung bleibt im allgemeinen Finanzscope sichtbar, wird aber
    # nicht künstlich zu einem Ausbildungssprung oder einer Trainingsrechnung.
    general = _context(app, [("person_id", str(person_id))])
    assert general["total_entries"] == 0
    assert general["manual_item_count"] == 1
    _assert_amounts(general["positions_summary"], "saldo", net="500.00", vat=0, gross="500.00")
    _assert_amounts(general["invoice_overview_summary"], "saldo", net="500.00", vat=0, gross="500.00")

    empty_args = [("person_id", "999999"), ("show_net", "1"), ("show_vat", "1")]
    empty = _context(app, empty_args)
    assert empty["matched_entries"] == []
    assert empty["invoice_overview_rows"] == []
    _assert_zero_summary(empty["positions_summary"])
    _assert_zero_summary(empty["invoice_overview_summary"])
    html_text = _admin_client(app).get(
        "/loads/statistics?" + urlencode(empty_args)
    ).get_data(as_text=True)
    summaries = _summaries(html_text)
    assert "positions" not in summaries
    assert "general-invoices" not in summaries


def test_extra_summaries_match_existing_totals_in_html_and_pdf(collapsible_app, monkeypatch):
    app = collapsible_app
    _seed_collapse_data(app)
    args = [("show_net", "1"), ("show_vat", "1"), ("show_gross", "1")]
    context = _context(app, args)
    for key in ("rental", "orga"):
        summary = context[f"extra_{key}_summary"]
        assert summary["count"] == len(context[f"extra_{key}_items"])
        assert summary["negative_count"] == summary["zero_count"] == 0
        for field in ("net", "vat", "gross"):
            assert summary[f"saldo_{field}"] == context[f"extra_{key}_sum_{field}"]
            assert summary[f"positive_{field}"] == summary[f"saldo_{field}"]
            assert summary[f"negative_{field}"] == ZERO
    assert context["gross_sum_total"] == (
        context["gross_sum_jumps"] + context["extra_rental_sum_gross"]
        + context["extra_orga_sum_gross"] + context["manual_sum_gross"]
    )

    query = urlencode(args)
    html_text = _admin_client(app).get("/loads/statistics?" + query).get_data(as_text=True)
    html_summaries = _summaries(html_text)
    summary_context = {
        "positions": "positions_summary",
        "general-invoices": "invoice_overview_summary",
        "rental": "extra_rental_summary",
        "orga": "extra_orga_summary",
    }
    for summary_id, context_key in summary_context.items():
        assert html_summaries[summary_id] == _expected_rows(context[context_key])

    for compact in (False, True):
        suffix = "&compact=1" if compact else ""
        pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, query + suffix)
        assert pdf_bytes.startswith(b"%PDF")
        assert "<tfoot" not in pdf_html
        pdf_summaries = _summaries(pdf_html)
        for summary_id, context_key in summary_context.items():
            expected = _expected_rows(context[context_key])
            assert pdf_summaries[summary_id] == expected == html_summaries[summary_id]
            assert pdf_html.count(f'data-statistics-summary="{summary_id}"') == 1
            _assert_summary_document(document, summary_id)
