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


def _link_target(html, text):
    for attrs, body in re.findall(r"<a\b([^>]*)>(.*?)</a>", html, re.DOTALL):
        label = re.sub(r"<[^>]+>", "", body)
        if text in unescape(label):
            match = re.search(r'href="([^"]+)"', attrs)
            if match:
                return unescape(match.group(1))
    raise AssertionError(f"Link mit Text {text!r} nicht gefunden")


def _activate_pricing(app):
    from app import db
    from app.models.billing_config import BillingPrice, BillingPricePeriod
    from app.services.pricing_service import activate_work_period

    with app.app_context():
        period = BillingPricePeriod(name="Testpreise", valid_from=date(2000, 1, 1))
        db.session.add(period)
        db.session.flush()
        period_id = period.id
        db.session.add(BillingPrice(
            period=period, status_code="Gast", height_m=3000, price_eur=20,
        ))
        db.session.commit()
        activate_work_period(period_id, user="pytest")
        return period_id


def _load_numbers(app):
    from app import db
    from app.models.load import Load

    with app.app_context():
        db.session.expire_all()
        return {load.id: load.load_number for load in Load.query.all()}


def _direct_new_load_form(html):
    match = re.search(
        r'(<form\b[^>]*id="direct-new-load-form"[^>]*>.*?</form>)',
        html,
        re.DOTALL,
    )
    assert match is not None
    form = match.group(1)
    data = {
        name: unescape(value)
        for name, value in re.findall(
            r'<input type="hidden" name="([^"]+)" value="([^"]*)"', form
        )
    }
    return form, data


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
    assert 'title="Load im Vollbild öffnen"' in html


def test_direct_new_load_creates_once_and_opens_full_split_editor(load_app, monkeypatch):
    from app import db
    import app.routes.load as load_route
    from app.models.load import Load

    app, source_id = load_app
    period_id = _activate_pricing(app)
    monkeypatch.setattr(
        load_route, "now_local", lambda: datetime(2026, 12, 2, 10, 0)
    )
    client = app.test_client()
    with app.app_context():
        source = db.session.get(Load, source_id)
        airfield_id = source.airfield_id
        aircraft_id = source.aircraft_id
        default_height = source.aircraft.default_height
        seat_count = source.aircraft.seats
        before = Load.query.count()

    response = client.get(
        "/loads/split?show=active&period=range"
        "&from=2026-12-01&to=2026-12-31"
    )
    assert response.status_code == 200
    form, data = _direct_new_load_form(response.get_data(as_text=True))
    assert 'method="POST"' in form
    assert 'action="/loads/new"' in form
    assert "button.disabled = true" in form
    assert data["return_to"] == "split"
    assert data["show"] == "active"
    assert data["period"] == "range"
    assert data["from"] == "2026-12-01"
    assert data["to"] == "2026-12-31"
    assert data["airfield_id"] == str(airfield_id)
    assert data["aircraft_id"] == str(aircraft_id)
    assert data["height_m"] == str(default_height)

    response = client.post("/loads/new", data=data)
    assert response.status_code == 302
    query = parse_qs(urlsplit(response.location).query)
    new_id = int(query["edit"][0])
    assert new_id != source_id
    assert query["show"] == ["active"]
    assert query["period"] == ["range"]
    assert query["from"] == ["2026-12-01"]
    assert query["to"] == ["2026-12-31"]

    with app.app_context():
        assert Load.query.count() == before + 1
        created = db.session.get(Load, new_id)
        assert created.airfield_id == airfield_id
        assert created.aircraft_id == aircraft_id
        assert created.height_m == default_height
        assert created.actual_time == datetime(2026, 12, 2, 10, 20)
        assert created.pricing_model_id == period_id
        assert created.status == "open"

    # Der Redirect ist ein GET: Ein Reload der Zielseite erzeugt keinen weiteren Load.
    response = client.get(response.location)
    assert response.status_code == 200
    with app.app_context():
        assert Load.query.count() == before + 1

    html = response.get_data(as_text=True)
    left, editor = html.split('<div id="editor-pane">', 1)
    assert f'data-load-id="{new_id}"' in left
    assert 'id="load-save-form"' in editor
    assert 'id="new-load-form"' not in editor

    seats = re.findall(
        r'<tr class="seat-row"\s+data-seat="(\d+)"([^>]*)>', editor
    )
    visible_seats = [
        int(seat) for seat, attrs in seats if "hidden" not in attrs
    ]
    assert visible_seats == list(range(1, seat_count + 1))
    person_input = re.search(
        r'<input type="text"\s+class="form-control person-input"'
        r'[^>]*data-seat="1"[^>]*>',
        editor,
    )
    assert person_input is not None
    assert "disabled" not in person_input.group(0)
    assert 'name="seat_1_person"' in editor


