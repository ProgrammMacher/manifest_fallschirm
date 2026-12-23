from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest


@pytest.fixture()
def app_with_pricing_db(tmp_path, monkeypatch):
    runtime_home = tmp_path / "runtime"
    db_file = runtime_home / "manifest_test.db"
    runtime_home.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime_home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(db_file))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime_home / "secrets" / "auth_config.json"))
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
        db.session.add(config)

        period = BillingPricePeriod(
            name="P1",
            valid_from=date(2026, 1, 1),
            valid_to=None,
            orga_fee_eur=Decimal("10.00"),
            orga_fee_mode="period",
            orga_fee_vat_strategy="max_status",
        )
        db.session.add(period)
        db.session.flush()

        sd_td = StatusDefinition(
            code="TD",
            label="Tandemmaster",
            sort_order=10,
            vat_rate=Decimal("19.00"),
            is_active=True,
            valid_from=datetime.utcnow(),
        )
        sd_aff = StatusDefinition(
            code="Aff-Lehrer",
            label="AFF-Lehrer",
            sort_order=20,
            vat_rate=Decimal("19.00"),
            is_active=True,
            valid_from=datetime.utcnow(),
        )
        db.session.add_all([sd_td, sd_aff])

        for code, p1500, p3000, p4000 in [
            ("TD", "50.00", "60.00", "70.00"),
            ("Aff-Lehrer", "80.00", "90.00", "100.00"),
        ]:
            db.session.add(
                BillingPrice(
                    period_id=period.id,
                    status_code=code,
                    height_m=1500,
                    price_eur=Decimal(p1500),
                    ku_credit_payout_basis="gross",
                )
            )
            db.session.add(
                BillingPrice(
                    period_id=period.id,
                    status_code=code,
                    height_m=3000,
                    price_eur=Decimal(p3000),
                    ku_credit_payout_basis="gross",
                )
            )
            db.session.add(
                BillingPrice(
                    period_id=period.id,
                    status_code=code,
                    height_m=4000,
                    price_eur=Decimal(p4000),
                    ku_credit_payout_basis="gross",
                )
            )

        airfield = Flugplatz(name="Testplatz", color="#123456", active=True)
        aircraft = Aircraft(type="Cessna", registration="D-TEST", seats=4, default_height=4000, active=True)
        person = Person(first_name="Max", last_name="Mustermann", phone="123", email="max@example.org", weight_kg=80)
        db.session.add_all([airfield, aircraft, person])
        db.session.flush()

        load = Load(
            load_number=1,
            height_m=4000,
            status="completed",
            created_at=datetime.utcnow(),
            scheduled_time=datetime.utcnow(),
            actual_time=datetime.utcnow(),
            fuel_required=False,
            airfield_id=airfield.id,
            aircraft_id=aircraft.id,
            pricing_model_id=period.id,
        )
        db.session.add(load)
        db.session.flush()

        entry = LoadEntry(
            load_id=load.id,
            person_id=person.id,
            status_definition_id=sd_td.id,
            seat=1,
            height_m=4000,
            status_code="TD",
            billed=True,
            billed_at=datetime.utcnow(),
        )
        db.session.add(entry)
        db.session.flush()

        invoice = Invoice(person_id=person.id, stage="final", is_deleted=False, total_amount=Decimal("70.00"))
        db.session.add(invoice)
        db.session.flush()

        db.session.add(
            InvoiceItem(
                invoice_id=invoice.id,
                load_entry_id=entry.id,
                amount=Decimal("70.00"),
                vat_rate=Decimal("19.00"),
                net_amount=Decimal("58.82"),
                vat_amount=Decimal("11.18"),
                description="Sprung 4000 m - Tandemmaster",
            )
        )

        db.session.commit()

    yield app

    with app.app_context():
        db.session.remove()


def _post_matrix(client, data):
    with client.session_transaction() as sess:
        sess["is_admin"] = True
    return client.post("/pricing/save", data=data, follow_redirects=False)


@pytest.mark.parametrize(
    ("code", "expected_message"),
    [
        ("TD-Vereins-Schirm", "kein offizieller Sprungstatus"),
        ("Td-Vereins-Schirm", "kein offizieller Sprungstatus"),
        ("AFF-LEHRER", "kein offizieller Sprungstatus"),
        ("SCHUELER-AFF-1", "kein offizieller Sprungstatus"),
    ],
)
def test_pricing_save_rejects_retired_and_legacy_aff_without_changes(
    app_with_pricing_db, code, expected_message
):
    from app.models.billing_config import BillingPrice
    from app.models.status_definition import StatusDefinition

    app = app_with_pricing_db

    def snapshot():
        with app.app_context():
            return (
                [
                    (row.id, row.period_id, row.status_code, row.height_m,
                     row.price_eur, row.ku_credit_payout_basis)
                    for row in BillingPrice.query.order_by(BillingPrice.id).all()
                ],
                [
                    (row.id, row.code, row.vat_rate)
                    for row in StatusDefinition.query.order_by(StatusDefinition.id).all()
                ],
            )

    before = snapshot()
    client = app.test_client()
    response = _post_matrix(
        client,
        {"period_id": "1", "status_code": code},
    )
    with client.session_transaction() as session:
        messages = session.pop("_flashes", [])

    assert response.status_code == 302
    assert any(expected_message in message for _category, message in messages)
    assert snapshot() == before


def test_pricing_save_rejects_before_special_status_action(app_with_pricing_db):
    from app import db
    from app.models.pricing_special_status import PricingSpecialStatus

    app = app_with_pricing_db
    with app.app_context():
        special = PricingSpecialStatus(name="Inaktiver Teststatus", is_active=False)
        db.session.add(special)
        db.session.commit()
        special_id = special.id

    client = app.test_client()
    response = _post_matrix(client, {
        "period_id": "1",
        "status_code": "TD-Vereins-Schirm",
        "reactivate_special_status_id": str(special_id),
    })
    with client.session_transaction() as session:
        messages = session.pop("_flashes", [])

    assert response.status_code == 302
    assert any("kein offizieller Sprungstatus" in message for _category, message in messages)
    with app.app_context():
        assert db.session.get(PricingSpecialStatus, special_id).is_active is False


