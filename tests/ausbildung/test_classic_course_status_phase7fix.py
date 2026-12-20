"""Klassische Ausbildungskurse: Dropdown-Filterung, Kontingent und Warnung.

Alle Tests laufen ausschließlich gegen eine temporäre Testdatenbank.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
import uuid

import pytest

from app.services.neutral_install_seed import _COURSES, _COURSE_PRICES

CLASSIC_CODES = ("course_ek1", "course_ek2", "course_ergaenz", "course_gk")


@pytest.fixture()
def app(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    (runtime / "secrets").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime / "manifest_test.db"))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")

    from app import create_app, db

    app = create_app()
    app.config.update(TESTING=True)
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)
        db.drop_all()
        db.create_all()
        from app.models.billing_config import BillingConfig, BillingPrice, BillingPricePeriod
        from app.models.course import Course, CoursePrice
        from app.models.status_definition import StatusDefinition

        db.session.add(BillingConfig(company_name="Test", street="S", zip_code="1", city="C"))
        period = BillingPricePeriod(id=7, name="Dessau ab August 2026",
                                    valid_from=date(2026, 1, 1), valid_to=None)
        db.session.add(period)
        db.session.flush()
        status_prices = {
            "Schüler": Decimal("35.00"),
            "Schüler Ek 1": Decimal("120.00"),
            "Schüler Ek 2": Decimal("180.00"),
            "Schüler Ergänz 4": Decimal("180.00"),
            "Schüler GK 6": Decimal("180.00"),
            "Lehrer": Decimal("180.00"),
            "Schueler-Aff-1": Decimal("120.00"),
            "Schueler-Aff-2": Decimal("180.00"),
            "Aff-Lehrer": Decimal("180.00"),
        }
        for status, price in status_prices.items():
            for height in (1500, 3000, 4000):
                db.session.add(BillingPrice(
                    period_id=period.id, status_code=status, height_m=height,
                    price_eur=price, ku_credit_payout_basis="gross",
                ))
        for code, name, jumps, student_status, sort in _COURSES:
            db.session.add(Course(code=code, name=name, jumps=jumps,
                                  student_status=student_status, is_active=True,
                                  sort_order=sort))
        db.session.flush()
        courses = {c.code: c for c in Course.query.all()}
        for code, price, vat in _COURSE_PRICES:
            db.session.add(CoursePrice(
                period_id=period.id, course_id=courses[code].id,
                price_eur=Decimal(price), vat_rate=Decimal(vat),
            ))
        for order, (code, label) in enumerate((
            ("Schüler", "Schüler"),
            ("Schüler Ek 1", "Schüler Ek 1"),
            ("Schüler Ek 2", "Schüler Ek 2"),
            ("Schüler Ergänz 4", "Schüler Ergänz 4"),
            ("Schüler GK 6", "Schüler GK 6"),
            ("Lehrer", "Lehrer"),
            ("Schueler-Aff-1", "AFF-Schüler (1 Lehrer)"),
            ("Schueler-Aff-2", "AFF-Schüler (2 Lehrer)"),
            ("Aff-Lehrer", "Aff-Lehrer"),
        ), start=10):
            db.session.add(StatusDefinition(
                code=code, label=label, sort_order=order,
                vat_rate=Decimal("0.00"), is_active=True,
                valid_from=datetime(2020, 1, 1),
            ))
        from app.models.person import Person

        student = Person(first_name="Klara", last_name="Kurs", phone="1",
                         weight_kg=80, is_student=True)
        aff_student = Person(first_name="Ava", last_name="Aff", phone="1",
                             weight_kg=80, is_aff_student=True)
        db.session.add_all([student, aff_student])
        db.session.commit()
        app.config["TEST_STUDENT_ID"] = student.id
        app.config["TEST_AFF_STUDENT_ID"] = aff_student.id
        app.config["TEST_PERIOD_ID"] = period.id
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


def _client(app):
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["is_admin"] = True
        sess["active_pricing_model_id"] = app.config["TEST_PERIOD_ID"]
    return client


def _invoice(app, person_id, code, *, stage="final", deleted=False):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem

    with app.app_context():
        inv = Invoice(person_id=person_id, stage=stage, is_deleted=deleted,
                      seq_number=None, invoice_year=None,
                      total_amount=Decimal("290.00"),
                      created_at=datetime(2026, 1, 1))
        db.session.add(inv)
        db.session.flush()
        db.session.add(InvoiceItem(
            invoice_id=inv.id, amount=Decimal("290.00"), vat_rate=Decimal("0.00"),
            net_amount=Decimal("290.00"), vat_amount=Decimal("0.00"),
            description="Kurs", item_source="manual", quantity=Decimal("1"),
            unit_price_gross=Decimal("290.00"), manual_position_code=code,
        ))
        db.session.commit()
        return inv.id


def _entry(app, person_id, status_code):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry

    token = uuid.uuid4().hex[:8]
    with app.app_context():
        field = Flugplatz(name=f"P-{token}", color="#123456", active=True)
        aircraft = Aircraft(type="Test", registration=f"D-{token}", seats=2, active=True)
        db.session.add_all([field, aircraft])
        db.session.flush()
        load = Load(load_number=1, status="open", height_m=3000,
                    airfield=field, aircraft=aircraft, pricing_model_id=7,
                    actual_time=datetime(2026, 1, 1, 10, 0))
        db.session.add(load)
        db.session.flush()
        entry = LoadEntry(load_id=load.id, person_id=person_id, seat=1,
                          status_code=status_code, height_m=3000)
        db.session.add(entry)
        db.session.commit()
        return load.id, entry.id


def _status_codes(client, person_id, *, saved_status=None):
    url = f"/loads/api/status/list?slot=student&person_id={person_id}"
    if saved_status:
        url += f"&saved_status={saved_status}"
    response = client.get(url)
    assert response.status_code == 200
    return {row["code"] for row in response.get_json()}


def _quota(client, person_id):
    response = client.get(f"/loads/api/course/quota?person_id={person_id}")
    assert response.status_code == 200
    return response.get_json()



def _load(app, *, seats=2, height=3000):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load

    token = uuid.uuid4().hex[:8]
    with app.app_context():
        field = Flugplatz(name=f"L-{token}", color="#123456", active=True)
        aircraft = Aircraft(type="Test", registration=f"D-L{token}", seats=seats,
                            active=True)
        db.session.add_all([field, aircraft])
        db.session.flush()
        load = Load(load_number=1, status="open", height_m=height,
                    airfield=field, aircraft=aircraft, pricing_model_id=7,
                    actual_time=datetime(2026, 1, 1, 10, 0))
        db.session.add(load)
        db.session.commit()
        return load.id


def _save_data(seats, *, confirm_seats=(), height="3000", load_height="3000"):
    data = {
        "height_m": load_height,
        "fuel_required": "0",
        "actual_date": "2026-01-01",
        "actual_time_hm": "10:00",
        "extra_seats_ui": "0",
    }
    for seat, (person_id, status) in seats.items():
        data[f"seat_{seat}_person"] = str(person_id)
        data[f"seat_{seat}_status_code"] = status
        data[f"seat_{seat}_height_m"] = height
    for seat in confirm_seats:
        data[f"seat_{seat}_student_confirm"] = "1"
    return data


def _flashes(client):
    with client.session_transaction() as sess:
        return [message for _category, message in sess.get("_flashes", [])]


def _entries(app, load_id):
    from app.models.load_entry import LoadEntry

    with app.app_context():
        return LoadEntry.query.filter_by(load_id=load_id).all()


def _validate(app, existing, desired):
    from app.services.jump_balance import validate_course_quota_for_save

    with app.app_context():
        return validate_course_quota_for_save(existing, desired)



# ---------------------------------------------------------------------------
# Dropdown-Filterung (Status-API)
# ---------------------------------------------------------------------------
def test_no_invoice_offers_only_schueler(app):
    client = _client(app)
    pid = app.config["TEST_STUDENT_ID"]
    codes = _status_codes(client, pid)
    assert "Schüler" in codes
    for status in ("Schüler Ek 1", "Schüler Ek 2", "Schüler Ergänz 4", "Schüler GK 6"):
        assert status not in codes
    assert _quota(client, pid)["has_any_course"] is False


def test_ek1_with_remaining_offers_only_ek1(app):
    client = _client(app)
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek1")
    codes = _status_codes(client, pid)
    assert "Schüler Ek 1" in codes
    assert "Schüler" not in codes
    assert "Schüler Ek 2" not in codes


def test_ek2_with_two_open_offers_only_ek2(app):
    client = _client(app)
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    codes = _status_codes(client, pid)
    assert "Schüler Ek 2" in codes
    assert "Schüler" not in codes


def test_ek2_with_one_open_offers_only_ek2(app):
    client = _client(app)
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    _entry(app, pid, "Schüler Ek 2")
    codes = _status_codes(client, pid)
    assert "Schüler Ek 2" in codes
    assert "Schüler" not in codes


def test_ek2_consumed_offers_schueler(app):
    client = _client(app)
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    _entry(app, pid, "Schüler Ek 2")
    _entry(app, pid, "Schüler Ek 2")
    codes = _status_codes(client, pid)
    assert "Schüler" in codes
    assert "Schüler Ek 2" not in codes


def test_gk6_with_remaining_offers_gk6(app):
    client = _client(app)
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_gk")
    codes = _status_codes(client, pid)
    assert "Schüler GK 6" in codes
    assert "Schüler" not in codes


def test_ergaenz_with_remaining_offers_ergaenz(app):
    client = _client(app)
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ergaenz")
    codes = _status_codes(client, pid)
    assert "Schüler Ergänz 4" in codes
    assert "Schüler" not in codes


def test_ek2_and_ergaenz_offer_both_open_statuses(app):
    client = _client(app)
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    _invoice(app, pid, "course_ergaenz")
    codes = _status_codes(client, pid)
    assert "Schüler Ek 2" in codes
    assert "Schüler Ergänz 4" in codes
    assert "Schüler" not in codes


def test_deposit_only_offers_schueler(app):
    client = _client(app)
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2_deposit")
    codes = _status_codes(client, pid)
    assert "Schüler" in codes
    assert "Schüler Ek 2" not in codes


def test_saved_last_course_status_remains_available(app):
    client = _client(app)
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    _entry(app, pid, "Schüler Ek 2")
    _entry(app, pid, "Schüler Ek 2")
    normal = _status_codes(client, pid)
    assert "Schüler Ek 2" not in normal
    assert "Schüler Ek 2" in _status_codes(client, pid, saved_status="Schüler Ek 2")


def test_saved_schueler_remains_available_while_course_open(app):
    client = _client(app)
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    normal = _status_codes(client, pid)
    assert "Schüler" not in normal
    assert "Schüler" in _status_codes(client, pid, saved_status="Schüler")


def test_course_quota_api_reports_open_and_exhausted(app):
    client = _client(app)
    pid = app.config["TEST_STUDENT_ID"]
    empty = _quota(client, pid)
    assert empty["has_any_course"] is False
    assert empty["all_exhausted"] is False
    _invoice(app, pid, "course_ek2")
    open_quota = _quota(client, pid)
    assert open_quota["has_any_course"] is True
    assert open_quota["all_exhausted"] is False
    assert "course_ek2" in open_quota["open_codes"]
    ek2 = next(q for q in open_quota["quotas"] if q["code"] == "course_ek2")
    assert ek2["entitlement"] == 2 and ek2["consumed"] == 0
    _entry(app, pid, "Schüler Ek 2")
    _entry(app, pid, "Schüler Ek 2")
    exhausted = _quota(client, pid)
    assert exhausted["all_exhausted"] is True
    assert exhausted["open_codes"] == []


def test_aff_statuses_remain_available(app):
    client = _client(app)
    codes = _status_codes(client, app.config["TEST_AFF_STUDENT_ID"])
    assert "Schueler-Aff-1" in codes
    assert "Schueler-Aff-2" in codes



# ---------------------------------------------------------------------------
# Serverseitige Speichervalidierung
# ---------------------------------------------------------------------------
def test_validation_blocks_new_schueler_while_course_open(app):
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    message = _validate(app, [], [(1, pid, "Schüler")])
    assert message and "offene Ausbildungskurs-Sprünge" in message


def test_validation_allows_schueler_when_all_courses_exhausted(app):
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    _entry(app, pid, "Schüler Ek 2")
    _entry(app, pid, "Schüler Ek 2")
    assert _validate(app, [], [(1, pid, "Schüler")]) is None


def test_validation_keeps_existing_schueler_with_open_course(app):
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    existing = [(1, pid, "Schüler")]
    assert _validate(app, existing, existing) is None


def test_validation_allows_last_course_jump_and_blocks_extra(app):
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    _entry(app, pid, "Schüler Ek 2")
    existing = [(1, pid, "Schüler Ek 2")]
    assert _validate(app, existing, [(1, pid, "Schüler Ek 2")]) is None
    assert _validate(app, existing, [(1, pid, "Schüler Ek 2"), (2, pid, "Schüler Ek 2")]) is None
    message = _validate(
        app, existing,
        [(1, pid, "Schüler Ek 2"), (2, pid, "Schüler Ek 2"), (3, pid, "Schüler Ek 2")],
    )
    assert message and "bereits verbraucht" in message


def test_validation_deletion_and_exhausted_status_change_allowed(app):
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    _entry(app, pid, "Schüler Ek 2")
    _entry(app, pid, "Schüler Ek 2")
    existing = [(1, pid, "Schüler Ek 2"), (2, pid, "Schüler Ek 2")]
    assert _validate(app, existing, [(1, pid, "Schüler Ek 2")]) is None
    # Alle gebuchten Kurse verbraucht: normaler Schülerstatus ist wieder frei.
    assert _validate(
        app, existing, [(1, pid, "Schüler Ek 2"), (2, pid, "Schüler")]
    ) is None


def test_validation_blocks_status_change_to_schueler_while_open(app):
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    _entry(app, pid, "Schüler Ek 2")
    existing = [(1, pid, "Schüler Ek 2")]
    message = _validate(app, existing, [(1, pid, "Schüler")])
    assert message and "offene Ausbildungskurs-Sprünge" in message


def test_validation_no_double_count_for_unchanged_entries(app):
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    _entry(app, pid, "Schüler Ek 2")
    _entry(app, pid, "Schüler Ek 2")
    existing = [(1, pid, "Schüler Ek 2"), (2, pid, "Schüler Ek 2")]
    assert _validate(app, existing, existing) is None


# ---------------------------------------------------------------------------
# Warnung ohne Ausbildungskurs + Route/Manipulation
# ---------------------------------------------------------------------------
def test_route_warns_without_course_and_cancels(app):
    from app.services.jump_balance import CLASSIC_WARNING_NO_COURSE

    pid = app.config["TEST_STUDENT_ID"]
    load_id = _load(app)
    client = _client(app)
    response = client.post(
        f"/loads/{load_id}/save",
        data=_save_data({1: (pid, "Schüler")}),
    )
    assert response.status_code == 302
    messages = _flashes(client)
    assert messages.count(CLASSIC_WARNING_NO_COURSE) == 1
    assert _entries(app, load_id) == []


def test_route_saves_schueler_after_confirmation_without_course(app):
    pid = app.config["TEST_STUDENT_ID"]
    load_id = _load(app)
    client = _client(app)
    response = client.post(
        f"/loads/{load_id}/save",
        data=_save_data({1: (pid, "Schüler")}, confirm_seats=(1,)),
    )
    assert response.status_code == 302
    messages = _flashes(client)
    assert any("Load gespeichert" in message for message in messages), messages
    entries = _entries(app, load_id)
    assert len(entries) == 1
    assert entries[0].status_code == "Schüler"


def test_route_blocks_manipulated_schueler_while_course_open(app):
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    load_id = _load(app)
    client = _client(app)
    response = client.post(
        f"/loads/{load_id}/save",
        data=_save_data({1: (pid, "Schüler")}, confirm_seats=(1,)),
    )
    assert response.status_code == 302
    messages = _flashes(client)
    assert any("offene Ausbildungskurs-Sprünge" in message for message in messages), messages
    assert _entries(app, load_id) == []


def test_route_existing_schueler_without_course_no_warning(app):
    from app import db
    from app.models.load_entry import LoadEntry

    pid = app.config["TEST_STUDENT_ID"]
    load_id = _load(app)
    with app.app_context():
        db.session.add(LoadEntry(load_id=load_id, person_id=pid, seat=1,
                                 status_code="Schüler", height_m=3000))
        db.session.commit()
    client = _client(app)
    response = client.post(
        f"/loads/{load_id}/save",
        data=_save_data({1: (pid, "Schüler")}, height="4000", load_height="4000"),
    )
    assert response.status_code == 302
    messages = _flashes(client)
    assert any("Load gespeichert" in message for message in messages), messages
    entries = _entries(app, load_id)
    assert len(entries) == 1
    assert entries[0].height_m == 4000


def test_route_last_course_jump_stays_editable_after_quota_exhausted(app):
    from app import db
    from app.models.load_entry import LoadEntry

    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    _entry(app, pid, "Schüler Ek 2")
    load_id = _load(app)
    with app.app_context():
        db.session.add(LoadEntry(load_id=load_id, person_id=pid, seat=1,
                                 status_code="Schüler Ek 2", height_m=3000))
        db.session.commit()
    client = _client(app)
    response = client.post(
        f"/loads/{load_id}/save",
        data=_save_data({1: (pid, "Schüler Ek 2")}),
    )
    assert response.status_code == 302
    messages = _flashes(client)
    assert any("Load gespeichert" in message for message in messages), messages
    entries = _entries(app, load_id)
    assert len(entries) == 1
    assert entries[0].status_code == "Schüler Ek 2"


def test_editor_exposes_saved_status_and_student_confirmation(app):
    from app import db
    from app.models.load_entry import LoadEntry

    pid = app.config["TEST_STUDENT_ID"]
    load_id = _load(app)
    with app.app_context():
        db.session.add(LoadEntry(load_id=load_id, person_id=pid, seat=1,
                                 status_code="Schüler", height_m=3000))
        db.session.commit()
    html = _client(app).get(f"/loads/{load_id}/edit").get_data(as_text=True)
    assert 'data-saved-status="Schüler"' in html
    assert 'id="seat_1_student_confirm"' in html


# ---------------------------------------------------------------------------
# nz-Höhen, Matrix-Fallback Ergänz4 und Meldungen
# ---------------------------------------------------------------------------
_CANOPY = {
    "canopy_rent_verein_eur": "15,00", "canopy_rent_verein_max_count": "3",
    "canopy_rent_verein_vat_rate": "7,00",
    "canopy_rent_partner_verein_eur": "15,00",
    "canopy_rent_partner_verein_max_count": "3",
    "canopy_rent_partner_verein_vat_rate": "7,00",
    "canopy_rent_gast_eur": "20,00", "canopy_rent_gast_max_count": "3",
    "canopy_rent_gast_vat_rate": "7,00",
    "canopy_rent_tandemmaster_eur": "25,00",
    "canopy_rent_tandemmaster_max_count": "50",
    "canopy_rent_tandemmaster_vat_rate": "19,00",
    "orga_fee_eur": "00,00",
}


def _delete_ergaenz_status_and_prices(app):
    from app import db
    from app.models.billing_config import BillingPrice
    from app.models.status_definition import StatusDefinition

    with app.app_context():
        StatusDefinition.query.filter_by(code="Schüler Ergänz 4").delete()
        BillingPrice.query.filter_by(status_code="Schüler Ergänz 4").delete()
        db.session.commit()


def _delete_price(app, status_code, height_m):
    from app import db
    from app.models.billing_config import BillingPrice

    with app.app_context():
        BillingPrice.query.filter_by(
            period_id=7, status_code=status_code, height_m=int(height_m)
        ).delete()
        db.session.commit()


def test_pricing_matrix_shows_ergaenz_even_without_status_definition(app):
    _delete_ergaenz_status_and_prices(app)
    html = _client(app).get("/pricing/?period_id=7").get_data(as_text=True)
    assert "Schüler Ergänz 4" in html


def test_pricing_matrix_can_create_ergaenz_price_and_nz(app):
    from app import db
    from app.constants import get_valid_heights
    from app.models.billing_config import BillingPrice
    from app.models.status_definition import StatusDefinition

    _delete_ergaenz_status_and_prices(app)
    payload = {
        "period_id": "7",
        "status_code": ["Schüler Ergänz 4"],
        "vat_Schüler Ergänz 4": "0.00",
        **_CANOPY,
    }
    for height in get_valid_heights():
        payload[f"price_Schüler Ergänz 4_{height}"] = (
            "0,00" if int(height) == 1500 else "nz"
        )
    response = _client(app).post("/pricing/save", data=payload)
    assert response.status_code == 302
    with app.app_context():
        status = StatusDefinition.query.filter_by(code="Schüler Ergänz 4").one()
        assert status.is_active is True
        price = BillingPrice.query.filter_by(
            period_id=7, status_code="Schüler Ergänz 4", height_m=1500
        ).one()
        assert price.price_eur == Decimal("0.00")
        assert BillingPrice.query.filter_by(
            period_id=7, status_code="Schüler Ergänz 4", height_m=4000
        ).first() is None
        assert BillingPrice.query.filter_by(
            period_id=7, status_code="Schüler Ek 2", height_m=3000
        ).first() is not None



def test_ek2_valid_height_is_saved_with_assigned_period(app):
    from app import db
    from app.models.load import Load

    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    load_id = _load(app, height=1500)
    client = _client(app)
    response = client.post(
        f"/loads/{load_id}/save",
        data=_save_data({1: (pid, "Schüler Ek 2")}, height="1500", load_height="1500"),
    )
    assert response.status_code == 302
    messages = _flashes(client)
    assert any("Load gespeichert" in message for message in messages), messages
    with app.app_context():
        assert db.session.get(Load, load_id).pricing_model_id == 7


def test_ek2_nz_height_is_rejected_with_status_and_height(app):
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    _delete_price(app, "Schüler Ek 2", 4000)
    load_id = _load(app, height=4000)
    client = _client(app)
    response = client.post(
        f"/loads/{load_id}/save",
        data=_save_data({1: (pid, "Schüler Ek 2")}, height="4000", load_height="4000"),
    )
    assert response.status_code == 302
    messages = _flashes(client)
    assert any(
        "Schüler Ek 2: Absprunghöhe 4000 m" in message for message in messages
    ), messages
    assert _entries(app, load_id) == []


def test_existing_entry_at_nz_height_stays_editable(app):
    from app import db
    from app.models.load_entry import LoadEntry

    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    _delete_price(app, "Schüler Ek 2", 4000)
    load_id = _load(app, height=4000)
    with app.app_context():
        db.session.add(LoadEntry(
            load_id=load_id, person_id=pid, seat=1,
            status_code="Schüler Ek 2", height_m=4000,
        ))
        db.session.commit()
    client = _client(app)
    response = client.post(
        f"/loads/{load_id}/save",
        data=_save_data({1: (pid, "Schüler Ek 2")}, height="4000", load_height="4000"),
    )
    assert response.status_code == 302
    messages = _flashes(client)
    assert any("Load gespeichert" in message for message in messages), messages


def test_changing_existing_entry_to_nz_height_is_rejected(app):
    from app import db
    from app.models.load_entry import LoadEntry

    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    _delete_price(app, "Schüler Ek 2", 4000)
    load_id = _load(app, height=1500)
    with app.app_context():
        entry = LoadEntry(load_id=load_id, person_id=pid, seat=1,
                          status_code="Schüler Ek 2", height_m=1500)
        db.session.add(entry)
        db.session.commit()
    client = _client(app)
    response = client.post(
        f"/loads/{load_id}/save",
        data=_save_data({1: (pid, "Schüler Ek 2")}, height="4000", load_height="4000"),
    )
    assert response.status_code == 302
    messages = _flashes(client)
    assert any("Absprunghöhe 4000 m" in message for message in messages), messages
    with app.app_context():
        assert LoadEntry.query.filter_by(load_id=load_id).one().height_m == 1500



def test_missing_height_message_is_distinct(app):
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    client = _client(app)
    load_id = _load(app, height=1500)
    data = _save_data({1: (pid, "Schüler Ek 2")}, height="1500", load_height="1500")
    data.pop("seat_1_height_m")
    response = client.post(f"/loads/{load_id}/save", data=data)
    assert response.status_code == 302
    assert any("Absprunghöhe fehlt" in message for message in _flashes(client))
    assert _entries(app, load_id) == []


def test_missing_matrix_configuration_is_reported(app):
    from app import db
    from app.models.billing_config import BillingPrice

    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    with app.app_context():
        BillingPrice.query.filter_by(
            period_id=7, status_code="Schüler Ek 2"
        ).delete()
        db.session.commit()
    load_id = _load(app, height=1500)
    client = _client(app)
    response = client.post(
        f"/loads/{load_id}/save",
        data=_save_data({1: (pid, "Schüler Ek 2")}, height="1500", load_height="1500"),
    )
    assert response.status_code == 302
    messages = _flashes(client)
    assert any("Höhenkonfiguration" in message for message in messages), messages
    assert _entries(app, load_id) == []


def test_nz_rejection_is_atomic_for_multiple_seats(app):
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    _delete_price(app, "Schüler Ek 2", 4000)
    load_id = _load(app, seats=2, height=4000)
    client = _client(app)
    data = _save_data({
        1: (pid, "Schüler Ek 2"),
        2: (pid, "Schüler Ek 2"),
    }, height="4000", load_height="4000")
    data["seat_1_height_m"] = "1500"
    response = client.post(f"/loads/{load_id}/save", data=data)
    assert response.status_code == 302
    assert _entries(app, load_id) == []


def test_ergaenz_available_with_valid_height_and_open_quota(app):
    from app import db
    from app.models.status_definition import StatusDefinition

    pid = app.config["TEST_STUDENT_ID"]
    with app.app_context():
        StatusDefinition.query.filter_by(code="Schüler Ergänz 4").delete()
        db.session.commit()
    _invoice(app, pid, "course_ergaenz")
    client = _client(app)
    url = (
        f"/loads/api/status/list?slot=student&person_id={pid}"
        "&height_m=3000&pricing_model_id=7"
    )
    codes = {row["code"] for row in client.get(url).get_json()}
    assert "Schüler Ergänz 4" in codes


def test_ergaenz_hidden_at_nz_height(app):
    from app import db
    from app.models.billing_config import BillingPrice
    from app.models.status_definition import StatusDefinition

    pid = app.config["TEST_STUDENT_ID"]
    with app.app_context():
        StatusDefinition.query.filter_by(code="Schüler Ergänz 4").delete()
        BillingPrice.query.filter_by(
            period_id=7, status_code="Schüler Ergänz 4", height_m=4000
        ).delete()
        db.session.commit()
    _invoice(app, pid, "course_ergaenz")
    client = _client(app)
    url = (
        f"/loads/api/status/list?slot=student&person_id={pid}"
        "&height_m=4000&pricing_model_id=7"
    )
    codes = {row["code"] for row in client.get(url).get_json()}
    assert "Schüler Ergänz 4" not in codes


def test_course_quota_api_exposes_height_reason_data(app):
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    _delete_price(app, "Schüler Ek 2", 4000)
    client = _client(app)
    data = client.get(
        f"/loads/api/course/quota?person_id={pid}&height_m=4000&pricing_model_id=7"
    ).get_json()
    ek2 = next(item for item in data["quotas"] if item["code"] == "course_ek2")
    assert ek2["has_invoice"] is True
    assert ek2["remaining"] == 2
    assert ek2["status_label"] == "Schüler Ek 2"
    assert ek2["height_allowed"] is False


def test_saved_nz_status_remains_selectable_for_editing(app):
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    _delete_price(app, "Schüler Ek 2", 4000)
    client = _client(app)
    base = (
        f"/loads/api/status/list?slot=student&person_id={pid}"
        "&height_m=4000&pricing_model_id=7"
    )
    assert "Schüler Ek 2" not in {
        row["code"] for row in client.get(base).get_json()
    }
    saved = (
        base + "&saved_status=Schüler Ek 2"
    )
    assert "Schüler Ek 2" in {
        row["code"] for row in client.get(saved).get_json()
    }


def test_pricing_matrix_keeps_classic_order_with_legacy_sort_order(app):
    import re

    from app import db
    from app.models.status_definition import StatusDefinition

    with app.app_context():
        StatusDefinition.query.filter_by(code="Schüler Ergänz 4").update(
            {"sort_order": 302}
        )
        StatusDefinition.query.filter_by(code="Schueler-Aff-1").update(
            {"sort_order": 100}
        )
        StatusDefinition.query.filter_by(code="Schueler-Aff-2").update(
            {"sort_order": 100}
        )
        db.session.commit()
    html = _client(app).get("/pricing/?period_id=7").get_data(as_text=True)
    codes = re.findall(
        r'<input type="hidden" name="status_code" value="([^"]+)">', html
    )
    target = [
        "Schüler",
        "Schüler Ek 1",
        "Schüler Ek 2",
        "Schüler Ergänz 4",
        "Schüler GK 6",
        "Schueler-Aff-2",
        "Schueler-Aff-1",
    ]
    assert [code for code in codes if code in target] == target


def test_editor_marks_saved_seat_height_only_for_occupied_seat(app):
    import re

    from app import db
    from app.models.load_entry import LoadEntry

    pid = app.config["TEST_STUDENT_ID"]
    load_id = _load(app, height=3000)
    with app.app_context():
        db.session.add(LoadEntry(
            load_id=load_id, person_id=pid, seat=1,
            status_code="Schüler", height_m=1500,
        ))
        db.session.commit()
    html = _client(app).get(f"/loads/{load_id}/edit").get_data(as_text=True)
    saved = re.search(
        r'id="seat_1_height_m"[^>]*data-server-height="([^"]*)"', html, re.S
    )
    empty = re.search(
        r'id="seat_2_height_m"[^>]*data-server-height="([^"]*)"', html, re.S
    )
    assert saved and saved.group(1) == "1500"
    assert empty and empty.group(1) == ""


def test_extra_person_is_persisted_and_shown_after_reload(app):
    from app import db
    from app.models.person import Person

    pid = app.config["TEST_STUDENT_ID"]
    with app.app_context():
        p2 = Person(first_name="Nora", last_name="Neu", phone="1",
                    weight_kg=80, is_student=True)
        p3 = Person(first_name="Oskar", last_name="Extra", phone="1",
                    weight_kg=80, is_student=True)
        db.session.add_all([p2, p3])
        db.session.commit()
        p2_id, p3_id = p2.id, p3.id
    load_id = _load(app, seats=2, height=1500)
    client = _client(app)
    response = client.post(
        f"/loads/{load_id}/save",
        data=_save_data({
            1: (pid, "Schüler"),
            2: (p2_id, "Schüler"),
            3: (p3_id, "Schüler"),
        }, confirm_seats=(1, 2, 3), height="1500", load_height="1500"),
    )
    assert response.status_code == 302
    messages = _flashes(client)
    assert any("Load gespeichert" in message for message in messages), messages
    entries = _entries(app, load_id)
    assert sorted(entry.seat for entry in entries) == [1, 2, 3]
    assert all(entry.height_m == 1500 for entry in entries)
    edit_html = client.get(f"/loads/{load_id}/edit").get_data(as_text=True)
    assert "Nora Neu" in edit_html
    assert "Oskar Extra" in edit_html
    assert 'id="seat_3_height_m"' in edit_html
    split_html = client.get(
        f"/loads/split?edit={load_id}&show=active"
    ).get_data(as_text=True)
    assert "Nora Neu" in split_html
    assert "Oskar Extra" in split_html


def test_load_height_increase_does_not_change_saved_seat_height(app):
    from app import db
    from app.models.load import Load
    from app.models.load_entry import LoadEntry

    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    load_id = _load(app, height=1500)
    with app.app_context():
        db.session.add(LoadEntry(
            load_id=load_id, person_id=pid, seat=1,
            status_code="Schüler Ek 2", height_m=1500,
        ))
        db.session.commit()
    client = _client(app)
    response = client.post(
        f"/loads/{load_id}/save",
        data=_save_data({1: (pid, "Schüler Ek 2")}, height="1500", load_height="4000"),
    )
    assert response.status_code == 302
    messages = _flashes(client)
    assert any("Load gespeichert" in message for message in messages), messages
    with app.app_context():
        assert db.session.get(Load, load_id).height_m == 4000
        assert LoadEntry.query.filter_by(load_id=load_id).one().height_m == 1500


def test_switch_between_loads_keeps_saved_seat_height(app):
    import re

    from app import db
    from app.models.load_entry import LoadEntry

    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek2")
    load_a = _load(app, height=1500)
    load_b = _load(app, height=1500)
    with app.app_context():
        db.session.add_all([
            LoadEntry(load_id=load_a, person_id=pid, seat=1,
                      status_code="Schüler Ek 2", height_m=1500),
            LoadEntry(load_id=load_b, person_id=pid, seat=1,
                      status_code="Schüler Ek 2", height_m=1500),
        ])
        db.session.commit()
    client = _client(app)
    response = client.post(
        f"/loads/{load_b}/save",
        data=_save_data({1: (pid, "Schüler Ek 2")}, height="4000", load_height="4000"),
    )
    assert response.status_code == 302
    messages = _flashes(client)
    assert any("Load gespeichert" in message for message in messages), messages

    # Load-Wechsel simulieren: anderer Load, danach zurück.
    client.get(f"/loads/{load_a}/edit")
    html = client.get(f"/loads/{load_b}/edit").get_data(as_text=True)
    with app.app_context():
        assert LoadEntry.query.filter_by(load_id=load_b).one().height_m == 4000
    block = re.search(
        r'id="seat_1_height_m".*?</select>', html, re.S
    )
    assert block and '<option value="4000" selected>' in block.group(0)


@pytest.mark.parametrize(
    ("course_code", "status_code"),
    [
        ("course_ek1", "Schüler Ek 1"),
        ("course_ek2", "Schüler Ek 2"),
        ("course_ergaenz", "Schüler Ergänz 4"),
        ("course_gk", "Schüler GK 6"),
    ],
)
def test_phase8_quota_api_recommends_each_open_classic_course(app, course_code, status_code):
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, course_code)
    data = _quota(_client(app), pid)
    assert data["preselection_candidates"] == [status_code]


def test_phase8_quota_api_keeps_multiple_classic_candidates(app):
    pid = app.config["TEST_STUDENT_ID"]
    _invoice(app, pid, "course_ek1")
    _invoice(app, pid, "course_ek2")
    data = _quota(_client(app), pid)
    assert set(data["preselection_candidates"]) == {"Schüler Ek 1", "Schüler Ek 2"}
    assert "Schüler" not in data["preselection_candidates"]


def test_phase8_quota_api_recommends_schueler_without_open_classic_course(app):
    pid = app.config["TEST_STUDENT_ID"]
    client = _client(app)
    assert _quota(client, pid)["preselection_candidates"] == ["Schüler"]
    _invoice(app, pid, "course_ek1")
    _entry(app, pid, "Schüler Ek 1")
    assert _quota(client, pid)["preselection_candidates"] == ["Schüler"]


def test_phase8_mixed_quota_apis_keep_classic_and_aff_candidates(app):
    from app import db
    from app.models.person import Person

    pid = app.config["TEST_STUDENT_ID"]
    with app.app_context():
        person = db.session.get(Person, pid)
        person.is_aff_student = True
        db.session.commit()
    _invoice(app, pid, "course_ek2")
    _invoice(app, pid, "course_aff")
    client = _client(app)

    classic = _quota(client, pid)
    aff = client.get(f"/loads/api/aff/quota?person_id={pid}").get_json()
    assert classic["preselection_candidates"] == ["Schüler Ek 2"]
    assert aff["next_regular_status"] == "Schueler-Aff-2"
    assert aff["phase2_remaining"] == 3


def _phase8_person(app, last_name, *, first_name="Phase8", student=True, aff=False):
    from app import db
    from app.models.person import Person

    with app.app_context():
        person = Person(
            first_name=first_name,
            last_name=last_name,
            phone="1",
            weight_kg=80,
            is_student=student,
            is_aff_student=aff,
            liability_waiver_date=date.today(),
        )
        db.session.add(person)
        db.session.commit()
        return person.id


def _phase8_search(client, status=None, *, q="Phase8", height=3000, period=7):
    query = {"q": q}
    if status is not None:
        query["status_code"] = status
    if height is not None:
        query["height_m"] = height
    if period is not None:
        query["pricing_model_id"] = period
    response = client.get("/loads/api/person/search", query_string=query)
    assert response.status_code == 200
    return response.get_json()


@pytest.mark.parametrize(
    ("course_code", "status_code", "jumps"),
    [
        ("course_ek1", "Schüler Ek 1", 1),
        ("course_ek2", "Schüler Ek 2", 2),
        ("course_ergaenz", "Schüler Ergänz 4", 4),
        ("course_gk", "Schüler GK 6", 6),
    ],
)
def test_phase8_person_search_filters_each_classic_course(
    app, course_code, status_code, jumps
):
    eligible = _phase8_person(app, f"Eligible {course_code}")
    missing = _phase8_person(app, f"Missing {course_code}")
    exhausted = _phase8_person(app, f"Exhausted {course_code}")
    _invoice(app, eligible, course_code)
    _invoice(app, exhausted, course_code)
    for _ in range(jumps):
        _entry(app, exhausted, status_code)

    rows = _phase8_search(_client(app), status_code)
    ids = {row["id"] for row in rows}
    assert eligible in ids
    assert missing not in ids
    assert exhausted not in ids


@pytest.mark.parametrize(
    ("stage", "course_code", "status_code"),
    [
        ("draft", "course_ek2", "Schüler Ek 2"),
        ("final", "course_ek2_deposit", "Schüler Ek 2"),
        ("final", "course_gk_deposit", "Schüler GK 6"),
    ],
)
def test_phase8_person_search_rejects_draft_and_deposit(
    app, stage, course_code, status_code
):
    pid = _phase8_person(app, f"No entitlement {stage} {course_code}")
    _invoice(app, pid, course_code, stage=stage)
    rows = _phase8_search(_client(app), status_code)
    assert pid not in {row["id"] for row in rows}


def test_phase8_person_search_applies_height_matrix(app):
    pid = _phase8_person(app, "Height eligible")
    _invoice(app, pid, "course_gk")
    client = _client(app)
    assert pid in {row["id"] for row in _phase8_search(client, "Schüler GK 6", height=3000)}
    _delete_price(app, "Schüler GK 6", 4000)
    assert pid not in {row["id"] for row in _phase8_search(client, "Schüler GK 6", height=4000)}


def test_phase8_person_search_preserves_general_normal_and_aff_searches(app):
    pid = _phase8_person(app, "Unfiltered person")
    client = _client(app)
    general = _phase8_search(client, None, height=None, period=None)
    normal = _phase8_search(client, "Schüler")
    aff = _phase8_search(client, "Schueler-Aff-2")
    assert pid in {row["id"] for row in general}
    assert pid in {row["id"] for row in normal}
    assert pid in {row["id"] for row in aff}


def test_phase8_person_search_filters_before_result_limit(app):
    from app import db
    from app.models.person import Person

    with app.app_context():
        people = [
            Person(
                first_name="Limit",
                last_name=f"A{index:03d}",
                phone="1",
                weight_kg=80,
                is_student=True,
                liability_waiver_date=date.today(),
            )
            for index in range(200)
        ]
        eligible = Person(
            first_name="Limit",
            last_name="Z999",
            phone="1",
            weight_kg=80,
            is_student=True,
            liability_waiver_date=date.today(),
        )
        people.append(eligible)
        db.session.add_all(people)
        db.session.commit()
        eligible_id = eligible.id
    _invoice(app, eligible_id, "course_gk")
    client = _client(app)

    unfiltered = _phase8_search(client, None, q="Limit", height=None, period=None)
    filtered = _phase8_search(client, "Schüler GK 6", q="Limit")
    assert eligible_id not in {row["id"] for row in unfiltered}
    assert eligible_id in {row["id"] for row in filtered}


def test_person_search_performance_measurement(app, monkeypatch):
    """Misst HTTP-, Quota-, Matrix- und SELECT-Aufrufe mit isolierten Fixtures."""
    import importlib
    from sqlalchemy import event
    from app import db
    import app.services.jump_balance as jump_balance

    load_routes = importlib.import_module("app.routes.load")
    eligible_ids = [_phase8_person(app, f"Perf {index}") for index in range(3)]
    for person_id in eligible_ids:
        _invoice(app, person_id, "course_gk")

    quota_calls = 0
    matrix_calls = 0
    select_statements = []
    original_get_quotas = jump_balance.get_course_quotas
    original_matrix_check = load_routes._matrix_status_height_allowed

    def counting_get_quotas(person_id):
        nonlocal quota_calls
        quota_calls += 1
        return original_get_quotas(person_id)

    def counting_matrix_check(*args, **kwargs):
        nonlocal matrix_calls
        matrix_calls += 1
        return original_matrix_check(*args, **kwargs)

    def count_select(_conn, _cursor, statement, _parameters, _context, _executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            select_statements.append(statement)

    monkeypatch.setattr(jump_balance, "get_course_quotas", counting_get_quotas)
    monkeypatch.setattr(load_routes, "_matrix_status_height_allowed", counting_matrix_check)
    with app.app_context():
        event.listen(db.engine, "before_cursor_execute", count_select)
        try:
            rows = _phase8_search(_client(app), "Schüler GK 6", q="Perf", height=3000)
        finally:
            event.remove(db.engine, "before_cursor_execute", count_select)

    assert {row["id"] for row in rows} == set(eligible_ids)
    assert quota_calls == len(eligible_ids)
    assert matrix_calls == 1
    print(
        "PERSON_SEARCH_MEASUREMENT "
        f"http_requests=1 quota_calls={quota_calls} "
        f"matrix_calls={matrix_calls} select_statements={len(select_statements)}"
    )
