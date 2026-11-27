from datetime import datetime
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
        assert 'id="add_extra_seat"' in html
        assert 'id="paste_from_clipboard"' in html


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
        assert 'id="add_extra_seat"' in html
        assert 'id="paste_from_clipboard"' in html
        assert "Dieser Load ist archiviert und kann nicht mehr bearbeitet werden." not in html
