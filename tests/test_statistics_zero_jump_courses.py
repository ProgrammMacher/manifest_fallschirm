"""Sprunglose Freifall-/Refresh-Kursrechnungen, strikt in Temp-DB-Isolation."""
import re
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlencode

from werkzeug.datastructures import MultiDict

from statistics_pdf_helpers import assert_html_tile, assert_operational_tiles, render_statistics_pdf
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
ZERO_JUMP_NOTE = "Kursrechnung ohne zugeordnete Sprünge"


def _manual(code, amount, **extra):
    return {"source": "manual", "code": code, "amount": str(amount), **extra}


def _invoice_ids(rows):
    return [row["invoice_id"] for row in rows]


def _all_invoice_rows(context):
    return context["related_invoice_rows"] + context["ambiguous_invoice_rows"]


def _add_person(app, first_name, last_name):
    from app import db
    from app.models.person import Person

    with app.app_context():
        person = Person(first_name=first_name, last_name=last_name, phone="0", weight_kg=70)
        db.session.add(person)
        db.session.commit()
        return person.id


def _operational_signature(context):
    keys = (
        "total_loads", "total_entries", "tank_loads", "gear_entries",
        "gross_sum_est", "net_sum_est", "vat_sum_est",
        "gross_sum_jumps", "net_sum_jumps", "vat_sum_jumps",
        "gross_sum_total", "net_sum_total", "vat_sum_total",
        "positions_summary", "extra_rental_items", "extra_rental_summary",
        "extra_rental_sum_net", "extra_rental_sum_vat", "extra_rental_sum_gross",
        "extra_orga_items", "extra_orga_summary",
        "extra_orga_sum_net", "extra_orga_sum_vat", "extra_orga_sum_gross",
        "manual_invoice_rows", "manual_invoice_count", "manual_item_count",
        "manual_sum_gross", "manual_sum_net", "manual_sum_vat",
        "day_series", "status_series", "jumper_ranking",
    )
    return {
        **{key: context[key] for key in keys},
        "load_ids": [load.id for load in context["loads"]],
        "entry_ids": [row.get("entry_id") for row in context["matched_entries"]],
    }


def _assert_amounts(summary, prefix, *, net, vat="0.00", gross):
    assert summary[f"{prefix}_net"] == D(str(net))
    assert summary[f"{prefix}_vat"] == D(str(vat))
    assert summary[f"{prefix}_gross"] == D(str(gross))


def _non_invoice_export_rows(rows):
    return [
        row for row in rows
        if row["Zeilentyp"] not in {"related_invoice", "ambiguous_invoice"}
    ]


def _seed_reference_invoices(app, fixture):
    without_entries = _add_person(app, "Ohne", "LoadEntry")
    ids = {
        141: _add_training_invoice(
            app, fixture["alice_id"], 141, datetime(2026, 3, 1, 12),
            [_manual("course_ffk", "230.00", description="Freitext ist nicht maßgeblich")],
        ),
        142: _add_training_invoice(
            app, fixture["bob_id"], 142, datetime(2026, 3, 2, 12),
            [_manual("course_ffk", "230.00")],
        ),
        184: _add_training_invoice(
            app, without_entries, 184, datetime(2026, 3, 3, 12),
            [_manual("course_ffk", "230.00")],
        ),
    }
    return ids, without_entries


