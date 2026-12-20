"""Rechnungsartenfilter: zentrale Klassifizierung und identische Exporte.

Alle Integrationstests verwenden ausschliesslich eine temporaere Testdatenbank.
"""
import csv
import io
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.constants import DEPOSIT_COURSE_CODES, FULL_COURSE_CODES
from app.routes.billing import (
    _invoice_category,
    _invoice_has_deposit_items,
    _parse_invoice_list_filters,
)


def _item(code=None, *, source="manual", load_status=None, linked=False):
    load_entry = (
        SimpleNamespace(load=SimpleNamespace(status=load_status))
        if linked else None
    )
    return SimpleNamespace(
        item_source=source,
        manual_position_code=code,
        load_entry_id=1 if linked else None,
        load_entry=load_entry,
    )


def _load_item(status="completed"):
    return _item(source="load", load_status=status, linked=True)


def _invoice(items, *, document_type="invoice", pricing_period_id=None):
    return SimpleNamespace(
        items=items,
        document_type=document_type,
        pricing_period_id=pricing_period_id,
    )


@pytest.mark.parametrize("source", ["all", "loads", "manual", "course", "membership"])
def test_invoice_source_parser_accepts_all_five_options(source):
    assert _parse_invoice_list_filters({"invoice_source": source})["invoice_source"] == source


def test_invoice_source_parser_rejects_unknown_option():
    assert _parse_invoice_list_filters({"invoice_source": "unknown"})["invoice_source"] == "all"


def test_deposit_filter_parser_is_off_by_default_and_accepts_only_enabled_value():
    for args in ({}, {"deposit_only": ""}, {"deposit_only": "0"}, {"deposit_only": "invalid"}):
        assert _parse_invoice_list_filters(args)["deposit_only"] is False
    assert _parse_invoice_list_filters({"deposit_only": "1"})["deposit_only"] is True


def test_deposit_marker_predicate_uses_only_deposit_course_codes():
    for code in DEPOSIT_COURSE_CODES:
        assert _invoice_has_deposit_items(_invoice([_item(code)]))
    for code in FULL_COURSE_CODES | {"manual", "membership"}:
        assert not _invoice_has_deposit_items(_invoice([_item(code)]))
    assert not _invoice_has_deposit_items(_invoice([_item(None)]))
    assert not _invoice_has_deposit_items(_invoice([]))


@pytest.mark.parametrize("code", sorted(FULL_COURSE_CODES | DEPOSIT_COURSE_CODES))
def test_every_course_and_deposit_code_is_course(code):
    assert _invoice_category(_invoice([_item(code)])) == "course"


@pytest.mark.parametrize(
    ("document_type", "code"),
    [("membership", "manual"), ("invoice", "membership")],
)
def test_membership_header_or_historical_item_marker(document_type, code):
    invoice = _invoice([_item(code)], document_type=document_type)
    assert _invoice_category(invoice) == "membership"


def test_completed_load_and_plain_manual_invoice():
    assert _invoice_category(_invoice([_load_item("completed")])) == "loads"
    assert _invoice_category(_invoice([_item("manual"), _item("manual")])) == "manual"


def test_manual_additions_do_not_change_strong_type():
    cases = [
        (_invoice([_load_item(), _item("manual")]), "loads"),
        (_invoice([_item("course_ergaenz"), _item("manual")]), "course"),
        (_invoice([_item("membership"), _item("manual")]), "membership"),
        (_invoice([_item("manual")], document_type="membership"), "membership"),
    ]
    assert [_invoice_category(invoice) for invoice, _ in cases] == [
        expected for _, expected in cases
    ]


def test_ambiguous_or_unclear_invoices_have_no_category():
    invoices = [
        _invoice([]),
        _invoice([_load_item(), _item("course_gk")]),
        _invoice([_item("course_aff"), _item("membership")]),
        _invoice([_load_item()], document_type="membership"),
        _invoice([_load_item("open")]),
        _invoice([_load_item("completed"), _load_item("open")]),
        _invoice([_item("manual")], pricing_period_id=7),
        _invoice([_item(None)]),
        _invoice([_item("unknown")]),
        _invoice([_item("manual")], document_type="unknown"),
        _invoice([_item(source="load")]),
    ]
    assert [_invoice_category(invoice) for invoice in invoices] == [None] * len(invoices)


