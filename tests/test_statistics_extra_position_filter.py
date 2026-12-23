from datetime import date, datetime
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict


@pytest.fixture()
def statistics_app(tmp_path, monkeypatch):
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


def _seed_statistics_data(db):
    """Erzeugt eine Datenbasis mit klar getrennten Zusatzpositionen:

    - Anna Alpha (Verein, ohne Schirmmiete)  → Orga 30,00 €, keine Miete
    - Bernd Beta (Gast, mit Schirmmiete)     → Orga 30,00 €, Miete Gast 20,00 €
    - Carl Gamma (TD, mit Schirmmiete)       → keine Orga (Regel apply_orga=False), Miete TM 25,00 €

    Load 1 (01.06.2026): Anna + Bernd
    Load 2 (02.06.2026): Carl
    """
    from app.models.aircraft import Aircraft
    from app.models.billing_config import (
        BillingConfig,
        BillingOrgaRule,
        BillingPrice,
        BillingPricePeriod,
    )
    from app.models.flugplatz import Flugplatz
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

    # TD ist von der Orga ausgenommen (aber Schirmmiete-fähig).
    db.session.add(BillingOrgaRule(period_id=period.id, status_code="TD", apply_orga=False))

    for code, sort_order in (
        ("Verein", 10),
        ("Gast", 20),
        ("TD", 30),
        ("Orga", 100),
        ("Miete Gast", 100),
        ("Miete Verein", 100),
        ("Miete Tandemmaster", 100),
    ):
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
    aircraft = Aircraft(type="Cessna", registration="D-FILT", seats=4, default_height=4000, active=True)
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
            LoadEntry(
                load_id=load1.id,
                person_id=anna.id,
                height_m=4000,
                status_code="Verein",
                gear_rental=False,
            ),
            LoadEntry(
                load_id=load1.id,
                person_id=bernd.id,
                height_m=4000,
                status_code="Gast",
                gear_rental=True,
            ),
            LoadEntry(
                load_id=load2.id,
                person_id=carl.id,
                height_m=4000,
                status_code="TD",
                gear_rental=True,
            ),
        ]
    )
    db.session.commit()
    return {
        "anna_id": anna.id,
        "bernd_id": bernd.id,
        "carl_id": carl.id,
        "anna_name": anna.full_name,
        "bernd_name": bernd.full_name,
        "carl_name": carl.full_name,
        "load1_id": load1.id,
        "load2_id": load2.id,
    }


def _statistics_context(app, args=None):
    from app.routes.load import _build_statistics_context

    with app.test_request_context("/loads/statistics"):
        return _build_statistics_context(MultiDict(args or []))


