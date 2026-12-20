"""Phase D1: einheitliche Rechnungsnummer (invoice_year + seq_number) in allen Ausgabeschichten.

Alle Tests laufen gegen eine temporaere Datenbank (MANIFEST_DB_PATH im tmp_path).
"""
import io
import csv
from datetime import date, datetime
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.routes.billing import _sort_invoices_for_list
from app.services.payment_data_service import (
    build_invoice_payment_purpose,
    compose_invoice_label,
    format_invoice_label,
    format_invoice_number_key,
    invoice_sort_value,
    invoice_year_of,
)


# ---------------------------------------------------------------------------
# Reine Funktionen (ohne Datenbank)
# ---------------------------------------------------------------------------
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
        person=SimpleNamespace(full_name="Max Mustermann", first_name="Max", last_name="Mustermann"),
    )
    base.update(kwargs)
    return SimpleNamespace(**base)


@pytest.mark.parametrize("year", [2026, 2027, 2028, 2029, 2030, 2035])
def test_label_formats_for_following_years(year):
    jump = _ns(seq_number=193, invoice_year=year, created_at=datetime(year, 5, 1))
    member = _ns(seq_number=223, invoice_year=year, document_type="membership", membership_year=year + 1)
    manual = _ns(
        seq_number=62,
        invoice_year=year,
        items=[SimpleNamespace(item_source="manual", load_entry=None)],
    )
    assert format_invoice_label(jump) == f"{year}-Sprünge #193"
    assert format_invoice_label(member) == f"{year}-Beitragsrechnung {year + 1} #223"
    assert format_invoice_label(manual) == f"{year}-manuell #62"
    assert format_invoice_number_key(jump) == f"{year}-193"


def test_label_uses_invoice_year_not_created_at_across_year_change():
    # Entwurf im Dezember 2026 angelegt, im Januar 2027 finalisiert (Nummer 2027-1).
    inv = _ns(seq_number=1, invoice_year=2027, created_at=datetime(2026, 12, 20, 10, 0))
    assert invoice_year_of(inv) == 2027
    assert format_invoice_label(inv) == "2027-Sprünge #1"


@pytest.mark.parametrize(
    ("created", "final_year"),
    [
        (datetime(2026, 12, 31, 23, 59), 2027),
        (datetime(2027, 12, 31, 23, 59), 2028),
        (datetime(2028, 12, 31, 23, 59), 2029),
    ],
)
def test_payment_purpose_uses_invoice_year_for_year_change(created, final_year):
    inv = _ns(seq_number=1, invoice_year=final_year, created_at=created)
    assert build_invoice_payment_purpose(inv) == (
        f"Rechnung {final_year}-Spruenge-Nr. 1 - Max Mustermann"
    )

    member = _ns(
        seq_number=5,
        invoice_year=final_year,
        created_at=created,
        document_type="membership",
        membership_year=final_year + 1,
    )
    assert build_invoice_payment_purpose(member) == (
        f"{final_year}-Beitragsrechnung {final_year + 1} #5 Max Mustermann"
    )


def test_label_without_number_never_uses_invoice_id():
    draft = _ns(id=4711, seq_number=None, invoice_year=None, stage="draft")
    assert "4711" not in format_invoice_label(draft)
    assert "4711" not in compose_invoice_label(2026, 1)


def test_sort_value_orders_by_year_then_number():
    inv_2026_900224 = _ns(id=1, seq_number=900224, invoice_year=2026)
    inv_2027_1 = _ns(id=2, seq_number=1, invoice_year=2027)
    inv_2028_1 = _ns(id=3, seq_number=1, invoice_year=2028)
    inv_2026_193 = _ns(id=500, seq_number=193, invoice_year=2026)
    assert invoice_sort_value(inv_2026_900224) < invoice_sort_value(inv_2027_1) < invoice_sort_value(inv_2028_1)
    assert invoice_sort_value(inv_2026_193) < invoice_sort_value(inv_2026_900224)


def test_server_sort_places_2027_1_after_2026_900224():
    invoices = [
        _ns(id=1, seq_number=1, invoice_year=2027),
        _ns(id=2, seq_number=900224, invoice_year=2026),
        _ns(id=3, seq_number=1, invoice_year=2028),
        _ns(id=4, seq_number=193, invoice_year=2026),
    ]
    asc = _sort_invoices_for_list(invoices, "inv_asc")
    desc = _sort_invoices_for_list(invoices, "inv_desc")
    assert [(i.invoice_year, i.seq_number) for i in asc] == [(2026, 193), (2026, 900224), (2027, 1), (2028, 1)]
    assert [(i.invoice_year, i.seq_number) for i in desc] == [(2028, 1), (2027, 1), (2026, 900224), (2026, 193)]