def test_reference_delta_context_and_unchanged_exports(training_app):
    from app.routes.load import STATISTICS_EXPORT_HEADERS_DE

    app, fixture = training_app
    classic_args = [("status_code", "__training_classic__")]
    all_args = [("status_code", "__training_all__")]
    before_classic = _context(app, classic_args)
    before_all = _context(app, all_args)
    assert before_classic["invoice_count"] == 0
    assert before_all["invoice_count"] == 1

    client = _admin_client(app)
    query = urlencode(classic_args)
    csv_before = _csv_rows(client.get("/loads/statistics/export.csv?" + query))
    xlsx_before = _xlsx_rows(client.get("/loads/statistics/export.xlsx?" + query))
    ids, _without_entries = _seed_reference_invoices(app, fixture)
    expected_ids = set(ids.values())

    classic = _context(app, classic_args)
    all_training = _context(app, all_args)
    assert _operational_signature(classic) == _operational_signature(before_classic)
    assert _operational_signature(all_training) == _operational_signature(before_all)
    assert classic["total_loads"] == before_classic["total_loads"] == 2
    assert all_training["total_loads"] == before_all["total_loads"] == 3
    assert classic["total_entries"] == before_classic["total_entries"] == 5
    assert all_training["total_entries"] == before_all["total_entries"] == 15
    assert set(_invoice_ids(classic["related_invoice_rows"])) == expected_ids
    assert len(_invoice_ids(classic["related_invoice_rows"])) == len(expected_ids) == 3
    assert classic["ambiguous_invoice_rows"] == []
    assert classic["filtered_invoice_ids"] == expected_ids
    assert classic["invoice_count"] == 3
    assert all_training["filtered_invoice_ids"] == expected_ids | {fixture["manual_invoice_id"]}
    assert all_training["invoice_count"] == 4

    summary = classic["training_invoice_summary"]
    assert (summary["count"], summary["positive_count"], summary["negative_count"], summary["zero_count"]) == (3, 3, 0, 0)
    _assert_amounts(summary, "positive", net="690.00", gross="690.00")
    _assert_amounts(summary, "negative", net="0.00", gross="0.00")
    _assert_amounts(summary, "saldo", net="690.00", gross="690.00")
    _assert_amounts(all_training["training_invoice_summary"], "saldo", net="790.00", gross="790.00")
    assert classic["training_ambiguous_invoice_summary"]["count"] == 0

    for row in classic["related_invoice_rows"]:
        seq = int(row["invoice_seq"])
        assert row["entry_ids"] == [] and row["entry_ids_csv"] == ""
        assert row["course_codes"] == ["course_ffk"]
        assert row["invoice_number"] == f"2026-Freifallkurs #{seq}"
        assert row["invoice_kind"] == "Vollständige Kursrechnung Freifallkurs"
        assert ZERO_JUMP_NOTE in row["assignment_note"]
        assert ZERO_JUMP_NOTE in row["item_desc"]
        assert (row["net"], row["vat"], row["gross"]) == (D("230.00"), D("0.00"), D("230.00"))

    csv_after = _csv_rows(client.get("/loads/statistics/export.csv?" + query))
    xlsx_after = _xlsx_rows(client.get("/loads/statistics/export.xlsx?" + query))
    expected_csv_headers = [STATISTICS_EXPORT_HEADERS_DE.get(col, col) for col in EXPECTED_EXPORT_COLUMNS]
    expected_xlsx_headers = [STATISTICS_EXPORT_HEADERS_DE.get(col, col) for col in EXPECTED_XLSX_COLUMNS]
    assert csv_before[0] == csv_after[0] == expected_csv_headers
    assert xlsx_before[0] == xlsx_after[0] == expected_xlsx_headers
    assert _non_invoice_export_rows(csv_after[1]) == _non_invoice_export_rows(csv_before[1])
    assert _non_invoice_export_rows(xlsx_after[1]) == _non_invoice_export_rows(xlsx_before[1])
    for rows in (csv_after[1], xlsx_after[1]):
        related = [row for row in rows if row["Zeilentyp"] == "related_invoice"]
        assert len(related) == 3
        assert {int(row["Rechnungs-ID"]) for row in related} == expected_ids
        assert {row["Rechnung (Anzeige)"] for row in related} == {
            f"2026-Freifallkurs #{seq}" for seq in ids
        }
        assert all(row["Kurscodes"] == "course_ffk" for row in related)
        assert all(ZERO_JUMP_NOTE in row["Zuordnungshinweis"] for row in related)