def test_new_load_numbers_are_per_airfield_and_operation_day(load_app):
    from app import db
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load

    app, source_id = load_app
    _activate_pricing(app)
    with app.app_context():
        source = db.session.get(Load, source_id)
        source_airfield_id = source.airfield_id
        aircraft_id = source.aircraft_id
        target = Flugplatz(name="Zweitplatz", color="#654321", active=True)
        db.session.add(target)
        db.session.commit()
        target_id = target.id

    client = app.test_client()
    for airfield_id, day, start in (
        (source_airfield_id, date(2026, 12, 2), "10:00"),
        (target_id, date(2026, 12, 2), "10:01"),
        (source_airfield_id, date(2026, 12, 2), "10:02"),
        (source_airfield_id, date(2026, 12, 3), "10:00"),
    ):
        response = client.post("/loads/new", data={
            "airfield_id": str(airfield_id),
            "aircraft_id": str(aircraft_id),
            "height_m": "3000",
            "planned_date": day.isoformat(),
            "planned_start_time": start,
        })
        assert response.status_code == 302

    with app.app_context():
        created = Load.query.filter(Load.id != source_id).order_by(Load.id).all()
        assert [
            (load.airfield_id, load.actual_time.date(), load.load_number)
            for load in created
        ] == [
            (source_airfield_id, date(2026, 12, 2), 1),
            (target_id, date(2026, 12, 2), 1),
            (source_airfield_id, date(2026, 12, 2), 2),
            (source_airfield_id, date(2026, 12, 3), 1),
        ]


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("airfield_id", "999999", "Flugplatz oder Flugzeug ungültig oder nicht aktiv"),
        ("aircraft_id", "999999", "Flugplatz oder Flugzeug ungültig oder nicht aktiv"),
        ("height_m", "999", "Absprunghöhe ist ungültig oder nicht verfügbar"),
    ],
)
def test_direct_new_load_rejects_invalid_defaults_without_creating(
    load_app, field, value, message
):
    from app import db
    from app.models.load import Load

    app, source_id = load_app
    with app.app_context():
        source = db.session.get(Load, source_id)
        before = Load.query.count()
        data = {
            "return_to": "split",
            "show": "active",
            "period": "all",
            "airfield_id": str(source.airfield_id),
            "aircraft_id": str(source.aircraft_id),
            "height_m": "3000",
            field: value,
        }

    response = app.test_client().post(
        "/loads/new", data=data, follow_redirects=True
    )
    assert response.status_code == 200
    assert message in response.get_data(as_text=True)
    with app.app_context():
        assert Load.query.count() == before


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
        if url.endswith("/edit"):
            assert "Zurück zum Split-Screen" in html
        else:
            assert "Zurück zum Split-Screen" not in _editor(html)
        assert "Dieser Load ist archiviert und kann nicht mehr bearbeitet werden." not in html
        _assert_seat_editor_actions(html)