def test_load_number_label_never_uses_invoice_id():
    from app.routes.load import _invoice_number_label, _invoice_number_missing_label

    assert _invoice_number_label(2026, 193, datetime(2026, 3, 1)) == "2026-Sprünge #193"
    assert _invoice_number_label(2027, 1, datetime(2026, 12, 20)) == "2027-Sprünge #1"
    assert _invoice_number_label(2026, 223, None, "membership", 2027) == "2026-Beitragsrechnung 2027 #223"
    assert _invoice_number_label(2026, 62, None, None, None, True) == "2026-manuell #62"
    assert _invoice_number_label(2026, None, datetime(2026, 1, 1)) == _invoice_number_missing_label()


# ---------------------------------------------------------------------------
# Integration mit temporaerer Datenbank
# ---------------------------------------------------------------------------
@pytest.fixture()
def d1_app(tmp_path, monkeypatch):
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
        person = Person(
            first_name="Erika",
            last_name="Test",
            phone="0123456789",
            weight_kg=70,
            sepa_enabled=True,
            iban="DE89370400440532013000",
            account_holder="Erika Test",
            sepa_mandate_date=date(2026, 1, 1),
            sepa_mandate_reference="MD-1",
        )
        cfg = BillingConfig(
            company_name="Testverein",
            street="Testweg 1",
            zip_code="12345",
            city="Teststadt",
            iban="DE75512108001245126199",
            bic="DEUTDEFF500",
            creditor_id="DE98ZZZ09999999999",
        )
        db.session.add_all([person, cfg])
        db.session.flush()

        # id=1 -> 2026-900224, id=2 -> 2027-1 (im Dezember 2026 angelegt), id=3 -> 2028-1
        old = Invoice(
            person_id=person.id, stage="final", seq_number=900224, invoice_year=2026,
            created_at=datetime(2026, 11, 3, 9, 0), total_amount=Decimal("10.00"),
            payment_state="open",
        )
        carried = Invoice(
            person_id=person.id, stage="final", seq_number=1, invoice_year=2027,
            created_at=datetime(2026, 12, 20, 9, 0), total_amount=Decimal("20.00"),
            payment_state="sepa_pending", payment_method="sepa",
        )
        later = Invoice(
            person_id=person.id, stage="final", seq_number=1, invoice_year=2028,
            created_at=datetime(2028, 2, 3, 9, 0), total_amount=Decimal("30.00"),
            payment_state="open",
        )
        db.session.add_all([old, carried, later])
        db.session.commit()
        ids = {"old": old.id, "carried": carried.id, "later": later.id, "person": person.id}

    yield app, ids

    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


