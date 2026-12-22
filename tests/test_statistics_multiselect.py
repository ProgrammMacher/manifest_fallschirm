import csv
import io
import re
import sys
from datetime import datetime
from decimal import Decimal
from html.parser import HTMLParser
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from werkzeug.datastructures import MultiDict
from werkzeug.exceptions import BadRequest

from statistics_pdf_helpers import assert_operational_tiles, render_statistics_pdf


class _SelectParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.selects = {}
        self._current = None

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "select":
            self._current = attributes.get("name")
            if self._current:
                self.selects[self._current] = {
                    "attrs": attributes,
                    "options": [],
                }
        elif tag == "option" and self._current:
            self.selects[self._current]["options"].append(attributes)

    def handle_endtag(self, tag):
        if tag == "select":
            self._current = None


def _selects(html):
    parser = _SelectParser()
    parser.feed(html)
    return parser.selects


STATISTICS_BLOCK_IDS = ("loads", "ranking", "positions", "invoices", "rental", "orga")
_VOID_HTML_TAGS = {
    "area", "base", "br", "col", "embed", "hr", "img", "input",
    "link", "meta", "param", "source", "track", "wbr",
}


class _StatisticsBlockParser(HTMLParser):
    """Erfasst Collapse-Blöcke einschließlich ihres weiterhin vorhandenen DOM-Inhalts."""

    def __init__(self):
        super().__init__()
        self.records = []
        self.triggers = {}
        self.collapsed_inputs = []
        self._open_records = []

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        if tag == "input" and attributes.get("name") == "collapsed":
            self.collapsed_inputs.append(attributes.get("value", ""))
        if attributes.get("data-statistics-block-toggle"):
            self.triggers[attributes["data-statistics-block-toggle"]] = attributes

        for record in self._open_records:
            if tag not in _VOID_HTML_TAGS:
                record["depth"] += 1
            if tag == "table":
                record["tables"] += 1
            elif tag == "tr":
                record["rows"] += 1

        block_id = attributes.get("data-statistics-block")
        if block_id:
            record = {
                "block_id": block_id,
                "attrs": attributes,
                "depth": 1,
                "tables": 0,
                "rows": 0,
                "text_parts": [],
            }
            self.records.append(record)
            self._open_records.append(record)

    def handle_endtag(self, tag):
        for record in self._open_records:
            record["depth"] -= 1
        while self._open_records and self._open_records[-1]["depth"] <= 0:
            self._open_records.pop()

    def handle_data(self, data):
        for record in self._open_records:
            record["text_parts"].append(data)


def _block_parser(html):
    parser = _StatisticsBlockParser()
    parser.feed(html)
    return parser


def _block_records(parser, block_id):
    return [record for record in parser.records if record["block_id"] == block_id]


def _block_record(parser, block_id):
    records = _block_records(parser, block_id)
    assert len(records) == 1, (block_id, len(records))
    return records[0]


def _block_content_signature(record):
    return (
        record["tables"],
        record["rows"],
        " ".join("".join(record["text_parts"]).split()),
    )


