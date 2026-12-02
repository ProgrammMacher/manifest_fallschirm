from datetime import date, datetime
from html import unescape
import re
from urllib.parse import parse_qs, urlsplit

import pytest


@pytest.fixture()
def load_app(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime / "manifest_test.db"))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")

    from app import create_app, db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load

    app = create_app()
    app.config["TESTING"] = True
    with app.app_context():
        db.session.remove()
        db.drop_all()
        db.create_all()
        airfield = Flugplatz(name="Testplatz", color="#123456", active=True)
        aircraft = Aircraft(type="Cessna", registration="D-TEST", seats=4, active=True)
        db.session.add_all([airfield, aircraft])
        db.session.flush()
        load = Load(
            load_number=1, status="completed", height_m=3000,
            created_at=datetime(2026, 11, 1, 10),
            airfield_id=airfield.id, aircraft_id=aircraft.id,
        )
        db.session.add(load)
        db.session.commit()
        load_id = load.id
    yield app, load_id
    with app.app_context():
        db.session.remove()


def _editor(html):
    return html.split('<div id="editor-pane">', 1)[1]


def _assert_seat_editor_actions(html):
    toolbar = re.search(r'<div class="d-flex flex-wrap flex-md-nowrap gap-2 mb-2"[^>]*>(.*?)</div>', html, re.DOTALL)
    assert toolbar is not None
    button_ids = ("add_extra_seat", "paste_from_clipboard", "clear_clipboard")
    for button_id in button_ids:
        assert html.count(f'id="{button_id}"') == 1
        assert f'id="{button_id}"' in toolbar.group(1)
    assert [toolbar.group(1).index(f'id="{button_id}"') for button_id in button_ids] == sorted(
        toolbar.group(1).index(f'id="{button_id}"') for button_id in button_ids
    )
    assert html.index("Zeit &amp; Absprunghöhe") < toolbar.start()
    assert html.index('id="load_warnings"') < toolbar.start()
    assert re.match(r'\s*<table\b[^>]*id="load-editor-table"', html[toolbar.end():])


def test_archived_load_is_read_only_for_normal_user(load_app):
    app, load_id = load_app
    response = app.test_client().get(
        f"/loads/split?show=archive&edit={load_id}&period=range&from=2026-11-01&to=2026-11-30"
    )
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    editor = _editor(html)
    assert "Archivierter Load" in editor
    assert "Dieser Load ist archiviert und kann nicht mehr bearbeitet werden." in editor
    assert "Zurück zur Load-Liste" in editor
    back_link = re.search(r'<a href="([^"]+)"[^>]*>\s*Zurück zur Load-Liste\s*</a>', editor)
    assert back_link is not None
    target = urlsplit(unescape(back_link.group(1)))
    assert target.path == "/loads/split"
    assert parse_qs(target.query) == {
        "show": ["archive"], "period": ["range"],
        "from": ["2026-11-01"], "to": ["2026-11-30"],
    }
    assert not re.search(r'<button\b[^>]*>[^<]*(?:<i\b[^>]*></i>)?\s*Speichern', editor)
    assert f'/loads/{load_id}/save' not in editor
    assert 'id="add_extra_seat"' not in editor
    assert 'class="btn btn-sm btn-outline-danger clear-seat"' not in editor
    assert 'id="paste_from_clipboard"' not in editor
    assert 'id="clear_clipboard"' not in editor
    assert re.search(r'<input[^>]*class="form-control person-input"[^>]*disabled', editor, re.DOTALL)
    assert 'title="Im Split-View bearbeiten"' not in html
    assert 'title="Im Split-View anzeigen"' in html


def test_archived_load_remains_editable_for_admin(load_app):
    app, load_id = load_app
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    for url in (f"/loads/split?show=archive&edit={load_id}", f"/loads/{load_id}/edit"):
        response = client.get(url)
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        assert f'/loads/{load_id}/save' in html
        assert '<i class="bi bi-save"></i> Speichern' in html
        assert f'href="/loads/{load_id}/edit"' in html
        assert "Dieser Load ist archiviert und kann nicht mehr bearbeitet werden." not in html
        _assert_seat_editor_actions(html)


def test_active_load_remains_editable(load_app):
    from app import db
    from app.models.load import Load

    app, load_id = load_app
    with app.app_context():
        load = db.session.get(Load, load_id)
        load.status = "open"
        db.session.commit()
    client = app.test_client()
    for url in (f"/loads/split?show=active&edit={load_id}", f"/loads/{load_id}/edit"):
        response = client.get(url)
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        assert f'/loads/{load_id}/save' in html
        assert '<i class="bi bi-save"></i> Speichern' in html
        _assert_seat_editor_actions(html)
        assert "Dieser Load ist archiviert und kann nicht mehr bearbeitet werden." not in html


@pytest.mark.parametrize(
    ("actual_time", "expected_date"),
    [(datetime(2026, 12, 1, 23, 59), "01.12.2026"), (None, "02.12.2026")],
)
def test_active_split_renders_operation_datetime(load_app, monkeypatch, actual_time, expected_date):
    from zoneinfo import ZoneInfo

    import app as app_module
    from app import db
    from app.models.load import Load

    monkeypatch.setattr(app_module, "APP_TIMEZONE", ZoneInfo("Europe/Berlin"))
    app, load_id = load_app
    with app.app_context():
        load = db.session.get(Load, load_id)
        load.status = "open"
        load.actual_time = actual_time
        load.created_at = datetime(2026, 12, 1, 23, 0)
        db.session.commit()

    response = app.test_client().get("/loads/split?show=active")
    assert response.status_code == 200
    assert expected_date in response.get_data(as_text=True)