def _admin_client(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    return client


def test_detail_shows_invoice_year_label_and_keeps_invoice_date(d1_app):
    app, ids = d1_app
    html = _admin_client(app).get("/billing/invoice/2027-1").get_data(as_text=True)
    assert "2027-Sprünge #1" in html
    assert "2026-Sprünge #1" not in html
    # Rechnungsdatum bleibt das Erzeugungsdatum
    assert "20.12.2026" in html


def test_detail_membership_and_manual_labels(d1_app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem

    app, ids = d1_app
    with app.app_context():
        member = db.session.get(Invoice, ids["old"])
        member.document_type = "membership"
        member.membership_year = 2027
        manual = db.session.get(Invoice, ids["later"])
        db.session.add(InvoiceItem(
            invoice_id=manual.id, description="Manuell", amount=Decimal("30.00"),
            net_amount=Decimal("30.00"), vat_amount=Decimal("0.00"), vat_rate=Decimal("0.00"),
            item_source="manual",
        ))
        db.session.commit()

    client = _admin_client(app)
    assert "2026-Beitragsrechnung 2027 #900224" in client.get("/billing/invoice/2026-900224").get_data(as_text=True)
    assert "2028-manuell #1" in client.get("/billing/invoice/2028-1").get_data(as_text=True)


def test_pdf_filename_uses_invoice_year(d1_app):
    from app import db
    from app.models.invoice import Invoice
    from app.services.invoice_filename_service import build_invoice_pdf_filename

    app, ids = d1_app
    with app.app_context():
        carried = db.session.get(Invoice, ids["carried"])
        assert build_invoice_pdf_filename(carried) == "Rechnung 2027-Sprünge #1-Erika Test.pdf"
        carried.document_type = "membership"
        carried.membership_year = 2028
        assert (
            build_invoice_pdf_filename(carried)
            == "Rechnung 2027-Beitragsrechnung 2028 #1-Erika Test.pdf"
        )


def test_invoice_detail_exposes_central_filename_for_browser_pdf(d1_app):
    import json
    import re

    app, _ids = d1_app
    html = _admin_client(app).get("/billing/invoice/2027-1").get_data(as_text=True)

    match = re.search(r"const invoicePdfFilename = (\".*?\");", html)
    assert match, "Kanonischer PDF-Dateiname fehlt im Druck-Skript"
    assert json.loads(match.group(1)) == "Rechnung 2027-Sprünge #1-Erika Test.pdf"
    assert "applyInvoicePdfTitle" in html


def test_invoice_list_labels_and_client_sort_value(d1_app):
    app, ids = d1_app
    html = _admin_client(app).get("/billing/invoices").get_data(as_text=True)
    assert "2026-Sprünge #900224" in html
    assert "2027-Sprünge #1" in html
    assert "2028-Sprünge #1" in html
    assert 'data-inv-sort="2026000900224"' in html
    assert 'data-inv-sort="2027000000001"' in html
    assert 'data-inv-sort="2028000000001"' in html
    assert html.index("2028-Sprünge #1") < html.index("2027-Sprünge #1") < html.index("2026-Sprünge #900224")


def test_invoice_list_pdf_renders(d1_app):
    app, ids = d1_app
    response = _admin_client(app).get("/billing/invoices/pdf")
    assert response.status_code == 200
    assert response.data.startswith(b"%PDF")


def test_cancelled_list_uses_new_label(d1_app):
    from app import db
    from app.models.invoice import Invoice

    app, ids = d1_app
    with app.app_context():
        inv = db.session.get(Invoice, ids["carried"])
        inv.is_deleted = True
        inv.deleted_at = datetime(2027, 1, 5, 12, 0)
        db.session.commit()
    html = _admin_client(app).get("/billing/invoices/cancelled").get_data(as_text=True)
    assert "2027-Sprünge #1" in html
    assert "2026-Sprünge #1" not in html


def test_csv_has_separate_year_and_number_columns(d1_app):
    app, ids = d1_app
    response = _admin_client(app).get("/billing/invoices/export/csv")
    assert response.status_code == 200
    text = response.data.decode("utf-8-sig")
    rows = list(csv.reader(io.StringIO(text), delimiter=";"))
    header = rows[0]
    assert header[:4] == ["Nr.", "Rechnungsjahr", "Rechnungsnummer", "Datum"]
    data_rows = [r for r in rows[1:] if len(r) > 3 and r[1].isdigit()]
    assert [int(r[0]) for r in data_rows] == [1, 2, 3]
    assert {(r[1], r[2]) for r in data_rows} == {("2026", "900224"), ("2027", "1"), ("2028", "1")}
    # nie "2027-1" in einer einzigen Spalte
    assert all("-" not in r[1] and "-" not in r[2] for r in data_rows)


def test_xlsx_has_separate_year_and_number_columns(d1_app):
    import openpyxl

    app, ids = d1_app
    response = _admin_client(app).get("/billing/invoices/export/xlsx")
    assert response.status_code == 200
    ws = openpyxl.load_workbook(io.BytesIO(response.data)).active
    header = [c.value for c in ws[1]]
    assert header[:4] == ["Nr.", "Rechnungsjahr", "Rechnungsnummer", "Datum"]
    assert [ws.cell(row=r, column=1).value for r in range(2, 5)] == [1, 2, 3]
    pairs = {(ws.cell(row=r, column=2).value, ws.cell(row=r, column=3).value) for r in range(2, 5)}
    assert pairs == {(2026, 900224), (2027, 1), (2028, 1)}
    assert all(isinstance(v, int) for pair in pairs for v in pair)


def test_sepa_export_snapshot_and_instrid_use_year_and_number(d1_app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.sepa_export import SepaExport, SepaExportInvoice

    app, ids = d1_app
    response = _admin_client(app).post(
        "/billing/invoices/sepa/export", data={"invoice_ids": [str(ids["carried"])]}
    )
    assert response.status_code in (302, 303)

    with app.app_context():
        link = SepaExportInvoice.query.one()
        assert link.invoice_number_snapshot == "2027-1"
        # EndToEndId bleibt unveraendert
        assert link.end_to_end_id_snapshot == f"ETO-{ids['carried']}"
        # Verwendungszweck: Jahr aus invoice_year, nicht aus created_at (2026)
        assert link.remittance_information_snapshot.startswith("Rechnung 2027-Spruenge-Nr. 1")
        export = SepaExport.query.one()
        with open(export.file_path, encoding="utf-8") as handle:
            xml = handle.read()
        assert "<InstrId>2027-1</InstrId>" in xml
        assert f"<EndToEndId>ETO-{ids['carried']}</EndToEndId>" in xml
        assert "2026-Spruenge" not in xml
        # Rechnungsdatum bleibt unveraendert
        assert db.session.get(Invoice, ids["carried"]).created_at == datetime(2026, 12, 20, 9, 0)


def test_existing_sepa_snapshots_are_not_changed(d1_app):
    """Alte Snapshots (nur Nummer) bleiben unveraendert und werden weiter angezeigt."""
    from app import db
    from app.models.sepa_export import SepaExport, SepaExportInvoice

    app, ids = d1_app
    with app.app_context():
        export = SepaExport(
            export_code="2026-0001", created_at=datetime(2026, 8, 1), created_by="admin",
            file_name="old.xml", file_path="old.xml", status="created",
            xml_version="pain.008.001.02", selection_scope="manual", message_id="2026-0001",
            payment_information_id="PmtInf-2026-0001", collection_date=date(2026, 8, 4),
            control_sum=Decimal("10.00"), transaction_count=1,
        )
        db.session.add(export)
        db.session.flush()
        db.session.add(SepaExportInvoice(
            export_id=export.id, invoice_id=ids["old"], invoice_number_snapshot="193",
            invoice_total_snapshot=Decimal("10.00"), person_name_snapshot="Erika Test",
            payment_state_snapshot="sepa_exported", end_to_end_id_snapshot=f"ETO-{ids['old']}",
        ))
        db.session.commit()

    response = _admin_client(app).get("/billing/invoices")
    assert response.status_code == 200
    with app.app_context():
        assert SepaExportInvoice.query.one().invoice_number_snapshot == "193"




def test_orga_hint_uses_year_and_number_not_invoice_id(d1_app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.services.billing_service import BillingService

    app, ids = d1_app
    with app.app_context():
        # DB-ID 3 gehoert zu 2028-1 (id != Nummer)
        later = db.session.get(Invoice, ids["later"])
        assert later.id != later.seq_number
        db.session.add(InvoiceItem(
            invoice_id=later.id, description="Organisationspauschale (Zeitraum über 1 Tag)",
            amount=Decimal("5.00"), net_amount=Decimal("5.00"), vat_amount=Decimal("0.00"),
            vat_rate=Decimal("0.00"),
        ))
        db.session.commit()

        invoice_nr, _days = BillingService._find_existing_orga_invoice(
            ids["person"], 1, "period", [date(2028, 2, 3)]
        )
        assert invoice_nr == "2028-Sprünge #1"
        assert f"#{later.id}" not in invoice_nr


def _add_completed_load_item(invoice):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.invoice_item import InvoiceItem
    from app.models.load import Load
    from app.models.load_entry import LoadEntry

    aircraft = Aircraft(type="Cessna 208", registration="D-TEST", seats=4)
    airfield = Flugplatz(name="Testplatz")
    load = Load(
        load_number=1, height_m=4000, airfield=airfield, aircraft=aircraft,
        status="completed", actual_time=invoice.created_at,
    )
    entry = LoadEntry(load=load, person_id=invoice.person_id, height_m=4000, status_code="Gast")
    db.session.add(InvoiceItem(
        invoice=invoice, load_entry=entry, description="Sprung", amount=Decimal("20.00"),
        net_amount=Decimal("16.81"), vat_amount=Decimal("3.19"), vat_rate=Decimal("19.00"),
    ))
    db.session.commit()
    return entry.id


def test_statistics_labels_use_year_and_number_not_invoice_id(d1_app):
    from app import db
    from app.models.invoice import Invoice
    from app.routes.load import _build_invoice_info_by_entry, _build_invoice_info_by_person

    app, ids = d1_app
    with app.app_context():
        carried = db.session.get(Invoice, ids["carried"])
        assert carried.id == 2 and carried.seq_number == 1
        entry_id = _add_completed_load_item(carried)

        by_entry = _build_invoice_info_by_entry([entry_id])
        assert by_entry[entry_id]["invoice_number"] == "2027-Sprünge #1"

        by_person = _build_invoice_info_by_person([ids["person"]])
        assert by_person[ids["person"]]["invoice_number"] in {
            "2027-Sprünge #1", "2028-Sprünge #1", "2026-Sprünge #900224",
        }
        # Die DB-ID (2 bzw. 3) darf nicht als Rechnungsnummer erscheinen
        assert "#2" not in by_entry[entry_id]["invoice_number"]
        assert "#3" not in by_person[ids["person"]]["invoice_number"]


def test_statistics_csv_shows_invoice_label_not_invoice_id(d1_app):
    from app import db
    from app.models.invoice import Invoice

    app, ids = d1_app
    with app.app_context():
        later = db.session.get(Invoice, ids["later"])
        _add_completed_load_item(later)

    response = _admin_client(app).get("/loads/statistics/export.csv")
    assert response.status_code == 200
    text = response.data.decode("utf-8")
    assert "2028-Sprünge #1" in text
    assert "Spruenge #3" not in text