def test_reference_html_normal_compact_pdf_and_collapsed_pdf(training_app, monkeypatch):
    from test_statistics_multiselect import (
        _block_content_signature,
        _block_parser,
        _block_record,
        _collapse_data_signature,
    )

    app, fixture = training_app
    ids, _without_entries = _seed_reference_invoices(app, fixture)
    expected_ids = set(ids.values())
    args = [("status_code", "__training_classic__")]
    query = urlencode(args)
    context = _context(app, args)
    client = _admin_client(app)

    html = client.get("/loads/statistics?" + query).get_data(as_text=True)
    assert_html_tile(html, "Rechnungen", 3, "text-muted", "fs-3 fw-bold")
    html_ids = [int(value) for value in re.findall(r'data-invoice-id="(\d+)"', html)]
    assert len(html_ids) == len(set(html_ids)) == 3
    assert set(html_ids) == expected_ids
    assert "2026-Freifallkurs #141" in html
    assert "Vollständige Kursrechnung Freifallkurs" in html
    assert ZERO_JUMP_NOTE in html

    for compact in (False, True):
        suffix = "&compact=1" if compact else ""
        pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, query + suffix)
        assert pdf_bytes.startswith(b"%PDF")
        pdf_ids = [int(value) for value in re.findall(r'data-invoice-id="(\d+)"', pdf_html)]
        assert len(pdf_ids) == len(set(pdf_ids)) == 3
        assert set(pdf_ids) == expected_ids
        assert "2026-Freifallkurs #184" in pdf_html
        assert "Vollständige Kursrechnung Freifallkurs" in pdf_html
        assert ZERO_JUMP_NOTE in pdf_html
        assert pdf_html.count('data-statistics-summary="training-invoices"') == 1
        assert pdf_html.count('data-statistics-summary="positions"') == 1
        assert_operational_tiles(document, expected_invoice_count=3)

    collapsed_args = args + [("collapsed", "invoices"), ("collapsed", "invoices")]
    collapsed = _context(app, collapsed_args)
    assert _collapse_data_signature(collapsed) == _collapse_data_signature(context)
    for compact in (False, True):
        pdf_args = collapsed_args + ([("compact", "1")] if compact else [])
        pdf_html, document, pdf_bytes = render_statistics_pdf(
            app, monkeypatch, urlencode(pdf_args),
        )
        assert pdf_bytes.startswith(b"%PDF")
        record = _block_record(_block_parser(pdf_html), "invoices")
        assert record["tables"] == record["rows"] == 0
        assert _block_content_signature(record)[2] == "B. Zugehörige Rechnungen (3)"
        assert "data-invoice-id=" not in pdf_html
        assert 'data-statistics-summary="training-invoices"' not in pdf_html
        assert_operational_tiles(document, expected_invoice_count=3)


def _seed_filter_invoices(app, fixture):
    without_entries = _add_person(app, "Refresh", "OhneSprung")
    ids = {
        "alice": _add_training_invoice(
            app, fixture["alice_id"], 141, datetime(2026, 7, 13, 12),
            [_manual("course_ffk", "230.00")], service_date=datetime(2026, 7, 12).date(),
        ),
        "bob": _add_training_invoice(
            app, fixture["bob_id"], 142, datetime(2026, 7, 20, 12),
            [_manual("course_ffk", "230.00")],
        ),
        "refresh": _add_training_invoice(
            app, without_entries, 150, datetime(2026, 8, 2, 12),
            [_manual("course_refresh", "180.00")], service_date=datetime(2026, 8, 1).date(),
        ),
        "draft": _add_training_invoice(
            app, without_entries, 151, datetime(2026, 8, 3, 12),
            [_manual("course_refresh", "999.00")], stage="draft",
        ),
        "deleted": _add_training_invoice(
            app, without_entries, 152, datetime(2026, 8, 4, 12),
            [_manual("course_refresh", "999.00")], deleted=True,
        ),
        "description_only": _add_training_invoice(
            app, without_entries, 153, datetime(2026, 8, 5, 12),
            [_manual("manual", "999.00", description="course_ffk im Freitext")],
        ),
    }
    return ids, without_entries


