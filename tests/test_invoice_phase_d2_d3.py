"""Phase D2/D3: lokale Zeit, Volltextsuche, Rechnungsjahr-Filter, Labels, Statistik, Export-Komfort.

Alle Tests laufen gegen eine temporaere Datenbank (MANIFEST_DB_PATH im tmp_path).
"""
import csv
import io
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.routes.billing import _invoice_export_filename, _invoice_text_matches


def _ns(**kwargs):
    base = dict(
        id=999,
        seq_number=None,
        invoice_year=None,
        created_at=None,
        document_type="invoice",
        membership_year=None,
        items=[],
        stage="final",
        payment_method=None,
        billing_address_name=None,
        person=SimpleNamespace(full_name="Max Mustermann", first_name="Max", last_name="Mustermann"),
    )
    base.update(kwargs)
    return SimpleNamespace(**base)


# ---------------------------------------------------------------------------
# Volltextsuche (ohne Datenbank)
# ---------------------------------------------------------------------------
def test_search_year_number_matches_exactly():
    inv = _ns(seq_number=193, invoice_year=2026)
    assert _invoice_text_matches(inv, "2026-193")
    assert not _invoice_text_matches(inv, "2027-193")
    assert not _invoice_text_matches(inv, "2026-19")
    assert not _invoice_text_matches(_ns(seq_number=1930, invoice_year=2026), "2026-193")


def test_search_2027_1_does_not_find_2026_1():
    assert _invoice_text_matches(_ns(seq_number=1, invoice_year=2027), "2027-1")
    assert not _invoice_text_matches(_ns(seq_number=1, invoice_year=2026), "2027-1")


def test_search_plain_number_is_exact_not_substring():
    assert _invoice_text_matches(_ns(seq_number=193, invoice_year=2026), "193")
    assert _invoice_text_matches(_ns(seq_number=193, invoice_year=2026), "#193")
    assert not _invoice_text_matches(_ns(seq_number=1930, invoice_year=2026), "193")
    assert not _invoice_text_matches(_ns(seq_number=19, invoice_year=2026), "193")


def test_search_manual_and_membership_words():
    manual = _ns(seq_number=62, invoice_year=2026, items=[SimpleNamespace(item_source="manual", load_entry=None)])
    member = _ns(seq_number=223, invoice_year=2026, document_type="membership", membership_year=2027)
    jump = _ns(seq_number=5, invoice_year=2026)
    assert _invoice_text_matches(manual, "manuell")
    assert not _invoice_text_matches(jump, "manuell")
    assert _invoice_text_matches(member, "beitragsrechnung")
    assert _invoice_text_matches(member, "beitragsrechnung 2027")
    assert not _invoice_text_matches(jump, "beitragsrechnung")


def test_search_display_label_and_person_name():
    inv = _ns(seq_number=193, invoice_year=2026)
    assert _invoice_text_matches(inv, "2026-sprünge #193")
    assert _invoice_text_matches(inv, "mustermann")
    assert not _invoice_text_matches(inv, "meier")


def test_search_label_uses_invoice_year_not_created_at():
    inv = _ns(seq_number=1, invoice_year=2027, created_at=datetime(2026, 12, 20))
    assert _invoice_text_matches(inv, "2027-sprünge #1")
    assert not _invoice_text_matches(inv, "2026-sprünge #1")


# ---------------------------------------------------------------------------
# Exportdateinamen (D3)
# ---------------------------------------------------------------------------
def test_export_filename_contains_period_year_and_local_timestamp():
    at = datetime(2027, 1, 2, 9, 5)
    assert _invoice_export_filename("Rechnungsuebersicht", "csv", "all", "", "", {}, at) == (
        "Rechnungsuebersicht_alle_2027_01_02_09_05.csv"
    )
    assert _invoice_export_filename(
        "Rechnungsuebersicht", "xlsx", "all", "", "", {"invoice_year": 2027}, at
    ) == "Rechnungsuebersicht_alle_RJ2027_2027_01_02_09_05.xlsx"
    assert _invoice_export_filename(
        "Abrechnung_Rechnungsuebersicht", "pdf", "range", "2026-12-01", "", {"invoice_year": 2026}, at
    ) == "Abrechnung_Rechnungsuebersicht_zeitraum_2026_12_01-offen_RJ2026_2027_01_02_09_05.pdf"


