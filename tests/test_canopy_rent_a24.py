from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.services.billing_service import BillingService
from app.services.pricing_service import PricingConfigurationError


MEMBERSHIP_CASES = (
    ({"is_member": True}, "member"),
    ({"is_partner_verein": True}, "partner_member"),
    ({}, "guest"),
    ({"is_tandem_guest": True, "is_member": True}, "guest"),
)


def make_entry(status_code, *, gear_rental=True, person=True, **flags):
    if person is not True and person is not False and person is not None:
        person_obj = person
    elif person:
        person_obj = SimpleNamespace(
            is_tandem_guest=flags.get("is_tandem_guest", False),
            is_partner_verein=flags.get("is_partner_verein", False),
            is_member=flags.get("is_member", False),
            is_video=flags.get("is_video", False),
            membership_type=flags.get("membership_type", "reduced"),
        )
    else:
        person_obj = None
    return SimpleNamespace(
        status_code=status_code,
        gear_rental=gear_rental,
        person=person_obj,
    )


@pytest.mark.parametrize("status_code", ["Video", "Lehrer", "Aff-Lehrer"])
@pytest.mark.parametrize(("flags", "expected"), MEMBERSHIP_CASES)
def test_normal_status_uses_membership_not_status(status_code, flags, expected):
    entry = make_entry(status_code, **flags)

    assert BillingService._rent_category_for_entry(entry) == expected
    assert BillingService._is_rent_eligible(entry) is True

    entry.gear_rental = False
    assert BillingService._rent_category_for_entry(entry) == expected
    assert BillingService._is_rent_eligible(entry) is False


def test_video_does_not_require_person_role_flag():
    entry = make_entry("Video", is_member=True, is_video=False)

    assert BillingService._rent_category_for_entry(entry) == "member"
    assert BillingService._is_rent_eligible(entry) is True


@pytest.mark.parametrize(
    "flags",
    [
        {"is_member": True},
        {"is_partner_verein": True},
        {},
        {"is_tandem_guest": True},
    ],
)
def test_td_is_always_tm_and_requires_gear_rental(flags):
    entry = make_entry("TD", **flags)

    assert BillingService._rent_category_for_entry(entry) == "tm"
    assert BillingService._is_rent_eligible(entry) is True

    entry.gear_rental = False
    assert BillingService._rent_category_for_entry(entry) == "tm"
    assert BillingService._is_rent_eligible(entry) is False


@pytest.mark.parametrize("status_code", ["Verein", "Partner-Verein", "Gast", "Lehrer", "Aff-Lehrer", "Video"])
def test_other_statuses_never_trigger_tm(status_code):
    assert BillingService._rent_category_for_entry(make_entry(status_code, is_member=True)) != "tm"


@pytest.mark.parametrize(
    "status_code",
    [
        "Schüler",
        "Schüler Ek 1",
        "Schüler Ek 2",
        "Schüler Ergänz 4",
        "Schüler GK 6",
        "Schueler-Aff-1",
        "Schueler-Aff-2",
    ],
)
def test_all_student_statuses_remain_excluded_even_with_forced_gear_rental(status_code):
    entry = make_entry(status_code, is_member=True, gear_rental=True)

    assert BillingService._rent_category_for_entry(entry) is None
    assert BillingService._is_rent_eligible(entry) is False


@pytest.mark.parametrize("status_code", ["G-TD", "G-TD-Video", "Mitflieger"])
def test_tandem_guest_exclusions_are_unchanged(status_code):
    entry = make_entry(status_code, gear_rental=True)

    assert BillingService._rent_category_for_entry(entry) is None
    assert BillingService._is_rent_eligible(entry) is False


@pytest.mark.parametrize(
    "status_code",
    ["Orga", "Miete Verein", "course_aff", "__pricing_special_status__:1", "Alter-Status"],
)
def test_technical_special_and_unknown_statuses_do_not_become_rent_eligible(status_code):
    entry = make_entry(status_code, is_member=True, gear_rental=True)

    assert BillingService._rent_category_for_entry(entry) is None
    assert BillingService._is_rent_eligible(entry) is False


def test_missing_entry_or_person_context_is_not_guessed():
    assert BillingService._rent_category_for_entry(None) is None

    entry = make_entry("Video", is_member=True, person=False)
    assert BillingService._rent_category_for_entry(entry) is None
    assert BillingService._is_rent_eligible(entry) is False


def test_status_changes_share_the_same_normal_category():
    entries = [
        make_entry(status, is_member=True)
        for status in ("Video", "Verein", "Lehrer", "Aff-Lehrer")
    ]

    assert [BillingService._rent_category_for_entry(entry) for entry in entries] == [
        "member",
        "member",
        "member",
        "member",
    ]


def test_td_and_normal_categories_remain_separate():
    entries = [
        make_entry("TD", is_member=True),
        make_entry("Gast"),
        make_entry("TD", is_member=True),
    ]

    assert [BillingService._rent_category_for_entry(entry) for entry in entries] == [
        "tm",
        "guest",
        "tm",
    ]


def test_person_main_status_priority_is_shared_with_billing_route():
    from app.routes.billing import _billing_person_main_status

    person = make_entry("Verein", is_tandem_guest=True, is_partner_verein=True, is_member=True).person

    assert BillingService._person_main_status(person) == "Tandemgast"
    assert _billing_person_main_status(person) == "Tandemgast"
    assert BillingService._rent_category_for_entry(make_entry("Verein", person=person)) == "guest"


def test_exact_four_category_labels():
    assert {
        category: BillingService._rent_category_label(category)
        for category in ("member", "partner_member", "guest", "tm")
    } == {
        "member": "Fallschirmmiete Verein",
        "partner_member": "Fallschirmmiete Partnerverein",
        "guest": "Fallschirmmiete Gast",
        "tm": "Fallschirmmiete Tandemmaster",
    }


