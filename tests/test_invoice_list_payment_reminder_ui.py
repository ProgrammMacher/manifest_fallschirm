from datetime import date, datetime
import re

import pytest


@pytest.fixture()
def reminder_ui_app(tmp_path, monkeypatch):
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


def test_invoice_list_groups_open_payment_mail_and_reminder_information(reminder_ui_app, monkeypatch):
    from app import db
    from app.constants import INVOICE_PAYMENT_STATE_OPEN
    from app.models.billing_config import BillingConfig
    from app.models.invoice import Invoice
    from app.models.invoice_payment_reminder import InvoicePaymentReminder
    from app.models.person import Person
    from app.routes import billing

    monkeypatch.setattr(billing, "now_berlin", lambda: datetime(2026, 11, 26, 12, 0))

    with reminder_ui_app.app_context():
        config = BillingConfig(
            company_name="Dessauer Fallschirmsportverein",
            street="Flugplatz 1",
            zip_code="06842",
            city="Dessau",
        )
        person = Person(
            first_name="Max",
            last_name="Muster",
            phone="0123456789",
            email="max@example.de",
            weight_kg=80,
        )
        person_anna = Person(
            first_name="Anna",
            last_name="Zeisig",
            phone="0123456790",
            email="anna@example.de",
            weight_kg=75,
        )
        person_zoe = Person(
            first_name="Zoe",
            last_name="Abel",
            phone="0123456791",
            email="zoe@example.de",
            weight_kg=65,
        )
        db.session.add_all([config, person, person_anna, person_zoe])
        db.session.flush()
        invoice = Invoice(
            person_id=person.id,
            stage="final",
            seq_number=45,
            payment_state=INVOICE_PAYMENT_STATE_OPEN,
            is_paid=False,
            total_amount=66,
            created_at=datetime(2026, 10, 1, 10, 0),
            service_date=date(2026, 9, 30),
            email_first_sent_at=datetime(2026, 10, 12, 9, 0),
            email_sent_at=datetime(2026, 10, 12, 9, 0),
            email_sent_ok=True,
        )
        db.session.add(invoice)
        db.session.flush()
        invoice_without_reminder = Invoice(
            person_id=person.id,
            stage="final",
            seq_number=46,
            payment_state=INVOICE_PAYMENT_STATE_OPEN,
            is_paid=False,
            total_amount=25,
            created_at=datetime(2026, 11, 25, 10, 0),
            service_date=date(2026, 11, 25),
        )
        db.session.add(invoice_without_reminder)
        invoice_18_days_open = Invoice(
            person_id=person.id,
            stage="final",
            seq_number=47,
            payment_state=INVOICE_PAYMENT_STATE_OPEN,
            is_paid=False,
            total_amount=18,
            created_at=datetime(2026, 11, 1, 10, 0),
            service_date=date(2026, 11, 1),
            email_first_sent_at=datetime(2026, 11, 8, 9, 0),
            email_sent_at=datetime(2026, 11, 8, 9, 0),
            email_sent_ok=True,
        )
        db.session.add(invoice_18_days_open)
        db.session.flush()
        invoice_anna = Invoice(
            person_id=person_anna.id,
            stage="final",
            seq_number=48,
            payment_state=INVOICE_PAYMENT_STATE_OPEN,
            is_paid=False,
            total_amount=48,
            created_at=datetime(2026, 11, 20, 10, 0),
        )
        invoice_zoe = Invoice(
            person_id=person_zoe.id,
            stage="final",
            seq_number=49,
            payment_state=INVOICE_PAYMENT_STATE_OPEN,
            is_paid=False,
            total_amount=49,
            created_at=datetime(2026, 11, 21, 10, 0),
        )
        db.session.add_all([invoice_anna, invoice_zoe])
        db.session.flush()
        db.session.add_all([
            InvoicePaymentReminder(
                invoice_id=invoice.id,
                sent_at=datetime(2026, 11, 20, 18, 45),
                recipient="alt@example.de",
                cc_recipients="alt-cc@example.de",
                subject="Erste Erinnerung",
                message_id="first-message@example.de",
                sent_by="Admin",
            ),
            InvoicePaymentReminder(
                invoice_id=invoice.id,
                sent_at=datetime(2026, 11, 24, 8, 15),
                recipient="max@example.de",
                cc_recipients="schatzmeister@verein.de, verein@dessau-fsv.de",
                subject="Zweite Erinnerung",
                message_id="last-message@example.de",
                sent_by="Schatzmeister",
            ),
            InvoicePaymentReminder(
                invoice_id=invoice_anna.id,
                sent_at=datetime(2026, 11, 26, 23, 47),
                recipient="anna@example.de",
                cc_recipients="kasse@example.de",
                subject="Einmalige Erinnerung",
                message_id="single-message@example.de",
                sent_by="Admin",
            ),
        ])
        db.session.commit()

    response = reminder_ui_app.test_client().get("/billing/invoices")
    html = response.get_data(as_text=True)

    assert response.status_code == 200
    assert 'data-sort-key="inv_id"' in html
    assert 'value="person_asc"' in html
    assert 'value="person_desc"' in html
    assert 'data-sort-key="date"' in html
    assert 'data-label="Rechnungsnr."' in html
    assert 'data-label="Name"' in html
    assert 'data-label="Rechnungsdatum"' in html
    assert 'data-sort-key="firstname"' in html
    assert 'data-sort-key="lastname"' in html
    assert "#invoiceTable thead th{ vertical-align:top; }" in html
    assert "#invoiceTable thead th > span," in html
    assert '<span class="invoice-first-name">Max</span>' in html
    assert '<span class="invoice-last-name">Muster</span>' in html
    assert ".invoice-zone-d{ width:190px; min-width:180px; max-width:200px; }" in html
    assert "invoice-actions .payment-reminder-open{ justify-content:center; white-space:nowrap; }" in html
    assert 'title="Zahlungserinnerung senden ·' in html
    assert 'id="paymentReminderCcPerson"' in html
    assert 'id="paymentReminderCcResults"' in html
    assert 'id="paymentReminderCc"' in html
    assert 'id="paymentReminderAttachmentName"' in html
    assert 'class="invoice-section-label mb-2">Anlagen</div>' in html
    assert 'class="modal-dialog modal-lg modal-dialog-scrollable payment-reminder-dialog"' in html
    assert '.payment-reminder-dialog{ height:88vh; max-height:88vh; }' in html
    assert '#paymentReminderForm .modal-body{ flex:1 1 auto; min-height:0; overflow-y:auto; }' in html
    assert 'reminderAttachmentName.textContent = attachmentFilename;' in html
    assert 'reminderAttachmentName.title = attachmentFilename;' in html
    assert '/billing/payment-reminder/persons/search?q=' in html
    assert '<i class="bi bi-send"></i> Senden' in html
    assert '<span class="payment-reminder-button-label">Erinnerung senden</span>' in html
    assert '<span class="payment-reminder-button-label">Weitere Erinnerung senden</span>' in html
    assert "Offener Betrag" in html
    assert "66,00 €" in html
    assert "Offen seit 1 Tagen" in html
    assert "invoice-age-warning" in html
    assert "Offen seit 18 Tagen" in html
    assert "invoice-age-danger" in html
    assert "Offen seit 45 Tagen" in html
    assert "invoice-age-critical" in html
    assert "Rechnung versendet" in html
    assert "12.10.2026 09:00" in html
    assert "SMTP Status" in html
    assert "SMTP ok" in html
    assert "Eingang unbestätigt" in html
    assert "2 Erinnerungen versendet" in html
    assert "1 Erinnerung versendet" in html
    assert "Keine Erinnerung versendet" in html
    assert 'data-sent-at="24.11.2026 08:15"' in html
    assert 'data-sent-at="26.11.2026 23:47"' in html
    assert 'data-sent-at="20.11.2026 18:45"' not in html
    assert "max@example.de" in html
    assert "schatzmeister@verein.de" in html
    assert "verein@dessau-fsv.de" in html
    assert "20.11.2026 18:45 | An: alt@example.de | CC: alt-cc@example.de" in html
    assert "Message-ID: last-message@example.de" in html
    assert "Ausgelöst durch: Schatzmeister" in html
    assert "Weitere Erinnerung senden" in html
    assert "Zahlungserinnerungen: 0" not in html

    client = reminder_ui_app.test_client()

    def invoice_numbers(sort_mode):
        sorted_html = client.get(f"/billing/invoices?sort={sort_mode}").get_data(as_text=True)
        return [int(value) for value in re.findall(r'data-inv-no="(\d+)"', sorted_html)]

    firstname_asc = invoice_numbers("firstname_asc")
    firstname_desc = invoice_numbers("firstname_desc")
    lastname_asc = invoice_numbers("lastname_asc")
    lastname_desc = invoice_numbers("lastname_desc")

    assert set(firstname_asc) == {45, 46, 47, 48, 49}
    assert firstname_asc[0] == 48 and firstname_asc[-1] == 49
    assert firstname_desc[0] == 49 and firstname_desc[-1] == 48
    assert lastname_asc[0] == 49 and lastname_asc[-1] == 48
    assert lastname_desc[0] == 48 and lastname_desc[-1] == 49
    assert invoice_numbers("inv_desc") == [49, 48, 47, 46, 45]
