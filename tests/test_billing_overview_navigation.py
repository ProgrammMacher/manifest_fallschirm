from __future__ import annotations

from datetime import date
from decimal import Decimal
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import quote, urlsplit

import pytest


LABEL = "Zur Abrechnung"
TEMPLATE_DIR = Path(__file__).resolve().parents[1] / "app" / "templates" / "billing"


@pytest.fixture()
def navigation_app(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime / "manifest_test.db"))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")
    monkeypatch.setenv("MANIFEST_ENABLE_MIGRATIONS", "0")

    from app import create_app, db
    from app.helpers import upgrade_review

    monkeypatch.setattr(upgrade_review, "database_candidates", lambda *_args: [])
    app = create_app()
    app.config.update(TESTING=True)

    with app.app_context():
        from app.models.billing_config import BillingConfig, BillingPrice, BillingPricePeriod
        from app.models.invoice import Invoice
        from app.models.person import Person

        period = BillingPricePeriod.query.one()
        period.valid_from = date(2020, 1, 1)
        period.valid_to = None
        period.membership_fee_normal = Decimal("150")
        period.membership_fee_reduced = Decimal("60")
        if not BillingPrice.query.filter_by(period_id=period.id).first():
            db.session.add(BillingPrice(
                period_id=period.id,
                status_code="Gast",
                height_m=4000,
                price_eur=Decimal("42"),
            ))
        if BillingConfig.query.first() is None:
            db.session.add(BillingConfig(
                company_name="Navigationstest",
                street="Testweg 1",
                zip_code="12345",
                city="Teststadt",
            ))
        person = Person(
            first_name="Nav",
            last_name="Test",
            phone="0123456789",
            weight_kg=80,
            is_member=True,
            membership_type="normal",
            membership_since=date(2020, 1, 1),
            is_student=True,
        )
        db.session.add(person)
        db.session.flush()
        invoice = Invoice(
            person_id=person.id,
            stage="final",
            invoice_year=date.today().year,
            seq_number=9001,
            payment_state="sepa_pending",
            payment_method="sepa",
            total_amount=Decimal("100.00"),
        )
        db.session.add(invoice)
        db.session.commit()
        ids = {
            "period_id": period.id,
            "person_id": person.id,
            "invoice_id": invoice.id,
        }

    yield app, ids
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


def _client(app, period_id, *, admin=True):
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = admin
        session["active_pricing_model_id"] = period_id
    return client


class _LinkParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self._link = None
        self._form_depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self._form_depth += 1
        elif tag == "a":
            self._link = {
                "href": attrs.get("href", ""),
                "class": attrs.get("class", ""),
                "text": [],
                "icons": [],
                "in_form": self._form_depth > 0,
            }
        elif tag == "i" and self._link is not None:
            self._link["icons"].append(attrs)

    def handle_data(self, data):
        if self._link is not None:
            self._link["text"].append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self._link is not None:
            self._link["text"] = " ".join("".join(self._link["text"]).split())
            self.links.append(self._link)
            self._link = None
        elif tag == "form":
            self._form_depth -= 1


def _links(response):
    parser = _LinkParser()
    parser.feed(response.get_data(as_text=True))
    return parser.links


def _overview_links(response, *, standard_only=False):
    result = []
    for link in _links(response):
        if urlsplit(link["href"]).path != "/billing/overview":
            continue
        if link["text"] == "Abrechnung":  # Unveraenderte globale Sidebar.
            continue
        if standard_only and link["text"] != LABEL:
            continue
        result.append(link)
    return result