def test_group_person_date_and_load_filters(training_app):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.invoice import Invoice

    app, fixture = training_app
    ids, without_entries = _seed_filter_invoices(app, fixture)
    valid_ids = {ids["alice"], ids["bob"], ids["refresh"]}
    all_seeded_ids = set(ids.values())

    def selected(context):
        return {row["invoice_id"] for row in _all_invoice_rows(context)} & all_seeded_ids

    for token in ("__training_classic__", "__training_all__"):
        context = _context(app, [("status_code", token)])
        assert selected(context) == valid_ids
        displayed = _invoice_ids(_all_invoice_rows(context))
        assert len(displayed) == len(set(displayed))
        refresh = next(row for row in _all_invoice_rows(context) if row["invoice_id"] == ids["refresh"])
        assert refresh["invoice_number"] == "2026-Refresh-Kurs #150"
        assert refresh["invoice_kind"] == "Vollständige Kursrechnung Refresh-Kurs"
        assert refresh["assignment_status"] == "unique"

    for token in ("__training_aff__", "__training_student_plain__", "Schüler Ek 2"):
        assert selected(_context(app, [("status_code", token)])) == set()

    repeated = _context(app, [
        ("status_code", "__training_classic__"),
        ("status_code", "__training_classic__"),
    ])
    assert selected(repeated) == valid_ids
    assert repeated["invoice_count"] == len(_invoice_ids(_all_invoice_rows(repeated)))

    multiple_persons = _context(app, [
        ("status_code", "__training_classic__"),
        ("person_id", str(fixture["alice_id"])),
        ("person_id", str(fixture["bob_id"])),
        ("person_id", str(fixture["alice_id"])),
    ])
    assert selected(multiple_persons) == {ids["alice"], ids["bob"]}

    service_day = _context(app, [
        ("status_code", "__training_classic__"),
        ("person_id", str(fixture["alice_id"])),
        ("from", "2026-07-12"), ("to", "2026-07-12"),
    ])
    assert selected(service_day) == {ids["alice"]}
    assert service_day["matched_entries"] == []
    created_day = _context(app, [
        ("status_code", "__training_classic__"),
        ("person_id", str(fixture["alice_id"])),
        ("from", "2026-07-13"), ("to", "2026-07-13"),
    ])
    assert selected(created_day) == set()

    refresh_args = [
        ("status_code", "__training_classic__"),
        ("person_id", str(without_entries)),
        ("from", "2026-08-01"), ("to", "2026-08-01"),
    ]
    assert selected(_context(app, refresh_args)) == {ids["refresh"]}
    with app.app_context():
        invoice = db.session.get(Invoice, ids["refresh"])
        invoice.service_date = None
        db.session.commit()
    assert selected(_context(app, refresh_args)) == set()
    fallback_args = [
        ("status_code", "__training_classic__"),
        ("person_id", str(without_entries)),
        ("from", "2026-08-02"), ("to", "2026-08-02"),
    ]
    fallback = _context(app, fallback_args)
    assert selected(fallback) == {ids["refresh"]}
    assert fallback["matched_entries"] == []

    with app.app_context():
        aircraft_id = Aircraft.query.first().id
    for dimension, value in (("airfield_id", fixture["nord_id"]), ("aircraft_id", aircraft_id)):
        filtered = _context(app, [
            ("status_code", "__training_classic__"),
            ("person_id", str(fixture["alice_id"])),
            (dimension, str(value)),
        ])
        assert filtered["matched_entries"]
        assert selected(filtered) == set()
        without_load = _context(app, [
            ("status_code", "__training_classic__"),
            ("person_id", str(without_entries)),
            (dimension, str(value)),
        ])
        assert without_load["matched_entries"] == []
        assert selected(without_load) == set()


