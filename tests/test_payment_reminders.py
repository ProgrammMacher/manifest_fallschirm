from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest


@pytest.fixture()
def reminder_app(tmp_path, monkeypatch):
    runtime_home = tmp_path / "runtime"
    runtime_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime_home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime_home / "manifest_test.db"))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime_home / "secrets" / "auth_config.json"))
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


def _create_open_invoice(reminder_app, *, sent_at=None):
    from app import db
    from app.constants import INVOICE_PAYMENT_STATE_OPEN
    from app.models.billing_config import BillingConfig
    from app.models.invoice import Invoice
    from app.models.person import Person

    with reminder_app.app_context():
        config = BillingConfig(
            company_name="Dessauer Fallschirmsportverein",
            street="Flugplatz 1",
            zip_code="06842",
            city="Dessau",
            payment_reminder_subject_template="Erinnerung {first_name} {last_name}",
            payment_reminder_body_template=(
                "Versand: {invoice_sent_date}; Rechnung: {invoice_date}; "
                "Platz: {airfield_name}; Titel: {manual_title}"
            ),
        )
        person = Person(
            first_name="Max",
            last_name="Muster",
            phone="0123456789",
            email="max@example.de",
            weight_kg=80,
        )
        db.session.add_all([config, person])
        db.session.flush()
        invoice = Invoice(
            person_id=person.id,
            stage="final",
            seq_number=7,
            payment_state=INVOICE_PAYMENT_STATE_OPEN,
            is_paid=False,
            total_amount=Decimal("42.50"),
            created_at=datetime(2026, 11, 1, 12, 0),
            service_date=date(2026, 10, 31),
            email_sent_at=sent_at,
            email_first_sent_at=sent_at,
        )
        db.session.add(invoice)
        db.session.commit()
        return invoice.id


def test_payment_reminder_preview_supports_placeholders_and_sent_date_fallback(reminder_app, monkeypatch):
    invoice_id = _create_open_invoice(reminder_app)
    from app.services.billing_service import BillingService
    from app.services.mailer_service import MailerService

    calls = []
    monkeypatch.setattr(BillingService, "render_invoice_pdf", lambda *args, **kwargs: calls.append("pdf"))
    monkeypatch.setattr(MailerService, "send_invoice_email", lambda **kwargs: calls.append("smtp"))

    response = reminder_app.test_client().get(
        f"/billing/invoice/{invoice_id}/payment_reminder/preview"
    )

    assert response.status_code == 200
    assert calls == []
    data = response.get_json()
    assert data["subject"] == "Erinnerung Max Muster"
    assert "Versand: 01.11.2026" in data["body"]
    assert "Rechnung: vom 31.10.2026" in data["body"]
    assert "Titel: Manuelle Positionen" in data["body"]
    assert data["recipient"] == "max@example.de"
    assert data["attachment_filename"].endswith(".pdf")

    from app import db
    from app.models.invoice_payment_reminder import InvoicePaymentReminder
    with reminder_app.app_context():
        assert InvoicePaymentReminder.query.filter_by(invoice_id=invoice_id).count() == 0


def test_payment_reminder_uses_existing_pdf_and_records_each_successful_send(reminder_app, monkeypatch):
    invoice_id = _create_open_invoice(reminder_app, sent_at=datetime(2026, 11, 2, 9, 30))
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_payment_reminder import InvoicePaymentReminder
    from app.services.billing_service import BillingService
    from app.services.mailer_service import MailerService

    rendered = []
    sent = []

    def render_pdf(invoice, **kwargs):
        rendered.append((invoice.id, kwargs))
        return b"unchanged-invoice-pdf"

    def send_email(**kwargs):
        sent.append(kwargs)
        return {"recipient": kwargs["to_email"], "message_id": f"message-{len(sent)}"}

    monkeypatch.setattr(BillingService, "render_invoice_pdf", render_pdf)
    monkeypatch.setattr(MailerService, "send_invoice_email", send_email)

    with reminder_app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        invoice.email_sent_at = datetime(2026, 11, 12, 18, 0)
        db.session.commit()
        original = {
            "number": invoice.seq_number,
            "total": invoice.total_amount,
            "payment_state": invoice.payment_state,
            "is_paid": invoice.is_paid,
            "email_sent_at": invoice.email_sent_at,
            "email_first_sent_at": invoice.email_first_sent_at,
        }

    client = reminder_app.test_client()
    preview = client.get(
        f"/billing/invoice/{invoice_id}/payment_reminder/preview"
    ).get_json()
    assert "Versand: 02.11.2026" in preview["body"]

    response = client.post(
        f"/billing/invoice/{invoice_id}/payment_reminder/send",
        data={
            "recipient": "max@example.de",
            "cc_recipients": "finanzen@example.de; info@example.de; FINANZEN@example.de; max@example.de",
            "subject": "Manuell geprüfte Erinnerung",
            "body": "Bitte die bestehende Rechnung bezahlen.",
        },
    )
    assert response.status_code == 200
    assert response.get_json()["success"] is True

    assert rendered and rendered[0][0] == invoice_id
    assert sent[0]["pdf_bytes"] == b"unchanged-invoice-pdf"
    assert sent[0]["cc_recipients"] == ["finanzen@example.de", "info@example.de"]
    assert sent[0]["filename"].endswith(".pdf")

    with reminder_app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        reminders = InvoicePaymentReminder.query.filter_by(invoice_id=invoice_id).all()
        assert len(reminders) == 1
        assert reminders[0].recipient == "max@example.de"
        assert reminders[0].cc_recipients == "finanzen@example.de, info@example.de"
        assert invoice.seq_number == original["number"]
        assert invoice.total_amount == original["total"]
        assert invoice.payment_state == original["payment_state"]
        assert invoice.is_paid == original["is_paid"]
        assert invoice.email_sent_at == original["email_sent_at"]
        assert invoice.email_first_sent_at == original["email_first_sent_at"]

    client.post(
        f"/billing/invoice/{invoice_id}/payment_reminder/send",
        data={
            "recipient": "max@example.de",
            "cc_recipients": "",
            "subject": "Zweite Erinnerung",
            "body": "Zweiter manueller Versand.",
        },
    )
    with reminder_app.app_context():
        assert InvoicePaymentReminder.query.filter_by(invoice_id=invoice_id).count() == 2


