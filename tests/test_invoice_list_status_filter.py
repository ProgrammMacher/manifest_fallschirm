from datetime import datetime
from pathlib import Path
import re

import pytest


@pytest.fixture()
def status_filter_app(tmp_path, monkeypatch):
    runtime_home = tmp_path / "runtime"
    runtime_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime_home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime_home / "manifest_test.db"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")

    from app import create_app, db

    app = create_app()
    app.config.update(TESTING=True)
    with app.app_context():
        db.session.remove()
        db.drop_all()
        db.create_all()

    yield app

    with app.app_context():
        db.session.remove()


def test_status_change_return_to_open_then_paid_list(status_filter_app):
    from app import db
    from app.models.billing_config import BillingConfig
    from app.models.invoice import Invoice
    from app.models.person import Person

    with status_filter_app.app_context():
        db.session.add(BillingConfig(
            company_name="Testverein", street="Flugplatz 1", zip_code="06842", city="Dessau"
        ))
        person = Person(
            first_name="Max", last_name="Muster", phone="0123456789",
            email="max@example.de", weight_kg=80,
        )
        db.session.add(person)
        db.session.flush()
        invoice = Invoice(
            person_id=person.id,
            stage="final",
            seq_number=192,
            invoice_year=2026,
            payment_state="open",
            is_paid=False,
            total_amount=66,
            created_at=datetime(2026, 12, 1, 10, 0),
        )
        db.session.add(invoice)
        db.session.commit()
        invoice_id = invoice.id

    client = status_filter_app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True

    open_url = "/billing/invoices?status=open"
    open_response = client.get(open_url)
    assert open_response.status_code == 200
    assert f'data-inv-id="{invoice_id}"' in open_response.get_data(as_text=True)

    update_response = client.post(
        f"/billing/invoice/{invoice_id}/set_payment_state",
        data={"payment_state": "paid", "return_url": open_url},
    )
    assert update_response.status_code == 302
    assert update_response.headers["Location"] == open_url

    # Nach dem Commit gehört die Rechnung nicht mehr in die offene Liste.
    returned_open_response = client.get(update_response.headers["Location"])
    assert returned_open_response.status_code == 200
    assert f'data-inv-id="{invoice_id}"' not in returned_open_response.get_data(as_text=True)

    # Ein neuer Request mit status=paid rendert sie serverseitig wieder.
    paid_response = client.get("/billing/invoices?status=paid")
    assert paid_response.status_code == 200
    assert f'data-inv-id="{invoice_id}"' in paid_response.get_data(as_text=True)


def test_status_dropdown_uses_server_reload_pattern():
    template = Path(__file__).parents[1] / "app" / "templates" / "billing" / "invoice_list.html"
    source = template.read_text(encoding="utf-8")
    match = re.search(
        r'selectStatus\.addEventListener\("change",\s*\(\)\s*=>\s*\{(?P<body>.*?)\}\);',
        source,
        re.DOTALL,
    )

    assert match is not None
    body = match.group("body")
    assert "updatePdfLink();" in body
    assert "window.location.reload();" in body
    assert "applyFilters();" not in body


@pytest.mark.parametrize("status", ["sepa_pending", "sepa_exported", "sepa_returned"])
def test_empty_status_result_keeps_filters_available(status_filter_app, status):
    from app import db
    from app.models.invoice import Invoice
    from app.models.person import Person

    with status_filter_app.app_context():
        person = Person(
            first_name="Max", last_name="Muster", phone="0123456789",
            email="max@example.de", weight_kg=80,
        )
        db.session.add(person)
        db.session.flush()
        db.session.add(Invoice(
            person_id=person.id,
            stage="final",
            seq_number=301,
            invoice_year=2026,
            payment_state="open",
            is_paid=False,
            total_amount=66,
            created_at=datetime(2026, 12, 1, 10, 0),
        ))
        db.session.commit()

    response = status_filter_app.test_client().get(f"/billing/invoices?status={status}")

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'id="filterStatus"' in html
    assert f'<option value="{status}" selected>' in html
    assert "Keine Rechnungen entsprechen den aktuellen Filtern." in html
    assert 'id="invoiceTable"' not in html
    assert 'selectStatus.addEventListener("change"' in html
    assert 'selectInvoiceYear.addEventListener("change"' in html
    assert "if (!tbody || rows.length === 0) return;" not in html


def test_empty_person_and_status_result_keeps_filters_available(status_filter_app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.person import Person

    with status_filter_app.app_context():
        person = Person(
            first_name="Max", last_name="Muster", phone="0123456789",
            email="max@example.de", weight_kg=80,
        )
        db.session.add(person)
        db.session.flush()
        db.session.add(Invoice(
            person_id=person.id,
            stage="final",
            seq_number=302,
            invoice_year=2026,
            payment_state="open",
            is_paid=False,
            total_amount=66,
            created_at=datetime(2026, 12, 1, 10, 0),
        ))
        db.session.commit()

    response = status_filter_app.test_client().get(
        "/billing/invoices?person_id=999999&status=open"
    )

    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert 'id="filterPerson"' in html
    assert 'id="filterStatus"' in html
    assert 'id="invoiceTable"' not in html
    assert "Keine Rechnungen entsprechen den aktuellen Filtern." in html
    assert 'selectStatus.addEventListener("change"' in html