def test_full_deposit_and_global_ambiguity_rules(training_app):
    app, _fixture = training_app
    person = _add_person(app, "Kurs", "OhneEntries")
    other_person = _add_person(app, "Nur", "Anzahlung")
    full = _add_training_invoice(app, person, 141, datetime(2026, 1, 10, 12), [
        _manual("course_ffk", "230.00"),
    ])
    deposit = _add_training_invoice(app, person, 142, datetime(2026, 1, 11, 12), [
        _manual("course_ffk_deposit", "100.00"),
    ])
    standalone_ek2 = _add_training_invoice(app, person, 224, datetime(2026, 1, 12, 12), [
        _manual("course_ek2_deposit", "100.00"),
    ])
    standalone_ffk = _add_training_invoice(app, other_person, 225, datetime(2026, 1, 12, 12), [
        _manual("course_ffk_deposit", "100.00"),
    ])
    args = [("status_code", "__training_classic__"), ("person_id", str(person))]

    unique = _context(app, args)
    assert _invoice_ids(unique["related_invoice_rows"]) == [full, deposit]
    assert unique["ambiguous_invoice_rows"] == []
    assert unique["filtered_invoice_ids"] == {full, deposit}
    assert unique["invoice_count"] == 2
    assert standalone_ek2 not in unique["filtered_invoice_ids"]
    assert standalone_ffk not in unique["filtered_invoice_ids"]
    assert unique["training_invoice_summary"]["positive_count"] == 2
    _assert_amounts(unique["training_invoice_summary"], "positive", net="330.00", gross="330.00")
    full_row, deposit_row = unique["related_invoice_rows"]
    assert full_row["invoice_kind"] == "Vollständige Kursrechnung Freifallkurs"
    assert deposit_row["invoice_kind"] == "Anzahlung Freifallkurs"
    assert full_row["entry_ids"] == deposit_row["entry_ids"] == []
    assert all(ZERO_JUMP_NOTE in row["assignment_note"] for row in (full_row, deposit_row))

    second_deposit = _add_training_invoice(app, person, 143, datetime(2026, 1, 12, 12), [
        _manual("course_ffk_deposit", "100.00"),
    ])
    nonunique_deposit = _context(app, args)
    assert _invoice_ids(nonunique_deposit["related_invoice_rows"]) == [full]
    assert nonunique_deposit["ambiguous_invoice_rows"] == []
    assert deposit not in nonunique_deposit["filtered_invoice_ids"]
    assert second_deposit not in nonunique_deposit["filtered_invoice_ids"]
    assert nonunique_deposit["invoice_count"] == 1

    second_full = _add_training_invoice(app, person, 144, datetime(2026, 1, 13, 12), [
        _manual("course_ffk", "230.00"),
    ])
    ambiguous = _context(app, args)
    assert ambiguous["related_invoice_rows"] == []
    assert _invoice_ids(ambiguous["ambiguous_invoice_rows"]) == [full, second_full]
    assert ambiguous["filtered_invoice_ids"] == {full, second_full}
    assert ambiguous["invoice_count"] == 2
    assert deposit not in ambiguous["filtered_invoice_ids"]
    assert second_deposit not in ambiguous["filtered_invoice_ids"]
    assert ambiguous["training_invoice_summary"]["count"] == 2
    _assert_amounts(
        ambiguous["training_invoice_summary"], "positive",
        net="460.00", gross="460.00",
    )
    assert ambiguous["training_ambiguous_invoice_summary"]["count"] == 2
    _assert_amounts(
        ambiguous["training_ambiguous_invoice_summary"], "positive",
        net="460.00", gross="460.00",
    )
    for row in ambiguous["ambiguous_invoice_rows"]:
        assert row["row_type"] == "ambiguous_invoice"
        assert row["entry_ids"] == []
        assert "Mehrere Kursbuchungen: Zuordnung mehrdeutig" in row["assignment_note"]
        assert ZERO_JUMP_NOTE in row["assignment_note"]

    outside_full = _add_training_invoice(app, person, 145, datetime(2026, 2, 1, 12), [
        _manual("course_ffk", "230.00"),
    ])
    january = _context(app, args + [("from", "2026-01-01"), ("to", "2026-01-31")])
    assert _invoice_ids(january["ambiguous_invoice_rows"]) == [full, second_full]
    assert outside_full not in january["filtered_invoice_ids"]
    assert january["invoice_count"] == 2
    all_dates = _context(app, args)
    assert _invoice_ids(all_dates["ambiguous_invoice_rows"]) == [full, second_full, outside_full]
    assert all_dates["invoice_count"] == 3
    _assert_amounts(
        all_dates["training_ambiguous_invoice_summary"], "saldo",
        net="690.00", gross="690.00",
    )
    assert standalone_ek2 not in all_dates["filtered_invoice_ids"]


