from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest


@pytest.fixture()
def app(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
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
        db.engine.dispose(close=True)
        db.drop_all()
        db.create_all()

        config = BillingConfig(
            company_name="TD Miettest", street="Testweg 1", zip_code="12345", city="Dessau",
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
            canopy_rent_tm_max_count=2,
            canopy_rent_tm_vat_rate=Decimal("19.00"),
        )
        period = BillingPricePeriod(
            name="TD Miettest", valid_from=date(2026, 1, 1), valid_to=None,
            orga_fee_eur=Decimal("0.00"), orga_fee_mode="period",
            orga_fee_vat_strategy="max_status",
        )
        status = StatusDefinition(
            code="TD", label="Tandemmaster", sort_order=60,
            vat_rate=Decimal("19.00"), is_active=True,
            valid_from=datetime(2026, 1, 1),
        )
        field = Flugplatz(name="TD Testplatz", color="#123456", active=True)
        aircraft = Aircraft(
            type="Testflugzeug", registration="D-TDTEST", seats=4,
            default_height=3000, active=True,
        )
        person = Person(
            first_name="TD", last_name="Miettest", phone="123",
            weight_kg=80, is_tandemmaster=True,
        )
        db.session.add_all([config, period, status, field, aircraft, person])
        db.session.flush()
        db.session.add(BillingPrice(
            period_id=period.id, status_code="TD", height_m=3000,
            price_eur=Decimal("-75.00"), ku_credit_payout_basis="gross",
        ))
        db.session.commit()
        app.config["TD_TEST"] = {
            "period_id": period.id, "person_id": person.id,
            "field_id": field.id, "aircraft_id": aircraft.id,
        }

    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


def _add_td_entry(app, *, gear_rental: bool, load_number: int, period_id: int | None = None) -> int:
    from app import db
    from app.models.load import Load
    from app.models.load_entry import LoadEntry

    ids = app.config["TD_TEST"]
    with app.app_context():
        load = Load(
            load_number=load_number, status="completed", height_m=3000,
            actual_time=datetime(2026, 1, 15, 10, 0),
            created_at=datetime(2026, 1, 15, 10, 0),
            airfield_id=ids["field_id"], aircraft_id=ids["aircraft_id"],
            pricing_model_id=period_id or ids["period_id"],
        )
        db.session.add(load)
        db.session.flush()
        entry = LoadEntry(
            load_id=load.id, person_id=ids["person_id"], status_definition_id=None,
            seat=1, status_code="TD", height_m=3000,
            gear_rental=gear_rental, billed=False,
        )
        db.session.add(entry)
        db.session.commit()
        return entry.id


def _create_invoice(app) -> int:
    from app import db
    from app.services.billing_service import BillingService

    with app.app_context():
        invoice = BillingService.create_invoice_for_person(app.config["TD_TEST"]["person_id"])
        assert invoice is not None
        db.session.commit()
        return invoice.id


@pytest.mark.parametrize("basis", ["gross", "net"])
def test_td_without_gear_rental_has_only_jump_item(app, basis):
    from app import db
    from app.models.billing_config import BillingPrice
    from app.models.invoice import Invoice
    from app.models.load_entry import LoadEntry
    from app.services.billing_service import BillingService

    with app.app_context():
        price = BillingPrice.query.filter_by(
            period_id=app.config["TD_TEST"]["period_id"],
            status_code="TD",
            height_m=3000,
        ).one()
        price.ku_credit_payout_basis = basis
        db.session.commit()

    entry_id = _add_td_entry(app, gear_rental=False, load_number=1)
    invoice_id = _create_invoice(app)

    with app.app_context():
        invoice = Invoice.query.get(invoice_id)
        entry = LoadEntry.query.get(entry_id)
        assert Decimal(str(invoice.total_amount)) == Decimal("-75.00")
        assert len(invoice.items) == 1
        jump = invoice.items[0]
        assert jump.description.startswith("Sprung")
        assert Decimal(str(jump.amount)) == Decimal("-75.00")
        assert Decimal(str(jump.vat_rate)) == Decimal("19.00")
        assert not any(item.description.startswith(("Schirmmiete", "Fallschirmmiete", "Miete Fallschirm")) for item in invoice.items)
        assert BillingService.get_ku_credit_payout_basis_for_entry(entry=entry) == basis


def test_td_with_gear_rental_has_separate_vat_correct_rent_item(app):
    from app.models.invoice import Invoice

    _add_td_entry(app, gear_rental=True, load_number=1)
    invoice_id = _create_invoice(app)

    with app.app_context():
        invoice = Invoice.query.get(invoice_id)
        assert Decimal(str(invoice.total_amount)) == Decimal("-50.00")
        assert len(invoice.items) == 2
        jump = next(item for item in invoice.items if item.description.startswith("Sprung"))
        rent = next(item for item in invoice.items if item.description.startswith("Fallschirmmiete"))
        assert Decimal(str(jump.amount)) == Decimal("-75.00")
        assert rent.id != jump.id
        assert "Fallschirmmiete Tandemmaster" in rent.description
        assert Decimal(str(rent.amount)) == Decimal("25.00")
        assert Decimal(str(rent.vat_rate)) == Decimal("19.00")
        assert Decimal(str(rent.net_amount)) == Decimal("21.01")
        assert Decimal(str(rent.vat_amount)) == Decimal("3.99")


def test_td_rent_uses_existing_daily_cap(app):
    from app.models.invoice import Invoice

    for load_number in (1, 2, 3):
        _add_td_entry(app, gear_rental=True, load_number=load_number)
    invoice_id = _create_invoice(app)

    with app.app_context():
        invoice = Invoice.query.get(invoice_id)
        jumps = [item for item in invoice.items if item.description.startswith("Sprung")]
        rents = [item for item in invoice.items if item.description.startswith("Fallschirmmiete")]
        assert len(jumps) == 3
        assert len(rents) == 1
        assert "2 × 25,00" in rents[0].description
        assert Decimal(str(rents[0].amount)) == Decimal("50.00")
        assert Decimal(str(rents[0].vat_rate)) == Decimal("19.00")
        assert Decimal(str(invoice.total_amount)) == Decimal("-175.00")


def test_td_ku_basis_and_amount_are_period_specific(app):
    from app import db
    from app.models.billing_config import BillingPrice, BillingPricePeriod
    from app.models.load_entry import LoadEntry
    from app.services.billing_service import BillingService

    definitions = (
        (2, Decimal("-75.00"), "gross"),
        (6, Decimal("-75.00"), "gross"),
        (7, Decimal("-89.25"), "net"),
    )
    with app.app_context():
        for period_id, price, basis in definitions:
            db.session.add(BillingPricePeriod(
                id=period_id,
                name=f"KU-Periode {period_id}",
                valid_from=date(2026, 1, 1),
                valid_to=None,
                orga_fee_eur=Decimal("0.00"),
                orga_fee_mode="period",
                orga_fee_vat_strategy="max_status",
            ))
            db.session.add(BillingPrice(
                period_id=period_id,
                status_code="TD",
                height_m=3000,
                price_eur=price,
                ku_credit_payout_basis=basis,
            ))
        db.session.commit()

    for period_id, expected_price, expected_basis in definitions:
        entry_id = _add_td_entry(
            app, gear_rental=False, load_number=period_id, period_id=period_id
        )
        with app.app_context():
            entry = LoadEntry.query.get(entry_id)
            period = BillingPricePeriod.query.get(period_id)
            assert BillingService.calculate_price_for_entry(entry) == expected_price
            assert BillingService.get_ku_credit_payout_basis_for_entry(
                entry=entry, period=period
            ) == expected_basis
            assert BillingService.get_ku_credit_payout_amount_for_entry(
                entry=entry, period=period
            ) == Decimal("-75.00")
            price_row = BillingPrice.query.filter_by(
                period_id=period_id, status_code="TD", height_m=3000
            ).one()
            assert Decimal(str(price_row.price_eur)) == expected_price
            assert price_row.ku_credit_payout_basis == expected_basis


def test_vat_rate_uses_exact_official_code_with_null_reference(app):
    from app import db
    from app.models.load_entry import LoadEntry
    from app.models.status_definition import StatusDefinition
    from app.services.billing_service import BillingService

    entry_id = _add_td_entry(app, gear_rental=False, load_number=1)
    definitions = {
        "Lehrer": Decimal("0.00"),
        "Aff-Lehrer": Decimal("19.00"),
        "Schueler-Aff-1": Decimal("0.00"),
        "Schueler-Aff-2": Decimal("0.00"),
        "Schüler": Decimal("0.00"),
        "Verein": Decimal("7.00"),
        "Gast": Decimal("7.00"),
        "AFF-LEHRER": Decimal("19.00"),
    }
    with app.app_context():
        for code, vat_rate in definitions.items():
            db.session.add(StatusDefinition(
                code=code,
                label=code,
                vat_rate=vat_rate,
                is_active=True,
                valid_from=datetime(2026, 1, 1),
            ))
        db.session.commit()
        parent = LoadEntry.query.get(entry_id)
        assert parent.status_definition_id is None
        assert BillingService.get_entry_vat_rate(parent) == Decimal("19.00")
        for code, expected in definitions.items():
            entry = LoadEntry(
                load_id=parent.load_id,
                person_id=parent.person_id,
                status_definition_id=None,
                seat=99,
                status_code=code,
                height_m=3000,
            )
            expected_rate = Decimal("0.00") if code == "AFF-LEHRER" else expected
            assert BillingService.get_entry_vat_rate(entry) == expected_rate, code

        unknown = LoadEntry(
            load_id=parent.load_id,
            person_id=parent.person_id,
            status_definition_id=None,
            seat=100,
            status_code="Alter-Status",
            height_m=3000,
        )
        assert BillingService.get_entry_vat_rate(unknown) == Decimal("0.00")