def test_back_navigation_preserves_load_and_archive_filters(load_app):
    app, load_id = load_app
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    filters = {
        "show": "archive", "period": "range",
        "from": "2026-11-01", "to": "2026-11-30",
    }

    response = client.get(f"/loads/{load_id}/edit", query_string=filters)
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    target = _link_target(html, "Zurück zum Split-Screen")
    parsed_target = urlsplit(target)
    assert parsed_target.path == "/loads/split"
    assert parse_qs(parsed_target.query) == {
        "edit": [str(load_id)], **{key: [value] for key, value in filters.items()}
    }

    response = client.get(target)
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "Zurück zum Split-Screen" not in _editor(html)
    eye = re.search(
        r'<a href="([^"]+)"[^>]*title="Load im Vollbild öffnen"', html
    )
    assert eye is not None
    eye_target = urlsplit(unescape(eye.group(1)))
    assert eye_target.path == f"/loads/{load_id}/edit"
    assert parse_qs(eye_target.query) == {
        key: [value] for key, value in filters.items()
    }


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
        if url.startswith("/loads/split"):
            assert 'title="Im Split-View bearbeiten"' not in html
        assert f'/loads/{load_id}/save' in html
        assert '<i class="bi bi-save"></i> Speichern' in html
        _assert_seat_editor_actions(html)
        assert "Dieser Load ist archiviert und kann nicht mehr bearbeitet werden." not in html


def test_open_load_airfield_change_is_saved(load_app):
    from app import db
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load

    app, load_id = load_app
    with app.app_context():
        load = db.session.get(Load, load_id)
        load.status = "open"
        load.actual_time = datetime(2026, 12, 2, 12, 0)
        source_airfield_id = load.airfield_id
        aircraft_id = load.aircraft_id
        target = Flugplatz(name="Wechselplatz", color="#654321", active=True)
        db.session.add(target)
        db.session.flush()
        target_id = target.id
        other_source = Load(
            load_number=2, status="open", height_m=3000,
            actual_time=datetime(2026, 12, 2, 11, 0),
            airfield_id=source_airfield_id, aircraft_id=aircraft_id,
        )
        target_load = Load(
            load_number=5, status="open", height_m=3000,
            actual_time=datetime(2026, 12, 2, 10, 0),
            airfield_id=target_id, aircraft_id=aircraft_id,
        )
        db.session.add_all([other_source, target_load])
        db.session.commit()
        other_source_id = other_source.id
        target_load_id = target_load.id

    response = app.test_client().post(f"/loads/{load_id}/save", data={
        "return_to": "split", "show": "active", "period": "all",
        "airfield_id": str(target_id), "aircraft_id": str(aircraft_id),
        "height_m": "3000",
    })
    assert response.status_code == 302
    assert parse_qs(urlsplit(response.location).query)["show"] == ["active"]
    with app.app_context():
        db.session.expire_all()
        load = db.session.get(Load, load_id)
        assert load.airfield_id == target_id
        assert load.status == "open"
    assert _load_numbers(app) == {
        load_id: 2,
        other_source_id: 1,
        target_load_id: 1,
    }


def test_open_load_airfield_change_to_empty_airfield_gets_number_one(load_app):
    from app import db
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load

    app, load_id = load_app
    with app.app_context():
        load = db.session.get(Load, load_id)
        load.status = "open"
        load.actual_time = datetime(2026, 12, 2, 12, 0)
        source_airfield_id = load.airfield_id
        aircraft_id = load.aircraft_id
        other_source = Load(
            load_number=2, status="open", height_m=3000,
            actual_time=datetime(2026, 12, 2, 11, 0),
            airfield_id=source_airfield_id, aircraft_id=aircraft_id,
        )
        target = Flugplatz(name="Leerer Platz", color="#654321", active=True)
        db.session.add_all([other_source, target])
        db.session.commit()
        other_source_id = other_source.id
        target_id = target.id

    response = app.test_client().post(f"/loads/{load_id}/save", data={
        "return_to": "split", "show": "active", "period": "all",
        "airfield_id": str(target_id), "aircraft_id": str(aircraft_id),
        "height_m": "3000",
    })
    assert response.status_code == 302
    with app.app_context():
        db.session.expire_all()
        load = db.session.get(Load, load_id)
        assert load.airfield_id == target_id
        assert load.load_number == 1
    assert _load_numbers(app) == {load_id: 1, other_source_id: 1}


