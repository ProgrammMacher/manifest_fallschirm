from datetime import date
from html.parser import HTMLParser
import smtplib
import socket

import pytest


@pytest.fixture()
def app_with_db(tmp_path, monkeypatch):
    def blocked(*_args, **_kwargs):
        raise AssertionError("Network and SMTP are disabled")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    monkeypatch.setattr(smtplib, "SMTP", blocked)
    monkeypatch.setattr(smtplib, "SMTP_SSL", blocked)
    home = tmp_path / "runtime"
    home.mkdir()
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(home / "manifest.db"))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(home / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "1")
    from app import create_app, db
    from app.helpers import upgrade_review

    monkeypatch.setattr(upgrade_review, "database_candidates", lambda *_: [])
    app = create_app()
    app.config["TESTING"] = True
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def _form(**values):
    data = {
        "first_name": "Test",
        "last_name": "Mitglied",
        "phone": "0123456789",
        "weight_kg": "70",
        "is_member": "true",
        "membership_type": "normal",
        "membership_since": "2027-01-01",
    }
    data.update(values)
    return data


def _client(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    return client


class _Elements(HTMLParser):
    def __init__(self):
        super().__init__()
        self.by_id = {}

    def handle_starttag(self, _tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.by_id[attrs["id"]] = attrs


def test_new_member_requires_explicit_entry_date(app_with_db):
    from app import db
    from app.models.person import Person

    client = _client(app_with_db)
    parsed = _Elements()
    parsed.feed(client.get("/persons/new").get_data(as_text=True))
    assert parsed.by_id["membershipSince"]["value"] == ""
    assert "d-none" in parsed.by_id["membershipFields"]["class"]

    response = client.post("/persons/new", data=_form(membership_since=""))
    assert response.status_code == 200
    assert "Bitte ein gültiges Eintrittsdatum eingeben." in response.get_data(as_text=True)
    with app_with_db.app_context():
        assert db.session.query(Person).filter_by(first_name="Test").count() == 0

    response = client.post(
        "/persons/new",
        data=_form(membership_type="reduced", membership_since="2027-04-01", is_student="false"),
    )
    assert response.status_code == 302
    with app_with_db.app_context():
        person = Person.query.filter_by(first_name="Test").one()
        assert (person.membership_type, person.membership_since, person.is_student) == (
            "reduced", date(2027, 4, 1), False
        )


def test_existing_member_can_change_type_and_date_without_student_coupling(app_with_db):
    from app import db
    from app.models.person import Person

    with app_with_db.app_context():
        person = Person(
            first_name="Existing", last_name="Member", phone="0123456789", weight_kg=70,
            is_member=True, is_student=True, membership_type="normal",
            membership_since=date(2027, 1, 1),
        )
        db.session.add(person)
        db.session.commit()
        person_id = person.id

    client = _client(app_with_db)
    parsed = _Elements()
    parsed.feed(client.get(f"/persons/edit/{person_id}").get_data(as_text=True))
    assert parsed.by_id["membershipSince"]["value"] == "2027-01-01"
    assert "d-none" not in parsed.by_id["membershipFields"]["class"]

    response = client.post(
        f"/persons/edit/{person_id}",
        data=_form(membership_type="reduced", membership_since="2027-05-21", is_student="true"),
    )
    assert response.status_code == 302
    with app_with_db.app_context():
        person = db.session.get(Person, person_id)
        assert (person.membership_type, person.membership_since, person.is_student) == (
            "reduced", date(2027, 5, 21), True
        )

    response = client.post(
        f"/persons/edit/{person_id}",
        data=_form(membership_type="invalid", membership_since="invalid"),
    )
    assert response.status_code == 200
    assert "Bitte einen gültigen Beitragstyp wählen." in response.get_data(as_text=True)
    with app_with_db.app_context():
        person = db.session.get(Person, person_id)
        assert (person.membership_type, person.membership_since) == ("reduced", date(2027, 5, 21))

    response = client.post(f"/persons/edit/{person_id}", data=_form(is_member="false"))
    assert response.status_code == 302
    with app_with_db.app_context():
        person = db.session.get(Person, person_id)
        assert not person.is_member
        assert (person.membership_type, person.membership_since) == ("reduced", date(2027, 5, 21))
