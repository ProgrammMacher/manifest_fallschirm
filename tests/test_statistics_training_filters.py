"""Ausbildungsfilter der Load-Statistik in strikter Temp-DB-Isolation."""
import csv
import io
import re
from datetime import date, datetime
from decimal import Decimal

import pytest
from werkzeug.datastructures import MultiDict

from statistics_pdf_helpers import (
    assert_html_tile,
    assert_operational_tiles,
    render_statistics_pdf,
)


ALL_TRAINING_KEYS = (
    "ek1", "ek2", "ergaenz", "gk6", "normal",
    "aff1_regular", "aff2_regular", "aff1_repeat", "aff2_repeat",
    "aff1_single", "aff2_single", "aff_both",
    "ek2_south", "normal_south",
)
CLASSIC_KEYS = ("ek1", "ek2", "ergaenz", "gk6", "ek2_south")
AFF_KEYS = (
    "aff1_regular", "aff2_regular", "aff1_repeat", "aff2_repeat",
    "aff1_single", "aff2_single", "aff_both",
)
REPEAT_KEYS = ("aff1_repeat", "aff2_repeat", "aff_both")
SINGLE_KEYS = ("aff1_single", "aff2_single")
NORMAL_KEYS = ("normal", "normal_south")
AFF1_KEYS = ("aff1_regular", "aff1_repeat", "aff1_single")
AFF2_KEYS = ("aff2_regular", "aff2_repeat", "aff2_single", "aff_both")
# Der rohe Alias bleibt nur in der ungefilterten Baseline als ungültiger Testdatensatz.
ALL_COMPLETED_KEYS = ALL_TRAINING_KEYS + ("aff1_legacy", "verein")


@pytest.fixture()
def training_app(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    (runtime / "secrets").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime / "manifest_test.db"))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")

    from app import create_app, db
    from app.models.aircraft import Aircraft
    from app.models.billing_config import BillingConfig, BillingPrice, BillingPricePeriod
    from app.models.flugplatz import Flugplatz
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person
    from app.models.status_definition import StatusDefinition
    from sqlalchemy import text

    app = create_app()
    app.config.update(TESTING=True)
    with app.app_context():
        db.session.remove()
        db.drop_all()
        db.create_all()
        db.session.add(BillingConfig(
            company_name="Testverein", street="Testweg 1", zip_code="12345", city="Teststadt"
        ))
        period = BillingPricePeriod(id=7, name="Testpreise", valid_from=date(2020, 1, 1))
        db.session.add(period)
        db.session.flush()

        canonical_statuses = (
            "Verein", "Schüler", "Schüler Ek 1", "Schüler Ek 2",
            "Schüler Ergänz 4", "Schüler GK 6", "Schueler-Aff-1", "Schueler-Aff-2",
        )
        for code in canonical_statuses:
            db.session.add(BillingPrice(
                period_id=period.id, status_code=code, height_m=3000,
                price_eur=Decimal("10.00"), ku_credit_payout_basis="gross",
            ))
        for code, sort_order in (
            ("Verein", 10), ("Schüler", 30), ("Schüler Ek 1", 31),
            ("Schüler Ek 2", 32), ("Schüler Ergänz 4", 33), ("Schüler GK 6", 34),
            ("Schueler-Aff-1", 35), ("Schueler-Aff-2", 36),
        ):
            db.session.add(StatusDefinition(
                code=code, label=code, sort_order=sort_order,
                vat_rate=Decimal("0.00"), is_active=True,
                valid_from=datetime(2020, 1, 1),
            ))

        nord = Flugplatz(name="Nordplatz", active=True)
        sued = Flugplatz(name="Suedplatz", active=True)
        aircraft = Aircraft(
            type="Testflugzeug", registration="D-TRAIN", seats=8,
            default_height=3000, active=True,
        )
        alice = Person(
            first_name="Alice", last_name="Training", phone="1", weight_kg=80,
            is_student=True, is_aff_student=True,
        )
        bob = Person(first_name="Bob", last_name="Other", phone="2", weight_kg=75)
        db.session.add_all([nord, sued, aircraft, alice, bob])
        db.session.flush()

        loads = {}
        entries = {}

        def add_load(key, number, status, actual_time, airfield):
            load = Load(
                load_number=number, status=status, height_m=3000,
                actual_time=actual_time, airfield_id=airfield.id,
                aircraft_id=aircraft.id, pricing_model_id=period.id,
            )
            db.session.add(load)
            db.session.flush()
            loads[key] = load
            return load

        def add_entry(key, load, person, status, *, repeat=False, single=False):
            entry = LoadEntry(
                load_id=load.id, person_id=person.id, seat=1,
                status_code=status, height_m=3000, gear_rental=False,
                is_aff_repeat=repeat, is_aff_single=single,
            )
            db.session.add(entry)
            db.session.flush()
            entries[key] = entry.id
            return entry

        classic = add_load("classic", 1, "completed", datetime(2026, 1, 5, 10), nord)
        add_entry("ek1", classic, alice, "Schüler Ek 1")
        add_entry("ek2", classic, alice, "Schüler Ek 2")
        add_entry("ergaenz", classic, alice, "Schüler Ergänz 4")
        add_entry("gk6", classic, alice, "Schüler GK 6")
        add_entry("normal", classic, alice, "Schüler")
        add_entry("verein", classic, bob, "Verein")

        aff = add_load("aff", 2, "completed", datetime(2026, 1, 6, 10), nord)
        add_entry("aff1_regular", aff, alice, "Schueler-Aff-1")
        add_entry("aff2_regular", aff, alice, "Schueler-Aff-2")
        add_entry("aff1_repeat", aff, alice, "Schueler-Aff-1", repeat=True)
        add_entry("aff2_repeat", aff, bob, "Schueler-Aff-2", repeat=True)
        add_entry("aff1_single", aff, alice, "Schueler-Aff-1", single=True)
        add_entry("aff2_single", aff, bob, "Schueler-Aff-2", single=True)
        add_entry("aff_both", aff, alice, "Schueler-Aff-2", repeat=True, single=True)

        south = add_load("south", 3, "completed", datetime(2026, 2, 1, 10), sued)
        add_entry("ek2_south", south, bob, "Schüler Ek 2")
        add_entry("normal_south", south, bob, "Schüler")

        open_load = add_load("open", 4, "open", datetime(2026, 1, 7, 10), nord)
        add_entry("ek1_open", open_load, alice, "Schüler Ek 1")
        add_entry("aff1_open", open_load, alice, "Schueler-Aff-1")
        add_entry("aff_repeat_open", open_load, alice, "Schueler-Aff-1", repeat=True)
        add_entry("normal_open", open_load, alice, "Schüler")

        # Historischen AFF-Alias bewusst ohne ORM-Normalisierung einfügen.
        db.session.execute(text(
            "INSERT INTO load_entry "
            "(load_id, person_id, status_code, height_m, created_at, "
            "is_aff_repeat, is_aff_single, gear_rental, billed, paid) "
            "VALUES (:load_id, :person_id, :status_code, 3000, :created_at, 0, 0, 0, 0, 0)"
        ), {
            "load_id": aff.id,
            "person_id": alice.id,
            "status_code": "SCHUELER_AFF_1",
            "created_at": datetime(2026, 1, 6, 10),
        })
        entries["aff1_legacy"] = db.session.execute(text(
            "SELECT id FROM load_entry WHERE status_code = 'SCHUELER_AFF_1'"
        )).scalar_one()

        manual = Invoice(
            person_id=alice.id, stage="final", service_date=date(2026, 1, 6),
            invoice_year=2026, seq_number=1, total_amount=Decimal("100.00"),
            payment_state="open", is_paid=False,
        )
        db.session.add(manual)
        db.session.flush()
        db.session.add(InvoiceItem(
            invoice_id=manual.id, item_source="manual", manual_position_code="course_aff",
            amount=Decimal("100.00"), net_amount=Decimal("100.00"),
            vat_amount=Decimal("0.00"), vat_rate=Decimal("0.00"),
            quantity=Decimal("1"), unit_price_gross=Decimal("100.00"),
            description="AFF-Kursgebuehr",
        ))
        db.session.commit()
        fixture = {
            "entries": entries,
            "alice_id": alice.id,
            "bob_id": bob.id,
            "nord_id": nord.id,
            "sued_id": sued.id,
            "period_id": period.id,
            "manual_invoice_id": manual.id,
        }

    yield app, fixture
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


