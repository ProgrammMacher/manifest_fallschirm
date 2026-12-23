from datetime import date, datetime
from decimal import Decimal

import pytest


@pytest.fixture()
def numbering_app(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime / "manifest_test.db"))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")

    from app import create_app, db

    app = create_app()
    app.config["TESTING"] = True
    with app.app_context():
        db.session.remove()
        db.drop_all()
        db.create_all()

    yield app

    with app.app_context():
        db.session.remove()


def _seed_numbering_data(db):
    """2 Loads, 3 Sprung-Einträge, 2 Schirmmiete-Items, 2 Orga-Items, 1 manuelle Rechnung."""
    from app.models.aircraft import Aircraft
    from app.models.billing_config import (
        BillingConfig,
        BillingOrgaRule,
        BillingPrice,
        BillingPricePeriod,
    )
    from app.models.flugplatz import Flugplatz
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person
    from app.models.status_definition import StatusDefinition

    db.session.add(
        BillingConfig(
            company_name="Test GmbH",
            street="Testweg 1",
            zip_code="12345",
            city="Dessau",
            canopy_rent_member_eur=Decimal("15.00"),
            canopy_rent_member_max_count=3,
            canopy_rent_member_vat_rate=Decimal("7.00"),
            canopy_rent_partner_member_eur=Decimal("15.00"),
            canopy_rent_partner_member_max_count=3,
            canopy_rent_partner_member_vat_rate=Decimal("7.00"),
            canopy_rent_guest_eur=Decimal("20.00"),
            canopy_rent_guest_max_count=3,
            canopy_rent_guest_vat_rate=Decimal("7.00"),
            canopy_rent_tm_eur=Decimal("25.00"),
            canopy_rent_tm_max_count=50,
            canopy_rent_tm_vat_rate=Decimal("19.00"),
        )
    )

    period = BillingPricePeriod(
        name="P1",
        valid_from=date(2020, 1, 1),
        valid_to=None,
        orga_fee_eur=Decimal("30.00"),
        orga_fee_mode="period",
        orga_fee_vat_strategy="max_status",
    )
    db.session.add(period)
    db.session.flush()

    for code, price in (("Verein", "20.00"), ("Gast", "25.00"), ("TD", "30.00")):
        db.session.add(
            BillingPrice(
                period_id=period.id,
                status_code=code,
                height_m=4000,
                price_eur=Decimal(price),
            )
        )
    db.session.add(BillingOrgaRule(period_id=period.id, status_code="TD", apply_orga=False))

    for code, sort_order in (("Verein", 10), ("Gast", 20), ("TD", 30)):
        db.session.add(
            StatusDefinition(
                code=code,
                label=code,
                sort_order=sort_order,
                vat_rate=Decimal("19.00"),
                is_active=True,
                valid_from=datetime(2020, 1, 1),
            )
        )

    airfield = Flugplatz(name="Testplatz", active=True)
    aircraft = Aircraft(type="Cessna", registration="D-NUM", seats=4, default_height=4000, active=True)
    db.session.add_all([airfield, aircraft])

    anna = Person(first_name="Anna", last_name="Alpha", phone="111", weight_kg=80)
    bernd = Person(first_name="Bernd", last_name="Beta", phone="222", weight_kg=75)
    carl = Person(first_name="Carl", last_name="Gamma", phone="333", weight_kg=85)
    db.session.add_all([anna, bernd, carl])
    db.session.flush()

    load1 = Load(
        load_number=1,
        height_m=4000,
        status="completed",
        actual_time=datetime(2026, 6, 1, 10, 0),
        airfield_id=airfield.id,
        aircraft_id=aircraft.id,
        pricing_model_id=period.id,
    )
    load2 = Load(
        load_number=2,
        height_m=4000,
        status="completed",
        actual_time=datetime(2026, 6, 2, 10, 0),
        airfield_id=airfield.id,
        aircraft_id=aircraft.id,
        pricing_model_id=period.id,
    )
    db.session.add_all([load1, load2])
    db.session.flush()

    db.session.add_all(
        [
            LoadEntry(load_id=load1.id, person_id=anna.id, height_m=4000, status_code="Verein", gear_rental=False),
            LoadEntry(load_id=load1.id, person_id=bernd.id, height_m=4000, status_code="Gast", gear_rental=True),
            LoadEntry(load_id=load2.id, person_id=carl.id, height_m=4000, status_code="TD", gear_rental=True),
        ]
    )

    invoice = Invoice(
        person_id=anna.id,
        stage="final",
        service_date=date(2026, 6, 1),
        invoice_year=2026,
        seq_number=199,
        manual_title="Beitragsrechnung 2027",
    )
    db.session.add(invoice)
    db.session.flush()
    db.session.add(
        InvoiceItem(
            invoice_id=invoice.id,
            load_entry_id=None,
            amount=Decimal("100.00"),
            net_amount=Decimal("100.00"),
            vat_amount=Decimal("0.00"),
            vat_rate=Decimal("0.00"),
            description="Mitgliedsbeitrag 2027",
            item_source="manual",
        )
    )
    db.session.commit()