# ---------------------------------------------------------------------------
# Integration mit temporaerer Datenbank
# ---------------------------------------------------------------------------
@pytest.fixture()
def d2_app(tmp_path, monkeypatch):
    runtime_home = tmp_path / "runtime"
    runtime_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime_home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime_home / "manifest_test.db"))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime_home / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")

    from app import create_app, db
    from app.models.billing_config import BillingConfig
    from app.models.invoice import Invoice
    from app.models.person import Person

    app = create_app()
    app.config.update(TESTING=True)

    with app.app_context():
        person = Person(first_name="Erika", last_name="Test", phone="0123456789", weight_kg=70)
        db.session.add_all([person, BillingConfig(company_name="Testverein", street="Weg 1", zip_code="12345", city="Stadt")])
        db.session.flush()
        invoices = [
            Invoice(person_id=person.id, stage="final", seq_number=224, invoice_year=2026,
                    created_at=datetime(2026, 11, 3, 9, 0), total_amount=Decimal("10.00"), payment_state="open"),
            Invoice(person_id=person.id, stage="final", seq_number=1, invoice_year=2027,
                    created_at=datetime(2027, 1, 5, 9, 0), total_amount=Decimal("20.00"), payment_state="open"),
            Invoice(person_id=person.id, stage="final", seq_number=2, invoice_year=2027,
                    created_at=datetime(2027, 1, 6, 9, 0), total_amount=Decimal("30.00"), payment_state="open",
                    document_type="membership", membership_year=2028),
        ]
        db.session.add_all(invoices)
        db.session.commit()
        ids = {"person": person.id, "y2026": invoices[0].id, "y2027": invoices[1].id, "member": invoices[2].id}

    yield app, ids

    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


