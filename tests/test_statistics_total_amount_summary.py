"""Positionsweise Vorzeichen der oberen Statistik-Gesamtsumme (Temp-DB)."""
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlencode
from html.parser import HTMLParser

import pytest

from statistics_pdf_helpers import assert_operational_tiles, render_statistics_pdf
from test_statistics_collapsible_pdf import collapsible_app, _seed_collapse_data
from test_statistics_invoice_labels import (
    EXPECTED_EXPORT_COLUMNS,
    EXPECTED_XLSX_COLUMNS,
    _csv_rows,
    _xlsx_rows,
)
from test_statistics_training_filters import (
    _add_training_invoice,
    _admin_client,
    _context,
    training_app,
)

D = Decimal
ZERO = D("0.00")


def _position(gross, *, net=None, vat="0.00", extra=False):
    gross = D(str(gross))
    values = {
        "gross" if extra else "price_gross": gross,
        "net" if extra else "price_net": D(str(net if net is not None else gross)),
        "vat" if extra else "price_vat": D(str(vat)),
    }
    return values


def _assert_amounts(summary, prefix, *, net, vat="0.00", gross):
    assert summary[f"{prefix}_net"] == D(str(net))
    assert summary[f"{prefix}_vat"] == D(str(vat))
    assert summary[f"{prefix}_gross"] == D(str(gross))


def _assert_total_matches_context(context):
    summary = context["total_amount_summary"]
    rows = list(context["matched_entries"]) + list(context["extra_rental_items"]) + list(context["extra_orga_items"])
    assert summary["count"] == len(rows)
    assert summary["positive_count"] == sum(
        D(str(row.get("price_gross", row.get("gross")))) > 0 for row in rows
    )
    assert summary["negative_count"] == sum(
        D(str(row.get("price_gross", row.get("gross")))) < 0 for row in rows
    )
    assert summary["zero_count"] == sum(
        D(str(row.get("price_gross", row.get("gross")))) == 0 for row in rows
    )
    for field, total_key in (
        ("gross", "gross_sum_total"),
        ("net", "net_sum_total"),
        ("vat", "vat_sum_total"),
    ):
        assert summary[f"positive_{field}"] + summary[f"negative_{field}"] == summary[f"saldo_{field}"]
        assert summary[f"saldo_{field}"] == context[total_key]
    assert context["gross_sum_total"] == (
        context["gross_sum_jumps"] + context["extra_rental_sum_gross"]
        + context["extra_orga_sum_gross"] + context["manual_sum_gross"]
    )


@pytest.mark.parametrize(
    ("matched", "rental", "orga", "positive", "negative", "saldo", "counts"),
    [
        (["100.00", "20.00"], ["5.00"], ["30.00"], "155.00", "0.00", "155.00", (4, 0, 0)),
        (["-100.00", "-20.00"], ["-5.00"], ["-30.00"], "0.00", "-155.00", "-155.00", (0, 4, 0)),
        (["0.00", "0.00"], ["0.00"], ["0.00"], "0.00", "0.00", "0.00", (0, 0, 4)),
        (["100.00", "-30.00", "0.00"], ["10.00", "-5.00"], ["20.00"], "130.00", "-35.00", "95.00", (3, 2, 1)),
    ],
    ids=("positive", "negative", "zero", "mixed"),
)
def test_total_amount_summary_position_sign_cases(
    matched, rental, orga, positive, negative, saldo, counts,
):
    from app.routes.load import _build_statistics_total_amount_summary

    summary = _build_statistics_total_amount_summary(
        [_position(value) for value in matched],
        [_position(value, extra=True) for value in rental],
        [_position(value, extra=True) for value in orga],
    )
    assert summary["positive_gross"] == D(positive)
    assert summary["negative_gross"] == D(negative)
    assert summary["saldo_gross"] == D(saldo)
    assert (
        summary["positive_count"], summary["negative_count"], summary["zero_count"],
    ) == counts