def _admin_client(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    return client


def _context(app, args=()):
    from app.routes.load import _build_statistics_context

    with app.test_request_context("/loads/statistics"):
        return _build_statistics_context(MultiDict(args))


def _load_ids(context):
    return {load.id for load in context["loads"]}


def _entry_ids(context):
    return {
        row["entry_id"]
        for row in context["matched_entries"]
        if row.get("entry_id")
    }


def _overview_ids(context):
    return [row["invoice_id"] for row in context["invoice_overview_rows"]]


def _collapse_data_signature(context):
    keys = (
        "total_loads", "total_entries", "invoice_count", "filtered_invoice_ids",
        "tank_loads", "gear_entries", "gross_sum_est", "net_sum_est",
        "vat_sum_est", "gross_sum_jumps", "net_sum_jumps", "vat_sum_jumps",
        "gross_sum_total", "net_sum_total", "vat_sum_total", "day_series",
        "status_series", "per_load", "matched_entries", "related_invoice_rows",
        "ambiguous_invoice_rows", "invoice_overview_rows", "jumper_ranking",
        "extra_rental_items", "extra_rental_sum_net", "extra_rental_sum_vat",
        "extra_rental_sum_gross", "extra_orga_items", "extra_orga_sum_net",
        "extra_orga_sum_vat", "extra_orga_sum_gross", "manual_invoice_rows",
        "manual_invoice_count", "manual_item_count", "manual_sum_gross",
        "manual_sum_net", "manual_sum_vat",
    )
    signature = {key: context[key] for key in keys}
    signature["load_ids"] = _load_ids(context)
    return signature


@pytest.fixture()
def multiselect_app(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime / "manifest_test.db"))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")
    monkeypatch.setenv("MANIFEST_ENABLE_MIGRATIONS", "0")

    from app import create_app, db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.person import Person

    app = create_app()
    app.config["TESTING"] = True
    with app.app_context():
        db.session.remove()
        db.drop_all()
        db.create_all()

        airfields = {
            1: Flugplatz(id=1, name="Dessau", active=True),
            2: Flugplatz(id=2, name="Historic", active=False),
            3: Flugplatz(id=3, name="Archived", active=False, deleted_at=datetime(2026, 1, 1)),
            4: Flugplatz(id=4, name="Unused Test", active=True),
            5: Flugplatz(id=5, name="Open Only", active=True),
        }
        aircrafts = {
            1: Aircraft(id=1, type="Cessna A", registration="D-A", seats=4, active=True),
            2: Aircraft(id=2, type="Cessna B", registration="D-B", seats=4, active=False),
            3: Aircraft(id=3, type="Cessna C", registration="D-C", seats=4, active=False, deleted_at=datetime(2026, 1, 1)),
            4: Aircraft(id=4, type="Unused", registration="D-D", seats=4, active=True),
            5: Aircraft(id=5, type="Open Only", registration="D-E", seats=4, active=True),
        }
        persons = {
            900157: Person(id=900157, first_name="Testperson", last_name="Mitglied A", phone="1", weight_kg=80, is_member=True),
            158: Person(id=158, first_name="Anna", last_name="Aktiv", phone="2", weight_kg=70, is_member=True),
            159: Person(id=159, first_name="Bob", last_name="Gast", phone="3", weight_kg=75),
            160: Person(id=160, first_name="Ingrid", last_name="Invoice", phone="4", weight_kg=65, is_member=True),
            161: Person(id=161, first_name="Archiv", last_name="Person", phone="5", weight_kg=70, deleted_at=datetime(2026, 1, 1)),
            162: Person(id=162, first_name="Unused", last_name="Person", phone="6", weight_kg=70),
            163: Person(id=163, first_name="Draft", last_name="Only", phone="7", weight_kg=70),
            164: Person(id=164, first_name="Deleted", last_name="Only", phone="8", weight_kg=70),
        }
        db.session.add_all([*airfields.values(), *aircrafts.values(), *persons.values()])
        db.session.flush()

        ids = {
            "airfields": airfields,
            "aircrafts": aircrafts,
            "persons": persons,
            "loads": {},
            "entries": {},
            "invoices": {},
        }

        from app.models.invoice import Invoice
        from app.models.invoice_item import InvoiceItem
        from app.models.load import Load
        from app.models.load_entry import LoadEntry

        def add_load(key, number, airfield_id, aircraft_id, status, day):
            load = Load(
                load_number=number,
                height_m=4000,
                status=status,
                actual_time=datetime(2026, 1, day, 10),
                airfield_id=airfield_id,
                aircraft_id=aircraft_id,
            )
            db.session.add(load)
            db.session.flush()
            ids["loads"][key] = load.id
            return load

        def add_entry(key, load, person_id, status):
            entry = LoadEntry(
                load_id=load.id,
                person_id=person_id,
                height_m=4000,
                status_code=status,
                gear_rental=False,
            )
            db.session.add(entry)
            db.session.flush()
            ids["entries"][key] = entry.id
            return entry

        load1 = add_load("l1", 1, 1, 1, "completed", 1)
        load2 = add_load("l2", 2, 2, 2, "completed", 2)
        load3 = add_load("l3", 3, 3, 3, "completed", 3)
        load4 = add_load("l4", 4, 1, 2, "completed", 4)
        load5 = add_load("l5", 5, 5, 5, "open", 5)

        add_entry("e1", load1, 158, "Verein")
        add_entry("e2", load1, 159, "Gast")
        add_entry("e3", load2, 158, "Verein")
        add_entry("e4", load2, 161, "Verein")
        add_entry("e5", load3, 159, "Gast")
        add_entry("e6", load4, 158, "Verein")
        add_entry("e7", load5, 158, "Verein")

        def add_invoice(
            key, person_id, seq, items, *,
            stage="final", deleted=False,
            document_type="invoice", membership_year=None, manual_title=None,
        ):
            invoice = Invoice(
                person_id=person_id,
                stage=stage,
                is_deleted=deleted,
                service_date=datetime(2026, 2, 1).date(),
                created_at=datetime(2026, 1, 20, 12),
                invoice_year=2026,
                seq_number=seq,
                document_type=document_type,
                membership_year=membership_year,
                manual_title=manual_title or f"Rechnung {seq}",
                total_amount=sum((Decimal(str(item[2])) for item in items), Decimal("0.00")),
            )
            db.session.add(invoice)
            db.session.flush()
            for entry_key, source, amount in items:
                db.session.add(InvoiceItem(
                    invoice_id=invoice.id,
                    load_entry_id=ids["entries"].get(entry_key) if entry_key else None,
                    item_source=source,
                    description=f"Position {seq}",
                    amount=Decimal(str(amount)),
                    net_amount=Decimal(str(amount)),
                    vat_amount=Decimal("0.00"),
                    vat_rate=Decimal("0.00"),
                    quantity=Decimal("1.00"),
                    unit_price_gross=Decimal(str(amount)),
                ))
            ids["invoices"][key] = invoice.id
            return invoice.id

        add_invoice("member_a", 900157, 1, [(None, "manual", "60.00")],
                    document_type="membership", membership_year=2027,
                    manual_title="Mitgliedsbeitrag 2027")
        add_invoice("anna_manual", 158, 2, [(None, "manual", "5.00")])
        # item_source="load" mit NULL-Entry ist trotzdem ohne Load-Bezug.
        add_invoice("ingrid_manual", 160, 3, [(None, "load", "25.00")])
        add_invoice("direct1", 158, 4, [
            ("e1", "load", "10.00"),
            # manueller Quelltext mit Entry-Bezug darf nicht als frei schwebend gelten
            ("e1", "manual", "2.00"),
        ])
        add_invoice("direct2", 158, 5, [("e3", "load", "20.00")])
        add_invoice("direct3", 159, 6, [("e5", "load", "30.00")])
        add_invoice("draft_direct", 158, 7, [("e1", "load", "40.00")], stage="draft")
        add_invoice("deleted_direct", 158, 8, [("e1", "load", "50.00")], deleted=True)
        add_invoice("draft_only", 163, 9, [(None, "manual", "70.00")], stage="draft")
        add_invoice("deleted_only", 164, 10, [(None, "manual", "80.00")], deleted=True)
        db.session.commit()

    yield app, ids
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


