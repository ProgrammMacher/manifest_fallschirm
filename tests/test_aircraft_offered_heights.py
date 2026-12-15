from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest


@pytest.fixture()
def offered_app(tmp_path, monkeypatch):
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

    app = create_app()
    app.config.update(TESTING=True)

    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)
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


def test_central_height_source_provides_ordered_lists():
    from app import constants

    assert 3500 in constants.VALID_HEIGHTS
    assert 600 in constants.VALID_HEIGHTS
    assert 6000 in constants.VALID_HEIGHTS
    assert 7500 in constants.VALID_HEIGHTS
    assert constants.get_valid_heights() == [600, 1500, 3000, 3500, 4000, 6000, 7500]
    assert constants.get_valid_heights_desc() == [7500, 6000, 4000, 3500, 3000, 1500, 600]


def test_aircraft_offered_heights_save_load_and_empty_means_all(offered_app):
    from app import db
    from app.models.aircraft import Aircraft

    client = _admin_client(offered_app)

    assert client.post(
        "/aircraft/new",
        data={
            "type": "Test",
            "registration": "D-OFF1",
            "seats": "4",
            "default_height": "3000",
            "active": "on",
            "offered_height": ["4000", "3500"],
        },
    ).status_code == 302

    with offered_app.app_context():
        aircraft = Aircraft.query.filter_by(registration="D-OFF1").one()
        aircraft_id = aircraft.id
        assert aircraft.offered_heights_list == [3500, 4000]  # aufsteigend gespeichert

    # Keine Auswahl -> leere Liste == alle Höhen werden angeboten.
    assert client.post(
        f"/aircraft/{aircraft_id}/edit",
        data={
            "type": "Test",
            "registration": "D-OFF1",
            "seats": "4",
            "default_height": "3000",
            "active": "on",
        },
    ).status_code == 302
    with offered_app.app_context():
        assert db.session.get(Aircraft, aircraft_id).offered_heights_list == []


def test_aircraft_form_renders_descending_offered_heights(offered_app):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.aircraft_offered_height import AircraftOfferedHeight

    with offered_app.app_context():
        aircraft = Aircraft(type="Test", registration="D-FORM", seats=4, default_height=3000)
        db.session.add(aircraft)
        db.session.flush()
        aircraft.offered_heights = [
            AircraftOfferedHeight(height_m=3000),
            AircraftOfferedHeight(height_m=4000),
        ]
        db.session.commit()
        aircraft_id = aircraft.id

    client = _admin_client(offered_app)
    html = client.get(f"/aircraft/{aircraft_id}/edit").get_data(as_text=True)

    assert "Angebotene Absprunghöhen" in html
    assert "Keine Auswahl = alle Höhen werden angeboten." in html
    # Absteigende Reihenfolge der Checkboxen (4000 vor 3500 vor 3000 vor 1500).
    assert html.index('id="offered_4000"') < html.index('id="offered_3500"')
    assert html.index('id="offered_3500"') < html.index('id="offered_3000"')
    assert html.index('id="offered_3000"') < html.index('id="offered_1500"')


def _make_aircraft_with_offered(app, registration="D-REG", offered=(3000, 4000)):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.aircraft_offered_height import AircraftOfferedHeight

    with app.app_context():
        aircraft = Aircraft(type="Typ A", registration=registration, seats=4,
                            default_height=3000, max_payload_kg=1000, active=True)
        aircraft.offered_heights = [AircraftOfferedHeight(height_m=h) for h in offered]
        db.session.add(aircraft)
        db.session.commit()
        return aircraft.id


def _edit_data(registration, *, active=True, seats="4", type_="Typ A", height="3000", payload="1000", offered=(3000, 4000)):
    data = {
        "type": type_, "registration": registration, "seats": seats,
        "default_height": height, "max_payload_kg": payload,
        "offered_height": [str(h) for h in offered],
    }
    if active:
        data["active"] = "on"
    return data


def _flashes(client):
    with client.session_transaction() as sess:
        return [m for _, m in sess.get("_flashes", [])]


