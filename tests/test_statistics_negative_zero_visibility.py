"""Sichtbarkeit positiver/negativer Summenzeilen ohne negative Nullzeilen (Temp-DB)."""
from copy import deepcopy
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlencode

import pytest

from statistics_pdf_helpers import assert_operational_tiles, render_statistics_pdf
from test_statistics_amount_summaries import _expected_rows, _summaries
from test_statistics_collapsible_pdf import (
    _assert_pdf_page_geometry,
    _seed_collapse_data,
    collapsible_app,
)
from test_statistics_summary_visibility import _html_top, _pdf_top
from test_statistics_total_amount_summary import _assert_sign_display
from test_statistics_training_filters import (
    _add_training_entry,
    _add_training_invoice,
    _admin_client,
    _context,
    training_app,
)
from test_statistics_zero_jump_courses import _add_person

D = Decimal


def _load(entry_id, amount):
    return {"entry_id": entry_id, "amount": str(amount)}


def _assert_summary_rows(html, summary_id, summary):
    parsed = _summaries(html)
    if not summary["count"]:
        assert summary_id not in parsed
        return
    assert summary_id in parsed
    assert parsed[summary_id] == _expected_rows(summary)
    assert ("positive" in parsed[summary_id]) == bool(summary["positive_count"])
    assert ("negative" in parsed[summary_id]) == bool(summary["negative_count"])
    assert "saldo" in parsed[summary_id]


def _assert_top_unchanged(html, context, *, pdf=False):
    fragment = _pdf_top(html) if pdf else _html_top(html)
    _assert_sign_display(fragment, context["total_amount_summary"])


def _assert_html_and_pdf(app, monkeypatch, args, context, summary_id, summary_key):
    query = urlencode(args)
    html = _admin_client(app).get("/loads/statistics?" + query).get_data(as_text=True)
    _assert_summary_rows(html, "positions", context["positions_summary"])
    _assert_summary_rows(html, summary_id, context[summary_key])
    _assert_top_unchanged(html, context)
    for compact in (False, True):
        suffix = "&compact=1" if compact else ""
        pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, query + suffix)
        assert pdf_bytes.startswith(b"%PDF")
        _assert_summary_rows(pdf_html, "positions", context["positions_summary"])
        _assert_summary_rows(pdf_html, summary_id, context[summary_key])
        _assert_top_unchanged(pdf_html, context, pdf=True)
        assert_operational_tiles(document, context["invoice_count"])
        _assert_pdf_page_geometry(document)


def _patch_extra_amounts(app, monkeypatch, scenario):
    import app.routes.load as load_routes

    original = load_routes._compute_extras_from_completed_loads

    def _transform(items, kind):
        items = deepcopy(items)
        if scenario == "empty":
            return []
        if scenario == "balanced":
            assert len(items) >= 2, (kind, len(items))
        for index, item in enumerate(items):
            if scenario == "balanced":
                factor = D("1") if index == 0 else D("-1") if index == 1 else D("0")
                if index < 2:
                    item["gross"] = D("100.00") * factor
                    item["net"] = D("100.00") * factor
                    item["vat"] = D("0.00")
                    continue
            elif scenario == "negative":
                factor = D("-1")
            elif scenario == "zero":
                factor = D("0")
            else:
                factor = D("1")
            for field in ("gross", "net", "vat"):
                value = D(str(item.get(field, "0.00")))
                item[field] = value * factor if scenario != "negative" else -abs(value)
        return items

    def _fake_compute(loads, args, **kwargs):
        result = list(original(loads, args, **kwargs))
        rental_items = _transform(result[1], "rental")
        orga_items = _transform(result[2], "orga")
        result[1] = rental_items
        result[2] = orga_items
        for offset, items in ((3, rental_items), (6, orga_items)):
            for field_index, field in enumerate(("net", "vat", "gross")):
                result[offset + field_index] = sum(
                    (D(str(item.get(field, "0.00"))) for item in items), D("0.00"),
                )
        return tuple(result)

    monkeypatch.setattr(load_routes, "_compute_extras_from_completed_loads", _fake_compute)