def test_single_and_multiple_airfields_and_aircraft(multiselect_app):
    app, ids = multiselect_app
    loads = ids["loads"]
    entries = ids["entries"]

    single = _context(app, [("airfield_id", "1")])
    assert _load_ids(single) == {loads["l1"], loads["l4"]}

    multiple = _context(app, [
        ("airfield_id", "1"),
        ("airfield_id", "2"),
        ("airfield_id", "1"),
    ])
    assert _load_ids(multiple) == {loads["l1"], loads["l2"], loads["l4"]}
    assert multiple["total_loads"] == 3
    assert multiple["total_entries"] == 5
    assert len(_entry_ids(multiple)) == 5

    single_aircraft = _context(app, [("aircraft_id", "1")])
    assert _load_ids(single_aircraft) == {loads["l1"]}
    multiple_aircraft = _context(app, [
        ("aircraft_id", "1"),
        ("aircraft_id", "2"),
    ])
    assert _load_ids(multiple_aircraft) == {loads["l1"], loads["l2"], loads["l4"]}

    combined = _context(app, [
        ("airfield_id", "1"),
        ("airfield_id", "2"),
        ("aircraft_id", "2"),
        ("person_id", "158"),
    ])
    assert _load_ids(combined) == {loads["l2"], loads["l4"]}
    assert _entry_ids(combined) == {entries["e3"], entries["e6"]}
    assert combined["total_entries"] == 2


def test_single_and_multiple_persons_without_double_counting(multiselect_app):
    app, ids = multiselect_app
    loads = ids["loads"]
    entries = ids["entries"]

    single = _context(app, [("person_id", "158")])
    assert _load_ids(single) == {loads["l1"], loads["l2"], loads["l4"]}
    assert _entry_ids(single) == {entries["e1"], entries["e3"], entries["e6"]}

    multiple = _context(app, [
        ("person_id", "158"),
        ("person_id", "159"),
        ("person_id", "158"),
    ])
    assert _load_ids(multiple) == {
        loads["l1"], loads["l2"], loads["l3"], loads["l4"],
    }
    assert _entry_ids(multiple) == {
        entries["e1"], entries["e2"], entries["e3"],
        entries["e5"], entries["e6"],
    }
    assert multiple["total_loads"] == 4
    assert multiple["total_entries"] == 5

    other = _context(app, [("person_id", "159")])
    assert _load_ids(other) == {loads["l1"], loads["l3"]}
    assert _entry_ids(other) == {entries["e2"], entries["e5"]}

    archived = _context(app, [("person_id", "161")])
    assert _load_ids(archived) == {loads["l2"]}
    assert _entry_ids(archived) == {entries["e4"]}


def test_relevant_dropdowns_and_native_multiselect_markup(multiselect_app):
    app, _ids = multiselect_app
    expected_airfields = {1, 2, 3}
    expected_aircrafts = {1, 2, 3}
    expected_persons = {900157, 158, 159, 160, 161}

    for args in (
        (),
        (("airfield_id", "1"), ("person_id", "900157")),
        (("aircraft_id", "2"), ("person_id", "160")),
    ):
        context = _context(app, args)
        assert {af.id for af in context["airfields"]} == expected_airfields
        assert {ac.id for ac in context["aircrafts"]} == expected_aircrafts
        assert {p.id for p in context["persons"]} == expected_persons

    query = urlencode([
        ("airfield_id", "1"),
        ("airfield_id", "2"),
        ("aircraft_id", "2"),
        ("aircraft_id", "3"),
        ("person_id", "900157"),
        ("person_id", "160"),
    ])
    html = _admin_client(app).get(f"/loads/statistics?{query}").get_data(as_text=True)
    selects = _selects(html)

    for name, expected, expected_size in (
        ("airfield_id", {1, 2}, "6"),
        ("aircraft_id", {2, 3}, "6"),
        ("person_id", {900157, 158, 160, 161}, "9"),
    ):
        select = selects[name]
        assert "multiple" in select["attrs"]
        assert select["attrs"]["size"] == expected_size
        values = {
            int(option["value"])
            for option in select["options"]
            if option.get("value")
        }
        assert values == expected
        assert all("selected" not in option for option in select["options"] if not option.get("value"))

    assert {
        int(option["value"])
        for option in selects["airfield_id"]["options"]
        if option.get("value") and "selected" in option
    } == {1, 2}
    assert {
        int(option["value"])
        for option in selects["aircraft_id"]["options"]
        if option.get("value") and "selected" in option
    } == {2, 3}
    assert {
        int(option["value"])
        for option in selects["person_id"]["options"]
        if option.get("value") and "selected" in option
    } == {900157, 160}

    assert "multiple" in selects["status_code"]["attrs"]
    assert selects["status_code"]["attrs"]["size"] == "9"
    assert "Klassische Ausbildung Kurs gesamt" in html
    assert "AFF-Ausbildung gesamt" in html
    assert "Strg" in html and "Shift" in html
    assert "(archiviert)" in html and "(inaktiv)" in html
    assert "Ausgewählt: 2" in html

    assert "select.selectedIndex = 0" not in html
    assert "select.value = match.id" not in html
    assert "option.style.display" in html
    assert "select.selectedOptions" in html
    assert "personSelectionSummary" in html
    assert "function setDatePreset" in html

    base_html = _admin_client(app).get("/loads/statistics").get_data(as_text=True)
    base_selects = _selects(base_html)
    for name in ("airfield_id", "aircraft_id", "person_id"):
        all_option = next(option for option in base_selects[name]["options"] if not option.get("value"))
        assert "selected" in all_option


