import importlib.util
from pathlib import Path
import re

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from sqlalchemy import create_engine, inspect


@pytest.fixture()
def aircraft_app(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime / "test.db"))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")
    from app import create_app, db

    app = create_app()
    app.config["TESTING"] = True
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def test_aircraft_payload_migration_preserves_existing_aircraft():
    migration_path = Path(__file__).resolve().parents[1] / "migrations" / "versions" / "20261204_add_aircraft_payload.py"
    spec = importlib.util.spec_from_file_location("aircraft_payload_migration", migration_path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE aircraft (id INTEGER PRIMARY KEY, registration TEXT NOT NULL)")
        connection.exec_driver_sql("INSERT INTO aircraft (id, registration) VALUES (1, 'D-TEST')")
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
            migration.upgrade()
        assert "max_payload_kg" in {column["name"] for column in inspect(connection).get_columns("aircraft")}
        assert connection.exec_driver_sql("SELECT registration, max_payload_kg FROM aircraft").one() == ("D-TEST", None)


def test_aircraft_payload_can_be_set_changed_and_cleared(aircraft_app):
    from app import db
    from app.models.aircraft import Aircraft

    client = aircraft_app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    form = {"type": "Test", "registration": "D-PAY", "seats": "4", "default_height": "3000", "active": "on"}
    assert client.post("/aircraft/new", data={**form, "max_payload_kg": "1200"}).status_code == 302
    with aircraft_app.app_context():
        aircraft = Aircraft.query.filter_by(registration="D-PAY").one()
        aircraft_id = aircraft.id
        assert aircraft.max_payload_kg == 1200
    assert client.post(f"/aircraft/{aircraft_id}/edit", data={**form, "max_payload_kg": "1250.5"}).status_code == 302
    with aircraft_app.app_context():
        assert db.session.get(Aircraft, aircraft_id).max_payload_kg == 1250.5
    assert client.post(f"/aircraft/{aircraft_id}/edit", data={**form, "max_payload_kg": ""}).status_code == 302
    with aircraft_app.app_context():
        assert db.session.get(Aircraft, aircraft_id).max_payload_kg is None


@pytest.mark.parametrize("value", ["0", "-1", "nan", "inf", "abc"])
def test_invalid_aircraft_payload_is_not_saved(aircraft_app, value):
    from app.models.aircraft import Aircraft

    client = aircraft_app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    response = client.post("/aircraft/new", data={
        "type": "Test", "registration": "D-INVALID", "seats": "4",
        "default_height": "3000", "max_payload_kg": value,
    })
    assert "zulässige Nutzlast muss eine positive Zahl sein" in response.get_data(as_text=True)
    with aircraft_app.app_context():
        assert Aircraft.query.filter_by(registration="D-INVALID").count() == 0


def test_weight_api_returns_fresh_weights_and_rejects_bad_ids(aircraft_app):
    from app import db
    from app.models.person import Person

    client = aircraft_app.test_client()
    with aircraft_app.app_context():
        person = Person(first_name="Test", last_name="Person", phone="123", weight_kg=80)
        db.session.add(person)
        db.session.commit()
        person_id = person.id
        response = client.get("/loads/api/person/weights", query_string={"id": person_id})
        assert response.json == [{"id": person_id, "weight_kg": 80}]
        assert response.headers["Cache-Control"] == "no-store"
        person.weight_kg = 95
        db.session.commit()
        assert client.get("/loads/api/person/weights", query_string={"id": person_id}).json[0]["weight_kg"] == 95
        person.archive()
        db.session.commit()
        assert client.get("/loads/api/person/weights", query_string={"id": person_id}).json == []
    assert client.get("/loads/api/person/weights?id=bad").status_code == 400
    assert client.get("/loads/api/person/weights?id=99999999999999999999").status_code == 400


@pytest.mark.parametrize(
    ("weight", "state"),
    [(80, "green"), (93, "yellow"), (105, "yellow"), (106, "red")],
)
def test_active_payload_uses_current_weight_and_aircraft_limit(aircraft_app, weight, state):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    with aircraft_app.app_context():
        field = Flugplatz(name="Nutzlastplatz", color="#123456", active=True)
        aircraft = Aircraft(type="Test", registration="D-CALC", seats=4, max_payload_kg=120)
        person = Person(first_name="Test", last_name="Person", phone="123", weight_kg=weight)
        load = Load(load_number=1, status="open", height_m=3000,
                    airfield=field, aircraft=aircraft, max_payload_kg=999)
        db.session.add_all([field, aircraft, person, load])
        db.session.flush()
        db.session.add(LoadEntry(load=load, person=person, seat=1, status_code="Gast",
                                 height_m=3000, payload_kg=999))
        db.session.commit()
        assert load.effective_payload_limit_kg == 120
        assert load.payload_display_kg == weight + 15
        assert load.payload_state == state


def test_completion_snapshots_aircraft_limit_without_blocking_overload(aircraft_app):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    client = aircraft_app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    with aircraft_app.app_context():
        field = Flugplatz(name="Nutzlastplatz", color="#123456", active=True)
        original = Aircraft(type="Test", registration="D-SNAP", seats=4, max_payload_kg=120)
        aircraft = Aircraft(type="Test", registration="D-LOW", seats=4, max_payload_kg=50)
        person = Person(first_name="Test", last_name="Person", phone="123", weight_kg=80)
        load = Load(load_number=1, status="open", height_m=3000,
                    airfield=field, aircraft=original, max_payload_kg=999)
        db.session.add_all([field, original, aircraft, person, load])
        db.session.commit()
        load_id, person_id = load.id, person.id
        client.post(f"/loads/{load_id}/save", data={
            "aircraft_id": str(aircraft.id), "height_m": "3000",
            "seat_1_person": str(person_id), "seat_1_status_code": "Gast", "seat_1_height_m": "3000",
        })
        db.session.expire_all()
        load = db.session.get(Load, load_id)
        assert load.aircraft_id == aircraft.id
        assert load.payload_state == "red"
        assert len(load.entries) == 1
        client.post(f"/loads/{load_id}/complete")
        db.session.expire_all()
        load = db.session.get(Load, load_id)
        assert load.status == "completed"
        assert load.max_payload_kg == 50
        aircraft.max_payload_kg = 200
        db.session.commit()
        client.post(f"/loads/{load_id}/complete")
        db.session.expire_all()
        load = db.session.get(Load, load_id)
        assert load.effective_payload_limit_kg == 50
        assert load.max_payload_kg == 50
        assert load.payload_state == "red"
        html = client.get(f"/loads/{load_id}/edit").get_data(as_text=True)
        assert "Nutzlast: 95 kg / 50 kg" in html
        assert 'data-payload-static="1"' in html


def test_detail_and_debug_use_active_aircraft_and_current_weight(aircraft_app):
    from flask import render_template
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    client = aircraft_app.test_client()
    with aircraft_app.app_context():
        field = Flugplatz(name="Nutzlastplatz", color="#123456", active=True)
        aircraft = Aircraft(type="Test", registration="D-VIEW", seats=4, max_payload_kg=120)
        person = Person(first_name="Test", last_name="Person", phone="123", weight_kg=93)
        load = Load(load_number=1, status="open", height_m=3000,
                    airfield=field, aircraft=aircraft, max_payload_kg=999)
        db.session.add_all([field, aircraft, person, load])
        db.session.flush()
        db.session.add(LoadEntry(load=load, person=person, seat=1, status_code="Gast",
                                 height_m=3000, payload_kg=999))
        db.session.commit()
        with aircraft_app.test_request_context():
            detail = render_template("load/detail.html", load=load, url_for=lambda *args, **kwargs: "/")
        assert re.search(r"<strong>Max\. Gewicht</strong>\s*<div>\s*120 kg", detail)
        assert 'bg-warning text-dark">108 kg' in detail
        debug = re.sub(r"\s+", " ", client.get("/loads/debug").get_data(as_text=True))
        assert "Nutzlast: 108 kg / 120 kg" in debug
        assert "Nutzlast nahe am Limit (ab 90%)." in debug


def test_completion_with_no_aircraft_limit_preserves_unknown_snapshot(aircraft_app):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load

    client = aircraft_app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    with aircraft_app.app_context():
        field = Flugplatz(name="Nutzlastplatz", color="#123456", active=True)
        aircraft = Aircraft(type="Test", registration="D-UNKNOWN", seats=4, max_payload_kg=None)
        load = Load(load_number=1, status="open", height_m=3000,
                    airfield=field, aircraft=aircraft, max_payload_kg=999)
        db.session.add_all([field, aircraft, load])
        db.session.commit()
        load_id = load.id
        client.post(f"/loads/{load_id}/complete")
        db.session.expire_all()
        load = db.session.get(Load, load_id)
        assert load.status == "completed"
        assert load.max_payload_kg is None
        aircraft.max_payload_kg = 120
        db.session.commit()
        assert load.effective_payload_limit_kg is None
        html = client.get(f"/loads/{load_id}/edit").get_data(as_text=True)
        assert "Grenze nicht hinterlegt" in html
        assert "payload-neutral" in html


def test_archived_payload_preserves_existing_entry_payload(aircraft_app):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    client = aircraft_app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    with aircraft_app.app_context():
        field = Flugplatz(name="Nutzlastplatz", color="#123456", active=True)
        aircraft = Aircraft(type="Test", registration="D-OLD", seats=4, max_payload_kg=200)
        person = Person(first_name="Test", last_name="Person", phone="123", weight_kg=100)
        load = Load(load_number=1, status="completed", height_m=3000,
                    airfield=field, aircraft=aircraft, max_payload_kg=120)
        db.session.add_all([field, aircraft, person, load])
        db.session.flush()
        db.session.add(LoadEntry(load=load, person=person, seat=1, status_code="Gast",
                                 height_m=3000, payload_kg=108))
        db.session.commit()
        assert load.payload_display_kg == 108
        assert load.payload_state == "yellow"
        html = client.get(f"/loads/{load.id}/edit").get_data(as_text=True)
        assert "Nutzlast: 108 kg / 120 kg" in html
        assert "payload-yellow" in html


def test_missing_snapshot_and_weight_are_not_reported_as_safe(aircraft_app):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    with aircraft_app.app_context():
        field = Flugplatz(name="Nutzlastplatz", color="#123456", active=True)
        aircraft = Aircraft(type="Test", registration="D-NONE", seats=4, max_payload_kg=120)
        person = Person(first_name="Test", last_name="Person", phone="123", weight_kg=0)
        load = Load(load_number=1, status="open", height_m=3000, airfield=field, aircraft=aircraft)
        db.session.add_all([field, aircraft, person, load])
        db.session.flush()
        db.session.add(LoadEntry(load=load, person=person, seat=1, status_code="Gast", height_m=3000))
        db.session.commit()
        assert load.payload_display_kg is None
        assert load.payload_state == "neutral"
        load.status = "completed"
        assert load.effective_payload_limit_kg is None
        assert load.payload_state == "neutral"


def test_aircraft_change_persists_without_discarding_occupied_seats(aircraft_app):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    client = aircraft_app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    with aircraft_app.app_context():
        field = Flugplatz(name="Nutzlastplatz", color="#123456", active=True)
        old = Aircraft(type="Alt", registration="D-OLD", seats=6, active=True, max_payload_kg=1200)
        new = Aircraft(type="Neu", registration="D-NEW", seats=1, active=True, max_payload_kg=800)
        person = Person(first_name="Test", last_name="Person", phone="123", weight_kg=80)
        db.session.add_all([field, old, new, person])
        db.session.flush()
        load = Load(load_number=1, status="open", height_m=3000,
                    airfield_id=field.id, aircraft_id=old.id)
        db.session.add(load)
        db.session.flush()
        db.session.add(LoadEntry(load_id=load.id, person_id=person.id, seat=6,
                                 status_code="Gast", height_m=3000))
        db.session.commit()
        load_id, person_id, old_id, new_id = load.id, person.id, old.id, new.id

        html = client.get(f"/loads/{load_id}/edit").get_data(as_text=True)
        assert 'id="payload_sum_display"' in html
        assert 'data-max-payload="1200.0"' in html
        assert 'data-max-payload="800.0"' in html

        response = client.post(f"/loads/{load_id}/save", data={
            "aircraft_id": str(new_id), "height_m": "3000",
            "seat_6_person": str(person_id), "seat_6_status_code": "Gast", "seat_6_height_m": "3000",
        })
        assert response.status_code == 302
        db.session.expire_all()
        assert db.session.get(Load, load_id).aircraft_id == old_id
        assert LoadEntry.query.filter_by(load_id=load_id, seat=6, person_id=person_id).count() == 1
        with client.session_transaction() as session:
            assert any("Sitz 6 passt nicht" in message for _, message in session.pop("_flashes", []))

        client.post(f"/loads/{load_id}/save", data={"aircraft_id": str(new_id), "height_m": "3000"})
        db.session.expire_all()
        assert db.session.get(Load, load_id).aircraft_id == old_id
        assert LoadEntry.query.filter_by(load_id=load_id, seat=6, person_id=person_id).count() == 1

        response = client.post(f"/loads/{load_id}/save", data={
            "aircraft_id": str(new_id), "height_m": "3000",
            "seat_1_person": str(person_id), "seat_1_status_code": "Gast", "seat_1_height_m": "3000",
            "seat_6_person": "",
        })
        assert response.status_code == 302
        db.session.expire_all()
        saved = db.session.get(Load, load_id)
        assert saved.aircraft_id == new_id
        assert [(entry.seat, entry.person_id) for entry in saved.entries] == [(1, person_id)]
        assert 'data-max-payload="800.0"' in client.get(f"/loads/{load_id}/edit").get_data(as_text=True)

        legacy_load = Load(load_number=2, status="open", height_m=3000,
                           airfield_id=field.id, aircraft_id=old_id)
        db.session.add(legacy_load)
        db.session.flush()
        db.session.add(LoadEntry(load_id=legacy_load.id, person_id=person_id, seat=11,
                                 status_code="Gast", height_m=3000))
        db.session.commit()
        legacy_id = legacy_load.id
        client.post(f"/loads/{legacy_id}/save", data={
            "aircraft_id": str(new_id), "height_m": "3000", "seat_11_person": "",
            "seat_1_person": str(person_id), "seat_1_status_code": "Gast", "seat_1_height_m": "3000",
        })
        db.session.expire_all()
        legacy_saved = db.session.get(Load, legacy_id)
        assert legacy_saved.aircraft_id == new_id
        assert [(entry.seat, entry.person_id) for entry in legacy_saved.entries] == [(1, person_id)]

        saved.entries[0].paid = True
        db.session.commit()
        client.post(f"/loads/{load_id}/save", data={"aircraft_id": str(old_id), "height_m": "3000"})
        db.session.expire_all()
        assert db.session.get(Load, load_id).aircraft_id == new_id
        assert LoadEntry.query.filter_by(load_id=load_id, seat=1, person_id=person_id, paid=True).count() == 1
