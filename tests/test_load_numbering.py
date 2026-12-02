from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest


@pytest.fixture()
def numbering_app(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime / "manifest_test.db"))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")

    import app as app_module
    from app import create_app, db
    from app.models.aircraft import Aircraft
    from app.models.billing_config import BillingPrice, BillingPricePeriod
    from app.models.flugplatz import Flugplatz

    timezone = ZoneInfo("Europe/Berlin")
    monkeypatch.setattr(app_module, "APP_TIMEZONE", timezone)
    app = create_app()
    app.config["TESTING"] = True
    with app.app_context():
        db.create_all()
        fields = [
            Flugplatz(name="Platz A", color="#123456", active=True),
            Flugplatz(name="Platz B", color="#654321", active=True),
        ]
        aircraft = Aircraft(type="Test", registration="D-TEST", seats=4, active=True)
        period = BillingPricePeriod(name="Test", valid_from=date(2000, 1, 1))
        db.session.add_all(fields + [
            aircraft, BillingPrice(period=period, status_code="Gast", height_m=3000, price_eur=20)
        ])
        db.session.commit()
        ids = ([field.id for field in fields], aircraft.id)
    yield app, *ids
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def add_load(field_id, aircraft_id, number, actual_time, *, created_at=None, status="open"):
    from app import db
    from app.models.load import Load

    load = Load(
        load_number=number, status=status, height_m=3000,
        airfield_id=field_id, aircraft_id=aircraft_id, actual_time=actual_time,
    )
    if created_at is not None:
        load.created_at = created_at
    db.session.add(load)
    db.session.commit()
    return load.id


def test_delete_persists_renumbering_and_keeps_days_and_airfields_separate(numbering_app):
    from app import db
    from app.models.load import Load
    from app.services.load_service import next_load_number_for_day

    app, (field_a, field_b), aircraft = numbering_app
    with app.app_context():
        ids = [
            add_load(field_a, aircraft, number, datetime(2026, 12, 2, 0, number))
            for number in (1, 2, 3)
        ]
        yesterday = add_load(field_a, aircraft, 3, datetime(2026, 12, 1, 23, 59))
        other_field = add_load(field_b, aircraft, 7, datetime(2026, 12, 2, 0, 2))
    client = app.test_client()
    assert client.post(f"/loads/{ids[0]}/delete").status_code == 302
    assert client.post(f"/loads/{ids[1]}/delete").status_code == 302
    with app.app_context():
        assert db.session.get(Load, ids[2]).load_number == 1
        assert db.session.get(Load, yesterday).load_number == 3
        assert db.session.get(Load, other_field).load_number == 7
        assert next_load_number_for_day(field_a, date(2026, 12, 2)) == 2


def test_delete_and_renumber_rollback_together(numbering_app, monkeypatch):
    from app import db
    from app.models.load import Load
    import app.routes.load as load_route

    app, (field_a, _), aircraft = numbering_app
    with app.app_context():
        first = add_load(field_a, aircraft, 1, datetime(2026, 12, 2, 0, 0))
        second = add_load(field_a, aircraft, 2, datetime(2026, 12, 2, 0, 1))

    def fail_resequence(airfield_id, op_date):
        load_route.loads_query_for_operation_day(airfield_id, op_date).first().load_number = 99
        db.session.flush()
        raise ValueError("Testfehler bei Neunummerierung")

    monkeypatch.setattr(load_route, "resequence_load_numbers_for_day", fail_resequence)
    response = app.test_client().post(f"/loads/{first}/delete", follow_redirects=True)
    assert "Testfehler bei Neunummerierung" in response.get_data(as_text=True)
    with app.app_context():
        assert db.session.get(Load, first).load_number == 1
        assert db.session.get(Load, second).load_number == 2