@pytest.mark.parametrize("path", ["/pricing/seed", "/pricing/normalize", "/pricing/reset"])
def test_manual_maintenance_endpoints_are_disabled_without_data_changes(app_with_pricing_db, path):
    from app.models.billing_config import BillingPrice, BillingPricePeriod
    from app.models.invoice_item import InvoiceItem

    app = app_with_pricing_db
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["is_admin"] = True

    def snapshot():
        with app.app_context():
            return {
                "prices": [
                    (row.id, row.period_id, row.status_code, row.height_m,
                     row.price_eur, row.ku_credit_payout_basis)
                    for row in BillingPrice.query.order_by(BillingPrice.id).all()
                ],
                "periods": [
                    (row.id, row.name, row.valid_from, row.valid_to)
                    for row in BillingPricePeriod.query.order_by(BillingPricePeriod.id).all()
                ],
                "invoice_items": [
                    (row.id, row.amount, row.unit_price_gross,
                     row.price_source_eur, row.description)
                    for row in InvoiceItem.query.order_by(InvoiceItem.id).all()
                ],
            }

    before = snapshot()
    response = client.post(
        path,
        data={"period_id": "1", "overwrite": "1"},
        follow_redirects=False,
    )

    assert response.status_code == 404
    assert snapshot() == before


def test_maintenance_buttons_are_removed_but_pdf_and_lock_notice_remain(app_with_pricing_db):
    app = app_with_pricing_db
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["is_admin"] = True

    response = client.get("/pricing/?period_id=1")

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Preisliste PDF / Druck" in html
    assert 'href="/pricing/price-list.pdf?period_id=1"' in html
    assert "Verwendete Einheitspreise sind gesperrt" in html
    assert "Seed ergänzen" not in html
    assert "Kanonisieren" not in html
    assert ">Reset</button>" not in html
    assert 'action="/pricing/seed"' not in html
    assert 'action="/pricing/normalize"' not in html
    assert 'action="/pricing/reset"' not in html


def test_price_seed_service_remains_directly_usable(app_with_pricing_db):
    from app import db
    from app.models.billing_config import BillingPrice, BillingPricePeriod
    from app.services.price_seed_service import PriceSeedService

    app = app_with_pricing_db
    with app.app_context():
        period = db.session.get(BillingPricePeriod, 1)
        result = PriceSeedService.seed_prices_for_period(
            period_name=period.name,
            valid_from=period.valid_from,
            valid_to=period.valid_to,
            orga_fee=period.orga_fee_eur,
            is_homebase_default=period.is_homebase_default,
            overwrite=False,
        )

        assert result["prices_created"] > 0
        assert result["prices_updated"] == 0
        assert Decimal(str(
            BillingPrice.query.filter_by(
                period_id=period.id,
                status_code="TD",
                height_m=3000,
            ).one().price_eur
        )) == Decimal("60.00")


def test_price_reset_service_remains_directly_usable(app_with_pricing_db):
    from app import db
    from app.models.billing_config import BillingPrice, BillingPricePeriod
    from app.services.price_seed_service import PriceSeedService

    app = app_with_pricing_db
    with app.app_context():
        before = BillingPrice.query.filter_by(period_id=1).count()
        assert before > 0

        deleted = PriceSeedService.reset_prices_for_period(period_id=1)

        assert deleted == before
        assert BillingPrice.query.filter_by(period_id=1).count() == 0
        assert db.session.get(BillingPricePeriod, 1) is not None


def test_pricing_save_keeps_locked_fields_but_saves_canopy_rent(app_with_pricing_db):
    from app import db
    from app.models.billing_config import BillingConfig, BillingPrice
    from app.models.status_definition import StatusDefinition

    app = app_with_pricing_db
    client = app.test_client()

    response = _post_matrix(
        client,
        {
            "period_id": "1",
            "status_code": ["TD"],
            "vat_TD": "7.00",
            "price_TD_1500": "50.00",
            "price_TD_3000": "60.00",
            "price_TD_3500": "65.00",
            "price_TD_4000": "99.00",
            "ku_credit_basis_TD": "gross",
            "orga_TD": "1",
            "canopy_rent_verein_eur": "15.00",
            "canopy_rent_verein_max_count": "3",
            "canopy_rent_verein_vat_rate": "7.00",
            "canopy_rent_partner_verein_eur": "15.00",
            "canopy_rent_partner_verein_max_count": "3",
            "canopy_rent_partner_verein_vat_rate": "7.00",
            "canopy_rent_gast_eur": "31.00",
            "canopy_rent_gast_max_count": "3",
            "canopy_rent_gast_vat_rate": "7.00",
            "canopy_rent_tandemmaster_eur": "25.00",
            "canopy_rent_tandemmaster_max_count": "50",
            "canopy_rent_tandemmaster_vat_rate": "19.00",
            "orga_fee_eur": "10.00",
            "orga_fee_mode": "period",
            "orga_fee_vat_strategy": "max_status",
        },
    )

    assert response.status_code == 302

    with app.app_context():
        td = (
            StatusDefinition.query
            .filter_by(code="TD", is_active=True)
            .order_by(StatusDefinition.valid_from.desc())
            .first()
        )
        td_4000 = BillingPrice.query.filter_by(period_id=1, status_code="TD", height_m=4000).first()
        td_3500 = BillingPrice.query.filter_by(period_id=1, status_code="TD", height_m=3500).first()
        cfg = BillingConfig.query.first()

        assert td is not None
        assert td_4000 is not None
        assert td_3500 is not None
        assert cfg is not None

        assert Decimal(str(td.vat_rate)) == Decimal("19.00")
        assert Decimal(str(td_4000.price_eur)) == Decimal("70.00")
        assert Decimal(str(td_3500.price_eur)) == Decimal("65.00")
        assert Decimal(str(cfg.canopy_rent_guest_eur)) == Decimal("31.00")

    with client.session_transaction() as sess:
        flashes = sess.get("_flashes", [])
    messages = " | ".join(msg for _, msg in flashes)
    assert "wurden nicht gespeichert" in messages


def test_pricing_save_persists_unlocked_status_in_same_submit(app_with_pricing_db):
    from app import db
    from app.models.billing_config import BillingPrice

    app = app_with_pricing_db
    client = app.test_client()

    response = _post_matrix(
        client,
        {
            "period_id": "1",
            "status_code": ["TD", "Aff-Lehrer"],
            "vat_TD": "7.00",
            "price_TD_1500": "50.00",
            "price_TD_3000": "60.00",
            "price_TD_4000": "99.00",
            "ku_credit_basis_TD": "gross",
            "orga_TD": "1",
            "vat_Aff-Lehrer": "19.00",
            "price_Aff-Lehrer_1500": "80.00",
            "price_Aff-Lehrer_3000": "90.00",
            "price_Aff-Lehrer_4000": "123.00",
            "ku_credit_basis_Aff-Lehrer": "gross",
            "orga_Aff-Lehrer": "1",
            "canopy_rent_verein_eur": "15.00",
            "canopy_rent_verein_max_count": "3",
            "canopy_rent_verein_vat_rate": "7.00",
            "canopy_rent_partner_verein_eur": "15.00",
            "canopy_rent_partner_verein_max_count": "3",
            "canopy_rent_partner_verein_vat_rate": "7.00",
            "canopy_rent_gast_eur": "20.00",
            "canopy_rent_gast_max_count": "3",
            "canopy_rent_gast_vat_rate": "7.00",
            "canopy_rent_tandemmaster_eur": "25.00",
            "canopy_rent_tandemmaster_max_count": "50",
            "canopy_rent_tandemmaster_vat_rate": "19.00",
            "orga_fee_eur": "10.00",
            "orga_fee_mode": "period",
            "orga_fee_vat_strategy": "max_status",
        },
    )

    assert response.status_code == 302

    with app.app_context():
        td_4000 = BillingPrice.query.filter_by(period_id=1, status_code="TD", height_m=4000).first()
        aff_4000 = BillingPrice.query.filter_by(period_id=1, status_code="Aff-Lehrer", height_m=4000).first()

        assert td_4000 is not None
        assert aff_4000 is not None

        assert Decimal(str(td_4000.price_eur)) == Decimal("70.00")
        assert Decimal(str(aff_4000.price_eur)) == Decimal("123.00")