def _assert_standard_link(link, *, label=LABEL, icon="bi-currency-euro", href=None):
    assert link["text"] == label
    if href is not None:
        assert link["href"] == href
    assert not link["in_form"]
    classes = set(link["class"].split())
    assert {
        "btn", "btn-outline-secondary", "d-inline-flex", "align-items-center",
        "gap-2", "text-wrap",
    } <= classes
    assert "btn-secondary" not in classes
    assert any(
        icon in icon_attrs.get("class", "")
        and icon_attrs.get("aria-hidden") == "true"
        for icon_attrs in link["icons"]
    )


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        ("/billing/persons", 1),
        ("/billing/invoices", 2),
        ("/pricing/", 2),
        ("/billing/manual/new", 1),
        ("/billing/courses", 1),
        ("/billing/membership?year=2026", 1),
    ],
)
def test_entry_pages_have_exact_uniform_navigation(navigation_app, path, expected):
    app, ids = navigation_app
    response = _client(app, ids["period_id"]).get(path, follow_redirects=True)
    assert response.status_code == 200

    standard = _overview_links(response, standard_only=True)
    assert len(standard) == expected
    for link in standard:
        _assert_standard_link(link)

    direct = _overview_links(response)
    if path == "/billing/manual/new":
        # Ausdruecklich freigegebene Ausnahme: zusaetzlich unveraendertes "Abbrechen".
        assert len(direct) == 2
        cancel = next(link for link in direct if link["text"] == "Abbrechen")
        assert cancel["in_form"]
        assert "btn-outline-secondary" in cancel["class"]
    else:
        assert len(direct) == expected

    target = _client(app, ids["period_id"]).get(standard[0]["href"])
    assert target.status_code == 200
    assert urlsplit(target.request.path).path == "/billing/overview"


@pytest.mark.parametrize(
    ("path", "filename"),
    [
        ("/billing/persons", "persons_overview.html"),
        ("/billing/manual/new", "manual_invoice_new.html"),
        ("/billing/courses", "course_billing.html"),
        ("/billing/membership?year=2026", "membership.html"),
    ],
)
def test_invoice_overview_link_once_on_submenus(navigation_app, path, filename):
    app, ids = navigation_app
    response = _client(app, ids["period_id"]).get(path, follow_redirects=True)
    assert response.status_code == 200
    matching = [
        link for link in _links(response) if link["text"] == "Zur Rechnungsübersicht"
    ]
    assert len(matching) == 1
    _assert_standard_link(
        matching[0], label="Zur Rechnungsübersicht", icon="bi-receipt",
        href="/billing/invoices",
    )

    source = (TEMPLATE_DIR / filename).read_text(encoding="utf-8")
    wrapper = '<div class="d-flex flex-wrap align-items-center gap-2 mb-3">'
    assert wrapper in source
    start = source.index(wrapper)
    overview_pos = source.index("{{ overview_link() }}", start)
    invoice_pos = source.index("{{ invoice_list_link() }}", start)
    assert start < overview_pos < invoice_pos


def test_no_additional_invoice_overview_macro_on_exceptions():
    for filename in ("invoice_list.html", "index.html"):
        source = (TEMPLATE_DIR / filename).read_text(encoding="utf-8")
        assert "{{ invoice_list_link() }}" not in source


@pytest.mark.parametrize("kind", ["person", "invoice", "cancelled"])
def test_subpages_have_exact_uniform_navigation(navigation_app, kind):
    app, ids = navigation_app
    paths = {
        "person": f"/billing/person/{ids['person_id']}",
        "invoice": f"/billing/invoice/{ids['invoice_id']}",
        "cancelled": "/billing/invoices/cancelled",
    }
    response = _client(app, ids["period_id"]).get(paths[kind], follow_redirects=True)
    assert response.status_code == 200
    expected_overview_links = 2 if kind == "invoice" else 1
    standard = _overview_links(response, standard_only=True)
    assert len(standard) == expected_overview_links
    for link in standard:
        _assert_standard_link(link)
    assert len(_overview_links(response)) == expected_overview_links


def test_existing_context_navigation_and_form_actions_remain(navigation_app):
    app, ids = navigation_app
    client = _client(app, ids["period_id"])

    manual = _links(client.get("/billing/manual/new"))
    assert any(link["text"] == "Zur Rechnungsübersicht" for link in manual)
    assert any(link["text"] == "Abbrechen" for link in manual)

    person = _links(client.get(f"/billing/person/{ids['person_id']}"))
    assert any(link["text"] == "Rechnungen" for link in person)

    cancelled = _links(client.get("/billing/invoices/cancelled"))
    assert any(link["text"] == "Aktive Rechnungen" for link in cancelled)

    detail_response = client.get(
        f"/billing/invoice/{ids['invoice_id']}", follow_redirects=True
    )
    detail = _links(detail_response)
    assert sum(link["text"] == "Zur Personenliste" for link in detail) == 2
    assert sum(link["text"] == "Zur Rechnungsübersicht" for link in detail) == 2

    pricing_html = client.get("/pricing/").get_data(as_text=True)
    assert "Preismatrix speichern" in pricing_html
    membership_html = client.get("/billing/membership?year=2026").get_data(as_text=True)
    assert "Ausgewählte Beitragsrechnungen erstellen (Entwurf)" in membership_html
    assert "Ausgewählte Rechnungen speichern und versenden" in membership_html


