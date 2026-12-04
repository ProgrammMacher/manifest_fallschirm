from datetime import date
from decimal import Decimal
import smtplib
import socket

import pytest


@pytest.fixture()
def pricing_app(tmp_path, monkeypatch):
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
    from app import create_app, db
    from app.helpers import upgrade_review
    from app.models.billing_config import BillingPrice, BillingPricePeriod

    monkeypatch.setattr(upgrade_review, "database_candidates", lambda *_: [])
    app = create_app()
    app.config["TESTING"] = True
    with app.app_context():
        period = BillingPricePeriod(name="Test", valid_from=date(2027, 1, 1))
        db.session.add(period)
        db.session.flush()
        db.session.add(BillingPrice(period_id=period.id, status_code="Gast", height_m=4000, price_eur=42))
        db.session.commit()
        period_id = period.id
    yield app, period_id
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def _client(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    return client


def test_membership_fees_save_display_and_copy(pricing_app):
    from app import db
    from app.models.billing_config import BillingPricePeriod

    app, period_id = pricing_app
    client = _client(app)
    response = client.post("/pricing/save", data={
        "period_id": period_id,
        "membership_fee_normal": "150,00",
        "membership_fee_reduced": "60,00",
    })
    assert response.status_code == 302
    with app.app_context():
        period = db.session.get(BillingPricePeriod, period_id)
        assert (period.membership_fee_normal, period.membership_fee_reduced) == (
            Decimal("150.00"), Decimal("60.00")
        )
    html = client.get(f"/pricing/?period_id={period_id}").get_data(as_text=True)
    assert 'name="membership_fee_normal"' in html
    assert 'value="150,00"' in html
    assert 'value="60,00"' in html

    response = client.post("/pricing/copy-from-matrix", data={
        "source_period_id": period_id,
        "name": "Copy",
        "valid_from": "2028-01-01",
    })
    assert response.status_code == 302
    with app.app_context():
        copied = BillingPricePeriod.query.filter_by(name="Copy").one()
        assert (copied.membership_fee_normal, copied.membership_fee_reduced) == (
            Decimal("150.00"), Decimal("60.00")
        )


@pytest.mark.parametrize("normal,reduced", [
    ("abc", "60"), ("", "60"), ("-1", "60"), ("0", "60"),
    ("1,001", "60"), ("NaN", "60"), ("100000000", "60"),
])
def test_invalid_fee_does_not_change_existing_values(pricing_app, normal, reduced):
    from app import db
    from app.models.billing_config import BillingPricePeriod

    app, period_id = pricing_app
    with app.app_context():
        period = db.session.get(BillingPricePeriod, period_id)
        period.membership_fee_normal = Decimal("150")
        period.membership_fee_reduced = Decimal("60")
        db.session.commit()
    response = _client(app).post("/pricing/save", data={
        "period_id": period_id,
        "membership_fee_normal": normal,
        "membership_fee_reduced": reduced,
    }, follow_redirects=True)
    html = response.get_data(as_text=True)
    assert "gültigen positiven Beitrag" in html or "muss größer als 0" in html
    with app.app_context():
        period = db.session.get(BillingPricePeriod, period_id)
        assert (period.membership_fee_normal, period.membership_fee_reduced) == (
            Decimal("150.00"), Decimal("60.00")
        )