def _context(app, args=()):
    from app.routes.load import _build_statistics_context

    with app.test_request_context("/loads/statistics"):
        return _build_statistics_context(MultiDict(args))


def _jump_ids(context):
    return [
        int(row["entry_id"])
        for row in context["matched_entries"]
        if row.get("entry_id")
    ]


def _assert_entries(context, fixture, keys):
    actual = _jump_ids(context)
    expected = {fixture["entries"][key] for key in keys}
    assert len(actual) == len(set(actual)), "LoadEntry wurde doppelt gezählt"
    assert set(actual) == expected
    assert all(load.status == "completed" for load in context["loads"])
    if context["training_mode"]:
        assert context["manual_item_count"] == 0
        assert context["total_entries"] == len(actual)
        assert all(row.get("entry_id") for row in context["matched_entries"])
    else:
        # Allgemeine Statistik: Sprungzahl und Finanzpositionen bleiben getrennt.
        assert context["total_entries"] == len(actual)
        assert len(context["matched_entries"]) == len(actual) + context["manual_item_count"]


def _admin_client(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    return client

@pytest.mark.parametrize(
    ("token", "keys"),
    [
        ("__training_all__", ALL_TRAINING_KEYS),
        ("__training_classic__", CLASSIC_KEYS),
        ("__training_aff__", AFF_KEYS),
        ("__training_aff_repeat__", REPEAT_KEYS),
        ("__training_aff_single__", SINGLE_KEYS),
        ("__training_student_plain__", NORMAL_KEYS),
        ("Schüler", NORMAL_KEYS),
    ],
)
def test_training_group_filters(training_app, token, keys):
    app, fixture = training_app
    context = _context(app, [("status_code", token)])
    _assert_entries(context, fixture, keys)


@pytest.mark.parametrize(
    ("token", "keys"),
    [
        ("Schüler Ek 1", ("ek1",)),
        ("Schüler Ek 2", ("ek2", "ek2_south")),
        ("Schüler Ergänz 4", ("ergaenz",)),
        ("Schüler GK 6", ("gk6",)),
        ("Schueler-Aff-1", AFF1_KEYS),
        ("Schueler-Aff-2", AFF2_KEYS),
    ],
)
def test_individual_status_filters(training_app, token, keys):
    app, fixture = training_app
    context = _context(app, [("status_code", token)])
    _assert_entries(context, fixture, keys)


@pytest.mark.parametrize(
    "token", ["SCHUELER-AFF-1", "SCHUELER_AFF_1", "SCHUELER-AFF-2", "Alter-Status"]
)
def test_historical_status_filters_return_no_entries(training_app, token):
    app, fixture = training_app
    context = _context(app, [("status_code", token)])
    _assert_entries(context, fixture, ())
    assert context["training_mode"] is True
    assert context["total_loads"] == 0


def test_overlapping_status_selection_never_double_counts(training_app):
    app, fixture = training_app
    context = _context(app, [
        ("status_code", "__training_all__"),
        ("status_code", "Schüler Ek 1"),
        ("status_code", "__training_aff_repeat__"),
    ])
    _assert_entries(context, fixture, ALL_TRAINING_KEYS)
    assert context["total_loads"] == 3


def test_combined_training_filters_have_same_invoice_ids_as_all_training(training_app):
    app, _fixture = training_app
    all_training = _context(app, [("status_code", "__training_all__")])
    combined = _context(app, [
        ("status_code", "__training_classic__"),
        ("status_code", "__training_aff__"),
        ("status_code", "__training_student_plain__"),
    ])

    assert combined["filtered_invoice_ids"] == all_training["filtered_invoice_ids"]
    assert combined["invoice_count"] == all_training["invoice_count"] == 1
    displayed_ids = [
        row["invoice_id"]
        for row in combined["related_invoice_rows"] + combined["ambiguous_invoice_rows"]
    ]
    assert len(displayed_ids) == len(set(displayed_ids)) == combined["invoice_count"]
    assert set(displayed_ids) == combined["filtered_invoice_ids"]
    assert combined["invoice_overview_rows"] == []


def test_date_airfield_and_person_filters_remain_and_combined(training_app):
    app, fixture = training_app
    base_args = [
        ("status_code", "__training_all__"),
        ("from", "2026-01-06"),
        ("to", "2026-01-31"),
        ("airfield_id", str(fixture["nord_id"])),
    ]
    _assert_entries(_context(app, base_args), fixture, AFF_KEYS)

    alice_keys = (
        "aff1_regular", "aff2_regular", "aff1_repeat",
        "aff1_single", "aff_both",
    )
    _assert_entries(
        _context(app, base_args + [("person_id", str(fixture["alice_id"]))]),
        fixture,
        alice_keys,
    )


def test_multiple_airfields_and_persons_keep_training_rules(training_app):
    app, fixture = training_app
    airfields = [
        ("airfield_id", str(fixture["nord_id"])),
        ("airfield_id", str(fixture["sued_id"])),
        ("airfield_id", str(fixture["nord_id"])),
    ]
    persons = [
        ("person_id", str(fixture["alice_id"])),
        ("person_id", str(fixture["bob_id"])),
        ("person_id", str(fixture["alice_id"])),
    ]

    multiple_airfields = _context(app, [
        ("status_code", "__training_all__"),
        *airfields,
    ])
    _assert_entries(multiple_airfields, fixture, ALL_TRAINING_KEYS)
    assert multiple_airfields["total_loads"] == 3

    multiple_persons = _context(app, [
        ("status_code", "__training_all__"),
        *persons,
    ])
    _assert_entries(multiple_persons, fixture, ALL_TRAINING_KEYS)
    assert multiple_persons["total_loads"] == 3

    bob_keys = {"aff2_repeat", "aff2_single", "ek2_south", "normal_south"}
    alice_keys = tuple(key for key in ALL_TRAINING_KEYS if key not in bob_keys)
    combined = _context(app, [
        ("status_code", "__training_all__"),
        *airfields,
        ("person_id", str(fixture["alice_id"])),
    ])
    _assert_entries(combined, fixture, alice_keys)
    assert combined["filtered_invoice_ids"] == multiple_airfields["filtered_invoice_ids"]


def test_baseline_without_training_filter_separates_jumps_and_financial_positions(training_app):
    app, fixture = training_app
    context = _context(app)
    _assert_entries(context, fixture, ALL_COMPLETED_KEYS)
    assert context["total_loads"] == 3
    assert context["manual_item_count"] == 1
    assert context["manual_sum_gross"] == Decimal("100.00")
    assert context["gross_sum_jumps"] == Decimal("130.00")
    assert context["gross_sum_total"] == Decimal("230.00")
    open_ids = {
        fixture["entries"][key]
        for key in ("ek1_open", "aff1_open", "aff_repeat_open", "normal_open")
    }
    assert open_ids.isdisjoint(_jump_ids(context))


def test_manual_financial_logic_is_not_reclassified_as_training_jumps(training_app):
    app, fixture = training_app
    baseline = _context(app)
    aff1 = _context(app, [("status_code", "Schueler-Aff-1")])
    all_training = _context(app, [("status_code", "__training_all__")])

    _assert_entries(aff1, fixture, AFF1_KEYS)
    assert baseline["manual_item_count"] == 1
    assert baseline["manual_sum_gross"] == Decimal("100.00")
    for context in (aff1, all_training):
        assert context["training_mode"] is True
        assert context["manual_item_count"] == 0
        assert context["manual_sum_gross"] == Decimal("0")
        assert context["manual_invoice_rows"] == []
        assert all(row.get("entry_id") for row in context["matched_entries"])


def test_status_options_are_canonical_and_complete(training_app):
    app, _ = training_app
    context = _context(app)
    codes = [status.code for status in context["statuses"]]
    labels = {status.code: status.label for status in context["statuses"]}

    assert len(codes) == len(set(codes))
    assert "Schueler-Aff-1" in codes and "Schueler-Aff-2" in codes
    assert "SCHUELER-AFF-1" not in codes and "SCHUELER-AFF-2" not in codes
    assert codes.index("Schüler Ek 2") < codes.index("Schüler Ergänz 4") < codes.index("Schüler GK 6")
    assert "Schüler" not in codes  # Eigene Gruppe; Direktaufruf bleibt als Legacy gültig.
    assert labels["Schüler Ek 1"] == "EK1"
    assert labels["Schüler Ek 2"] == "EK2"
    assert labels["Schüler Ergänz 4"] == "Ergänz4"
    assert labels["Schüler GK 6"] == "GK6"
    assert labels["Schueler-Aff-1"] == "Schüler-AFF-1"
    assert labels["Schueler-Aff-2"] == "Schüler-AFF-2"

    html = _admin_client(app).get("/loads/statistics").get_data(as_text=True)
    for label in (
        "Alle Ausbildungssprünge", "Klassische Ausbildung Kurs gesamt",
        "AFF-Ausbildung gesamt", "Normale Schülersprünge ohne Kurs",
    ):
        assert label in html
    assert 'value="__training_student_plain__"' in html
    assert 'value="__training_aff_repeat__"' not in html
    assert 'value="__training_aff_single__"' not in html
    assert 'value="Schueler-Aff-1"' in html
    assert 'value="SCHUELER-AFF-1"' not in html
    assert "Ausbildungsfilter zählen nur LoadEntries abgeschlossener Loads." in html

def test_html_pdf_csv_xlsx_share_same_entries_and_order(training_app, monkeypatch):
    from urllib.parse import urlencode

    from openpyxl import load_workbook
    import app.routes.load as load_routes

    app, fixture = training_app
    captured = {}
    real_render = load_routes.render_template

    def capturing_render(template, **context):
        if template in {"statistics/index.html", "statistics/report_pdf.html"}:
            captured[template] = context
        return real_render(template, **context)

    def fake_pdf(html, **kwargs):
        captured["pdf_html"] = html
        return b"%PDF-1.4\nTest", None

    monkeypatch.setattr(load_routes, "render_template", capturing_render)
    monkeypatch.setattr(load_routes, "generate_pdf_from_html", fake_pdf)
    client = _admin_client(app)
    query = urlencode([
        ("status_code", "__training_all__"),
        ("status_code", "__training_aff_repeat__"),
    ])

    html_response = client.get(f"/loads/statistics?{query}")
    assert html_response.status_code == 200
    html_context = captured["statistics/index.html"]
    _assert_entries(html_context, fixture, ALL_TRAINING_KEYS)
    expected_ids = _jump_ids(html_context)
    assert len(expected_ids) == len(ALL_TRAINING_KEYS)
    assert html_context["gross_sum_jumps"] == Decimal("120.00")
    html_text = html_response.get_data(as_text=True)
    assert 'id="trainingInvoiceTable"' in html_text
    assert html_text.count(f'data-invoice-id="{fixture["manual_invoice_id"]}"') == 1
    assert "A. Tatsächlich durchgeführte Sprünge" in html_text
    assert "B. Zugehörige Rechnungen" in html_text

    pdf_response = client.get(f"/loads/statistics/report.pdf?{query}")
    assert pdf_response.status_code == 200
    pdf_context = captured["statistics/report_pdf.html"]
    assert _jump_ids(pdf_context) == expected_ids
    assert pdf_context["gross_sum_jumps"] == Decimal("120.00")
    assert "Alle Ausbildungssprünge" in captured["pdf_html"]
    assert "AFF-Wiederholungen" in captured["pdf_html"]
    assert html_context["manual_item_count"] == 0
    assert pdf_context["manual_item_count"] == 0
    expected_invoice_ids = _invoice_ids(html_context["related_invoice_rows"])
    assert expected_invoice_ids == [fixture["manual_invoice_id"]]
    assert _invoice_ids(pdf_context["related_invoice_rows"]) == expected_invoice_ids
    assert captured["pdf_html"].count(f'data-invoice-id="{fixture["manual_invoice_id"]}"') == 1
    assert "A. Tatsächlich durchgeführte Sprünge" in captured["pdf_html"]
    assert "B. Zugehörige Rechnungen" in captured["pdf_html"]

    csv_response = client.get(f"/loads/statistics/export.csv?{query}")
    assert csv_response.status_code == 200
    rows = list(csv.DictReader(
        io.StringIO(csv_response.data.decode("utf-8-sig")), delimiter=";"
    ))
    entry_rows = [row for row in rows if row["Zeilentyp"] == "entry"]
    assert [int(row["Entry-ID"]) for row in entry_rows] == expected_ids
    assert sum(
        (Decimal(row["Brutto"].replace(",", ".")) for row in entry_rows),
        Decimal("0.00"),
    ) == Decimal("120.00")
    related_csv_rows = [row for row in rows if row["Zeilentyp"] == "related_invoice"]
    assert [int(row["Rechnungs-ID"]) for row in related_csv_rows] == expected_invoice_ids
    assert len(related_csv_rows) == 1
    assert Decimal(related_csv_rows[0]["Brutto"].replace(",", ".")) == Decimal("100.00")
    assert not [row for row in rows if row["Zeilentyp"] == "manual_invoice"]
    assert rows[-1]["Zeilentyp"] == "hint"

    xlsx_response = client.get(f"/loads/statistics/export.xlsx?{query}")
    assert xlsx_response.status_code == 200
    sheet = load_workbook(io.BytesIO(xlsx_response.data), data_only=True).active
    columns = {cell.value: index for index, cell in enumerate(sheet[1])}
    signatures = []
    xlsx_entry_ids = []
    gross_sum = Decimal("0.00")
    for row in sheet.iter_rows(min_row=2, values_only=True):
        if row[columns["Zeilentyp"]] != "entry":
            continue
        signatures.append((
            row[columns["Load-ID"]],
            row[columns["Person-ID"]],
            row[columns["Status"]],
        ))
        gross_sum += Decimal(str(row[columns["Brutto"]]))
        xlsx_entry_ids.append(row[columns["Entry-ID"]])

    expected_signatures = [
        (row["load_id"], row["person_id"], row["status"])
        for row in html_context["matched_entries"]
        if row.get("entry_id")
    ]
    assert signatures == expected_signatures
    assert xlsx_entry_ids == expected_ids
    assert gross_sum == Decimal("120.00")
    xlsx_invoice_rows = [
        row for row in sheet.iter_rows(min_row=2, values_only=True)
        if row[columns["Zeilentyp"]] == "related_invoice"
    ]
    assert [row[columns["Rechnungs-ID"]] for row in xlsx_invoice_rows] == expected_invoice_ids
    assert len(xlsx_invoice_rows) == 1
    assert Decimal(str(xlsx_invoice_rows[0][columns["Brutto"]])) == Decimal("100.00")
    assert not [
        row for row in sheet.iter_rows(min_row=2, values_only=True)
        if row[columns["Zeilentyp"]] == "manual_invoice"
    ]
    assert sheet.cell(sheet.max_row, 1).value == "hint"


def test_synthetic_reference_21_jumps_without_manual_positions(training_app):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    app, fixture = training_app
    with app.app_context():
        # Ausschließlich synthetische Person; die ID vergibt die Temp-DB.
        reference_person = Person(
            first_name="Referenz", last_name="Training",
            phone="3", weight_kg=70, is_student=True,
        )
        airfield = Flugplatz.query.first()
        aircraft = Aircraft.query.first()
        db.session.add(reference_person)
        db.session.flush()
        reference_person_id = reference_person.id
        load = Load(
            load_number=990001, status="completed", height_m=3000,
            actual_time=datetime(2026, 3, 1, 10),
            airfield_id=airfield.id, aircraft_id=aircraft.id,
            pricing_model_id=fixture["period_id"],
        )
        db.session.add(load)
        db.session.flush()
        statuses = (
            ["Schüler Ek 2"] * 2
            + ["Schüler Ergänz 4"] * 4
            + ["Schüler"] * 15
        )
        for index, status in enumerate(statuses, start=1):
            db.session.add(LoadEntry(
                load_id=load.id, person_id=reference_person_id, seat=index,
                status_code=status, height_m=3000, gear_rental=False,
            ))
        manual = Invoice(
            person_id=reference_person_id, stage="final", service_date=date(2026, 3, 1),
            created_at=datetime(2026, 3, 1, 10), invoice_year=2026, seq_number=990001,
            total_amount=Decimal("30.00"), payment_state="open", is_paid=False,
        )
        db.session.add(manual)
        db.session.flush()
        for index in range(3):
            db.session.add(InvoiceItem(
                invoice_id=manual.id, item_source="manual", manual_position_code="manual",
                amount=Decimal("10.00"), net_amount=Decimal("10.00"),
                vat_amount=Decimal("0.00"), vat_rate=Decimal("0.00"),
                quantity=Decimal("1"), unit_price_gross=Decimal("10.00"),
                description=f"Manuelle Finanzposition {index + 1}",
            ))
        db.session.commit()

    person_filter = ("person_id", str(reference_person_id))
    args = [("status_code", "__training_all__"), person_filter]
    context = _context(app, args)
    jump_ids = _jump_ids(context)
    assert len(jump_ids) == 21
    assert len(set(jump_ids)) == 21
    assert context["total_loads"] == 1
    jump_statuses = [
        row["status"] for row in context["matched_entries"] if row.get("entry_id")
    ]
    assert jump_statuses.count("Schüler Ek 2") == 2
    assert jump_statuses.count("Schüler Ergänz 4") == 4
    assert jump_statuses.count("Schüler") == 15
    assert context["manual_item_count"] == 0
    assert all(row.get("entry_id") for row in context["matched_entries"])
    assert context["total_entries"] == 21

    classic = _context(app, [
        ("status_code", "__training_classic__"), person_filter
    ])
    assert len(_jump_ids(classic)) == 6
    assert all(row["status"] != "Schüler" for row in classic["matched_entries"] if row.get("entry_id"))

    normal = _context(app, [("status_code", "Schüler"), person_filter])
    assert len(_jump_ids(normal)) == 15

    aff = _context(app, [("status_code", "__training_aff__"), person_filter])
    assert _jump_ids(aff) == []

    overlapping = _context(app, args + [
        ("status_code", "__training_classic__"),
        ("status_code", "Schüler"),
    ])
    assert len(_jump_ids(overlapping)) == 21
    assert len(set(_jump_ids(overlapping))) == 21


def _add_training_invoice(app, person_id, seq, created_at, items, *, service_date=None,
                          stage="final", deleted=False, prepaid=Decimal("0.00")):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem

    with app.app_context():
        total = sum((Decimal(str(item["amount"])) for item in items), Decimal("0.00"))
        invoice = Invoice(
            person_id=person_id, stage=stage, service_date=service_date or created_at.date(),
            invoice_year=created_at.year, seq_number=seq, created_at=created_at,
            total_amount=total, payment_state="paid", is_paid=True,
            prepaid_voucher_amount=prepaid, is_deleted=deleted,
        )
        db.session.add(invoice)
        db.session.flush()
        for spec in items:
            amount = Decimal(str(spec["amount"]))
            db.session.add(InvoiceItem(
                invoice_id=invoice.id,
                load_entry_id=spec.get("entry_id"),
                item_source=spec.get("source", "load"),
                manual_position_code=spec.get("code"),
                amount=amount,
                net_amount=Decimal(str(spec.get("net", amount))),
                vat_amount=Decimal(str(spec.get("vat", "0.00"))),
                vat_rate=Decimal(str(spec.get("vat_rate", "0.00"))),
                quantity=Decimal("1"), unit_price_gross=amount,
                description=spec.get("description", "Testposition"),
            ))
        db.session.commit()
        return invoice.id


def _add_training_entry(app, person_id, status, actual_time, *, load_number=900,
                        repeat=False, single=False):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.billing_config import BillingPricePeriod
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry

    with app.app_context():

        load = Load(
            load_number=load_number, status="completed", height_m=3000,
            actual_time=actual_time, airfield_id=Flugplatz.query.first().id,
            aircraft_id=Aircraft.query.first().id,
            pricing_model_id=BillingPricePeriod.query.first().id,
        )
        db.session.add(load)
        db.session.flush()
        entry = LoadEntry(
            load_id=load.id, person_id=person_id, seat=1, status_code=status,
            height_m=3000, gear_rental=False, billed=False,
            is_aff_repeat=repeat, is_aff_single=single,
        )
        db.session.add(entry)
        db.session.commit()
        return entry.id


def _invoice_ids(rows):
    return [row["invoice_id"] for row in rows]


def test_course_invoice_is_related_but_not_a_jump(training_app):
    app, fixture = training_app
    aff = _context(app, [("status_code", "__training_aff__")])
    assert _invoice_ids(aff["related_invoice_rows"]) == [fixture["manual_invoice_id"]]
    row = aff["related_invoice_rows"][0]
    assert row["invoice_kind"] == "Vollständige Kursrechnung AFF-Kurs"
    assert row["gross"] == Decimal("100.00")
    assert row["entry_ids"]
    assert aff["manual_item_count"] == 0
    assert aff["invoice_count"] == 1
    classic = _context(app, [("status_code", "__training_classic__")])
    plain = _context(app, [("status_code", "__training_student_plain__")])
    all_training = _context(app, [("status_code", "__training_all__")])
    assert classic["related_invoice_rows"] == []
    assert classic["invoice_count"] == 0
    assert plain["related_invoice_rows"] == []
    assert plain["invoice_count"] == 0
    assert _invoice_ids(all_training["related_invoice_rows"]) == [fixture["manual_invoice_id"]]
    assert all_training["invoice_count"] == 1


def test_direct_and_course_invoices_share_jump_period_and_full_amounts(training_app):
    app, fixture = training_app
    bob = fixture["bob_id"]
    normal_id = fixture["entries"]["normal_south"]
    ek2_id = fixture["entries"]["ek2_south"]
    direct_id = _add_training_invoice(app, bob, 100, datetime(2026, 3, 1, 12), [
        {"entry_id": normal_id, "amount": "59.00", "description": "Sprung normal"},
        {"entry_id": ek2_id, "amount": "0.00", "description": "Sprung EK2"},
        {"entry_id": normal_id, "amount": "30.00", "description": "Organisationspauschale"},
    ])
    course_id = _add_training_invoice(app, bob, 101, datetime(2026, 1, 10, 12), [
        {"source": "manual", "code": "course_ek2", "amount": "290.00"},
    ])
    _add_training_invoice(app, bob, 102, datetime(2026, 1, 11, 12), [
        {"source": "manual", "code": "course_gk", "amount": "600.00"},
    ])
    march_entry_id = _add_training_entry(
        app, bob, "Schüler Ek 2", datetime(2026, 3, 15, 10), load_number=901,
    )

    february = _context(app, [
        ("status_code", "__training_classic__"), ("person_id", str(bob)),
        ("from", "2026-02-01"), ("to", "2026-02-28"),
    ])
    assert _jump_ids(february) == [ek2_id]
    assert _invoice_ids(february["related_invoice_rows"]) == [direct_id, course_id]
    assert february["filtered_invoice_ids"] == {direct_id, course_id}
    assert february["invoice_count"] == 2
    direct_row = february["related_invoice_rows"][0]
    course_row = february["related_invoice_rows"][1]
    assert direct_row["gross"] == Decimal("89.00")
    assert direct_row["mixed_note"] == "Enthält weitere Rechnungspositionen."
    assert course_row["gross"] == Decimal("290.00")
    assert course_row["coverage_note"]
    assert "related_invoice_sum_gross" not in february

    march = _context(app, [
        ("status_code", "__training_classic__"), ("person_id", str(bob)),
        ("from", "2026-03-01"), ("to", "2026-03-31"),
    ])
    assert _jump_ids(march) == [march_entry_id]
    assert _invoice_ids(march["related_invoice_rows"]) == [course_id]
    assert march["invoice_count"] == 1
    assert march["related_invoice_rows"][0]["coverage_note"]

    normal = _context(app, [
        ("status_code", "__training_student_plain__"), ("person_id", str(bob)),
        ("from", "2026-02-01"), ("to", "2026-02-28"),
    ])
    assert _jump_ids(normal) == [normal_id]
    assert _invoice_ids(normal["related_invoice_rows"]) == [direct_id]
    assert normal["invoice_count"] == 1


def test_multiple_direct_invoices_and_unbilled_entries(training_app):
    app, fixture = training_app
    bob = fixture["bob_id"]
    normal_id = fixture["entries"]["normal_south"]
    first_id = _add_training_invoice(app, bob, 110, datetime(2026, 3, 1, 12), [
        {"entry_id": normal_id, "amount": "59.00"},
    ])
    second_id = _add_training_invoice(app, bob, 111, datetime(2026, 4, 1, 12), [
        {"entry_id": normal_id, "amount": "59.00"},
    ])
    draft_id = _add_training_invoice(app, bob, 112, datetime(2026, 4, 2, 12), [
        {"entry_id": normal_id, "amount": "59.00"},
    ], stage="draft")
    deleted_id = _add_training_invoice(app, bob, 113, datetime(2026, 4, 3, 12), [
        {"entry_id": normal_id, "amount": "59.00"},
    ], deleted=True)
    april_entry_id = _add_training_entry(
        app, bob, "Schüler", datetime(2026, 4, 15, 10), load_number=902,
    )

    context = _context(app, [
        ("status_code", "__training_student_plain__"), ("person_id", str(bob)),
    ])
    assert set(_jump_ids(context)) == {normal_id, april_entry_id}
    assert _invoice_ids(context["related_invoice_rows"]) == [first_id, second_id]
    assert context["filtered_invoice_ids"] == {first_id, second_id}
    assert context["invoice_count"] == 2
    assert draft_id not in _invoice_ids(context["related_invoice_rows"])
    assert deleted_id not in _invoice_ids(context["related_invoice_rows"])
    assert draft_id not in context["filtered_invoice_ids"]
    assert deleted_id not in context["filtered_invoice_ids"]
    assert all("Mehrere direkte finale Rechnungen" in row["assignment_note"]
               for row in context["related_invoice_rows"])

    april = _context(app, [
        ("status_code", "__training_student_plain__"), ("person_id", str(bob)),
        ("from", "2026-04-01"), ("to", "2026-04-30"),
    ])
    assert _jump_ids(april) == [april_entry_id]
    assert april["related_invoice_rows"] == []
    assert april["invoice_count"] == 0


def test_deposits_require_unique_course_assignment(training_app):
    app, fixture = training_app
    bob = fixture["bob_id"]
    full_id = _add_training_invoice(app, bob, 120, datetime(2026, 1, 10, 12), [
        {"source": "manual", "code": "course_ek2", "amount": "290.00"},
    ], prepaid=Decimal("100.00"))
    deposit_id = _add_training_invoice(app, bob, 121, datetime(2026, 1, 11, 12), [
        {"source": "manual", "code": "course_ek2_deposit", "amount": "100.00"},
    ])
    args = [("status_code", "__training_classic__"), ("person_id", str(bob))]

    unique = _context(app, args)
    assert _invoice_ids(unique["related_invoice_rows"]) == [full_id, deposit_id]
    assert unique["invoice_count"] == 2
    assert unique["related_invoice_rows"][0]["gross"] == Decimal("290.00")
    assert unique["related_invoice_rows"][1]["gross"] == Decimal("100.00")
    assert unique["related_invoice_rows"][1]["invoice_kind"] == "Anzahlung Einweisungskurs 2"
    assert "related_invoice_sum_gross" not in unique

    second_deposit_id = _add_training_invoice(app, bob, 122, datetime(2026, 1, 12, 12), [
        {"source": "manual", "code": "course_ek2_deposit", "amount": "100.00"},
    ])
    nonunique_deposit = _context(app, args)
    assert _invoice_ids(nonunique_deposit["related_invoice_rows"]) == [full_id]
    assert nonunique_deposit["invoice_count"] == 1
    assert deposit_id not in _invoice_ids(nonunique_deposit["related_invoice_rows"])
    assert second_deposit_id not in _invoice_ids(nonunique_deposit["related_invoice_rows"])
    assert nonunique_deposit["ambiguous_invoice_rows"] == []

    second_full_id = _add_training_invoice(app, bob, 123, datetime(2026, 1, 13, 12), [
        {"source": "manual", "code": "course_ek2", "amount": "290.00"},
    ])
    ambiguous = _context(app, args)
    assert ambiguous["related_invoice_rows"] == []
    assert _invoice_ids(ambiguous["ambiguous_invoice_rows"]) == [full_id, second_full_id]
    assert ambiguous["filtered_invoice_ids"] == {full_id, second_full_id}
    assert ambiguous["invoice_count"] == 2
    assert all("Mehrere Kursbuchungen" in row["assignment_note"]
               for row in ambiguous["ambiguous_invoice_rows"])


def test_aff_direct_invoice_kinds_and_mixed_invoice(training_app):
    app, fixture = training_app
    bob = fixture["bob_id"]
    repeat_entry = fixture["entries"]["aff2_repeat"]
    single_entry = fixture["entries"]["aff2_single"]
    repeat_invoice = _add_training_invoice(app, bob, 130, datetime(2026, 2, 1, 12), [
        {"entry_id": repeat_entry, "amount": "20.00"},
    ])
    single_invoice = _add_training_invoice(app, bob, 131, datetime(2026, 2, 2, 12), [
        {"entry_id": single_entry, "amount": "25.00"},
    ])
    mixed_invoice = _add_training_invoice(app, bob, 132, datetime(2026, 2, 3, 12), [
        {"entry_id": repeat_entry, "amount": "10.00"},
        {"entry_id": single_entry, "amount": "10.00"},
    ])

    context = _context(app, [
        ("status_code", "__training_aff__"), ("person_id", str(bob)),
    ])
    assert set(_jump_ids(context)) == {repeat_entry, single_entry}
    assert _invoice_ids(context["related_invoice_rows"]) == [
        repeat_invoice, single_invoice, mixed_invoice,
    ]
    assert context["filtered_invoice_ids"] == {
        repeat_invoice, single_invoice, mixed_invoice,
    }
    assert context["invoice_count"] == 3
    kinds = {row["invoice_id"]: row["invoice_kind"] for row in context["related_invoice_rows"]}
    assert kinds[repeat_invoice] == "Kostenpflichtige AFF-Wiederholung"
    assert kinds[single_invoice] == "Kostenpflichtiger AFF-Einzelsprung"
    assert kinds[mixed_invoice] == "Gemischte Sprungrechnung"
    assert context["manual_item_count"] == 0


def test_ambiguous_invoices_have_identical_html_pdf_csv_xlsx_rows(training_app, monkeypatch):
    import re
    from urllib.parse import urlencode
    from openpyxl import load_workbook
    import app.routes.load as load_routes

    app, fixture = training_app
    bob = fixture["bob_id"]
    first_id = _add_training_invoice(app, bob, 140, datetime(2026, 1, 10, 12), [
        {"source": "manual", "code": "course_ek2", "amount": "290.00"},
    ])
    second_id = _add_training_invoice(app, bob, 141, datetime(2026, 1, 11, 12), [
        {"source": "manual", "code": "course_ek2", "amount": "290.00"},
    ])
    expected_ids = [first_id, second_id]
    query = urlencode([
        ("status_code", "__training_classic__"), ("person_id", str(bob)),
    ])
    captured = {}

    def fake_pdf(html, **kwargs):
        captured["html"] = html
        return b"%PDF-1.4\nTest", None

    monkeypatch.setattr(load_routes, "generate_pdf_from_html", fake_pdf)
    client = _admin_client(app)
    html_response = client.get(f"/loads/statistics?{query}")
    pdf_response = client.get(f"/loads/statistics/report.pdf?{query}")
    assert html_response.status_code == 200
    assert pdf_response.status_code == 200
    for html in (html_response.get_data(as_text=True), captured["html"]):
        assert [int(value) for value in re.findall(r'data-invoice-id="(\d+)"', html)] == expected_ids
        assert "Mehrere Kursbuchungen" in html

    csv_response = client.get(f"/loads/statistics/export.csv?{query}")
    rows = list(csv.DictReader(
        io.StringIO(csv_response.data.decode("utf-8-sig")), delimiter=";",
    ))
    ambiguous_csv = [row for row in rows if row["Zeilentyp"] == "ambiguous_invoice"]
    assert [int(row["Rechnungs-ID"]) for row in ambiguous_csv] == expected_ids
    assert not [row for row in rows if row["Zeilentyp"] == "related_invoice"]
    assert all(row["Brutto"] == "290,00" for row in ambiguous_csv)

    xlsx_response = client.get(f"/loads/statistics/export.xlsx?{query}")
    sheet = load_workbook(io.BytesIO(xlsx_response.data), data_only=True).active
    columns = {cell.value: index for index, cell in enumerate(sheet[1])}
    ambiguous_xlsx = [
        row for row in sheet.iter_rows(min_row=2, values_only=True)
        if row[columns["Zeilentyp"]] == "ambiguous_invoice"
    ]
    assert [row[columns["Rechnungs-ID"]] for row in ambiguous_xlsx] == expected_ids
    assert all(row[columns["Brutto"]] == 290 for row in ambiguous_xlsx)


def test_pdf_invoice_count_training_variants_match_html_compact_and_normal(
    training_app, monkeypatch,
):
    from urllib.parse import urlencode

    app, fixture = training_app
    bob_keys = {"aff2_repeat", "aff2_single", "ek2_south", "normal_south"}
    alice_keys = [key for key in ALL_TRAINING_KEYS if key not in bob_keys]

    # Das Fixture enthält bereits eine AFF-Kursrechnung. Weitere direkte
    # Rechnungen werden über die vorhandenen Ausbildungs-Entries verteilt.
    direct_ids = []
    for index in range(23):
        entry_key = alice_keys[index % len(alice_keys)]
        direct_ids.append(_add_training_invoice(
            app,
            fixture["alice_id"],
            1000 + index,
            datetime(2026, 1, 6, 12),
            [{
                "entry_id": fixture["entries"][entry_key],
                "amount": "10.00",
                "description": "Direkte Ausbildungsrechnung",
            }],
        ))

    expected_ids = set(direct_ids) | {fixture["manual_invoice_id"]}
    expected_count = len(expected_ids)
    variants = (
        [("status_code", "__training_all__")],
        [
            ("status_code", "__training_classic__"),
            ("status_code", "__training_aff__"),
            ("status_code", "__training_student_plain__"),
        ],
    )

    for args in variants:
        context = _context(app, args)
        assert context["filtered_invoice_ids"] == expected_ids
        assert context["invoice_count"] == expected_count
        displayed_ids = [
            row["invoice_id"]
            for row in context["related_invoice_rows"] + context["ambiguous_invoice_rows"]
        ]
        assert len(displayed_ids) == len(set(displayed_ids)) == expected_count
        assert set(displayed_ids) == expected_ids
        assert context["invoice_overview_rows"] == []

        query = urlencode(args)
        html_response = _admin_client(app).get(f"/loads/statistics?{query}")
        assert html_response.status_code == 200
        html_text = html_response.get_data(as_text=True)
        assert_html_tile(
            html_text,
            "Rechnungen",
            expected_count,
            "text-muted",
            "fs-3 fw-bold",
        )
        html_ids = [int(value) for value in re.findall(r'data-invoice-id="(\d+)"', html_text)]
        assert len(html_ids) == len(set(html_ids)) == expected_count
        assert set(html_ids) == expected_ids

        for suffix in ("", "&compact=1"):
            pdf_html, document, _pdf_bytes = render_statistics_pdf(
                app, monkeypatch, query + suffix,
            )
            assert_html_tile(
                pdf_html,
                "Rechnungen",
                expected_count,
                "summary-label",
                "summary-value",
            )
            pdf_ids = [int(value) for value in re.findall(r'data-invoice-id="(\d+)"', pdf_html)]
            assert len(pdf_ids) == len(set(pdf_ids)) == expected_count
            assert set(pdf_ids) == set(html_ids) == expected_ids
            assert_operational_tiles(document, expected_count)


def test_step_b_training_collapse_preserves_course_and_deposit_data(training_app, monkeypatch):
    from urllib.parse import urlencode

    from test_statistics_multiselect import (
        _block_parser,
        _block_record,
        _block_content_signature,
        _collapse_data_signature,
    )

    app, fixture = training_app
    bob = fixture["bob_id"]
    full_id = _add_training_invoice(app, bob, 120, datetime(2026, 1, 10, 12), [
        {"source": "manual", "code": "course_ek2", "amount": "290.00"},
    ], prepaid=Decimal("100.00"))
    deposit_id = _add_training_invoice(app, bob, 121, datetime(2026, 1, 11, 12), [
        {"source": "manual", "code": "course_ek2_deposit", "amount": "100.00"},
    ])
    args = [("status_code", "__training_classic__"), ("person_id", str(bob))]
    expected_ids = [full_id, deposit_id]

    baseline = _context(app, args)
    assert _invoice_ids(baseline["related_invoice_rows"]) == expected_ids
    assert baseline["related_invoice_rows"][0]["invoice_kind"] == "Vollständige Kursrechnung Einweisungskurs 2"
    assert baseline["related_invoice_rows"][1]["invoice_kind"] == "Anzahlung Einweisungskurs 2"
    assert baseline["invoice_count"] == 2
    baseline_signature = _collapse_data_signature(baseline)

    collapsed_args = args + [("collapsed", "positions"), ("collapsed", "invoices")]
    collapsed = _context(app, collapsed_args)
    assert _collapse_data_signature(collapsed) == baseline_signature
    assert _invoice_ids(collapsed["related_invoice_rows"]) == expected_ids

    client = _admin_client(app)
    query = urlencode(args)
    open_html = client.get("/loads/statistics?" + query).get_data(as_text=True)
    assert [int(value) for value in re.findall(r'data-invoice-id="(\d+)"', open_html)] == expected_ids
    assert "Vollständige Kursrechnung" in open_html
    assert "Anzahlung" in open_html

    collapsed_html = client.get(
        "/loads/statistics?" + urlencode(collapsed_args)
    ).get_data(as_text=True)
    collapsed_html_parser = _block_parser(collapsed_html)
    assert collapsed_html_parser.triggers["positions"]["aria-expanded"] == "false"
    assert collapsed_html_parser.triggers["invoices"]["aria-expanded"] == "false"
    # HTML blendet nur per Bootstrap aus; Kurs- und Anzahlungsdaten bleiben im DOM.
    assert [int(value) for value in re.findall(r'data-invoice-id="(\d+)"', collapsed_html)] == expected_ids
    assert "Vollständige Kursrechnung" in collapsed_html
    assert "Anzahlung" in collapsed_html

    for compact in (False, True):
        suffix = "&compact=1" if compact else ""
        open_pdf_html, open_document, _ = render_statistics_pdf(
            app, monkeypatch, query + suffix,
        )
        assert [int(value) for value in re.findall(r'data-invoice-id="(\d+)"', open_pdf_html)] == expected_ids
        assert "Vollständige Kursrechnung" in open_pdf_html
        assert "Anzahlung" in open_pdf_html
        assert _block_record(_block_parser(open_pdf_html), "invoices")["tables"] == 2
        assert_operational_tiles(open_document, expected_invoice_count=2)

        pdf_args = collapsed_args + ([("compact", "1")] if compact else [])
        pdf_html, document, pdf_bytes = render_statistics_pdf(
            app, monkeypatch, urlencode(pdf_args),
        )
        assert pdf_bytes.startswith(b"%PDF")
        parser = _block_parser(pdf_html)
        positions = _block_record(parser, "positions")
        invoices = _block_record(parser, "invoices")
        assert positions["tables"] == positions["rows"] == 0
        assert invoices["tables"] == invoices["rows"] == 0
        assert _block_content_signature(positions)[2] == "A. Tatsächlich durchgeführte Sprünge"
        assert _block_content_signature(invoices)[2] == "B. Zugehörige Rechnungen (2)"
        assert 'data-invoice-id=' not in pdf_html
        assert_operational_tiles(document, expected_invoice_count=2)