@pytest.fixture()
def invoice_type_app(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    (runtime / "secrets").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime / "manifest_test.db"))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")

    from app import create_app, db
    from app.models.aircraft import Aircraft
    from app.models.billing_config import BillingConfig, BillingPrice, BillingPricePeriod
    from app.models.flugplatz import Flugplatz
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person
    from app.models.status_definition import StatusDefinition

    app = create_app()
    app.config.update(TESTING=True)
    with app.app_context():
        db.session.remove()
        db.drop_all()
        db.create_all()
        db.session.add(BillingConfig(
            company_name="Testverein", street="Testweg 1", zip_code="12345", city="Teststadt"
        ))
        period = BillingPricePeriod(id=7, name="Testpreise", valid_from=date(2020, 1, 1))
        db.session.add(period)
        db.session.flush()
        db.session.add(BillingPrice(
            period_id=period.id, status_code="Verein", height_m=3000,
            price_eur=Decimal("35.00"), ku_credit_payout_basis="gross",
        ))
        db.session.add(StatusDefinition(
            code="Verein", label="Verein", sort_order=10, vat_rate=Decimal("0.00"),
            is_active=True, valid_from=datetime(2020, 1, 1),
        ))
        airfield = Flugplatz(name="Testplatz", active=True)
        aircraft = Aircraft(
            type="Test", registration="D-TYPE", seats=4, default_height=3000, active=True
        )
        person = Person(
            first_name="Filter", last_name="Person", phone="123",
            email="filter@example.org", weight_kg=80,
        )
        db.session.add_all([airfield, aircraft, person])
        db.session.flush()

        seq_to_id = {}
        amounts = {}

        def add_invoice(seq, specs, *, document_type="invoice", deleted=False):
            # Nummernblock ab 900001 ausschließlich für künstliche Fixtures.
            # Der Offset erhält ausschließlich synthetische Beträge und Datumswerte.
            offset = seq - 900000
            created = datetime(2026, 1, 1) + timedelta(days=offset)
            invoice = Invoice(
                person_id=person.id, stage="final", seq_number=seq, invoice_year=2026,
                document_type=document_type,
                membership_year=2026 if document_type == "membership" else None,
                pricing_period_id=None, created_at=created, service_date=created.date(),
                payment_state="open", payment_method="cash", is_paid=False,
                prepaid_voucher_amount=Decimal("0.00"), total_amount=Decimal(offset),
                is_deleted=deleted, deleted_at=created if deleted else None,
                deleted_reason="Teststorno" if deleted else None,
            )
            db.session.add(invoice)
            db.session.flush()
            share = (Decimal(offset) / Decimal(len(specs))).quantize(Decimal("0.01"))
            for kind, value in specs:
                load_entry_id = None
                source = "manual"
                code = value
                if kind == "load":
                    load = Load(
                        load_number=seq, status=value, height_m=3000, actual_time=created,
                        airfield_id=airfield.id, aircraft_id=aircraft.id,
                        pricing_model_id=period.id,
                    )
                    db.session.add(load)
                    db.session.flush()
                    entry = LoadEntry(
                        load_id=load.id, person_id=person.id, seat=1,
                        status_code="Verein", height_m=3000, gear_rental=False,
                        billed=value == "completed",
                        billed_at=created if value == "completed" else None,
                    )
                    db.session.add(entry)
                    db.session.flush()
                    load_entry_id = entry.id
                    source = "load"
                    code = None
                db.session.add(InvoiceItem(
                    invoice_id=invoice.id, load_entry_id=load_entry_id,
                    item_source=source, manual_position_code=code,
                    amount=share, net_amount=share, vat_amount=Decimal("0.00"),
                    vat_rate=Decimal("0.00"), quantity=Decimal("1"),
                    unit_price_gross=share, description=f"Position {seq}",
                ))
            seq_to_id[seq] = invoice.id
            amounts[seq] = Decimal(offset)

        add_invoice(900001, [("load", "completed")])
        add_invoice(900002, [("manual", "manual")])
        for seq in (900066, 900067, 900068):
            add_invoice(seq, [("manual", "course_ergaenz")])
        add_invoice(900069, [("manual", "course_ek2_deposit")])
        add_invoice(900070, [("manual", "membership")], document_type="membership")
        add_invoice(900071, [("load", "completed"), ("manual", "manual")])
        add_invoice(900072, [("manual", "course_ffk"), ("manual", "manual")])
        add_invoice(900073, [("manual", "membership"), ("manual", "manual")],
                    document_type="membership")
        add_invoice(900074, [("load", "completed"), ("manual", "course_gk")])
        add_invoice(900075, [("manual", "course_aff"), ("manual", "membership")])
        add_invoice(900076, [("load", "open")])
        for seq, code in zip(
            range(900077, 900083),
            ("course_ek1", "course_ek2", "course_gk", "course_aff", "course_ffk", "course_refresh"),
        ):
            add_invoice(seq, [("manual", code)])
        add_invoice(900083, [("manual", "course_ek1")], deleted=True)
        add_invoice(900084, [("manual", "course_aff_deposit")])

        # Separate, unveraenderte Abrechnungsvorschau: kein Rechnungsdatensatz.
        preview_created = datetime(2026, 6, 15, 10, 0)
        preview_load = Load(
            load_number=900, status="completed", height_m=3000, actual_time=preview_created,
            airfield_id=airfield.id, aircraft_id=aircraft.id, pricing_model_id=period.id,
        )
        db.session.add(preview_load)
        db.session.flush()
        preview_entry = LoadEntry(
            load_id=preview_load.id, person_id=person.id, seat=1,
            status_code="Verein", height_m=3000, gear_rental=False, billed=False,
        )
        db.session.add(preview_entry)
        db.session.commit()
        fixture_ids = {
            "seq_to_id": seq_to_id,
            "amounts": amounts,
            "person_id": person.id,
            "preview_entry_id": preview_entry.id,
        }

    yield app, fixture_ids
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