def test_airfield_change_resequence_preserves_protected_numbers(load_app):
    from app import db
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load

    app, load_id = load_app
    with app.app_context():
        load = db.session.get(Load, load_id)
        load.status = "open"
        load.actual_time = datetime(2026, 12, 2, 12, 0)
        aircraft_id = load.aircraft_id
        target = Flugplatz(name="Geschützter Zielplatz", color="#654321", active=True)
        db.session.add(target)
        db.session.flush()
        target_id = target.id
        protected_target = Load(
            load_number=1, status="completed", height_m=3000,
            actual_time=datetime(2026, 12, 2, 10, 0),
            airfield_id=target_id, aircraft_id=aircraft_id,
        )
        open_target = Load(
            load_number=2, status="open", height_m=3000,
            actual_time=datetime(2026, 12, 2, 11, 0),
            airfield_id=target_id, aircraft_id=aircraft_id,
        )
        db.session.add_all([protected_target, open_target])
        db.session.commit()
        protected_target_id = protected_target.id
        open_target_id = open_target.id

    response = app.test_client().post(f"/loads/{load_id}/save", data={
        "return_to": "split", "show": "active", "period": "all",
        "airfield_id": str(target_id), "aircraft_id": str(aircraft_id),
        "height_m": "3000",
    })
    assert response.status_code == 302
    assert _load_numbers(app) == {
        load_id: 3,
        protected_target_id: 1,
        open_target_id: 2,
    }


def test_aircraft_change_preserves_all_load_numbers(load_app):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.load import Load

    app, load_id = load_app
    with app.app_context():
        load = db.session.get(Load, load_id)
        load.status = "open"
        load.actual_time = datetime(2026, 12, 2, 12, 0)
        airfield_id = load.airfield_id
        original_aircraft_id = load.aircraft_id
        new_aircraft = Aircraft(
            type="Pilatus", registration="D-NEW", seats=4,
            default_height=3000, active=True,
        )
        db.session.add(new_aircraft)
        db.session.flush()
        new_aircraft_id = new_aircraft.id
        db.session.add(Load(
            load_number=2, status="open", height_m=3000,
            actual_time=datetime(2026, 12, 2, 11, 0),
            airfield_id=airfield_id, aircraft_id=original_aircraft_id,
        ))
        db.session.commit()

    before_numbers = _load_numbers(app)
    response = app.test_client().post(f"/loads/{load_id}/save", data={
        "return_to": "split", "show": "active", "period": "all",
        "airfield_id": str(airfield_id), "aircraft_id": str(new_aircraft_id),
        "height_m": "3000",
    })
    assert response.status_code == 302
    with app.app_context():
        db.session.expire_all()
        assert db.session.get(Load, load_id).aircraft_id == new_aircraft_id
    assert _load_numbers(app) == before_numbers


def test_inactive_airfield_change_is_rejected(load_app):
    from app import db
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load

    app, load_id = load_app
    with app.app_context():
        load = db.session.get(Load, load_id)
        load.status = "open"
        original_airfield_id = load.airfield_id
        target = Flugplatz(name="Inaktiv", color="#654321", active=False)
        db.session.add(target)
        db.session.commit()
        target_id, aircraft_id = target.id, load.aircraft_id

    response = app.test_client().post(f"/loads/{load_id}/save", data={
        "return_to": "split", "show": "active", "period": "all",
        "airfield_id": str(target_id), "aircraft_id": str(aircraft_id),
        "height_m": "3000",
    })
    assert response.status_code == 302
    with app.app_context():
        db.session.expire_all()
        assert db.session.get(Load, load_id).airfield_id == original_airfield_id


