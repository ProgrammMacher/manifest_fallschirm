from datetime import date
from decimal import Decimal
from html.parser import HTMLParser

import pytest


class JumpTableParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_table = False
        self.rows = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "table" and "invoice-jump-table" in attrs.get("class", "").split():
            self.in_table = True
        elif self.in_table and tag == "tr":
            self.row = []
            self.rows.append(self.row)
        elif self.in_table and tag in ("th", "td"):
            self.cell = {"text": "", "colspan": int(attrs.get("colspan", 1)), "breaks": 0}
            self.row.append(self.cell)
        elif self.in_table and tag == "br" and self.cell is not None:
            self.cell["breaks"] += 1

    def handle_data(self, data):
        if self.in_table and self.cell is not None:
            self.cell["text"] += data

    def handle_endtag(self, tag):
        if self.in_table and tag in ("th", "td"):
            self.cell = None
        elif self.in_table and tag == "table":
            self.in_table = False


@pytest.fixture()
def app_with_temp_invoice_db(tmp_path, monkeypatch):
    runtime_home = tmp_path / "runtime"
    runtime_home.mkdir(parents=True, exist_ok=True)
    db_file = runtime_home / "manifest_test.db"

    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime_home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(db_file))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime_home / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")

    from app import create_app, db
    from app.models.billing_config import BillingConfig
    from app.models.invoice import Invoice
    from app.models.person import Person

    app = create_app()
    app.config.update(TESTING=True)

    with app.app_context():
        person = Person(
            first_name="Test",
            last_name="PDF",
            phone="0123456789",
            weight_kg=80,
            sepa_enabled=True,
            iban="DE89370400440532013000",
            account_holder="Test PDF",
            sepa_mandate_date=date(2026, 9, 30),
        )
        cfg = BillingConfig(
            company_name="Test GmbH",
            street="Teststraße 1",
            zip_code="12345",
            city="Teststadt",
        )
        db.session.add_all([person, cfg])
        db.session.flush()

        invoice = Invoice(
            person_id=person.id,
            stage="final",
            seq_number=1,
            payment_state="sepa_pending",
            payment_method="sepa",
            total_amount=Decimal("100.00"),
        )
        db.session.add(invoice)
        db.session.commit()
        invoice_id = invoice.id

    yield app, invoice_id

    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


def test_render_invoice_pdf_uses_serializable_payment_state_context(app_with_temp_invoice_db):
    from flask import template_rendered

    from app import db
    from app.models.billing_config import BillingConfig
    from app.models.invoice import Invoice
    from app.services.billing_service import BillingService

    app, invoice_id = app_with_temp_invoice_db
    rendered_context = {}

    def capture_template_context(sender, template, context, **extra):
        if template.name == "billing/invoice_detail.html":
            rendered_context.update(context)

    template_rendered.connect(capture_template_context, app)
    try:
        with app.test_request_context(f"/billing/invoice/{invoice_id}"):
            invoice = db.session.get(Invoice, invoice_id)
            cfg = BillingConfig.query.one()
            assert invoice is not None

            pdf_bytes = BillingService.render_invoice_pdf(
                invoice,
                billing_config=cfg,
                epc_qr_data_uri=None,
                invoice_purpose="Test",
            )
    finally:
        template_rendered.disconnect(capture_template_context, app)

    assert isinstance(pdf_bytes, (bytes, bytearray))
    assert len(pdf_bytes) > 0
    assert rendered_context["invoice_payment_state_code"] == "sepa_pending"
    assert isinstance(rendered_context["invoice_payment_state_label"], str)
    assert callable(rendered_context["invoice_split_payment_label"])
    assert rendered_context["invoice_split_payment_label"](invoice) == "SEPA-Lastschrift"


def test_empty_jump_table_spans_all_columns(app_with_temp_invoice_db):
    app, invoice_id = app_with_temp_invoice_db
    response = app.test_client().get(f"/billing/invoice/{invoice_id}")
    assert response.status_code == 200
    parser = JumpTableParser()
    parser.feed(response.get_data(as_text=True))
    assert parser.rows[1][0]["colspan"] == 11
    assert parser.rows[-1][0]["colspan"] == 8