def test_return_url_navigation_is_unchanged(navigation_app):
    app, ids = navigation_app
    return_url = "/billing/invoices?period=week&status=open"
    response = _client(app, ids["period_id"]).get(
        f"/billing/invoice/{ids['invoice_id']}?return_url={quote(return_url)}",
        follow_redirects=True,
    )
    assert response.status_code == 200
    links = _links(response)
    matching = [link for link in links if link["href"] == return_url]
    assert len(matching) == 2
    for link in matching:
        _assert_standard_link(
            link, label="Zur Rechnungsübersicht", icon="bi-receipt", href=return_url
        )
    assert len(_overview_links(response, standard_only=True)) == 2


def test_template_cleanup_positions_and_pdf_guard():
    expected_calls = {
        "persons_overview.html": 1,
        "person_billing.html": 1,
        "invoice_list.html": 2,
        "invoice_detail.html": 2,
        "invoice_list_cancelled.html": 1,
        "index.html": 2,
        "manual_invoice_new.html": 1,
        "course_billing.html": 1,
        "membership.html": 1,
    }
    for filename, expected in expected_calls.items():
        source = (TEMPLATE_DIR / filename).read_text(encoding="utf-8")
        assert source.count("{{ overview_link() }}") == expected, filename
        assert '{% from "billing/_navigation.html" import ' in source
        if filename != "manual_invoice_new.html":
            assert "url_for('billing.overview')" not in source, filename

    manual = (TEMPLATE_DIR / "manual_invoice_new.html").read_text(encoding="utf-8")
    assert manual.count("url_for('billing.overview')") == 1
    assert 'class="btn btn-outline-secondary">Abbrechen</a>' in manual

    for filename in (
        "persons_overview.html", "invoice_list.html", "index.html", "membership.html",
    ):
        source = (TEMPLATE_DIR / filename).read_text(encoding="utf-8")
        assert source.index("{{ overview_link() }}") < source.index("<form")
        if expected_calls[filename] == 2:
            assert source.rindex("{{ overview_link() }}") > source.rindex("</form>")

    detail = (TEMPLATE_DIR / "invoice_detail.html").read_text(encoding="utf-8")
    root_start = detail.index('<div id="invoiceDetailRoot"')
    print_pos = detail.index("Drucken / PDF erstellen")
    root_end = detail.index("</div> <!-- /invoiceDetailRoot -->")
    for macro in ("{{ overview_link() }}", "{{ invoice_context_link() }}", "{{ persons_list_link() }}"):
        assert detail.count(macro) == 2
        assert detail.index(macro) < root_start
        assert detail.rindex(macro) > print_pos
        assert detail.rindex(macro) < root_end
    assert "back_button(" not in detail
    assert "Zurück zur Rechnungsübersicht" not in detail
    assert "Zurück zur Personenliste" not in detail
    assert "Zurück zur Abrechnung" not in detail

    persons = (TEMPLATE_DIR / "persons_overview.html").read_text(encoding="utf-8")
    assert "return_url=persons_return_url" in persons
    assert "return_url_hidden(persons_return_url)" in persons
    assert "filters=filters_str|default('')" in persons

    person = (TEMPLATE_DIR / "person_billing.html").read_text(encoding="utf-8")
    assert "{{ persons_list_link() }}" in person
    assert "return_url_hidden(request.args.get('return_url') or url_for('billing.invoice_list'))" in person

    component = (TEMPLATE_DIR / "_navigation.html").read_text(encoding="utf-8")
    assert "<script" not in component
    assert "onclick" not in component
    for expected in (
        "url_for('billing.overview')", "Zur Abrechnung", "Zur Rechnungsübersicht",
        "Zur Personenliste", "bi-currency-euro", "bi-receipt", "bi-people-fill",
        "btn btn-outline-secondary",
    ):
        assert expected in component