def test_negative_and_zero_refresh_summaries_match_html_and_pdf(training_app, monkeypatch):
    from test_statistics_amount_summaries import _expected_rows, _summaries

    app, _fixture = training_app
    negative_person = _add_person(app, "Negativ", "Refresh")
    zero_person = _add_person(app, "Null", "Refresh")
    negative = _add_training_invoice(app, negative_person, 150, datetime(2026, 9, 1, 12), [
        _manual(
            "course_refresh", "-50.00", net="-40.00", vat="-10.00", vat_rate="19.00",
        ),
    ])
    zero = _add_training_invoice(app, zero_person, 151, datetime(2026, 9, 2, 12), [
        _manual("course_refresh", "0.00"),
    ])
    client = _admin_client(app)

    for person, invoice_id, seq, kind in (
        (negative_person, negative, 150, "negative"),
        (zero_person, zero, 151, "zero"),
    ):
        args = [
            ("status_code", "__training_classic__"),
            ("person_id", str(person)),
            ("show_net", "1"), ("show_vat", "1"),
        ]
        context = _context(app, args)
        assert context["matched_entries"] == []
        assert _invoice_ids(context["related_invoice_rows"]) == [invoice_id]
        assert context["ambiguous_invoice_rows"] == []
        assert context["invoice_count"] == 1
        row = context["related_invoice_rows"][0]
        assert row["entry_ids"] == []
        assert row["invoice_number"] == f"2026-Refresh-Kurs #{seq}"
        summary = context["training_invoice_summary"]
        assert summary["count"] == 1
        if kind == "negative":
            assert (summary["positive_count"], summary["negative_count"], summary["zero_count"]) == (0, 1, 0)
            _assert_amounts(summary, "positive", net="0.00", gross="0.00")
            _assert_amounts(summary, "negative", net="-40.00", vat="-10.00", gross="-50.00")
            _assert_amounts(summary, "saldo", net="-40.00", vat="-10.00", gross="-50.00")
            assert (row["net"], row["vat"], row["gross"]) == (D("-40.00"), D("-10.00"), D("-50.00"))
        else:
            assert (summary["positive_count"], summary["negative_count"], summary["zero_count"]) == (0, 0, 1)
            _assert_amounts(summary, "positive", net="0.00", gross="0.00")
            _assert_amounts(summary, "negative", net="0.00", gross="0.00")
            _assert_amounts(summary, "saldo", net="0.00", gross="0.00")
            assert row["gross"] == D("0.00")

        expected_summary = _expected_rows(summary)
        query = urlencode(args)
        html = client.get("/loads/statistics?" + query).get_data(as_text=True)
        assert _summaries(html)["training-invoices"] == expected_summary
        assert f"2026-Refresh-Kurs #{seq}" in html
        assert f'data-invoice-id="{invoice_id}"' in html
        for compact in (False, True):
            suffix = "&compact=1" if compact else ""
            pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, query + suffix)
            assert pdf_bytes.startswith(b"%PDF")
            assert _summaries(pdf_html)["training-invoices"] == expected_summary
            assert f"2026-Refresh-Kurs #{seq}" in pdf_html
            assert f'data-invoice-id="{invoice_id}"' in pdf_html
            assert_operational_tiles(document, expected_invoice_count=1)


def test_direct_load_relation_keeps_priority_and_is_not_duplicated(training_app):
    app, fixture = training_app
    alice = fixture["alice_id"]
    zero_jump = _add_training_invoice(app, alice, 141, datetime(2026, 4, 1, 12), [
        _manual("course_ffk", "230.00"),
    ])
    direct = _add_training_invoice(app, alice, 142, datetime(2026, 4, 2, 12), [
        _manual("course_refresh", "200.00"),
        {"entry_id": fixture["entries"]["ek1"], "amount": "10.00"},
    ])
    args = [("status_code", "__training_classic__"), ("person_id", str(alice))]

    context = _context(app, args)
    displayed = _invoice_ids(_all_invoice_rows(context))
    assert len(displayed) == len(set(displayed)) == 2
    assert set(displayed) == {zero_jump, direct}
    assert context["ambiguous_invoice_rows"] == []
    zero_row = next(row for row in context["related_invoice_rows"] if row["invoice_id"] == zero_jump)
    direct_row = next(row for row in context["related_invoice_rows"] if row["invoice_id"] == direct)
    assert zero_row["entry_ids"] == []
    assert ZERO_JUMP_NOTE in zero_row["assignment_note"]
    assert direct_row["entry_ids"] == [fixture["entries"]["ek1"]]
    assert ZERO_JUMP_NOTE not in direct_row["assignment_note"]
    assert "Direkte LoadEntry-Verknüpfung" in direct_row["assignment_note"]

    for dimension, value in (("airfield_id", fixture["nord_id"]),):
        filtered = _context(app, args + [(dimension, str(value))])
        assert _invoice_ids(filtered["related_invoice_rows"]) == [direct]
        assert filtered["ambiguous_invoice_rows"] == []
        assert filtered["filtered_invoice_ids"] == {direct}
        assert filtered["related_invoice_rows"][0]["entry_ids"] == [fixture["entries"]["ek1"]]