def test_edit_save_unchanged_succeeds(offered_app):
    from app.models.aircraft import Aircraft

    aircraft_id = _make_aircraft_with_offered(offered_app)
    client = _admin_client(offered_app)
    resp = client.post(f"/aircraft/{aircraft_id}/edit", data=_edit_data("D-REG"))
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert any("gespeichert" in m for m in msgs)
    assert not any("existiert bereits" in m for m in msgs)
    with offered_app.app_context():
        assert Aircraft.query.count() == 1
        assert Aircraft.query.get(aircraft_id).offered_heights_list == [3000, 4000]


def test_edit_save_toggle_active_only(offered_app):
    from app import db
    from app.models.aircraft import Aircraft

    aircraft_id = _make_aircraft_with_offered(offered_app)
    client = _admin_client(offered_app)
    # aktiv -> inaktiv (kein "active"-Feld)
    resp = client.post(f"/aircraft/{aircraft_id}/edit", data=_edit_data("D-REG", active=False))
    assert resp.status_code == 302
    assert not any("existiert bereits" in m for m in _flashes(client))
    with offered_app.app_context():
        assert Aircraft.query.count() == 1
        assert db.session.get(Aircraft, aircraft_id).active is False


def test_edit_save_change_other_field_keeping_registration(offered_app):
    from app import db
    from app.models.aircraft import Aircraft

    aircraft_id = _make_aircraft_with_offered(offered_app)
    client = _admin_client(offered_app)
    resp = client.post(
        f"/aircraft/{aircraft_id}/edit",
        data=_edit_data("D-REG", seats="8", type_="Typ Neu", payload="1500"),
    )
    assert resp.status_code == 302
    assert not any("existiert bereits" in m for m in _flashes(client))
    with offered_app.app_context():
        aircraft = db.session.get(Aircraft, aircraft_id)
        assert aircraft.registration == "D-REG"
        assert aircraft.seats == 8
        assert aircraft.type == "Typ Neu"
        assert aircraft.max_payload_kg == 1500
        assert Aircraft.query.count() == 1


def test_new_aircraft_with_existing_registration_is_rejected(offered_app):
    from app.models.aircraft import Aircraft

    _make_aircraft_with_offered(offered_app, registration="D-DUP")
    client = _admin_client(offered_app)
    resp = client.post("/aircraft/new", data=_edit_data("D-DUP"))
    assert resp.status_code == 200  # Formular wird mit Fehler erneut gerendert
    # Fehlermeldung wird auf der neu gerenderten Seite angezeigt
    assert "existiert bereits" in resp.get_data(as_text=True)
    with offered_app.app_context():
        assert Aircraft.query.filter_by(registration="D-DUP").count() == 1


def test_aircraft_edit_shows_existing_values_in_edit_mode(offered_app):
    """Regression: /aircraft/<id>/edit muss Bearbeiten-Modus + gespeicherte Werte zeigen."""
    from app import db
    from app.models.aircraft import Aircraft

    with offered_app.app_context():
        aircraft = Aircraft(
            type="Cessna 208", registration="D-EDIT", seats=9,
            default_height=4000, max_payload_kg=1200.5, active=True,
        )
        db.session.add(aircraft)
        db.session.commit()
        aircraft_id = aircraft.id

    client = _admin_client(offered_app)
    html = client.get(f"/aircraft/{aircraft_id}/edit").get_data(as_text=True)

    # Bearbeiten-Modus (nicht Neuanlage)
    assert "Flugzeug bearbeiten" in html
    assert "Änderungen speichern" in html
    assert "Neues Flugzeug" not in html
    assert "Flugzeug anlegen" not in html

    # Gespeicherte Werte werden angezeigt
    assert 'value="Cessna 208"' in html
    assert 'value="D-EDIT"' in html
    assert 'value="9"' in html
    assert "1200.5" in html
    assert 'value="4000"' in html  # Standardhöhe als ausgewählte Option



