from datetime import date, datetime
from decimal import Decimal

import pytest


@pytest.fixture()
def kpi_app(tmp_path, monkeypatch):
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


def _add_invoice(db, person_id, *, seq, amount, is_paid, entry_id=None, manual=False, description="Sprung"):
    from app.constants import INVOICE_PAYMENT_STATE_OPEN, INVOICE_PAYMENT_STATE_PAID
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem

    invoice = Invoice(
        person_id=person_id,
        stage="final",
        service_date=date(2026, 6, 1),
        invoice_year=2026,
        seq_number=seq,
        total_amount=Decimal(amount),
        is_paid=is_paid,
        payment_state=(
            INVOICE_PAYMENT_STATE_PAID if is_paid else INVOICE_PAYMENT_STATE_OPEN
        ),
        manual_title="Beitragsrechnung 2027" if manual else "Sprungrechnung",
    )
    db.session.add(invoice)
    db.session.flush()
    db.session.add(
        InvoiceItem(
            invoice_id=invoice.id,
            load_entry_id=entry_id,
            amount=Decimal(amount),
            net_amount=Decimal(amount),
            vat_amount=Decimal("0.00"),
            vat_rate=Decimal("0.00"),
            description=description,
            item_source="manual" if manual else "load",
        )
    )
    db.session.commit()
    return invoice.id


def _seed_kpi_data(db):
    """Datenbasis:

    - Anna Alpha (Verein, ohne Miete)  → Orga;  Rechnung A: 120,00 € (bezahlt)
    - Bernd Beta (Gast, mit Miete)     → Orga + Miete; Rechnung B: 80,00 € (offen)
    - Carl Gamma (TD, mit Miete)       → Miete (keine Orga); Rechnung C: 60,00 € (bezahlt)
    - Anna zusätzlich manuelle Beitragsrechnung D: 100,00 € (bezahlt)

    Gesamt: 360,00 € | offen: 80,00 € | bezahlt: 280,00 €
    """
    from app.models.aircraft import Aircraft
    from app.models.billing_config import (
        BillingConfig,
        BillingOrgaRule,
        BillingPrice,
        BillingPricePeriod,
    )
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person
    from app.models.status_definition import StatusDefinition

    db.session.add(
        BillingConfig(
            company_name="Test GmbH",
            street="Testweg 1",
            zip_code="12345",
            city="Dessau",
            canopy_rent_member_eur=Decimal("15.00"),
            canopy_rent_member_max_count=3,
            canopy_rent_member_vat_rate=Decimal("7.00"),
            canopy_rent_partner_member_eur=Decimal("15.00"),
            canopy_rent_partner_member_max_count=3,
            canopy_rent_partner_member_vat_rate=Decimal("7.00"),
            canopy_rent_guest_eur=Decimal("20.00"),
            canopy_rent_guest_max_count=3,
            canopy_rent_guest_vat_rate=Decimal("7.00"),
            canopy_rent_tm_eur=Decimal("25.00"),
            canopy_rent_tm_max_count=50,
            canopy_rent_tm_vat_rate=Decimal("19.00"),
        )
    )

    period = BillingPricePeriod(
        name="P1",
        valid_from=date(2020, 1, 1),
        valid_to=None,
        orga_fee_eur=Decimal("30.00"),
        orga_fee_mode="period",
        orga_fee_vat_strategy="max_status",
    )
    db.session.add(period)
    db.session.flush()

    for code, price in (("Verein", "20.00"), ("Gast", "25.00"), ("TD", "30.00")):
        db.session.add(
            BillingPrice(
                period_id=period.id,
                status_code=code,
                height_m=4000,
                price_eur=Decimal(price),
            )
        )
    db.session.add(BillingOrgaRule(period_id=period.id, status_code="TD", apply_orga=False))

    for code, sort_order in (("Verein", 10), ("Gast", 20), ("TD", 30)):
        db.session.add(
            StatusDefinition(
                code=code,
                label=code,
                sort_order=sort_order,
                vat_rate=Decimal("19.00"),
                is_active=True,
                valid_from=datetime(2020, 1, 1),
            )
        )

    airfield = Flugplatz(name="Testplatz", active=True)
    aircraft = Aircraft(type="Cessna", registration="D-KPI", seats=4, default_height=4000, active=True)
    db.session.add_all([airfield, aircraft])

    anna = Person(first_name="Anna", last_name="Alpha", phone="111", weight_kg=80)
    bernd = Person(first_name="Bernd", last_name="Beta", phone="222", weight_kg=75)
    carl = Person(first_name="Carl", last_name="Gamma", phone="333", weight_kg=85)
    db.session.add_all([anna, bernd, carl])
    db.session.flush()

    load1 = Load(
        load_number=1,
        height_m=4000,
        status="completed",
        actual_time=datetime(2026, 6, 1, 10, 0),
        airfield_id=airfield.id,
        aircraft_id=aircraft.id,
        pricing_model_id=period.id,
    )
    load2 = Load(
        load_number=2,
        height_m=4000,
        status="completed",
        actual_time=datetime(2026, 6, 2, 10, 0),
        airfield_id=airfield.id,
        aircraft_id=aircraft.id,
        pricing_model_id=period.id,
    )
    db.session.add_all([load1, load2])
    db.session.flush()

    e_anna = LoadEntry(load_id=load1.id, person_id=anna.id, height_m=4000, status_code="Verein", gear_rental=False)
    e_bernd = LoadEntry(load_id=load1.id, person_id=bernd.id, height_m=4000, status_code="Gast", gear_rental=True)
    e_carl = LoadEntry(load_id=load2.id, person_id=carl.id, height_m=4000, status_code="TD", gear_rental=True)
    db.session.add_all([e_anna, e_bernd, e_carl])
    db.session.flush()

    _add_invoice(db, anna.id, seq=1, amount="120.00", is_paid=True, entry_id=e_anna.id)
    _add_invoice(db, bernd.id, seq=2, amount="80.00", is_paid=False, entry_id=e_bernd.id)
    _add_invoice(db, carl.id, seq=3, amount="60.00", is_paid=True, entry_id=e_carl.id)
    _add_invoice(db, anna.id, seq=4, amount="100.00", is_paid=True, manual=True, description="Mitgliedsbeitrag 2027")