def test_payment_reminder_person_search_returns_email_for_cc(reminder_app):
    from app import db
    from app.models.person import Person

    with reminder_app.app_context():
        person = Person(
            first_name="Marcel",
            last_name="Neumann",
            phone="01701234567",
            email="marcel@example.de",
            weight_kg=80,
        )
        person_without_email = Person(
            first_name="Ohne",
            last_name="Email",
            phone="01700000000",
            weight_kg=70,
        )
        db.session.add_all([person, person_without_email])
        db.session.commit()
        person_id = person.id

    client = reminder_app.test_client()
    response = client.get("/billing/payment-reminder/persons/search?q=Neumann")
    assert response.status_code == 200
    assert response.get_json() == [{
        "id": person_id,
        "first_name": "Marcel",
        "last_name": "Neumann",
        "name": "Marcel Neumann",
        "email": "marcel@example.de",
    }]
    assert client.get("/billing/payment-reminder/persons/search?q=Ohne").get_json() == []


def test_payment_reminder_rejects_invalid_cc_without_sending_or_logging(reminder_app, monkeypatch):
    invoice_id = _create_open_invoice(reminder_app)
    from app import db
    from app.models.invoice_payment_reminder import InvoicePaymentReminder
    from app.services.mailer_service import MailerService

    sent = []
    monkeypatch.setattr(MailerService, "send_invoice_email", lambda **kwargs: sent.append(kwargs))
    response = reminder_app.test_client().post(
        f"/billing/invoice/{invoice_id}/payment_reminder/send",
        data={
            "recipient": "max@example.de",
            "cc_recipients": "gueltig@example.de; ungueltig",
            "subject": "Erinnerung",
            "body": "Bitte zahlen.",
        },
    )
    assert response.status_code == 400
    assert "Ungültige CC-E-Mail-Adresse" in response.get_json()["message"]
    assert sent == []
    with reminder_app.app_context():
        assert InvoicePaymentReminder.query.filter_by(invoice_id=invoice_id).count() == 0


def test_payment_reminder_only_logs_after_successful_smtp(reminder_app, monkeypatch):
    invoice_id = _create_open_invoice(reminder_app)
    from app import db
    from app.models.invoice_payment_reminder import InvoicePaymentReminder
    from app.services.billing_service import BillingService
    from app.services.mailer_service import MailerService

    monkeypatch.setattr(BillingService, "render_invoice_pdf", lambda *args, **kwargs: b"pdf")

    def fail_smtp(**kwargs):
        raise RuntimeError("SMTP abgelehnt")

    monkeypatch.setattr(MailerService, "send_invoice_email", fail_smtp)
    response = reminder_app.test_client().post(
        f"/billing/invoice/{invoice_id}/payment_reminder/send",
        data={
            "recipient": "max@example.de",
            "cc_recipients": "cc@example.de",
            "subject": "Erinnerung",
            "body": "Bitte zahlen.",
        },
    )
    assert response.status_code == 502
    with reminder_app.app_context():
        assert InvoicePaymentReminder.query.filter_by(invoice_id=invoice_id).count() == 0


def test_payment_reminder_eligibility_and_age_status(reminder_app):
    from app.constants import INVOICE_PAYMENT_STATE_PAID
    from app.routes.billing import _invoice_reminder_age_days, _invoice_reminder_eligible

    invoice_id = _create_open_invoice(reminder_app, sent_at=datetime(2026, 11, 16, 9, 0))
    from app import db
    from app.models.invoice import Invoice

    with reminder_app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        assert _invoice_reminder_eligible(invoice) is True
        assert _invoice_reminder_age_days(invoice, date(2026, 11, 26)) == 10
        assert _invoice_reminder_age_days(invoice, date(2026, 11, 27)) == 11

        invoice.payment_state = INVOICE_PAYMENT_STATE_PAID
        invoice.is_paid = True
        db.session.commit()
        assert _invoice_reminder_eligible(invoice) is False

    response = reminder_app.test_client().get(
        f"/billing/invoice/{invoice_id}/payment_reminder/preview"
    )
    assert response.status_code == 400