def test_invoice_scope_person_selection_and_unique_ids(multiselect_app):
    app, ids = multiselect_app
    loads = ids["loads"]
    entries = ids["entries"]
    invoices = ids["invoices"]

    member_a = _context(app, [("person_id", "900157")])
    assert member_a["total_loads"] == 0
    assert member_a["total_entries"] == 0
    assert member_a["invoice_count"] == 1
    assert member_a["gross_sum_total"] == Decimal("60.00")
    assert member_a["status_series"] == []
    assert member_a["jumper_ranking"] == []

    repeated = _context(app, [("person_id", "900157"), ("person_id", "900157")])
    assert repeated["invoice_count"] == 1
    assert repeated["manual_item_count"] == 1
    assert repeated["gross_sum_total"] == Decimal("60.00")

    airfield_only = _context(app, [("airfield_id", "1")])
    assert _load_ids(airfield_only) == {loads["l1"], loads["l4"]}
    assert airfield_only["manual_item_count"] == 0
    assert airfield_only["filtered_invoice_ids"] == {invoices["direct1"]}
    assert airfield_only["invoice_count"] == 1

    aircraft_only = _context(app, [("aircraft_id", "2")])
    assert _load_ids(aircraft_only) == {loads["l2"], loads["l4"]}
    assert aircraft_only["manual_item_count"] == 0
    assert aircraft_only["filtered_invoice_ids"] == {invoices["direct2"]}

    member_a_with_airfield = _context(app, [
        ("airfield_id", "1"),
        ("person_id", "900157"),
    ])
    assert member_a_with_airfield["total_loads"] == 0
    assert member_a_with_airfield["total_entries"] == 0
    assert member_a_with_airfield["invoice_count"] == 1
    assert member_a_with_airfield["gross_sum_total"] == Decimal("60.00")
    assert member_a_with_airfield["manual_invoice_rows"][0]["airfield"] == "flugplatzunabhängig"
    assert member_a_with_airfield["matched_entries"][0]["airfield"] == "flugplatzunabhängig"
    assert _overview_ids(member_a_with_airfield) == [invoices["member_a"]]
    assert member_a_with_airfield["invoice_overview_rows"][0]["gross"] == Decimal("60.00")
    assert member_a_with_airfield["invoice_overview_rows"][0]["invoice_kind"] == "Flugplatzunabhängige Rechnung"

    ingrid_with_aircraft = _context(app, [
        ("aircraft_id", "2"),
        ("person_id", "160"),
    ])
    assert ingrid_with_aircraft["total_loads"] == 0
    assert ingrid_with_aircraft["invoice_count"] == 1
    assert ingrid_with_aircraft["gross_sum_total"] == Decimal("25.00")

    two_invoice_persons = _context(app, [
        ("airfield_id", "1"),
        ("person_id", "900157"),
        ("person_id", "160"),
    ])
    assert two_invoice_persons["total_loads"] == 0
    assert two_invoice_persons["total_entries"] == 0
    assert two_invoice_persons["invoice_count"] == 2
    assert two_invoice_persons["manual_item_count"] == 2
    assert two_invoice_persons["gross_sum_total"] == Decimal("85.00")
    assert two_invoice_persons["filtered_invoice_ids"] == {
        invoices["member_a"], invoices["ingrid_manual"],
    }

    anna_with_airfield = _context(app, [
        ("airfield_id", "1"),
        ("person_id", "158"),
    ])
    assert _load_ids(anna_with_airfield) == {loads["l1"], loads["l4"]}
    assert _entry_ids(anna_with_airfield) == {entries["e1"], entries["e6"]}
    assert anna_with_airfield["manual_item_count"] == 1
    assert anna_with_airfield["manual_sum_gross"] == Decimal("5.00")
    assert anna_with_airfield["filtered_invoice_ids"] == {
        invoices["direct1"], invoices["anna_manual"],
    }
    assert anna_with_airfield["invoice_count"] == 2
    assert set(_overview_ids(anna_with_airfield)) == anna_with_airfield["filtered_invoice_ids"]
    assert len(_overview_ids(anna_with_airfield)) == anna_with_airfield["invoice_count"]

    unfiltered = _context(app)
    assert unfiltered["manual_item_count"] == 3
    assert unfiltered["filtered_invoice_ids"] == {
        invoices["member_a"],
        invoices["anna_manual"],
        invoices["ingrid_manual"],
        invoices["direct1"],
        invoices["direct2"],
        invoices["direct3"],
    }
    assert unfiltered["invoice_count"] == 6
    overview_ids = _overview_ids(unfiltered)
    assert len(overview_ids) == len(set(overview_ids)) == unfiltered["invoice_count"]
    assert set(overview_ids) == unfiltered["filtered_invoice_ids"]
    direct1_overview = next(
        row for row in unfiltered["invoice_overview_rows"]
        if row["invoice_id"] == invoices["direct1"]
    )
    assert direct1_overview["gross"] == Decimal("12.00")
    assert direct1_overview["invoice_kind"] == "Rechnung mit LoadEntry-Bezug"
    ingrid_overview = next(
        row for row in unfiltered["invoice_overview_rows"]
        if row["invoice_id"] == invoices["ingrid_manual"]
    )
    assert ingrid_overview["invoice_kind"] == "Flugplatzunabhängige Rechnung"
    assert ingrid_overview["gross"] == Decimal("25.00")
    assert invoices["draft_direct"] not in unfiltered["filtered_invoice_ids"]
    assert invoices["deleted_direct"] not in unfiltered["filtered_invoice_ids"]
    assert invoices["draft_only"] not in unfiltered["filtered_invoice_ids"]
    assert invoices["deleted_only"] not in unfiltered["filtered_invoice_ids"]
    assert all(
        row["item_type"] == "Flugplatzunabhängige Rechnungsposition"
        for row in unfiltered["manual_invoice_rows"]
    )


