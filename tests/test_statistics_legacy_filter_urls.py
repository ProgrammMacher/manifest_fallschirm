"""Sichtbares Filterformular und Kompatibilität direkter Legacy-URLs (Temp-DB)."""
import re
from decimal import Decimal
from html import unescape
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest

from statistics_pdf_helpers import assert_operational_tiles, render_statistics_pdf
from test_statistics_collapsible_pdf import _assert_pdf_page_geometry
from test_statistics_extra_position_filter import (
    _admin_client,
    _seed_statistics_data,
    _statistics_context,
    statistics_app,
)
from test_statistics_multiselect import _selects
from test_statistics_summary_visibility import (
    _assert_financial_invariants,
    _assert_summary_text,
    _html_top,
    _pdf_top,
)

D = Decimal


def _seed_legacy_filter_data(app):
    from app import db
    from app.models.load import Load
    from app.models.load_entry import LoadEntry

    with app.app_context():
        ids = _seed_statistics_data(db)
        load1 = db.session.get(Load, ids["load1_id"])
        load1.fuel_required = True
        db.session.commit()
        entries = list(LoadEntry.query.all())
        return ids, entries


def _load_ids(context):
    return {load.id for load in context["loads"]}


def _entry_ids(context):
    return {row["entry_id"] for row in context["matched_entries"]}


def _assert_form_without_legacy_fields(html):
    form = html.split('id="statisticsFilterForm"', 1)[1].split("</form>", 1)[0]
    selects = _selects(html)
    for name in ("tanken", "gear_rental"):
        assert f'name="{name}"' not in form
        assert name not in selects
    assert ">Tanken</label>" not in form
    assert ">Fallschirmmiete</label>" not in form
    assert "Anwenden" in form and "Reset" in form
    assert "col-xl-12 d-flex gap-2 align-self-end" in form
    assert "Schnellfilter:" in html
    assert '<div class="d-flex gap-2 flex-wrap ms-md-auto">' in html
    assert "Tank‑Loads" in html
    assert "Fallschirmmiete-Positionen" in html


def _assert_export_links_keep_args(html, args):
    expected = {}
    for name, value in args:
        expected.setdefault(name, []).append(value)
    for endpoint in ("export.csv", "export.xlsx", "report.pdf"):
        match = re.search(rf'href="([^"]*{re.escape(endpoint)}[^"]*)"', html)
        assert match, endpoint
        params = parse_qs(urlsplit(unescape(match.group(1))).query)
        for name, values in expected.items():
            assert params[name] == values


def _assert_legacy_html(app, args, context):
    _assert_financial_invariants(context)
    response = _admin_client(app).get("/loads/statistics?" + urlencode(args))
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    _assert_form_without_legacy_fields(html)
    _assert_summary_text(_html_top(html), context)
    _assert_export_links_keep_args(html, args)
    return html


def _assert_legacy_pdfs(app, monkeypatch, args, context):
    query = urlencode(args)
    for compact in (False, True):
        suffix = "&compact=1" if compact else ""
        pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, query + suffix)
        assert pdf_bytes.startswith(b"%PDF")
        _assert_summary_text(_pdf_top(pdf_html), context)
        assert "Tank-Stops" in pdf_html
        assert "Fallschirmmiete-Positionen" in pdf_html
        assert_operational_tiles(document, expected_invoice_count=context["invoice_count"])
        _assert_pdf_page_geometry(document)


@pytest.mark.parametrize("value", ("1", "0"))
def test_direct_tanken_url_keeps_loads_entries_kpis_and_sums(
    statistics_app, monkeypatch, value,
):
    app = statistics_app
    ids, entries = _seed_legacy_filter_data(app)
    args = [("tanken", value)]
    baseline = _statistics_context(app)
    context = _statistics_context(app, args)
    expected_load_ids = {ids["load1_id"] if value == "1" else ids["load2_id"]}
    expected_entries = {entry.id for entry in entries if entry.load_id in expected_load_ids}

    assert _load_ids(context) == expected_load_ids
    assert _entry_ids(context) == expected_entries
    assert context["total_loads"] == len(expected_load_ids)
    assert context["total_entries"] == len(expected_entries)
    assert context["tank_loads"] == (1 if value == "1" else 0)
    expected_gross = sum(
        (row["price_gross"] for row in baseline["matched_entries"] if row["load_id"] in expected_load_ids),
        D("0.00"),
    )
    assert context["gross_sum_jumps"] == expected_gross
    expected_rental_count = sum(
        entry.gear_rental for entry in entries if entry.load_id in expected_load_ids
    )
    assert context["gear_entries"] == expected_rental_count

    _assert_legacy_html(app, args, context)
    _assert_legacy_pdfs(app, monkeypatch, args, context)


@pytest.mark.parametrize("value", ("1", "0"))
def test_direct_gear_rental_url_keeps_entries_kpis_and_sums(
    statistics_app, monkeypatch, value,
):
    app = statistics_app
    _ids, entries = _seed_legacy_filter_data(app)
    args = [("gear_rental", value)]
    baseline = _statistics_context(app)
    context = _statistics_context(app, args)
    wanted = value == "1"
    expected_entries = {entry.id for entry in entries if entry.gear_rental == wanted}

    assert _entry_ids(context) == expected_entries
    assert context["total_entries"] == len(expected_entries)
    assert context["gear_entries"] == (len(expected_entries) if wanted else 0)
    expected_rental_gross = sum(
        (row["gross"] for row in baseline["extra_rental_items"]), D("0.00"),
    ) if wanted else D("0.00")
    assert context["extra_rental_sum_gross"] == expected_rental_gross
    assert len(context["extra_rental_items"]) == (2 if wanted else 0)

    _assert_legacy_html(app, args, context)
    _assert_legacy_pdfs(app, monkeypatch, args, context)


@pytest.mark.parametrize("rental_value", ("1", "0"))
def test_combined_legacy_urls_keep_intersection_and_export_parameters(
    statistics_app, rental_value,
):
    app = statistics_app
    ids, entries = _seed_legacy_filter_data(app)
    args = [("tanken", "1"), ("gear_rental", rental_value)]
    context = _statistics_context(app, args)
    wanted = rental_value == "1"
    expected_entries = {
        entry.id for entry in entries
        if entry.load_id == ids["load1_id"] and entry.gear_rental == wanted
    }
    assert _load_ids(context) == {ids["load1_id"]}
    assert _entry_ids(context) == expected_entries
    assert context["tank_loads"] == 1
    assert context["gear_entries"] == (1 if wanted else 0)
    html = _assert_legacy_html(app, args, context)
    assert "Tank‑Loads" in html and "Fallschirmmiete-Positionen" in html
