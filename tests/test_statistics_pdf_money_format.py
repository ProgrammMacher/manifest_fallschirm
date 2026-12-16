from datetime import date, datetime
from decimal import Decimal

import pytest


@pytest.fixture()
def money_app(tmp_path, monkeypatch):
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


def _seed_large_amounts(db):
    """Ein Sprung zu 1.500,00 € + Orga 30,00 € → Summen über 1.000 €."""
    from app.models.aircraft import Aircraft
    from app.models.billing_config import BillingConfig, BillingPrice, BillingPricePeriod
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

    db.session.add(
        BillingPrice(
            period_id=period.id,
            status_code="Verein",
            height_m=4000,
            price_eur=Decimal("1500.00"),
        )
    )
    db.session.add(
        StatusDefinition(
            code="Verein",
            label="Verein",
            sort_order=10,
            vat_rate=Decimal("19.00"),
            is_active=True,
            valid_from=datetime(2020, 1, 1),
        )
    )

    airfield = Flugplatz(name="Testplatz", active=True)
    aircraft = Aircraft(type="Cessna", registration="D-MON", seats=4, default_height=4000, active=True)
    db.session.add_all([airfield, aircraft])

    person = Person(first_name="Anna", last_name="Alpha", phone="111", weight_kg=80)
    db.session.add(person)
    db.session.flush()

    load = Load(
        load_number=1,
        height_m=4000,
        status="completed",
        actual_time=datetime(2026, 6, 1, 10, 0),
        airfield_id=airfield.id,
        aircraft_id=aircraft.id,
        pricing_model_id=period.id,
    )
    db.session.add(load)
    db.session.flush()

    db.session.add(
        LoadEntry(
            load_id=load.id,
            person_id=person.id,
            height_m=4000,
            status_code="Verein",
            gear_rental=False,
        )
    )
    db.session.commit()


def test_fmt_money_de_uses_german_thousand_separator():
    from app.routes.load import _fmt_money_de

    assert _fmt_money_de(Decimal("20655.50")) == "20.655,50"
    assert _fmt_money_de(Decimal("8192.50")) == "8.192,50"
    assert _fmt_money_de(Decimal("29253.00")) == "29.253,00"
    assert _fmt_money_de(Decimal("27219.72")) == "27.219,72"
    assert _fmt_money_de(Decimal("2033.28")) == "2.033,28"
    assert _fmt_money_de(Decimal("1234.5")) == "1.234,50"
    assert _fmt_money_de(Decimal("123456.78")) == "123.456,78"
    assert _fmt_money_de(Decimal("999.99")) == "999,99"
    assert _fmt_money_de(Decimal("0")) == "0,00"
    assert _fmt_money_de(Decimal("-1234.5")) == "-1.234,50"


def test_pdf_money_amounts_use_german_thousand_separators(money_app, monkeypatch):
    from app import db
    from app.routes import load as load_routes

    with money_app.app_context():
        _seed_large_amounts(db)

    captured = {}

    def _fake_generate_pdf_from_html(html, **kwargs):
        captured["html"] = html
        return b"%PDF-1.4 test", None

    monkeypatch.setattr(load_routes, "generate_pdf_from_html", _fake_generate_pdf_from_html)

    response = _admin_client(money_app).get("/loads/statistics/report.pdf")
    assert response.status_code == 200
    html = captured["html"]

    # Summary-Tiles (vorformatiert über _fmt_money_de): 1.500,00 € Sprung + 30,00 € Orga
    assert '<div class="summary-value">1.500,00</div>' in html
    assert '<div class="summary-value">1.530,00</div>' in html
    # Inline-formatierte Summen-Tabelle ebenfalls mit Tausendertrennzeichen
    assert "1.500,00 €" in html
    assert "1.530,00 €" in html
    # Keine ungruppierten Beträge
    assert ">1500,00<" not in html
    assert ">1530,00<" not in html