def test_invalid_empty_and_unknown_ids_are_safe(multiselect_app):
    app, _ids = multiselect_app

    with pytest.raises(BadRequest):
        _context(app, [("airfield_id", "abc")])
    with pytest.raises(BadRequest):
        _context(app, [("person_id", "0")])
    with pytest.raises(BadRequest):
        _context(app, [("aircraft_id", "-1")])

    client = _admin_client(app)
    for url in (
        "/loads/statistics?airfield_id=abc",
        "/loads/statistics/report.pdf?aircraft_id=0",
        "/loads/statistics/export.csv?person_id=-1",
        "/loads/statistics/export.xlsx?airfield_id=xyz",
    ):
        assert client.get(url).status_code == 400, url

    empty = _context(app, [("airfield_id", "")])
    assert empty["total_loads"] == 4
    assert empty["invoice_count"] == 6

    unknown = _context(app, [("airfield_id", "999")])
    assert unknown["total_loads"] == 0
    assert unknown["total_entries"] == 0
    assert unknown["manual_item_count"] == 0
    assert unknown["invoice_count"] == 0
    assert unknown["invoice_overview_rows"] == []


def test_html_pdf_csv_xlsx_and_fallbacks_preserve_repeated_filters(
    multiselect_app, monkeypatch,
):
    from html import unescape

    from openpyxl import load_workbook

    app, ids = multiselect_app
    loads = ids["loads"]
    entries = ids["entries"]
    invoices = ids["invoices"]
    args = [
        ("airfield_id", "1"),
        ("airfield_id", "2"),
        ("aircraft_id", "2"),
        ("person_id", "158"),
        ("status_code", "Verein"),
        ("status_code", "Verein"),
    ]
    query = urlencode(args)

    context = _context(app, args)
    assert _load_ids(context) == {loads["l2"], loads["l4"]}
    assert _entry_ids(context) == {entries["e3"], entries["e6"]}
    assert context["filtered_invoice_ids"] == {
        invoices["direct2"], invoices["anna_manual"],
    }
    assert context["invoice_count"] == 2
    assert set(_overview_ids(context)) == context["filtered_invoice_ids"]
    assert len(_overview_ids(context)) == context["invoice_count"]
    summary = "\n".join(context["print_filter_summary"])
    assert "Dessau" in summary and "Historic" in summary
    assert "Cessna B" in summary and "Anna" in summary

    client = _admin_client(app)
    html_response = client.get(f"/loads/statistics?{query}")
    assert html_response.status_code == 200
    html = html_response.get_data(as_text=True)
    html_invoice_ids = [int(value) for value in re.findall(r'data-invoice-id="(\d+)"', html)]
    assert len(html_invoice_ids) == len(set(html_invoice_ids)) == context["invoice_count"]
    assert set(html_invoice_ids) == context["filtered_invoice_ids"]
    assert "Vollständige Rechnungsbeträge zur Information" in html
    assert "nicht erneut zur Statistik-Gesamtsumme addiert" in html
    for endpoint in ("export.csv", "export.xlsx"):
        match = re.search(rf'href="([^"]*{re.escape(endpoint)}[^"]*)"', html)
        assert match, endpoint
        params = parse_qs(urlsplit(unescape(match.group(1))).query)
        assert params["airfield_id"] == ["1", "2"]
        assert params["aircraft_id"] == ["2"]
        assert params["person_id"] == ["158"]
        assert params["status_code"] == ["Verein", "Verein"]

    pdf_html, document, _pdf_bytes = render_statistics_pdf(app, monkeypatch, query)
    assert_operational_tiles(document, 2)
    pdf_invoice_ids = [int(value) for value in re.findall(r'data-invoice-id="(\d+)"', pdf_html)]
    assert len(pdf_invoice_ids) == len(set(pdf_invoice_ids)) == context["invoice_count"]
    assert set(pdf_invoice_ids) == set(html_invoice_ids) == context["filtered_invoice_ids"]
    assert "Vollständige Rechnungsbeträge zur Information" in pdf_html
    assert "nicht erneut zur Statistik-Gesamtsumme addiert" in pdf_html
    assert "Dessau" in pdf_html and "Historic" in pdf_html
    assert "Cessna B" in pdf_html and "Anna" in pdf_html

    csv_response = client.get(f"/loads/statistics/export.csv?{query}")
    assert csv_response.status_code == 200
    rows = list(csv.DictReader(
        io.StringIO(csv_response.data.decode("utf-8-sig")),
        delimiter=";",
    ))
    entry_rows = [row for row in rows if row["Zeilentyp"] == "entry"]
    assert len(entry_rows) == 2
    assert {int(row["Load-ID"]) for row in entry_rows} == {loads["l2"], loads["l4"]}
    assert {int(row["Entry-ID"]) for row in entry_rows} == {entries["e3"], entries["e6"]}
    assert {int(row["Person-ID"]) for row in entry_rows} == {158}

    xlsx_response = client.get(f"/loads/statistics/export.xlsx?{query}")
    assert xlsx_response.status_code == 200
    sheet = load_workbook(io.BytesIO(xlsx_response.data), data_only=True).active
    headers = [cell.value for cell in sheet[1]]
    records = [
        dict(zip(headers, values))
        for values in sheet.iter_rows(min_row=2, values_only=True)
    ]
    entry_records = [row for row in records if row["Zeilentyp"] == "entry"]
    assert len(entry_records) == 2
    assert {row["Load-ID"] for row in entry_records} == {loads["l2"], loads["l4"]}
    assert {row["Person-ID"] for row in entry_records} == {158}

    from app.routes import load as load_routes

    monkeypatch.setattr(
        load_routes,
        "generate_pdf_from_html",
        lambda *_args, **_kwargs: (None, "Test-PDF-Fehler"),
    )
    pdf_fallback = client.get(
        f"/loads/statistics/report.pdf?{query}",
        follow_redirects=False,
    )
    assert pdf_fallback.status_code == 302
    fallback_params = parse_qs(urlsplit(pdf_fallback.headers["Location"]).query)
    assert fallback_params["airfield_id"] == ["1", "2"]
    assert fallback_params["aircraft_id"] == ["2"]
    assert fallback_params["person_id"] == ["158"]
    assert fallback_params["status_code"] == ["Verein", "Verein"]

    monkeypatch.setitem(sys.modules, "openpyxl", None)
    xlsx_fallback = client.get(
        f"/loads/statistics/export.xlsx?{query}",
        follow_redirects=False,
    )
    assert xlsx_fallback.status_code == 302
    fallback_url = urlsplit(xlsx_fallback.headers["Location"])
    assert fallback_url.path.endswith("/loads/statistics/export.csv")
    fallback_params = parse_qs(fallback_url.query)
    assert fallback_params["airfield_id"] == ["1", "2"]


    assert fallback_params["aircraft_id"] == ["2"]
    assert fallback_params["person_id"] == ["158"]
    assert fallback_params["status_code"] == ["Verein", "Verein"]