def test_zero_jump_relation_queries_stay_constant_when_scaling(training_app):
    from sqlalchemy import event

    from app import db
    from app.routes.load import _build_training_invoice_rows

    app, fixture = training_app
    first = _add_training_invoice(app, fixture["alice_id"], 141, datetime(2026, 5, 1, 12), [
        _manual("course_ffk", "230.00"),
    ])
    args = MultiDict([("status_code", "__training_classic__")])
    statements = []

    def before_cursor_execute(_conn, _cursor, statement, _parameters, _context, _executemany):
        statements.append(statement)

    def counted():
        db.session.remove()
        del statements[:]
        with app.test_request_context("/loads/statistics"):
            rows, ambiguous = _build_training_invoice_rows([], args)
        assert ambiguous == []
        return rows, len(statements)

    with app.app_context():
        # Einmal aufwärmen, damit zentrale Kursnamen-Caches beide Messungen gleich behandeln.
        with app.test_request_context("/loads/statistics"):
            _build_training_invoice_rows([], args)
        event.listen(db.engine, "before_cursor_execute", before_cursor_execute)
        try:
            one_rows, one_count = counted()
            second = _add_training_invoice(app, fixture["bob_id"], 142, datetime(2026, 5, 2, 12), [
                _manual("course_refresh", "180.00"),
            ])
            two_rows, two_count = counted()
        finally:
            event.remove(db.engine, "before_cursor_execute", before_cursor_execute)

    assert _invoice_ids(one_rows) == [first]
    assert set(_invoice_ids(two_rows)) == {first, second}
    assert one_count == two_count, (one_count, two_count)
    assert one_count <= 20, one_count


def _context_without_zero_jump(app, args, monkeypatch):
    from app.routes import load as load_routes

    with monkeypatch.context() as patch:
        patch.setattr(
            load_routes, "_add_zero_jump_classic_course_relations",
            lambda *_args, **_kwargs: None,
        )
        return _context(app, args)


def test_aff_zero_jump_invoice_filter_scope_and_operational_sums(training_app, monkeypatch):
    app, fixture = training_app
    person_id = _add_person(app, "AFF", "OhneSprung")
    service_day = datetime(2026, 12, 22, 12)
    invoice_id = _add_training_invoice(
        app, person_id, 225, service_day,
        [_manual("course_aff", "1600.00")], service_date=service_day.date(),
    )
    draft_id = _add_training_invoice(
        app, person_id, 226, service_day,
        [_manual("course_aff", "999.00")], stage="draft",
    )
    deleted_id = _add_training_invoice(
        app, person_id, 227, service_day,
        [_manual("course_aff", "999.00")], deleted=True,
    )
    candidate_ids = {invoice_id, draft_id, deleted_id}

    def selected(context):
        return context["filtered_invoice_ids"] & candidate_ids

    expected_by_token = {
        "__training_aff__": {invoice_id},
        "__training_all__": {invoice_id},
        "__training_classic__": set(),
        "__training_student_plain__": set(),
    }
    for token, expected in expected_by_token.items():
        args = [("status_code", token), ("person_id", str(person_id))]
        context = _context(app, args)
        baseline = _context_without_zero_jump(app, args, monkeypatch)
        assert selected(context) == expected
        assert context["invoice_count"] == len(expected)
        assert _operational_signature(context) == _operational_signature(baseline)
        assert context["total_loads"] == context["total_entries"] == 0
        if not expected:
            continue
        assert context["ambiguous_invoice_rows"] == []
        assert len(context["related_invoice_rows"]) == 1
        row = context["related_invoice_rows"][0]
        assert row["invoice_id"] == invoice_id
        assert row["entry_ids"] == []
        assert row["course_codes"] == ["course_aff"]
        assert (row["net"], row["vat"], row["gross"]) == (
            D("1600.00"), D("0.00"), D("1600.00"),
        )
        assert ZERO_JUMP_NOTE in row["assignment_note"]
        assert context["training_invoice_summary"]["saldo_gross"] == D("1600.00")
        assert context["training_position_summary"]["saldo_gross"] == D("1600.00")
        assert context["training_position_summary"]["count"] == 1

    other_person = _context(app, [
        ("status_code", "__training_aff__"),
        ("person_id", str(fixture["bob_id"])),
    ])
    assert selected(other_person) == set()

    aff_args = [("status_code", "__training_aff__"), ("person_id", str(person_id))]
    matching_date = _context(app, aff_args + [
        ("from", "2026-12-22"), ("to", "2026-12-22"),
    ])
    assert selected(matching_date) == {invoice_id}
    outside_date = _context(app, aff_args + [
        ("from", "2026-12-23"), ("to", "2026-12-23"),
    ])
    assert selected(outside_date) == set()

    from app.models.aircraft import Aircraft
    with app.app_context():
        aircraft_id = Aircraft.query.first().id
    for dimension, value in (("airfield_id", fixture["nord_id"]), ("aircraft_id", aircraft_id)):
        located = _context(app, aff_args + [(dimension, str(value))])
        assert selected(located) == set()
        assert located["matched_entries"] == []

    repeated = _context(app, [
        ("status_code", "__training_aff__"),
        ("status_code", "__training_aff__"),
        ("person_id", str(person_id)),
    ])
    assert selected(repeated) == {invoice_id}
    assert repeated["invoice_count"] == 1