def test_navigation_uses_get_without_database_writes(navigation_app):
    app, ids = navigation_app
    client = _client(app, ids["period_id"])
    paths = [
        "/billing/persons",
        "/billing/invoices",
        "/pricing/",
        "/billing/manual/new",
        "/billing/courses",
        "/billing/membership?year=2026",
        f"/billing/person/{ids['person_id']}",
        f"/billing/invoice/{ids['invoice_id']}",
        "/billing/invoices/cancelled",
    ]

    def counts():
        from app.models.billing_config import BillingPrice, BillingPricePeriod
        from app.models.invoice import Invoice
        from app.models.person import Person

        return (
            Person.query.count(),
            Invoice.query.count(),
            BillingPrice.query.count(),
            BillingPricePeriod.query.count(),
        )

    with app.app_context():
        before = counts()
    for path in paths:
        response = client.get(path, follow_redirects=True)
        assert response.status_code == 200, path
        standard = _overview_links(response, standard_only=True)
        assert standard, path
        target = client.get(standard[0]["href"])
        assert target.status_code == 200, path
    with app.app_context():
        assert counts() == before


def test_existing_admin_guards_are_unchanged(navigation_app):
    app, ids = navigation_app
    client = _client(app, ids["period_id"], admin=False)
    for path in ("/pricing/", "/billing/invoices/cancelled"):
        response = client.get(path, follow_redirects=False)
        assert response.status_code == 302
        assert "/admin/login" in response.headers["Location"]


def test_filtered_person_workflow_returns_to_same_list_after_draft_creation(navigation_app):
    app, ids = navigation_app
    from datetime import datetime

    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.invoice import Invoice
    from app.models.load import Load
    from app.models.load_entry import LoadEntry

    with app.app_context():
        field = Flugplatz(name="Navigationstestplatz")
        aircraft = Aircraft(type="Cessna", registration="D-NAV-TEST", seats=4)
        db.session.add_all([field, aircraft])
        db.session.flush()
        load = Load(
            load_number=9002,
            status="completed",
            height_m=4000,
            actual_time=datetime(2026, 6, 1, 9, 0),
            created_at=datetime(2026, 6, 1, 9, 0),
            airfield_id=field.id,
            aircraft_id=aircraft.id,
            pricing_model_id=ids["period_id"],
        )
        entry = LoadEntry(
            load=load,
            person_id=ids["person_id"],
            seat=1,
            status_code="Gast",
            height_m=4000,
            billed=False,
        )
        db.session.add_all([load, entry])
        db.session.commit()

    client = _client(app, ids["period_id"])
    filtered = "/billing/persons?search=Nav&filters=members&sort=count&direction=desc"
    list_response = client.get(filtered)
    assert list_response.status_code == 200
    details = [link for link in _links(list_response) if link["text"] == "Details"]
    assert len(details) == 1
    detail_url = details[0]["href"]
    assert urlsplit(detail_url).path == f"/billing/person/{ids['person_id']}"

    preview = client.get(detail_url)
    assert preview.status_code == 200
    assert f'name="return_url" value="{escape(filtered, quote=True)}"' in preview.get_data(as_text=True)

    created = client.post(
        f"/billing/person/{ids['person_id']}/create_invoice",
        data={"return_url": filtered, "split_output": "0"},
        follow_redirects=True,
    )
    assert created.status_code == 200
    assert created.request.path.startswith("/billing/invoice/")
    with app.app_context():
        draft = Invoice.query.filter_by(
            person_id=ids["person_id"], stage="draft"
        ).one()
        assert draft.id is not None

    persons = [
        link for link in _links(created) if link["text"] == "Zur Personenliste"
    ]
    assert len(persons) == 2
    for link in persons:
        _assert_standard_link(
            link, label="Zur Personenliste", icon="bi-people-fill", href=filtered
        )

    back = client.get(persons[0]["href"])
    assert back.status_code == 200
    assert back.request.path == "/billing/persons"
    assert back.request.args.get("search") == "Nav"
    assert back.request.args.get("filters") == "members"
    assert back.request.args.get("sort") == "count"
    assert back.request.args.get("direction") == "desc"


