"""Phase 1 – Status-API bietet neue Status korrekt an (isolierte Test-DB)."""
from __future__ import annotations

import pytest


@pytest.fixture()
def app(tmp_path, monkeypatch):
    runtime_home = tmp_path / "runtime"
    runtime_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime_home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime_home / "manifest_test.db"))
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    from app import create_app

    app = create_app()
    app.config.update(TESTING=True)
    yield app
    with app.app_context():
        from app import db

        db.session.remove()
        db.engine.dispose()


@pytest.fixture()
def client(app):
    return app.test_client()


def _codes(client, **params):
    resp = client.get("/loads/api/status/list", query_string=params)
    assert resp.status_code == 200
    return {entry["code"] for entry in resp.get_json()}


def test_ergaenz_offered_for_student_slot(client):
    codes = _codes(client, slot="student")
    assert "Schüler Ergänz 4" in codes


def test_ergaenz_hidden_for_student_person_without_course(app, client):
    from app import db
    from app.models.person import Person

    with app.app_context():
        person = Person(
            first_name="Test", last_name="Schueler", phone="1", weight_kg=80,
            is_student=True,
        )
        db.session.add(person)
        db.session.commit()
        person_id = person.id

    codes = _codes(client, slot="student", person_id=person_id)
    assert "Schüler" in codes
    assert "Schüler Ergänz 4" not in codes