def _admin_client(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    return client


def _segment(html, start_marker, end_marker="</table>"):
    start = html.index(start_marker)
    end = html.index(end_marker, start)
    return html[start:end]


def _assert_sequence(segment, expected_count):
    for n in range(1, expected_count + 1):
        assert f'<td class="text-muted">{n}</td>' in segment, f"Nummer {n} fehlt"
    assert f'<td class="text-muted">{expected_count + 1}</td>' not in segment


def _header_th_count(segment):
    thead = segment.split("<thead", 1)[1].split("</thead>", 1)[0]
    return thead.count("<th")


def _first_row_td_count(segment):
    tbody = segment.split("<tbody", 1)[1]
    first_row = tbody.split("<tr>", 1)[1].split("</tr>", 1)[0]
    return first_row.count("<td")


def test_statistics_tables_have_running_row_numbers(numbering_app):
    from app import db

    with numbering_app.app_context():
        _seed_numbering_data(db)

    html = _admin_client(numbering_app).get("/loads/statistics").get_data(as_text=True)

    # Durchgeführte Loads (2 Loads)
    loads_seg = _segment(
        html,
        '<table class="table table-striped table-hover align-middle" id="statsTable">',
    )
    assert '<th style="width: 3.5rem;">Nr.</th>' in loads_seg
    _assert_sequence(loads_seg, 2)
    assert _header_th_count(loads_seg) == _first_row_td_count(loads_seg)

    # 3 sortierbare Tabellen: Gefilterte Positionen (3 Sprünge + 1 manuell = 4),
    # Schirmmiete (2), Orga (2)
    marker = '<table class="table table-sm table-striped align-middle sortable-table">'
    segments = []
    pos = 0
    while True:
        start = html.find(marker, pos)
        if start == -1:
            break
        end = html.find("</table>", start)
        segments.append(html[start:end])
        pos = end

    assert len(segments) == 3
    expected = [4, 2, 2]
    for seg, count, colspan in zip(segments, expected, (9, 7, 7)):
        assert '<th style="width: 3.5rem;">Nr.</th>' in seg
        # Nr.-Spalte ist nicht sortierbar
        assert '<th style="width: 3.5rem;" class="sortable"' not in seg
        _assert_sequence(seg, count)
        assert _header_th_count(seg) == _first_row_td_count(seg)
        # Footer-Colspans bleiben erhalten; negative Nullzeilen sind ausgeblendet.
        for label in ("Positive Beträge", "Saldo"):
            assert f'colspan="{colspan}" class="text-end">{label}' in seg
        assert "Negative Beträge" not in seg


def test_pdf_tables_have_running_row_numbers(numbering_app, monkeypatch):
    from app import db
    from app.routes import load as load_routes

    with numbering_app.app_context():
        _seed_numbering_data(db)

    captured = {}

    def _fake_generate_pdf_from_html(html, **kwargs):
        captured["html"] = html
        return b"%PDF-1.4 test", None

    monkeypatch.setattr(load_routes, "generate_pdf_from_html", _fake_generate_pdf_from_html)

    response = _admin_client(numbering_app).get("/loads/statistics/report.pdf")
    assert response.status_code == 200
    html = captured["html"]

    # Load-Übersicht (2 Loads)
    loads_seg = _segment(html, "Load-Übersicht")
    assert '<th style="width: 6%;">Nr.</th>' in loads_seg
    _assert_sequence(loads_seg, 2)

    # Gefilterte Positionen (4 Zeilen inkl. manueller Rechnung)
    detail_seg = _segment(html, '<table class="detail-table">')
    assert '<th style="width: 3.5%;">Nr.</th>' in detail_seg
    _assert_sequence(detail_seg, 4)
    summary_seg = _segment(html, 'data-statistics-summary="positions"')
    for label in ("Positive Beträge", "Saldo"):
        assert label in summary_seg
    assert "Negative Beträge" not in summary_seg

    # Zusatzpositionen Schirmmiete (2)
    rental_seg = _segment(html, "Zusatzpositionen Fallschirmmiete")
    assert '<th style="width: 6%;">Nr.</th>' in rental_seg
    _assert_sequence(rental_seg, 2)

    # Zusatzpositionen Organisationspauschale (2)
    orga_seg = _segment(html, "Zusatzpositionen Organisationspauschale")
    assert '<th style="width: 6%;">Nr.</th>' in orga_seg
    _assert_sequence(orga_seg, 2)