def test_total_amount_summary_mixed_categories_keep_net_and_vat_aligned():
    from app.routes.load import _build_statistics_total_amount_summary

    summary = _build_statistics_total_amount_summary(
        [
            _position("100.00", net="80.00", vat="20.00"),
            _position("-30.00", net="-25.00", vat="-5.00"),
            _position("0.00"),
        ],
        [
            _position("10.00", net="9.00", vat="1.00", extra=True),
            _position("-5.00", net="-4.00", vat="-1.00", extra=True),
        ],
        [_position("20.00", extra=True)],
    )
    _assert_amounts(summary, "positive", net="109.00", vat="21.00", gross="130.00")
    _assert_amounts(summary, "negative", net="-29.00", vat="-6.00", gross="-35.00")
    _assert_amounts(summary, "saldo", net="80.00", vat="15.00", gross="95.00")
    assert summary["zero_count"] == 1


@pytest.mark.parametrize(
    ("token", "expected_negative"),
    [
        ("__training_classic__", "-20.00"),
        ("__training_aff__", "-15.00"),
        ("__training_all__", "-35.00"),
    ],
)
def test_total_amount_summary_training_filters(training_app, token, expected_negative):
    app, fixture = training_app
    _add_training_invoice(
        app, fixture["alice_id"], 900, datetime(2026, 3, 1, 12),
        [{"entry_id": fixture["entries"]["ek1"], "amount": "-20.00"}],
    )
    _add_training_invoice(
        app, fixture["alice_id"], 901, datetime(2026, 3, 2, 12),
        [{"entry_id": fixture["entries"]["aff1_regular"], "amount": "-15.00"}],
    )

    context = _context(app, [("status_code", token)])
    assert context["training_mode"] is True
    assert context["manual_item_count"] == 0
    _assert_total_matches_context(context)
    summary = context["total_amount_summary"]
    assert summary["negative_gross"] == D(expected_negative)
    assert summary["positive_gross"] > 0


class _SignParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.current = None
        self.depth = 0
        self.parts = {}

    def handle_starttag(self, tag, attrs):
        sign = dict(attrs).get("data-statistics-total-sign")
        if sign:
            self.current = sign
            self.depth = 1
            self.parts.setdefault(sign, [])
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

    def text(self, sign):
        return " ".join("".join(self.parts.get(sign, [])).split())


def _assert_sign_display(html, summary):
    from app.routes.load import _fmt_money_de

    parser = _SignParser()
    parser.feed(html)
    signs = [("positive", "Positive Beträge")]
    if summary["negative_count"]:
        signs.append(("negative", "Negative Beträge"))
    signs.append(("saldo", "Gesamtsaldo"))
    for sign, label in signs:
        text = parser.text(sign)
        assert label.casefold() in text.casefold(), (sign, text)
        expected = _fmt_money_de(summary[f"{sign}_gross"]) + " €"
        assert expected in text, (sign, expected, text)


def _seed_mixed_total_data(app):
    ids = _seed_collapse_data(app)
    _add_training_invoice(
        app, ids["anna_id"], 901, datetime(2026, 6, 3, 12),
        [
            {
                "source": "manual", "code": "manual", "amount": "100.00",
                "net": "80.00", "vat": "20.00", "vat_rate": "19.00",
                "description": "Positive Testposition",
            },
            {
                "source": "manual", "code": "manual", "amount": "-30.00",
                "net": "-25.00", "vat": "-5.00", "vat_rate": "19.00",
                "description": "Negative Testposition",
            },
            {
                "source": "manual", "code": "manual", "amount": "0.00",
                "description": "Nullposition",
            },
        ],
    )
    return ids