def _admin_client(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    return client


def _pdf_html(app, monkeypatch, query=""):
    from app.routes import load as load_routes

    captured = {}

    def _fake_generate_pdf_from_html(html, **kwargs):
        captured["html"] = html
        return b"%PDF-1.4 test", None

    monkeypatch.setattr(load_routes, "generate_pdf_from_html", _fake_generate_pdf_from_html)
    url = "/loads/statistics/report.pdf" + (("?" + query) if query else "")
    response = _admin_client(app).get(url)
    assert response.status_code == 200
    return captured["html"]


def _assert_kpi(html, label, formatted_value):
    expected = f'<div class="metric-label">{label}</div><div class="metric-value">{formatted_value} €</div>'
    assert expected in html


def test_pdf_invoice_kpi_labels_are_renamed(kpi_app, monkeypatch):
    from app import db

    with kpi_app.app_context():
        _seed_kpi_data(db)

    html = _pdf_html(kpi_app, monkeypatch)
    assert "Rechnungsvolumen gesamt" in html
    assert "Offene Posten" in html
    assert "Bereits bezahlt" in html
    assert "Summe abrechnungsfähig" not in html
    assert "Summe offen fakturiert" not in html
    assert "Delta (abrechnungsfähig - offen)" not in html


def test_pdf_invoice_kpis_use_all_statistics_data_without_filter(kpi_app, monkeypatch):
    from app import db

    with kpi_app.app_context():
        _seed_kpi_data(db)

    html = _pdf_html(kpi_app, monkeypatch)
    # Alle relevanten Rechnungen: 120 + 80 + 60 + 100 = 360; offen 80; bezahlt 280
    _assert_kpi(html, "Rechnungsvolumen gesamt", "360,00")
    _assert_kpi(html, "Offene Posten", "80,00")
    _assert_kpi(html, "Bereits bezahlt", "280,00")


def test_pdf_invoice_kpis_follow_orga_filter(kpi_app, monkeypatch):
    from app import db

    with kpi_app.app_context():
        _seed_kpi_data(db)

    html = _pdf_html(kpi_app, monkeypatch, "extra_type=orga")
    # Nur Anna (120, bezahlt) + Bernd (80, offen); manuelle Beitragsrechnung entfernt
    _assert_kpi(html, "Rechnungsvolumen gesamt", "200,00")
    _assert_kpi(html, "Offene Posten", "80,00")
    _assert_kpi(html, "Bereits bezahlt", "120,00")
    assert "Mitgliedsbeitrag 2027" not in html


def test_pdf_invoice_kpis_follow_schirmmiete_filter(kpi_app, monkeypatch):
    from app import db

    with kpi_app.app_context():
        _seed_kpi_data(db)

    html = _pdf_html(kpi_app, monkeypatch, "extra_type=schirmmiete")
    # Nur Bernd (80, offen) + Carl (60, bezahlt)
    _assert_kpi(html, "Rechnungsvolumen gesamt", "140,00")
    _assert_kpi(html, "Offene Posten", "80,00")
    _assert_kpi(html, "Bereits bezahlt", "60,00")


def test_pdf_invoice_kpis_follow_extra_type_union(kpi_app, monkeypatch):
    from app import db

    with kpi_app.app_context():
        _seed_kpi_data(db)

    html = _pdf_html(kpi_app, monkeypatch, "extra_type=orga&extra_type=schirmmiete")
    # Vereinigungsmenge Anna + Bernd + Carl: 120 + 80 + 60 = 260; offen 80; bezahlt 180
    _assert_kpi(html, "Rechnungsvolumen gesamt", "260,00")
    _assert_kpi(html, "Offene Posten", "80,00")
    _assert_kpi(html, "Bereits bezahlt", "180,00")