def _admin_client(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    return client


def _ids_for_sequences(fixture_ids, sequences):
    return [fixture_ids["seq_to_id"][seq] for seq in sequences]


def _visible_invoice_ids(response):
    html = response.get_data(as_text=True)
    return [int(value) for value in re.findall(r"<tr[^>]+data-inv-id=\"(\d+)\"", html)]


def _running_numbers(html):
    return [
        int(value) for value in re.findall(
            r"<td class=\"[^\"]*invoice-running-number[^\"]*\"[^>]*>\s*(\d+)\s*</td>",
            html,
        )
    ]


def _combined_params(fixture_ids, source="course", sort="inv_asc"):
    return {
        "invoice_source": source,
        "invoice_year": "2026",
        "status": "open",
        "payment": "cash",
        "person_id": str(fixture_ids["person_id"]),
        "person": "Filter",
        "text": "Filter",
        "sort": sort,
        "period": "range",
        "from": "2026-01-01",
        "to": "2027-01-01",
        "invoice_from": "2026-01-01",
        "invoice_to": "2027-01-01",
        "delta_scope": "visible",
    }

@pytest.mark.parametrize(
    ("source", "sequences"),
    [
        ("all", [900001, 900002, *range(900066, 900083), 900084]),
        ("loads", [900001, 900071]),
        ("manual", [900002]),
        ("course", [900066, 900067, 900068, 900069, 900072, *range(900077, 900083), 900084]),
        ("membership", [900070, 900073]),
    ],
)
def test_all_five_invoice_type_filters(invoice_type_app, source, sequences):
    app, fixture_ids = invoice_type_app
    response = _admin_client(app).get(
        "/billing/invoices",
        query_string={"invoice_source": source, "sort": "inv_asc"},
    )
    assert response.status_code == 200
    assert _visible_invoice_ids(response) == _ids_for_sequences(fixture_ids, sequences)
    html = response.get_data(as_text=True)
    assert f"Angezeigte Rechnungen: {len(sequences)}" in html
    assert _running_numbers(html) == list(range(1, len(sequences) + 1))
    assert 'id="filterDepositOnly"' in html
    assert "Alle Rechnungen" in html
    assert "Nur Anzahlungsrechnungen" in html
    for label in ("Alle", "Load", "Manuell", "Ausbildungskurs", "Beitrag"):
        assert f">{label}</a>" in html
    if source == "all":
        assert "3 nicht eindeutig zuordenbare Rechnung(en)" in html
        assert fixture_ids["seq_to_id"][900083] not in _visible_invoice_ids(response)
    else:
        assert "nicht eindeutig zuordenbare Rechnung(en)" not in html


def test_cancelled_overview_remains_separate(invoice_type_app):
    app, fixture_ids = invoice_type_app
    response = _admin_client(app).get("/billing/invoices/cancelled")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "#900083" in html
    assert fixture_ids["seq_to_id"][900083] not in _visible_invoice_ids(
        _admin_client(app).get("/billing/invoices?invoice_source=all")
    )


def test_type_filter_combines_with_narrow_invoice_date(invoice_type_app):
    app, fixture_ids = invoice_type_app
    params = _combined_params(fixture_ids)
    params.update(invoice_from="2026-03-09", invoice_to="2026-03-09")
    response = _admin_client(app).get("/billing/invoices", query_string=params)
    assert response.status_code == 200
    assert _visible_invoice_ids(response) == _ids_for_sequences(fixture_ids, [900067])


def test_empty_filter_shows_zero_count_and_no_running_numbers(invoice_type_app):
    app, _ = invoice_type_app
    response = _admin_client(app).get(
        "/billing/invoices",
        query_string={"invoice_source": "course", "invoice_year": "1999"},
    )
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Angezeigte Rechnungen: 0" in html
    assert _running_numbers(html) == []
    assert "Keine Rechnungen entsprechen den aktuellen Filtern." in html


def _csv_export_result(response, fixture_ids):
    rows = csv.reader(io.StringIO(response.data.decode("utf-8-sig")), delimiter=";")
    invoice_ids = []
    running_numbers = []
    gross = Decimal("0.00")
    summaries = {}
    for row in rows:
        if len(row) >= 8 and row[0].isdigit() and row[1].isdigit() and row[2].isdigit():
            running_numbers.append(int(row[0]))
            seq = int(row[2])
            assert int(row[1]) == 2026
            invoice_ids.append(fixture_ids["seq_to_id"][seq])
            gross += Decimal(row[7].replace(",", "."))
        elif len(row) >= 2 and row[0] in {
            "Offen fakturiert", "Noch nicht fakturiert", "GESAMTSUMME abrechenbar"
        }:
            summaries[row[0]] = Decimal(row[1].replace(",", "."))
    assert running_numbers == list(range(1, len(invoice_ids) + 1))
    return invoice_ids, gross, summaries


def _xlsx_export_result(response, fixture_ids):
    from openpyxl import load_workbook

    workbook = load_workbook(io.BytesIO(response.data), data_only=True)
    sheet = workbook.active
    invoice_ids = []
    running_numbers = []
    gross = Decimal("0.00")
    summaries = {}
    for row in sheet.iter_rows(min_row=2, values_only=True):
        if all(isinstance(row[index], (int, float)) for index in (0, 1, 2)):
            running_numbers.append(int(row[0]))
            seq = int(row[2])
            assert int(row[1]) == 2026
            invoice_ids.append(fixture_ids["seq_to_id"][seq])
            gross += Decimal(str(row[7]))
        elif row[0] in {
            "Offen fakturiert", "Noch nicht fakturiert", "GESAMTSUMME abrechenbar"
        }:
            summaries[row[0]] = Decimal(str(row[1]))
    assert running_numbers == list(range(1, len(invoice_ids) + 1))
    return invoice_ids, gross, summaries


@pytest.mark.parametrize("sort", ["inv_asc", "inv_desc"])
@pytest.mark.parametrize(
    ("source", "sequences", "deposit_only"),
    [
        ("all", [900001, 900002, *range(900066, 900083), 900084], False),
        ("loads", [900001, 900071], False),
        ("manual", [900002], False),
        ("course", [900066, 900067, 900068, 900069, 900072, *range(900077, 900083), 900084], False),
        ("membership", [900070, 900073], False),
        ("course", [900069, 900084], True),
    ],
)
def test_overview_pdf_csv_xlsx_have_identical_ids_order_and_sums(
    invoice_type_app, monkeypatch, sort, source, sequences, deposit_only
):
    app, fixture_ids = invoice_type_app
    client = _admin_client(app)
    params = _combined_params(fixture_ids, source=source, sort=sort)
    if deposit_only:
        params["deposit_only"] = "1"
    sequences = list(sequences)
    if sort == "inv_desc":
        sequences.reverse()
    expected_ids = _ids_for_sequences(fixture_ids, sequences)
    expected_subtotal = sum(
        (fixture_ids["amounts"][seq] for seq in sequences), Decimal("0.00")
    )

    overview = client.get("/billing/invoices", query_string=params)
    assert overview.status_code == 200
    assert _visible_invoice_ids(overview) == expected_ids
    html = overview.get_data(as_text=True)
    assert f"Angezeigte Rechnungen: {len(expected_ids)}" in html
    assert _running_numbers(html) == list(range(1, len(expected_ids) + 1))
    if deposit_only:
        assert "deposit_only=1" in html
        assert '<option value="1" selected>Nur Anzahlungsrechnungen</option>' in html
    visible_amounts = re.findall(
        r"<tr[^>]*data-inv-id=\"\d+\"[^>]*data-amount=\"([0-9.]+)\"", html
    )
    assert sum((Decimal(value) for value in visible_amounts), Decimal("0.00")) == expected_subtotal

    import app.routes.billing as billing_routes

    captured = {}
    real_render = billing_routes.render_template

    def capturing_render(template, **context):
        if template == "billing/invoice_list_pdf.html":
            captured["ids"] = [invoice.id for invoice in context["invoices"]]
            captured["subtotal"] = context["filtered_invoice_subtotal"]
        return real_render(template, **context)

    def fake_pdf(html, base_dir=None):
        captured["html"] = html
        return b"%PDF-1.4\nTest", None

    monkeypatch.setattr(billing_routes, "render_template", capturing_render)
    monkeypatch.setattr(billing_routes, "generate_pdf_from_html", fake_pdf)
    pdf = client.get("/billing/invoices/pdf", query_string=params)
    assert pdf.status_code == 200
    assert captured["ids"] == expected_ids
    assert captured["subtotal"] == expected_subtotal
    assert f"Angezeigte Rechnungen: {len(expected_ids)}" in captured["html"]
    assert _running_numbers(captured["html"]) == list(range(1, len(expected_ids) + 1))
    if deposit_only:
        assert "Anzahlungsfilter: nur Anzahlungsrechnungen" in captured["html"]
    if source == "all":
        assert "3 nicht eindeutig zuordenbare Rechnung(en)" in captured["html"]
    else:
        source_label = {
            "loads": "Load",
            "manual": "Manuell",
            "course": "Ausbildungskurs",
            "membership": "Beitrag",
        }[source]
        assert f"Quelle: {source_label}" in captured["html"]

    csv_response = client.get("/billing/invoices/export/csv", query_string=params)
    assert csv_response.status_code == 200
    csv_ids, csv_gross, csv_summaries = _csv_export_result(csv_response, fixture_ids)
    assert csv_ids == expected_ids
    assert csv_gross == expected_subtotal
    assert csv_summaries["Offen fakturiert"] == expected_subtotal
    assert csv_summaries["GESAMTSUMME abrechenbar"] == expected_subtotal

    xlsx_response = client.get("/billing/invoices/export/xlsx", query_string=params)
    assert xlsx_response.status_code == 200
    xlsx_ids, xlsx_gross, xlsx_summaries = _xlsx_export_result(xlsx_response, fixture_ids)
    assert xlsx_ids == expected_ids
    assert xlsx_gross == expected_subtotal
    assert xlsx_summaries["Offen fakturiert"] == expected_subtotal
    assert xlsx_summaries["GESAMTSUMME abrechenbar"] == expected_subtotal

def test_all_pdf_contains_ambiguity_warning(invoice_type_app, monkeypatch):
    app, _ = invoice_type_app
    import app.routes.billing as billing_routes

    captured = {}

    def fake_pdf(html, base_dir=None):
        captured["html"] = html
        return b"%PDF-1.4\nTest", None

    monkeypatch.setattr(billing_routes, "generate_pdf_from_html", fake_pdf)
    response = _admin_client(app).get(
        "/billing/invoices/pdf",
        query_string={"invoice_source": "all", "sort": "inv_asc"},
    )
    assert response.status_code == 200
    assert "3 nicht eindeutig zuordenbare Rechnung(en)" in captured["html"]
    assert "keine automatische Umklassifizierung" in captured["html"]


def test_type_filters_leave_preview_delta_and_kpi_formulas_unchanged(invoice_type_app):
    app, fixture_ids = invoice_type_app
    from app.models.invoice_item import InvoiceItem
    from app.routes.billing import _build_invoice_list_context

    with app.test_request_context("/billing/invoices"):
        from flask import session

        session["is_admin"] = True
        contexts = {}
        for source in ("all", "loads", "manual", "course", "membership"):
            ctx = _build_invoice_list_context(
                period="all",
                filters={"invoice_source": source, "sort": "inv_asc"},
                delta_scope="visible",
            )
            contexts[source] = ctx
            assert len(ctx["billable_rows"]) == 1
            row = ctx["billable_rows"][0]
            assert row["person"].id == fixture_ids["person_id"]
            assert row["amount"] == Decimal("35.00")
            assert row["count"] == 1
            assert ctx["sum_billable_uninvoiced"] == Decimal("35.00")
            assert ctx["delta"] == ctx["sum_billable"] - ctx["sum_open_invoices"]
            assert ctx["sum_total"] == (
                ctx["sum_paid"] + ctx["sum_open_invoices"] + ctx["sum_billable_uninvoiced"]
            )
            assert ctx["filtered_invoice_subtotal"] == sum(
                (invoice.total_amount for invoice in ctx["invoices"]), Decimal("0.00")
            )

        preview_signatures = {
            (
                ctx["billable_rows"][0]["person"].id,
                ctx["billable_rows"][0]["amount"],
                ctx["billable_rows"][0]["count"],
            )
            for ctx in contexts.values()
        }
        assert preview_signatures == {(fixture_ids["person_id"], Decimal("35.00"), 1)}
        assert InvoiceItem.query.filter_by(
            load_entry_id=fixture_ids["preview_entry_id"]
        ).count() == 0


def test_browser_sort_and_filter_paths_update_running_numbers_and_count():
    template = Path(__file__).parents[1] / "app" / "templates" / "billing" / "invoice_list.html"
    source = template.read_text(encoding="utf-8")
    sort_match = re.search(r"function applySort\(\) \{(?P<body>.*?)\n  \}", source, re.DOTALL)
    subtotal_match = re.search(
        r"function updateFilteredSubtotal\(\) \{(?P<body>.*?)\n  \}", source, re.DOTALL
    )
    filter_match = re.search(r"function applyFilters\(\) \{(?P<body>.*?)\n  \}", source, re.DOTALL)
    assert sort_match and subtotal_match and filter_match

    sort_body = sort_match.group("body")
    assert "visible.forEach((row, index)" in sort_body
    assert "tbody.appendChild(row);" in sort_body
    assert 'row.querySelector(".invoice-running-number")' in sort_body
    assert "numberCell.textContent = String(index + 1);" in sort_body

    subtotal_body = subtotal_match.group("body")
    assert 'const visibleRows = rows.filter(r => r.style.display !== "none");' in subtotal_body
    assert "visibleCountLabel.textContent = `Angezeigte Rechnungen: ${visibleRows.length}`;" in subtotal_body

    filter_body = filter_match.group("body")
    assert filter_body.index("applySort();") < filter_body.index("updateFilteredSubtotal();")
    assert '<td colspan="5" class="text-end">Teilsumme (gefilterte Ansicht)</td>' in source


def test_deposit_filter_urls_and_server_reload_are_wired():
    template = Path(__file__).parents[1] / "app" / "templates" / "billing" / "invoice_list.html"
    source = template.read_text(encoding="utf-8")
    assert source.count("deposit_only=f_deposit_only") == 13
    assert source.count('name="deposit_only" value="{{ f_deposit_only }}"') == 2
    assert 'url.searchParams.set("deposit_only", "1");' in source
    assert 'url.searchParams.delete("deposit_only");' in source
    listener = re.search(
        r"if \(selectDepositOnly\) selectDepositOnly\.addEventListener\(\"change\", \(\) => \{(?P<body>.*?)\}\);",
        source,
        re.DOTALL,
    )
    assert listener
    assert "updatePdfLink();" in listener.group("body")
    assert "window.location.reload();" in listener.group("body")
    assert "if (hadInvoiceYear || hadDepositOnly) window.location.reload();" in source
