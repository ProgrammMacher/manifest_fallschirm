"""Alternative A: abhängige Statistikoptionen ohne aktive extra_type-Filter."""
from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal
from html import unescape
import re
from statistics import median
from time import perf_counter
from urllib.parse import parse_qs, urlsplit, urlencode

import pytest
from sqlalchemy import event
from werkzeug.datastructures import MultiDict

from test_statistics_extra_position_filter import (
    _seed_statistics_data,
    statistics_app as extra_statistics_app,
)
from test_statistics_multiselect import _admin_client, _selects, multiselect_app
from test_statistics_training_filters import training_app


@contextmanager
def _count_selects(app):
    from app import db

    statements = []

    def _before_cursor_execute(_conn, _cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    with app.app_context():
        event.listen(db.engine, "before_cursor_execute", _before_cursor_execute)
        try:
            yield statements
        finally:
            event.remove(db.engine, "before_cursor_execute", _before_cursor_execute)


def _run_context(app, args, *, html):
    from app import db

    with app.app_context():
        db.session.remove()
    started = perf_counter()
    with _count_selects(app) as statements:
        with app.test_request_context("/loads/statistics?" + urlencode(args)):
            if html:
                from app.routes.load import _build_statistics_html_context
                context = _build_statistics_html_context(MultiDict(args))
            else:
                from app.routes.load import _build_statistics_context
                context = _build_statistics_context(MultiDict(args))
    return context, len(statements), perf_counter() - started


def _measure_median(app, args, *, html):
    _run_context(app, args, html=html)  # Warmup
    runs = [_run_context(app, args, html=html) for _ in range(3)]
    context = runs[-1][0]
    return context, int(median(run[1] for run in runs)), median(run[2] for run in runs)


def _option_ids(context):
    return {
        "airfields": sorted(item.id for item in context["airfields"]),
        "aircrafts": sorted(item.id for item in context["aircrafts"]),
        "persons": sorted(item.id for item in context["persons"]),
    }


def _dimension_variants(ids):
    return (
        (0, []),
        (1, [("airfield_id", str(ids["airfield_id"]))]),
        (2, [
            ("airfield_id", str(ids["airfield_id"])),
            ("person_id", str(ids["person_id"])),
        ]),
        (3, [
            ("airfield_id", str(ids["airfield_id"])),
            ("aircraft_id", str(ids["aircraft_id"])),
            ("person_id", str(ids["person_id"])),
        ]),
    )


def _seed_large_options_data(app):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.billing_config import BillingPricePeriod
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    with app.app_context():
        _seed_statistics_data(db)
        period = BillingPricePeriod.query.first()
        airfields = [Flugplatz.query.first()]
        aircrafts = [Aircraft.query.first()]
        persons = list(Person.query.order_by(Person.id).all())

        for index in range(2):
            airfield = Flugplatz(
                name=f"Large Airfield {index + 2}",
                active=index == 0,
                deleted_at=datetime(2026, 1, 1) if index == 1 else None,
            )
            aircraft = Aircraft(
                type=f"Large Aircraft {index + 2}",
                registration=f"D-L{index + 2}",
                seats=4,
                active=index == 0,
                deleted_at=datetime(2026, 1, 1) if index == 1 else None,
            )
            db.session.add_all([airfield, aircraft])
            airfields.append(airfield)
            aircrafts.append(aircraft)

        for index in range(7):
            person = Person(
                first_name=f"Large{index + 1}",
                last_name="Person",
                phone=str(1000 + index),
                weight_kg=80,
                is_member=index % 2 == 0,
            )
            db.session.add(person)
            persons.append(person)
        db.session.flush()

        for index in range(10):
            load = Load(
                load_number=100 + index,
                height_m=4000,
                status="completed",
                actual_time=datetime(2026, 2, 1 + index, 10),
                airfield_id=airfields[index % len(airfields)].id,
                aircraft_id=aircrafts[index % len(aircrafts)].id,
                pricing_model_id=period.id,
            )
            db.session.add(load)
            db.session.flush()
            for slot in range(2):
                person = persons[(index * 2 + slot) % len(persons)]
                status = ("Verein", "Gast", "TD")[(index + slot) % 3]
                db.session.add(LoadEntry(
                    load_id=load.id,
                    person_id=person.id,
                    height_m=4000,
                    status_code=status,
                    gear_rental=(index + slot) % 3 == 1,
                ))
        db.session.commit()

        return {
            "airfield_id": airfields[0].id,
            "aircraft_id": aircrafts[0].id,
            "person_id": persons[0].id,
            "load_count": Load.query.count(),
            "entry_count": LoadEntry.query.count(),
            "person_count": Person.query.count(),
        }


def _seed_training_option_people(app, fixture):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    with app.app_context():
        people = {}
        for key, first_name, is_member in (
            ("carol", "Carol", True),
            ("dave", "Dave", False),
            ("erin", "Erin", False),
            ("frank", "Frank", False),
            ("gary", "Gary", True),
        ):
            person = Person(
                first_name=first_name,
                last_name="Optionsfall",
                phone=key,
                weight_kg=80,
                is_member=is_member,
            )
            db.session.add(person)
            people[key] = person
        db.session.flush()

        def add_load(number, day, status="completed"):
            load = Load(
                load_number=number,
                height_m=3000,
                status=status,
                actual_time=datetime(2026, 3, day, 10),
                airfield_id=fixture["nord_id"],
                aircraft_id=Aircraft.query.first().id,
                pricing_model_id=fixture["period_id"],
            )
            db.session.add(load)
            db.session.flush()
            return load

        def add_entry(load, person, status, *, repeat=False, single=False):
            entry = LoadEntry(
                load_id=load.id,
                person_id=person.id,
                height_m=3000,
                status_code=status,
                gear_rental=False,
                is_aff_repeat=repeat,
                is_aff_single=single,
            )
            db.session.add(entry)
            return entry

        add_entry(add_load(900, 1), people["carol"], "Verein")
        add_entry(add_load(901, 2), people["dave"], "Schueler-Aff-1", repeat=True)
        add_entry(add_load(902, 3), people["dave"], "Schueler-Aff-2", single=True)
        add_entry(add_load(903, 4), people["erin"], "Schüler")
        add_entry(add_load(904, 5, status="open"), people["frank"], "Schüler Ek 1")

        def add_invoice(person, seq, code, amount, *, membership=False):
            invoice = Invoice(
                person_id=person.id,
                stage="final",
                is_deleted=False,
                service_date=datetime(2026, 3, 6).date(),
                created_at=datetime(2026, 3, 6, 12),
                invoice_year=2026,
                seq_number=seq,
                document_type="membership" if membership else "invoice",
                membership_year=2027 if membership else None,
                manual_title="Optionsfallrechnung",
                total_amount=Decimal(amount),
            )
            db.session.add(invoice)
            db.session.flush()
            db.session.add(InvoiceItem(
                invoice_id=invoice.id,
                load_entry_id=None,
                item_source="manual",
                manual_position_code=code,
                description="Optionsfallposition",
                amount=Decimal(amount),
                net_amount=Decimal(amount),
                vat_amount=Decimal("0.00"),
                vat_rate=Decimal("0.00"),
                quantity=Decimal("1.00"),
                unit_price_gross=Decimal(amount),
            ))

        add_invoice(people["carol"], 900, "membership", "60.00", membership=True)
        add_invoice(people["gary"], 901, "course_aff", "100.00")
        add_invoice(people["gary"], 902, "course_aff", "100.00")
        add_invoice(people["gary"], 903, "course_aff_deposit", "25.00")
        add_invoice(people["gary"], 904, "membership", "60.00", membership=True)
        db.session.commit()
        return {key: person.id for key, person in people.items()}


def test_dependent_small_options_and_sql(multiselect_app, monkeypatch):
    from app.services.billing_service import BillingService

    app, _ids = multiselect_app
    price_counts = {"base": 0, "html": 0}
    current = {"mode": "base"}
    original_calculate_price = BillingService.calculate_price_for_entry

    def _counting_calculate_price(entry):
        price_counts[current["mode"]] += 1
        return original_calculate_price(entry)

    monkeypatch.setattr(
        BillingService, "calculate_price_for_entry",
        staticmethod(_counting_calculate_price),
    )
    variants = (
        (0, [], {
            "airfields": [1, 2, 3], "aircrafts": [1, 2, 3],
            "persons": [900157, 158, 159, 160, 161],
        }),
        (1, [("airfield_id", "1")], {
            "airfields": [1, 2, 3], "aircrafts": [1, 2],
            "persons": [900157, 158, 159, 160],
        }),
        (2, [("airfield_id", "1"), ("person_id", "158")], {
            "airfields": [1, 2], "aircrafts": [1, 2],
            "persons": [900157, 158, 159, 160],
        }),
        (3, [("airfield_id", "1"), ("aircraft_id", "2"), ("person_id", "158")], {
            "airfields": [1, 2], "aircrafts": [1, 2],
            "persons": [900157, 158, 160],
        }),
    )
    for dimension_count, args, expected in variants:
        price_counts = dict.fromkeys(price_counts, 0)
        current["mode"] = "base"
        _baseline, baseline_sql, baseline_seconds = _measure_median(app, args, html=False)
        current["mode"] = "html"
        context, sql_count, seconds = _measure_median(app, args, html=True)
        sql_delta = sql_count - baseline_sql
        time_delta = seconds - baseline_seconds
        print(
            f"GATE_SMALL dimensions={dimension_count} "
            f"sql={baseline_sql}->{sql_count} "
            f"ms={baseline_seconds * 1000:.2f}->{seconds * 1000:.2f}"
        )
        assert _option_ids(context) == expected
        assert 0 <= sql_delta <= 8
        assert time_delta <= max(0.010, baseline_seconds * 0.15)
        assert price_counts["html"] == price_counts["base"]


def test_large_performance_gate(extra_statistics_app):
    app = extra_statistics_app
    ids = _seed_large_options_data(app)
    assert ids["load_count"] == 12
    assert ids["entry_count"] == 23
    assert ids["person_count"] == 10
    result_keys = (
        "total_loads", "total_entries", "invoice_count", "filtered_invoice_ids",
        "gross_sum_jumps", "gross_sum_total", "net_sum_total", "vat_sum_total",
        "status_series", "day_series", "matched_entries", "related_invoice_rows",
        "ambiguous_invoice_rows", "extra_rental_items", "extra_orga_items",
    )

    for with_extra in (False, True):
        for dimension_count, dimension_args in _dimension_variants(ids):
            args = ([("extra_type", "orga")] if with_extra else []) + dimension_args
            baseline, baseline_sql, baseline_seconds = _measure_median(app, args, html=False)
            candidate, candidate_sql, candidate_seconds = _measure_median(app, args, html=True)
            sql_delta = candidate_sql - baseline_sql
            time_delta = candidate_seconds - baseline_seconds
            print(
                f"GATE_LARGE extra={with_extra} dimensions={dimension_count} "
                f"sql={baseline_sql}->{candidate_sql} "
                f"ms={baseline_seconds * 1000:.2f}->{candidate_seconds * 1000:.2f}"
            )
            assert {key: candidate[key] for key in result_keys} == {
                key: baseline[key] for key in result_keys
            }
            if with_extra:
                assert sql_delta == 0
                assert _option_ids(candidate) == _option_ids(baseline)
            else:
                assert 0 <= sql_delta <= 8
            assert time_delta <= max(0.010, baseline_seconds * 0.15)


def test_training_options_require_real_matching_entries(multiselect_app):
    app, _ids = multiselect_app
    context, _sql, _seconds = _measure_median(
        app, [("status_code", "__training_all__")], html=True,
    )
    assert _option_ids(context) == {"airfields": [], "aircrafts": [], "persons": []}
    assert context["total_loads"] == 0
    assert context["total_entries"] == 0
    assert context["invoice_count"] == 0

    selected, _sql, _seconds = _measure_median(app, [
        ("status_code", "__training_all__"), ("person_id", "900157"),
    ], html=True)
    assert _option_ids(selected)["persons"] == [900157]
    assert selected["persons_without_results_ids"] == {900157}
    assert selected["total_entries"] == 0
    assert selected["invoice_count"] == 0

    html = _admin_client(app).get(
        "/loads/statistics?status_code=__training_all__&person_id=900157"
    ).get_data(as_text=True)
    assert "Testperson Mitglied A" in html
    assert "(aktuell ohne Treffer)" in html


def test_invoice_only_person_remains_addable_with_load_filters(multiselect_app):
    app, _ids = multiselect_app
    airfield_only, _sql, _seconds = _measure_median(app, [("airfield_id", "1")], html=True)
    assert airfield_only["manual_item_count"] == 0
    assert {900157, 160}.issubset(set(_option_ids(airfield_only)["persons"]))

    args = [("airfield_id", "1"), ("person_id", "900157")]
    context, _sql, _seconds = _measure_median(app, args, html=True)
    assert context["total_loads"] == 0
    assert context["total_entries"] == 0
    assert context["invoice_count"] == 1
    assert context["gross_sum_total"] == Decimal("60.00")
    assert _option_ids(context)["airfields"] == [1]
    assert context["airfields_without_load_ids"] == {1}
    assert 900157 in _option_ids(context)["persons"]
    assert 900157 not in context["persons_without_results_ids"]

    html = _admin_client(app).get("/loads/statistics?" + urlencode(args)).get_data(as_text=True)
    assert "Dessau" in html
    assert "(aktuell ohne passenden Load)" in html
    assert "Testperson Mitglied A" in html


def test_unknown_positive_ids_are_preserved_without_global_results(multiselect_app):
    app, _ids = multiselect_app
    args = [("airfield_id", "999"), ("aircraft_id", "998"), ("person_id", "997")]
    context, _sql, _seconds = _measure_median(app, args, html=True)
    assert context["total_loads"] == 0
    assert context["total_entries"] == 0
    assert context["invoice_count"] == 0
    assert context["selected_airfield_ids"] == (999,)
    assert context["selected_aircraft_ids"] == (998,)
    assert context["selected_person_ids"] == (997,)
    assert context["airfields_without_load_ids"] == {999}
    assert context["aircrafts_without_load_ids"] == {998}
    assert context["persons_without_results_ids"] == {997}
    assert 999 not in context["airfield_option_ids"]
    assert 998 not in context["aircraft_option_ids"]
    assert 997 not in context["person_option_ids"]

    html = _admin_client(app).get("/loads/statistics?" + urlencode(args)).get_data(as_text=True)
    assert "ID 999 (aktuell ohne passenden Load)" in html
    assert "ID 998 (aktuell ohne passenden Load)" in html
    assert "ID 997 (aktuell ohne Treffer)" in html


def test_extra_type_keeps_broad_options_hint_and_calculation_count(
    extra_statistics_app, monkeypatch,
):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.person import Person
    from app.routes import load as load_routes
    from app.services.billing_service import BillingService

    app = extra_statistics_app
    with app.app_context():
        ids = _seed_statistics_data(db)
        airfield_id = Flugplatz.query.first().id
        aircraft_id = Aircraft.query.first().id
        person_id = Person.query.filter_by(first_name="Anna").one().id

    counts = {"base": 0, "html": 0, "service_base": 0, "service_html": 0}
    current = {"mode": "base"}
    original_compute = load_routes._compute_extras_from_completed_loads
    original_service_compute = BillingService.compute_extras_for_entries

    def _counting_compute(*args, **kwargs):
        counts[current["mode"]] += 1
        return original_compute(*args, **kwargs)

    def _counting_service_compute(*args, **kwargs):
        counts[f"service_{current['mode']}"] += 1
        return original_service_compute(*args, **kwargs)

    monkeypatch.setattr(load_routes, "_compute_extras_from_completed_loads", _counting_compute)
    monkeypatch.setattr(
        BillingService, "compute_extras_for_entries",
        staticmethod(_counting_service_compute),
    )

    variants = (
        [("extra_type", "orga")],
        [("extra_type", "schirmmiete")],
        [("extra_type", "orga"), ("extra_type", "schirmmiete")],
    )
    for extra_args in variants:
        counts = dict.fromkeys(counts, 0)
        args = [
            *extra_args,
            ("airfield_id", str(airfield_id)),
            ("aircraft_id", str(aircraft_id)),
            ("person_id", str(person_id)),
        ]
        current["mode"] = "base"
        baseline, baseline_sql, _seconds = _measure_median(app, args, html=False)
        current["mode"] = "html"
        candidate, candidate_sql, _seconds = _measure_median(app, args, html=True)
        assert candidate_sql == baseline_sql
        assert _option_ids(candidate) == _option_ids(baseline)
        assert _option_ids(candidate) == {
            "airfields": [airfield_id],
            "aircrafts": [aircraft_id],
            "persons": sorted([ids["anna_id"], ids["bernd_id"], ids["carl_id"]]),
        }
        assert candidate["airfields_without_load_ids"] == set()
        assert candidate["aircrafts_without_load_ids"] == set()
        assert candidate["persons_without_results_ids"] == set()
        for key in (
            "total_loads", "total_entries", "invoice_count", "filtered_invoice_ids",
            "gross_sum_total", "status_series", "matched_entries",
            "related_invoice_rows", "ambiguous_invoice_rows",
            "extra_rental_items", "extra_orga_items",
        ):
            assert candidate[key] == baseline[key]
        assert counts["html"] == counts["base"]
        assert counts["service_html"] == counts["service_base"]

        html = _admin_client(app).get("/loads/statistics?" + urlencode(args)).get_data(as_text=True)
        assert "Bei Zusatzpositionsfiltern werden die Auswahlmöglichkeiten nicht zusätzlich eingeschränkt." in html
        for name in ("airfield_id", "aircraft_id", "person_id"):
            values = [option.get("value") for option in _selects(html)[name]["options"]]
            assert len(values) == len(set(values)), (name, values)

    no_extra_html = _admin_client(app).get("/loads/statistics").get_data(as_text=True)
    assert "Bei Zusatzpositionsfiltern werden die Auswahlmöglichkeiten nicht zusätzlich eingeschränkt." not in no_extra_html


def test_training_groups_aliases_and_invoice_exclusion(training_app):
    app, fixture = training_app
    added = _seed_training_option_people(app, fixture)
    alice = fixture["alice_id"]
    bob = fixture["bob_id"]
    cases = (
        (("__training_all__",), {alice, bob, added["dave"], added["erin"]}),
        (("__training_classic__",), {alice, bob}),
        (("__training_aff__",), {alice, bob, added["dave"]}),
        (("__training_student_plain__",), {alice, bob, added["erin"]}),
        (("__training_classic__", "__training_aff__"), {alice, bob, added["dave"]}),
        (("__training_aff_repeat__",), {alice, bob, added["dave"]}),
        (("__training_aff_single__",), {alice, bob, added["dave"]}),
        (("SCHUELER_AFF_1",), {alice, added["dave"]}),
    )
    result_keys = (
        "total_loads", "total_entries", "invoice_count", "filtered_invoice_ids",
        "gross_sum_total", "status_series", "matched_entries",
        "related_invoice_rows", "ambiguous_invoice_rows",
    )

    for tokens, expected_persons in cases:
        args = [("status_code", token) for token in tokens]
        candidate, _sql, _seconds = _run_context(app, args, html=True)
        baseline, _sql, _seconds = _run_context(app, args, html=False)
        assert set(_option_ids(candidate)["persons"]) == expected_persons, tokens
        assert added["carol"] not in _option_ids(candidate)["persons"]
        assert added["frank"] not in _option_ids(candidate)["persons"]
        assert added["gary"] not in _option_ids(candidate)["persons"]
        assert {key: candidate[key] for key in result_keys} == {
            key: baseline[key] for key in result_keys
        }, tokens


def test_general_filters_history_and_empty_options(multiselect_app):
    app, _ids = multiselect_app
    context, _sql, _seconds = _run_context(
        app, [("status_code", "Gast")], html=True,
    )
    assert _option_ids(context) == {
        "airfields": [1, 3],
        "aircrafts": [1, 3],
        "persons": [159],
    }

    args = [("status_code", "Gast"), ("airfield_id", "2"), ("person_id", "161")]
    selected, _sql, _seconds = _run_context(app, args, html=True)
    assert selected["total_loads"] == 0
    assert selected["total_entries"] == 0
    assert selected["airfields_without_load_ids"] == {2}
    assert selected["persons_without_results_ids"] == {161}

    html = _admin_client(app).get("/loads/statistics?" + urlencode(args)).get_data(as_text=True)
    assert "Historic" in html and "(inaktiv)" in html
    assert "Archiv Person" in html and "(archiviert)" in html
    assert "(aktuell ohne passenden Load)" in html
    assert "(aktuell ohne Treffer)" in html

    base_html = _admin_client(app).get("/loads/statistics").get_data(as_text=True)
    assert _option_ids(_run_context(app, [], html=True)[0]) == {
        "airfields": [1, 2, 3],
        "aircrafts": [1, 2, 3],
        "persons": [900157, 158, 159, 160, 161],
    }
    assert "(inaktiv)" in base_html and "(archiviert)" in base_html

    empty_html = _admin_client(app).get(
        "/loads/statistics?status_code=__training_all__"
    ).get_data(as_text=True)
    for name in ("airfield_id", "aircraft_id", "person_id"):
        assert [option.get("value") for option in _selects(empty_html)[name]["options"]] == [""]


def test_date_tanken_and_gear_rental_options(multiselect_app):
    app, _ids = multiselect_app
    all_options = {
        "airfields": [1, 2, 3],
        "aircrafts": [1, 2, 3],
        "persons": [900157, 158, 159, 160, 161],
    }
    invoice_persons_only = {
        "airfields": [],
        "aircrafts": [],
        "persons": [900157, 158, 160],
    }
    cases = (
        ([("from", "2026-01-02"), ("to", "2026-01-03")], {
            "airfields": [2, 3], "aircrafts": [2, 3],
            "persons": [158, 159, 161],
        }),
        ([("tanken", "1")], invoice_persons_only),
        ([("tanken", "0")], all_options),
        ([("gear_rental", "1")], invoice_persons_only),
        ([("gear_rental", "0")], all_options),
    )
    for args, expected in cases:
        context, _sql, _seconds = _run_context(app, args, html=True)
        assert _option_ids(context) == expected, args


def test_positive_gear_rental_options(extra_statistics_app):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz

    app = extra_statistics_app
    with app.app_context():
        ids = _seed_statistics_data(db)
        airfield_id = Flugplatz.query.first().id
        aircraft_id = Aircraft.query.first().id

    for value, expected_persons in (
        ("1", {ids["bernd_id"], ids["carl_id"]}),
        ("0", {ids["anna_id"]}),
    ):
        context, _sql, _seconds = _run_context(
            app, [("gear_rental", value)], html=True,
        )
        assert set(_option_ids(context)["persons"]) == expected_persons
        assert _option_ids(context)["airfields"] == [airfield_id]
        assert _option_ids(context)["aircrafts"] == [aircraft_id]


def test_selection_ui_reload_quick_reset_and_collapsed_links(multiselect_app):
    app, _ids = multiselect_app
    args = [
        ("status_code", "Gast"),
        ("airfield_id", "2"),
        ("airfield_id", "2"),
        ("person_id", "161"),
        ("collapsed", "ranking"),
        ("collapsed", "invoices"),
    ]
    url = "/loads/statistics?" + urlencode(args)
    first_html = _admin_client(app).get(url).get_data(as_text=True)
    reload_html = _admin_client(app).get(url).get_data(as_text=True)

    for html in (first_html, reload_html):
        assert re.findall(r'name="collapsed" value="([^"]+)"', html) == [
            "ranking", "invoices",
        ]
        assert 'id="personAutocomplete"' in html
        assert "option.style.display" in html
        assert "select.selectedOptions" in html
        assert "allOption.addEventListener" in html
        assert "fromInput.closest('form').submit();" in html
        assert 'class="btn btn-outline-secondary w-100" href="/loads/statistics"' in html
        form = html.split('id="statisticsFilterForm"', 1)[1].split("</form>", 1)[0]
        for name in ("tanken", "gear_rental"):
            assert f'name="{name}"' not in form
            assert name not in _selects(html)
        assert ">Tanken</label>" not in form
        assert ">Schirmmiete</label>" not in form
        assert "col-xl-12 d-flex gap-2 align-self-end" in html
        assert "Schnellfilter:" in html
        assert "CSV Export" in html and "Excel Export (Pivot)" in html
        for name, expected_size in (("airfield_id", "6"), ("aircraft_id", "6"), ("person_id", "9")):
            assert _selects(html)[name]["attrs"]["multiple"] is None
            assert _selects(html)[name]["attrs"]["size"] == expected_size

    for endpoint in ("export.csv", "export.xlsx", "report.pdf"):
        match = re.search(rf'href="([^"]*{re.escape(endpoint)}[^"]*)"', first_html)
        assert match, endpoint
        params = parse_qs(urlsplit(unescape(match.group(1))).query)
        assert params["collapsed"] == ["ranking", "invoices"]
        assert params["airfield_id"] == ["2", "2"]
        assert params["person_id"] == ["161"]
        assert params["status_code"] == ["Gast"]

    quick_args = args + [("from", "2026-01-01"), ("to", "2026-01-31")]
    quick_html = _admin_client(app).get(
        "/loads/statistics?" + urlencode(quick_args)
    ).get_data(as_text=True)
    assert re.findall(r'name="collapsed" value="([^"]+)"', quick_html) == [
        "ranking", "invoices",
    ]
    selected_person_options = [
        option for option in _selects(quick_html)["person_id"]["options"]
        if option.get("value") == "161"
    ]
    assert len(selected_person_options) == 1
    assert "selected" in selected_person_options[0]

    reset_html = _admin_client(app).get("/loads/statistics").get_data(as_text=True)
    assert re.findall(r'name="collapsed" value="([^"]+)"', reset_html) == []