def _make_aircraft_with_load(app, *, offered, load_height, entry_height=None):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.aircraft_offered_height import AircraftOfferedHeight
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    with app.app_context():
        airfield = Flugplatz(name="Testplatz", color="#123456", active=True)
        aircraft = Aircraft(type="Test", registration="D-TEST", seats=4, default_height=4000, active=True)
        db.session.add_all([airfield, aircraft])
        db.session.flush()
        aircraft.offered_heights = [AircraftOfferedHeight(height_m=h) for h in offered]
        person = Person(first_name="Max", last_name="Mustermann", phone="123", weight_kg=80)
        db.session.add(person)
        db.session.flush()
        load = Load(
            load_number=1,
            height_m=load_height,
            status="open",
            actual_time=datetime(2026, 9, 1, 10, 0),
            scheduled_time=datetime(2026, 9, 1, 10, 0),
            airfield_id=airfield.id,
            aircraft_id=aircraft.id,
        )
        db.session.add(load)
        db.session.flush()
        if entry_height is not None:
            db.session.add(
                LoadEntry(
                    load_id=load.id,
                    person_id=person.id,
                    seat=1,
                    height_m=entry_height,
                    status_code="Gast",
                )
            )
        db.session.commit()
        return load.id, person.id


def test_new_load_editor_filters_heights_by_aircraft(offered_app):
    # Aircraft bietet nur 4000 + 3500 an; der Load hat noch keine Einträge.
    load_id, _ = _make_aircraft_with_load(offered_app, offered=[4000, 3500], load_height=4000)

    client = _admin_client(offered_app)
    html = client.get(f"/loads/{load_id}/edit").get_data(as_text=True)

    assert 'value="3500"' in html
    assert 'value="4000"' in html
    assert 'value="1500"' not in html
    assert 'value="3000"' not in html


def test_load_editor_exposes_aircraft_heights_for_reverse_filter(offered_app):
    """Editor muss die reinen Aircraft-Höhen für die Status->Höhen-Filterung bereitstellen."""
    load_id, _ = _make_aircraft_with_load(offered_app, offered=[4000, 3500], load_height=4000)

    client = _admin_client(offered_app)
    html = client.get(f"/loads/{load_id}/edit").get_data(as_text=True)

    # data-aircraft-heights (JS-Schnittmengenbasis) enthält nur die angebotenen Höhen, absteigend.
    assert 'data-aircraft-heights="4000,3500"' in html
    # bestehende Konfigurationsattribute bleiben erhalten
    assert "data-valid-heights=" in html
    assert "data-pricing-model-id=" in html


def test_historical_load_keeps_height_and_stays_editable(offered_app):
    from app.models.load_entry import LoadEntry

    # Aircraft bietet nur 4000 an, der bestehende Load hat aber 3000 m.
    load_id, person_id = _make_aircraft_with_load(
        offered_app, offered=[4000], load_height=3000, entry_height=3000
    )

    client = _admin_client(offered_app)
    html = client.get(f"/loads/{load_id}/edit").get_data(as_text=True)
    # Die historische Höhe 3000 muss weiterhin auswählbar/anzeigbar sein.
    assert 'value="3000"' in html

    response = client.post(
        f"/loads/{load_id}/save",
        data={
            "height_m": "3000",
            "seat_1_person": str(person_id),
            "seat_1_status_code": "Gast",
            "seat_1_height_m": "3000",
        },
    )
    assert response.status_code == 302

    with offered_app.app_context():
        entry = LoadEntry.query.filter_by(load_id=load_id).one()
        assert entry.height_m == 3000


def test_price_lookup_supports_3500(offered_app):
    from app import db
    from app.models.billing_config import BillingPrice, BillingPricePeriod
    from app.services.billing_service import BillingService

    with offered_app.app_context():
        period = BillingPricePeriod(
            name="P3500", valid_from=date(2026, 1, 1), valid_to=None,
        )
        db.session.add(period)
        db.session.flush()
        db.session.add(
            BillingPrice(
                period_id=period.id,
                status_code="Gast",
                height_m=3500,
                price_eur=Decimal("37.00"),
                ku_credit_payout_basis="gross",
            )
        )
        db.session.flush()

        price = BillingService.get_price_for_jump(
            period=period, status_code="Gast", height_m=3500
        )
        assert Decimal(str(price)) == Decimal("37.00")