@pytest.mark.parametrize(
    ("mode", "scenario"),
    [
        ("general", "positive"),
        ("classic", "positive"),
        ("aff", "positive"),
        ("all", "positive"),
        ("classic", "negative"),
        ("all", "balanced"),
        ("aff", "zero"),
        ("classic", "empty"),
        ("general", "empty"),
    ],
)
def test_position_and_invoice_summary_visibility(
    training_app, monkeypatch, mode, scenario,
):
    app, _fixture = training_app
    person_id = _add_person(app, "Vorzeichen", mode)
    status = "Schueler-Aff-1" if mode == "aff" else "Schüler Ek 2"
    token = {
        "classic": "__training_classic__",
        "aff": "__training_aff__",
        "all": "__training_all__",
    }.get(mode)
    args = [("person_id", str(person_id))]
    if token:
        args.insert(0, ("status_code", token))

    if scenario != "empty":
        entry_count = 2 if scenario == "balanced" else 1
        entries = [
            _add_training_entry(
                app, person_id, status, datetime(2026, 4, 1, 10),
                load_number=400 + index,
            )
            for index in range(entry_count)
        ]
        amounts = {
            "positive": ["20.00"],
            "negative": ["-20.00"],
            "balanced": ["20.00", "-20.00"],
            "zero": ["0.00"],
        }[scenario]
        for index, amount in enumerate(amounts):
            _add_training_invoice(
                app, person_id, 410 + index, datetime(2026, 4, 2, 12),
                [_load(entries[index], amount)],
            )

    context = _context(app, args)
    positions = context["positions_summary"]
    if scenario == "empty":
        assert positions["count"] == 0
        assert context["invoice_count"] == 0
    else:
        expected_count = 2 if scenario == "balanced" else 1
        assert positions["count"] == expected_count
        assert context["invoice_count"] == expected_count
        expected = {
            "positive": (1, 0, 0, D("20.00")),
            "negative": (0, 1, 0, D("-20.00")),
            "balanced": (1, 1, 0, D("0.00")),
            "zero": (0, 0, 1, D("0.00")),
        }[scenario]
        positive_count, negative_count, zero_count, saldo = expected
        assert positions["positive_count"] == positive_count
        assert positions["negative_count"] == negative_count
        assert positions["zero_count"] == zero_count
        assert positions["saldo_gross"] == saldo

    if mode == "general":
        summary_id = "general-invoices"
        summary_key = "invoice_overview_summary"
    else:
        summary_id = "training-invoices"
        summary_key = "training_invoice_summary"
    _assert_html_and_pdf(app, monkeypatch, args, context, summary_id, summary_key)


@pytest.mark.parametrize("scenario", ("positive", "negative", "balanced", "zero", "empty"))
def test_rental_and_orga_summary_visibility(collapsible_app, monkeypatch, scenario):
    app = collapsible_app
    _seed_collapse_data(app)
    _patch_extra_amounts(app, monkeypatch, scenario)
    args = [("show_net", "1"), ("show_vat", "1"), ("show_gross", "1")]
    context = _context(app, args)

    for key in ("rental", "orga"):
        summary = context[f"extra_{key}_summary"]
        items = context[f"extra_{key}_items"]
        assert summary["count"] == len(items)
        if scenario == "empty":
            assert summary["count"] == 0
        elif scenario == "positive":
            assert summary["positive_count"] == len(items)
            assert summary["negative_count"] == 0
        elif scenario == "negative":
            assert summary["positive_count"] == 0
            assert summary["negative_count"] == len(items)
        elif scenario == "balanced":
            assert summary["positive_count"] == 1
            assert summary["negative_count"] == 1
            assert summary["saldo_gross"] == D("0.00")
        elif scenario == "zero":
            assert summary["positive_count"] == 0
            assert summary["negative_count"] == 0
            assert summary["zero_count"] == len(items)
            assert summary["saldo_gross"] == D("0.00")

    query = urlencode(args)
    html = _admin_client(app).get("/loads/statistics?" + query).get_data(as_text=True)
    for key in ("rental", "orga"):
        _assert_summary_rows(html, key, context[f"extra_{key}_summary"])
    _assert_top_unchanged(html, context)

    for compact in (False, True):
        suffix = "&compact=1" if compact else ""
        pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, query + suffix)
        assert pdf_bytes.startswith(b"%PDF")
        for key in ("rental", "orga"):
            _assert_summary_rows(pdf_html, key, context[f"extra_{key}_summary"])
        _assert_top_unchanged(pdf_html, context, pdf=True)
        assert_operational_tiles(document, context["invoice_count"])
        _assert_pdf_page_geometry(document)


def test_collapsed_pdf_keeps_top_total_and_omits_collapsed_summaries(collapsible_app, monkeypatch):
    app = collapsible_app
    _seed_collapse_data(app)
    _patch_extra_amounts(app, monkeypatch, "balanced")
    args = [
        ("show_net", "1"), ("show_vat", "1"), ("show_gross", "1"),
        ("collapsed", "positions"), ("collapsed", "rental"),
        ("collapsed", "orga"), ("collapsed", "invoices"), ("compact", "1"),
    ]
    context = _context(app, args)
    pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, urlencode(args))
    assert pdf_bytes.startswith(b"%PDF")
    for summary_id in ("positions", "rental", "orga", "general-invoices"):
        assert f'data-statistics-summary="{summary_id}"' not in pdf_html
    _assert_top_unchanged(pdf_html, context, pdf=True)
    assert_operational_tiles(document, context["invoice_count"])
    _assert_pdf_page_geometry(document)