def test_split_editor_keeps_current_inactive_airfield_selected(load_app):
    from app import db
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load

    app, load_id = load_app
    with app.app_context():
        load = db.session.get(Load, load_id)
        load.status = "open"
        load.airfield.active = False
        current_airfield_id = load.airfield_id
        other = Flugplatz(name="Aktiv", color="#654321", active=True)
        db.session.add(other)
        db.session.commit()
        other_id = other.id

    response = app.test_client().get(
        f"/loads/split?show=active&edit={load_id}&period=all"
    )
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    select = re.search(
        r'<select name="airfield_id"[^>]*>(.*?)</select>', html, re.DOTALL
    )
    assert select is not None
    assert re.search(
        rf'<option value="{current_airfield_id}"\s+selected>', select.group(1)
    )
    assert f'<option value="{other_id}"' in select.group(1)


def test_completed_airfield_change_is_rejected_even_for_admin(load_app):
    from app import db
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load

    app, load_id = load_app
    with app.app_context():
        load = db.session.get(Load, load_id)
        load.actual_time = datetime(2026, 12, 2, 12, 0)
        original_airfield_id = load.airfield_id
        aircraft_id = load.aircraft_id
        target = Flugplatz(name="Adminplatz", color="#654321", active=True)
        db.session.add(target)
        db.session.flush()
        target_id = target.id
        db.session.add_all([
            Load(
                load_number=2, status="open", height_m=3000,
                actual_time=datetime(2026, 12, 2, 11, 0),
                airfield_id=original_airfield_id, aircraft_id=aircraft_id,
            ),
            Load(
                load_number=5, status="open", height_m=3000,
                actual_time=datetime(2026, 12, 2, 10, 0),
                airfield_id=target_id, aircraft_id=aircraft_id,
            ),
        ])
        db.session.commit()

    before_numbers = _load_numbers(app)
    client = app.test_client()
    form = {
        "return_to": "split", "show": "archive", "period": "all",
        "airfield_id": str(target_id), "aircraft_id": str(aircraft_id),
        "height_m": "3000",
    }
    assert client.post(f"/loads/{load_id}/save", data=form).status_code == 302
    with app.app_context():
        db.session.expire_all()
        assert db.session.get(Load, load_id).airfield_id == original_airfield_id
    assert _load_numbers(app) == before_numbers

    with client.session_transaction() as session:
        session["is_admin"] = True

    response = client.get(f"/loads/{load_id}/edit")
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    select = re.search(r'<select name="airfield_id"[^>]*>', html, re.DOTALL)
    assert select is not None
    assert "disabled" in select.group(0)
    assert 'title="Flugplatz nach Abschluss nicht mehr änderbar"' in select.group(0)
    assert 'id="load-save-form"' in html

    assert client.post(f"/loads/{load_id}/save", data=form).status_code == 302
    with app.app_context():
        db.session.expire_all()
        load = db.session.get(Load, load_id)
        assert load.airfield_id == original_airfield_id
        assert load.status == "completed"
    assert _load_numbers(app) == before_numbers

    allowed_form = dict(form, airfield_id=str(original_airfield_id), fuel_required="1")
    assert client.post(f"/loads/{load_id}/save", data=allowed_form).status_code == 302
    with app.app_context():
        db.session.expire_all()
        load = db.session.get(Load, load_id)
        assert load.airfield_id == original_airfield_id
        assert load.fuel_required is True
        assert load.status == "completed"
    assert _load_numbers(app) == before_numbers