def test_aff_zero_jump_invoice_html_pdf_full_amount_and_information_line(training_app, monkeypatch):
    app, _fixture = training_app
    person_id = _add_person(app, "AFF", "PdfOhneSprung")
    service_day = datetime(2026, 12, 22, 12)
    invoice_id = _add_training_invoice(
        app, person_id, 225, service_day,
        [_manual("course_aff", "1600.00")], service_date=service_day.date(),
    )
    information_header = (
        "Vollständige zugehörige Rechnungen – nur zur Information, nicht addieren"
    )

    for token in ("__training_aff__", "__training_all__"):
        args = [("status_code", token), ("person_id", str(person_id))]
        query = urlencode(args)
        context = _context(app, args)
        assert len(context["related_invoice_rows"]) == 1
        html = _admin_client(app).get("/loads/statistics?" + query).get_data(as_text=True)
        assert_html_tile(html, "Rechnungen", 1, "text-muted", "fs-3 fw-bold")
        assert f'data-invoice-id="{invoice_id}"' in html
        assert "1.600,00" in html
        assert information_header in html
        assert "data-statistics-training-position-categories" in html
        assert ZERO_JUMP_NOTE in html

        for compact in (False, True):
            suffix = "&compact=1" if compact else ""
            pdf_html, document, pdf_bytes = render_statistics_pdf(
                app, monkeypatch, query + suffix,
            )
            assert pdf_bytes.startswith(b"%PDF")
            assert f'data-invoice-id="{invoice_id}"' in pdf_html
            assert "1.600,00" in pdf_html
            assert information_header in pdf_html
            assert "data-statistics-training-position-categories" in pdf_html
            assert ZERO_JUMP_NOTE in pdf_html
            assert_operational_tiles(document, expected_invoice_count=1)


def test_aff_invoice_with_existing_jumps_is_not_duplicated(training_app, monkeypatch):
    app, fixture = training_app
    args = [
        ("status_code", "__training_aff__"),
        ("person_id", str(fixture["alice_id"])),
    ]
    context = _context(app, args)
    baseline = _context_without_zero_jump(app, args, monkeypatch)
    invoice_id = fixture["manual_invoice_id"]

    assert context["filtered_invoice_ids"] == baseline["filtered_invoice_ids"] == {invoice_id}
    assert context["invoice_count"] == baseline["invoice_count"] == 1
    assert len(context["related_invoice_rows"]) == 1
    assert context["ambiguous_invoice_rows"] == []
    assert context["training_invoice_summary"]["saldo_gross"] == D("100.00")
    assert context["training_position_summary"]["saldo_gross"] == D("100.00")
    assert context["training_position_summary"]["count"] == 1
    assert context["training_position_summary"]["count"] == baseline["training_position_summary"]["count"]
    assert context["total_entries"] == baseline["total_entries"] > 0
    assert _operational_signature(context) == _operational_signature(baseline)