def test_invoice_detail_navigation_is_available_for_drafts(navigation_app):
    app, ids = navigation_app
    from app import db
    from app.models.invoice import Invoice

    with app.app_context():
        invoice = db.session.get(Invoice, ids["invoice_id"])
        invoice.stage = "draft"
        db.session.commit()

    response = _client(app, ids["period_id"]).get(
        f"/billing/invoice/{ids['invoice_id']}", follow_redirects=True
    )
    assert response.status_code == 200
    links = _links(response)
    for label, href, icon in (
        (LABEL, "/billing/overview", "bi-currency-euro"),
        ("Zur Rechnungsübersicht", "/billing/invoices", "bi-receipt"),
        ("Zur Personenliste", "/billing/persons", "bi-people-fill"),
    ):
        matching = [link for link in links if link["text"] == label]
        assert len(matching) == 2
        for link in matching:
            _assert_standard_link(link, label=label, icon=icon, href=href)


def test_person_detail_has_overview_and_filtered_persons_list_navigation(navigation_app):
    app, ids = navigation_app
    return_url = "/billing/persons?search=Nav&filters=members&sort=count&direction=desc"
    response = _client(app, ids["period_id"]).get(
        f"/billing/person/{ids['person_id']}?return_url={quote(return_url)}"
    )
    assert response.status_code == 200
    links = _links(response)

    overview = [link for link in links if link["text"] == LABEL]
    assert len(overview) == 1
    _assert_standard_link(overview[0], href="/billing/overview")

    persons = [link for link in links if link["text"] == "Zur Personenliste"]
    assert len(persons) == 1
    _assert_standard_link(
        persons[0], label="Zur Personenliste", icon="bi-people-fill", href=return_url
    )
    assert any(
        link["text"] == "Rechnungen" and link["href"] == "/billing/invoices"
        for link in links
    )


@pytest.mark.parametrize("document_type", ["normal", "membership"])
def test_invoice_pdf_excludes_new_navigation(navigation_app, monkeypatch, document_type):
    app, ids = navigation_app
    from app import db
    from app.models.billing_config import BillingConfig
    from app.models.invoice import Invoice
    from app.services import billing_service
    from app.services.billing_service import BillingService

    with app.app_context():
        invoice = db.session.get(Invoice, ids["invoice_id"])
        invoice.document_type = document_type
        if document_type == "membership":
            invoice.membership_year = date.today().year
        db.session.commit()

    captured = {}
    original_render_template = billing_service.render_template

    def capture_html(*args, **kwargs):
        html = original_render_template(*args, **kwargs)
        if kwargs.get("is_pdf_render"):
            captured["html"] = html
        return html

    monkeypatch.setattr(billing_service, "render_template", capture_html)
    with app.test_request_context(f"/billing/invoice/{ids['invoice_id']}"):
        invoice = db.session.get(Invoice, ids["invoice_id"])
        pdf = BillingService.render_invoice_pdf(
            invoice,
            billing_config=BillingConfig.query.first(),
            epc_qr_data_uri=None,
            invoice_purpose="Navigationstest",
        )

    assert pdf.startswith(b"%PDF-")
    assert "html" in captured
    for label in (LABEL, "Zur Rechnungsübersicht", "Zur Personenliste"):
        assert label not in captured["html"]
    assert "btn btn-outline-secondary d-inline-flex align-items-center gap-2 text-wrap" not in captured["html"]

    screen = _client(app, ids["period_id"]).get(
        f"/billing/invoice/{ids['invoice_id']}", follow_redirects=True
    )
    assert len(_overview_links(screen, standard_only=True)) == 2

    from weasyprint import HTML
    from weasyprint.formatting_structure.boxes import TextBox

    document = HTML(
        string=screen.get_data(as_text=True), base_url=app.root_path
    ).render()
    printed_text = " ".join(
        box.text
        for page in document.pages
        for box in page._page_box.descendants()
        if isinstance(box, TextBox)
    )
    for label in (LABEL, "Zur Rechnungsübersicht", "Zur Personenliste"):
        assert label not in printed_text