def test_creation_uses_local_operation_day_and_airfield(numbering_app):
    from app.models.load import Load

    app, (field_a, field_b), aircraft = numbering_app
    client = app.test_client()
    for field, day, time in [
        (field_a, "2026-12-01", "23:57"),
        (field_a, "2026-12-01", "23:58"),
        (field_a, "2026-12-01", "23:59"),
        (field_a, "2026-12-02", "00:00"),
        (field_a, "2026-12-02", "00:01"),
        (field_b, "2026-12-02", "00:00"),
    ]:
        response = client.post("/loads/new", data={
            "airfield_id": field, "aircraft_id": aircraft,
            "planned_date": day, "planned_start_time": time,
        })
        assert response.status_code == 302
    with app.app_context():
        loads = Load.query.order_by(Load.id).all()
        assert [(load.airfield_id, load.actual_time, load.load_number) for load in loads] == [
            (field_a, datetime(2026, 12, 1, 23, 57), 1),
            (field_a, datetime(2026, 12, 1, 23, 58), 2),
            (field_a, datetime(2026, 12, 1, 23, 59), 3),
            (field_a, datetime(2026, 12, 2, 0, 0), 1),
            (field_a, datetime(2026, 12, 2, 0, 1), 2),
            (field_b, datetime(2026, 12, 2, 0, 0), 1),
        ]
        assert len(loads) == 6


@pytest.mark.parametrize("created_utc, local_day", [
    (datetime(2026, 12, 1, 22, 59), date(2026, 12, 1)),
    (datetime(2026, 12, 1, 23, 0), date(2026, 12, 2)),
    (datetime(2026, 12, 1, 23, 1), date(2026, 12, 2)),
    (datetime(2026, 6, 1, 21, 59), date(2026, 6, 1)),
    (datetime(2026, 6, 1, 22, 0), date(2026, 6, 2)),
])
def test_utc_created_at_fallback_uses_local_day(numbering_app, created_utc, local_day):
    from app import db
    from app.models.load import Load
    from app.routes.load import loads_query_for_operation_day
    from app.services.load_service import next_load_number_for_day, operation_date_from_times

    app, (field_a, _), aircraft = numbering_app
    with app.app_context():
        load_id = add_load(field_a, aircraft, 1, None, created_at=created_utc)
        load = db.session.get(Load, load_id)
        assert operation_date_from_times(None, None, created_utc) == local_day
        assert load.operation_date == local_day
        assert next_load_number_for_day(field_a, local_day) == 2
        assert [row.id for row in loads_query_for_operation_day(field_a, local_day).all()] == [load_id]


def test_actual_time_is_local_and_takes_precedence_over_created_at(numbering_app):
    from app.services.load_service import next_load_number_for_day, operation_date_from_times

    app, (field_a, _), aircraft = numbering_app
    with app.app_context():
        actual = datetime(2026, 12, 1, 23, 59)
        created = datetime(2026, 12, 1, 23, 0)
        add_load(field_a, aircraft, 1, actual, created_at=created)
        assert operation_date_from_times(actual, None, created) == date(2026, 12, 1)
        assert next_load_number_for_day(field_a, date(2026, 12, 1)) == 2
        assert next_load_number_for_day(field_a, date(2026, 12, 2)) == 1


@pytest.mark.parametrize("day, first_utc, last_utc, next_utc", [
    (date(2026, 3, 29), datetime(2026, 3, 28, 23), datetime(2026, 3, 29, 21, 59), datetime(2026, 3, 29, 22)),
    (date(2026, 10, 25), datetime(2026, 10, 24, 22), datetime(2026, 10, 25, 22, 59), datetime(2026, 10, 25, 23)),
])
def test_fallback_query_respects_dst_day_boundaries(numbering_app, day, first_utc, last_utc, next_utc):
    from app.routes.load import loads_query_for_operation_day
    from app.services.load_service import next_load_number_for_day

    app, (field_a, _), aircraft = numbering_app
    with app.app_context():
        first = add_load(field_a, aircraft, 1, None, created_at=first_utc)
        last = add_load(field_a, aircraft, 2, None, created_at=last_utc)
        add_load(field_a, aircraft, 9, None, created_at=next_utc)
        assert {load.id for load in loads_query_for_operation_day(field_a, day)} == {first, last}
        assert next_load_number_for_day(field_a, day) == 3