def test_archive_list_and_active_editor_are_independent_and_save_only_target(load_app):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person
    from app.models.pricing_special_status import PricingSpecialStatus

    app, source_id = load_app
    with app.app_context():
        source = db.session.get(Load, source_id)
        person = Person(first_name="Archiv", last_name="Springer", phone="123", weight_kg=80)
        special_person = Person(first_name="Sonder", last_name="Springer", phone="456", weight_kg=75)
        special = PricingSpecialStatus(name="Testaktion", is_active=True)
        field = Flugplatz(name="Zielplatz", color="#654321", active=True)
        aircraft = Aircraft(type="Ziel", registration="D-ZIEL", seats=5, active=True)
        db.session.add_all([person, special_person, special, field, aircraft])
        db.session.flush()
        source_entry = LoadEntry(
            load_id=source_id, person_id=person.id, seat=1, status_code="Gast",
            height_m=1500, gear_rental=True, billed=True, paid=True,
        )
        source_special = LoadEntry(
            load_id=source_id, person_id=special_person.id, seat=2, status_code=special.name,
            height_m=1500, pricing_special_status=special,
        )
        target = Load(
            load_number=2, status="open", height_m=3000,
            airfield_id=field.id, aircraft_id=aircraft.id,
        )
        db.session.add_all([source_entry, source_special, target])
        db.session.commit()
        target_id, person_id, special_id = target.id, person.id, special.id
        field_id, aircraft_id = field.id, aircraft.id
        source_snapshot = (source.status, source_entry.id, source_entry.height_m,
                           source_entry.gear_rental, source_entry.billed, source_entry.paid)

    client = app.test_client()
    url = f"/loads/split?show=archive&edit={target_id}&period=range&from=2026-11-01&to=2026-11-30"
    response = client.get(url)
    html = response.get_data(as_text=True)
    assert response.status_code == 200
    assert f'data-load-id="{source_id}"' in html.split('<div id="editor-pane">', 1)[0]
    assert f'data-pricing-special-status-id="{special_id}"' in html
    assert f'/loads/{target_id}/save' in _editor(html)
    assert 'id="paste_from_clipboard"' in _editor(html)

    response = client.post(f"/loads/{target_id}/save", data={
        "return_to": "split", "show": "archive", "period": "range",
        "from": "2026-11-01", "to": "2026-11-30", "height_m": "3000",
        "seat_1_person": str(person_id), "seat_1_status_code": "Gast",
        "seat_1_height_m": "3000",
    })
    assert response.status_code == 302
    assert parse_qs(urlsplit(response.location).query)["show"] == ["archive"]
    with app.app_context():
        source = db.session.get(Load, source_id)
        entry = next(e for e in source.entries if e.person_id == person_id)
        assert (source.status, entry.id, entry.height_m, entry.gear_rental, entry.billed, entry.paid) == source_snapshot
        target = db.session.get(Load, target_id)
        assert (target.airfield_id, target.aircraft_id, target.height_m) == (field_id, aircraft_id, 3000)
        assert [(e.person_id, e.status_code, e.height_m, e.gear_rental, e.paid, e.billed)
                for e in target.entries] == [(person_id, "Gast", 3000, False, False, False)]


@pytest.mark.parametrize("method", ["GET", "POST"])
def test_create_from_archive_keeps_archive_filter_and_opens_target(load_app, method):
    from app import db
    from app.models.billing_config import BillingPrice, BillingPricePeriod
    from app.models.load import Load

    app, source_id = load_app
    with app.app_context():
        source = db.session.get(Load, source_id)
        field_id, aircraft_id = source.airfield_id, source.aircraft_id
        period = BillingPricePeriod(name="Testpreise", valid_from=date(2000, 1, 1))
        db.session.add(BillingPrice(period=period, status_code="Gast", height_m=3000, price_eur=20))
        db.session.commit()

    client = app.test_client()
    params = {
        "return_to": "split", "show": "archive", "period": "range",
        "from": "2026-11-01", "to": "2026-11-30",
    }
    if method == "POST":
        response = client.post("/loads/new", data={
            **params, "airfield_id": field_id, "aircraft_id": aircraft_id,
            "planned_date": "2026-11-15", "planned_start_time": "12:00",
        })
    else:
        response = client.get("/loads/new", query_string=params)
    assert response.status_code == 302
    query = parse_qs(urlsplit(response.location).query)
    assert query["show"] == ["archive"]
    assert query["period"] == ["range"]
    assert query["from"] == ["2026-11-01"]
    assert query["to"] == ["2026-11-30"]
    target_id = int(query["edit"][0])
    assert target_id != source_id
    html = client.get(response.location).get_data(as_text=True)
    assert f'data-load-id="{source_id}"' in html.split('<div id="editor-pane">', 1)[0]
    assert f'/loads/{target_id}/save' in _editor(html)