def test_new_load_uses_aircraft_default_height_and_keeps_manual_height(app_with_pricing_db):
    from app.models.aircraft import Aircraft
    from app.models.billing_config import BillingPricePeriod
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.services.pricing_service import activate_work_period

    app = app_with_pricing_db
    client = app.test_client()

    with app.app_context():
        period_id = BillingPricePeriod.query.one().id
        airfield = Flugplatz.query.first()
        aircraft = Aircraft.query.first()
        airfield_id = airfield.id
        aircraft_id = aircraft.id
        default_height = aircraft.default_height

    with app.app_context():
        activate_work_period(period_id, user="pytest")

    response = client.get("/loads/split?new=1")
    assert response.status_code == 200
    assert f'data-default-height="{default_height}"' in response.get_data(as_text=True)
    assert f'<option value="{default_height}" selected>' in response.get_data(as_text=True)

    base_data = {
        "airfield_id": str(airfield_id),
        "aircraft_id": str(aircraft_id),
        "return_to": "split",
        "show": "active",
        "planned_date": "2026-09-30",
        "planned_start_time": "10:00",
    }
    default_response = client.post("/loads/new", data=base_data)
    assert default_response.status_code == 302

    manual_response = client.post(
        "/loads/new",
        data={**base_data, "height_m": "1500"},
    )
    assert manual_response.status_code == 302

    with app.app_context():
        created_loads = (
            Load.query
            .filter_by(aircraft_id=aircraft_id)
            .order_by(Load.id.desc())
            .limit(2)
            .all()
        )
        assert len(created_loads) == 2
        assert created_loads[0].height_m == 1500
        assert created_loads[1].height_m == default_height


def test_pricing_special_status_deactivates_without_changing_linked_history(app_with_pricing_db):
    from app import db
    from app.models.billing_config import BillingPricePeriod
    from app.models.invoice_item import InvoiceItem
    from app.models.load_entry import LoadEntry
    from app.models.pricing_special_status import (
        PricingSpecialStatus,
        PricingSpecialStatusPrice,
    )

    app = app_with_pricing_db
    with app.app_context():
        entry = LoadEntry.query.first()
        period = BillingPricePeriod.query.first()
        invoice_item = InvoiceItem.query.first()
        assert entry is not None
        assert period is not None
        assert invoice_item is not None
        assert entry.pricing_special_status_id is None

        original_invoice_amount = Decimal(str(invoice_item.amount))
        original_invoice_description = invoice_item.description
        special = PricingSpecialStatus(name="Ju-52", description="Jubiläumsflug")
        db.session.add(special)
        db.session.flush()
        db.session.add(
            PricingSpecialStatusPrice(
                period_id=period.id,
                special_status_id=special.id,
                height_m=4000,
                price_eur=Decimal("120.00"),
            )
        )
        entry.pricing_special_status = special
        entry.pricing_special_status_name_snapshot = special.name
        entry.pricing_special_status_price_snapshot_eur = Decimal("120.00")
        db.session.commit()

        special.is_active = False
        db.session.commit()

        assert special.is_active is False
        assert entry.pricing_special_status_id == special.id
        assert entry.pricing_special_status_name_snapshot == "Ju-52"
        assert entry.pricing_special_status_price_snapshot_eur == Decimal("120.00")
        assert PricingSpecialStatusPrice.query.filter_by(
            special_status_id=special.id,
            period_id=period.id,
            height_m=4000,
        ).count() == 1
        assert Decimal(str(invoice_item.amount)) == original_invoice_amount
        assert invoice_item.description == original_invoice_description


def test_pricing_save_creates_special_status_and_period_prices(app_with_pricing_db):
    from app.models.pricing_special_status import (
        PricingSpecialStatus,
        PricingSpecialStatusPrice,
    )

    app = app_with_pricing_db
    response = _post_matrix(
        app.test_client(),
        {
            "period_id": "1",
            "special_status_new_name": "Ju-52",
            "special_status_new_description": "Jubiläumsflug",
            "special_status_new_active": "1",
            "special_status_new_price_1500": "60,00",
            "special_status_new_price_3000": "90,00",
            "special_status_new_price_3500": "105,00",
            "special_status_new_price_4000": "120,00",
        },
    )
    assert response.status_code == 302

    with app.app_context():
        special = PricingSpecialStatus.query.filter_by(name="Ju-52").one()
        assert special.description == "Jubiläumsflug"
        assert special.is_active is True
        prices = {
            row.height_m: Decimal(str(row.price_eur))
            for row in PricingSpecialStatusPrice.query.filter_by(
                period_id=1,
                special_status_id=special.id,
            ).all()
        }
        assert prices == {
            1500: Decimal("60.00"),
            3000: Decimal("90.00"),
            3500: Decimal("105.00"),
            4000: Decimal("120.00"),
        }


def test_pricing_save_keeps_special_price_locked_for_completed_load(app_with_pricing_db):
    from app import db
    from app.models.load_entry import LoadEntry
    from app.models.pricing_special_status import (
        PricingSpecialStatus,
        PricingSpecialStatusPrice,
    )

    app = app_with_pricing_db
    with app.app_context():
        entry = LoadEntry.query.first()
        special = PricingSpecialStatus(name="Ju-52")
        db.session.add(special)
        db.session.flush()
        db.session.add(PricingSpecialStatusPrice(
            period_id=1,
            special_status_id=special.id,
            height_m=4000,
            price_eur=Decimal("120.00"),
        ))
        entry.pricing_special_status = special
        db.session.commit()
        special_id = special.id

    client = app.test_client()
    response = _post_matrix(
        client,
        {
            "period_id": "1",
            "special_status_id": str(special_id),
            f"special_status_name_{special_id}": "Ju-52",
            f"special_status_active_{special_id}": "1",
            f"special_status_price_{special_id}_1500": "0,00",
            f"special_status_price_{special_id}_3000": "0,00",
            f"special_status_price_{special_id}_4000": "130,00",
        },
    )
    assert response.status_code == 302

    with app.app_context():
        saved_price = PricingSpecialStatusPrice.query.filter_by(
            period_id=1,
            special_status_id=special_id,
            height_m=4000,
        ).one()
        assert Decimal(str(saved_price.price_eur)) == Decimal("120.00")

    with client.session_transaction() as sess:
        flashes = sess.get("_flashes", [])
    assert any("Ju-52 (4000 m)" in message for _category, message in flashes)