def test_total_summary_html_pdf_compact_collapse_and_extras(collapsible_app, monkeypatch):
    from test_statistics_multiselect import _block_parser, _block_record

    app = collapsible_app
    _seed_mixed_total_data(app)
    context = _context(app)
    _assert_total_matches_context(context)
    assert context["extra_rental_items"]
    assert context["extra_orga_items"]
    summary = context["total_amount_summary"]
    assert summary["negative_gross"] == D("-30.00")
    assert summary["zero_count"] >= 1
    for group in ("positive", "negative", "saldo"):
        for field in ("net", "vat", "gross"):
            key = f"{group}_{field}"
            assert summary[key] == (
                context["positions_summary"][key]
                + context["extra_rental_summary"][key]
                + context["extra_orga_summary"][key]
            )

    client = _admin_client(app)
    response = client.get("/loads/statistics")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    _assert_sign_display(html, summary)

    for compact in (False, True):
        query = "compact=1" if compact else ""
        pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, query)
        assert pdf_bytes.startswith(b"%PDF")
        _assert_sign_display(pdf_html, summary)
        assert_operational_tiles(document, expected_invoice_count=context["invoice_count"])

    collapsed_query = urlencode([("collapsed", "invoices"), ("compact", "1")])
    pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, collapsed_query)
    assert pdf_bytes.startswith(b"%PDF")
    _assert_sign_display(pdf_html, summary)
    record = _block_record(_block_parser(pdf_html), "invoices")
    assert record["tables"] == record["rows"] == 0
    assert "data-invoice-id=" not in pdf_html
    assert_operational_tiles(document, expected_invoice_count=context["invoice_count"])


def test_total_summary_exports_and_repeated_person_filter(training_app):
    from app.routes.load import (
        STATISTICS_EXPORT_HEADERS_DE,
        _build_training_invoice_amount_summaries,
    )

    app, fixture = training_app
    alice = fixture["alice_id"]
    negative_id = _add_training_invoice(
        app, alice, 902, datetime(2026, 3, 3, 12),
        [{"entry_id": fixture["entries"]["ek1"], "amount": "-20.00"}],
    )
    args = [
        ("status_code", "__training_classic__"),
        ("person_id", str(alice)),
        ("person_id", str(alice)),
    ]
    context = _context(app, args)
    assert context["selected_person_ids"] == (alice,)
    _assert_total_matches_context(context)
    assert context["total_amount_summary"]["negative_gross"] == D("-20.00")
    expected_total, expected_ambiguous = _build_training_invoice_amount_summaries(
        context["related_invoice_rows"], context["ambiguous_invoice_rows"],
    )
    assert context["training_invoice_summary"] == expected_total
    assert context["training_ambiguous_invoice_summary"] == expected_ambiguous

    query = urlencode(args)
    client = _admin_client(app)
    csv_response = client.get("/loads/statistics/export.csv?" + query)
    xlsx_response = client.get("/loads/statistics/export.xlsx?" + query)
    assert csv_response.status_code == xlsx_response.status_code == 200
    csv_headers, csv_rows = _csv_rows(csv_response)
    xlsx_headers, xlsx_rows = _xlsx_rows(xlsx_response)
    assert csv_headers == [
        STATISTICS_EXPORT_HEADERS_DE.get(column, column)
        for column in EXPECTED_EXPORT_COLUMNS
    ]
    assert xlsx_headers == [
        STATISTICS_EXPORT_HEADERS_DE.get(column, column)
        for column in EXPECTED_XLSX_COLUMNS
    ]
    assert {int(row["Rechnungs-ID"]) for row in csv_rows if row["Rechnungs-ID"]} == {
        negative_id,
    }
    assert {int(row["Rechnungs-ID"]) for row in xlsx_rows if row["Rechnungs-ID"]} == {
        negative_id,
    }
    assert "Positive Beträge" not in csv_response.data.decode("utf-8-sig")
    assert "Negative Beträge" not in csv_response.data.decode("utf-8-sig")
    assert all(
        "Gesamtsaldo" not in str(value)
        for row in xlsx_rows for value in row.values()
    )

    # Auch der allgemeine Export bleibt unverändert und enthält keine neue Summe.
    general_csv = client.get("/loads/statistics/export.csv")
    general_xlsx = client.get("/loads/statistics/export.xlsx")
    assert general_csv.status_code == general_xlsx.status_code == 200
    assert "Gesamtsaldo" not in general_csv.data.decode("utf-8-sig")