def _admin_client(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    return client


def test_status_filter_excludes_extra_position_codes(statistics_app):
    from app import db

    with statistics_app.app_context():
        _seed_statistics_data(db)

    context = _statistics_context(statistics_app)
    codes = [s.code for s in context["statuses"]]

    assert "Verein" in codes
    assert "Gast" in codes
    assert "TD" in codes
    for billing_code in ("Orga", "Miete Gast", "Miete Verein", "Miete Tandemmaster"):
        assert billing_code not in codes

    html = _admin_client(statistics_app).get("/loads/statistics").get_data(as_text=True)
    form = html.split('id="statisticsFilterForm"', 1)[1].split("</form>", 1)[0]
    assert 'name="extra_type"' not in form
    assert 'id="extraTypeOrga"' not in form
    assert 'id="extraTypeSchirmmiete"' not in form
    assert 'value="orga"' not in form
    assert 'value="schirmmiete"' not in form
    assert 'value="Orga"' not in html
    assert 'value="Miete Gast"' not in html
    assert 'value="Miete Verein"' not in html
    assert 'value="Miete Tandemmaster"' not in html


def test_orga_filter_restricts_statistics_to_orga_persons(statistics_app):
    from app import db

    with statistics_app.app_context():
        ids = _seed_statistics_data(db)

    context = _statistics_context(statistics_app, [("extra_type", "orga")])

    # Nur Personen/Loads, die tatsächlich Orga verursacht haben (Anna + Bernd)
    matched_ids = {row["person_id"] for row in context["matched_entries"]}
    assert matched_ids == {ids["anna_id"], ids["bernd_id"]}
    assert context["total_loads"] == 1
    assert [l.id for l in context["loads"]] == [ids["load1_id"]]

    ranking_ids = {row["person_id"] for row in context["jumper_ranking"]}
    assert ranking_ids == {ids["anna_id"], ids["bernd_id"]}
    assert {row["person_name"] for row in context["jumper_ranking"]} == {
        ids["anna_name"],
        ids["bernd_name"],
    }
    assert ids["carl_name"] not in {row["person_name"] for row in context["jumper_ranking"]}

    # Summen auf reduzierter Datenbasis
    assert len(context["extra_orga_items"]) == 2
    assert context["extra_orga_sum_gross"] == Decimal("60.00")
    # Bernd Beta hat zusätzlich Schirmmiete – bleibt Teil der gefilterten Basis
    assert len(context["extra_rental_items"]) == 1
    assert context["extra_rental_sum_gross"] == Decimal("20.00")
    # Sprünge Anna 20 € + Bernd 25 € + Orga 60 € + Miete 20 €
    assert context["gross_sum_total"] == Decimal("125.00")
    assert context["extra_position_no_results"] is False
    assert "Zusatzpositionen: Organisationspauschale" in context["print_filter_summary"]


def test_schirmmiete_filter_restricts_statistics_to_rental_persons(statistics_app):
    from app import db

    with statistics_app.app_context():
        ids = _seed_statistics_data(db)

    context = _statistics_context(statistics_app, [("extra_type", "schirmmiete")])

    # Nur Personen mit Schirmmiete (Bernd + Carl) → Load 1 + Load 2
    matched_ids = {row["person_id"] for row in context["matched_entries"]}
    assert matched_ids == {ids["bernd_id"], ids["carl_id"]}
    assert context["total_loads"] == 2
    assert {l.id for l in context["loads"]} == {ids["load1_id"], ids["load2_id"]}

    ranking_names = {row["person_name"] for row in context["jumper_ranking"]}
    assert ranking_names == {ids["bernd_name"], ids["carl_name"]}
    assert ids["anna_name"] not in ranking_names

    assert len(context["extra_rental_items"]) == 2
    assert context["extra_rental_sum_gross"] == Decimal("45.00")
    # Nur Bernd (Gast) hat Orga; Carl (TD) ist per Orga-Regel ausgenommen
    assert len(context["extra_orga_items"]) == 1
    assert context["extra_orga_sum_gross"] == Decimal("30.00")
    assert context["extra_position_no_results"] is False


def test_extra_type_combination_uses_union(statistics_app):
    from app import db

    with statistics_app.app_context():
        ids = _seed_statistics_data(db)

    context = _statistics_context(
        statistics_app,
        [("extra_type", "orga"), ("extra_type", "schirmmiete")],
    )

    matched_ids = {row["person_id"] for row in context["matched_entries"]}
    assert matched_ids == {ids["anna_id"], ids["bernd_id"], ids["carl_id"]}
    assert context["total_loads"] == 2
    assert len(context["extra_orga_items"]) == 2
    assert context["extra_orga_sum_gross"] == Decimal("60.00")
    assert len(context["extra_rental_items"]) == 2
    assert context["extra_rental_sum_gross"] == Decimal("45.00")
    assert context["selected_extra_types"] == ["orga", "schirmmiete"]


def test_status_and_extra_type_filters_combine(statistics_app):
    from app import db

    with statistics_app.app_context():
        ids = _seed_statistics_data(db)

    context = _statistics_context(
        statistics_app,
        [("status_code", "Gast"), ("extra_type", "orga")],
    )

    assert [row["status"] for row in context["matched_entries"]] == ["Gast"]
    assert {row["person_id"] for row in context["matched_entries"]} == {ids["bernd_id"]}
    assert context["total_loads"] == 1
    assert {row["person_name"] for row in context["jumper_ranking"]} == {ids["bernd_name"]}
    assert len(context["extra_orga_items"]) == 1
    assert context["extra_orga_sum_gross"] == Decimal("30.00")
    assert context["extra_rental_sum_gross"] == Decimal("20.00")
    assert context["extra_position_no_results"] is False


def test_status_filter_without_extra_type_keeps_existing_behavior(statistics_app):
    from app import db

    with statistics_app.app_context():
        _seed_statistics_data(db)

    context = _statistics_context(statistics_app, [("status_code", "Gast")])

    assert context["extra_position_no_results"] is False
    assert context["selected_extra_types"] == []
    assert [row["status"] for row in context["matched_entries"]] == ["Gast"]
    assert context["total_loads"] == 1
    assert context["extra_orga_sum_gross"] == Decimal("30.00")
    assert context["extra_rental_sum_gross"] == Decimal("20.00")


def test_extra_type_without_selection_keeps_all_data(statistics_app):
    from app import db

    with statistics_app.app_context():
        _seed_statistics_data(db)

    context = _statistics_context(statistics_app)

    assert context["extra_position_no_results"] is False
    assert context["selected_extra_types"] == []
    assert context["total_loads"] == 2
    assert context["total_entries"] == 3
    assert len(context["extra_orga_items"]) == 2
    assert context["extra_orga_sum_gross"] == Decimal("60.00")
    assert len(context["extra_rental_items"]) == 2
    assert context["extra_rental_sum_gross"] == Decimal("45.00")


def test_extra_type_no_results_shows_message_block_only(statistics_app):
    from app import db

    with statistics_app.app_context():
        _seed_statistics_data(db)

    context = _statistics_context(
        statistics_app,
        [("extra_type", "orga"), ("from", "2099-01-01")],
    )

    assert context["extra_position_no_results"] is True
    assert context["total_loads"] == 0
    assert context["matched_entries"] == []
    assert context["jumper_ranking"] == []
    assert context["extra_orga_items"] == []
    assert context["extra_rental_items"] == []
    assert context["gross_sum_total"] == Decimal("0.00")

    html = _admin_client(statistics_app).get(
        "/loads/statistics?extra_type=orga&from=2099-01-01"
    ).get_data(as_text=True)
    assert (
        "Für die gewählten Zusatzpositionen wurden keine passenden Personen oder Positionen gefunden."
        in html
    )
    assert "Bitte erweitern Sie den Zeitraum oder ändern Sie die Filter." in html
    # Filterformular bleibt sichtbar, Statistikbereiche werden nicht gerendert
    assert "Status (Mehrfachauswahl)" in html
    assert "Durchgeführte Loads" not in html
    assert '<h5 class="fw-bold mb-1">Springer-Ranking</h5>' not in html
    assert "Gefilterte Positionen" not in html
    assert "Zusatzpositionen – Schirmmiete" not in html
    assert "Zusatzpositionen – Organisationspauschale" not in html
    assert "CSV Export" not in html


def test_extra_type_filter_applies_to_csv_and_xlsx_exports(statistics_app):
    import io

    from openpyxl import load_workbook

    from app import db

    with statistics_app.app_context():
        ids = _seed_statistics_data(db)

    client = _admin_client(statistics_app)

    csv_resp = client.get("/loads/statistics/export.csv?extra_type=orga")
    assert csv_resp.status_code == 200
    csv_text = csv_resp.data.decode("utf-8-sig", errors="ignore")
    assert ids["anna_name"] in csv_text
    assert ids["bernd_name"] in csv_text
    assert ids["carl_name"] not in csv_text

    xlsx_resp = client.get("/loads/statistics/export.xlsx?extra_type=orga")
    assert xlsx_resp.status_code == 200
    wb = load_workbook(io.BytesIO(xlsx_resp.data))
    ws = wb.active
    values_text = "\n".join(
        " ".join("" if cell is None else str(cell) for cell in row)
        for row in ws.iter_rows(values_only=True)
    )
    assert ids["anna_name"] in values_text
    assert ids["bernd_name"] in values_text
    assert ids["carl_name"] not in values_text


def test_pdf_report_applies_extra_type_filter(statistics_app, monkeypatch):
    from app import db
    from app.routes import load as load_routes

    with statistics_app.app_context():
        ids = _seed_statistics_data(db)

    captured = {}

    def _fake_generate_pdf_from_html(html, **kwargs):
        captured["html"] = html
        return b"%PDF-1.4 test", None

    monkeypatch.setattr(load_routes, "generate_pdf_from_html", _fake_generate_pdf_from_html)

    response = _admin_client(statistics_app).get("/loads/statistics/report.pdf?extra_type=orga")
    assert response.status_code == 200
    assert response.headers.get("Content-Type", "").startswith("application/pdf")
    assert response.data.startswith(b"%PDF")

    html = captured["html"]
    assert "Zusatzpositionen: Organisationspauschale" in html
    assert ids["anna_name"] in html
    assert ids["bernd_name"] in html
    assert ids["carl_name"] not in html


def test_pdf_report_no_results_shows_hint(statistics_app, monkeypatch):
    from app import db
    from app.routes import load as load_routes

    with statistics_app.app_context():
        _seed_statistics_data(db)

    captured = {}

    def _fake_generate_pdf_from_html(html, **kwargs):
        captured["html"] = html
        return b"%PDF-1.4 test", None

    monkeypatch.setattr(load_routes, "generate_pdf_from_html", _fake_generate_pdf_from_html)

    response = _admin_client(statistics_app).get(
        "/loads/statistics/report.pdf?extra_type=orga&from=2099-01-01"
    )
    assert response.status_code == 200
    html = captured["html"]
    assert (
        "Für die gewählten Zusatzpositionen wurden keine passenden Personen oder Positionen gefunden."
        in html
    )


def _add_pricing_period(db, *, name, orga_fee_eur, apply_orga_rules=None):
    from app.models.billing_config import BillingOrgaRule, BillingPrice, BillingPricePeriod

    period = BillingPricePeriod(
        name=name,
        valid_from=date(2021, 1, 1),
        valid_to=None,
        orga_fee_eur=Decimal(orga_fee_eur),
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
    for code, apply_value in (apply_orga_rules or {}).items():
        db.session.add(
            BillingOrgaRule(period_id=period.id, status_code=code, apply_orga=apply_value)
        )
    db.session.commit()
    return period


def _add_completed_load(db, person_id, status_code, *, load_number, pricing_model_id, when, gear_rental=False):
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry

    airfield = Flugplatz.query.first()
    aircraft = Aircraft.query.first()
    load = Load(
        load_number=load_number,
        height_m=4000,
        status="completed",
        actual_time=when,
        airfield_id=airfield.id,
        aircraft_id=aircraft.id,
        pricing_model_id=pricing_model_id,
    )
    db.session.add(load)
    db.session.flush()
    db.session.add(
        LoadEntry(
            load_id=load.id,
            person_id=person_id,
            height_m=4000,
            status_code=status_code,
            gear_rental=gear_rental,
        )
    )
    db.session.commit()
    return load.id


def test_orga_filter_excludes_loads_from_non_orga_pricing_model(statistics_app):
    from app import db

    with statistics_app.app_context():
        ids = _seed_statistics_data(db)
        period2 = _add_pricing_period(db, name="P-ohne-orga", orga_fee_eur="0.00")
        load3_id = _add_completed_load(
            db,
            ids["anna_id"],
            "Verein",
            load_number=3,
            pricing_model_id=period2.id,
            when=datetime(2026, 6, 3, 10, 0),
        )

    # Ohne Filter: alle 3 Loads, Orga unverändert 60 € (P2 hat 0 € Orga)
    context_all = _statistics_context(statistics_app)
    assert context_all["total_loads"] == 3
    assert context_all["extra_orga_sum_gross"] == Decimal("60.00")

    # Orga-Filter: Anna hat Orga (aus P1) – Load 3 (P2 mit 0 € Orga) fällt raus
    context = _statistics_context(statistics_app, [("extra_type", "orga")])
    assert context["total_loads"] == 1
    assert [l.id for l in context["loads"]] == [ids["load1_id"]]
    assert load3_id not in {l.id for l in context["loads"]}
    matched_ids = {row["person_id"] for row in context["matched_entries"]}
    assert matched_ids == {ids["anna_id"], ids["bernd_id"]}
    assert context["extra_orga_sum_gross"] == Decimal("60.00")

    # Schirmmiete unverändert: Load 3 hat keine Miete-Person → bleibt draußen
    context_rental = _statistics_context(statistics_app, [("extra_type", "schirmmiete")])
    assert {l.id for l in context_rental["loads"]} == {ids["load1_id"], ids["load2_id"]}
    assert load3_id not in {l.id for l in context_rental["loads"]}

    # Kombination Orga + Schirmmiete: Load 3 ist weder Miete- noch Orga-relevant
    context_both = _statistics_context(
        statistics_app,
        [("extra_type", "orga"), ("extra_type", "schirmmiete")],
    )
    assert {l.id for l in context_both["loads"]} == {ids["load1_id"], ids["load2_id"]}
    assert load3_id not in {l.id for l in context_both["loads"]}


def test_orga_filter_respects_orga_rule_of_pricing_model(statistics_app):
    from app import db

    with statistics_app.app_context():
        ids = _seed_statistics_data(db)
        period2 = _add_pricing_period(
            db,
            name="P-verein-ohne-orga",
            orga_fee_eur="40.00",
            apply_orga_rules={"Verein": False},
        )
        load3_id = _add_completed_load(
            db,
            ids["anna_id"],
            "Verein",
            load_number=3,
            pricing_model_id=period2.id,
            when=datetime(2026, 6, 3, 10, 0),
        )

    context = _statistics_context(statistics_app, [("extra_type", "orga")])
    assert [l.id for l in context["loads"]] == [ids["load1_id"]]
    assert load3_id not in {l.id for l in context["loads"]}
    assert context["extra_orga_sum_gross"] == Decimal("60.00")


def test_orga_filter_handles_load_without_pricing_model(statistics_app):
    from app import db

    with statistics_app.app_context():
        ids = _seed_statistics_data(db)
        load3_id = _add_completed_load(
            db,
            ids["anna_id"],
            "Verein",
            load_number=3,
            pricing_model_id=None,
            when=datetime(2026, 6, 3, 10, 0),
        )

    context = _statistics_context(statistics_app, [("extra_type", "orga")])
    # Legacy-Load ohne pricing_model_id nutzt das am Tag gültige Modell (P1) → bleibt drin
    assert {l.id for l in context["loads"]} == {ids["load1_id"], load3_id}
    assert context["extra_orga_sum_gross"] == Decimal("60.00")
    assert {row["person_id"] for row in context["matched_entries"]} == {
        ids["anna_id"],
        ids["bernd_id"],
    }


def test_orga_filter_with_status_filter_and_non_orga_pricing_model(statistics_app):
    from app import db

    with statistics_app.app_context():
        ids = _seed_statistics_data(db)
        period2 = _add_pricing_period(db, name="P-ohne-orga", orga_fee_eur="0.00")
        load3_id = _add_completed_load(
            db,
            ids["anna_id"],
            "Verein",
            load_number=3,
            pricing_model_id=period2.id,
            when=datetime(2026, 6, 3, 10, 0),
        )

    context = _statistics_context(
        statistics_app,
        [("status_code", "Verein"), ("extra_type", "orga")],
    )
    assert [row["status"] for row in context["matched_entries"]] == ["Verein"]
    assert [l.id for l in context["loads"]] == [ids["load1_id"]]
    assert load3_id not in {l.id for l in context["loads"]}
    assert context["extra_orga_sum_gross"] == Decimal("30.00")


def _add_manual_invoice(db, person_id, *, description="Mitgliedsbeitrag 2027", amount="100.00"):
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem

    invoice = Invoice(
        person_id=person_id,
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
            amount=Decimal(amount),
            net_amount=Decimal(amount),
            vat_amount=Decimal("0.00"),
            vat_rate=Decimal("0.00"),
            description=description,
            item_source="manual",
        )
    )
    db.session.commit()
    return invoice.id


def test_manual_invoices_are_excluded_when_extra_type_filter_active(statistics_app):
    from app import db

    with statistics_app.app_context():
        ids = _seed_statistics_data(db)
        _add_manual_invoice(db, ids["anna_id"])

    # Ohne Zusatzpositionsfilter: manuelle Rechnung ist Teil der Statistik
    context_all = _statistics_context(statistics_app)
    assert context_all["manual_item_count"] == 1
    assert context_all["manual_sum_gross"] == Decimal("100.00")
    assert context_all["manual_invoice_rows"][0]["person_id"] == ids["anna_id"]
    assert context_all["gross_sum_total"] == Decimal("280.00")

    # Orga-Filter: manuelle Rechnung wird vollständig entfernt
    context_orga = _statistics_context(statistics_app, [("extra_type", "orga")])
    assert context_orga["manual_invoice_rows"] == []
    assert context_orga["manual_item_count"] == 0
    assert context_orga["manual_invoice_count"] == 0
    assert context_orga["manual_sum_gross"] == Decimal("0.00")
    assert all(row.get("entry_id") is not None for row in context_orga["matched_entries"])
    # Brutto gesamt: nur Sprung + Orga + Miete (ohne die 100 € manuell)
    assert context_orga["gross_sum_total"] == Decimal("125.00")

    # Schirmmiete-Filter: ebenfalls entfernt
    context_rental = _statistics_context(statistics_app, [("extra_type", "schirmmiete")])
    assert context_rental["manual_invoice_rows"] == []
    assert context_rental["manual_sum_gross"] == Decimal("0.00")

    # Kombination Orga + Schirmmiete: ebenfalls entfernt
    context_both = _statistics_context(
        statistics_app,
        [("extra_type", "orga"), ("extra_type", "schirmmiete")],
    )
    assert context_both["manual_invoice_rows"] == []
    assert context_both["manual_sum_gross"] == Decimal("0.00")


def test_manual_invoices_excluded_from_exports_and_pdf_with_extra_type_filter(
    statistics_app, monkeypatch
):
    import io

    from openpyxl import load_workbook

    from app import db
    from app.routes import load as load_routes

    with statistics_app.app_context():
        ids = _seed_statistics_data(db)
        _add_manual_invoice(db, ids["anna_id"])

    client = _admin_client(statistics_app)

    # CSV: ohne Filter enthalten, mit Orga-Filter nicht
    csv_all = client.get("/loads/statistics/export.csv").get_data(as_text=True)
    assert "Mitgliedsbeitrag 2027" in csv_all
    csv_orga = client.get("/loads/statistics/export.csv?extra_type=orga").get_data(as_text=True)
    assert "Mitgliedsbeitrag 2027" not in csv_orga

    # XLSX: ohne Filter enthalten, mit Schirmmiete-Filter nicht
    xlsx_all = client.get("/loads/statistics/export.xlsx").data
    wb_all = load_workbook(io.BytesIO(xlsx_all))
    text_all = "\n".join(
        " ".join("" if cell is None else str(cell) for cell in row)
        for row in wb_all.active.iter_rows(values_only=True)
    )
    assert "Mitgliedsbeitrag 2027" in text_all

    xlsx_rental = client.get("/loads/statistics/export.xlsx?extra_type=schirmmiete").data
    wb_rental = load_workbook(io.BytesIO(xlsx_rental))
    text_rental = "\n".join(
        " ".join("" if cell is None else str(cell) for cell in row)
        for row in wb_rental.active.iter_rows(values_only=True)
    )
    assert "Mitgliedsbeitrag 2027" not in text_rental

    # PDF: ohne Filter enthalten, mit Orga-Filter nicht
    captured = {}

    def _fake_generate_pdf_from_html(html, **kwargs):
        captured["html"] = html
        return b"%PDF-1.4 test", None

    monkeypatch.setattr(load_routes, "generate_pdf_from_html", _fake_generate_pdf_from_html)

    resp_all = client.get("/loads/statistics/report.pdf")
    assert resp_all.status_code == 200
    assert "Mitgliedsbeitrag 2027" in captured["html"]

    resp_orga = client.get("/loads/statistics/report.pdf?extra_type=orga")
    assert resp_orga.status_code == 200
    assert "Mitgliedsbeitrag 2027" not in captured["html"]



def test_billed_rent_snapshot_with_shared_entry_id_is_counted_exactly_once(statistics_app):
    import csv
    import io

    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load_entry import LoadEntry

    with statistics_app.app_context():
        ids = _seed_statistics_data(db)
        entry = LoadEntry.query.filter_by(person_id=ids["bernd_id"]).one()
        invoice = Invoice(
            person_id=ids["bernd_id"],
            stage="final",
            is_deleted=False,
            invoice_year=2026,
            seq_number=901,
            total_amount=Decimal("45.00"),
        )
        db.session.add(invoice)
        db.session.flush()
        jump = InvoiceItem(
            invoice_id=invoice.id,
            load_entry_id=entry.id,
            description="Sprung 4000 m – Gast",
            amount=Decimal("25.00"),
            net_amount=Decimal("21.01"),
            vat_amount=Decimal("3.99"),
            vat_rate=Decimal("19.00"),
        )
        rent = InvoiceItem(
            invoice_id=invoice.id,
            load_entry_id=entry.id,
            description="Schirmmiete Gast am 01.06.2026 (1 × 20,00)",
            amount=Decimal("20.00"),
            net_amount=Decimal("16.81"),
            vat_amount=Decimal("3.19"),
            vat_rate=Decimal("19.00"),
        )
        db.session.add_all([jump, rent])
        entry.billed = True
        db.session.commit()
        invoice_id = invoice.id
        rent_id = rent.id
        before = (
            rent.description,
            Decimal(str(rent.amount)),
            Decimal(str(rent.net_amount)),
            Decimal(str(rent.vat_amount)),
            Decimal(str(rent.vat_rate)),
        )

    context = _statistics_context(statistics_app, [("extra_type", "schirmmiete")])
    assert context["extra_rental_count"] == 2
    assert context["extra_rental_sum_gross"] == Decimal("45.00")
    assert context["extra_rental_sum_net"] == Decimal("37.82")
    assert context["extra_rental_sum_vat"] == Decimal("7.18")
    assert context["gross_sum_jumps"] == Decimal("55.00")
    assert len(context["extra_rental_items"]) == 2
    snapshot = next(item for item in context["extra_rental_items"] if item["snapshot"])
    assert snapshot["invoice_item_id"] == rent_id
    assert snapshot["invoice_id"] == invoice_id
    assert sum(item["invoice_item_id"] == rent_id for item in context["extra_rental_items"]) == 1

    client = _admin_client(statistics_app)
    response = client.get("/loads/statistics/export.csv?extra_type=schirmmiete")
    rows = list(csv.DictReader(
        io.StringIO(response.data.decode("utf-8-sig")),
        delimiter=";",
    ))
    rent_rows = [row for row in rows if row["Positionstyp"] == "Schirmmiete"]
    assert len(rent_rows) == 2
    assert sum(
        (Decimal(row["Brutto"].replace(",", ".")) for row in rent_rows),
        Decimal("0.00"),
    ) == Decimal("45.00")
    assert sum(row["Beschreibung"].startswith("Schirmmiete Gast am 01.06.2026") for row in rent_rows) == 1

    with statistics_app.app_context():
        persisted = db.session.get(InvoiceItem, rent_id)
        after = (
            persisted.description,
            Decimal(str(persisted.amount)),
            Decimal(str(persisted.net_amount)),
            Decimal(str(persisted.vat_amount)),
            Decimal(str(persisted.vat_rate)),
        )
        assert after == before