@pytest.mark.parametrize("protection_field", ["paid", "billed"])
def test_financially_protected_load_airfield_change_is_rejected(load_app, protection_field):
    from app import db
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    app, load_id = load_app
    with app.app_context():
        load = db.session.get(Load, load_id)
        original_airfield_id = load.airfield_id
        target = Flugplatz(name="Gesperrt", color="#654321", active=True)
        person = Person(first_name="Bezahlt", last_name="Test", phone="123", weight_kg=80)
        db.session.add_all([target, person])
        db.session.flush()
        entry = LoadEntry(
            load=load, person=person, seat=1, status_code="Gast",
            height_m=3000, **{protection_field: True},
        )
        db.session.add(entry)
        db.session.commit()
        target_id, aircraft_id, entry_id = target.id, load.aircraft_id, entry.id

    before_numbers = _load_numbers(app)
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    response = client.post(f"/loads/{load_id}/save", data={
        "return_to": "split", "show": "archive", "period": "all",
        "airfield_id": str(target_id), "aircraft_id": str(aircraft_id),
        "height_m": "3000",
    })
    assert response.status_code == 302
    with app.app_context():
        db.session.expire_all()
        load = db.session.get(Load, load_id)
        entry = db.session.get(LoadEntry, entry_id)
        assert load.airfield_id == original_airfield_id
        assert load.status == "completed"
        assert getattr(entry, protection_field) is True
    assert _load_numbers(app) == before_numbers


def test_completed_load_can_still_be_deleted_by_admin(load_app):
    from app import db
    from app.models.load import Load

    app, load_id = load_app
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True

    response = client.post(
        f"/loads/{load_id}/delete",
        data={"show": "archive", "period": "all"},
    )
    assert response.status_code == 302
    with app.app_context():
        assert db.session.get(Load, load_id) is None


def test_airfield_change_resequence_error_rolls_back_everything(load_app, monkeypatch):
    from app import db
    import app.routes.load as load_route
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load

    app, load_id = load_app
    with app.app_context():
        load = db.session.get(Load, load_id)
        load.status = "open"
        load.actual_time = datetime(2026, 12, 2, 12, 0)
        original_airfield_id = load.airfield_id
        aircraft_id = load.aircraft_id
        other_source = Load(
            load_number=2, status="open", height_m=3000,
            actual_time=datetime(2026, 12, 2, 11, 0),
            airfield_id=original_airfield_id, aircraft_id=aircraft_id,
        )
        target = Flugplatz(name="Rollbackplatz", color="#654321", active=True)
        db.session.add_all([other_source, target])
        db.session.flush()
        target_id = target.id
        target_load = Load(
            load_number=1, status="open", height_m=3000,
            actual_time=datetime(2026, 12, 2, 10, 0),
            airfield_id=target_id, aircraft_id=aircraft_id,
        )
        db.session.add(target_load)
        db.session.commit()
        other_source_id = other_source.id
        target_load_id = target_load.id

    before_numbers = _load_numbers(app)

    def fail_resequence(airfield_id, op_date):
        candidate = Load.query.filter_by(airfield_id=airfield_id).order_by(Load.id).first()
        if candidate is not None:
            candidate.load_number = 99
            db.session.flush()
        raise ValueError("Testfehler bei Neunummerierung")

    monkeypatch.setattr(load_route, "resequence_load_numbers_for_day", fail_resequence)
    response = app.test_client().post(f"/loads/{load_id}/save", data={
        "return_to": "split", "show": "active", "period": "all",
        "airfield_id": str(target_id), "aircraft_id": str(aircraft_id),
        "height_m": "3000",
    }, follow_redirects=True)
    assert response.status_code == 200
    assert "Testfehler bei Neunummerierung" in response.get_data(as_text=True)
    with app.app_context():
        db.session.expire_all()
        loads = {load.id: load for load in Load.query.all()}
        assert loads[load_id].airfield_id == original_airfield_id
        assert loads[other_source_id].airfield_id == original_airfield_id
        assert loads[target_load_id].airfield_id == target_id
    assert _load_numbers(app) == before_numbers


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
    from app.models.load import Load

    app, source_id = load_app
    _activate_pricing(app)
    with app.app_context():
        source = db.session.get(Load, source_id)
        field_id, aircraft_id = source.airfield_id, source.aircraft_id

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
    editor = _editor(html)
    assert f'/loads/{target_id}/save' in editor
    assert 'id="load-save-form"' in editor
    assert 'id="new-load-form"' not in editor
