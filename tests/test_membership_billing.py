from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from decimal import Decimal
import re
import smtplib
import socket

import pytest


@pytest.fixture()
def billing_app(tmp_path, monkeypatch):
    def blocked(*_args, **_kwargs):
        raise AssertionError("Network and SMTP are disabled")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    monkeypatch.setattr(socket.socket, "sendto", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    monkeypatch.setattr(socket, "gethostbyname", blocked)
    monkeypatch.setattr(socket, "gethostbyname_ex", blocked)
    monkeypatch.setattr(socket, "gethostbyaddr", blocked)
    monkeypatch.setattr(socket, "getnameinfo", blocked)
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
    from app.models.billing_config import BillingConfig, BillingPrice, BillingPricePeriod
    from app.models.person import Person

    monkeypatch.setattr(upgrade_review, "database_candidates", lambda *_: [])
    app = create_app()
    app.config["TESTING"] = True
    with app.app_context():
        period = BillingPricePeriod.query.one()
        period.valid_from = date(2026, 1, 1)
        period.valid_to = None
        period.membership_fee_normal = Decimal("150")
        period.membership_fee_reduced = Decimal("60")
        if not BillingPrice.query.filter_by(period_id=period.id).first():
            db.session.add(BillingPrice(
                period_id=period.id, status_code="Gast", height_m=4000, price_eur=Decimal("42")
            ))
        db.session.add(BillingConfig(
            company_name="Testverein", street="Testweg 1", zip_code="12345", city="Teststadt",
            payment_methods_text="Normale Zahlung", payment_terms="Normale Bedingungen",
            iban="DE89370400440532013000", bic="COBADEFFXXX",
        ))
        db.session.add_all([
            Person(first_name="Max", last_name="Normal", phone="12345", weight_kg=70,
                   is_member=True, membership_type="normal", membership_since=date(2027, 4, 1)),
            Person(first_name="Erika", last_name="Reduziert", phone="12345", weight_kg=70,
                   is_member=True, membership_type="reduced", membership_since=date(2027, 1, 1)),
        ])
        db.session.commit()
        ids = [person.id for person in Person.query.filter(Person.first_name.in_(["Max", "Erika"])).order_by(Person.id)]
    yield app, ids
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def _client(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    return client


def _create(client, year, ids, vat="0"):
    return client.post("/billing/membership/create", data={
        "year": str(year), "person_id": [str(value) for value in ids], "vat_rate": vat,
    }, follow_redirects=True)


def _save_invoice(client, invoice_id):
    return client.post(f"/billing/invoice/{invoice_id}/save", data={"payment_method": ""})


def test_billing_overview_places_membership_card_last(billing_app):
    app, _ = billing_app
    html = _client(app).get("/billing/overview").get_data(as_text=True)
    assert html.index("Manuelle Rechnung") < html.index("Mitgliedsbeiträge")


def test_membership_year_result_and_period_error_are_visible(billing_app):
    from app import db
    from app.models.billing_config import BillingPricePeriod

    app, _ = billing_app
    client = _client(app)
    response = client.get("/billing/membership?year=2027")
    html = response.get_data(as_text=True)
    assert "Ergebnisse für Beitragsjahr 2027" in html
    assert "2 Mitglieder gefunden" in html

    with app.app_context():
        period = BillingPricePeriod.query.one()
        period.valid_to = date.today() - timedelta(days=1)
        db.session.commit()
    html = client.get("/billing/membership?year=2027").get_data(as_text=True)
    assert "Keine geeignete Preisperiode für 2027 vorhanden" in html
    assert "keine aktuell gültige Preisperiode" in html


def test_membership_year_without_members_shows_empty_result(billing_app):
    from app import db
    from app.models.person import Person

    app, _ = billing_app
    with app.app_context():
        for person in Person.query.all():
            person.is_member = False
        db.session.commit()
    html = _client(app).get("/billing/membership?year=2027").get_data(as_text=True)
    assert "Ergebnisse für Beitragsjahr 2027" in html
    assert "0 Mitglieder gefunden." in html
    assert "Keine Mitglieder für das Beitragsjahr 2027 gefunden." in html


def test_membership_incomplete_data_explains_disabled_selection(billing_app):
    from app import db
    from app.models.person import Person

    app, ids = billing_app
    with app.app_context():
        db.session.get(Person, ids[0]).membership_since = None
        db.session.commit()
    html = _client(app).get("/billing/membership?year=2027").get_data(as_text=True)
    assert "Das Eintrittsdatum fehlt oder ist ungültig." in html
    assert 'title="Das Eintrittsdatum fehlt oder ist ungültig."' in html


def test_future_membership_is_not_listed_or_billable_for_previous_year(billing_app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.person import Person

    app, ids = billing_app
    client = _client(app)
    with app.app_context():
        person = db.session.get(Person, ids[1])
        person.membership_since = date(2027, 1, 1)
        db.session.commit()

    html = client.get("/billing/membership?year=2026").get_data(as_text=True)
    assert "Erika Reduziert" not in html
    assert "0 Mitglieder gefunden." in html

    response = client.post("/billing/membership/create", data={
        "year": "2026", "person_id": str(ids[1]), "vat_rate": "0",
    }, follow_redirects=True)
    assert "Eintritt liegt nach dem Beitragsjahr." in response.get_data(as_text=True)
    with app.app_context():
        assert Invoice.query.filter_by(
            person_id=ids[1], document_type="membership", membership_year=2026
        ).count() == 0


def test_overlapping_price_periods_use_existing_latest_matrix_rule(billing_app):
    from app import db
    from app.models.billing_config import BillingPrice, BillingPricePeriod

    app, ids = billing_app
    with app.app_context():
        newer = BillingPricePeriod(
            name="Later test period",
            valid_from=date(2026, 8, 1),
            membership_fee_normal=Decimal("180"),
            membership_fee_reduced=Decimal("72"),
        )
        db.session.add(newer)
        db.session.flush()
        db.session.add(BillingPrice(
            period_id=newer.id, status_code="Gast", height_m=4000, price_eur=Decimal("45")
        ))
        db.session.commit()

    html = _client(app).get("/billing/membership?year=2027").get_data(as_text=True)
    assert "Aktuelle Preisperiode: Later test period" in html
    assert "9/12" in html
    assert "12/12" in html
    assert "135,00 €" in html
    assert "72,00 €" in html


def test_missing_membership_fee_disables_selection_with_specific_reason(billing_app):
    from app import db
    from app.models.billing_config import BillingPricePeriod

    app, _ = billing_app
    with app.app_context():
        period = BillingPricePeriod.query.one()
        period.membership_fee_normal = None
        db.session.commit()

    html = _client(app).get("/billing/membership?year=2027").get_data(as_text=True)
    assert "Der Mitgliedsbeitrag ist für diese Preisperiode nicht eingerichtet." in html
    assert 'title="Der Mitgliedsbeitrag ist für diese Preisperiode nicht eingerichtet."' in html


def test_membership_checkboxes_stay_selectable_for_unsent_invoices(billing_app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.person import Person

    app, ids = billing_app
    client = _client(app)
    _create(client, 2027, ids)
    with app.app_context():
        email_invoice_id = Invoice.query.filter_by(person_id=ids[1], document_type="membership").one().id
    _save_invoice(client, email_invoice_id)
    with app.app_context():
        db.session.get(Person, ids[1]).email = None
        db.session.commit()
    html = client.get("/billing/membership?year=2027").get_data(as_text=True)
    # Finale, noch nicht versendete Rechnung: Checkbox sollte deaktiviert sein
    # Eine finale Rechnung kann nicht mehr bearbeitet werden, unabhängig vom Versandstatus.
    assert "Für dieses Beitragsjahr ist bereits eine Beitragsrechnung vorhanden." not in html
    assert "Rechnung bereits gespeichert." in html
    assert _form_values(html, "person_id") == [str(ids[0])]  # Nur Person 1 ist noch auswählbar


def test_preview_batch_duplicate_cancel_and_recreate(billing_app):
    from app import db
    from app.models.invoice import Invoice

    app, ids = billing_app
    client = _client(app)
    with app.app_context():
        old_draft = Invoice(person_id=ids[0], stage="draft", total_amount=Decimal("3"))
        db.session.add(old_draft)
        db.session.commit()
        draft_id = old_draft.id
    html = client.get("/billing/membership?year=2027").get_data(as_text=True)
    assert "112,50" in html and "60,00" in html
    with app.app_context():
        assert Invoice.query.filter_by(document_type="membership").count() == 0

    response = _create(client, 2027, ids)
    assert "Entwurf für Beitragsrechnung 2027" in response.get_data(as_text=True)
    with app.app_context():
        invoices = Invoice.query.filter_by(document_type="membership", membership_year=2027).order_by(Invoice.person_id).all()
        assert len(invoices) == 2
        assert [(invoice.total_amount, invoice.membership_months) for invoice in invoices] == [
            (Decimal("112.50"), 9), (Decimal("60.00"), 12)
        ]
        assert all(invoice.stage == "draft" and invoice.seq_number is None for invoice in invoices)
        assert invoices[0].items[0].price_source_eur == Decimal("150")
        assert db.session.get(Invoice, draft_id) is not None
        invoice_ids = [invoice.id for invoice in invoices]
        first_id = invoice_ids[0]
    detail = client.get(f"/billing/invoice/{invoices[0].id}").get_data(as_text=True)
    assert "Rechnungsentwurf" in detail
    assert "Drucken / PDF erstellen" in detail
    assert "Manuelle Position hinzufügen" not in detail
    for invoice_id in invoice_ids:
        _save_invoice(client, invoice_id)
    with app.app_context():
        invoices = [db.session.get(Invoice, invoice_id) for invoice_id in invoice_ids]
        assert all(invoice.stage == "final" and invoice.seq_number for invoice in invoices)
    _create(client, 2027, ids)
    _create(client, 2028, [ids[0]])
    with app.app_context():
        assert Invoice.query.filter_by(document_type="membership", membership_year=2027).count() == 2
        assert Invoice.query.filter_by(document_type="membership", membership_year=2028).count() == 1
    assert client.post(f"/billing/invoice/{first_id}/soft_delete").status_code == 302
    _create(client, 2027, [ids[0]])
    with app.app_context():
        assert Invoice.query.filter_by(
            person_id=ids[0], document_type="membership", membership_year=2027, is_deleted=False
        ).count() == 1
        replacement = Invoice.query.filter_by(
            person_id=ids[0], document_type="membership", membership_year=2027, is_deleted=False
        ).one()
        replacement_id = replacement.id
    assert client.post(f"/billing/invoice/{replacement_id}/hard_delete").status_code == 302
    _create(client, 2027, [ids[0]])
    with app.app_context():
        assert Invoice.query.filter_by(
            person_id=ids[0], document_type="membership", membership_year=2027, is_deleted=False
        ).count() == 1


def test_membership_draft_discard_returns_to_selected_year(billing_app):
    from app import db
    from app.models.billing_config import BillingConfig
    from app.models.invoice import Invoice
    from app.routes.billing import _invoice_display_number_for_detail
    from app.services.billing_service import BillingService

    app, ids = billing_app
    client = _client(app)
    _create(client, 2027, [ids[0]])
    with app.app_context():
        invoice = Invoice.query.filter_by(
            person_id=ids[0], document_type="membership", membership_year=2027
        ).one()
        invoice_id = invoice.id
        display_number = _invoice_display_number_for_detail(invoice)
        assert invoice.stage == "draft"

    detail = client.get(f"/billing/invoice/{display_number}").get_data(as_text=True)
    assert "Rechnungsentwurf" in detail
    assert "Drucken / PDF erstellen" in detail
    with app.test_request_context("/billing/"):
        invoice = db.session.get(Invoice, invoice_id)
        pdf = BillingService.render_invoice_pdf(
            invoice, billing_config=BillingConfig.query.first()
        )
    assert pdf.startswith(b"%PDF-")

    response = client.post(f"/billing/invoice/{invoice_id}/discard")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/billing/membership?year=2027")
    with app.app_context():
        assert db.session.get(Invoice, invoice_id) is None


def test_saved_membership_invoice_uses_normal_invoice_list(billing_app):
    from app.models.invoice import Invoice

    app, ids = billing_app
    client = _client(app)
    _create(client, 2027, [ids[0]])
    with app.app_context():
        invoice_id = Invoice.query.filter_by(
            person_id=ids[0], document_type="membership", membership_year=2027
        ).one().id
    draft_list = client.get("/billing/invoices").get_data(as_text=True)
    assert "Beitragsrechnung 2027" not in draft_list

    _save_invoice(client, invoice_id)
    html = client.get("/billing/invoices").get_data(as_text=True)
    assert "Beitragsrechnung 2027 #" in html
    assert "Beitragsjahr 2027" in html
    assert "Max Normal" in html
    assert "Offen seit" in html
    assert "Noch nicht versendet" in html
    assert "Details / PDF" in html

    filtered = client.get("/billing/invoices?text=Beitragsrechnung+2027").get_data(as_text=True)
    assert "Beitragsrechnung 2027 #" in filtered


def test_membership_history_groups_existing_invoices_by_year(billing_app):
    from app.models.invoice import Invoice

    app, ids = billing_app
    client = _client(app)
    _create(client, 2027, [ids[0]])
    _create(client, 2028, [ids[0]])
    with app.app_context():
        invoice_2028_id = Invoice.query.filter_by(
            person_id=ids[0], document_type="membership", membership_year=2028
        ).one().id
    _save_invoice(client, invoice_2028_id)

    html = client.get("/billing/membership?year=2027").get_data(as_text=True)
    assert 'id="membershipYear2027"' in html
    assert 'id="membershipYear2028"' in html
    # Einheitliches Label: <Rechnungsjahr>-Beitragsrechnung <Beitragsjahr> #<Nummer>
    assert re.search(r"\d{4}-Beitragsrechnung \d{4} #\d+", html)
    assert "Noch nicht versendet" in html
    assert "Entwurf" in html
    assert 'data-bs-toggle="collapse"' in html


def test_vat_must_be_explicit_and_concurrent_requests_do_not_duplicate(billing_app):
    from app.models.invoice import Invoice

    app, ids = billing_app
    client = _client(app)
    assert "MwSt-Satz prüfen" in _create(client, 2027, [ids[0]], "").get_data(as_text=True)
    with app.app_context():
        assert Invoice.query.filter_by(document_type="membership").count() == 0

    def send():
        return _create(_client(app), 2027, [ids[0]]).status_code

    with ThreadPoolExecutor(max_workers=2) as executor:
        assert list(executor.map(lambda _: send(), range(2))) == [200, 200]
    with app.app_context():
        assert Invoice.query.filter_by(
            person_id=ids[0], document_type="membership", membership_year=2027, is_deleted=False
        ).count() == 1


def test_other_invoice_creation_and_recalculation_preserve_membership_draft(billing_app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.services.billing_service import BillingService

    app, ids = billing_app
    with app.app_context():
        draft = Invoice(
            person_id=ids[0], stage="draft", document_type="membership", membership_year=2027,
            total_amount=Decimal("40"),
        )
        draft.items.append(InvoiceItem(item_source="manual", description="Beitrag", amount=Decimal("40")))
        db.session.add(draft)
        db.session.commit()
        draft_id = draft.id
        item_id = draft.items[0].id
        invoice = BillingService.create_manual_invoice(
            person_id=ids[0], service_date=date(2027, 1, 1),
            manual_lines=[{
                "description": "Manual", "quantity": Decimal("1"),
                "unit_price_gross": Decimal("10"), "vat_rate": Decimal("0"),
            }],
        )
        assert invoice is not None
        db.session.commit()
        assert db.session.get(Invoice, draft_id) is not None
        assert BillingService.recalculate_invoice(draft_id) is False
        assert db.session.get(Invoice, draft_id).total_amount == Decimal("40")
    client = _client(app)
    response = client.post("/billing/manual/new", data={
        "person_id": str(ids[1]),
        "service_date": "2027-01-01",
        "line_description[]": "Manual",
        "line_quantity[]": "1",
        "line_unit_price_gross[]": "10",
        "line_vat_rate[]": "0",
    })
    assert response.status_code == 302
    response = client.post("/billing/manual/new", data={"draft_invoice_id": str(draft_id)})
    assert response.status_code == 302
    with client.session_transaction() as session:
        assert any(category == "warning" and "nicht" in message and "bearbeitet werden" in message
                   for category, message in session["_flashes"])
    client.post(f"/billing/invoice/{draft_id}/manual_item/add", data={
        "manual_item_description": "Zusatz", "manual_item_quantity": "1",
        "manual_item_unit_price_gross": "10", "manual_item_vat_rate": "0",
    })
    client.post(f"/billing/invoice/{draft_id}/manual_item/{item_id}/delete")
    with app.app_context():
        draft = db.session.get(Invoice, draft_id)
        assert draft is not None and draft.total_amount == Decimal("40")
        assert [(item.id, item.description) for item in draft.items] == [(item_id, "Beitrag")]


def test_membership_pdf_uses_existing_renderer_and_specific_labels(billing_app, monkeypatch):
    from app import db
    from app.models.billing_config import BillingConfig
    from app.models.invoice import Invoice
    from app.services import billing_service
    from app.services.billing_service import BillingService
    from weasyprint import HTML
    from weasyprint.formatting_structure.boxes import TextBox

    app, ids = billing_app
    client = _client(app)
    _create(client, 2027, [ids[0]])
    captured = {}
    original = billing_service.render_template

    def capture(*args, **kwargs):
        rendered = original(*args, **kwargs)
        captured["html"] = rendered
        return rendered

    monkeypatch.setattr(billing_service, "render_template", capture)
    with app.test_request_context("/billing/"):
        invoice = Invoice.query.filter_by(document_type="membership").one()
        invoice.created_at = datetime(2026, 12, 1)
        config = BillingConfig.query.first()
        pdf = BillingService.render_invoice_pdf(invoice, billing_config=config)
    assert pdf.startswith(b"%PDF-")
    document = HTML(string=captured["html"], base_url=app.root_path).render()
    text = " ".join(
        box.text for page in document.pages for box in page._page_box.descendants()
        if isinstance(box, TextBox)
    )
    assert "Mitgliedsbeitragszahler" in text
    assert "2026-Beitragsrechnung 2027" in text
    assert re.search(r"2026-Beitragsrechnung 2027 #\d+", text)
    assert "function" not in text
    # Doppelte Zahlungsinformation entfaellt, die Zahlungsbedingung bleibt
    assert "Zahlung:" not in text
    assert "Überweisung innerhalb von zwei Wochen nach Erhalt" not in text
    assert "Bankverbindung:" in text
    assert "Zahlungsbedingung:" in text
    assert "zwei Wochen nach Erhalt der Beitragsrechnung" in text
    assert "Rechnungsempfänger" not in text
    # Layout nur für Mitgliedsbeitragsrechnungen: prominenter Titel, vereinfachte Tabelle
    assert "MITGLIEDSBEITRAGSBERECHNUNG" in text
    assert "Beitragsjahr 2027" in text
    assert "9/12 Monate" in text
    assert "Mitgliedsbeitrag gesamt" in text
    assert "Summe manuelle Positionen" not in text

    with app.app_context():
        normal = Invoice(person_id=ids[1], stage="final", total_amount=Decimal("10"))
        db.session.add(normal)
        db.session.commit()
        normal_id = normal.id
    normal_html = client.get(f"/billing/invoice/{normal_id}").get_data(as_text=True)
    assert "Rechnungsempfänger" in normal_html
    assert "Mitgliedsbeitragszahler" not in normal_html
    # Normale Rechnungen behalten das Standard-Layout unverändert
    assert "MITGLIEDSBEITRAGSBERECHNUNG" not in normal_html
    assert "membership-items-table" not in normal_html
    assert "Summe manuelle Positionen" in normal_html
    assert "<th>Einheit</th>" in normal_html
    assert "Rechnungsnr. + Springer" in normal_html
    assert "Verwendungszweck wird automatisch übernommen" not in normal_html


def test_membership_pdf_loads_static_stylesheets_and_fits_one_page(billing_app, monkeypatch):
    import logging
    from app.models.billing_config import BillingConfig
    from app.models.invoice import Invoice
    from app.services import billing_service
    from app.services.billing_service import BillingService
    from weasyprint import HTML

    app, ids = billing_app
    client = _client(app)
    _create(client, 2027, [ids[0]])
    pages = {}
    captured = {}
    original_write_pdf = HTML.write_pdf
    original_render = billing_service.render_template

    def spy_write_pdf(self, *args, **kwargs):
        pages["count"] = len(self.render(presentational_hints=True).pages)
        return original_write_pdf(self, *args, **kwargs)

    def capture(*args, **kwargs):
        rendered = original_render(*args, **kwargs)
        captured["html"] = rendered
        return rendered

    class _Collect(logging.Handler):
        def __init__(self):
            super().__init__(level=logging.WARNING)
            self.messages = []

        def emit(self, record):
            self.messages.append(record.getMessage())

    collector = _Collect()
    weasy_logger = logging.getLogger("weasyprint")
    weasy_logger.addHandler(collector)
    monkeypatch.setattr(HTML, "write_pdf", spy_write_pdf)
    monkeypatch.setattr(billing_service, "render_template", capture)
    try:
        # Gleicher Kontext wie der Sammelversand (POST im Billing-Blueprint)
        with app.test_request_context("/billing/membership/send", method="POST"):
            invoice = Invoice.query.filter_by(document_type="membership").one()
            pdf = BillingService.render_invoice_pdf(invoice, billing_config=BillingConfig.query.first())
    finally:
        weasy_logger.removeHandler(collector)
    assert pdf.startswith(b"%PDF-")
    # /static/... (Bootstrap, styles.css) muss aufgeloest werden
    assert not [m for m in collector.messages if "Failed to load stylesheet" in m], collector.messages
    # Die Rechnungsnummer ist eine Zahl und nicht die Context-Processor-Funktion
    assert re.search(r"Beitragsrechnung 2027 #\d+", captured["html"])
    assert "function" not in captured["html"].split("Rechnungsnummer:")[1][:200]
    # Mitgliedsbeitragsrechnungen haben wenig Inhalt und bleiben auf einer Seite
    assert pages["count"] == 1


def test_pdf_static_url_fetcher_blocks_paths_outside_static(billing_app, monkeypatch, caplog):
    import logging
    from app.models.billing_config import BillingConfig
    from app.models.invoice import Invoice
    from app.services.billing_service import BillingService
    from weasyprint import HTML

    app, ids = billing_app
    client = _client(app)
    _create(client, 2027, [ids[0]])
    original_init = HTML.__init__
    captured = {}

    def spy_init(self, *args, **kwargs):
        captured["fetcher"] = kwargs.get("url_fetcher")
        return original_init(self, *args, **kwargs)

    monkeypatch.setattr(HTML, "__init__", spy_init)
    with app.test_request_context("/billing/membership/send", method="POST"):
        invoice = Invoice.query.filter_by(document_type="membership").one()
        BillingService.render_invoice_pdf(invoice, billing_config=BillingConfig.query.first())
    fetcher = captured["fetcher"]
    assert fetcher is not None
    ok = fetcher("file:///static/pwa/css/styles.css")
    try:
        assert ok.headers.get_content_type() == "text/css"
    finally:
        ok.close()
    with pytest.raises(Exception):
        fetcher("file:///static/../__init__.py")
    with pytest.raises(Exception):
        fetcher("file:///etc/hosts")


def test_membership_invoice_detail_uses_membership_specific_layout(billing_app):
    from app.models.invoice import Invoice

    app, ids = billing_app
    client = _client(app)
    _create(client, 2027, [ids[0]])  # Max Normal, Eintritt 01.04.2027 -> 9/12 Monate, 112,50 €
    with app.app_context():
        invoice = Invoice.query.filter_by(document_type="membership").one()
        display = invoice.id
    html = client.get(f"/billing/invoice/{display}").get_data(as_text=True)
    assert "MITGLIEDSBEITRAGSBERECHNUNG" in html
    assert "Beitragsjahr 2027" in html
    assert "9/12 Monate" in html
    assert "Normal" in html
    assert "membership-items-table" in html
    assert "Mitgliedsbeitrag gesamt" in html
    assert "112,50" in html
    # technische Rechnungsfelder der normalen Tabelle entfallen
    assert "Summe manuelle Positionen" not in html
    assert "<th>Einheit</th>" not in html
    # QR-Hinweistext ohne Sprung-Fachjargon
    assert "Verwendungszweck wird automatisch übernommen" in html
    assert "Rechnungsnr. + Springer" not in html


def test_full_year_membership_hides_redundant_period_column(billing_app):
    from app.models.invoice import Invoice

    app, ids = billing_app
    client = _client(app)
    _create(client, 2027, [ids[1]])  # Erika: Eintritt am 01.01. -> 12/12 Monate
    with app.app_context():
        invoice = Invoice.query.filter_by(document_type="membership").one()
        display = invoice.id

    html = client.get(f"/billing/invoice/{display}").get_data(as_text=True)
    table_start = html.index('<table class="table table-striped align-middle membership-items-table">')
    table_end = html.index("</table>", table_start)
    membership_table = html[table_start:table_end]

    assert "12/12 Monate" in html
    assert "Zeitraum" not in membership_table
    assert "MITGLIEDSBEITRAGSBERECHNUNG" in html


def test_membership_qr_uses_same_single_line_purpose(billing_app, monkeypatch):
    import base64

    from app import db
    from app.models.billing_config import BillingConfig
    from app.models.invoice import Invoice
    from app.routes import billing
    from app.services.payment_data_service import build_invoice_payment_purpose, build_payment_context

    app, ids = billing_app
    client = _client(app)
    _create(client, 2027, [ids[0]])
    with app.app_context():
        invoice = Invoice.query.filter_by(document_type="membership").one()
        invoice_id = invoice.id
    _save_invoice(client, invoice_id)
    with app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        invoice.created_at = datetime(2026, 12, 1)
        invoice.person.first_name = "Max\nTest"
        db.session.commit()
        purpose = build_invoice_payment_purpose(invoice)
        context = build_payment_context(
            invoice=invoice, billing_config=BillingConfig.query.first(),
            invoice_number=invoice.seq_number, amount_eur=invoice.total_amount,
        )
        number = invoice.seq_number
        assert purpose == f"2026-Beitragsrechnung 2027 #{number} Max Test Normal"
        assert context["remittance_information"] == purpose
        assert context["epc_payload"].split("\n")[9] == purpose
        assert len(context["epc_payload"].split("\n")) == 11

    captured = {}
    original = billing._make_qr_data_uri

    def capture(payload):
        captured["payload"] = payload
        return original(payload)

    monkeypatch.setattr(billing, "_make_qr_data_uri", capture)
    response = client.get(f"/billing/invoice/{invoice_id}", follow_redirects=True)
    assert response.status_code == 200
    assert captured["payload"].split("\n")[9] == purpose
    image_uri = original(captured["payload"])
    assert image_uri.startswith("data:image/png;base64,")
    assert base64.b64decode(image_uri.split(",", 1)[1]).startswith(b"\x89PNG\r\n\x1a\n")


def test_overlong_qr_purpose_does_not_create_invoice(billing_app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.person import Person

    app, ids = billing_app
    with app.app_context():
        person = db.session.get(Person, ids[0])
        person.first_name = "A" * 50
        person.last_name = "B" * 50
        person.original_name = "C" * 120
        db.session.commit()
    response = _create(_client(app), 2027, [ids[0]])
    assert "länger als 140 Zeichen" in response.get_data(as_text=True)
    with app.app_context():
        assert Invoice.query.filter_by(document_type="membership").count() == 0


def test_email_preview_and_batch_use_existing_mailer_with_pdf(billing_app, monkeypatch):
    from app import db
    from app.models.invoice import Invoice
    from app.models.person import Person
    from app.services.mailer_service import MailerService

    app, ids = billing_app
    client = _client(app)
    with app.app_context():
        db.session.get(Person, ids[0]).email = "first@example.invalid"
        db.session.get(Person, ids[1]).email = "second@example.invalid"
        db.session.commit()
    _create(client, 2027, [ids[0]])
    with app.app_context():
        invoice_id = Invoice.query.filter_by(document_type="membership").one().id
    _save_invoice(client, invoice_id)
    preview = client.get(f"/billing/invoice/{invoice_id}/email/preview").get_json()
    assert preview["subject"] == "Deine Mitgliedsbeitragsrechnung 2027"
    assert "zwei Wochen" in preview["body"]
    assert preview["attachment_filename"].startswith("Rechnung ")
    assert "Beitragsrechnung 2027 #" in preview["attachment_filename"]

    calls = []
    fail_second = {"enabled": True}

    def fake_mail(**kwargs):
        calls.append(kwargs)
        if kwargs["to_email"] == "second@example.invalid" and fail_second["enabled"]:
            raise RuntimeError("Simulierter Versandfehler")
        return {"recipient": kwargs["to_email"], "message_id": "test-message"}

    monkeypatch.setattr(MailerService, "send_invoice_email", fake_mail)
    # Sammelversand arbeitet mit der Mitglieder-Auswahl (person_id), nicht mit Rechnungs-IDs.
    data = {"year": "2027", "vat_rate": "0", "person_id": [str(value) for value in ids]}
    simulation = client.post("/billing/membership/send", data=data, headers={"X-Manifest-Simulation": "1"})
    assert simulation.status_code == 302 and not calls
    response = client.post("/billing/membership/send", data=data, follow_redirects=True)
    assert "Simulierter Versandfehler" in response.get_data(as_text=True)
    assert len(calls) == 2
    assert all(call["pdf_bytes"].startswith(b"%PDF-") for call in calls)
    assert all(call["filename"].startswith("Rechnung ") for call in calls)
    assert all("Beitragsrechnung 2027 #" in call["filename"] for call in calls)
    assert all("Mitgliedsbeitragsrechnung 2027" in call["subject"] for call in calls)
    with app.app_context():
        first = Invoice.query.filter_by(person_id=ids[0], document_type="membership", membership_year=2027).one()
        second = Invoice.query.filter_by(person_id=ids[1], document_type="membership", membership_year=2027).one()
        assert first.email_sent_ok
        assert not second.email_sent_ok and second.email_last_error == "Simulierter Versandfehler"

    fail_second["enabled"] = False
    client.post("/billing/membership/send", data=data, follow_redirects=True)
    # Erneuter Lauf: bereits versendete Rechnung (first) wird nicht erneut verschickt,
    # die fehlgeschlagene (second) wird erneut versucht.
    assert [call["to_email"] for call in calls] == [
        "first@example.invalid", "second@example.invalid", "second@example.invalid"
    ]
    with app.app_context():
        assert Invoice.query.filter_by(person_id=ids[1], document_type="membership", membership_year=2027).one().email_sent_ok
        assert Invoice.query.filter_by(document_type="membership", membership_year=2027).count() == 2


def test_single_email_uses_existing_editable_pipeline(billing_app, monkeypatch):
    from app import db
    from app.models.invoice import Invoice
    from app.models.person import Person
    from app.services.mailer_service import MailerService

    app, ids = billing_app
    client = _client(app)
    with app.app_context():
        db.session.get(Person, ids[0]).email = "single@example.invalid"
        db.session.commit()
    _create(client, 2027, [ids[0]])
    with app.app_context():
        invoice_id = Invoice.query.filter_by(document_type="membership").one().id
    _save_invoice(client, invoice_id)
    preview = client.get(f"/billing/invoice/{invoice_id}/email/preview").get_json()
    sent = []

    def fake_mail(**kwargs):
        sent.append(kwargs)
        return {"recipient": kwargs["to_email"], "message_id": "test-single"}

    monkeypatch.setattr(MailerService, "send_invoice_email", fake_mail)
    response = client.post(f"/billing/invoice/{invoice_id}/email/send", data={
        "recipient": preview["recipient"], "subject": preview["subject"], "body": preview["body"],
    })
    assert response.get_json()["success"]
    assert len(sent) == 1 and sent[0]["pdf_bytes"].startswith(b"%PDF-")
    assert sent[0]["to_email"] == "single@example.invalid"
    with app.app_context():
        assert db.session.get(Invoice, invoice_id).email_sent_ok


def _form_values(html, name):
    import re
    values = []
    for tag in re.findall(r"<input[^>]*>", html):
        if f'name="{name}"' in tag and " disabled" not in tag:
            match = re.search(r'value="([^"]*)"', tag)
            values.append(match.group(1) if match else "")
    return values


def test_vat_default_is_zero_editable_and_remembers_last_value(billing_app):
    app, ids = billing_app
    client = _client(app)
    html = client.get("/billing/membership?year=2027").get_data(as_text=True)
    assert 'name="vat_rate"' in html and 'value="0"' in html
    assert 'readonly' not in html.split('name="vat_rate"')[1].split(">")[0]
    _create(client, 2027, [ids[0]], vat="7")
    html = client.get("/billing/membership?year=2027").get_data(as_text=True)
    assert 'name="vat_rate" type="number" min="0" max="100" step="0.01" required value="7"' in html
    _create(client, 2027, [ids[1]], vat="")
    html = client.get("/billing/membership?year=2027").get_data(as_text=True)
    assert 'required value="7"' in html


def test_bulk_selection_controls_only_cover_selectable_rows(billing_app):
    app, ids = billing_app
    client = _client(app)
    _create(client, 2027, [ids[0]])
    html = client.get("/billing/membership?year=2027").get_data(as_text=True)
    assert 'id="selectAllMembers"' in html and "Alle auswählbaren markieren" in html
    assert 'id="clearAllMembers"' in html and "Alle auswählen aufheben" in html
    assert 'id="selectedMemberCount"' in html and "Gesamtbetrag" in html
    # Entwurf vorhanden, aber noch nicht versendet: Zeile bleibt für „Speichern & versenden“ auswählbar.
    assert _form_values(html, "person_id") == [str(ids[0]), str(ids[1])]
    assert 'data-amount="60.00"' in html
    assert "input.member-select" in html and "if (!box.disabled)" in html
    # Es gibt nur noch ein gemeinsames Formular mit einer Checkbox-Liste.
    assert 'id="membershipForm"' in html
    assert 'name="invoice_id"' not in html
    assert "saveAndSendBtn" in html


def _summary(html):
    import re
    ids = ("summaryTotal", "summarySelectable", "summaryLocked", "summarySum")
    return [re.search(rf'id="{i}">([^<]*)<', html).group(1) for i in ids]


def test_summary_numbering_and_total_ignore_locked_rows(billing_app):
    import re
    from app import db
    from app.models.person import Person

    app, ids = billing_app
    client = _client(app)
    html = client.get("/billing/membership?year=2027").get_data(as_text=True)
    assert _summary(html) == ["2", "2", "0", "172,50 €"]
    assert re.findall(r'class="member-nr">(\d+)<', html) == ["1", "2"]
    assert "<th>Nr.</th>" in html
    # Summe entspricht der Summe der Einzelzeilen (data-amount)
    assert sum(Decimal(a) for a in re.findall(r'data-amount="([\d.]+)"', html)) == Decimal("172.50")
    _create(client, 2027, [ids[0]])
    with app.app_context():
        db.session.get(Person, ids[1]).membership_since = None
        db.session.commit()
    html = client.get("/billing/membership?year=2027").get_data(as_text=True)
    # ids[1] ist durch den Datenfehler gesperrt; ids[0] hat einen unversendeten Entwurf
    # und bleibt auswählbar (Speichern & versenden im selben Formular).
    assert _summary(html) == ["2", "1", "1", "112,50 €"]
    assert _form_values(html, "person_id") == [str(ids[0])]
    assert 'id="selectedMemberCount">0<' in html and "summarySum" in html
    assert "Ausgewählt:" in html and "update();" in html


def test_summary_with_empty_list_has_no_error(billing_app):
    from app import db
    from app.models.person import Person

    app, _ = billing_app
    with app.app_context():
        for person in Person.query.all():
            person.is_member = False
        db.session.commit()
    response = _client(app).get("/billing/membership?year=2027")
    assert response.status_code == 200
    assert _summary(response.get_data(as_text=True)) == ["0", "0", "0", "0,00 €"]


def test_draft_has_prominent_action_to_detail_view(billing_app):
    from app.models.invoice import Invoice

    app, ids = billing_app
    client = _client(app)
    _create(client, 2027, [ids[0]])
    with app.app_context():
        invoice_id = Invoice.query.filter_by(document_type="membership").one().id
    html = client.get("/billing/membership?year=2027").get_data(as_text=True)
    assert "Entwurf ansehen" in html and "btn-warning" in html
    assert f"/billing/invoice/{invoice_id}" in html
    assert client.get(f"/billing/invoice/{invoice_id}").status_code == 200
    _save_invoice(client, invoice_id)
    assert "Rechnung ansehen" in client.get("/billing/membership?year=2027").get_data(as_text=True)


def test_send_form_posts_selected_members_and_explains_empty_selection(billing_app, monkeypatch):
    from app import db
    from app.models.invoice import Invoice
    from app.models.person import Person
    from app.services.mailer_service import MailerService

    app, ids = billing_app
    client = _client(app)
    with app.app_context():
        db.session.get(Person, ids[0]).email = "first@example.invalid"
        db.session.get(Person, ids[1]).email = "second@example.invalid"
        db.session.commit()

    # Ein gemeinsames Formular: eine Checkbox-Liste (person_id) für beide Aktionen.
    html = client.get("/billing/membership?year=2027").get_data(as_text=True)
    assert 'id="membershipForm"' in html
    assert _form_values(html, "person_id") == [str(ids[0]), str(ids[1])]
    assert 'name="invoice_id"' not in html
    assert "Ausgewählte Rechnungen speichern und versenden" in html
    assert "Ausgewählte Beitragsrechnungen erstellen (Entwurf)" in html
    empty = client.post("/billing/membership/send", data={"year": "2027", "vat_rate": "0"}, follow_redirects=True)
    assert "Kein Mitglied ausgewählt" in empty.get_data(as_text=True)

    calls = []

    def fake_mail(**kwargs):
        calls.append(kwargs)
        return {"recipient": kwargs["to_email"], "message_id": "test"}

    monkeypatch.setattr(MailerService, "send_invoice_email", fake_mail)
    # Ein Request aus der Mitglieder-Auswahl: erzeugt, finalisiert und versendet direkt.
    client.post("/billing/membership/send", data={
        "year": "2027", "vat_rate": "0", "person_id": [str(ids[0])],
    })
    assert [call["to_email"] for call in calls] == ["first@example.invalid"]
    with app.app_context():
        invoices = Invoice.query.filter_by(document_type="membership", membership_year=2027).all()
        assert len(invoices) == 1
        assert invoices[0].person_id == ids[0]
        assert invoices[0].stage == "final" and invoices[0].seq_number
        assert invoices[0].email_sent_ok


def _mock_mail(monkeypatch, fail_for=()):
    from app.services.mailer_service import MailerService

    calls = []

    def fake_mail(**kwargs):
        calls.append(kwargs)
        if kwargs["to_email"] in fail_for:
            raise RuntimeError("Simulierter Versandfehler")
        return {"recipient": kwargs["to_email"], "message_id": "test"}

    monkeypatch.setattr(MailerService, "send_invoice_email", fake_mail)
    return calls


def test_save_and_send_creates_finalizes_sends_and_lists_in_one_request(billing_app, monkeypatch):
    from app import db
    from app.models.invoice import Invoice
    from app.models.person import Person

    app, ids = billing_app
    client = _client(app)
    with app.app_context():
        db.session.get(Person, ids[0]).email = "first@example.invalid"
        db.session.get(Person, ids[1]).email = "second@example.invalid"
        db.session.commit()
    calls = _mock_mail(monkeypatch)
    # Ein einziger Request aus der Mitglieder-Auswahl: erzeugen + finalisieren + versenden.
    response = client.post("/billing/membership/send", data={
        "year": "2027", "vat_rate": "0", "person_id": [str(value) for value in ids],
    }, follow_redirects=True)
    html = response.get_data(as_text=True)
    assert "2 gespeichert und versendet, 0 gespeichert, aber nicht versendet, 0 Fehler." in html
    assert len(calls) == 2 and all(c["pdf_bytes"].startswith(b"%PDF-") for c in calls)
    with app.app_context():
        invoices = [Invoice.query.filter_by(person_id=i, document_type="membership", membership_year=2027).one() for i in ids]
        assert all(i.stage == "final" and i.email_sent_ok and i.email_last_recipient for i in invoices)
        numbers = sorted(i.seq_number for i in invoices)
        assert all(numbers) and numbers[0] != numbers[1]
    # Normale Rechnungsübersicht und Historie
    listing = client.get("/billing/invoices?year=2027").get_data(as_text=True)
    assert f"/billing/invoice/{numbers[0]}" in listing or str(numbers[0]) in listing
    history = client.get("/billing/membership?year=2027").get_data(as_text=True)
    assert "Versendet" in history and f"#{numbers[0]}" in history


def test_save_and_send_missing_email_and_partial_failure(billing_app, monkeypatch):
    from app import db
    from app.models.invoice import Invoice
    from app.models.person import Person

    app, ids = billing_app
    client = _client(app)
    with app.app_context():
        db.session.get(Person, ids[0]).email = "fail@example.invalid"
        db.session.get(Person, ids[1]).email = None
        extra = Person(first_name="Zora", last_name="Zusatz", phone="12345", weight_kg=70, is_member=True,
                       membership_type="normal", membership_since=date(2027, 1, 1), email="ok@example.invalid")
        db.session.add(extra)
        db.session.commit()
        ids = ids + [extra.id]
    calls = _mock_mail(monkeypatch, fail_for=("fail@example.invalid",))
    response = client.post("/billing/membership/send", data={
        "year": "2027", "vat_rate": "0", "person_id": [str(value) for value in ids],
    }, follow_redirects=True)
    html = response.get_data(as_text=True)
    assert "1 gespeichert und versendet, 2 gespeichert, aber nicht versendet, 0 Fehler." in html
    assert "E-Mail-Adresse fehlt" in html and "Simulierter Versandfehler" in html
    assert [c["to_email"] for c in calls] == ["fail@example.invalid", "ok@example.invalid"]
    with app.app_context():
        invoices = [Invoice.query.filter_by(person_id=i, document_type="membership", membership_year=2027).one() for i in ids]
        assert all(i.stage == "final" for i in invoices)
        assert sorted(i.email_sent_ok for i in invoices) == [False, False, True]


def test_save_and_send_never_creates_duplicates_for_already_sent(billing_app, monkeypatch):
    from app import db
    from app.models.invoice import Invoice
    from app.models.person import Person

    app, ids = billing_app
    client = _client(app)
    with app.app_context():
        db.session.get(Person, ids[0]).email = "first@example.invalid"
        db.session.commit()
    calls = _mock_mail(monkeypatch)
    data = {"year": "2027", "vat_rate": "0", "person_id": [str(ids[0])]}
    client.post("/billing/membership/send", data=data, follow_redirects=True)
    with app.app_context():
        assert Invoice.query.filter_by(person_id=ids[0], document_type="membership", membership_year=2027).count() == 1

    # Erneutes Absenden derselben Auswahl: keine neue Rechnung, kein erneuter Versand.
    html = client.post("/billing/membership/send", data=data, follow_redirects=True).get_data(as_text=True)
    assert "0 gespeichert und versendet, 0 gespeichert, aber nicht versendet, 1 Fehler." in html
    assert "bereits versendet" in html
    assert len(calls) == 1
    with app.app_context():
        assert Invoice.query.filter_by(person_id=ids[0], document_type="membership", membership_year=2027).count() == 1

    # Unbekanntes Mitglied: Fehlermeldung, ohne andere Verarbeitungen zu beeinflussen.
    html = client.post("/billing/membership/send", data={
        "year": "2027", "vat_rate": "0", "person_id": ["999999"],
    }, follow_redirects=True).get_data(as_text=True)
    assert "0 gespeichert und versendet, 0 gespeichert, aber nicht versendet, 1 Fehler." in html
    assert "Mitglied nicht gefunden oder archiviert." in html
    assert len(calls) == 1


def test_save_and_send_25_members_end_to_end(billing_app, monkeypatch):
    """Jahreslauf: 25 Mitglieder in einem Request auswaehlen, erzeugen, nummerieren, speichern, PDF, Mail."""
    from app import db
    from app.models.invoice import Invoice
    from app.models.person import Person

    app, _ = billing_app
    client = _client(app)
    with app.app_context():
        people = []
        for n in range(25):
            p = Person(first_name=f"Mitglied{n:02d}", last_name="Test", phone="1", weight_kg=70,
                       is_member=True, membership_type="normal", membership_since=date(2027, 1, 1),
                       email=f"member{n:02d}@example.invalid")
            db.session.add(p)
            people.append(p)
        people[23].email = None          # keine E-Mail-Adresse
        people[24].email = "member24@example.invalid"
        people[24].membership_since = None  # Datenfehler -> Beitrag nicht berechenbar
        db.session.commit()
        person_ids = [p.id for p in people]

    calls = _mock_mail(monkeypatch, fail_for=("member22@example.invalid",))
    data = {"year": "2027", "vat_rate": "0", "person_id": [str(v) for v in person_ids]}
    response = client.post("/billing/membership/send", data=data, follow_redirects=True)
    html = response.get_data(as_text=True)
    assert "22 gespeichert und versendet, 2 gespeichert, aber nicht versendet, 1 Fehler." in html
    # 22 erfolgreiche Mails + 1 fehlgeschlagener Versuch; member23/member24 ohne Mailversand.
    assert len(calls) == 23
    assert all(c["pdf_bytes"].startswith(b"%PDF-") for c in calls)
    assert all(c["filename"].startswith("Rechnung ") for c in calls)
    assert all("Beitragsrechnung 2027 #" in c["filename"] for c in calls)
    assert all("Mitgliedsbeitragsrechnung 2027" in c["subject"] for c in calls)

    with app.app_context():
        invoices = Invoice.query.filter_by(document_type="membership", membership_year=2027, is_deleted=False).all()
        assert len(invoices) == 24  # member24 (Datenfehler) erzeugt keinen Beleg
        assert all(i.stage == "final" for i in invoices)
        assert sum(1 for i in invoices if i.email_sent_ok) == 22
        numbers = sorted(i.seq_number for i in invoices)
        assert all(numbers) and len(set(numbers)) == len(numbers)
        assert all(i.items and i.items[0].description.startswith("Mitgliedsbeitrag 2027") for i in invoices)

    # Sichtbar unter /billing/invoices und in der Historie unter /billing/membership
    listing = client.get("/billing/invoices?year=2027").get_data(as_text=True)
    assert "Beitragsrechnung" in listing
    assert f"/billing/invoice/{numbers[0]}" in listing or str(numbers[0]) in listing
    history = client.get("/billing/membership?year=2027").get_data(as_text=True)
    assert len(re.findall(r"\d{4}-Beitragsrechnung 2027 #\d+", history)) >= 24
    assert "Versendet" in history

    # Erneuter Lauf derselben Auswahl: keine Duplikate; bereits versendete werden uebersprungen,
    # der fehlgeschlagene Versand (member22) wird erneut versucht, member23 hat keine Adresse.
    calls_before = len(calls)
    client.post("/billing/membership/send", data=data, follow_redirects=True)
    assert len(calls) == calls_before + 1
    assert calls[-1]["to_email"] == "member22@example.invalid"
    with app.app_context():
        assert Invoice.query.filter_by(document_type="membership", membership_year=2027, is_deleted=False).count() == 24