@pytest.fixture()
def app(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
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
    from app.models.status_definition import StatusDefinition

    app = create_app()
    app.config.update(TESTING=True)
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)
        db.drop_all()
        db.create_all()

        config = BillingConfig(
            company_name="A24 Miettest",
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
        period = BillingPricePeriod(
            name="A24 Miettest",
            valid_from=date(2026, 1, 1),
            valid_to=None,
            orga_fee_eur=Decimal("0.00"),
            orga_fee_mode="period",
            orga_fee_vat_strategy="max_status",
        )
        field = Flugplatz(name="A24 Platz", color="#123456", active=True)
        aircraft = Aircraft(
            type="A24 Flugzeug",
            registration="D-A24",
            seats=4,
            default_height=3000,
            active=True,
        )
        status_specs = (
            ("Verein", 10, Decimal("7.00"), Decimal("100.00")),
            ("Gast", 20, Decimal("7.00"), Decimal("80.00")),
            ("TD", 30, Decimal("19.00"), Decimal("50.00")),
            ("Aff-Lehrer", 40, Decimal("19.00"), Decimal("70.00")),
            ("Lehrer", 50, Decimal("7.00"), Decimal("60.00")),
            ("Video", 70, Decimal("19.00"), Decimal("0.00")),
        )
        statuses = [
            StatusDefinition(
                code=code,
                label=code,
                sort_order=sort_order,
                vat_rate=vat_rate,
                is_active=True,
                valid_from=datetime(2020, 1, 1),
            )
            for code, sort_order, vat_rate, _price in status_specs
        ]
        db.session.add_all([config, period, field, aircraft, *statuses])
        db.session.flush()
        for code, _sort_order, _vat_rate, price in status_specs:
            db.session.add(BillingPrice(
                period_id=period.id,
                status_code=code,
                height_m=3000,
                price_eur=price,
                ku_credit_payout_basis="gross",
            ))
        db.session.commit()
        app.config["A24_TEST"] = {
            "period_id": period.id,
            "field_id": field.id,
            "aircraft_id": aircraft.id,
        }

    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


def _add_video_entry(app, *, gear_rental, **flags):
    from app import db
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    ids = app.config["A24_TEST"]
    with app.app_context():
        person = Person(
            first_name="Video",
            last_name="Miettest",
            phone="123",
            weight_kg=80,
            is_video=False,
            **flags,
        )
        load = Load(
            load_number=1,
            status="completed",
            height_m=3000,
            actual_time=datetime(2026, 6, 1, 9, 0),
            created_at=datetime(2026, 6, 2, 12, 0),
            airfield_id=ids["field_id"],
            aircraft_id=ids["aircraft_id"],
            pricing_model_id=ids["period_id"],
        )
        entry = LoadEntry(
            load=load,
            person=person,
            seat=1,
            status_code="Video",
            status_definition_id=None,
            height_m=3000,
            gear_rental=gear_rental,
            billed=False,
        )
        db.session.add_all([person, load, entry])
        db.session.commit()
        return person.id, entry.id


def _add_person(app, *, first_name="Test", last_name="Person", **flags):
    from app import db
    from app.models.person import Person

    with app.app_context():
        person = Person(
            first_name=first_name,
            last_name=last_name,
            phone="123",
            weight_kg=80,
            **flags,
        )
        db.session.add(person)
        db.session.commit()
        return person.id


def _add_entry(
    app,
    person_id,
    status_code,
    actual_time,
    *,
    load_number,
    gear_rental=True,
    billed=False,
    created_at=None,
):
    from app import db
    from app.models.load import Load
    from app.models.load_entry import LoadEntry

    ids = app.config["A24_TEST"]
    with app.app_context():
        load = Load(
            load_number=load_number,
            status="completed",
            height_m=3000,
            actual_time=actual_time,
            created_at=created_at or datetime(2026, 6, 2, 12, 0),
            airfield_id=ids["field_id"],
            aircraft_id=ids["aircraft_id"],
            pricing_model_id=ids["period_id"],
        )
        entry = LoadEntry(
            load=load,
            person_id=person_id,
            seat=1,
            status_code=status_code,
            status_definition_id=None,
            height_m=3000,
            gear_rental=gear_rental,
            billed=billed,
        )
        db.session.add_all([load, entry])
        db.session.commit()
        return entry.id


def _preview_context(app, monkeypatch, person_id, query=""):
    from app.routes import billing as billing_routes

    monkeypatch.setattr(
        billing_routes,
        "render_template",
        lambda _template, **context: context,
    )
    with app.test_request_context(f"/billing/person/{person_id}{query}"):
        return billing_routes.person_billing(person_id)


def _finalize_invoice(app, invoice_id):
    from app import db
    from app.models.invoice import Invoice
    from app.routes.billing import _finalize_invoice_for_billing

    with app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        _finalize_invoice_for_billing(invoice)
        db.session.commit()


def _statistics_context(app, args=None):
    from werkzeug.datastructures import MultiDict
    from app.routes.load import _build_statistics_context

    with app.test_request_context("/loads/statistics"):
        return _build_statistics_context(MultiDict(args or []))


def _rent_invoice_items(invoice_id):
    from app.models.invoice_item import InvoiceItem

    return [
        item for item in InvoiceItem.query.filter_by(invoice_id=invoice_id).all()
        if (item.description or "").startswith(("Schirmmiete", "Fallschirmmiete"))
    ]


@pytest.mark.parametrize(
    ("flags", "category", "label", "expected_price"),
    [
        ({"is_member": True}, "member", "Fallschirmmiete Verein", Decimal("15.00")),
        ({"is_partner_verein": True}, "partner_member", "Fallschirmmiete Partnerverein", Decimal("15.00")),
        ({}, "guest", "Fallschirmmiete Gast", Decimal("20.00")),
    ],
)
def test_video_category_reaches_compute_preview_and_invoice(
    app, flags, category, label, expected_price
):
    from app import db
    from app.models.invoice import Invoice
    from app.models.load_entry import LoadEntry

    person_id, entry_id = _add_video_entry(app, gear_rental=True, **flags)

    with app.app_context():
        entry = db.session.get(LoadEntry, entry_id)
        extras = BillingService.compute_extras_for_entries(
            [entry], include_rental_items=True
        )
        assert len(extras["rental_items"]) == 1
        assert extras["rental_items"][0]["desc"].startswith(f"{label} am ")
        assert "Schirmmiete Fallschirmmiete" not in extras["rental_items"][0]["desc"]
        assert Decimal(str(extras["rental_sum_gross"])) == expected_price

    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    response = client.get(f"/billing/person/{person_id}")
    assert response.status_code == 200

    with app.app_context():
        invoice = BillingService.create_invoice_for_person(person_id)
        assert invoice is not None
        db.session.commit()
        invoice = db.session.get(Invoice, invoice.id)
        rent_items = [
            item for item in invoice.items
            if "Fallschirmmiete" in (item.description or "")
        ]
        assert len(rent_items) == 1
        assert label in rent_items[0].description
        assert Decimal(str(rent_items[0].amount)) == expected_price

        entry = db.session.get(LoadEntry, entry_id)
        assert entry.status_code == "Video"
        assert entry.person.is_video is False


def test_video_without_gear_rental_has_no_rent_in_compute_or_invoice(app):
    from app import db
    from app.models.load_entry import LoadEntry

    person_id, entry_id = _add_video_entry(app, gear_rental=False, is_member=True)

    with app.app_context():
        entry = db.session.get(LoadEntry, entry_id)
        extras = BillingService.compute_extras_for_entries(
            [entry], include_rental_items=True
        )
        assert extras["rental_items"] == []
        assert Decimal(str(extras["rental_sum_gross"])) == Decimal("0.00")

        invoice = BillingService.create_invoice_for_person(person_id)
        assert invoice is not None
        assert not any(
            "Fallschirmmiete" in (item.description or "")
            or (item.description or "").startswith("Schirmmiete")
            for item in invoice.items
        )


# ---------------------------------------------------------------------------
# A2.4.2: gemeinsame chronologische Berechnung und effektive MwSt
# ---------------------------------------------------------------------------

def _rent_config(**overrides):
    values = {
        "canopy_rent_member_eur": Decimal("15.00"),
        "canopy_rent_member_max_count": 3,
        "canopy_rent_member_vat_rate": Decimal("7.00"),
        "canopy_rent_partner_member_eur": Decimal("15.00"),
        "canopy_rent_partner_member_max_count": 3,
        "canopy_rent_partner_member_vat_rate": Decimal("7.00"),
        "canopy_rent_guest_eur": Decimal("20.00"),
        "canopy_rent_guest_max_count": 3,
        "canopy_rent_guest_vat_rate": Decimal("7.00"),
        "canopy_rent_tm_eur": Decimal("25.00"),
        "canopy_rent_tm_max_count": 50,
        "canopy_rent_tm_vat_rate": Decimal("19.00"),
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def _calc_entry(
    entry_id,
    status_code,
    actual_time,
    *,
    load_id=None,
    person_id=1,
    billed=False,
    gear_rental=True,
    created_at=None,
    scheduled_time=None,
    **person_flags,
):
    flags = {
        "id": person_id,
        "is_member": True,
        "is_partner_verein": False,
        "is_tandem_guest": False,
        "membership_type": "reduced",
        "is_video": False,
        "is_aff_teacher": False,
        "is_tandemmaster": False,
        "is_video_kleinunternehmer": False,
        "is_aff_teacher_kleinunternehmer": False,
        "is_tandem_kleinunternehmer": False,
    }
    flags.update(person_flags)
    person = SimpleNamespace(**flags)
    return SimpleNamespace(
        id=entry_id,
        person_id=person_id,
        person=person,
        status_code=status_code,
        gear_rental=gear_rental,
        billed=billed,
        created_at=created_at or datetime(2026, 6, 2, 12, 0),
        load=SimpleNamespace(
            id=load_id if load_id is not None else entry_id,
            actual_time=actual_time,
            created_at=created_at or datetime(2026, 6, 2, 12, 0),
            scheduled_time=scheduled_time,
            airfield=SimpleNamespace(name="A24 Platz"),
        ),
    )


def _invoice_flags(**overrides):
    values = {
        "is_video_kleinunternehmer": False,
        "is_aff_teacher_kleinunternehmer": False,
        "is_tandem_kleinunternehmer": False,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.fixture()
def rent_vat_rates(monkeypatch):
    rates = {
        "Video": Decimal("19.00"),
        "Verein": Decimal("7.00"),
        "Partner-Verein": Decimal("7.00"),
        "Gast": Decimal("7.00"),
        "Lehrer": Decimal("7.00"),
        "Aff-Lehrer": Decimal("19.00"),
        "TD": Decimal("19.00"),
    }

    def fake_vat(entry, *, ku_active_for_entry=False):
        if ku_active_for_entry:
            return Decimal("0.00")
        return rates[entry.status_code]

    monkeypatch.setattr(BillingService, "get_entry_vat_rate", staticmethod(fake_vat))
    return rates


@pytest.mark.parametrize("raw", [0, "0", -1, "-1", None, "", "abc"])
def test_rent_price_rejects_zero_negative_and_invalid_values(raw):
    with pytest.raises(PricingConfigurationError, match="Bruttobetrag"):
        BillingService._validated_rent_price(raw, "member")


@pytest.mark.parametrize("raw", ["15,00", "15.00", 15, Decimal("20.00")])
def test_rent_price_accepts_positive_gross_values(raw):
    assert BillingService._validated_rent_price(raw, "member") > 0


@pytest.mark.parametrize("raw", [1, 3, 50, 999, "1", "3", "50", "999"])
def test_rent_cap_accepts_positive_integers(raw):
    assert BillingService._validated_rent_cap(raw, "member") == int(raw)


@pytest.mark.parametrize(
    "raw",
    [0, "0", -1, "-1", 1.5, "1.5", Decimal("3.0"), "abc", "", None, True],
)
def test_rent_cap_rejects_zero_negative_decimal_and_invalid_values(raw):
    with pytest.raises(PricingConfigurationError, match="positive ganze Zahl"):
        BillingService._validated_rent_cap(raw, "member")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("canopy_rent_member_eur", Decimal("0.00")),
        ("canopy_rent_member_max_count", 0),
        ("canopy_rent_member_max_count", 2.5),
    ],
)
def test_shared_rent_calculation_defensively_rejects_invalid_config(field, value, rent_vat_rates):
    entry = _calc_entry(1, "Verein", datetime(2026, 6, 1, 9, 0))
    with pytest.raises(PricingConfigurationError):
        BillingService._calculate_rent_lines(
            [entry],
            _rent_config(**{field: value}),
        )


@pytest.mark.parametrize(
    ("cap", "entry_count", "expected"),
    [(1, 3, 1), (3, 4, 3), (50, 51, 50), (999, 4, 4)],
)
def test_daily_caps_are_applied_once(cap, entry_count, expected, rent_vat_rates):
    start = datetime(2026, 6, 1, 8, 0)
    entries = [
        _calc_entry(index + 1, "Verein", start + timedelta(minutes=index))
        for index in range(entry_count)
    ]
    result = BillingService._calculate_rent_lines(
        list(reversed(entries)),
        _rent_config(canopy_rent_member_max_count=cap),
    )

    assert sum(line["count"] for line in result["lines"]) == expected
    assert sum((line["gross"] for line in result["lines"]), Decimal("0.00")) == Decimal(expected * 15)
    selected_ids = [entry.id for line in result["lines"] for entry in line["entries"]]
    assert selected_ids == list(range(1, expected + 1))


def test_cap_key_contains_person_id_as_well_as_day_and_category(rent_vat_rates):
    start = datetime(2026, 6, 1, 9, 0)
    entries = [
        _calc_entry(2, "Verein", start + timedelta(hours=1), person_id=1),
        _calc_entry(4, "Verein", start + timedelta(hours=1), person_id=2),
        _calc_entry(1, "Verein", start, person_id=1),
        _calc_entry(3, "Verein", start, person_id=2),
    ]
    result = BillingService._calculate_rent_lines(
        entries,
        _rent_config(canopy_rent_member_max_count=1),
    )

    assert len(result["lines"]) == 2
    assert {line["person_id"] for line in result["lines"]} == {1, 2}
    assert all(line["count"] == 1 for line in result["lines"])
    assert {entry.id for line in result["lines"] for entry in line["entries"]} == {1, 3}
    assert sum((line["gross"] for line in result["lines"]), Decimal("0.00")) == Decimal("30.00")


def test_actual_time_not_created_or_scheduled_time_controls_order(rent_vat_rates):
    later = _calc_entry(
        1,
        "Verein",
        datetime(2026, 6, 1, 12, 0),
        created_at=datetime(2020, 1, 1, 8, 0),
        scheduled_time=datetime(2020, 1, 1, 9, 0),
    )
    earlier = _calc_entry(
        2,
        "Verein",
        datetime(2026, 6, 1, 9, 0),
        created_at=datetime(2030, 1, 1, 8, 0),
        scheduled_time=datetime(2030, 1, 1, 9, 0),
    )
    result = BillingService._calculate_rent_lines(
        [later, earlier],
        _rent_config(canopy_rent_member_max_count=1),
    )

    assert [entry.id for entry in result["lines"][0]["entries"]] == [2]


def test_retroactive_and_future_days_are_independent_of_storage_time(rent_vat_rates):
    entries = [
        _calc_entry(1, "Verein", datetime(2026, 6, 3, 9, 0), created_at=datetime(2026, 6, 1, 8, 0)),
        _calc_entry(2, "Verein", datetime(2026, 6, 1, 9, 0), created_at=datetime(2026, 6, 4, 8, 0)),
    ]
    result = BillingService._calculate_rent_lines(
        entries,
        _rent_config(canopy_rent_member_max_count=1),
    )

    assert {(line["day"], line["count"]) for line in result["lines"]} == {
        (date(2026, 6, 1), 1),
        (date(2026, 6, 3), 1),
    }


def test_identical_start_times_use_load_id_then_entry_id(rent_vat_rates):
    start = datetime(2026, 6, 1, 9, 0)
    entries = [
        _calc_entry(40, "Verein", start, load_id=2),
        _calc_entry(30, "Verein", start, load_id=3),
        _calc_entry(20, "Verein", start, load_id=1),
        _calc_entry(10, "Verein", start, load_id=1),
    ]
    result = BillingService._calculate_rent_lines(entries, _rent_config())

    assert [entry.id for entry in result["lines"][0]["entries"]] == [10, 20, 40]


def test_missing_actual_time_is_controlled_only_for_rent_eligible_entries(rent_vat_rates):
    eligible = _calc_entry(1, "Verein", None)
    with pytest.raises(PricingConfigurationError, match="actual_time"):
        BillingService._calculate_rent_lines([eligible], _rent_config())

    student = _calc_entry(2, "Schüler", None)
    without_gear = _calc_entry(3, "Verein", None, gear_rental=False)
    result = BillingService._calculate_rent_lines([student, without_gear], _rent_config())
    assert result == {"lines": [], "conflicts": []}


def test_all_student_statuses_stay_excluded_in_shared_calculation(rent_vat_rates):
    statuses = [
        "Schüler",
        "Schüler Ek 1",
        "Schüler Ek 2",
        "Schüler Ergänz 4",
        "Schüler GK 6",
        "Schueler-Aff-1",
        "Schueler-Aff-2",
    ]
    entries = [
        _calc_entry(index + 1, status, datetime(2026, 6, 1, 9, 0))
        for index, status in enumerate(statuses)
    ]
    assert BillingService._calculate_rent_lines(entries, _rent_config())["lines"] == []


def test_person_a_shared_member_cap_then_mixed_vat(rent_vat_rates):
    start = datetime(2026, 6, 1, 9, 0)
    entries = [
        _calc_entry(1, "Video", start, is_video_kleinunternehmer=True),
        _calc_entry(2, "Verein", start + timedelta(hours=1), is_video_kleinunternehmer=True),
        _calc_entry(3, "Verein", start + timedelta(hours=2), is_video_kleinunternehmer=True),
        _calc_entry(4, "Video", start + timedelta(hours=3), is_video_kleinunternehmer=True),
    ]
    result = BillingService._calculate_rent_lines(
        entries,
        _rent_config(),
        invoice=_invoice_flags(),
    )
    by_rate = {line["vat_rate"]: line for line in result["lines"]}

    assert set(by_rate) == {Decimal("7.00"), Decimal("19.00")}
    assert by_rate[Decimal("19.00")]["count"] == 1
    assert by_rate[Decimal("19.00")]["gross"] == Decimal("15.00")
    assert by_rate[Decimal("19.00")]["net"] == Decimal("12.61")
    assert by_rate[Decimal("19.00")]["vat"] == Decimal("2.39")
    assert by_rate[Decimal("7.00")]["count"] == 2
    assert by_rate[Decimal("7.00")]["gross"] == Decimal("30.00")
    assert by_rate[Decimal("7.00")]["net"] == Decimal("28.04")
    assert by_rate[Decimal("7.00")]["vat"] == Decimal("1.96")
    assert sum((line["gross"] for line in result["lines"]), Decimal("0.00")) == Decimal("45.00")
    assert sum((line["net"] for line in result["lines"]), Decimal("0.00")) == Decimal("40.65")
    assert sum((line["vat"] for line in result["lines"]), Decimal("0.00")) == Decimal("4.35")
    assert {
        entry.id for line in result["lines"] for entry in line["entries"]
    } == {1, 2, 3}


def test_teacher_aff_and_video_share_the_normal_member_cap(rent_vat_rates):
    start = datetime(2026, 6, 1, 9, 0)
    entries = [
        _calc_entry(index + 1, status, start + timedelta(hours=index))
        for index, status in enumerate(("Lehrer", "Aff-Lehrer", "Video", "Verein"))
    ]
    result = BillingService._calculate_rent_lines(entries, _rent_config())

    assert sum(line["count"] for line in result["lines"]) == 3
    assert sum((line["gross"] for line in result["lines"]), Decimal("0.00")) == Decimal("45.00")
    assert {line["category"] for line in result["lines"]} == {"member"}


def test_person_b_tandem_and_guest_caps_are_fully_independent(rent_vat_rates):
    start = datetime(2026, 6, 1, 8, 0)
    statuses = ("TD", "Gast", "TD", "TD", "Gast", "TD", "TD")
    entries = [
        _calc_entry(
            index + 1,
            status,
            start + timedelta(hours=index),
            is_member=False,
        )
        for index, status in enumerate(statuses)
    ]
    result = BillingService._calculate_rent_lines(entries, _rent_config())
    by_category = {line["category"]: line for line in result["lines"]}

    assert by_category["tm"]["count"] == 5
    assert by_category["tm"]["gross"] == Decimal("125.00")
    assert by_category["guest"]["count"] == 2
    assert by_category["guest"]["gross"] == Decimal("40.00")
    assert sum((line["gross"] for line in result["lines"]), Decimal("0.00")) == Decimal("165.00")


@pytest.mark.parametrize(
    ("status", "flag", "regular_rate", "price", "category"),
    [
        ("Video", "is_video_kleinunternehmer", Decimal("19.00"), Decimal("15.00"), "member"),
        ("Aff-Lehrer", "is_aff_teacher_kleinunternehmer", Decimal("19.00"), Decimal("15.00"), "member"),
        ("TD", "is_tandem_kleinunternehmer", Decimal("19.00"), Decimal("25.00"), "tm"),
    ],
)
@pytest.mark.parametrize(("invoice_ku", "person_ku"), [(False, True), (True, False)])
def test_effective_rent_vat_uses_invoice_ku_override_before_person_default(
    status, flag, regular_rate, price, category, invoice_ku, person_ku, rent_vat_rates
):
    entry = _calc_entry(
        1,
        status,
        datetime(2026, 6, 1, 9, 0),
        **{flag: person_ku},
    )
    result = BillingService._calculate_rent_lines(
        [entry],
        _rent_config(),
        invoice=_invoice_flags(**{flag: invoice_ku}),
    )
    line = result["lines"][0]
    expected_rate = Decimal("0.00") if invoice_ku else regular_rate

    assert line["category"] == category
    assert line["count"] == 1
    assert line["gross"] == price
    assert line["vat_rate"] == expected_rate
    if invoice_ku:
        assert line["net"] == price
        assert line["vat"] == Decimal("0.00")
    else:
        assert line["net"] + line["vat"] == price


@pytest.mark.parametrize(
    ("description", "expected_day", "expected_category", "expected_count"),
    [
        ("Schirmmiete Verein am 01.06.2026 (2 × 15,00)", date(2026, 6, 1), "member", 2),
        ("Fallschirmmiete Verein am 01.06.2026 (2 × 15,00)", date(2026, 6, 1), "member", 2),
        ("Fallschirmmiete Partnerverein am 01.06.2026 (1 × 15,00)", date(2026, 6, 1), "partner_member", 1),
        ("Fallschirmmiete Tandemmaster am 01.06.2026 (1 × 25,00)", date(2026, 6, 1), "tm", 1),
        ("Miete Fallschirm Verein (max. 45 €/Tag) am 01.06.2026 (2 × 15,00)", date(2026, 6, 1), "member", 2),
        ("Miete Fallschirm Gast (max. 60 €/Tag) am 01.06.2026 (1 × 20,00)", date(2026, 6, 1), "guest", 1),
        ("Miete Fallschirm Tandemmaster (ohne Maximalgrenze) am 01.06.2026 (2 × 25,00)", date(2026, 6, 1), "tm", 2),
        ("Miete Fallschirm Partner-Verein am 01.06.2026 (1 × 15,00)", date(2026, 6, 1), "partner_member", 1),
        ("Schirmmiete Partner-Verein am 01.06.2026 (1 × 15,00)", date(2026, 6, 1), "partner_member", 1),
        ("Schirmmiete Fallschirmmiete Partnerverein am 01.06.2026 (1 × 15,00)", date(2026, 6, 1), "partner_member", 1),
        ("Fallschirmmiete Gast am 2026-06-01 (1 × 20,00)", date(2026, 6, 1), "guest", 1),
        ("Schirmmiete tm am 2026-06-01 (5 × 25,00) — Person", date(2026, 6, 1), "tm", 5),
    ],
)
def test_old_and_new_rent_description_prefixes_remain_readable(
    description, expected_day, expected_category, expected_count
):
    assert BillingService._parse_rent_description(description) == (
        expected_day,
        expected_category,
        expected_count,
    )


@pytest.mark.parametrize(
    "description",
    [
        "Schirmmiete Verein/Partner-Verein am 01.06.2026 (1 × 15,00)",
        "Schirmmiete unbekannt am 01.06.2026 (1 × 15,00)",
        "Schirmmiete Verein ohne Datum und Anzahl",
        "Schirmmiete Verein am 01.06.2026 (0 × 15,00)",
    ],
)
def test_unclear_historical_rent_description_is_a_controlled_conflict(description):
    with pytest.raises(PricingConfigurationError):
        BillingService._parse_rent_description(description)


def test_manual_miete_fallschirm_text_is_not_an_automatic_cap_snapshot(app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem

    person_id = _add_person(app, is_member=True)
    with app.app_context():
        invoice = Invoice(
            person_id=person_id,
            stage="final",
            is_deleted=False,
            total_amount=Decimal("100.00"),
        )
        db.session.add(invoice)
        db.session.flush()
        db.session.add(InvoiceItem(
            invoice_id=invoice.id,
            load_entry_id=None,
            item_source="manual",
            manual_position_code="manual",
            description="Miete Fallschirm für Ausbildungszwecke\r\n2 x System Nr. 7",
            amount=Decimal("100.00"),
            net_amount=Decimal("100.00"),
            vat_amount=Decimal("0.00"),
            vat_rate=Decimal("0.00"),
        ))
        db.session.commit()

        assert BillingService._billed_rent_snapshots([person_id]) == []
        with pytest.raises(PricingConfigurationError):
            BillingService._parse_rent_description(
                "Miete Fallschirm für Ausbildungszwecke\r\n2 x System Nr. 7"
            )


def test_billed_rent_count_reduces_only_the_remaining_open_cap(rent_vat_rates):
    day = date(2026, 6, 1)
    start = datetime(2026, 6, 1, 9, 0)
    entries = [
        _calc_entry(index + 1, "Verein", start + timedelta(hours=index))
        for index in range(4)
    ]
    billed_counts = {
        (1, day, "member"): {
            "count": 1,
            "sort_keys": [(datetime(2026, 6, 1, 12, 0), 12, 12)],
            "incomplete_collision_context": False,
        }
    }
    result = BillingService._calculate_rent_lines(
        entries,
        _rent_config(),
        open_only=True,
        billed_counts=billed_counts,
    )

    assert len(result["lines"]) == 1
    assert result["lines"][0]["count"] == 2
    assert result["lines"][0]["billed_count"] == 1
    assert [entry.id for entry in result["lines"][0]["entries"]] == [1, 2]


def test_exhausted_billed_cap_blocks_retroactive_open_entry_and_reports_collision(rent_vat_rates):
    day = date(2026, 6, 1)
    entry = _calc_entry(99, "Verein", datetime(2026, 6, 1, 9, 0))
    billed_counts = {
        (1, day, "member"): {
            "count": 3,
            "sort_keys": [
                (datetime(2026, 6, 1, 10, 0), 10, 10),
                (datetime(2026, 6, 1, 12, 0), 12, 12),
                (datetime(2026, 6, 1, 14, 0), 14, 14),
            ],
            "incomplete_collision_context": False,
        }
    }
    result = BillingService._calculate_rent_lines(
        [entry],
        _rent_config(),
        open_only=True,
        billed_counts=billed_counts,
    )

    assert result["lines"] == []
    assert [conflict["type"] for conflict in result["conflicts"]] == ["retroactive_cap"]
    assert result["conflicts"][0]["deferred_entry_ids"] == [99]
    assert result["conflicts"][0]["billed_count"] == 3


def test_incomplete_historical_collision_context_is_reported(rent_vat_rates):
    day = date(2026, 6, 1)
    entry = _calc_entry(1, "Verein", datetime(2026, 6, 1, 9, 0))
    result = BillingService._calculate_rent_lines(
        [entry],
        _rent_config(),
        open_only=True,
        billed_counts={
            (1, day, "member"): {
                "count": 1,
                "sort_keys": [],
                "incomplete_collision_context": True,
            }
        },
    )

    assert result["lines"][0]["count"] == 1
    assert [conflict["type"] for conflict in result["conflicts"]] == [
        "incomplete_billed_context"
    ]


@pytest.mark.parametrize("amount", [Decimal("0.00"), Decimal("-15.00")])
def test_ku_recalculation_rejects_nonpositive_rent_before_tax_changes(amount, rent_vat_rates):
    entry = _calc_entry(1, "Video", datetime(2026, 6, 1, 9, 0))
    item = SimpleNamespace(
        id=1,
        load_entry=entry,
        description="Schirmmiete Verein am 01.06.2026 (1 × 15,00)",
        amount=amount,
        vat_rate=Decimal("19.00"),
        net_amount=Decimal("12.61"),
        vat_amount=Decimal("2.39"),
    )
    invoice = _invoice_flags(is_video_kleinunternehmer=True)
    invoice.items = [item]
    invoice.calculate_total = lambda: None

    with pytest.raises(PricingConfigurationError, match="positiven Bruttobetrag"):
        BillingService.recalculate_invoice_ku_tax(invoice)
    assert item.vat_rate == Decimal("19.00")
    assert item.net_amount == Decimal("12.61")
    assert item.vat_amount == Decimal("2.39")


def test_billed_snapshots_consume_cap_and_retroactive_load_preserves_history(app):
    from app import db
    from app.models.billing_config import BillingConfig
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    ids = app.config["A24_TEST"]
    with app.app_context():
        person = Person(
            first_name="Bestand",
            last_name="Miettest",
            phone="123",
            weight_kg=80,
            is_member=True,
            is_video=False,
        )
        db.session.add(person)
        db.session.flush()
        historical_entries = []
        for index, hour in enumerate((10, 12, 14), start=1):
            load = Load(
                load_number=100 + index,
                status="completed",
                height_m=3000,
                actual_time=datetime(2026, 6, 1, hour, 0),
                created_at=datetime(2026, 6, 2, 12, 0),
                airfield_id=ids["field_id"],
                aircraft_id=ids["aircraft_id"],
                pricing_model_id=ids["period_id"],
            )
            entry = LoadEntry(
                load=load,
                person=person,
                seat=1,
                status_code="Video",
                status_definition_id=None,
                height_m=3000,
                gear_rental=True,
                # Das Flag ist bewusst keine Zählquelle: Ausschlaggebend sind
                # die unten angelegten finalen Miet-Rechnungspositionen.
                billed=False,
            )
            db.session.add_all([load, entry])
            db.session.flush()
            historical_entries.append(entry)

        historical_invoice = Invoice(
            person_id=person.id,
            stage="final",
            is_deleted=False,
            email_sent_ok=False,
        )
        db.session.add(historical_invoice)
        db.session.flush()
        for entry in historical_entries:
            db.session.add(InvoiceItem(
                invoice_id=historical_invoice.id,
                load_entry_id=entry.id,
                amount=Decimal("15.00"),
                vat_rate=Decimal("19.00"),
                net_amount=Decimal("12.61"),
                vat_amount=Decimal("2.39"),
                description="Schirmmiete Verein am 01.06.2026 (1 × 15,00)",
            ))
        db.session.commit()

        def snapshot():
            return [
                (
                    item.id,
                    item.load_entry_id,
                    Decimal(str(item.amount)),
                    Decimal(str(item.vat_rate)),
                    Decimal(str(item.net_amount)),
                    Decimal(str(item.vat_amount)),
                    item.description,
                    item.ku_credit_payout_basis,
                    item.ku_credit_payout_amount,
                )
                for item in InvoiceItem.query
                .filter_by(invoice_id=historical_invoice.id)
                .order_by(InvoiceItem.id.asc())
                .all()
            ]

        before = snapshot()
        open_load = Load(
            load_number=99,
            status="completed",
            height_m=3000,
            actual_time=datetime(2026, 6, 1, 9, 0),
            created_at=datetime(2026, 6, 3, 12, 0),
            airfield_id=ids["field_id"],
            aircraft_id=ids["aircraft_id"],
            pricing_model_id=ids["period_id"],
        )
        open_entry = LoadEntry(
            load=open_load,
            person=person,
            seat=1,
            status_code="Video",
            status_definition_id=None,
            height_m=3000,
            gear_rental=True,
            billed=False,
        )
        db.session.add_all([open_load, open_entry])
        db.session.flush()
        draft = Invoice(
            person_id=person.id,
            stage="draft",
            is_deleted=False,
            email_sent_ok=False,
        )
        db.session.add(draft)
        db.session.commit()

        conflicts = BillingService._add_rent_items(
            draft,
            [open_entry],
            BillingConfig.query.first(),
        )
        db.session.commit()

        assert InvoiceItem.query.filter_by(invoice_id=draft.id).count() == 0
        assert snapshot() == before
        assert [conflict["type"] for conflict in conflicts] == ["retroactive_cap"]
        assert conflicts[0]["deferred_entry_ids"] == [open_entry.id]


def test_ku_toggle_updates_only_rent_tax_before_send_and_locks_after_send(app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem

    person_id, _entry_id = _add_video_entry(
        app,
        gear_rental=True,
        is_member=True,
        is_video_kleinunternehmer=False,
    )
    with app.app_context():
        invoice = BillingService.create_invoice_for_person(person_id)
        invoice.stage = "final"
        invoice.email_sent_ok = False
        db.session.commit()
        invoice_id = invoice.id
        rent = next(
            item for item in invoice.items
            if (item.description or "").startswith("Fallschirmmiete")
        )
        rent_id = rent.id
        original = (
            rent.id,
            rent.load_entry_id,
            Decimal(str(rent.amount)),
            rent.description,
        )
        assert Decimal(str(rent.vat_rate)) == Decimal("19.00")
        assert Decimal(str(rent.net_amount)) == Decimal("12.61")
        assert Decimal(str(rent.vat_amount)) == Decimal("2.39")

    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    response = client.post(
        f"/billing/invoice/{invoice_id}/set_tandem_kleinunternehmer",
        data={
            "invoice_is_tandem_kleinunternehmer": "0",
            "invoice_is_video_kleinunternehmer": "1",
            "invoice_is_aff_teacher_kleinunternehmer": "0",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302

    with app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        rent = db.session.get(InvoiceItem, rent_id)
        assert invoice.is_video_kleinunternehmer is True
        assert (
            rent.id,
            rent.load_entry_id,
            Decimal(str(rent.amount)),
            rent.description,
        ) == original
        assert Decimal(str(rent.amount)) == Decimal("15.00")
        assert Decimal(str(rent.vat_rate)) == Decimal("0.00")
        assert Decimal(str(rent.net_amount)) == Decimal("15.00")
        assert Decimal(str(rent.vat_amount)) == Decimal("0.00")
        assert rent.ku_credit_payout_basis is None
        assert rent.ku_credit_payout_amount is None
        assert rent.price_source_eur is None
        assert rent.price_source_vat_rate is None

        invoice.email_sent_ok = True
        db.session.commit()

    response = client.post(
        f"/billing/invoice/{invoice_id}/set_tandem_kleinunternehmer",
        data={
            "invoice_is_tandem_kleinunternehmer": "0",
            "invoice_is_video_kleinunternehmer": "0",
            "invoice_is_aff_teacher_kleinunternehmer": "0",
        },
        follow_redirects=False,
    )
    assert response.status_code == 302
    with app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        rent = db.session.get(InvoiceItem, rent_id)
        assert invoice.is_video_kleinunternehmer is True
        assert Decimal(str(rent.amount)) == Decimal("15.00")
        assert Decimal(str(rent.vat_rate)) == Decimal("0.00")
        assert Decimal(str(rent.net_amount)) == Decimal("15.00")
        assert Decimal(str(rent.vat_amount)) == Decimal("0.00")
    with client.session_transaction() as session:
        messages = " | ".join(message for _category, message in session.get("_flashes", []))
    assert "gesperrt" in messages


@pytest.mark.parametrize(
    ("status", "flag", "label", "price"),
    [
        ("Video", "is_video_kleinunternehmer", "Verein", Decimal("15.00")),
        ("Aff-Lehrer", "is_aff_teacher_kleinunternehmer", "Verein", Decimal("15.00")),
        ("TD", "is_tandem_kleinunternehmer", "Tandemmaster", Decimal("25.00")),
    ],
)
def test_ku_recalculation_covers_linked_rent_for_video_aff_and_td(
    status, flag, label, price, rent_vat_rates
):
    entry = _calc_entry(1, status, datetime(2026, 6, 1, 9, 0))
    description = f"Schirmmiete {label} am 01.06.2026 (1 × {price})"
    item = SimpleNamespace(
        id=1,
        load_entry=entry,
        description=description,
        amount=price,
        vat_rate=Decimal("19.00"),
        net_amount=Decimal("0.00"),
        vat_amount=Decimal("0.00"),
        ku_credit_payout_basis=None,
        ku_credit_payout_amount=None,
        price_source_eur=None,
        price_source_vat_rate=None,
    )
    invoice = _invoice_flags(**{flag: True})
    invoice.items = [item]
    invoice.calculate_total = lambda: None

    BillingService.recalculate_invoice_ku_tax(invoice)

    assert item.amount == price
    assert item.description == description
    assert item.load_entry is entry
    assert item.vat_rate == Decimal("0.00")
    assert item.net_amount == price
    assert item.vat_amount == Decimal("0.00")
    assert item.ku_credit_payout_basis is None
    assert item.ku_credit_payout_amount is None
    assert item.price_source_eur is None
    assert item.price_source_vat_rate is None


@pytest.mark.parametrize(
    ("status", "flag", "role_flag", "price"),
    [
        ("Video", "is_video_kleinunternehmer", "is_video", Decimal("15.00")),
        ("Aff-Lehrer", "is_aff_teacher_kleinunternehmer", "is_aff_teacher", Decimal("15.00")),
        ("TD", "is_tandem_kleinunternehmer", "is_tandemmaster", Decimal("25.00")),
    ],
)
@pytest.mark.parametrize(("override", "person_default"), [(True, False), (False, True)])
def test_preview_and_invoice_share_current_ku_override(
    app, monkeypatch, status, flag, role_flag, price, override, person_default
):
    from app import db
    from app.models.invoice import Invoice
    from app.models.load_entry import LoadEntry

    person_id = _add_person(
        app,
        is_member=True,
        **{role_flag: True, flag: person_default},
    )
    entry_id = _add_entry(
        app,
        person_id,
        status,
        datetime(2026, 6, 1, 9, 0),
        load_number=1,
    )
    query = f"?{flag}={str(override).lower()}"

    with app.app_context():
        assert Invoice.query.count() == 0
    preview = _preview_context(app, monkeypatch, person_id, query)
    preview_flag = flag.replace("is_", "preview_", 1).replace(
        "_kleinunternehmer", "_ku_enabled"
    )
    assert preview[preview_flag] is override
    with app.app_context():
        assert Invoice.query.count() == 0
        assert db.session.get(LoadEntry, entry_id).billed is False

    assert len(preview["rent_lines"]) == 1
    preview_line = preview["rent_lines"][0]
    expected_rate = Decimal("0.00") if override else Decimal("19.00")
    assert preview_line["vat_rate"] == expected_rate
    assert preview_line["subtotal"] == price
    if override:
        assert preview_line["net"] == price
        assert preview_line["vat"] == Decimal("0.00")

    with app.app_context():
        invoice = BillingService.create_invoice_for_person(
            person_id,
            **{flag: override},
        )
        items = _rent_invoice_items(invoice.id)
        assert len(items) == 1
        item = items[0]
        assert getattr(invoice, flag) is override
        assert Decimal(str(item.amount)) == preview_line["subtotal"]
        assert Decimal(str(item.vat_rate)) == preview_line["vat_rate"]
        assert Decimal(str(item.net_amount)) == preview_line["net"]
        assert Decimal(str(item.vat_amount)) == preview_line["vat"]


def _seed_person_a(app):
    person_id = _add_person(
        app,
        first_name="Person",
        last_name="A",
        is_member=True,
        is_video=True,
        is_video_kleinunternehmer=False,
    )
    entry_ids = [
        _add_entry(app, person_id, "Video", datetime(2026, 6, 1, 9, 0), load_number=1),
        _add_entry(app, person_id, "Verein", datetime(2026, 6, 1, 10, 0), load_number=2),
        _add_entry(app, person_id, "Verein", datetime(2026, 6, 1, 11, 0), load_number=3),
        _add_entry(app, person_id, "Video", datetime(2026, 6, 1, 12, 0), load_number=4),
    ]
    return person_id, entry_ids


def _preview_rent_map(lines):
    return {
        line["vat_rate"]: (
            line["category"],
            line["charged"],
            line["subtotal"],
            line["net"],
            line["vat"],
        )
        for line in lines
    }


def _invoice_rent_map(items):
    result = {}
    for item in items:
        _day, category, count = BillingService._parse_rent_description(item.description)
        result[Decimal(str(item.vat_rate))] = (
            category,
            count,
            Decimal(str(item.amount)),
            Decimal(str(item.net_amount)),
            Decimal(str(item.vat_amount)),
        )
    return result


def _create_final_invoice(app, person_id, **ku_flags):
    from app import db

    with app.app_context():
        invoice = BillingService.create_invoice_for_person(person_id, **ku_flags)
        invoice_id = invoice.id
        db.session.commit()
    _finalize_invoice(app, invoice_id)
    return invoice_id


def test_person_a_preview_invoice_and_statistics_match_without_double_counting(app, monkeypatch):
    from app import db
    from app.models.invoice import Invoice
    from app.models.load_entry import LoadEntry

    person_id, entry_ids = _seed_person_a(app)
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    html_response = client.get(
        f"/billing/person/{person_id}?invoice_is_video_kleinunternehmer=false"
    )
    assert html_response.status_code == 200
    assert "Vorschau mit aktueller KU-Auswahl aktualisieren" in html_response.get_data(as_text=True)
    assert "Fallschirmmiete Verein" in html_response.get_data(as_text=True)
    with app.app_context():
        assert Invoice.query.count() == 0

    preview = _preview_context(
        app,
        monkeypatch,
        person_id,
        "?invoice_is_video_kleinunternehmer=false",
    )
    preview_map = _preview_rent_map(preview["rent_lines"])
    assert preview_map == {
        Decimal("7.00"): ("member", 2, Decimal("30.00"), Decimal("28.04"), Decimal("1.96")),
        Decimal("19.00"): ("member", 1, Decimal("15.00"), Decimal("12.61"), Decimal("2.39")),
    }
    assert preview["rent_total"] == Decimal("45.00")
    with app.app_context():
        assert Invoice.query.count() == 0

    invoice_id = _create_final_invoice(
        app,
        person_id,
        is_video_kleinunternehmer=False,
    )
    with app.app_context():
        items = _rent_invoice_items(invoice_id)
        assert _invoice_rent_map(items) == preview_map
        before = [
            (
                item.id,
                item.description,
                Decimal(str(item.amount)),
                Decimal(str(item.net_amount)),
                Decimal(str(item.vat_amount)),
                Decimal(str(item.vat_rate)),
            )
            for item in items
        ]
        invoice_item_ids = {item.id for item in items}

    context = _statistics_context(app, [
        ("person_id", str(person_id)),
        ("extra_type", "schirmmiete"),
    ])
    assert context["extra_rental_count"] == 3
    assert context["extra_rental_sum_gross"] == Decimal("45.00")
    assert context["extra_rental_sum_net"] == Decimal("40.65")
    assert context["extra_rental_sum_vat"] == Decimal("4.35")
    assert context["gross_sum_jumps"] == Decimal("200.00")
    assert len(context["extra_rental_items"]) == 2
    assert all(item["snapshot"] for item in context["extra_rental_items"])
    assert {item["invoice_item_id"] for item in context["extra_rental_items"]} == invoice_item_ids
    assert len({item["invoice_item_id"] for item in context["extra_rental_items"]}) == 2

    with app.app_context():
        after = [
            (
                item.id,
                item.description,
                Decimal(str(item.amount)),
                Decimal(str(item.net_amount)),
                Decimal(str(item.vat_amount)),
                Decimal(str(item.vat_rate)),
            )
            for item in _rent_invoice_items(invoice_id)
        ]
        assert after == before
        assert all(db.session.get(LoadEntry, entry_id).billed for entry_id in entry_ids)


def test_person_b_preview_invoice_and_statistics_keep_tandem_and_guest_separate(app, monkeypatch):
    person_id = _add_person(
        app,
        first_name="Person",
        last_name="B",
        is_member=False,
        is_tandemmaster=True,
    )
    statuses = ("TD", "Gast", "TD", "TD", "Gast", "TD", "TD")
    for index, status in enumerate(statuses, start=1):
        _add_entry(
            app,
            person_id,
            status,
            datetime(2026, 6, 1, 7 + index, 0),
            load_number=index,
        )

    preview = _preview_context(app, monkeypatch, person_id)
    preview_by_category = {line["category"]: line for line in preview["rent_lines"]}
    assert preview_by_category["tm"]["charged"] == 5
    assert preview_by_category["tm"]["subtotal"] == Decimal("125.00")
    assert preview_by_category["guest"]["charged"] == 2
    assert preview_by_category["tm"]["category_label"] == "Fallschirmmiete Tandemmaster"
    assert preview_by_category["guest"]["category_label"] == "Fallschirmmiete Gast"
    assert preview_by_category["guest"]["subtotal"] == Decimal("40.00")
    assert preview["rent_total"] == Decimal("165.00")

    invoice_id = _create_final_invoice(app, person_id)
    with app.app_context():
        items = _rent_invoice_items(invoice_id)
        invoice_by_category = {}
        for item in items:
            _day, category, count = BillingService._parse_rent_description(item.description)
            invoice_by_category[category] = (count, item)
        assert invoice_by_category["tm"][0] == 5
        assert invoice_by_category["guest"][0] == 2
        for category, line in preview_by_category.items():
            item = invoice_by_category[category][1]
            assert Decimal(str(item.amount)) == line["subtotal"]
            assert Decimal(str(item.net_amount)) == line["net"]
            assert Decimal(str(item.vat_amount)) == line["vat"]
            assert Decimal(str(item.vat_rate)) == line["vat_rate"]
        invoice_item_ids = {item.id for item in items}

    context = _statistics_context(app, [
        ("person_id", str(person_id)),
        ("extra_type", "schirmmiete"),
    ])
    assert context["extra_rental_count"] == 7
    assert context["extra_rental_sum_gross"] == Decimal("165.00")
    assert context["extra_rental_sum_net"] == sum(
        (line["net"] for line in preview["rent_lines"]), Decimal("0.00")
    )
    assert context["extra_rental_sum_vat"] == sum(
        (line["vat"] for line in preview["rent_lines"]), Decimal("0.00")
    )
    assert context["gross_sum_jumps"] == Decimal("410.00")
    assert len(context["extra_rental_items"]) == 2
    assert {item["category"] for item in context["extra_rental_items"]} == {"tm", "guest"}
    assert {item["invoice_item_id"] for item in context["extra_rental_items"]} == invoice_item_ids
    assert all(item["snapshot"] for item in context["extra_rental_items"])




def test_statistics_merges_snapshot_with_remaining_open_cap_and_preserves_vat(app, monkeypatch):
    from app import db
    from app.models.load_entry import LoadEntry

    person_id = _add_person(
        app,
        is_member=True,
        is_video=True,
        is_video_kleinunternehmer=False,
    )
    _add_entry(app, person_id, "Video", datetime(2026, 6, 1, 10, 0), load_number=1)
    _add_entry(app, person_id, "Video", datetime(2026, 6, 1, 11, 0), load_number=2)
    with app.app_context():
        invoice = BillingService.create_invoice_for_person(
            person_id,
            is_video_kleinunternehmer=False,
        )
        invoice_id = invoice.id
        historical = _rent_invoice_items(invoice_id)[0]
        assert Decimal(str(historical.amount)) == Decimal("30.00")
        historical.vat_rate = Decimal("5.00")
        historical.net_amount = Decimal("28.57")
        historical.vat_amount = Decimal("1.43")
        historical_id = historical.id
        db.session.commit()
    _finalize_invoice(app, invoice_id)

    early_entry_id = _add_entry(
        app, person_id, "Video", datetime(2026, 6, 1, 9, 0), load_number=3
    )
    late_entry_id = _add_entry(
        app, person_id, "Video", datetime(2026, 6, 1, 12, 0), load_number=4
    )
    preview = _preview_context(
        app,
        monkeypatch,
        person_id,
        "?invoice_is_video_kleinunternehmer=false",
    )
    assert len(preview["rent_lines"]) == 1
    assert preview["rent_lines"][0]["charged"] == 1
    assert preview["rent_lines"][0]["subtotal"] == Decimal("15.00")
    assert preview["rent_lines"][0]["vat_rate"] == Decimal("19.00")
    assert preview["rent_lines"][0]["net"] == Decimal("12.61")
    assert preview["rent_lines"][0]["vat"] == Decimal("2.39")

    with app.app_context():
        historical_before = _rent_invoice_items(invoice_id)[0]
        before = (
            historical_before.id,
            historical_before.description,
            Decimal(str(historical_before.amount)),
            Decimal(str(historical_before.net_amount)),
            Decimal(str(historical_before.vat_amount)),
            Decimal(str(historical_before.vat_rate)),
        )

    context = _statistics_context(app, [
        ("person_id", str(person_id)),
        ("extra_type", "schirmmiete"),
    ])
    assert context["extra_rental_count"] == 3
    assert context["extra_rental_sum_gross"] == Decimal("45.00")
    assert context["extra_rental_sum_net"] == Decimal("41.18")
    assert context["extra_rental_sum_vat"] == Decimal("3.82")
    assert len(context["extra_rental_items"]) == 2
    snapshot = next(item for item in context["extra_rental_items"] if item["snapshot"])
    live = next(item for item in context["extra_rental_items"] if not item["snapshot"])
    assert snapshot["invoice_item_id"] == historical_id
    assert snapshot["count"] == 2
    assert snapshot["gross"] == Decimal("30.00")
    assert snapshot["net"] == Decimal("28.57")
    assert snapshot["vat"] == Decimal("1.43")
    assert snapshot["vat_rate"] == Decimal("5.00")
    assert live["count"] == 1
    assert live["gross"] == Decimal("15.00")
    assert live["net"] == Decimal("12.61")
    assert live["vat"] == Decimal("2.39")
    assert live["vat_rate"] == Decimal("19.00")
    assert live["load_entry_id"] == early_entry_id
    assert live["load_entry_id"] != late_entry_id

    with app.app_context():
        entries = LoadEntry.query.filter_by(person_id=person_id).all()
        open_only = BillingService.compute_extras_for_entries(
            entries,
            include_rental_items=True,
            include_billed_snapshots=False,
        )
        assert open_only["rental_count"] == 1
        assert "retroactive_cap" in {
            conflict["type"] for conflict in open_only["rental_conflicts"]
        }
        assert open_only["rental_sum_gross"] == Decimal("15.00")
        assert all(not item["snapshot"] for item in open_only["rental_items"])
        historical_after = _rent_invoice_items(invoice_id)[0]
        after = (
            historical_after.id,
            historical_after.description,
            Decimal(str(historical_after.amount)),
            Decimal(str(historical_after.net_amount)),
            Decimal(str(historical_after.vat_amount)),
            Decimal(str(historical_after.vat_rate)),
        )
        assert after == before



def test_preview_and_statistics_use_independent_caps_per_day(app, monkeypatch):
    person_id = _add_person(app, is_member=True)
    for index, hour in enumerate((9, 10, 11, 12), start=1):
        _add_entry(
            app,
            person_id,
            "Verein",
            datetime(2026, 6, 1, hour, 0),
            load_number=index,
        )
    _add_entry(
        app,
        person_id,
        "Verein",
        datetime(2026, 6, 2, 9, 0),
        load_number=5,
    )

    preview = _preview_context(app, monkeypatch, person_id)
    assert len(preview["rent_lines"]) == 2
    by_day = {line["day"]: line for line in preview["rent_lines"]}
    assert by_day[date(2026, 6, 1)]["charged"] == 3
    assert by_day[date(2026, 6, 1)]["subtotal"] == Decimal("45.00")
    assert by_day[date(2026, 6, 2)]["charged"] == 1
    assert by_day[date(2026, 6, 2)]["subtotal"] == Decimal("15.00")
    assert preview["rent_total"] == Decimal("60.00")

    invoice_id = _create_final_invoice(app, person_id)
    context = _statistics_context(app, [
        ("person_id", str(person_id)),
        ("extra_type", "schirmmiete"),
    ])
    assert context["extra_rental_count"] == 4
    assert context["extra_rental_sum_gross"] == Decimal("60.00")
    assert context["extra_rental_sum_net"] == sum(
        (line["net"] for line in preview["rent_lines"]), Decimal("0.00")
    )
    assert context["extra_rental_sum_vat"] == sum(
        (line["vat"] for line in preview["rent_lines"]), Decimal("0.00")
    )
    assert {item["date"] for item in context["extra_rental_items"]} == {
        date(2026, 6, 1), date(2026, 6, 2)
    }
    assert len(context["extra_rental_items"]) == 2
    assert all(item["snapshot"] for item in context["extra_rental_items"])
    with app.app_context():
        assert len(_rent_invoice_items(invoice_id)) == 2



def _assert_rent_export_rows(rows, expected, money):
    assert len(rows) == len(expected) == 2
    assert {row["Beschreibung"] for row in rows} == set(expected)
    for row in rows:
        gross, net, vat, vat_rate, invoice_label = expected[row["Beschreibung"]]
        assert money(row["Brutto"]) == gross
        assert money(row["Netto"]) == net
        assert money(row["MwSt"]) == vat
        assert money(row["MwSt-Satz"]) == vat_rate
        assert row["Rechnung (Anzeige)"] == invoice_label


def test_person_a_html_pdf_csv_and_xlsx_use_the_same_rent_snapshots(app, monkeypatch):
    import csv
    import io
    import re
    from urllib.parse import urlencode
    from openpyxl import load_workbook
    from app import db
    from app.models.invoice import Invoice
    from app.routes import load as load_routes

    person_id, _entry_ids = _seed_person_a(app)
    invoice_id = _create_final_invoice(
        app,
        person_id,
        is_video_kleinunternehmer=False,
    )
    with app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        invoice_label = load_routes._format_statistics_invoice_label(invoice)
        expected = {
            item.description: (
                Decimal(str(item.amount)),
                Decimal(str(item.net_amount)),
                Decimal(str(item.vat_amount)),
                Decimal(str(item.vat_rate)),
                invoice_label,
            )
            for item in _rent_invoice_items(invoice_id)
        }

    query = urlencode([
        ("person_id", str(person_id)),
        ("extra_type", "schirmmiete"),
        ("show_net", "1"),
        ("show_vat", "1"),
        ("show_gross", "1"),
    ])
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True

    html_response = client.get(f"/loads/statistics?{query}")
    assert html_response.status_code == 200
    html = html_response.get_data(as_text=True)
    for text in ("45,00", "40,65", "4,35", *expected):
        assert text in html
    assert re.search(
        r'Fallschirmmiete-Positionen\s*</div>\s*<div class="fs-3 fw-bold">\s*3\s*</div>',
        html,
    )

    captured = {}

    def fake_pdf(html, **_kwargs):
        captured["html"] = html
        return b"%PDF-1.4 test", None

    monkeypatch.setattr(load_routes, "generate_pdf_from_html", fake_pdf)
    pdf_response = client.get(f"/loads/statistics/report.pdf?{query}")
    assert pdf_response.status_code == 200
    assert pdf_response.data.startswith(b"%PDF")
    for text in ("45,00", "40,65", "4,35", *expected):
        assert text in captured["html"]
    assert '<div class="metric-label">Fallschirmmiete-Positionen</div><div class="metric-value">3</div>' in captured["html"]

    csv_response = client.get(f"/loads/statistics/export.csv?{query}")
    assert csv_response.status_code == 200
    csv_rows = list(csv.DictReader(
        io.StringIO(csv_response.data.decode("utf-8-sig")),
        delimiter=";",
    ))
    rent_csv_rows = [row for row in csv_rows if row["Positionstyp"] == "Schirmmiete"]
    _assert_rent_export_rows(
        rent_csv_rows,
        expected,
        lambda value: Decimal(value.replace(",", ".")),
    )

    xlsx_response = client.get(f"/loads/statistics/export.xlsx?{query}")
    assert xlsx_response.status_code == 200
    workbook = load_workbook(io.BytesIO(xlsx_response.data), data_only=False)
    sheet = workbook.active
    headers = [cell.value for cell in sheet[1]]
    xlsx_rows = [
        dict(zip(headers, values))
        for values in sheet.iter_rows(min_row=2, values_only=True)
    ]
    rent_xlsx_rows = [row for row in xlsx_rows if row["Positionstyp"] == "Schirmmiete"]
    _assert_rent_export_rows(
        rent_xlsx_rows,
        expected,
        lambda value: Decimal(str(value)),
    )



def test_snapshot_representative_is_not_recalculated_with_legacy_billed_flag(app, monkeypatch):
    from app import db
    from app.models.load_entry import LoadEntry

    person_id = _add_person(app, is_member=True, is_video=True)
    representative_id = _add_entry(
        app, person_id, "Video", datetime(2026, 6, 1, 10, 0), load_number=1
    )
    invoice_id = _create_final_invoice(
        app,
        person_id,
        is_video_kleinunternehmer=False,
    )
    with app.app_context():
        representative = db.session.get(LoadEntry, representative_id)
        representative.billed = False
        db.session.commit()

    open_entry_id = _add_entry(
        app, person_id, "Video", datetime(2026, 6, 1, 11, 0), load_number=2
    )
    preview = _preview_context(app, monkeypatch, person_id)
    assert len(preview["rent_lines"]) == 1
    assert preview["rent_lines"][0]["subtotal"] == Decimal("15.00")

    with app.app_context():
        entries = LoadEntry.query.filter_by(person_id=person_id).all()
        extras = BillingService.compute_extras_for_entries(
            entries,
            include_rental_items=True,
        )
        assert extras["rental_count"] == 2
        assert extras["rental_sum_gross"] == Decimal("30.00")
        assert len(extras["rental_items"]) == 2
        snapshot = next(item for item in extras["rental_items"] if item["snapshot"])
        live = next(item for item in extras["rental_items"] if not item["snapshot"])
        assert snapshot["load_entry_id"] == representative_id
        assert live["load_entry_id"] == open_entry_id

        open_only = BillingService.compute_extras_for_entries(
            entries,
            include_rental_items=True,
            include_billed_snapshots=False,
        )
        assert open_only["rental_count"] == 1
        assert open_only["rental_items"][0]["load_entry_id"] == open_entry_id
        assert len(_rent_invoice_items(invoice_id)) == 1



def test_invoice_detail_renders_new_and_historical_rent_descriptions(app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load_entry import LoadEntry

    new_person_id = _add_person(app, is_member=True, is_video=True)
    _add_entry(app, new_person_id, "Video", datetime(2026, 6, 1, 9, 0), load_number=1)
    new_invoice_id = _create_final_invoice(
        app,
        new_person_id,
        is_video_kleinunternehmer=False,
    )

    historical_person_id = _add_person(app, is_member=True, is_video=True)
    historical_entry_id = _add_entry(
        app, historical_person_id, "Video", datetime(2026, 6, 1, 9, 0), load_number=2
    )
    with app.app_context():
        historical_invoice = Invoice(
            person_id=historical_person_id,
            stage="final",
            is_deleted=False,
            invoice_year=2026,
            seq_number=99,
            total_amount=Decimal("15.00"),
        )
        db.session.add(historical_invoice)
        db.session.flush()
        db.session.add(InvoiceItem(
            invoice_id=historical_invoice.id,
            load_entry_id=historical_entry_id,
            description="Schirmmiete Verein am 01.06.2026 (1 × 15,00)",
            amount=Decimal("15.00"),
            net_amount=Decimal("12.61"),
            vat_amount=Decimal("2.39"),
            vat_rate=Decimal("19.00"),
        ))
        historical_entry = db.session.get(LoadEntry, historical_entry_id)
        historical_entry.billed = True
        db.session.commit()
        historical_invoice_id = historical_invoice.id

    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    new_response = client.get(f"/billing/invoice/{new_invoice_id}", follow_redirects=True)
    historical_response = client.get(f"/billing/invoice/{historical_invoice_id}", follow_redirects=True)
    assert new_response.status_code == 200
    assert historical_response.status_code == 200
    new_html = new_response.get_data(as_text=True)
    historical_html = historical_response.get_data(as_text=True)
    assert "Fallschirmmiete Verein am 01.06.2026 (1 × 15,00)" in new_html
    assert "Summe Fallschirmmiete" in new_html
    assert "Schirmmiete Fallschirmmiete" not in new_html
    assert "Schirmmiete Verein am 01.06.2026 (1 × 15,00)" in historical_html
    assert "Summe Fallschirmmiete" in historical_html

    with app.app_context():
        historical_item = InvoiceItem.query.filter_by(invoice_id=historical_invoice_id).one()
        assert historical_item.description == "Schirmmiete Verein am 01.06.2026 (1 × 15,00)"
        assert Decimal(str(historical_item.amount)) == Decimal("15.00")
        assert Decimal(str(historical_item.net_amount)) == Decimal("12.61")
        assert Decimal(str(historical_item.vat_amount)) == Decimal("2.39")
