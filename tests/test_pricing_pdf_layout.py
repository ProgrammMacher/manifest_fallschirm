from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from html import unescape
import re
import zlib

import pytest


@pytest.fixture()
def pdf_app(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    db_file = runtime / "manifest_test.db"
    runtime.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(db_file))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")

    from app import create_app, db
    from app.models.billing_config import BillingPricePeriod

    app = create_app()
    app.config.update(TESTING=True)
    with app.app_context():
        period = BillingPricePeriod(
            id=7,
            name="P-PDF",
            valid_from=date(2026, 1, 1),
            valid_to=None,
        )
        db.session.add(period)
        db.session.commit()
        period_id = period.id
    yield app, period_id
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


def _admin_client(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    return client


def _render_route_pdf(app, period_id, monkeypatch, tmp_path=None):
    """Erzeugt das Route-PDF echt und erfasst HTML sowie dasselbe Dokument."""
    from app.routes import pricing as pricing_routes
    from weasyprint import HTML

    captured = {}
    original_render_template = pricing_routes.render_template

    def capture_render_template(*args, **kwargs):
        rendered = original_render_template(*args, **kwargs)
        captured["html"] = rendered
        return rendered

    def capture_write_pdf(html, *args, **kwargs):
        document = html.render()
        captured["document"] = document
        return document.write_pdf(*args, **kwargs)

    monkeypatch.setattr(
        pricing_routes, "render_template", capture_render_template
    )
    monkeypatch.setattr(HTML, "write_pdf", capture_write_pdf)
    monkeypatch.setattr(
        pricing_routes,
        "ensure_weasyprint_pdf_runtime",
        lambda: (_ for _ in ()).throw(
            AssertionError("Runtime-Selbstheilung im Test nicht erlaubt")
        ),
    )

    response = _admin_client(app).get(
        f"/pricing/price-list.pdf?period_id={period_id}"
    )
    assert response.status_code == 200, response.get_data(as_text=True)
    assert response.content_type == "application/pdf"
    assert response.data.startswith(b"%PDF")

    document = captured["document"]
    page_pattern = rb"/Type\s*/Page(?!s)\b"
    pdf_page_count = len(re.findall(page_pattern, response.data))
    object_streams = re.finditer(
        rb"/Type\s*/ObjStm\b.*?stream\r?\n(.*?)\r?\nendstream",
        response.data,
        re.S,
    )
    for stream in object_streams:
        try:
            object_stream = zlib.decompress(stream.group(1))
        except zlib.error:
            continue
        pdf_page_count += len(re.findall(page_pattern, object_stream))
    assert pdf_page_count == len(document.pages)

    if tmp_path is not None:
        pdf_path = tmp_path / f"preismatrix_{period_id}.pdf"
        pdf_path.write_bytes(response.data)
        assert pdf_path.read_bytes().startswith(b"%PDF")

    return response, captured["html"], document


def _box_text(box):
    return " ".join(
        " ".join(
            str(getattr(child, "text", "") or "")
            for child in box.descendants()
        ).split()
    )


def _page_text(page):
    return _box_text(page._page_box)


def _document_text(document):
    return "\n".join(_page_text(page) for page in document.pages)


def _row_texts(document, attribute, value):
    matches = []
    for page in document.pages:
        for box in page._page_box.descendants():
            element = getattr(box, "element", None)
            if (
                box.element_tag == "tr"
                and element is not None
                and element.get(attribute) == value
            ):
                matches.append(_box_text(box))
    return matches


def _cell_texts(document, status_code, height_m):
    from weasyprint.formatting_structure.boxes import TableCellBox

    matches = []
    for page in document.pages:
        for box in page._page_box.descendants():
            element = getattr(box, "element", None)
            if (
                isinstance(box, TableCellBox)
                and element is not None
                and element.get("data-price-cell") is not None
                and element.get("data-status-code") == status_code
                and element.get("data-height") == str(height_m)
            ):
                matches.append(_box_text(box))
    return matches


def _html_net_hints(source):
    hints = []
    pattern = r'<span\b([^>]*class="net-price"[^>]*)>(.*?)</span>'
    for attributes, content in re.findall(pattern, source, re.S):
        if re.search(r"\bhidden\b", attributes):
            continue
        text = unescape(re.sub(r"<[^>]+>", "", content))
        text = " ".join(text.split())
        if text:
            hints.append(text)
    return sorted(hints)


def _boxes_with_class(document, class_name):
    matches = []
    for page in document.pages:
        for box in page._page_box.descendants():
            element = getattr(box, "element", None)
            if element is None:
                continue
            if class_name in (element.get("class") or "").split():
                matches.append(box)
    return matches


def _assert_pdf_geometry(document):
    from weasyprint.formatting_structure.boxes import TextBox

    assert document.pages
    for page in document.pages:
        assert _page_text(page), "Unerwartete leere PDF-Seite"
        for box in page._page_box.descendants():
            if not isinstance(box, TextBox) or not box.text.strip():
                continue
            assert box.position_x >= -1, (box.text, box.position_x)
            assert box.position_y >= -1, (box.text, box.position_y)
            assert box.position_x + box.width <= page.width + 1, box.text
            assert box.position_y + box.height <= page.height + 1, box.text


def _render_pdf_html(app, period_id):
    from app import db
    from app.constants import get_valid_heights
    from app.models.billing_config import BillingPricePeriod

    heights = get_valid_heights()  # [600,1500,3000,3500,4000,6000,7500]
    with app.app_context():
        period = db.session.get(BillingPricePeriod, period_id)
        prices = {h: Decimal("35.00") for h in heights}
        prices[4000] = Decimal("-5.00")
        row = {
            "code": "Gast",
            "label": "Gast",
            "vat_rate": Decimal("19.00"),
            "prices": prices,
            "prices_active": {1500, 3000, 4000, 6000},  # 600/3500/7500 => NZ
            "net_prices": {},
            "is_active": True,
            "shows_ku_credit_payout_basis": False,
            "ku_basis_label": None,
            "ku_basis_details": [],
        }
        special_rows = [{
            "name": "Ju-52",
            "description": "Historisches Luftfahrzeug",
            "is_active": True,
            "prices": {h: Decimal("120.00") for h in heights},
            "prices_active": {4000},
            "locked_heights": {4000},
        }]
        html = app.jinja_env.get_template("billing/pricing_list_pdf.html").render(
            selected_period=period,
            heights=heights,
            matrix_rows=[row],
            special_status_rows=special_rows,
            special_heights=heights,
            payout_basis_inconsistencies=[],
            course_rows=[],
            used_price_keys={"Gast|3000"},
            orga_rules={"Gast": True},
            canopy_rent={},
            orga={"amount": Decimal("0.00"), "mode": "period", "vat_strategy": "max_status"},
            orga_configured=True,
            billing_config=None,
            logo_data_uri=None,
            generated_at_local=datetime(2026, 1, 1, 10, 0),
        )
    return html, heights


def _seed_complete_pdf_matrix(app, period_id):
    from app import db
    from app.models.billing_config import BillingConfig, BillingPrice, BillingPricePeriod
    from app.models.course import Course, CoursePrice
    from app.models.pricing_special_status import (
        PricingSpecialStatus,
        PricingSpecialStatusPrice,
    )
    from app.models.status_definition import StatusDefinition

    with app.app_context():
        period = db.session.get(BillingPricePeriod, period_id)
        period.name = (
            "Matrix 7 – Historische Gesamtpreisliste mit außergewöhnlich "
            "langem Namen für den PDF-Umbruchtest"
        )
        period.valid_from = date(2020, 1, 2)
        period.valid_to = date(2025, 12, 31)
        period.membership_fee_normal = Decimal("150.00")
        period.membership_fee_reduced = Decimal("60.00")
        period.orga_fee_eur = Decimal("0.00")

        courses = [
            Course(
                code="pdf_active", name="Aktiver PDF-Kurs mit Preis",
                jumps=2, student_status="", is_active=True, sort_order=901,
            ),
            Course(
                code="pdf_missing", name="Aktiver PDF-Kurs ohne Preis",
                jumps=1, student_status="", is_active=True, sort_order=902,
            ),
            Course(
                code="pdf_zero", name="Aktiver PDF-Kurs mit Nullpreis",
                jumps=0, student_status="", is_active=True, sort_order=903,
            ),
            Course(
                code="pdf_history", name="Inaktiver historischer PDF-Kurs",
                jumps=3, student_status="", is_active=False, sort_order=904,
            ),
            Course(
                code="pdf_unused", name="Inaktiver PDF-Kurs ohne Periodenpreis",
                jumps=1, student_status="", is_active=False, sort_order=905,
            ),
        ]
        db.session.add_all(courses)
        db.session.flush()
        by_code = {course.code: course for course in courses}
        db.session.add_all([
            CoursePrice(
                period_id=period_id, course_id=by_code["pdf_active"].id,
                price_eur=Decimal("1234.50"), vat_rate=Decimal("19.00"),
            ),
            CoursePrice(
                period_id=period_id, course_id=by_code["pdf_zero"].id,
                price_eur=Decimal("0.00"), vat_rate=Decimal("0.00"),
            ),
            CoursePrice(
                period_id=period_id, course_id=by_code["pdf_history"].id,
                price_eur=Decimal("777.00"), vat_rate=Decimal("7.00"),
            ),
        ])

        special_active = PricingSpecialStatus(
            name="PDF Sonderstatus aktiv",
            description=(
                "Ausführliche Beschreibung des aktiven Sonderstatus mit "
                "ausreichend langem Text für einen kontrollierten Zeilenumbruch"
            ),
            is_active=True,
        )
        special_inactive = PricingSpecialStatus(
            name="PDF Sonderstatus historisch",
            description="Deaktivierte Definition mit gespeicherten Periodenpreisen",
            is_active=False,
        )
        db.session.add_all([special_active, special_inactive])
        db.session.flush()
        db.session.add_all([
            PricingSpecialStatusPrice(
                period_id=period_id, special_status_id=special_active.id,
                height_m=4000, price_eur=Decimal("0.00"),
            ),
            PricingSpecialStatusPrice(
                period_id=period_id, special_status_id=special_inactive.id,
                height_m=3000, price_eur=Decimal("77.00"),
            ),
            PricingSpecialStatusPrice(
                period_id=period_id, special_status_id=special_inactive.id,
                height_m=5000, price_eur=Decimal("88.25"),
            ),
        ])

        if not StatusDefinition.query.filter_by(code="TD", is_active=True).first():
            db.session.add(StatusDefinition(
                code="TD", label="Tandemmaster", vat_rate=Decimal("19.00"),
                is_active=True, sort_order=50,
            ))
        db.session.add_all([
            StatusDefinition(
                code="PDFHist", label="Historischer PDF-Status",
                beschreibung="Deaktiviert, aber in Matrix 7 bepreist",
                vat_rate=Decimal("7.00"), is_active=False, sort_order=960,
            ),
            StatusDefinition(
                code="PDFLeer", label="Deaktivierter Status ohne Matrixpreis",
                vat_rate=Decimal("19.00"), is_active=False, sort_order=961,
            ),
        ])
        db.session.add_all([
            BillingPrice(
                period_id=period_id, status_code="TD", height_m=3000,
                price_eur=Decimal("100.00"), ku_credit_payout_basis="gross",
            ),
            BillingPrice(
                period_id=period_id, status_code="TD", height_m=4000,
                price_eur=Decimal("120.00"), ku_credit_payout_basis="net",
            ),
            BillingPrice(
                period_id=period_id, status_code="PDFHist", height_m=4500,
                price_eur=Decimal("66.60"), ku_credit_payout_basis="gross",
            ),
        ])

        config = BillingConfig.query.first()
        if config is None:
            config = BillingConfig(
                company_name="PDF Testverein", street="Testweg 7",
                zip_code="06844", city="Dessau",
            )
            db.session.add(config)
        config.company_name = "PDF Testverein mit globaler Firmierung"
        config.street = "Globaler Testweg 7"
        config.zip_code = "06844"
        config.city = "Dessau"
        config.canopy_rent_member_eur = Decimal("12.34")
        config.canopy_rent_member_vat_rate = Decimal("7.00")
        db.session.commit()


def test_pdf_landscape_all_heights_visible(pdf_app):
    app, period_id = pdf_app
    html, heights = _render_pdf_html(app, period_id)

    assert "size: A4 landscape" in html
    # alle 7 Höhen als Spaltenüberschrift vorhanden
    for h in (600, 1500, 3000, 3500, 4000, 6000, 7500):
        assert f"{h} m" in html, f"height header {h} m missing"


def test_pdf_shows_nz_used_and_negative(pdf_app):
    app, period_id = pdf_app
    html, heights = _render_pdf_html(app, period_id)

    # NZ-Zellen vorhanden (600/3500/7500 sind nicht aktiv)
    assert "cell-nz" in html
    assert ">NZ<" in html
    # Bereits verwendeter Preis (Gast|3000) rot markiert
    assert "cell-used" in html
    # Negative und normale Bruttopreise mit Eurozeichen und zwei Nachkommastellen
    assert "-5,00 €" in html
    assert "35,00 €" in html
    assert " EUR" not in html
    assert 'class="gross-price"' in html


def test_price_list_pdf_route_still_outputs_pdf(pdf_app, monkeypatch):
    from app import db
    from app.models.billing_config import BillingPrice

    app, period_id = pdf_app
    monkeypatch.setattr(
        "app.routes.pricing.ensure_weasyprint_pdf_runtime",
        lambda: (_ for _ in ()).throw(AssertionError("Runtime-Selbstheilung im Test nicht erlaubt")),
    )
    with app.app_context():
        db.session.add(BillingPrice(
            period_id=period_id,
            status_code="Gast",
            height_m=4000,
            price_eur=Decimal("35.00"),
        ))
        db.session.commit()

    client = app.test_client()
    with client.session_transaction() as sess:
        sess["is_admin"] = True
    response = client.get(f"/pricing/price-list.pdf?period_id={period_id}")

    assert response.status_code == 200
    assert response.content_type == "application/pdf"
    assert response.data.startswith(b"%PDF")
    assert response.headers["Content-Disposition"].startswith("inline; filename=")


def test_informative_net_price_map_uses_existing_billing_rounding(pdf_app):
    from app.routes.pricing import _informative_net_price_map

    _app, _period_id = pdf_app
    prices = {
        1500: Decimal("45.00"),
        3000: Decimal("75.00"),
        4000: Decimal("90.00"),
        6000: Decimal("-89.25"),
    }
    expected = {
        1500: Decimal("37.82"),
        3000: Decimal("63.03"),
        4000: Decimal("75.63"),
        6000: Decimal("-75.00"),
    }
    for code in ("TD", "Video", "Aff-Lehrer"):
        assert _informative_net_price_map(
            code, prices, set(prices), Decimal("19.00")
        ) == expected

    assert _informative_net_price_map(
        "TD-Vereins-Schirm", prices, set(prices), Decimal("19.00")
    ) == {}

    assert _informative_net_price_map(
        "Gast", prices, set(prices), Decimal("19.00")
    ) == {}
    assert _informative_net_price_map(
        "TD", prices, set(prices), Decimal("0.00")
    ) == {}
    assert _informative_net_price_map(
        "TD", prices, set(prices), None
    ) == {}

    # Exakte Halb-Cent-Fälle werden wie in der Abrechnung von Null weg gerundet.
    assert _informative_net_price_map(
        "TD", {3000: Decimal("0.03")}, {3000}, Decimal("20.00")
    ) == {3000: Decimal("0.03")}
    assert _informative_net_price_map(
        "TD", {3000: Decimal("-0.03")}, {3000}, Decimal("20.00")
    ) == {3000: Decimal("-0.03")}

    # Ein gespeicherter Nullpreis bleibt sichtbar; eine fehlende Höhe nicht.
    assert _informative_net_price_map(
        "TD",
        {3000: Decimal("0.00")},
        {3000, 4000},
        Decimal("19.00"),
    ) == {3000: Decimal("0.00")}


def test_pdf_matrix_7_documents_all_price_areas_and_history(
    pdf_app, monkeypatch, tmp_path
):
    app, period_id = pdf_app
    assert period_id == 7
    _seed_complete_pdf_matrix(app, period_id)

    response, html, document = _render_route_pdf(
        app, period_id, monkeypatch, tmp_path=tmp_path
    )
    text = _document_text(document)
    full_name = (
        "Matrix 7 – Historische Gesamtpreisliste mit außergewöhnlich "
        "langem Namen für den PDF-Umbruchtest"
    )

    assert response.data.startswith(b"%PDF")
    assert (tmp_path / "preismatrix_7.pdf").is_file()
    (tmp_path / "preismatrix_7.html").write_text(html, encoding="utf-8")
    assert "Matrix-ID: 7" in text
    assert full_name in text
    assert "Gültigkeitsbeginn: 02.01.2020" in text
    assert "Gültigkeitsende: 31.12.2025" in text

    active_row = _row_texts(document, "data-course-code", "pdf_active")
    assert len(active_row) == 1
    assert "Aktiver PDF-Kurs mit Preis" in active_row[0]
    assert "pdf_active" in active_row[0]
    assert "1.234,50 €" in active_row[0]
    assert "19,00 %" in active_row[0]
    assert "Aktiv" in active_row[0]
    assert "eingerichtet" in active_row[0]

    missing_row = _row_texts(document, "data-course-code", "pdf_missing")
    assert len(missing_row) == 1
    assert missing_row[0].count("nicht eingerichtet") >= 2
    assert "0,00 €" not in missing_row[0]
    assert "Aktiv" in missing_row[0]

    zero_row = _row_texts(document, "data-course-code", "pdf_zero")[0]
    assert "0,00 €" in zero_row
    assert "0,00 %" in zero_row

    history_row = _row_texts(document, "data-course-code", "pdf_history")[0]
    assert "Inaktiver historischer PDF-Kurs" in history_row
    assert "777,00 €" in history_row
    assert "7,00 %" in history_row
    assert "Inaktiv" in history_row
    assert "historischer Preis" in history_row
    assert not _row_texts(document, "data-course-code", "pdf_unused")
    assert "Inaktiver PDF-Kurs ohne Periodenpreis" not in text

    normal_fee = _row_texts(document, "data-membership-fee", "normal")[0]
    reduced_fee = _row_texts(document, "data-membership-fee", "reduced")[0]
    assert "Mitgliedsbeitrag normal" in normal_fee
    assert "150,00 €" in normal_fee
    assert "Mitgliedsbeitrag ermäßigt" in reduced_fee
    assert "60,00 €" in reduced_fee

    orga_row = _row_texts(document, "data-orga-config", "configured")[0]
    assert "0,00 €" in orga_row
    assert "nicht eingerichtet" not in orga_row

    # Die KU-Regel steht direkt in der einen Sprungpreiszeile, nicht in einer
    # separaten Tabelle mit einer Zeile je Höhe.
    ku_rows = _row_texts(document, "data-status-code", "TD")
    assert len(ku_rows) == 1
    assert "100,00 €" in ku_rows[0]
    assert "120,00 €" in ku_rows[0]
    assert "Unterschiedlich je Höhe" in ku_rows[0]
    assert "3000 m: Bruttopreis" in ku_rows[0]
    assert "4000 m: Nettopreis" in ku_rows[0]
    assert "Unterschiedliche Kleinunternehmer-Regeln" in text
    assert "KU-Auszahlungsbasis" not in text
    assert "Auszahlungsbasis" not in text
    assert "Brutto / Netto" not in text
    assert html.count('data-pdf-table="jump-prices"') == 1
    assert 'data-pdf-table="ku' not in html

    special_active = _row_texts(
        document, "data-special-status", "PDF Sonderstatus aktiv"
    )[0]
    assert "Ausführliche Beschreibung des aktiven Sonderstatus" in special_active
    assert "0,00 €" in special_active
    assert "Aktiv" in special_active

    special_history = _row_texts(
        document, "data-special-status", "PDF Sonderstatus historisch"
    )[0]
    assert "Deaktivierte Definition mit gespeicherten Periodenpreisen" in special_history
    assert "77,00 €" in special_history
    assert "88,25 €" in special_history
    assert "Inaktiv" in special_history
    assert "5000 m" in text

    historical_status = _row_texts(document, "data-status-code", "PDFHist")
    assert len(historical_status) == 1
    # Lange Statusnamen dürfen umbrechen; Bindestrich-Umbrüche erzeugen in der
    # PDF-Textextraktion ein zusätzliches Leerzeichen.
    assert "Historischer PDF-Status" in historical_status[0].replace("- ", "-")
    assert "66,60 €" in historical_status[0]
    assert "7,00 %" in historical_status[0]
    assert "Inaktiv" in historical_status[0]
    assert "4500 m" in text
    assert "Deaktivierter Status ohne Matrixpreis" not in text

    assert "PDF Testverein mit globaler Firmierung" in text
    assert "Firmendaten und Logo: globale Einstellung" in text
    assert "Fallschirmmiete" in text
    for label in (
        "Fallschirmmiete Verein",
        "Fallschirmmiete Partnerverein",
        "Fallschirmmiete Gast",
        "Fallschirmmiete Tandemmaster",
        "Maximal berechnete Mieten pro Tag",
    ):
        assert label in text
    assert "Miete Fallschirm" not in text
    assert "Schirmmiete Fallschirmmiete" not in text
    assert "Globale Einstellung" in text
    assert "12,34 €" in text

    # Reihenfolge und Spaltenbezeichnungen entsprechen der HTML-Preismatrix.
    headings = [
        "Sprungpreise",
        "Sonderstatus",
        "Fallschirmmiete",
        "Organisationspauschale (Orga)",
        "Mitgliedsbeiträge pro Jahr",
        "Ausbildungskurse",
    ]
    positions = [text.index(heading) for heading in headings]
    assert positions == sorted(positions)
    jump_html = html.split('data-pdf-table="jump-prices"', 1)[1].split("</table>", 1)[0]
    assert jump_html.index("7500 m") < jump_html.index("Kleinunternehmer erhält")
    assert jump_html.index("Kleinunternehmer erhält") < jump_html.index("MwSt")

    # Sichtbare Hervorhebung im tatsächlich gerenderten Layout, nicht nur CSS-Text.
    gross_boxes = _boxes_with_class(document, "gross-price")
    vat_boxes = _boxes_with_class(document, "vat-value")
    assert gross_boxes and vat_boxes
    assert all(box.style["font_weight"] >= 700 for box in gross_boxes)
    assert min(box.style["font_size"] for box in gross_boxes) > max(
        box.style["font_size"] for box in vat_boxes
    )
    assert all("€" in _box_text(box) for box in gross_boxes)
    assert " EUR" not in text
    _assert_pdf_geometry(document)


def test_pdf_matches_html_labels_values_and_uniform_ku_rule(
    pdf_app, monkeypatch
):
    from app import db
    from app.models.billing_config import BillingPrice, BillingPricePeriod
    from app.models.course import Course, CoursePrice
    from app.models.status_definition import StatusDefinition

    app, period_id = pdf_app
    with app.app_context():
        period = db.session.get(BillingPricePeriod, period_id)
        period.name = "HTML Abgleich – ohne Steuerableitung aus dem Namen"
        period.membership_fee_normal = Decimal("150.00")
        period.membership_fee_reduced = Decimal("60.00")
        if not StatusDefinition.query.filter_by(code="Video", is_active=True).first():
            db.session.add(StatusDefinition(
                code="Video", label="Video", vat_rate=Decimal("19.00"),
                is_active=True, sort_order=70,
            ))
            db.session.flush()
        db.session.add(BillingPrice(
            period_id=period_id,
            status_code="Video",
            height_m=3000,
            price_eur=Decimal("89.00"),
            ku_credit_payout_basis="net",
        ))
        course = Course(
            code="html_course", name="HTML Abgleichskurs",
            jumps=2, student_status="", is_active=True, sort_order=970,
        )
        db.session.add(course)
        db.session.flush()
        db.session.add(CoursePrice(
            period_id=period_id,
            course_id=course.id,
            price_eur=Decimal("230.00"),
            vat_rate=Decimal("7.00"),
        ))
        db.session.commit()
        prices_before = [
            (row.id, row.price_eur, row.ku_credit_payout_basis)
            for row in BillingPrice.query.filter_by(period_id=period_id).all()
        ]

    admin_response = _admin_client(app).get(f"/pricing/?period_id={period_id}")
    assert admin_response.status_code == 200
    admin_html = admin_response.get_data(as_text=True)
    response, pdf_html, document = _render_route_pdf(
        app, period_id, monkeypatch
    )
    assert response.status_code == 200

    common_labels = [
        "Kleinunternehmer erhält",
        "Sonderstatus",
        "Fallschirmmiete",
        "Fallschirmmiete Verein",
        "Fallschirmmiete Partnerverein",
        "Fallschirmmiete Gast",
        "Fallschirmmiete Tandemmaster",
        "Maximal berechnete Mieten pro Tag",
        "Organisationspauschale (Orga)",
        "Mitgliedsbeiträge pro Jahr",
        "Ausbildungskurse",
        "Kurspreis brutto",
    ]
    for label in common_labels:
        assert label in admin_html, label
        assert label in pdf_html, label

    ku_select = re.search(
        r'<select name="ku_credit_basis_Video".*?</select>',
        admin_html,
        re.S,
    )
    assert ku_select is not None
    assert '<option value="net" selected>' in ku_select.group(0)

    video_rows = _row_texts(document, "data-status-code", "Video")
    assert len(video_rows) == 1
    assert "89,00 €" in video_rows[0]
    assert "Nettopreis" in video_rows[0]
    assert "Unterschiedlich je Höhe" not in video_rows[0]
    assert "KU-Auszahlungsbasis" not in _document_text(document)

    course_row = _row_texts(document, "data-course-code", "html_course")[0]
    assert "HTML Abgleichskurs" in course_row
    assert "230,00 €" in course_row
    assert "7,00 %" in course_row
    assert 'value="230,00"' in admin_html
    assert "150,00 €" in pdf_html and 'value="150,00"' in admin_html
    assert "60,00 €" in pdf_html and 'value="60,00"' in admin_html

    with app.app_context():
        prices_after = [
            (row.id, row.price_eur, row.ku_credit_payout_basis)
            for row in BillingPrice.query.filter_by(period_id=period_id).all()
        ]
        assert prices_after == prices_before


def _net_display_snapshot(app, period_id):
    from app.models.billing_config import BillingPrice
    from app.models.status_definition import StatusDefinition

    with app.app_context():
        prices = [
            (
                row.id,
                row.period_id,
                row.status_code,
                row.height_m,
                row.price_eur,
                row.ku_credit_payout_basis,
            )
            for row in BillingPrice.query.filter_by(period_id=period_id)
            .order_by(BillingPrice.id)
            .all()
        ]
        vat_rates = [
            (row.id, row.code, row.vat_rate, row.is_active)
            for row in StatusDefinition.query.order_by(StatusDefinition.id).all()
        ]
        return prices, vat_rates


def _seed_net_display_matrix(app, period_id):
    from app import db
    from app.helpers.status_code import normalize_status_code
    from app.models.billing_config import BillingPrice
    from app.models.status_definition import StatusDefinition

    definitions = {
        "TD": ("Tandemmaster", Decimal("19.00"), 10),
        "Video": ("Video", Decimal("19.00"), 20),
        "Aff-Lehrer": ("AFF-Lehrer", Decimal("7.00"), 30),
        "Gast": ("Gast", Decimal("19.00"), 50),
    }
    with app.app_context():
        found = set()
        for status in StatusDefinition.query.all():
            code = normalize_status_code(status.code)
            if code not in definitions:
                continue
            found.add(code)
            label, vat_rate, sort_order = definitions[code]
            status.label = label
            status.vat_rate = vat_rate
            status.sort_order = sort_order
            status.is_active = True
        for code, (label, vat_rate, sort_order) in definitions.items():
            if code in found:
                continue
            db.session.add(StatusDefinition(
                code=code,
                label=label,
                vat_rate=vat_rate,
                sort_order=sort_order,
                is_active=True,
            ))
        db.session.flush()
        db.session.add_all([
            BillingPrice(
                period_id=period_id, status_code="TD", height_m=1500,
                price_eur=Decimal("45.00"), ku_credit_payout_basis="gross",
            ),
            BillingPrice(
                period_id=period_id, status_code="TD", height_m=3000,
                price_eur=Decimal("75.00"), ku_credit_payout_basis="net",
            ),
            BillingPrice(
                period_id=period_id, status_code="TD", height_m=4000,
                price_eur=Decimal("-89.25"), ku_credit_payout_basis="gross",
            ),
            BillingPrice(
                period_id=period_id, status_code="Video", height_m=3000,
                price_eur=Decimal("-41.65"), ku_credit_payout_basis="gross",
            ),
            BillingPrice(
                period_id=period_id, status_code="Aff-Lehrer", height_m=3000,
                price_eur=Decimal("107.00"), ku_credit_payout_basis="gross",
            ),
            BillingPrice(
                period_id=period_id, status_code="Aff-Lehrer", height_m=4000,
                price_eur=Decimal("45.00"), ku_credit_payout_basis="net",
            ),
            BillingPrice(
                period_id=period_id, status_code="Gast", height_m=3000,
                price_eur=Decimal("45.00"), ku_credit_payout_basis="gross",
            ),
        ])
        db.session.commit()


def test_net_display_matches_html_pdf_and_preserves_prices(
    pdf_app, monkeypatch, tmp_path
):
    from weasyprint.formatting_structure.boxes import TableCellBox, TextBox

    app, period_id = pdf_app
    _seed_net_display_matrix(app, period_id)
    before = _net_display_snapshot(app, period_id)

    admin_response = _admin_client(app).get(f"/pricing/?period_id={period_id}")
    assert admin_response.status_code == 200
    admin_html = admin_response.get_data(as_text=True)
    response, pdf_html, document = _render_route_pdf(
        app, period_id, monkeypatch, tmp_path=tmp_path
    )
    assert response.status_code == 200
    assert (tmp_path / "preismatrix_7.pdf").is_file()
    (tmp_path / "pricing_editor.html").write_text(admin_html, encoding="utf-8")
    (tmp_path / "preismatrix_7_net.html").write_text(pdf_html, encoding="utf-8")

    expected = {
        ("TD", 1500): ("45,00", "37,82"),
        ("TD", 3000): ("75,00", "63,03"),
        ("TD", 4000): ("-89,25", "-75,00"),
        ("Video", 3000): ("-41,65", "-35,00"),
        ("Aff-Lehrer", 3000): ("107,00", "100,00"),
        ("Aff-Lehrer", 4000): ("45,00", "42,06"),
    }
    for (code, height), (gross, net) in expected.items():
        cells = _cell_texts(document, code, height)
        assert cells == [f"{gross} € ({net} € netto)"], (code, height, cells)
        input_pattern = (
            r'name="price_' + re.escape(code) + r'_' + str(height)
            + r'"[^>]*value="' + re.escape(gross) + r'"[^>]*>\s*'
            + r'<span class="net-price"[^>]*>\s*\('
            + re.escape(net) + r' € netto\)'
        )
        assert re.search(input_pattern, admin_html, re.S), (code, height)

    expected_hints = sorted(
        f"({net} € netto)" for _gross, net in expected.values()
    )
    assert _html_net_hints(admin_html) == expected_hints
    pdf_hints = _html_net_hints(pdf_html)
    assert pdf_hints == expected_hints

    # Fehlende Preise und andere Status erhalten keinen informativen Nettowert.
    assert _cell_texts(document, "TD", 6000) == ["NZ"]
    guest_cell = _cell_texts(document, "Gast", 3000)
    assert guest_cell == ["45,00 €"]
    assert "netto" not in guest_cell[0]

    # Keine zusätzliche Netto-Spalte oder Nettotabelle.
    pdf_jump = pdf_html.split('data-pdf-table="jump-prices"', 1)[1]
    pdf_head = pdf_jump.split("<thead", 1)[1].split("</thead>", 1)[0]
    assert "netto" not in pdf_head.lower()
    assert 'data-pdf-table="net' not in pdf_html
    admin_jump = admin_html.split("<!-- Sprungpreise -->", 1)[1]
    admin_jump = admin_jump.split("<!-- Sonderstatus", 1)[0]
    admin_head = admin_jump.split("<thead", 1)[1].split("</thead>", 1)[0]
    assert "netto" not in admin_head.lower()

    # Der Nettohinweis bleibt kleiner und dezenter als der Bruttopreis.
    gross_boxes = _boxes_with_class(document, "gross-price")
    net_boxes = _boxes_with_class(document, "net-price")
    assert gross_boxes and net_boxes
    assert max(box.style["font_size"] for box in net_boxes) < min(
        box.style["font_size"] for box in gross_boxes
    )
    assert all(box.style["font_weight"] < 700 for box in net_boxes)

    # Kein Preistext darf aus seiner Zelle herauslaufen.
    for page in document.pages:
        for cell in page._page_box.descendants():
            if not isinstance(cell, TableCellBox):
                continue
            element = getattr(cell, "element", None)
            if element is None or element.get("data-price-cell") is None:
                continue
            for text in cell.descendants():
                if not isinstance(text, TextBox) or not text.text.strip():
                    continue
                assert text.position_x >= cell.content_box_x() - 1, text.text
                assert text.position_x + text.width <= (
                    cell.content_box_x() + cell.width + 1
                ), text.text
    _assert_pdf_geometry(document)

    # Die Live-Vorschau ist verdrahtet; ihr Verhalten wird zusätzlich im Browser geprüft.
    assert "function calculateNetCents" in admin_html
    assert "function roundRatioHalfUp" in admin_html
    assert "document.addEventListener('input'" in admin_html
    assert 'class="table-responsive"' in admin_html
    assert _net_display_snapshot(app, period_id) == before


def _seed_ku_save_matrix(app, period_id):
    from app import db
    from app.models.billing_config import BillingPrice

    _seed_net_display_matrix(app, period_id)
    with app.app_context():
        # Die allgemeine Save-Routine erwartet diese technische Zeile. Sie mit
        # unverändertem Wert vorzusehen verhindert einen fixture-fremden Neueintrag.
        db.session.add(BillingPrice(
            period_id=period_id,
            status_code="Orga",
            height_m=0,
            price_eur=Decimal("0.00"),
            ku_credit_payout_basis="gross",
        ))
        db.session.commit()


def _ku_save_data(period_id, code, vat_rate, prices, basis_fields):
    data = {
        "period_id": str(period_id),
        "status_code": [code],
        f"vat_{code}": vat_rate,
        "canopy_rent_verein_eur": "15.00",
        "canopy_rent_verein_max_count": "3",
        "canopy_rent_verein_vat_rate": "7.00",
        "canopy_rent_partner_verein_eur": "15.00",
        "canopy_rent_partner_verein_max_count": "3",
        "canopy_rent_partner_verein_vat_rate": "7.00",
        "canopy_rent_gast_eur": "20.00",
        "canopy_rent_gast_max_count": "3",
        "canopy_rent_gast_vat_rate": "7.00",
        "canopy_rent_tandemmaster_eur": "25.00",
        "canopy_rent_tandemmaster_max_count": "50",
        "canopy_rent_tandemmaster_vat_rate": "19.00",
    }
    for height, price in prices.items():
        data[f"price_{code}_{height}"] = price
    data.update(basis_fields)
    return data


def _selected_option(source, select_name, expected):
    match = re.search(
        r'<select[^>]*name="' + re.escape(select_name) + r'"[^>]*>(.*?)</select>',
        source,
        re.S,
    )
    assert match is not None, select_name
    assert f'<option value="{expected}" selected>' in match.group(1), select_name


def _seed_vat_save_matrix(app, period_id):
    from app import db
    from app.helpers.status_code import normalize_status_code, status_display_label
    from app.models.billing_config import BillingPrice
    from app.models.status_definition import StatusDefinition

    definitions = (
        ("Aff-Lehrer", "Aff-Lehrer", 41),
        ("TD", "TD", 60),
        ("Video", "Video", 70),
    )
    with app.app_context():
        all_statuses = StatusDefinition.query.all()
        targets = {}
        for canonical, alias, sort_order in definitions:
            matches = [
                row for row in all_statuses
                if normalize_status_code(row.code) == canonical
            ]
            target = matches[0] if matches else StatusDefinition(
                code=alias,
                label=status_display_label(canonical),
                sort_order=sort_order,
                vat_rate=Decimal("0.00"),
                is_active=True,
                valid_from=datetime(2020, 1, 1),
            )
            if not matches:
                db.session.add(target)
                all_statuses.append(target)
            for row in matches:
                row.is_active = False
            target.code = alias
            target.label = status_display_label(canonical)
            target.sort_order = sort_order
            target.vat_rate = Decimal("0.00")
            target.is_active = True
            target.valid_from = datetime(2020, 1, 1)
            target.valid_to = None
            targets[canonical] = target
        db.session.flush()
        target_ids = {
            canonical: target.id for canonical, target in targets.items()
        }

        for code, amount in (
            ("Aff-Lehrer", "-53.55"),
            ("TD", "-89.25"),
            ("Video", "-41.65"),
        ):
            db.session.add(BillingPrice(
                period_id=period_id,
                status_code=code,
                height_m=3000,
                price_eur=Decimal(amount),
                ku_credit_payout_basis="net",
            ))
        if not BillingPrice.query.filter_by(
            period_id=period_id, status_code="Orga", height_m=0
        ).first():
            db.session.add(BillingPrice(
                period_id=period_id,
                status_code="Orga",
                height_m=0,
                price_eur=Decimal("0.00"),
                ku_credit_payout_basis="gross",
            ))
        db.session.commit()
        return target_ids


def test_vat_save_uses_official_aff_code(
    pdf_app, monkeypatch, tmp_path
):
    from app import db
    from app.models.billing_config import BillingPrice
    from app.models.status_definition import StatusDefinition

    app, period_id = pdf_app
    target_ids = _seed_vat_save_matrix(app, period_id)
    client = _admin_client(app)
    codes = ("Aff-Lehrer", "TD", "Video")
    prices = {
        "Aff-Lehrer": "-53.55",
        "TD": "-89.25",
        "Video": "-41.65",
    }
    expected_net = {
        "Aff-Lehrer": "-45,00",
        "TD": "-75,00",
        "Video": "-35,00",
    }

    with app.app_context():
        prices_before = [
            (row.id, row.status_code, row.height_m, row.price_eur, row.ku_credit_payout_basis)
            for row in BillingPrice.query.filter_by(period_id=period_id)
            .order_by(BillingPrice.id)
            .all()
        ]
        other_vats_before = [
            (row.id, row.code, row.vat_rate, row.is_active)
            for row in StatusDefinition.query.order_by(StatusDefinition.id).all()
            if row.id not in target_ids.values()
        ]

    initial_html = client.get(f"/pricing/?period_id={period_id}").get_data(as_text=True)
    (tmp_path / "vat_editor.html").write_text(initial_html, encoding="utf-8")
    for code in codes:
        assert re.search(
            r'name="vat_' + re.escape(code) + r'"[^>]*value="0,00"',
            initial_html,
        )
        _selected_option(initial_html, f"ku_credit_basis_{code}", "net")
    assert _html_net_hints(initial_html) == []

    form = _ku_save_data(
        period_id,
        "Aff-Lehrer",
        "19.00",
        {3000: prices["Aff-Lehrer"]},
        {"ku_credit_basis_Aff-Lehrer": "net"},
    )
    form["status_code"] = list(codes)
    for code in codes:
        form[f"vat_{code}"] = "19.00"
        form[f"price_{code}_3000"] = prices[code]
        form[f"ku_credit_basis_{code}"] = "net"
    response = client.post("/pricing/save", data=form)
    assert response.status_code == 302, response.get_data(as_text=True)

    with app.app_context():
        for code in codes:
            target = db.session.get(StatusDefinition, target_ids[code])
            assert Decimal(str(target.vat_rate)) == Decimal("19.00"), code
        assert StatusDefinition.query.filter_by(
            code="Aff-Lehrer", is_active=True
        ).count() == 1
        assert StatusDefinition.query.filter_by(
            code="AFF-LEHRER", is_active=True
        ).count() == 0
        prices_after_first_save = [
            (row.id, row.status_code, row.height_m, row.price_eur, row.ku_credit_payout_basis)
            for row in BillingPrice.query.filter_by(period_id=period_id)
            .order_by(BillingPrice.id)
            .all()
        ]
        assert prices_after_first_save == prices_before

    reloaded_html = client.get(f"/pricing/?period_id={period_id}").get_data(as_text=True)
    (tmp_path / "vat_editor_19.html").write_text(reloaded_html, encoding="utf-8")
    for code in codes:
        assert re.search(
            r'name="vat_' + re.escape(code) + r'"[^>]*value="19,00"',
            reloaded_html,
        )
        assert f"({expected_net[code]} € netto)" in reloaded_html
        _selected_option(reloaded_html, f"ku_credit_basis_{code}", "net")

    with monkeypatch.context() as context:
        _response, _html, document = _render_route_pdf(
            app, period_id, context, tmp_path=tmp_path
        )
    for code in codes:
        rows = _row_texts(document, "data-status-code", code)
        assert len(rows) == 1
        assert "19,00 %" in rows[0]
        assert f"({expected_net[code]} € netto)" in rows[0]
        assert "Nettopreis" in rows[0]

    # AFF allein auf 7 % ändern; TD und die anderen Kontrollen bleiben bei 19 %.
    response = client.post("/pricing/save", data=_ku_save_data(
        period_id,
        "Aff-Lehrer",
        "7.00",
        {3000: prices["Aff-Lehrer"]},
        {"ku_credit_basis_Aff-Lehrer": "net"},
    ))
    assert response.status_code == 302, response.get_data(as_text=True)
    with app.app_context():
        assert Decimal(str(
            db.session.get(StatusDefinition, target_ids["Aff-Lehrer"]).vat_rate
        )) == Decimal("7.00")
        for code in ("TD", "Video"):
            assert Decimal(str(
                db.session.get(StatusDefinition, target_ids[code]).vat_rate
            )) == Decimal("19.00")
        final_prices = [
            (row.id, row.status_code, row.height_m, row.price_eur, row.ku_credit_payout_basis)
            for row in BillingPrice.query.filter_by(period_id=period_id)
            .order_by(BillingPrice.id)
            .all()
        ]
        assert final_prices == prices_before
        other_vats_after = [
            (row.id, row.code, row.vat_rate, row.is_active)
            for row in StatusDefinition.query.order_by(StatusDefinition.id).all()
            if row.id not in target_ids.values()
        ]
        assert other_vats_after == other_vats_before

    final_html = client.get(f"/pricing/?period_id={period_id}").get_data(as_text=True)
    assert re.search(r'name="vat_Aff-Lehrer"[^>]*value="7,00"', final_html)
    assert "(-50,05 € netto)" in final_html
    assert "(-75,00 € netto)" in final_html
    _selected_option(final_html, "ku_credit_basis_Aff-Lehrer", "net")
    assert "function calculateNetCents" in final_html
    assert "document.addEventListener('input'" in final_html

    with monkeypatch.context() as context:
        _response, _html, document = _render_route_pdf(
            app, period_id, context, tmp_path=tmp_path
        )
    aff_row = _row_texts(document, "data-status-code", "Aff-Lehrer")[0]
    td_row = _row_texts(document, "data-status-code", "TD")[0]
    assert "7,00 %" in aff_row
    assert "(-50,05 € netto)" in aff_row
    assert "Nettopreis" in aff_row
    assert "19,00 %" in td_row
    assert "(-75,00 € netto)" in td_row


def test_ku_heading_two_lines_and_narrower_pdf_column(
    pdf_app, monkeypatch, tmp_path
):
    from weasyprint.formatting_structure.boxes import TableCellBox, TextBox

    app, period_id = pdf_app
    _seed_net_display_matrix(app, period_id)
    admin_html = _admin_client(app).get(
        f"/pricing/?period_id={period_id}"
    ).get_data(as_text=True)
    assert 'aria-label="Kleinunternehmer erhält"' in admin_html
    assert '<span class="ku-heading-line">Kleinunternehmer</span>' in admin_html
    assert '<span class="ku-heading-line">erhält</span>' in admin_html

    _response, pdf_html, document = _render_route_pdf(
        app, period_id, monkeypatch, tmp_path=tmp_path
    )
    jump_html = pdf_html.split('data-pdf-table="jump-prices"', 1)[1]
    assert 'style="width: 9%;"' in jump_html
    assert 'aria-label="Kleinunternehmer erhält"' in jump_html

    table = None
    status_header = None
    ku_header = None
    height_header = None
    mixed_cell = None
    long_status_cell = None
    for page in document.pages:
        for box in page._page_box.descendants():
            element = getattr(box, "element", None)
            if element is None:
                continue
            if table is None and box.element_tag == "table" and element.get(
                "data-pdf-table"
            ) == "jump-prices":
                table = box
            if not isinstance(box, TableCellBox):
                continue
            if (
                status_header is None
                and box.element_tag == "th"
                and _box_text(box) == "Status"
            ):
                status_header = box
            if element.get("aria-label") == "Kleinunternehmer erhält":
                ku_header = box
            if box.element_tag == "th" and _box_text(box) == "1500 m":
                height_header = box
            if element.get("data-ku-code") == "TD":
                mixed_cell = box
            if (
                box.element_tag == "td"
                and "status-cell" in (element.get("class") or "").split()
                and "Schueler-Aff-1" in _box_text(box)
            ):
                long_status_cell = box

    assert table is not None
    assert status_header is not None
    assert ku_header is not None
    assert height_header is not None
    assert mixed_cell is not None
    assert long_status_cell is not None
    assert status_header.width / table.width == pytest.approx(0.10, abs=0.01)
    assert ku_header.width / table.width == pytest.approx(0.09, abs=0.01)
    assert height_header.width / table.width == pytest.approx(0.71 / 7, abs=0.01)

    label_box = next(
        box for box in long_status_cell.descendants()
        if box.element_tag == "strong" and not isinstance(box, TextBox)
    )
    code_box = next(
        box for box in long_status_cell.descendants()
        if getattr(box, "element", None) is not None
        and "muted" in (box.element.get("class") or "").split()
        and "small" in (box.element.get("class") or "").split()
        and not isinstance(box, TextBox)
    )
    label_lines = {
        round(text.position_y, 2)
        for text in label_box.descendants()
        if isinstance(text, TextBox) and text.text.strip()
    }
    assert "Schüler-AFF-1" in _box_text(label_box)
    assert len(label_lines) == 1
    assert code_box.position_y > label_box.position_y
    assert "Schueler-Aff-1" in _box_text(code_box)

    heading_lines = {}
    for box in ku_header.descendants():
        element = getattr(box, "element", None)
        if (
            element is not None
            and "ku-heading-line" in (element.get("class") or "").split()
            and not isinstance(box, TextBox)
        ):
            heading_lines.setdefault(_box_text(box), box)
    assert set(heading_lines) == {"Kleinunternehmer", "erhält"}
    assert (
        heading_lines["erhält"].position_y
        > heading_lines["Kleinunternehmer"].position_y
    )

    # Überschrift und gemischte KU-Inhalte dürfen nicht aus der Zelle laufen.
    for cell in (ku_header, mixed_cell, long_status_cell):
        for text in cell.descendants():
            if not isinstance(text, TextBox) or not text.text.strip():
                continue
            assert text.position_x >= cell.content_box_x() - 1, text.text
            assert text.position_x + text.width <= (
                cell.content_box_x() + cell.width + 1
            ), text.text

    value_boxes = []
    for box in mixed_cell.descendants():
        element = getattr(box, "element", None)
        if (
            element is not None
            and "ku-value" in (element.get("class") or "").split()
            and not isinstance(box, TextBox)
        ):
            value_boxes.append(box)
    assert value_boxes
    assert all(box.style["white_space"] == "normal" for box in value_boxes)
    assert "Unterschiedlich je Höhe" in _box_text(mixed_cell)
    _assert_pdf_geometry(document)


def test_ku_uniform_setting_load_change_save_reload_and_pdf(
    pdf_app, monkeypatch, tmp_path
):
    from app import db
    from app.models.billing_config import BillingPrice

    app, period_id = pdf_app
    _seed_ku_save_matrix(app, period_id)
    before_prices, before_vats = _net_display_snapshot(app, period_id)
    other_prices_before = [row for row in before_prices if row[2] != "Video"]
    client = _admin_client(app)

    initial_html = client.get(f"/pricing/?period_id={period_id}").get_data(as_text=True)
    _selected_option(initial_html, "ku_credit_basis_Video", "gross")
    assert "(-35,00 € netto)" in initial_html

    for basis, label in (("net", "Nettopreis"), ("gross", "Bruttopreis")):
        response = client.post("/pricing/save", data=_ku_save_data(
            period_id,
            "Video",
            "19.00",
            {3000: "-41.65"},
            {"ku_credit_basis_Video": basis},
        ))
        assert response.status_code == 302, response.get_data(as_text=True)
        with app.app_context():
            row = BillingPrice.query.filter_by(
                period_id=period_id, status_code="Video", height_m=3000
            ).one()
            assert row.ku_credit_payout_basis == basis
            assert row.price_eur == Decimal("-41.65")

        reloaded_html = client.get(
            f"/pricing/?period_id={period_id}"
        ).get_data(as_text=True)
        _selected_option(reloaded_html, "ku_credit_basis_Video", basis)
        assert "(-35,00 € netto)" in reloaded_html

        with monkeypatch.context() as context:
            _response, _html, document = _render_route_pdf(
                app, period_id, context, tmp_path=tmp_path
            )
        video_row = _row_texts(document, "data-status-code", "Video")
        assert len(video_row) == 1
        assert label in video_row[0]
        assert "(-35,00 € netto)" in video_row[0]

    after_prices, after_vats = _net_display_snapshot(app, period_id)
    assert [row for row in after_prices if row[2] != "Video"] == other_prices_before
    assert after_vats == before_vats


def test_ku_mixed_heights_load_change_save_and_preserve_without_fields(
    pdf_app, monkeypatch, tmp_path
):
    from app import db
    from app.models.billing_config import BillingPrice

    app, period_id = pdf_app
    _seed_ku_save_matrix(app, period_id)
    before_prices, before_vats = _net_display_snapshot(app, period_id)
    other_prices_before = [row for row in before_prices if row[2] != "TD"]
    client = _admin_client(app)
    prices = {1500: "45.00", 3000: "75.00", 4000: "-89.25"}
    labels = {"gross": "Bruttopreis", "net": "Nettopreis"}

    def assert_pdf_bases(expected):
        with monkeypatch.context() as context:
            _response, _html, document = _render_route_pdf(
                app, period_id, context, tmp_path=tmp_path
            )
        rows = _row_texts(document, "data-status-code", "TD")
        assert len(rows) == 1
        assert "Unterschiedlich je Höhe" in rows[0]
        for height, basis in expected.items():
            assert f"{height} m: {labels[basis]}" in rows[0]
        assert "(37,82 € netto)" in rows[0]
        assert "(63,03 € netto)" in rows[0]
        assert "(-75,00 € netto)" in rows[0]

    initial_bases = {1500: "gross", 3000: "net", 4000: "gross"}
    initial_html = client.get(f"/pricing/?period_id={period_id}").get_data(as_text=True)
    for height, basis in initial_bases.items():
        _selected_option(initial_html, f"ku_credit_basis_TD_{height}", basis)
    assert 'name="ku_credit_basis_TD"' not in initial_html
    _selected_option(initial_html, "ku_credit_basis_Video", "gross")
    assert "ku-payout-column" in initial_html
    assert "vat-column" in initial_html
    assert "(37,82 € netto)" in initial_html
    assert_pdf_bases(initial_bases)

    changed_bases = {1500: "net", 3000: "gross", 4000: "net"}
    response = client.post("/pricing/save", data=_ku_save_data(
        period_id,
        "TD",
        "19.00",
        prices,
        {
            f"ku_credit_basis_TD_{height}": basis
            for height, basis in changed_bases.items()
        },
    ))
    assert response.status_code == 302, response.get_data(as_text=True)

    with app.app_context():
        rows = (
            BillingPrice.query
            .filter_by(period_id=period_id, status_code="TD")
            .order_by(BillingPrice.height_m)
            .all()
        )
        assert [row.ku_credit_payout_basis for row in rows] == [
            changed_bases[row.height_m] for row in rows
        ]
        assert [row.price_eur for row in rows] == [
            Decimal(prices[row.height_m]) for row in rows
        ]

    reloaded_html = client.get(f"/pricing/?period_id={period_id}").get_data(as_text=True)
    for height, basis in changed_bases.items():
        _selected_option(reloaded_html, f"ku_credit_basis_TD_{height}", basis)
    assert "(37,82 € netto)" in reloaded_html
    assert_pdf_bases(changed_bases)

    # Ohne KU-Felder darf die allgemeine Preis-Speicherung nichts zurücksetzen.
    response = client.post("/pricing/save", data=_ku_save_data(
        period_id, "TD", "19.00", prices, {}
    ))
    assert response.status_code == 302, response.get_data(as_text=True)
    with app.app_context():
        rows = (
            BillingPrice.query
            .filter_by(period_id=period_id, status_code="TD")
            .order_by(BillingPrice.height_m)
            .all()
        )
        assert [row.ku_credit_payout_basis for row in rows] == [
            changed_bases[row.height_m] for row in rows
        ]

    after_prices, after_vats = _net_display_snapshot(app, period_id)
    assert [row for row in after_prices if row[2] != "TD"] == other_prices_before
    assert after_vats == before_vats


def test_pdf_separates_two_matrices_and_ignores_central_active_matrix(
    pdf_app, monkeypatch
):
    from app import db
    from app.models.billing_config import BillingPrice, BillingPricePeriod
    from app.models.course import Course, CoursePrice
    from app.models.pricing_special_status import (
        PricingSpecialStatus,
        PricingSpecialStatusPrice,
    )

    app, period_a_id = pdf_app
    with app.app_context():
        period_a = db.session.get(BillingPricePeriod, period_a_id)
        period_a.name = "Matrix A – historisch"
        period_a.valid_from = date(2020, 1, 1)
        period_a.valid_to = date(2021, 12, 31)
        period_a.is_homebase_default = False
        period_a.membership_fee_normal = Decimal("101.01")
        period_a.membership_fee_reduced = Decimal("51.01")
        period_a.orga_fee_eur = Decimal("10.01")

        period_b = BillingPricePeriod(
            name="Matrix B – zentral aktiv",
            valid_from=date(2026, 1, 1),
            valid_to=None,
            is_homebase_default=True,
            membership_fee_normal=Decimal("202.02"),
            membership_fee_reduced=Decimal("52.02"),
            orga_fee_eur=Decimal("20.02"),
        )
        db.session.add(period_b)
        db.session.flush()
        period_b_id = period_b.id

        course_a = Course(
            code="matrix_a_history", name="Historischer Kurs nur Matrix A",
            jumps=1, student_status="", is_active=False, sort_order=910,
        )
        course_b = Course(
            code="matrix_b_history", name="Historischer Kurs nur Matrix B",
            jumps=1, student_status="", is_active=False, sort_order=911,
        )
        special_a = PricingSpecialStatus(
            name="Sonderstatus nur Matrix A",
            description="Nur in A gespeichert", is_active=False,
        )
        special_b = PricingSpecialStatus(
            name="Sonderstatus nur Matrix B",
            description="Nur in B gespeichert", is_active=False,
        )
        db.session.add_all([course_a, course_b, special_a, special_b])
        db.session.flush()
        db.session.add_all([
            CoursePrice(
                period_id=period_a_id, course_id=course_a.id,
                price_eur=Decimal("111.13"), vat_rate=Decimal("7.00"),
            ),
            CoursePrice(
                period_id=period_b_id, course_id=course_b.id,
                price_eur=Decimal("222.23"), vat_rate=Decimal("19.00"),
            ),
            PricingSpecialStatusPrice(
                period_id=period_a_id, special_status_id=special_a.id,
                height_m=4000, price_eur=Decimal("11.11"),
            ),
            PricingSpecialStatusPrice(
                period_id=period_b_id, special_status_id=special_b.id,
                height_m=4000, price_eur=Decimal("22.22"),
            ),
            BillingPrice(
                period_id=period_a_id, status_code="TD", height_m=3000,
                price_eur=Decimal("33.33"), ku_credit_payout_basis="gross",
            ),
            BillingPrice(
                period_id=period_b_id, status_code="TD", height_m=3000,
                price_eur=Decimal("44.44"), ku_credit_payout_basis="net",
            ),
        ])
        db.session.commit()

    with monkeypatch.context() as context:
        _response_a, _html_a, document_a = _render_route_pdf(
            app, period_a_id, context
        )
    with monkeypatch.context() as context:
        _response_b, _html_b, document_b = _render_route_pdf(
            app, period_b_id, context
        )

    text_a = _document_text(document_a)
    text_b = _document_text(document_b)
    assert "Matrix-ID: 7" in text_a
    assert "Matrix A – historisch" in text_a
    assert "Historischer Kurs nur Matrix A" in text_a
    assert "111,13 €" in text_a
    assert "Sonderstatus nur Matrix A" in text_a
    assert "11,11 €" in text_a
    assert "101,01 €" in text_a
    assert "33,33 €" in text_a
    assert "Matrix B – zentral aktiv" not in text_a
    assert "Historischer Kurs nur Matrix B" not in text_a
    assert "Sonderstatus nur Matrix B" not in text_a
    assert "222,23 €" not in text_a
    assert "202,02 €" not in text_a
    assert "22,22 €" not in text_a
    assert "44,44 €" not in text_a
    ku_a = _row_texts(document_a, "data-status-code", "TD")
    assert len(ku_a) == 1
    assert "Bruttopreis" in ku_a[0] and "33,33 €" in ku_a[0]
    assert "KU-Auszahlungsbasis" not in text_a

    assert f"Matrix-ID: {period_b_id}" in text_b
    assert "Matrix B – zentral aktiv" in text_b
    assert "Historischer Kurs nur Matrix B" in text_b
    assert "222,23 €" in text_b
    assert "Sonderstatus nur Matrix B" in text_b
    assert "22,22 €" in text_b
    assert "202,02 €" in text_b
    assert "44,44 €" in text_b
    assert "Matrix A – historisch" not in text_b
    assert "Historischer Kurs nur Matrix A" not in text_b
    assert "Sonderstatus nur Matrix A" not in text_b
    assert "111,13 €" not in text_b
    assert "101,01 €" not in text_b
    assert "11,11 €" not in text_b
    assert "33,33 €" not in text_b
    ku_b = _row_texts(document_b, "data-status-code", "TD")
    assert len(ku_b) == 1
    assert "Nettopreis" in ku_b[0] and "44,44 €" in ku_b[0]
    assert "KU-Auszahlungsbasis" not in text_b


def test_pdf_export_works_without_normal_jump_prices(
    pdf_app, monkeypatch, tmp_path
):
    from app import db
    from app.models.billing_config import BillingPrice, BillingPricePeriod
    from app.models.course import Course, CoursePrice

    app, period_id = pdf_app
    with app.app_context():
        period = db.session.get(BillingPricePeriod, period_id)
        period.name = "Matrix nur mit Kurspreisen"
        period.valid_from = date(2026, 2, 1)
        period.valid_to = None
        period.membership_fee_normal = None
        period.membership_fee_reduced = None
        period.orga_fee_eur = None
        course = Course(
            code="only_course", name="Einziger Kurs ohne Sprungpreise",
            jumps=2, student_status="", is_active=True, sort_order=920,
        )
        db.session.add(course)
        db.session.flush()
        db.session.add(CoursePrice(
            period_id=period_id,
            course_id=course.id,
            price_eur=Decimal("456.00"),
            vat_rate=Decimal("7.00"),
        ))
        db.session.commit()
        assert BillingPrice.query.filter_by(period_id=period_id).count() == 0

    response, _html, document = _render_route_pdf(
        app, period_id, monkeypatch, tmp_path=tmp_path
    )
    text = _document_text(document)
    assert response.status_code == 200
    assert "Matrix-ID: 7" in text
    assert "Matrix nur mit Kurspreisen" in text
    assert "Gültigkeitsende: unbefristet" in text
    course_row = _row_texts(document, "data-course-code", "only_course")[0]
    assert "456,00 €" in course_row
    assert "7,00 %" in course_row

    for fee_type in ("normal", "reduced"):
        fee_row = _row_texts(document, "data-membership-fee", fee_type)[0]
        assert "nicht eingerichtet" in fee_row
        assert "0,00 €" not in fee_row
    orga_row = _row_texts(document, "data-orga-config", "missing")[0]
    assert orga_row.count("nicht eingerichtet") >= 3
    assert "0,00 €" not in orga_row
    assert "KU-Auszahlungsbasis" not in text
    assert "Auszahlungsbasis" not in text

    with app.app_context():
        assert BillingPrice.query.filter_by(period_id=period_id).count() == 0


def test_multipage_pdf_repeats_headers_and_preserves_rows(
    pdf_app, monkeypatch, tmp_path
):
    from app import db
    from app.models.course import Course, CoursePrice
    from weasyprint.formatting_structure.boxes import TextBox

    app, period_id = pdf_app
    expected_names = {}
    with app.app_context():
        courses = []
        for index in range(60):
            code = f"bulk_{index:02d}"
            name = (
                f"Langkurs {index:02d} mit ausführlicher Beschreibung "
                "für sichere Zeilenumbrüche in der PDF-Tabelle"
            )
            expected_names[code] = name
            courses.append(Course(
                code=code,
                name=name,
                jumps=1,
                student_status="",
                is_active=True,
                sort_order=1000 + index,
            ))
        db.session.add_all(courses)
        db.session.flush()
        db.session.add_all([
            CoursePrice(
                period_id=period_id,
                course_id=course.id,
                price_eur=Decimal("1000.00") + Decimal(index),
                vat_rate=Decimal("19.00"),
            )
            for index, course in enumerate(courses)
        ])
        db.session.commit()

    response, _html, document = _render_route_pdf(
        app, period_id, monkeypatch, tmp_path=tmp_path
    )
    assert response.data.startswith(b"%PDF")
    assert len(document.pages) >= 2
    _assert_pdf_geometry(document)

    course_table_pages = set()
    course_row_pages = {}
    heading_count = 0
    for page_index, page in enumerate(document.pages):
        text_boxes = [
            box for box in page._page_box.descendants()
            if isinstance(box, TextBox) and box.text.strip()
        ]
        for box in page._page_box.descendants():
            element = getattr(box, "element", None)
            if element is None:
                continue

            if (
                box.element_tag == "table"
                and element.get("data-pdf-table") == "courses"
            ):
                course_table_pages.add(page_index)
                headers = [
                    child for child in box.descendants()
                    if child.element_tag == "thead"
                ]
                assert headers, f"Tabellenkopf fehlt auf Seite {page_index + 1}"
                header_text = " ".join(_box_text(header) for header in headers)
                assert "Ausbildungskurs" in header_text
                assert "Kurspreis brutto" in header_text
                assert "Status" in header_text

            if box.element_tag == "tr":
                code = element.get("data-course-code") or ""
                if code in expected_names:
                    assert code not in course_row_pages, (
                        f"Kurszeile {code} wurde geteilt oder dupliziert"
                    )
                    row_text = _box_text(box)
                    assert expected_names[code] in row_text
                    course_row_pages[code] = page_index

            if box.element_tag == "h2":
                heading_count += 1
                following_text = [
                    text for text in text_boxes
                    if text.position_y > box.position_y + box.height + 0.1
                ]
                assert following_text, (
                    f"Überschrift steht allein am Ende von Seite {page_index + 1}: "
                    f"{_box_text(box)}"
                )

    assert len(course_table_pages) >= 2
    assert len(course_row_pages) == 60
    assert heading_count >= 6
    assert (tmp_path / "preismatrix_7.pdf").is_file()


@pytest.mark.parametrize(
    "query,expected_status,expected_message",
    [
        ("", 400, "gültige period_id erforderlich"),
        ("?period_id=abc", 400, "gültige period_id erforderlich"),
        ("?period_id=0", 400, "gültige period_id erforderlich"),
        ("?period_id=999999", 404, "Preismatrix mit der ID 999999"),
    ],
)
def test_pdf_requires_explicit_valid_period_id(
    pdf_app, monkeypatch, query, expected_status, expected_message
):
    app, _period_id = pdf_app

    def active_matrix_fallback_forbidden():
        raise AssertionError("Aktive Matrix darf nicht als PDF-Fallback dienen")

    monkeypatch.setattr(
        "app.routes.pricing.get_active_work_period",
        active_matrix_fallback_forbidden,
    )
    response = _admin_client(app).get(f"/pricing/price-list.pdf{query}")

    assert response.status_code == expected_status
    assert expected_message in response.get_data(as_text=True)
    assert not response.data.startswith(b"%PDF")


def test_price_list_filename_is_short_and_stable(pdf_app):
    from app.routes.pricing import _price_list_filename

    assert _price_list_filename(
        "Dessau Saison ab August 2026 Kleinunternehmer brutt / netto"
    ) == "Dessau_Saison_ab_August_2026"
    assert _price_list_filename("Standardpreisliste ab 01.08.2026") == "Standardpreisliste_ab_01_08_2026"
    assert _price_list_filename("Saison 2026/2027") == "Saison_2026_2027"
    # Leerer Name -> Fallback (kein Crash, kein leerer Dateiname)
    assert _price_list_filename("") == "Preisliste"