def test_invoice_overview_synthetic_person_reference_and_training_exclusion(
    multiselect_app, monkeypatch,
):
    from datetime import timedelta

    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    app, _ids = multiselect_app
    with app.app_context():
        person = Person(
            id=900017,
            first_name="Testperson",
            last_name="Kurs B",
            phone="0",
            weight_kg=80,
            is_member=True,
            is_teacher=True,
            is_video=True,
        )
        db.session.add(person)
        db.session.flush()
        entry_ids = []
        for index in range(38):
            load = Load(
                load_number=100 + index,
                height_m=4000,
                status="completed",
                actual_time=datetime(2026, 1, 1, 10) + timedelta(days=index),
                airfield_id=1,
                aircraft_id=1,
            )
            db.session.add(load)
            db.session.flush()
            status = "Verein" if index < 23 else ("Lehrer" if index < 37 else "Video")
            entry = LoadEntry(
                load_id=load.id,
                person_id=person.id,
                height_m=4000,
                status_code=status,
                gear_rental=False,
            )
            db.session.add(entry)
            db.session.flush()
            entry_ids.append(entry.id)

        direct_ids = []
        for index, amount in enumerate(("86", "468", "160", "-3", "0", "0", "0")):
            invoice = Invoice(
                person_id=person.id,
                stage="final",
                service_date=datetime(2026, 2, 1).date(),
                created_at=datetime(2026, 1, 20, 12),
                invoice_year=2026,
                seq_number=100 + index,
                manual_title=f"Direktrechnung {index}",
                total_amount=Decimal(amount),
            )
            db.session.add(invoice)
            db.session.flush()
            db.session.add(InvoiceItem(
                invoice_id=invoice.id,
                load_entry_id=entry_ids[index % len(entry_ids)],
                item_source="load",
                description=f"Direktposition {index}",
                amount=Decimal(amount),
                net_amount=Decimal(amount),
                vat_amount=Decimal("0.00"),
                vat_rate=Decimal("0.00"),
            ))
            direct_ids.append(invoice.id)

        membership = Invoice(
            person_id=person.id,
            stage="final",
            service_date=datetime(2027, 12, 31).date(),
            created_at=datetime(2026, 12, 4, 21, 3, 42),
            invoice_year=2026,
            seq_number=107,
            document_type="membership",
            membership_year=2027,
            manual_title="Mitgliedsbeitrag 2027",
            total_amount=Decimal("150.00"),
        )
        db.session.add(membership)
        db.session.flush()
        db.session.add(InvoiceItem(
            invoice_id=membership.id,
            load_entry_id=None,
            item_source="manual",
            manual_position_code="membership",
            description="Mitgliedsbeitrag 2027 (Normal, 12/12 Monate)",
            amount=Decimal("150.00"),
            net_amount=Decimal("150.00"),
            vat_amount=Decimal("0.00"),
            vat_rate=Decimal("0.00"),
        ))
        membership_id = membership.id
        db.session.commit()

    expected_ids = set(direct_ids) | {membership_id}
    context = _context(app, [("person_id", "900017"), ("show_invoice_number", "")])
    assert _entry_ids(context) == set(entry_ids)
    assert context["total_entries"] == len(entry_ids)
    assert context["invoice_count"] == len(expected_ids)
    assert context["filtered_invoice_ids"] == expected_ids

    overview_ids = _overview_ids(context)
    assert len(overview_ids) == len(set(overview_ids)) == len(expected_ids)
    assert set(overview_ids) == expected_ids
    gross_by_id = {
        row["invoice_id"]: row["gross"]
        for row in context["invoice_overview_rows"]
    }
    assert gross_by_id[direct_ids[3]] == Decimal("-3.00")
    assert gross_by_id[direct_ids[4]] == Decimal("0.00")
    assert gross_by_id[membership_id] == Decimal("150.00")
    membership_row = next(
        row for row in context["invoice_overview_rows"]
        if row["invoice_id"] == membership_id
    )
    assert membership_row["invoice_kind"] == "Flugplatzunabhängige Rechnung"
    assert membership_row["invoice_time_label"] == "21:03"
    assert context["gross_sum_total"] == (
        context["gross_sum_jumps"]
        + context["extra_rental_sum_gross"]
        + context["extra_orga_sum_gross"]
        + context["manual_sum_gross"]
    )

    client = _admin_client(app)
    query = "person_id=900017&show_invoice_number="
    html = client.get(f"/loads/statistics?{query}").get_data(as_text=True)
    html_ids = [int(value) for value in re.findall(r'data-invoice-id="(\d+)"', html)]
    assert len(html_ids) == len(set(html_ids)) == len(expected_ids)
    assert set(html_ids) == expected_ids
    assert 'id="generalInvoiceTable"' in html
    assert "Vollständige Rechnungsbeträge zur Information" in html
    assert "nicht erneut zur Statistik-Gesamtsumme addiert" in html

    # Lange Tabellen bleiben beim Einklappen vollständig im DOM und damit
    # für die vorhandene Suche/Sortierung erhalten (38 echte Entries).
    collapsed_long_html = client.get(
        f"/loads/statistics?{query}&collapsed=loads&collapsed=positions"
    ).get_data(as_text=True)
    open_long_parser = _block_parser(html)
    collapsed_long_parser = _block_parser(collapsed_long_html)
    for block_id in ("loads", "positions"):
        assert _block_content_signature(
            _block_record(collapsed_long_parser, block_id)
        ) == _block_content_signature(_block_record(open_long_parser, block_id))
        assert "show" not in _block_record(
            collapsed_long_parser, block_id
        )["attrs"]["class"].split()

    for suffix in ("", "&compact=1"):
        pdf_html, _document, _pdf_bytes = render_statistics_pdf(
            app, monkeypatch, query + suffix,
        )
        pdf_ids = [int(value) for value in re.findall(r'data-invoice-id="(\d+)"', pdf_html)]
        assert len(pdf_ids) == len(set(pdf_ids)) == len(expected_ids)
        assert set(pdf_ids) == set(html_ids) == expected_ids
        assert "Vollständige Rechnungsbeträge zur Information" in pdf_html
        assert "nicht erneut zur Statistik-Gesamtsumme addiert" in pdf_html

    training = _context(app, [
        ("person_id", "900017"),
        ("status_code", "__training_all__"),
    ])
    assert training["total_entries"] == 0
    assert training["invoice_count"] == 0
    assert training["related_invoice_rows"] == []
    assert training["ambiguous_invoice_rows"] == []
    assert training["invoice_overview_rows"] == []


