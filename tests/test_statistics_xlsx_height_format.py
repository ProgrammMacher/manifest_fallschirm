import io
from datetime import date, datetime
from decimal import Decimal

import pytest


@pytest.fixture()
def xlsx_app(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime / "manifest_test.db"))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")

    from app import create_app, db

    app = create_app()
    app.config["TESTING"] = True
    with app.app_context():
        db.session.remove()
        db.drop_all()
        db.create_all()

    yield app

    with app.app_context():
        db.session.remove()


def _admin_client(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    return client


def _seed_height_data(db):
    """Drei abgeschlossene Loads mit Höhen 3000, 4000, 12500 sowie Rechnungen
    mit Rechnungsjahren 2026 und 2027."""
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    airfield = Flugplatz(name="Testplatz", active=True)
    aircraft = Aircraft(type="Cessna", registration="D-XLS", seats=4, default_height=4000, active=True)
    db.session.add_all([airfield, aircraft])
    person = Person(first_name="Anna", last_name="Alpha", phone="111", weight_kg=80)
    db.session.add(person)
    db.session.flush()

    entries = []
    for idx, height in enumerate((3000, 4000, 12500), start=1):
        load = Load(
            load_number=idx,
            height_m=height,
            status="completed",
            actual_time=datetime(2026, 6, idx, 10, 0),
            airfield_id=airfield.id,
            aircraft_id=aircraft.id,
        )
        db.session.add(load)
        db.session.flush()
        entry = LoadEntry(
            load_id=load.id,
            person_id=person.id,
            height_m=height,
            status_code="Verein",
            gear_rental=False,
        )
        db.session.add(entry)
        db.session.flush()
        entries.append(entry)

    # Rechnungen mit Rechnungsjahren 2026 und 2027 (Jahreszahlen müssen unverändert bleiben)
    for seq, (entry, invoice_year) in enumerate(zip(entries[:2], (2026, 2027)), start=1):
        invoice = Invoice(
            person_id=person.id,
            stage="final",
            service_date=date(2026, 6, seq),
            invoice_year=invoice_year,
            seq_number=seq,
            total_amount=Decimal("100.00"),
        )
        db.session.add(invoice)
        db.session.flush()
        db.session.add(
            InvoiceItem(
                invoice_id=invoice.id,
                load_entry_id=entry.id,
                amount=Decimal("100.00"),
                net_amount=Decimal("84.03"),
                vat_amount=Decimal("15.97"),
                vat_rate=Decimal("19.00"),
                description="Sprung",
                item_source="load",
            )
        )
    db.session.commit()


def _xlsx_rows(app, query=""):
    from openpyxl import load_workbook

    client = _admin_client(app)
    url = "/loads/statistics/export.xlsx" + (("?" + query) if query else "")
    response = client.get(url)
    assert response.status_code == 200
    wb = load_workbook(io.BytesIO(response.data))
    ws = wb.active
    headers = [cell.value for cell in ws[1]]
    rows = []
    for row_cells in ws.iter_rows(min_row=2, values_only=False):
        rows.append({headers[i]: cell for i, cell in enumerate(row_cells) if i < len(headers)})
    return rows, response


def test_xlsx_heights_use_german_thousand_separator(xlsx_app):
    from app import db

    with xlsx_app.app_context():
        _seed_height_data(db)

    rows, _ = _xlsx_rows(xlsx_app)
    entry_rows = [r for r in rows if r["Zeilentyp"].value == "entry"]
    assert len(entry_rows) == 3

    heights = [r["Absetzhöhe (m)"].value for r in entry_rows]
    entry_heights = [r["Sprunghöhe (m)"].value for r in entry_rows]
    assert heights == ["3.000 m", "4.000 m", "12.500 m"]
    assert entry_heights == ["3.000 m", "4.000 m", "12.500 m"]

    # Keine unformatierten Höhenwerte mehr
    assert "3000" not in heights
    assert "12500" not in heights
    assert "3.000" in heights[0]
    assert "12.500" in heights[2]


def test_xlsx_invoice_years_and_money_stay_unchanged(xlsx_app):
    from app import db

    with xlsx_app.app_context():
        _seed_height_data(db)

    rows, _ = _xlsx_rows(xlsx_app)
    entry_rows = [r for r in rows if r["Zeilentyp"].value == "entry"]

    invoice_years = [r["Rechnungsjahr"].value for r in entry_rows if r["Rechnungsjahr"].value not in ("", None)]
    assert invoice_years == [2026, 2027]
    assert all(isinstance(y, int) for y in invoice_years)
    # Jahre dürfen NICHT als 2.026 / 2.027 formatiert sein
    for r in entry_rows:
        year_val = r["Rechnungsjahr"].value
        assert year_val not in ("2.026", "2.027", "2,026", "2,027")

    # Geldbeträge bleiben numerisch mit unverändertem Währungsformat
    gross_cell = entry_rows[0]["Brutto"]
    assert isinstance(gross_cell.value, (int, float))
    assert gross_cell.number_format == '#,##0.00 [$€-407]'


def test_csv_heights_remain_unchanged(xlsx_app):
    from app import db

    with xlsx_app.app_context():
        _seed_height_data(db)

    client = _admin_client(xlsx_app)
    response = client.get("/loads/statistics/export.csv")
    assert response.status_code == 200
    text = response.data.decode("utf-8-sig", errors="ignore")

    # CSV enthält unveränderte Rohwerte (keine Höhen-Tausendertrennung)
    assert "3000" in text
    assert "12500" in text
    assert "3.000 m" not in text
    assert "12.500 m" not in text