def test_delete_preserves_completed_and_financially_protected_load_numbers(numbering_app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person
    from app.services.load_service import next_load_number_for_day

    app, (field_a, _), aircraft = numbering_app
    with app.app_context():
        first = add_load(field_a, aircraft, 1, datetime(2026, 12, 2, 0, 1))
        completed = add_load(field_a, aircraft, 2, datetime(2026, 12, 2, 0, 2), status="completed")
        active = add_load(field_a, aircraft, 3, datetime(2026, 12, 2, 0, 3))
        billed = add_load(field_a, aircraft, 4, datetime(2026, 12, 2, 0, 4))
        paid = add_load(field_a, aircraft, 5, datetime(2026, 12, 2, 0, 5))
        invoiced = add_load(field_a, aircraft, 6, datetime(2026, 12, 2, 0, 6))
        person = Person(first_name="Test", last_name="Person", phone="123", weight_kg=80)
        billed_entry = LoadEntry(load_id=billed, person=person, seat=1, status_code="Gast", height_m=3000, billed=True)
        paid_entry = LoadEntry(load_id=paid, person=person, seat=1, status_code="Gast", height_m=3000, paid=True)
        invoiced_entry = LoadEntry(load_id=invoiced, person=person, seat=1, status_code="Gast", height_m=3000)
        invoice = Invoice(person=person, stage="draft")
        db.session.add_all([billed_entry, paid_entry, InvoiceItem(invoice=invoice, load_entry=invoiced_entry)])
        db.session.commit()
    assert app.test_client().post(f"/loads/{first}/delete").status_code == 302
    with app.app_context():
        assert db.session.get(Load, active).load_number == 1
        assert db.session.get(Load, completed).load_number == 2
        assert db.session.get(Load, billed).load_number == 4
        assert db.session.get(Load, paid).load_number == 5
        assert db.session.get(Load, invoiced).load_number == 6
        assert next_load_number_for_day(field_a, date(2026, 12, 2)) == 7


@pytest.mark.parametrize("hour, minute, expected", [
    (23, 59, date(2026, 12, 1)),
    (0, 0, date(2026, 12, 2)),
    (0, 1, date(2026, 12, 2)),
])
def test_time_now_uses_local_clock(numbering_app, monkeypatch, hour, minute, expected):
    from app import db
    from app.models.load import Load
    import app.routes.load as load_route

    app, (field_a, _), aircraft = numbering_app
    with app.app_context():
        load_id = add_load(field_a, aircraft, 1, datetime(2026, 12, 1, 23, 0))
    local_now = datetime.combine(expected, datetime.min.time()).replace(
        hour=hour, minute=minute, tzinfo=ZoneInfo("Europe/Berlin")
    )
    monkeypatch.setattr(load_route, "now_local", lambda: local_now)
    assert app.test_client().post(f"/loads/{load_id}/time_now").status_code == 302
    with app.app_context():
        load = db.session.get(Load, load_id)
        assert load.actual_time == local_now.replace(tzinfo=None)
        assert load.operation_date == expected
        assert load.load_number == 1


def test_delete_fallback_resequences_local_day(numbering_app):
    from app import db
    from app.models.load import Load

    app, (field_a, _), aircraft = numbering_app
    with app.app_context():
        first = add_load(field_a, aircraft, 1, None, created_at=datetime(2026, 12, 1, 23, 0))
        second = add_load(field_a, aircraft, 2, datetime(2026, 12, 2, 0, 1))
        previous_day = add_load(field_a, aircraft, 8, datetime(2026, 12, 1, 23, 59))
    assert app.test_client().post(f"/loads/{first}/delete").status_code == 302
    with app.app_context():
        assert db.session.get(Load, second).load_number == 1
        assert db.session.get(Load, previous_day).load_number == 8


def test_save_time_only_uses_local_fallback_date(numbering_app):
    from app import db
    from app.models.load import Load

    app, (field_a, _), aircraft = numbering_app
    with app.app_context():
        load_id = add_load(field_a, aircraft, 1, None, created_at=datetime(2026, 12, 1, 23, 0))
    response = app.test_client().post(f"/loads/{load_id}/save", data={"actual_time_hm": "00:01"})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(Load, load_id).actual_time == datetime(2026, 12, 2, 0, 1)


def test_save_day_change_resequences_local_old_and_new_days(numbering_app):
    from app import db
    from app.models.load import Load

    app, (field_a, _), aircraft = numbering_app
    with app.app_context():
        moved = add_load(field_a, aircraft, 1, None, created_at=datetime(2026, 12, 1, 23, 0))
        remaining = add_load(field_a, aircraft, 2, datetime(2026, 12, 2, 0, 1))
        target = add_load(field_a, aircraft, 1, datetime(2026, 12, 3, 0, 1))
        previous = add_load(field_a, aircraft, 8, datetime(2026, 12, 1, 23, 59))
    response = app.test_client().post(f"/loads/{moved}/save", data={"actual_date": "2026-12-03"})
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(Load, moved).actual_time == datetime(2026, 12, 3, 0, 0)
        assert db.session.get(Load, moved).load_number == 1
        assert db.session.get(Load, target).load_number == 2
        assert db.session.get(Load, remaining).load_number == 1
        assert db.session.get(Load, previous).load_number == 8


def test_time_now_does_not_change_day_for_utc_fallback(numbering_app, monkeypatch):
    from app import db
    from app.models.load import Load
    import app.routes.load as load_route

    app, (field_a, _), aircraft = numbering_app
    with app.app_context():
        fallback_load = add_load(field_a, aircraft, 2, None, created_at=datetime(2026, 12, 1, 23, 0))
        other = add_load(field_a, aircraft, 1, datetime(2026, 12, 2, 0, 1))
    monkeypatch.setattr(
        load_route, "now_local",
        lambda: datetime(2026, 12, 2, 0, 0, tzinfo=ZoneInfo("Europe/Berlin")),
    )
    assert app.test_client().post(f"/loads/{fallback_load}/time_now").status_code == 302
    with app.app_context():
        assert db.session.get(Load, fallback_load).load_number == 2
        assert db.session.get(Load, other).load_number == 1


def test_archive_filter_and_list_show_local_fallback_day(numbering_app):
    app, (field_a, _), aircraft = numbering_app
    with app.app_context():
        load_id = add_load(
            field_a, aircraft, 1, None, created_at=datetime(2026, 12, 1, 23, 0),
            status="completed",
        )
    client = app.test_client()
    response = client.get("/loads/split?show=archive&period=range&from=2026-12-02&to=2026-12-02")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert f'data-load-id="{load_id}"' in html
    assert "02.12.2026" in html
    response = client.get("/loads/split?show=archive&period=range&from=2026-12-01&to=2026-12-01")
    assert f'data-load-id="{load_id}"' not in response.get_data(as_text=True)


def test_invoice_snapshot_uses_local_fallback_day(numbering_app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load_entry import LoadEntry
    from app.models.person import Person
    from app.routes.billing import _invoice_load_snapshot

    app, (field_a, _), aircraft = numbering_app
    with app.app_context():
        load_id = add_load(
            field_a, aircraft, 1, None, created_at=datetime(2026, 12, 1, 23, 0),
            status="completed",
        )
        person = Person(first_name="Test", last_name="Person", phone="123", weight_kg=80)
        entry = LoadEntry(load_id=load_id, person=person, seat=1, status_code="Gast", height_m=3000)
        invoice = Invoice(person=person, stage="draft")
        db.session.add(InvoiceItem(invoice=invoice, load_entry=entry))
        db.session.commit()
        assert _invoice_load_snapshot(invoice) == (
            date(2026, 12, 2), date(2026, 12, 2), "02.12.2026"
        )