@pytest.mark.parametrize(
    ("aircraft_type", "registration"),
    [
        ("Cessna 208", "D-TEST"),
        ("X" * 120, "D" * 50),
    ],
)
def test_jump_aircraft_in_detail_and_email_pdf_fits_a4(
    app_with_temp_invoice_db, monkeypatch, aircraft_type, registration
):
    from weasyprint import HTML
    from weasyprint.formatting_structure.boxes import TableCellBox, TextBox

    from app import db
    from app.models.aircraft import Aircraft
    from app.models.billing_config import BillingConfig
    from app.models.flugplatz import Flugplatz
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.services import billing_service
    from app.services.billing_service import BillingService

    app, invoice_id = app_with_temp_invoice_db
    with app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        aircraft = Aircraft(type=aircraft_type, registration=registration, seats=4)
        airfield = Flugplatz(name="Testplatz")
        load = Load(load_number=1, height_m=4000, airfield=airfield, aircraft=aircraft)
        entry = LoadEntry(load=load, person_id=invoice.person_id, height_m=4000, status_code="Gast")
        item = InvoiceItem(
            invoice=invoice,
            load_entry=entry,
            description="Sprung",
            amount=Decimal("50.00"),
            net_amount=Decimal("42.02"),
            vat_amount=Decimal("7.98"),
            vat_rate=Decimal("19.00"),
        )
        db.session.add(item)
        db.session.commit()

    response = app.test_client().get(f"/billing/invoice/{invoice_id}")
    assert response.status_code == 200
    detail_html = response.get_data(as_text=True)
    rendered_html = {}
    original_render_template = billing_service.render_template

    def capture_html(*args, **kwargs):
        html = original_render_template(*args, **kwargs)
        rendered_html["html"] = html
        return html

    monkeypatch.setattr(billing_service, "render_template", capture_html)
    with app.test_request_context(f"/billing/invoice/{invoice_id}"):
        invoice = db.session.get(Invoice, invoice_id)
        pdf = BillingService.render_invoice_pdf(invoice, billing_config=BillingConfig.query.one())

    assert pdf.startswith(b"%PDF-")
    for html in (detail_html, rendered_html["html"]):
        parser = JumpTableParser()
        parser.feed(html)
        assert [cell["text"].strip() for cell in parser.rows[0]][3:6] == [
            "Flugplatz", "Flugzeug", "Sprungart"
        ]
        assert len(parser.rows[1]) == 11
        aircraft_cell = parser.rows[1][4]
        assert aircraft_cell["text"].strip() == aircraft_type + registration
        assert aircraft_cell["breaks"] == 1
        assert parser.rows[-1][0]["colspan"] == 8
        assert [" ".join(cell["text"].split()) for cell in parser.rows[1][-3:]] == [
            "42,02", "7,98 19.00%", "50,00"
        ]

    for html in (detail_html, rendered_html["html"]):
        document = HTML(string=html, base_url=app.root_path).render()
        jump_tables = []
        for page in document.pages:
            assert page.width == pytest.approx(210 / 25.4 * 96)
            assert page.height == pytest.approx(297 / 25.4 * 96)
            for box in page._page_box.descendants():
                if box.element_tag == "table" and box.element is not None:
                    if "invoice-jump-table" in box.element.get("class", "").split():
                        jump_tables.append((page, box))
        assert jump_tables
        aircraft_lines_found = False
        for page, table in jump_tables:
            right_edge = page.width - 15 / 25.4 * 96
            assert table.position_x + table.width <= right_edge + 1
            for cell in table.descendants():
                if isinstance(cell, TableCellBox):
                    assert cell.position_x + cell.border_width() <= right_edge + 1
                    texts = [box for box in cell.descendants() if isinstance(box, TextBox)]
                    for text in texts:
                        assert text.position_x + text.width <= (
                            cell.content_box_x() + cell.width + 1
                        )
                    if aircraft_type == "Cessna 208" and any(
                        text.text == aircraft_type for text in texts
                    ):
                        assert [text.text for text in texts] == [aircraft_type, registration]
                        assert texts[0].position_y < texts[1].position_y
                        aircraft_lines_found = True
        if aircraft_type == "Cessna 208":
            assert aircraft_lines_found