def test_copy_pricing_period_copies_special_status_prices(app_with_pricing_db):
    from app import db
    from app.models.billing_config import BillingPricePeriod
    from app.models.pricing_special_status import (
        PricingSpecialStatus,
        PricingSpecialStatusPrice,
    )

    app = app_with_pricing_db
    with app.app_context():
        special = PricingSpecialStatus(name="DC-3")
        db.session.add(special)
        db.session.flush()
        db.session.add(PricingSpecialStatusPrice(
            period_id=1,
            special_status_id=special.id,
            height_m=3000,
            price_eur=Decimal("150.00"),
        ))
        db.session.commit()
        special_id = special.id

    client = app.test_client()
    with client.session_transaction() as sess:
        sess["is_admin"] = True
    response = client.post(
        "/pricing/copy-from-matrix",
        data={
            "source_period_id": "1",
            "name": "P2",
            "valid_from": "01.01.2027",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302

    with app.app_context():
        copied_period = BillingPricePeriod.query.filter_by(name="P2").one()
        copied_price = PricingSpecialStatusPrice.query.filter_by(
            period_id=copied_period.id,
            special_status_id=special_id,
            height_m=3000,
        ).one()
        assert Decimal(str(copied_price.price_eur)) == Decimal("150.00")


def test_pricing_matrix_shows_special_status_management(app_with_pricing_db):
    from app import db
    from app.models.pricing_special_status import PricingSpecialStatus

    app = app_with_pricing_db
    with app.app_context():
        db.session.add(PricingSpecialStatus(
            name="Ballon",
            description="Sonderveranstaltung",
        ))
        db.session.add(PricingSpecialStatus(
            name="Verdeckte Aktion",
            is_active=False,
        ))
        db.session.commit()

    client = app.test_client()
    with client.session_transaction() as sess:
        sess["is_admin"] = True
    response = client.get("/pricing/?period_id=1")

    assert response.status_code == 200
    page = response.get_data(as_text=True)
    assert "Sonderstatus" in page
    assert "Ballon" in page
    assert "Verdeckte Aktion" not in page
    assert "+ Sonderstatus hinzufügen" in page

    inactive_response = client.get(
        "/pricing/?period_id=1&show_inactive_special_statuses=1"
    )
    inactive_page = inactive_response.get_data(as_text=True)
    assert inactive_response.status_code == 200
    assert "Verdeckte Aktion" in inactive_page
    assert "Inaktive Sonderstatus anzeigen" in inactive_page

    with app.app_context():
        app.jinja_env.get_template("billing/pricing_list_pdf.html")


def test_special_statuses_remain_manageable_without_a_selected_matrix(app_with_pricing_db):
    from app import db
    from app.models.load_entry import LoadEntry
    from app.models.pricing_special_status import PricingSpecialStatus

    app = app_with_pricing_db
    with app.app_context():
        special = PricingSpecialStatus(name="Ju-52", is_active=False)
        db.session.add(special)
        db.session.commit()
        special_id = special.id

    client = app.test_client()
    with client.session_transaction() as sess:
        sess["is_admin"] = True

    default_response = client.get("/pricing/?period_id=999")
    default_page = default_response.get_data(as_text=True)
    assert default_response.status_code == 200
    assert "Sonderstatusverwaltung" in default_page
    assert "Keine aktiven Sonderstatus" in default_page
    assert 'name="show_inactive_special_statuses"' in default_page
    assert default_page.index('id="special-status-management-heading"') < default_page.index(
        'name="show_inactive_special_statuses"'
    )
    assert "Inaktive anzeigen" in default_page
    assert "show_inactive_special_statuses=1" in default_page
    assert "Ju-52" not in default_page

    direct_link_response = client.get(
        "/pricing/?show_inactive_special_statuses=1"
    )
    assert "Ju-52" in direct_link_response.get_data(as_text=True)

    inactive_response = client.get(
        "/pricing/?period_id=999&show_inactive_special_statuses=1"
    )
    inactive_page = inactive_response.get_data(as_text=True)
    assert "Ju-52" in inactive_page
    assert "Reaktivieren" in inactive_page
    assert "onclick=\"return confirm('Sonderstatus existiert bereits." not in inactive_page

    duplicate_response = client.post(
        "/pricing/special-status/manage",
        data={
            "action": "create",
            "special_status_new_name": "Ju-52",
            "special_status_new_description": "Duplikatversuch",
            "special_status_new_active": "1",
        },
        follow_redirects=True,
    )
    assert "Sonderstatus existiert bereits. Möchten Sie ihn reaktivieren?" in (
        duplicate_response.get_data(as_text=True)
    )

    reactivate_response = client.post(
        "/pricing/special-status/manage",
        data={
            "action": "reactivate",
            "manage_special_status_id": str(special_id),
            "show_inactive_special_statuses": "1",
        },
    )
    assert reactivate_response.status_code == 302
    with app.app_context():
        special = db.session.get(PricingSpecialStatus, special_id)
        assert special.is_active is True
        assert PricingSpecialStatus.query.filter_by(name="Ju-52").count() == 1

    edit_response = client.post(
        "/pricing/special-status/manage",
        data={
            "action": "save",
            "manage_special_status_id": str(special_id),
            f"special_status_name_{special_id}": "Ju-52 Sonderflug",
            f"special_status_description_{special_id}": "Bearbeitet",
            f"special_status_active_{special_id}": "1",
        },
    )
    assert edit_response.status_code == 302
    with app.app_context():
        special = db.session.get(PricingSpecialStatus, special_id)
        assert special.name == "Ju-52 Sonderflug"
        assert special.description == "Bearbeitet"
        entry = LoadEntry.query.first()
        entry.pricing_special_status = special
        entry.pricing_special_status_name_snapshot = special.name
        unused_special = PricingSpecialStatus(name="Unbenutzter Fallback-Status")
        db.session.add(unused_special)
        db.session.commit()
        unused_special_id = unused_special.id

    blocked_delete_response = client.post(
        "/pricing/special-status/manage",
        data={
            "action": "delete",
            "manage_special_status_id": str(special_id),
        },
    )
    assert blocked_delete_response.status_code == 302
    with app.app_context():
        assert db.session.get(PricingSpecialStatus, special_id) is not None

    delete_response = client.post(
        "/pricing/special-status/manage",
        data={
            "action": "delete",
            "manage_special_status_id": str(unused_special_id),
        },
    )
    assert delete_response.status_code == 302
    with app.app_context():
        assert db.session.get(PricingSpecialStatus, unused_special_id) is None


def test_pricing_save_duplicate_inactive_special_status_offers_reactivation(
    app_with_pricing_db,
):
    from app import db
    from app.models.pricing_special_status import PricingSpecialStatus

    app = app_with_pricing_db
    with app.app_context():
        special = PricingSpecialStatus(name="Ju-52", is_active=False)
        db.session.add(special)
        db.session.commit()
        special_id = special.id

    client = app.test_client()
    response = _post_matrix(
        client,
        {
            "period_id": "1",
            "special_status_new_name": "Ju-52",
            "special_status_new_active": "1",
        },
    )
    assert response.status_code == 302
    with client.session_transaction() as sess:
        messages = " | ".join(message for _, message in sess.get("_flashes", []))
    assert "show_inactive_special_statuses=1" in response.headers["Location"], messages
    with app.app_context():
        assert PricingSpecialStatus.query.filter_by(name="Ju-52").count() == 1
        assert db.session.get(PricingSpecialStatus, special_id).is_active is False

    duplicate_page = client.get(response.headers["Location"]).get_data(as_text=True)
    assert "Sonderstatus existiert bereits. Möchten Sie ihn reaktivieren?" in duplicate_page
    assert "Reaktivieren" in duplicate_page

    reactivate_response = client.post(
        "/pricing/save",
        data={
            "period_id": "1",
            "reactivate_special_status_id": str(special_id),
        },
    )
    assert reactivate_response.status_code == 302
    with app.app_context():
        assert db.session.get(PricingSpecialStatus, special_id).is_active is True


def test_pricing_matrix_deactivation_keeps_special_status_and_prices(app_with_pricing_db):
    from app import db
    from app.models.pricing_special_status import (
        PricingSpecialStatus,
        PricingSpecialStatusPrice,
    )

    app = app_with_pricing_db
    with app.app_context():
        special = PricingSpecialStatus(name="Jubiläumssprung")
        db.session.add(special)
        db.session.flush()
        db.session.add(PricingSpecialStatusPrice(
            period_id=1,
            special_status_id=special.id,
            height_m=4000,
            price_eur=Decimal("100.00"),
        ))
        db.session.commit()
        special_id = special.id

    client = app.test_client()
    response = _post_matrix(
        client,
        {
            "period_id": "1",
            "special_status_id": str(special_id),
            f"special_status_name_{special_id}": "Jubiläumssprung",
            f"special_status_active_{special_id}": "0",
        },
    )
    assert response.status_code == 302

    with app.app_context():
        special = db.session.get(PricingSpecialStatus, special_id)
        price = PricingSpecialStatusPrice.query.filter_by(
            period_id=1,
            special_status_id=special_id,
            height_m=4000,
        ).one()
        assert special is not None
        assert special.is_active is False
        assert Decimal(str(price.price_eur)) == Decimal("100.00")


    response = _post_matrix(
        client,
        {
            "period_id": "1",
            "special_status_id": str(special_id),
            f"special_status_name_{special_id}": "Jubiläumssprung",
            f"special_status_active_{special_id}": "1",
        },
    )
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(PricingSpecialStatus, special_id).is_active is True


def test_pricing_matrix_deletes_unused_special_status_and_prices(app_with_pricing_db):
    from app import db
    from app.models.pricing_special_status import (
        PricingSpecialStatus,
        PricingSpecialStatusPrice,
    )

    app = app_with_pricing_db
    with app.app_context():
        special = PricingSpecialStatus(name="Unbenutzte Aktion")
        db.session.add(special)
        db.session.flush()
        db.session.add(PricingSpecialStatusPrice(
            period_id=1,
            special_status_id=special.id,
            height_m=4000,
            price_eur=Decimal("100.00"),
        ))
        db.session.commit()
        special_id = special.id

    client = app.test_client()
    response = _post_matrix(
        client,
        {
            "period_id": "1",
            "delete_special_status_id": str(special_id),
        },
    )
    assert response.status_code == 302
    with client.session_transaction() as sess:
        messages = " | ".join(message for _, message in sess.get("_flashes", []))
    assert f"Sonderstatus „Unbenutzte Aktion“ wurde gelöscht." in messages
    assert "Fehler beim Löschen" not in messages

    with app.app_context():
        assert db.session.get(PricingSpecialStatus, special_id) is None
        assert PricingSpecialStatusPrice.query.filter_by(
            special_status_id=special_id
        ).count() == 0


def test_manage_special_status_deletes_without_expired_instance_error(
    app_with_pricing_db,
):
    from app import db
    from app.models.pricing_special_status import PricingSpecialStatus

    app = app_with_pricing_db
    with app.app_context():
        special = PricingSpecialStatus(name="Direkt gelöschte Aktion")
        db.session.add(special)
        db.session.commit()
        special_id = special.id

    client = app.test_client()
    with client.session_transaction() as sess:
        sess["is_admin"] = True
    response = client.post(
        "/pricing/special-status/manage",
        data={
            "action": "delete",
            "manage_special_status_id": str(special_id),
        },
    )
    assert response.status_code == 302
    with client.session_transaction() as sess:
        messages = " | ".join(message for _, message in sess.get("_flashes", []))
    assert "Sonderstatus „Direkt gelöschte Aktion“ wurde gelöscht." in messages

    with app.app_context():
        assert db.session.get(PricingSpecialStatus, special_id) is None


def test_pricing_matrix_only_deactivates_special_status_with_invoice_reference(
    app_with_pricing_db,
):
    from app import db
    from app.models.invoice_item import InvoiceItem
    from app.models.pricing_special_status import PricingSpecialStatus

    app = app_with_pricing_db
    with app.app_context():
        special = PricingSpecialStatus(name="Abgerechnete Aktion")
        invoice_item = InvoiceItem(
            invoice_id=1,
            amount=Decimal("100.00"),
            pricing_special_status=special,
            pricing_special_status_name_snapshot=special.name,
        )
        db.session.add_all([special, invoice_item])
        db.session.commit()
        special_id = special.id

    response = _post_matrix(
        app.test_client(),
        {
            "period_id": "1",
            "delete_special_status_id": str(special_id),
        },
    )
    assert response.status_code == 302

    with app.app_context():
        special = db.session.get(PricingSpecialStatus, special_id)
        assert special is not None
        assert special.is_active is True
        assert InvoiceItem.query.filter_by(
            pricing_special_status_id=special_id
        ).count() == 1


def test_pricing_matrix_blocks_delete_when_invoice_snapshot_exists(
    app_with_pricing_db,
):
    from app import db
    from app.models.invoice_item import InvoiceItem
    from app.models.pricing_special_status import PricingSpecialStatus

    app = app_with_pricing_db
    with app.app_context():
        special = PricingSpecialStatus(name="Snapshot-Rechnung")
        db.session.add(special)
        db.session.flush()
        db.session.add(InvoiceItem(
            invoice_id=1,
            amount=Decimal("100.00"),
            pricing_special_status_name_snapshot=special.name,
        ))
        db.session.commit()
        special_id = special.id

    response = _post_matrix(
        app.test_client(),
        {
            "period_id": "1",
            "delete_special_status_id": str(special_id),
        },
    )
    assert response.status_code == 302

    with app.app_context():
        assert db.session.get(PricingSpecialStatus, special_id) is not None


def test_pricing_matrix_blocks_delete_when_completed_load_uses_special_status(
    app_with_pricing_db,
):
    from app import db
    from app.models.invoice_item import InvoiceItem
    from app.models.load_entry import LoadEntry
    from app.models.pricing_special_status import PricingSpecialStatus

    app = app_with_pricing_db
    with app.app_context():
        special = PricingSpecialStatus(name="Gespeicherte Load-Aktion")
        db.session.add(special)
        db.session.flush()
        entry = LoadEntry.query.first()
        InvoiceItem.query.filter_by(load_entry_id=entry.id).delete(
            synchronize_session=False
        )
        entry.pricing_special_status = special
        entry.pricing_special_status_name_snapshot = special.name
        entry.pricing_special_status_price_snapshot_eur = None
        db.session.commit()
        special_id = special.id

    response = _post_matrix(
        app.test_client(),
        {
            "period_id": "1",
            "delete_special_status_id": str(special_id),
        },
    )
    assert response.status_code == 302

    with app.app_context():
        special = db.session.get(PricingSpecialStatus, special_id)
        assert special is not None
        assert special.is_active is True
        assert LoadEntry.query.filter_by(
            pricing_special_status_id=special_id
        ).count() == 1


def test_pricing_matrix_allows_delete_when_open_load_uses_special_status(
    app_with_pricing_db,
):
    from app import db
    from app.models.invoice_item import InvoiceItem
    from app.models.load_entry import LoadEntry
    from app.models.pricing_special_status import PricingSpecialStatus

    app = app_with_pricing_db
    with app.app_context():
        special = PricingSpecialStatus(name="Offene Load-Aktion")
        db.session.add(special)
        db.session.flush()
        entry = LoadEntry.query.first()
        InvoiceItem.query.filter_by(load_entry_id=entry.id).delete(
            synchronize_session=False
        )
        entry.load.status = "open"
        entry.pricing_special_status = special
        entry.pricing_special_status_name_snapshot = special.name
        entry.pricing_special_status_price_snapshot_eur = None
        db.session.commit()
        special_id = special.id
        entry_id = entry.id

    response = _post_matrix(
        app.test_client(),
        {
            "period_id": "1",
            "delete_special_status_id": str(special_id),
        },
    )
    assert response.status_code == 302

    with app.app_context():
        assert db.session.get(PricingSpecialStatus, special_id) is None
        assert db.session.get(LoadEntry, entry_id).pricing_special_status_id is None


def test_pricing_matrix_blocks_delete_when_open_load_has_price_snapshot(
    app_with_pricing_db,
):
    from app import db
    from app.models.invoice_item import InvoiceItem
    from app.models.load_entry import LoadEntry
    from app.models.pricing_special_status import PricingSpecialStatus

    app = app_with_pricing_db
    with app.app_context():
        special = PricingSpecialStatus(name="Offene Load-Aktion mit Snapshot")
        db.session.add(special)
        db.session.flush()
        entry = LoadEntry.query.first()
        InvoiceItem.query.filter_by(load_entry_id=entry.id).delete(
            synchronize_session=False
        )
        entry.load.status = "open"
        entry.pricing_special_status = special
        entry.pricing_special_status_name_snapshot = special.name
        entry.pricing_special_status_price_snapshot_eur = Decimal("120.00")
        db.session.commit()
        special_id = special.id

    response = _post_matrix(
        app.test_client(),
        {
            "period_id": "1",
            "delete_special_status_id": str(special_id),
        },
    )
    assert response.status_code == 302

    with app.app_context():
        assert db.session.get(PricingSpecialStatus, special_id) is not None


def test_pricing_matrix_ignores_orphaned_name_snapshot_when_deleting_status(
    app_with_pricing_db,
):
    from app import db
    from app.models.load_entry import LoadEntry
    from app.models.person import Person
    from app.models.pricing_special_status import PricingSpecialStatus

    app = app_with_pricing_db
    with app.app_context():
        special = PricingSpecialStatus(name="Gelöschte Test-Load-Aktion")
        db.session.add(special)
        db.session.flush()
        entry = LoadEntry(
            load_id=999999,
            person_id=Person.query.first().id,
            height_m=4000,
            status_code="TD",
            pricing_special_status_name_snapshot=special.name,
        )
        db.session.add(entry)
        db.session.commit()
        special_id = special.id
        entry_id = entry.id

    response = _post_matrix(
        app.test_client(),
        {
            "period_id": "1",
            "delete_special_status_id": str(special_id),
        },
    )
    assert response.status_code == 302

    with app.app_context():
        assert db.session.get(PricingSpecialStatus, special_id) is None
        assert db.session.get(LoadEntry, entry_id).pricing_special_status_name_snapshot == (
            "Gelöschte Test-Load-Aktion"
        )


def _create_open_verein_load(app):
    from datetime import datetime

    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    with app.app_context():
        aircraft = Aircraft.query.first()
        airfield = Flugplatz.query.first()
        person = Person.query.first()
        load = Load(
            load_number=2,
            height_m=4000,
            status="scheduled",
            created_at=datetime.utcnow(),
            scheduled_time=datetime.utcnow(),
            actual_time=datetime.utcnow(),
            fuel_required=False,
            airfield_id=airfield.id,
            aircraft_id=aircraft.id,
            pricing_model_id=1,
        )
        db.session.add(load)
        db.session.flush()
        entry = LoadEntry(
            load_id=load.id,
            person_id=person.id,
            seat=1,
            height_m=4000,
            status_code="Verein",
        )
        db.session.add(entry)
        db.session.commit()
        return load.id, entry.id, person.id


def test_load_special_status_api_is_separate_and_active_only(app_with_pricing_db):
    from app import db
    from app.models.pricing_special_status import PricingSpecialStatus

    app = app_with_pricing_db
    with app.app_context():
        active = PricingSpecialStatus(name="Ju-52")
        inactive = PricingSpecialStatus(name="Alte Aktion", is_active=False)
        db.session.add_all([active, inactive])
        db.session.commit()
        active_id = active.id

    client = app.test_client()
    special_response = client.get("/loads/api/pricing-special-statuses")
    normal_response = client.get("/loads/api/status/list")

    assert special_response.status_code == 200
    assert special_response.get_json() == [
        {"id": active_id, "name": "Ju-52", "description": ""}
    ]
    assert normal_response.status_code == 200
    assert "Ju-52" not in {item["code"] for item in normal_response.get_json()}


@pytest.mark.parametrize("special_name", ["Ju-52", "DC-3"])
def test_load_save_stores_special_status_as_status_code(app_with_pricing_db, special_name):
    from app import db
    from app.models.load_entry import LoadEntry
    from app.models.pricing_special_status import PricingSpecialStatus
    from app.models.status_definition import StatusDefinition

    app = app_with_pricing_db
    load_id, entry_id, person_id = _create_open_verein_load(app)
    with app.app_context():
        special = PricingSpecialStatus(name=special_name)
        db.session.add(special)
        db.session.commit()
        special_id = special.id
        entry = db.session.get(LoadEntry, entry_id)
        normal_status = StatusDefinition(
            code="Verein",
            label="Verein",
            valid_from=datetime.utcnow(),
        )
        db.session.add(normal_status)
        db.session.flush()
        entry.status_definition = normal_status
        entry.pricing_special_status = special
        entry.pricing_special_status_name_snapshot = special.name
        db.session.commit()

    client = app.test_client()
    response = client.post(
        f"/loads/{load_id}/save",
        data={
            "height_m": "4000",
            "fuel_required": "0",
            "extra_seats_ui": "0",
            "seat_1_person": str(person_id),
            "seat_1_status_code": f"__pricing_special_status__:{special_id}",
            "seat_1_height_m": "4000",
            "seat_1_pricing_special_status_id": str(special_id),
        },
        follow_redirects=False,
    )
    assert response.status_code == 302

    editor_response = client.get(f"/loads/{load_id}/edit")
    assert editor_response.status_code == 200
    editor_html = editor_response.get_data(as_text=True)
    assert 'name="seat_1_pricing_special_status_name"' not in editor_html
    assert 'name="seat_1_pricing_special_status_id"' in editor_html
    assert "data-pricing-special-status-initial-name" not in editor_html
    assert "Sonderstatus (Preis)" not in editor_html

    with app.app_context():
        entry = db.session.get(LoadEntry, entry_id)
        assert entry.status_code == special_name
        assert entry.status_definition_id is None
        assert entry.pricing_special_status_id == special_id
        assert entry.pricing_special_status_name_snapshot == special_name
        assert entry.pricing_special_status_price_snapshot_eur is None
        assert f'data-initial="{special_name}"' in editor_html


def test_load_save_rejects_inactive_special_status_for_new_assignment(app_with_pricing_db):
    from app import db
    from app.models.load_entry import LoadEntry
    from app.models.pricing_special_status import PricingSpecialStatus

    app = app_with_pricing_db
    load_id, entry_id, person_id = _create_open_verein_load(app)
    with app.app_context():
        special = PricingSpecialStatus(name="Inaktive Aktion", is_active=False)
        db.session.add(special)
        db.session.commit()
        special_id = special.id

    response = app.test_client().post(
        f"/loads/{load_id}/save",
        data={
            "height_m": "4000",
            "fuel_required": "0",
            "extra_seats_ui": "0",
            "seat_1_person": str(person_id),
            "seat_1_status_code": "Verein",
            "seat_1_height_m": "4000",
            "seat_1_pricing_special_status_id": str(special_id),
        },
        follow_redirects=False,
    )
    assert response.status_code == 302

    with app.app_context():
        entry = db.session.get(LoadEntry, entry_id)
        assert entry.status_code == "Verein"
        assert entry.pricing_special_status_id is None


def test_special_status_price_overrides_normal_price_and_snapshot_is_stable(app_with_pricing_db):
    from app import db
    from app.models.invoice_item import InvoiceItem
    from app.models.load_entry import LoadEntry
    from app.models.pricing_special_status import (
        PricingSpecialStatus,
        PricingSpecialStatusPrice,
    )
    from app.services.billing_service import BillingService

    app = app_with_pricing_db
    with app.app_context():
        entry = LoadEntry.query.first()
        invoice_item = InvoiceItem.query.filter_by(load_entry_id=entry.id).one()
        original_invoice_amount = Decimal(str(invoice_item.amount))
        special = PricingSpecialStatus(name="Ju-52")
        db.session.add(special)
        db.session.flush()
        special_price = PricingSpecialStatusPrice(
            period_id=1,
            special_status_id=special.id,
            height_m=4000,
            price_eur=Decimal("120.00"),
        )
        db.session.add(special_price)
        assert BillingService.calculate_price_for_entry(entry) == Decimal("70.00")
        entry.pricing_special_status = special
        db.session.commit()

        assert BillingService.calculate_price_for_entry(entry) == Decimal("120.00")
        assert BillingService.get_entry_vat_rate(entry) == Decimal("19.00")
        assert BillingService.get_ku_credit_payout_basis_for_entry(entry=entry) == "gross"

        missing_price_status = PricingSpecialStatus(name="No price")
        db.session.add(missing_price_status)
        db.session.flush()
        entry.pricing_special_status = missing_price_status
        db.session.flush()
        assert BillingService.calculate_price_for_entry(entry) == Decimal("0.00")
        entry.pricing_special_status = special
        db.session.flush()

        entry.pricing_special_status_price_snapshot_eur = Decimal("120.00")
        special_price.price_eur = Decimal("150.00")
        db.session.commit()
        assert BillingService.calculate_price_for_entry(entry) == Decimal("120.00")
        assert Decimal(str(invoice_item.amount)) == original_invoice_amount


def test_period_delete_is_blocked_when_special_status_is_in_load_history(app_with_pricing_db):
    from app import db
    from app.models.billing_config import BillingPricePeriod
    from app.models.load_entry import LoadEntry
    from app.models.pricing_special_status import (
        PricingSpecialStatus,
        PricingSpecialStatusPrice,
    )

    app = app_with_pricing_db
    with app.app_context():
        entry = LoadEntry.query.first()
        special = PricingSpecialStatus(name="Jubiläumssprung")
        db.session.add(special)
        db.session.flush()
        db.session.add(PricingSpecialStatusPrice(
            period_id=1,
            special_status_id=special.id,
            height_m=4000,
            price_eur=Decimal("100.00"),
        ))
        entry.pricing_special_status = special
        db.session.commit()
        special_id = special.id

    client = app.test_client()
    with client.session_transaction() as sess:
        sess["is_admin"] = True
    response = client.post(
        "/pricing/period/delete",
        data={"period_id": "1"},
        follow_redirects=False,
    )
    assert response.status_code == 302

    with app.app_context():
        assert BillingPricePeriod.query.get(1) is not None
        assert PricingSpecialStatusPrice.query.filter_by(
            period_id=1,
            special_status_id=special_id,
        ).count() == 1


def test_load_completion_freezes_special_status_price(app_with_pricing_db):
    from app import db
    from app.models.load_entry import LoadEntry
    from app.models.pricing_special_status import (
        PricingSpecialStatus,
        PricingSpecialStatusPrice,
    )

    app = app_with_pricing_db
    load_id, entry_id, _person_id = _create_open_verein_load(app)
    with app.app_context():
        special = PricingSpecialStatus(name="DC-3")
        db.session.add(special)
        db.session.flush()
        db.session.add(PricingSpecialStatusPrice(
            period_id=1,
            special_status_id=special.id,
            height_m=4000,
            price_eur=Decimal("130.00"),
        ))
        entry = db.session.get(LoadEntry, entry_id)
        entry.pricing_special_status = special
        entry.pricing_special_status_name_snapshot = special.name
        db.session.commit()

    response = app.test_client().post(
        f"/loads/{load_id}/complete",
        data={},
        follow_redirects=False,
    )
    assert response.status_code == 302

    with app.app_context():
        entry = db.session.get(LoadEntry, entry_id)
        assert entry.load.status == "completed"
        assert Decimal(str(entry.pricing_special_status_price_snapshot_eur)) == Decimal("130.00")


def test_invoice_item_uses_special_price_and_status_as_description(app_with_pricing_db):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load_entry import LoadEntry
    from app.models.pricing_special_status import (
        PricingSpecialStatus,
        PricingSpecialStatusPrice,
    )
    from app.services.billing_service import BillingService

    app = app_with_pricing_db
    with app.app_context():
        entry = LoadEntry.query.first()
        historical_item = InvoiceItem.query.filter_by(load_entry_id=entry.id).one()
        historical_description = historical_item.description
        special = PricingSpecialStatus(name="Ballon")
        db.session.add(special)
        db.session.flush()
        db.session.add(PricingSpecialStatusPrice(
            period_id=1,
            special_status_id=special.id,
            height_m=4000,
            price_eur=Decimal("120.00"),
        ))
        entry.status_code = special.name
        entry.pricing_special_status = special
        entry.pricing_special_status_name_snapshot = "Ballon"
        invoice = Invoice(
            person_id=entry.person_id,
            stage="final",
            is_deleted=False,
            total_amount=Decimal("0.00"),
        )
        db.session.add(invoice)
        db.session.flush()

        BillingService._add_jump_items(invoice, [entry], mark_billed=False)
        db.session.flush()
        item = InvoiceItem.query.filter_by(invoice_id=invoice.id).one()

        assert Decimal(str(item.amount)) == Decimal("120.00")
        assert item.description == "Sprung 4000 m – Ballon"
        assert "Sonderstatus" not in item.description
        assert item.pricing_special_status_id == special.id
        assert item.pricing_special_status_name_snapshot == "Ballon"
        assert historical_item.description == historical_description


@pytest.mark.parametrize(
    ("field", "value", "expected_message"),
    [
        ("canopy_rent_verein_eur", "0.00", "Mietpreis"),
        ("canopy_rent_verein_eur", "-1.00", "Mietpreis"),
        ("canopy_rent_verein_max_count", "0", "Tageshöchstgrenze"),
        ("canopy_rent_verein_max_count", "-2", "Tageshöchstgrenze"),
        ("canopy_rent_verein_max_count", "1.5", "Tageshöchstgrenze"),
        ("canopy_rent_gast_max_count", "abc", "Tageshöchstgrenze"),
    ],
)
def test_pricing_save_rejects_invalid_canopy_values_before_any_write(
    app_with_pricing_db, field, value, expected_message
):
    from app.models.billing_config import BillingConfig, BillingPrice
    from app.models.status_definition import StatusDefinition

    app = app_with_pricing_db

    def snapshot():
        with app.app_context():
            config = BillingConfig.query.first()
            config_values = tuple(
                str(getattr(config, name))
                for name in (
                    "canopy_rent_member_eur",
                    "canopy_rent_member_max_count",
                    "canopy_rent_member_vat_rate",
                    "canopy_rent_partner_member_eur",
                    "canopy_rent_partner_member_max_count",
                    "canopy_rent_partner_member_vat_rate",
                    "canopy_rent_guest_eur",
                    "canopy_rent_guest_max_count",
                    "canopy_rent_guest_vat_rate",
                    "canopy_rent_tm_eur",
                    "canopy_rent_tm_max_count",
                    "canopy_rent_tm_vat_rate",
                )
            )
            prices = [
                (row.id, row.period_id, row.status_code, row.height_m, str(row.price_eur))
                for row in BillingPrice.query.order_by(BillingPrice.id.asc()).all()
            ]
            statuses = [
                (row.id, row.code, str(row.vat_rate), row.is_active)
                for row in StatusDefinition.query.order_by(StatusDefinition.id.asc()).all()
            ]
            return config_values, prices, statuses

    before = snapshot()
    client = app.test_client()
    response = _post_matrix(client, {"period_id": "1", field: value})

    assert response.status_code == 302
    assert snapshot() == before
    with client.session_transaction() as sess:
        messages = " | ".join(message for _, message in sess.get("_flashes", []))
    assert expected_message in messages


def test_invalid_canopy_cap_also_blocks_special_status_write(app_with_pricing_db):
    from app import db
    from app.models.billing_config import BillingConfig
    from app.models.pricing_special_status import PricingSpecialStatus

    app = app_with_pricing_db
    with app.app_context():
        special = PricingSpecialStatus(name="Gesperrte Aktion", is_active=False)
        db.session.add(special)
        db.session.commit()
        special_id = special.id

    client = app.test_client()
    response = _post_matrix(client, {
        "period_id": "1",
        "reactivate_special_status_id": str(special_id),
        "canopy_rent_verein_max_count": "0",
    })

    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(PricingSpecialStatus, special_id).is_active is False
        assert BillingConfig.query.first().canopy_rent_member_max_count == 3
    with client.session_transaction() as sess:
        messages = " | ".join(message for _, message in sess.get("_flashes", []))
    assert "Tageshöchstgrenze" in messages