def test_step_a_each_block_collapses_independently_without_losing_content(multiselect_app):
    app, _ids = multiselect_app
    client = _admin_client(app)
    baseline_context = _context(app)
    baseline_signature = _collapse_data_signature(baseline_context)
    baseline_html = client.get("/loads/statistics").get_data(as_text=True)
    baseline = _block_parser(baseline_html)

    for heading in (
        "Durchgeführte Loads (Detail)",
        "Springer-Ranking",
        "Gefilterte Positionen (",
        "Rechnungen (",
        "Zusatzpositionen – Schirmmiete",
        "Zusatzpositionen – Organisationspauschale",
    ):
        assert heading in baseline_html

    assert set(baseline.triggers) == set(STATISTICS_BLOCK_IDS)
    assert baseline.collapsed_inputs == []
    baseline_content = {}
    for block_id in STATISTICS_BLOCK_IDS:
        trigger = baseline.triggers[block_id]
        record = _block_record(baseline, block_id)
        baseline_content[block_id] = _block_content_signature(record)
        assert trigger["role"] == "button"
        assert trigger["tabindex"] == "0"
        assert trigger["data-bs-toggle"] == "collapse"
        assert trigger["aria-expanded"] == "true"
        assert trigger["aria-controls"] == record["attrs"]["id"]
        assert trigger["data-bs-target"] == "#" + record["attrs"]["id"]
        assert record["attrs"]["role"] == "region"
        assert record["attrs"]["aria-labelledby"] == trigger["id"]
        assert "show" in record["attrs"]["class"].split()

    assert "window.bootstrap.Collapse" in baseline_html
    assert 'content.addEventListener("show.bs.collapse"' in baseline_html
    assert 'content.addEventListener("hide.bs.collapse"' in baseline_html
    assert '["Enter", " ", "Spacebar"]' in baseline_html
    assert "window.history.replaceState" in baseline_html
    assert "params.append(\"collapsed\", blockId)" in baseline_html

    baseline_invoice_ids = re.findall(r'data-invoice-id="(\d+)"', baseline_html)
    for collapsed_id in STATISTICS_BLOCK_IDS:
        response = client.get(f"/loads/statistics?collapsed={collapsed_id}")
        assert response.status_code == 200
        html = response.get_data(as_text=True)
        parser = _block_parser(html)
        assert parser.collapsed_inputs == [collapsed_id]

        for block_id in STATISTICS_BLOCK_IDS:
            trigger = parser.triggers[block_id]
            record = _block_record(parser, block_id)
            should_be_collapsed = block_id == collapsed_id
            assert trigger["aria-expanded"] == ("false" if should_be_collapsed else "true")
            assert ("show" in record["attrs"]["class"].split()) == (not should_be_collapsed)
            assert _block_content_signature(record) == baseline_content[block_id]

        assert re.findall(r'data-invoice-id="(\d+)"', html) == baseline_invoice_ids
        collapsed_context = _context(app, [("collapsed", collapsed_id)])
        assert collapsed_context["collapsed_block_ids"] == [collapsed_id]
        assert _collapse_data_signature(collapsed_context) == baseline_signature