def _admin(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    return client


def test_new_invoices_use_local_time_not_utc(d2_app, monkeypatch):
    """Rechnungsanlage nutzt die lokale Rechnerzeit; historische Rechnungen bleiben unveraendert."""
    from app import db
    from app.models.invoice import Invoice
    from app.services import billing_service

    app, ids = d2_app
    fixed_local = datetime(2027, 1, 1, 0, 30, 0)  # 00:30 lokal am 1.1. (UTC waere noch der 31.12.)
    monkeypatch.setattr(billing_service, "_local_now_naive", lambda: fixed_local)

    with app.app_context():
        before = {i.id: i.created_at for i in Invoice.query.all()}
        invoice = billing_service.BillingService.create_manual_invoice(
            person_id=ids["person"],
            service_date=date(2027, 1, 1),
            manual_lines=[{
                "description": "Test", "quantity": Decimal("1.00"), "manual_unit": "",
                "unit_price_gross": Decimal("10.00"), "vat_rate": Decimal("0.00"),
            }],
            clear_existing_drafts=False,
        )
        assert invoice is not None
        db.session.commit()
        assert invoice.created_at == fixed_local
        assert invoice.created_at.year == 2027  # nicht 2026 (UTC)
        assert invoice.stage == "draft" and invoice.invoice_year is None
        after = {i.id: i.created_at for i in Invoice.query.filter(Invoice.id.in_(list(before))).all()}
        assert after == before


def test_year_filter_list_shows_only_selected_year(d2_app):
    app, ids = d2_app
    client = _admin(app)
    html = client.get("/billing/invoices?invoice_year=2027").get_data(as_text=True)
    assert "2027-Sprünge #1" in html
    assert "2027-Beitragsrechnung 2028 #2" in html
    assert "2026-Sprünge #224" not in html
    assert 'id="filterInvoiceYear"' in html
    assert '<option value="2027" selected>2027</option>' in html
    # Dropdown kennt alle vorhandenen Jahre
    assert '<option value="2026" >2026</option>' in html or ">2026</option>" in html

    html_2026 = client.get("/billing/invoices?invoice_year=2026").get_data(as_text=True)
    assert "2026-Sprünge #224" in html_2026
    assert "2027-Sprünge #1" not in html_2026


def test_year_filter_empty_and_invalid_show_all(d2_app):
    app, ids = d2_app
    client = _admin(app)
    for query in ("", "?invoice_year=", "?invoice_year=abc", "?invoice_year=99999"):
        html = client.get("/billing/invoices" + query).get_data(as_text=True)
        assert "2026-Sprünge #224" in html and "2027-Sprünge #1" in html, query


def test_year_filter_export_links_keep_year(d2_app):
    app, ids = d2_app
    html = _admin(app).get("/billing/invoices?invoice_year=2027").get_data(as_text=True)
    for endpoint in ("/billing/invoices/pdf", "/billing/invoices/export/csv", "/billing/invoices/export/xlsx"):
        assert f"{endpoint}?" in html
    assert html.count("invoice_year=2027") >= 3


def test_year_filter_csv(d2_app):
    app, ids = d2_app
    client = _admin(app)
    response = client.get("/billing/invoices/export/csv?invoice_year=2027")
    assert response.status_code == 200
    rows = list(csv.reader(io.StringIO(response.data.decode("utf-8-sig")), delimiter=";"))
    data = [r for r in rows[1:] if len(r) > 3 and r[1].isdigit()]
    assert {(r[1], r[2]) for r in data} == {("2027", "1"), ("2027", "2")}
    assert "RJ2027" in response.headers["Content-Disposition"]
    assert response.headers["Content-Disposition"].endswith('.csv"')

    all_rows = list(csv.reader(io.StringIO(client.get("/billing/invoices/export/csv").data.decode("utf-8-sig")), delimiter=";"))
    assert {(r[1], r[2]) for r in all_rows[1:] if len(r) > 3 and r[1].isdigit()} == {
        ("2026", "224"), ("2027", "1"), ("2027", "2"),
    }


def test_year_filter_xlsx_with_autofilter_and_frozen_header(d2_app):
    import openpyxl

    app, ids = d2_app
    response = _admin(app).get("/billing/invoices/export/xlsx?invoice_year=2027")
    assert response.status_code == 200
    assert "RJ2027" in response.headers["Content-Disposition"]
    ws = openpyxl.load_workbook(io.BytesIO(response.data)).active
    pairs = {(ws.cell(row=r, column=2).value, ws.cell(row=r, column=3).value) for r in range(2, 4)}
    assert pairs == {(2027, 1), (2027, 2)}
    assert ws.freeze_panes == "A2"
    assert ws.auto_filter.ref == "A1:M3"  # 13 Spalten, Kopfzeile + 2 Rechnungen, ohne Zusammenfassung


def test_xlsx_without_invoices_has_no_autofilter(d2_app):
    import openpyxl

    app, ids = d2_app
    response = _admin(app).get("/billing/invoices/export/xlsx?invoice_year=2035")
    assert response.status_code == 200
    ws = openpyxl.load_workbook(io.BytesIO(response.data)).active
    assert ws.freeze_panes == "A2"
    assert not ws.auto_filter.ref


def test_list_html_carries_search_and_sort_data_for_client(d2_app):
    app, ids = d2_app
    html = _admin(app).get("/billing/invoices").get_data(as_text=True)
    assert 'data-inv-year="2027"' in html and 'data-inv-seq="224"' in html
    assert 'data-inv-sort="2026000000224"' in html and 'data-inv-sort="2027000000001"' in html
    assert "function rowMatchesText" in html
    # Clientseitige Sortierung nutzt (Jahr, Nummer) und nicht mehr nur die Nummer
    assert "row.dataset.invSort || row.dataset.invNo" in html


def test_server_search_in_list_finds_year_number_and_words(d2_app):
    app, ids = d2_app
    client = _admin(app)
    html = client.get("/billing/invoices?text=2027-1").get_data(as_text=True)
    assert "2027-Sprünge #1" in html and "2026-Sprünge #224" not in html
    html = client.get("/billing/invoices?text=beitragsrechnung").get_data(as_text=True)
    assert "2027-Beitragsrechnung 2028 #2" in html and "2027-Sprünge #1" not in html
    html = client.get("/billing/invoices?text=224").get_data(as_text=True)
    assert "2026-Sprünge #224" in html and "2027-Sprünge #1" not in html


def test_membership_history_and_overview_use_unified_label(d2_app):
    app, ids = d2_app
    html = _admin(app).get("/billing/membership?year=2028").get_data(as_text=True)
    assert "2027-Beitragsrechnung 2028 #2" in html
    assert "Beitragsrechnung #2" not in html


def test_send_message_uses_unified_label(d2_app):
    from app import db
    from app.models.invoice import Invoice
    from app.routes.billing import _membership_save_and_send_one

    app, ids = d2_app
    with app.app_context():
        draft = Invoice(
            person_id=ids["person"], stage="draft", document_type="membership", membership_year=2029,
            total_amount=Decimal("5.00"), payment_state="open",
        )
        db.session.add(draft)
        db.session.commit()
        draft_id = draft.id

    with app.test_request_context("/billing/membership/send", method="POST"):
        outcome, message = _membership_save_and_send_one(draft_id, 2029)
        invoice = db.session.get(Invoice, draft_id)
        expected = f"{invoice.invoice_year}-Beitragsrechnung 2029 #{invoice.seq_number}"
        assert outcome == "saved_only"
        assert message.startswith(expected)
        assert "Beitragsrechnung #" not in message.replace(expected, "")


# ---------------------------------------------------------------------------
# Statistik
# ---------------------------------------------------------------------------
def _add_stats_item(invoice_id):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load import Load
    from app.models.load_entry import LoadEntry

    invoice = db.session.get(Invoice, invoice_id)
    load = Load(
        load_number=1, height_m=4000, airfield=Flugplatz(name="Testplatz"),
        aircraft=Aircraft(type="Cessna 208", registration=f"D-T{invoice_id}", seats=4),
        status="completed", actual_time=invoice.created_at,
    )
    entry = LoadEntry(load=load, person_id=invoice.person_id, height_m=4000, status_code="Gast")
    db.session.add(InvoiceItem(
        invoice=invoice, load_entry=entry, description="Sprung", amount=Decimal("20.00"),
        net_amount=Decimal("16.81"), vat_amount=Decimal("3.19"), vat_rate=Decimal("19.00"),
    ))
    db.session.commit()


def test_statistics_csv_has_year_and_number_columns(d2_app):
    app, ids = d2_app
    with app.app_context():
        _add_stats_item(ids["y2026"])
        _add_stats_item(ids["y2027"])

    response = _admin(app).get("/loads/statistics/export.csv")
    assert response.status_code == 200
    rows = list(csv.reader(io.StringIO(response.data.decode("utf-8").lstrip("\ufeff")), delimiter=";"))
    header = rows[0]
    year_idx, seq_idx = header.index("Rechnungsjahr"), header.index("Rechnungsnummer")
    display_idx = header.index("Rechnung (Anzeige)")
    assert year_idx < seq_idx < display_idx
    data = {(r[year_idx], r[seq_idx], r[display_idx]) for r in rows[1:] if len(r) > display_idx and r[year_idx]}
    assert data == {("2026", "224", "2026-Sprünge #224"), ("2027", "1", "2027-Sprünge #1")}
    assert 'attachment' in response.headers["Content-Disposition"]
    assert "statistik_loads_completed_" in response.headers["Content-Disposition"]


def test_statistics_xlsx_has_numeric_year_and_number(d2_app):
    import openpyxl

    app, ids = d2_app
    with app.app_context():
        _add_stats_item(ids["y2027"])

    response = _admin(app).get("/loads/statistics/export.xlsx")
    assert response.status_code == 200
    ws = openpyxl.load_workbook(io.BytesIO(response.data)).active
    header = [c.value for c in ws[1]]
    year_idx, seq_idx = header.index("Rechnungsjahr") + 1, header.index("Rechnungsnummer") + 1
    assert ws.cell(row=2, column=year_idx).value == 2027
    assert ws.cell(row=2, column=seq_idx).value == 1
    assert ws.freeze_panes == "A2" and ws.auto_filter.ref


def test_statistics_page_sorts_invoice_number_by_year_and_number(d2_app):
    app, ids = d2_app
    with app.app_context():
        _add_stats_item(ids["y2026"])
        _add_stats_item(ids["y2027"])

    html = _admin(app).get("/loads/statistics?show_invoice_number=1").get_data(as_text=True)
    assert 'data-sort-value="2026000000224"' in html
    assert 'data-sort-value="2027000000001"' in html
    assert 'data-type="number">Rechnungsnummer</th>' in html
    assert "function cellSortText" in html
    # 2027-1 liegt nach 2026-224 (numerischer Sortierwert)
    assert 2026000000224 < 2027000000001


def test_year_filter_pdf(d2_app):
    app, ids = d2_app
    response = _admin(app).get("/billing/invoices/pdf?invoice_year=2027")
    assert response.status_code == 200
    assert response.data.startswith(b"%PDF")
    assert "RJ2027" in response.headers["Content-Disposition"]
    assert response.headers["Content-Disposition"].endswith('.pdf"')


def test_year_filter_summary_label_in_pdf_context(d2_app):
    from app.routes.billing import _build_invoice_filter_labels, _parse_invoice_list_filters

    labels = _build_invoice_filter_labels(_parse_invoice_list_filters({"invoice_year": "2027"}))
    assert "Rechnungsjahr: 2027" in labels


def test_local_now_helper_is_local_and_naive():
    from app import APP_TIMEZONE, now_local
    from app.services.billing_service import _local_now_naive

    value = _local_now_naive()
    assert value.tzinfo is None
    reference = now_local().replace(tzinfo=None)
    assert abs((reference - value).total_seconds()) < 5
    assert APP_TIMEZONE is not None


def test_no_utcnow_left_in_invoice_creation_paths():
    import inspect

    from app.services import billing_service

    source = inspect.getsource(billing_service.BillingService.create_invoice_for_person)
    source += inspect.getsource(billing_service.BillingService.create_manual_invoice)
    assert "utcnow" not in source
    assert "_local_now_naive()" in source


# ---------------------------------------------------------------------------
# Parser des Jahresfilters
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("raw", "expected"),
    [("2027", 2027), (" 2026 ", 2026), ("", None), ("abc", None), ("20", None), ("99999", None), ("-2026", None)],
)
def test_invoice_year_filter_parser(raw, expected):
    from app.routes.billing import _parse_invoice_list_filters

    assert _parse_invoice_list_filters({"invoice_year": raw})["invoice_year"] == expected