def test_step_a_multiple_collapsed_filters_quick_reload_pdf_url_and_reset(multiselect_app):
    from html import unescape

    app, _ids = multiselect_app
    client = _admin_client(app)
    filter_args = [
        ("airfield_id", "1"),
        ("airfield_id", "2"),
        ("aircraft_id", "2"),
        ("person_id", "158"),
        ("person_id", "159"),
        ("status_code", "Verein"),
        ("status_code", "Gast"),
    ]
    baseline_context = _context(app, filter_args)
    collapsed_args = filter_args + [
        ("collapsed", "ranking"),
        ("collapsed", "invoices"),
        ("collapsed", "ranking"),
        ("collapsed", "unbekannt"),
    ]
    collapsed_context = _context(app, collapsed_args)
    assert collapsed_context["collapsed_block_ids"] == ["ranking", "invoices"]
    assert _collapse_data_signature(collapsed_context) == _collapse_data_signature(baseline_context)

    baseline_response = client.get("/loads/statistics?" + urlencode(filter_args))
    response = client.get("/loads/statistics?" + urlencode(collapsed_args))
    assert baseline_response.status_code == response.status_code == 200
    baseline_html = baseline_response.get_data(as_text=True)
    html = response.get_data(as_text=True)
    parser = _block_parser(html)
    assert parser.collapsed_inputs == ["ranking", "invoices"]
    assert "unbekannt" not in parser.collapsed_inputs

    for block_id in STATISTICS_BLOCK_IDS:
        expected_collapsed = block_id in {"ranking", "invoices"}
        assert parser.triggers[block_id]["aria-expanded"] == (
            "false" if expected_collapsed else "true"
        )
        record = _block_record(parser, block_id)
        assert ("show" in record["attrs"]["class"].split()) == (not expected_collapsed)

    def selected_values(source, name):
        return [
            option.get("value")
            for option in _selects(source)[name]["options"]
            if "selected" in option and option.get("value")
        ]

    for name in ("airfield_id", "aircraft_id", "person_id", "status_code"):
        assert selected_values(html, name) == selected_values(baseline_html, name)

    form_position = html.index('id="statisticsFilterForm"')
    form_start = html.rfind("<form", 0, form_position)
    form_end = html.index("</form>", form_position)
    hidden_position = html.index('id="statisticsCollapsedInputs"')
    assert form_start < hidden_position < form_end
    assert "fromInput.closest('form').submit();" in html

    quick_args = filter_args + [
        ("from", "2026-01-01"),
        ("to", "2026-01-31"),
        ("collapsed", "ranking"),
        ("collapsed", "invoices"),
    ]
    quick_url = "/loads/statistics?" + urlencode(quick_args)
    quick_response = client.get(quick_url)
    assert quick_response.status_code == 200
    quick_html = quick_response.get_data(as_text=True)
    quick_parser = _block_parser(quick_html)
    assert quick_parser.collapsed_inputs == ["ranking", "invoices"]
    assert quick_parser.triggers["ranking"]["aria-expanded"] == "false"
    assert quick_parser.triggers["invoices"]["aria-expanded"] == "false"
    assert quick_parser.triggers["loads"]["aria-expanded"] == "true"
    for name in ("airfield_id", "aircraft_id", "person_id", "status_code"):
        assert selected_values(quick_html, name) == selected_values(baseline_html, name)

    # Reload mit identischer URL: Zustand und Daten bleiben gleich.
    reload_response = client.get(quick_url)
    reload_html = reload_response.get_data(as_text=True)
    reload_parser = _block_parser(reload_html)
    assert reload_parser.collapsed_inputs == quick_parser.collapsed_inputs
    assert {
        key: value["aria-expanded"] for key, value in reload_parser.triggers.items()
    } == {
        key: value["aria-expanded"] for key, value in quick_parser.triggers.items()
    }
    assert _collapse_data_signature(_context(app, quick_args)) == _collapse_data_signature(
        _context(app, quick_args)
    )

    pdf_match = re.search(r'id="statsPdfButton"\s+href="([^"]+)"', quick_html)
    assert pdf_match
    pdf_params = parse_qs(urlsplit(unescape(pdf_match.group(1))).query)
    assert pdf_params["collapsed"] == ["ranking", "invoices"]
    assert pdf_params["compact"] == ["1"]
    assert pdf_params["airfield_id"] == ["1", "2"]
    assert pdf_params["aircraft_id"] == ["2"]
    assert pdf_params["person_id"] == ["158", "159"]
    assert pdf_params["status_code"] == ["Verein", "Gast"]
    assert pdf_params["from"] == ["2026-01-01"]
    assert pdf_params["to"] == ["2026-01-31"]

    reset_match = re.search(
        r'<a class="btn btn-outline-secondary w-100" href="([^"]+)">\s*'
        r'<i class="bi bi-x-circle"></i> Reset\s*</a>',
        quick_html,
    )
    assert reset_match
    assert urlsplit(unescape(reset_match.group(1))).query == ""
    reset_html = client.get(unescape(reset_match.group(1))).get_data(as_text=True)
    reset_parser = _block_parser(reset_html)
    assert reset_parser.collapsed_inputs == []
    assert all(
        trigger["aria-expanded"] == "true"
        for trigger in reset_parser.triggers.values()
    )
    assert all(
        "show" in _block_record(reset_parser, block_id)["attrs"]["class"].split()
        for block_id in STATISTICS_BLOCK_IDS
    )
