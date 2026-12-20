"""Phase 7 – AFF-Kontingente, Wiederholungssprünge und AFF-Preise (isolierte Test-DB)."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest

from app.services.neutral_install_seed import _COURSES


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
        from app.models.course import Course
        from app.models.status_definition import StatusDefinition

        db.session.add(BillingConfig(company_name="Test", street="S", zip_code="1", city="C"))
        period = BillingPricePeriod(id=7, name="Dessau ab August 2026",
                                    valid_from=date(2026, 1, 1), valid_to=None)
        db.session.add(period)
        db.session.flush()
        for status in ("Schueler-Aff-1", "Schueler-Aff-2", "Aff-Lehrer"):
            price = Decimal("120.00") if status == "Schueler-Aff-1" else Decimal("180.00")
            for height in (3000, 4000):
                db.session.add(BillingPrice(
                    period_id=period.id, status_code=status, height_m=height,
                    price_eur=price, ku_credit_payout_basis="gross",
                ))
        for code, name, jumps, status, sort in _COURSES:
            db.session.add(Course(code=code, name=name, jumps=jumps,
                                  student_status=status, is_active=True, sort_order=sort))
        for code, label, order in (
            ("Aff-Lehrer", "Aff-Lehrer", 10),
            ("Schueler-Aff-1", "AFF-Schüler (1 Lehrer)", 20),
            ("Schueler-Aff-2", "AFF-Schüler (2 Lehrer)", 30),
        ):
            db.session.add(StatusDefinition(
                code=code, label=label, sort_order=order, vat_rate=Decimal("0.00"),
                is_active=True, valid_from=datetime(2020, 1, 1),
            ))
        db.session.commit()
        app.config["TEST_PERIOD_ID"] = period.id
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


def _client(app):
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["is_admin"] = True
    return client


def _person(app, first="Ava", last="Aff", *, aff_student=False, aff_teacher=False):
    from app import db
    from app.models.person import Person

    with app.app_context():
        p = Person(first_name=first, last_name=last, phone="1", weight_kg=80,
                   is_aff_student=aff_student, is_aff_teacher=aff_teacher)
        db.session.add(p)
        db.session.commit()
        return p.id


def _aff_invoice(app, person_id, *, stage="final", deleted=False, code="course_aff"):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem

    with app.app_context():
        inv = Invoice(person_id=person_id, stage=stage, is_deleted=deleted,
                      seq_number=None, invoice_year=None, total_amount=Decimal("1600.00"),
                      created_at=datetime(2026, 1, 1))
        db.session.add(inv)
        db.session.flush()
        db.session.add(InvoiceItem(
            invoice_id=inv.id, amount=Decimal("1600.00"), vat_rate=Decimal("0.00"),
            net_amount=Decimal("1600.00"), vat_amount=Decimal("0.00"),
            description="AFF-Kurs", item_source="manual", quantity=Decimal("1"),
            unit_price_gross=Decimal("1600.00"), manual_position_code=code,
        ))
        db.session.commit()
        return inv.id


def _entry(app, person_id, status_code, *, is_aff_repeat=False, is_aff_single=False,
           load_status="open"):
    import uuid

    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry

    token = uuid.uuid4().hex[:8]
    with app.app_context():
        field = Flugplatz(name=f"Platz-{token}", color="#123456", active=True)
        aircraft = Aircraft(type="Test", registration=f"D-{token}", seats=4, active=True)
        db.session.add_all([field, aircraft])
        db.session.flush()
        load = Load(load_number=1, status=load_status, height_m=3000,
                    airfield=field, aircraft=aircraft,
                    actual_time=datetime(2026, 1, 1, 10, 0))
        db.session.add(load)
        db.session.flush()
        entry = LoadEntry(load_id=load.id, person_id=person_id, seat=1,
                          status_code=status_code, height_m=3000,
                          is_aff_repeat=is_aff_repeat,
                          is_aff_single=is_aff_single)
        db.session.add(entry)
        db.session.commit()
        return entry.id


def _quota(app, person_id):
    from app.services.jump_balance import get_aff_quota

    with app.app_context():
        q = get_aff_quota(person_id)
        return {
            "entitlement": q.entitlement,
            "regular_2": q.regular_2,
            "regular_1": q.regular_1,
            "repeat_2": q.repeat_2,
            "repeat_1": q.repeat_1,
            "single_2": q.single_2,
            "single_1": q.single_1,
            "phase2_remaining": q.phase2_remaining,
            "phase1_remaining": q.phase1_remaining,
            "total_remaining": q.total_remaining,
            "completed": q.regular_completed,
        }


def _validate(app, existing, desired):
    from app.services.jump_balance import validate_aff_quota_for_save

    with app.app_context():
        return validate_aff_quota_for_save(existing, desired)


def _warn(app, existing, desired, confirmed=None):
    from app.services.jump_balance import get_aff_repeat_warning_for_save

    with app.app_context():
        return get_aff_repeat_warning_for_save(existing, desired, confirmed or set())



# ---------------------------------------------------------------------------
# Kontingent
# ---------------------------------------------------------------------------
def test_aff_invoice_grants_seven_regular_jumps(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    q = _quota(app, pid)
    assert q["entitlement"] == 7
    assert q["total_remaining"] == 7
    assert q["phase2_remaining"] == 3
    assert q["completed"] is False


def test_draft_deposit_and_deleted_aff_invoice_grant_nothing(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid, stage="draft")
    _aff_invoice(app, pid, code="course_aff_deposit")
    _aff_invoice(app, pid, deleted=True)
    assert _quota(app, pid)["entitlement"] == 0


def test_repeats_do_not_consume_regular_quota(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    _entry(app, pid, "Schueler-Aff-2", is_aff_repeat=True)
    _entry(app, pid, "Schueler-Aff-1", is_aff_repeat=True)
    q = _quota(app, pid)
    assert q["regular_2"] == 0 and q["regular_1"] == 0
    assert q["repeat_2"] == 1 and q["repeat_1"] == 1
    assert q["total_remaining"] == 7


def test_regular_and_repeat_counts_are_separate(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    _entry(app, pid, "Schueler-Aff-2")
    _entry(app, pid, "Schueler-Aff-2", is_aff_repeat=True)
    q = _quota(app, pid)
    assert q["regular_2"] == 1
    assert q["repeat_2"] == 1
    assert q["phase2_remaining"] == 2


def test_status_change_and_deletion_update_counts(app):
    from app import db
    from app.models.load_entry import LoadEntry

    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    entry_id = _entry(app, pid, "Schueler-Aff-2")
    assert _quota(app, pid)["regular_2"] == 1
    with app.app_context():
        db.session.get(LoadEntry, entry_id).status_code = "Schueler-Aff-1"
        db.session.commit()
    q = _quota(app, pid)
    assert q["regular_2"] == 0 and q["regular_1"] == 1
    with app.app_context():
        db.session.delete(db.session.get(LoadEntry, entry_id))
        db.session.commit()
    assert _quota(app, pid)["regular_1"] == 0


# ---------------------------------------------------------------------------
# Speichervalidierung
# ---------------------------------------------------------------------------
def test_three_regular_aff2_allowed_fourth_blocked(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    assert _validate(app, [], [(1, pid, "Schueler-Aff-2", False)]) is None
    _entry(app, pid, "Schueler-Aff-2")
    _entry(app, pid, "Schueler-Aff-2")
    assert _validate(app, [], [(3, pid, "Schueler-Aff-2", False)]) is None
    _entry(app, pid, "Schueler-Aff-2")
    msg = _validate(app, [], [(4, pid, "Schueler-Aff-2", False)])
    assert msg and "AFF-2-Kontingent" in msg


def test_regular_aff1_before_aff2_phase_blocked(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    msg = _validate(app, [], [(1, pid, "Schueler-Aff-1", False)])
    assert msg and "zuerst die drei" in msg


def test_four_regular_aff1_allowed_fifth_blocked(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    for _ in range(3):
        _entry(app, pid, "Schueler-Aff-2")
    assert _validate(app, [], [(1, pid, "Schueler-Aff-1", False)]) is None
    for _ in range(4):
        _entry(app, pid, "Schueler-Aff-1")
    msg = _validate(app, [], [(5, pid, "Schueler-Aff-1", False)])
    assert msg and "AFF-1-Kontingent" in msg


def test_repeat_without_invoice_blocked_and_single_allowed(app):
    pid = _person(app, aff_student=True)
    msg = _validate(app, [], [(1, pid, "Schueler-Aff-2", True, False)])
    assert msg and "AFF-Wiederholung" in msg
    # Einzelner kostenpflichtiger AFF-Sprung ohne Kurs ist zulässig.
    assert _validate(app, [], [(2, pid, "Schueler-Aff-2", False, True)]) is None
    assert _validate(app, [], [(3, pid, "Schueler-Aff-1", False, True)]) is None


def test_warning_without_invoice(app):
    pid = _person(app, aff_student=True)
    msg = _warn(app, [], [(1, pid, "Schueler-Aff-2", True)])
    assert msg == "Kein AFF-Kurs vorhanden. Soll dennoch ein AFF-Sprung eingetragen werden?"


def test_warning_after_regular_quota_completed(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    for _ in range(3):
        _entry(app, pid, "Schueler-Aff-2")
    for _ in range(4):
        _entry(app, pid, "Schueler-Aff-1")
    msg = _warn(app, [], [(1, pid, "Schueler-Aff-2", True)])
    assert msg == "AFF-Kurs abgeschlossen. Soll dennoch ein weiterer AFF-Sprung eingetragen werden?"


def test_warning_suppressed_when_confirmed(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    for _ in range(3):
        _entry(app, pid, "Schueler-Aff-2")
    for _ in range(4):
        _entry(app, pid, "Schueler-Aff-1")
    assert _warn(app, [], [(1, pid, "Schueler-Aff-2", True)], {1}) is None


def test_no_warning_with_invoice_and_remaining_quota(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    _entry(app, pid, "Schueler-Aff-2")
    assert _warn(app, [], [(1, pid, "Schueler-Aff-2", True)]) is None


def test_aff2_repeat_allowed_in_phase2(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    _entry(app, pid, "Schueler-Aff-2")
    assert _validate(app, [], [(2, pid, "Schueler-Aff-2", True)]) is None


def test_aff2_repeat_after_three_regular_allowed(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    for _ in range(3):
        _entry(app, pid, "Schueler-Aff-2")
    assert _validate(app, [], [(4, pid, "Schueler-Aff-2", True)]) is None


def test_aff2_repeat_with_full_quota_allowed(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    for _ in range(3):
        _entry(app, pid, "Schueler-Aff-2")
    for _ in range(4):
        _entry(app, pid, "Schueler-Aff-1")
    assert _validate(app, [], [(1, pid, "Schueler-Aff-2", True)]) is None


def test_aff1_repeat_after_four_regular_allowed(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    for _ in range(3):
        _entry(app, pid, "Schueler-Aff-2")
    for _ in range(4):
        _entry(app, pid, "Schueler-Aff-1")
    assert _validate(app, [], [(1, pid, "Schueler-Aff-1", True)]) is None


def test_aff1_repeat_allowed_before_phase2_completion(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    _entry(app, pid, "Schueler-Aff-2")
    assert _validate(app, [], [(2, pid, "Schueler-Aff-1", True)]) is None


def test_both_repeats_allowed_after_full_consumption(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    for _ in range(3):
        _entry(app, pid, "Schueler-Aff-2")
    for _ in range(4):
        _entry(app, pid, "Schueler-Aff-1")
    assert _validate(
        app,
        [],
        [(1, pid, "Schueler-Aff-1", True), (2, pid, "Schueler-Aff-2", True)],
    ) is None
    q = _quota(app, pid)
    assert q["regular_2"] == 3 and q["regular_1"] == 4
    assert q["repeat_2"] == 0 and q["repeat_1"] == 0
    assert q["total_remaining"] == 0


def test_regular_and_repeat_same_phase_allowed(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    _entry(app, pid, "Schueler-Aff-2")
    assert _validate(
        app, [], [(1, pid, "Schueler-Aff-2", False), (2, pid, "Schueler-Aff-2", True)]
    ) is None


def test_normal_student_status_unaffected_by_aff_validation(app):
    pid = _person(app, aff_student=True)
    assert _validate(app, [], [(1, pid, "Schüler", False)]) is None



# ---------------------------------------------------------------------------
# Preisberechnung
# ---------------------------------------------------------------------------
def _price_for(app, person_id, status_code, *, repeat, height=3000, single=False):
    import uuid

    from app import db
    from app.models.aircraft import Aircraft
    from app.models.billing_config import BillingPrice
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.services.billing_service import BillingService

    token = uuid.uuid4().hex[:8]
    with app.app_context():
        field = Flugplatz(name=f"P-{token}", color="#123456", active=True)
        aircraft = Aircraft(type="Test", registration=f"D-{token}", seats=3, active=True)
        db.session.add_all([field, aircraft])
        db.session.flush()
        load = Load(load_number=1, status="open", height_m=height,
                    airfield=field, aircraft=aircraft, pricing_model_id=7,
                    actual_time=datetime(2026, 1, 1, 10, 0))
        db.session.add(load)
        db.session.flush()
        entry = LoadEntry(load_id=load.id, person_id=person_id, seat=1,
                          status_code=status_code, height_m=height,
                          is_aff_repeat=repeat, is_aff_single=single)
        db.session.add(entry)
        db.session.commit()
        price = BillingService.calculate_price_for_entry(entry)
        calc = BillingService.get_jump_item_calculation(
            entry=entry, ku_active_for_entry=False
        )
        matrix = BillingPrice.query.filter_by(
            period_id=7, status_code=status_code, height_m=height
        ).first()
        return Decimal(str(price)), Decimal(str(calc["gross"])), Decimal(str(matrix.price_eur))


def test_regular_aff_jump_is_priced_zero_and_matrix_unchanged(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    price, gross, matrix = _price_for(app, pid, "Schueler-Aff-2", repeat=False)
    assert price == Decimal("0.00")
    assert gross == Decimal("0.00")
    assert matrix == Decimal("180.00")  # Matrixpreis unverändert


def test_aff_repeat_uses_matrix_price(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    price2, gross2, _ = _price_for(app, pid, "Schueler-Aff-2", repeat=True)
    price1, _, _ = _price_for(app, pid, "Schueler-Aff-1", repeat=True)
    assert price2 == Decimal("180.00")
    assert gross2 == Decimal("180.00")
    assert price1 == Decimal("120.00")


def test_aff_teacher_price_unchanged(app):
    pid = _person(app, aff_teacher=True)
    price, gross, matrix = _price_for(app, pid, "Aff-Lehrer", repeat=False)
    assert price == Decimal("180.00")
    assert gross == Decimal("180.00")
    assert matrix == Decimal("180.00")


# ---------------------------------------------------------------------------
# Load-Editor / Route
# ---------------------------------------------------------------------------
def _route_fixture(app):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.person import Person

    with app.app_context():
        t1 = Person(first_name="Tom", last_name="Eins", phone="1", weight_kg=80,
                    is_aff_teacher=True)
        t2 = Person(first_name="Tom", last_name="Zwei", phone="2", weight_kg=80,
                    is_aff_teacher=True)
        student = Person(first_name="Sina", last_name="Aff", phone="3", weight_kg=80,
                         is_aff_student=True, is_teacher=True)
        field = Flugplatz(name="Aff-Platz", color="#123456", active=True)
        aircraft = Aircraft(type="Test", registration="D-AFF1", seats=3, active=True)
        db.session.add_all([t1, t2, student, field, aircraft])
        db.session.flush()
        load = Load(load_number=1, status="open", height_m=3000,
                    airfield=field, aircraft=aircraft,
                    actual_time=datetime(2026, 1, 1, 10, 0))
        db.session.add(load)
        db.session.commit()
        return load.id, t1.id, t2.id, student.id


def _aff_save_data(t1, t2, student, status="Schueler-Aff-2", repeat=False):
    data = {
        "height_m": "3000",
        "fuel_required": "0",
        "actual_date": "2026-01-01",
        "actual_time_hm": "10:00",
        "extra_seats_ui": "0",
        "seat_1_person": str(t1), "seat_1_status_code": "Aff-Lehrer", "seat_1_height_m": "3000",
        "seat_2_person": str(t2), "seat_2_status_code": "Aff-Lehrer", "seat_2_height_m": "3000",
        "seat_3_person": str(student), "seat_3_status_code": status, "seat_3_height_m": "3000",
    }
    if repeat:
        data["seat_3_is_aff_repeat"] = "1"
    return data


def _flashes(client):
    with client.session_transaction() as sess:
        return [m for _cat, m in sess.get("_flashes", [])]



def test_editor_renders_aff_repeat_checkbox(app):
    load_id, _t1, _t2, _student = _route_fixture(app)
    html = _client(app).get(f"/loads/{load_id}/edit").get_data(as_text=True)
    assert "seat_1_is_aff_repeat" in html
    assert "AFF-Wiederholung (kostenpflichtig)" in html


def test_route_saves_regular_aff_with_invoice(app):
    from app import db
    from app.models.load_entry import LoadEntry

    load_id, t1, t2, student = _route_fixture(app)
    _aff_invoice(app, student)
    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save", data=_aff_save_data(t1, t2, student))
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert any("Load gespeichert" in m for m in msgs), msgs
    with app.app_context():
        e = LoadEntry.query.filter_by(person_id=student).one()
        assert e.status_code == "Schueler-Aff-2"
        assert bool(e.is_aff_repeat) is False


def test_route_saves_repeat_without_consuming_quota(app):
    from app import db
    from app.models.load_entry import LoadEntry

    load_id, t1, t2, student = _route_fixture(app)
    _aff_invoice(app, student)
    _entry(app, student, "Schueler-Aff-2")
    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save",
                       data=_aff_save_data(t1, t2, student, repeat=True))
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert any("Load gespeichert" in m for m in msgs), msgs
    with app.app_context():
        e = LoadEntry.query.filter_by(person_id=student).order_by(
            LoadEntry.id.desc()).first()
        assert bool(e.is_aff_repeat) is True
    q = _quota(app, student)
    assert q["regular_2"] == 1 and q["repeat_2"] == 1
    assert q["total_remaining"] == 6  # Wiederholung verbraucht kein Kontingent


def test_route_warns_aff_without_invoice_and_keeps_no_changes(app):
    from app import db
    from app.models.load_entry import LoadEntry

    load_id, t1, t2, student = _route_fixture(app)
    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save", data=_aff_save_data(t1, t2, student))
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert any("Kein AFF-Kurs vorhanden" in m for m in msgs), msgs
    with app.app_context():
        assert LoadEntry.query.filter_by(load_id=load_id).count() == 0


def test_route_blocks_fourth_regular_aff2(app):
    from app import db
    from app.models.load_entry import LoadEntry

    load_id, t1, t2, student = _route_fixture(app)
    _aff_invoice(app, student)
    for _ in range(3):
        _entry(app, student, "Schueler-Aff-2")
    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save", data=_aff_save_data(t1, t2, student))
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert any("AFF-2-Kontingent" in m for m in msgs), msgs
    with app.app_context():
        assert LoadEntry.query.filter_by(load_id=load_id).count() == 0


def test_route_blocks_aff1_before_phase(app):
    from app import db
    from app.models.load_entry import LoadEntry

    load_id, t1, _t2, student = _route_fixture(app)
    _aff_invoice(app, student)
    _entry(app, student, "Schueler-Aff-2")
    client = _client(app)
    data = _aff_save_data(t1, t1, student, status="Schueler-Aff-1")
    data["seat_2_person"] = ""  # AFF-1 erfordert genau einen AFF-Lehrer
    resp = client.post(f"/loads/{load_id}/save", data=data)
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert any("zuerst die drei" in m for m in msgs), msgs
    with app.app_context():
        assert LoadEntry.query.filter_by(load_id=load_id).count() == 0


def test_route_aff2_requires_two_aff_teachers(app):
    from app import db
    from app.models.load_entry import LoadEntry

    load_id, t1, _t2, student = _route_fixture(app)
    _aff_invoice(app, student)
    data = _aff_save_data(t1, t1, student)  # nur ein (doppelt gesetzter) Lehrer
    data["seat_2_person"] = ""
    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save", data=data)
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert not any("Load gespeichert" in m for m in msgs), msgs
    with app.app_context():
        assert LoadEntry.query.filter_by(load_id=load_id).count() == 0



def test_editor_contains_aff_confirm_field(app):
    load_id, _t1, _t2, _student = _route_fixture(app)
    html = _client(app).get(f"/loads/{load_id}/edit").get_data(as_text=True)
    assert "seat_1_aff_confirm" in html


def test_api_aff_quota_returns_warning_texts(app):
    pid = _person(app, aff_student=True)
    data = _client(app).get(f"/loads/api/aff/quota?person_id={pid}").get_json()
    assert data["has_invoice"] is False
    assert data["warning_no_course"] == (
        "Kein AFF-Kurs vorhanden. Soll dennoch ein AFF-Sprung eingetragen werden?"
    )
    assert data["warning_completed"] == (
        "AFF-Kurs abgeschlossen. Soll dennoch ein weiterer AFF-Sprung eingetragen werden?"
    )


def test_route_repeat_without_invoice_requires_confirmation(app):
    from app import db
    from app.models.load_entry import LoadEntry

    load_id, t1, t2, student = _route_fixture(app)
    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save",
                       data=_aff_save_data(t1, t2, student, repeat=True))
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert any("Kein AFF-Kurs vorhanden" in m for m in msgs), msgs
    with app.app_context():
        assert LoadEntry.query.filter_by(load_id=load_id).count() == 0


def test_route_repeat_without_invoice_saves_as_single_with_confirmation(app):
    from app import db
    from app.models.load_entry import LoadEntry

    load_id, t1, t2, student = _route_fixture(app)
    data = _aff_save_data(t1, t2, student, repeat=True)
    data["seat_3_aff_confirm"] = "1"
    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save", data=data)
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert any("Load gespeichert" in m for m in msgs), msgs
    with app.app_context():
        e = LoadEntry.query.filter_by(person_id=student).one()
        # Ohne Kurs keine Wiederholung: einzelner kostenpflichtiger Sprung.
        assert bool(e.is_aff_repeat) is False
        assert bool(e.is_aff_single) is True


def test_route_repeat_after_three_regular_aff2_allowed(app):
    from app import db
    from app.models.load_entry import LoadEntry

    load_id, t1, t2, student = _route_fixture(app)
    _aff_invoice(app, student)
    for _ in range(3):
        _entry(app, student, "Schueler-Aff-2")
    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save",
                       data=_aff_save_data(t1, t2, student, repeat=True))
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert any("Load gespeichert" in m for m in msgs), msgs
    with app.app_context():
        e = LoadEntry.query.filter_by(person_id=student).order_by(
            LoadEntry.id.desc()).first()
        assert bool(e.is_aff_repeat) is True
    # Wiederholung verbraucht kein reguläres Kontingent.
    q = _quota(app, student)
    assert q["regular_2"] == 3
    assert q["repeat_2"] == 1


def test_route_repeat_after_full_quota_requires_and_accepts_confirmation(app):
    load_id, t1, t2, student = _route_fixture(app)
    _aff_invoice(app, student)
    for _ in range(3):
        _entry(app, student, "Schueler-Aff-2")
    for _ in range(4):
        _entry(app, student, "Schueler-Aff-1")

    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save",
                       data=_aff_save_data(t1, t2, student, repeat=True))
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert any("AFF-Kurs abgeschlossen" in m for m in msgs), msgs

    data = _aff_save_data(t1, t2, student, repeat=True)
    data["seat_3_aff_confirm"] = "1"
    resp = client.post(f"/loads/{load_id}/save", data=data)
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert any("Load gespeichert" in m for m in msgs), msgs


# ---------------------------------------------------------------------------
# Drei AFF-Sprungarten (Phase-7-Korrektur: is_aff_single)
# ---------------------------------------------------------------------------
def test_aff_single_without_invoice_uses_matrix_price(app):
    pid = _person(app, aff_student=True)
    price, gross, matrix = _price_for(
        app, pid, "Schueler-Aff-2", repeat=False, single=True
    )
    assert price == Decimal("180.00")
    assert gross == Decimal("180.00")
    assert matrix == Decimal("180.00")
    price1, _, _ = _price_for(app, pid, "Schueler-Aff-1", repeat=False, single=True)
    assert price1 == Decimal("120.00")


def test_aff_single_does_not_consume_regular_quota(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    _entry(app, pid, "Schueler-Aff-2", is_aff_single=True)
    q = _quota(app, pid)
    assert q["regular_2"] == 0 and q["regular_1"] == 0
    assert q["single_2"] == 1 and q["repeat_2"] == 0
    assert q["total_remaining"] == 7


def test_route_never_sets_both_aff_flags(app):
    from app import db
    from app.models.load_entry import LoadEntry

    load_id, t1, t2, student = _route_fixture(app)
    _aff_invoice(app, student)
    _entry(app, student, "Schueler-Aff-2")
    client = _client(app)
    resp = client.post(
        f"/loads/{load_id}/save", data=_aff_save_data(t1, t2, student, repeat=True)
    )
    assert resp.status_code == 302
    with app.app_context():
        e = LoadEntry.query.filter_by(load_id=load_id, person_id=student).one()
        assert bool(e.is_aff_repeat) is True
        assert bool(e.is_aff_single) is False


def test_route_without_invoice_confirmation_sets_single_not_repeat(app):
    from app import db
    from app.models.load_entry import LoadEntry

    load_id, t1, t2, student = _route_fixture(app)
    data = _aff_save_data(t1, t2, student, repeat=True)
    data["seat_3_aff_confirm"] = "1"
    client = _client(app)
    resp = client.post(f"/loads/{load_id}/save", data=data)
    assert resp.status_code == 302
    with app.app_context():
        e = LoadEntry.query.filter_by(person_id=student).one()
        assert bool(e.is_aff_repeat) is False
        assert bool(e.is_aff_single) is True


def test_edit_keeps_single_after_course_invoice_is_added(app):
    from app import db
    from app.models.load_entry import LoadEntry
    from app.services.billing_service import BillingService

    load_id, t1, t2, student = _route_fixture(app)
    client = _client(app)
    data = _aff_save_data(t1, t2, student)
    data["seat_3_aff_confirm"] = "1"
    resp = client.post(f"/loads/{load_id}/save", data=data)
    assert resp.status_code == 302
    with app.app_context():
        e = LoadEntry.query.filter_by(person_id=student).one()
        assert bool(e.is_aff_single) is True
        entry_id = e.id

    # Spätere AFF-Kursrechnung darf die gespeicherte Sprungart nicht umklassifizieren.
    _aff_invoice(app, student)
    data2 = _aff_save_data(t1, t2, student)
    data2.update({
        "height_m": "4000",
        "seat_1_height_m": "4000",
        "seat_2_height_m": "4000",
        "seat_3_height_m": "4000",
    })
    resp = client.post(f"/loads/{load_id}/save", data=data2)
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert any("Load gespeichert" in m for m in msgs), msgs
    with app.app_context():
        e = db.session.get(LoadEntry, entry_id)
        assert bool(e.is_aff_repeat) is False
        assert bool(e.is_aff_single) is True
        assert BillingService.calculate_price_for_entry(e) == Decimal("180.00")

# ---------------------------------------------------------------------------
# Wiederholungs-Checkbox: Sichtbarkeit + Validierung (Kurs + regulärer Sprung)
# ---------------------------------------------------------------------------
def _load_id_for_entry(app, entry_id):
    from app import db
    from app.models.load_entry import LoadEntry

    with app.app_context():
        return db.session.get(LoadEntry, entry_id).load_id


def _aff_wrapper_style(html, seat=1):
    import re

    match = re.search(
        rf'<div[^>]*id="seat_{seat}_aff_repeat_wrapper"[^>]*style="([^"]*)"',
        html,
        re.S,
    )
    assert match, "AFF-Wrapper nicht gefunden"
    return match.group(1)


def _aff_checkbox_tag(html, seat=1):
    import re

    match = re.search(
        rf'<input[^>]*id="seat_{seat}_is_aff_repeat"[^>]*>',
        html,
        re.S,
    )
    assert match, "AFF-Checkbox nicht gefunden"
    return match.group(0)


def test_repeat_checkbox_hidden_without_invoice(app):
    pid = _person(app, aff_student=True)
    entry_id = _entry(app, pid, "Schueler-Aff-2")
    html = _client(app).get(f"/loads/{_load_id_for_entry(app, entry_id)}/edit").get_data(as_text=True)
    assert "display:none" in _aff_wrapper_style(html)
    assert "checked" not in _aff_checkbox_tag(html)


def test_repeat_checkbox_hidden_with_invoice_but_no_regular_jump(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    entry_id = _entry(app, pid, "Schueler-Aff-2", is_aff_single=True)
    html = _client(app).get(f"/loads/{_load_id_for_entry(app, entry_id)}/edit").get_data(as_text=True)
    assert "display:none" in _aff_wrapper_style(html)
    assert "checked" not in _aff_checkbox_tag(html)


def test_repeat_checkbox_visible_with_invoice_and_saved_regular_jump(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    entry_id = _entry(app, pid, "Schueler-Aff-1")
    html = _client(app).get(f"/loads/{_load_id_for_entry(app, entry_id)}/edit").get_data(as_text=True)
    assert "display:none" not in _aff_wrapper_style(html)
    assert "checked" not in _aff_checkbox_tag(html)


def test_saved_repeat_without_invoice_is_hidden_but_kept_checked(app):
    pid = _person(app, aff_student=True)
    entry_id = _entry(app, pid, "Schueler-Aff-2", is_aff_repeat=True)
    html = _client(app).get(f"/loads/{_load_id_for_entry(app, entry_id)}/edit").get_data(as_text=True)
    assert "display:none" in _aff_wrapper_style(html)
    assert "checked" in _aff_checkbox_tag(html)


def test_saved_repeat_with_course_and_regular_jump_is_visible(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    _entry(app, pid, "Schueler-Aff-2")
    repeat_entry_id = _entry(app, pid, "Schueler-Aff-2", is_aff_repeat=True)
    html = _client(app).get(
        f"/loads/{_load_id_for_entry(app, repeat_entry_id)}/edit"
    ).get_data(as_text=True)
    assert "display:none" not in _aff_wrapper_style(html)
    assert "checked" in _aff_checkbox_tag(html)


def test_api_reports_repeat_allowed_only_with_course_and_regular_jump(app):
    pid = _person(app, aff_student=True)
    client = _client(app)
    assert client.get(f"/loads/api/aff/quota?person_id={pid}").get_json()["repeat_allowed"] is False
    _aff_invoice(app, pid)
    assert client.get(f"/loads/api/aff/quota?person_id={pid}").get_json()["repeat_allowed"] is False
    _entry(app, pid, "Schueler-Aff-2")
    assert client.get(f"/loads/api/aff/quota?person_id={pid}").get_json()["repeat_allowed"] is True


def test_validation_requires_regular_jump_before_repeat(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    msg = _validate(app, [], [(1, pid, "Schueler-Aff-2", True, False)])
    assert msg and "gespeicherten regulären AFF-Kurssprung" in msg
    _entry(app, pid, "Schueler-Aff-2")
    assert _validate(app, [], [(2, pid, "Schueler-Aff-2", True, False)]) is None


def test_existing_repeat_stays_valid_without_new_regular_jump(app):
    pid = _person(app, aff_student=True)
    existing = [(1, pid, "Schueler-Aff-2", True, False)]
    assert _validate(app, existing, existing) is None


def test_route_blocks_repeat_before_first_regular_jump(app):
    from app import db
    from app.models.load_entry import LoadEntry

    load_id, t1, t2, student = _route_fixture(app)
    _aff_invoice(app, student)
    client = _client(app)
    resp = client.post(
        f"/loads/{load_id}/save", data=_aff_save_data(t1, t2, student, repeat=True)
    )
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert any("gespeicherten regulären AFF-Kurssprung" in m for m in msgs), msgs
    with app.app_context():
        assert LoadEntry.query.filter_by(load_id=load_id).count() == 0


def test_route_edit_preserves_saved_repeat_without_invoice(app):
    from app import db
    from app.models.load_entry import LoadEntry

    load_id, t1, t2, student = _route_fixture(app)
    with app.app_context():
        db.session.add(LoadEntry(
            load_id=load_id, person_id=student, seat=3,
            status_code="Schueler-Aff-2", height_m=3000,
            is_aff_repeat=True,
        ))
        db.session.commit()
    client = _client(app)
    resp = client.post(
        f"/loads/{load_id}/save",
        data=_aff_save_data(t1, t2, student, repeat=True),
    )
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert any("Load gespeichert" in m for m in msgs), msgs
    with app.app_context():
        e = LoadEntry.query.filter_by(load_id=load_id, person_id=student).one()
        assert bool(e.is_aff_repeat) is True
        assert bool(e.is_aff_single) is False


def test_route_allows_repeat_after_one_regular_jump(app):
    from app import db
    from app.models.load_entry import LoadEntry

    load_id, t1, t2, student = _route_fixture(app)
    _aff_invoice(app, student)
    _entry(app, student, "Schueler-Aff-1")
    client = _client(app)
    resp = client.post(
        f"/loads/{load_id}/save", data=_aff_save_data(t1, t2, student, repeat=True)
    )
    assert resp.status_code == 302
    msgs = _flashes(client)
    assert any("Load gespeichert" in m for m in msgs), msgs
    with app.app_context():
        e = LoadEntry.query.filter_by(load_id=load_id, person_id=student).one()
        assert bool(e.is_aff_repeat) is True


def test_phase8_aff_quota_api_exposes_next_regular_status(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    client = _client(app)
    url = f"/loads/api/aff/quota?person_id={pid}"

    data = client.get(url).get_json()
    assert data["next_regular_status"] == "Schueler-Aff-2"
    assert data["phase2_remaining"] == 3
    assert data["phase2_capacity"] == 3
    assert data["phase1_capacity"] == 4
    assert data["regular_2"] == 0
    assert data["regular_1"] == 0

    for _ in range(3):
        _entry(app, pid, "Schueler-Aff-2")
    data = client.get(url).get_json()
    assert data["next_regular_status"] == "Schueler-Aff-1"
    assert data["phase2_remaining"] == 0
    assert data["phase1_remaining"] == 4
    assert data["phase2_capacity"] == 3
    assert data["phase1_capacity"] == 4
    assert data["regular_2"] == 3

    for _ in range(4):
        _entry(app, pid, "Schueler-Aff-1")
    data = client.get(url).get_json()
    assert data["regular_completed"] is True
    assert data["next_regular_status"] is None
    assert data["regular_1"] == 4
    assert data["phase2_capacity"] == 3
    assert data["phase1_capacity"] == 4


def test_phase8_aff_quota_api_ignores_paid_entries_for_next_regular_status(app):
    pid = _person(app, aff_student=True)
    _aff_invoice(app, pid)
    _entry(app, pid, "Schueler-Aff-2", is_aff_repeat=True)
    _entry(app, pid, "Schueler-Aff-2", is_aff_single=True)
    data = _client(app).get(f"/loads/api/aff/quota?person_id={pid}").get_json()
    assert data["regular_2"] == 0
    assert data["repeat_2"] == 1
    assert data["single_2"] == 1
    assert data["next_regular_status"] == "Schueler-Aff-2"


def _acceptance_aff_course_invoice(app, client, person_id):
    """Volle AFF-Kursrechnung über Manual-Service und echte Save-Route."""
    from app import db
    from app.models.course import Course, CoursePrice
    from app.models.invoice import Invoice
    from app.services.billing_service import BillingService

    with app.app_context():
        course = Course.query.filter_by(code="course_aff").one()
        if CoursePrice.query.filter_by(period_id=7, course_id=course.id).first() is None:
            db.session.add(CoursePrice(
                period_id=7, course_id=course.id,
                price_eur=Decimal("1600.00"), vat_rate=Decimal("0.00"),
            ))
        invoice = BillingService.create_manual_invoice(
            person_id=person_id,
            service_date=date(2026, 1, 1),
            manual_title="AFF-Kurs",
            manual_lines=[{
                "description": "AFF-Kurs",
                "quantity": Decimal("1"),
                "manual_unit": "Stück",
                "unit_price_gross": Decimal("1600.00"),
                "vat_rate": Decimal("0.00"),
                "manual_position_code": "course_aff",
            }],
        )
        assert invoice is not None
        invoice.pricing_period_id = 7
        db.session.commit()
        invoice_id = invoice.id
    response = client.post(
        f"/billing/invoice/{invoice_id}/save",
        data={"payment_method": "cash"}, follow_redirects=False,
    )
    assert response.status_code == 302
    with app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        assert invoice.stage == "final"
        assert invoice.seq_number is not None
        assert Decimal(str(invoice.total_amount)) == Decimal("1600.00")
        assert len(invoice.items) == 1
    return invoice_id


def _acceptance_aff_completed_load(app, specs):
    """Abgeschlossener künstlicher Load für den echten Open-Entries-Pfad."""
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry

    with app.app_context():
        field = Flugplatz(name="AFF-Abnahmeplatz", color="#123456", active=True)
        aircraft = Aircraft(
            type="AFF-Test", registration="D-AFF-ACCEPT", seats=max(1, len(specs)),
            active=True,
        )
        db.session.add_all([field, aircraft])
        db.session.flush()
        load = Load(
            load_number=1, status="completed", height_m=3000,
            airfield=field, aircraft=aircraft, pricing_model_id=7,
            actual_time=datetime(2026, 1, 1, 10, 0),
        )
        db.session.add(load)
        db.session.flush()
        entry_ids = []
        for seat, spec in enumerate(specs, start=1):
            entry = LoadEntry(
                load_id=load.id, person_id=spec["person_id"], seat=seat,
                status_code=spec["status"], height_m=3000,
                is_aff_repeat=spec.get("repeat", False),
                is_aff_single=spec.get("single", False),
                gear_rental=False,
            )
            db.session.add(entry)
            db.session.flush()
            entry_ids.append(entry.id)
        db.session.commit()
        return entry_ids


def _acceptance_aff_finalize(client, invoice_id):
    response = client.post(
        f"/billing/invoice/{invoice_id}/save",
        data={"payment_method": "cash"}, follow_redirects=False,
    )
    assert response.status_code == 302



def test_acceptance_aff_complete_course_and_jump_billing(app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.load_entry import LoadEntry
    from app.services.billing_service import BillingService

    student_id = _person(app, "AFF", "Gesamtstudent", aff_student=True)
    teacher_id = _person(app, "AFF", "Gesamtlehrer", aff_teacher=True)
    client = _client(app)
    course_invoice_id = _acceptance_aff_course_invoice(app, client, student_id)

    specs = [
        *({"person_id": student_id, "status": "Schueler-Aff-2"} for _ in range(3)),
        *({"person_id": student_id, "status": "Schueler-Aff-1"} for _ in range(4)),
        {"person_id": student_id, "status": "Schueler-Aff-2", "repeat": True},
        {"person_id": teacher_id, "status": "Aff-Lehrer"},
    ]
    entry_ids = _acceptance_aff_completed_load(app, specs)
    student_entry_ids = entry_ids[:8]
    teacher_entry_id = entry_ids[8]

    quota = _quota(app, student_id)
    assert quota["entitlement"] == 7
    assert quota["regular_2"] == 3
    assert quota["regular_1"] == 4
    assert quota["repeat_2"] == 1
    assert quota["total_remaining"] == 0
    assert quota["completed"] is True

    with app.app_context():
        invoice = BillingService.create_invoice_for_person(student_id)
        assert invoice is not None
        db.session.commit()
        jump_invoice_id = invoice.id
        draft = db.session.get(Invoice, jump_invoice_id)
        assert draft.stage == "draft"
        assert Decimal(str(draft.total_amount)) == Decimal("180.00")
        assert len(draft.items) == 8
        amounts = [Decimal(str(item.amount)) for item in draft.items]
        assert amounts.count(Decimal("0.00")) == 7
        assert amounts.count(Decimal("180.00")) == 1
        entries = LoadEntry.query.filter(LoadEntry.id.in_(student_entry_ids)).all()
        assert all(entry.billed is False and entry.billed_at is None for entry in entries)

    _acceptance_aff_finalize(client, jump_invoice_id)
    with app.app_context():
        final = db.session.get(Invoice, jump_invoice_id)
        first_seq = final.seq_number
        assert final.stage == "final"
        assert first_seq is not None
        assert Decimal(str(final.total_amount)) == Decimal("180.00")
        assert len(final.items) == 8
        entries = LoadEntry.query.filter(LoadEntry.id.in_(student_entry_ids)).all()
        assert all(entry.billed is True and entry.billed_at is not None for entry in entries)
        first_billed_at = {entry.id: entry.billed_at for entry in entries}

    # Weder erneutes Save noch ein weiterer Rechnungsversuch darf duplizieren.
    _acceptance_aff_finalize(client, jump_invoice_id)
    with app.app_context():
        final = db.session.get(Invoice, jump_invoice_id)
        assert final.seq_number == first_seq
        assert len(final.items) == 8
        entries = LoadEntry.query.filter(LoadEntry.id.in_(student_entry_ids)).all()
        assert {entry.id: entry.billed_at for entry in entries} == first_billed_at
        assert BillingService.create_invoice_for_person(student_id) is None

        teacher_invoice = BillingService.create_invoice_for_person(teacher_id)
        assert teacher_invoice is not None
        db.session.commit()
        teacher_invoice_id = teacher_invoice.id
        assert Decimal(str(teacher_invoice.total_amount)) == Decimal("180.00")
        assert len(teacher_invoice.items) == 1

    _acceptance_aff_finalize(client, teacher_invoice_id)
    with app.app_context():
        course_invoice = db.session.get(Invoice, course_invoice_id)
        jump_invoice = db.session.get(Invoice, jump_invoice_id)
        teacher_invoice = db.session.get(Invoice, teacher_invoice_id)
        assert Decimal(str(course_invoice.total_amount)) == Decimal("1600.00")
        assert Decimal(str(jump_invoice.total_amount)) == Decimal("180.00")
        assert Decimal(str(teacher_invoice.total_amount)) == Decimal("180.00")
        assert Decimal(str(course_invoice.total_amount)) + Decimal(str(jump_invoice.total_amount)) == Decimal("1780.00")
        assert len({course_invoice.seq_number, jump_invoice.seq_number, teacher_invoice.seq_number}) == 3
        course_item_count = (
            InvoiceItem.query.join(Invoice)
            .filter(
                Invoice.person_id == student_id,
                InvoiceItem.manual_position_code == "course_aff",
            )
            .count()
        )
        assert course_item_count == 1
        teacher_entry = db.session.get(LoadEntry, teacher_entry_id)
        assert teacher_entry.billed is True
        assert teacher_entry.billed_at is not None

    quota = _quota(app, student_id)
    assert quota["regular_2"] == 3
    assert quota["regular_1"] == 4
    assert quota["repeat_2"] == 1
    assert quota["single_2"] == 0
    assert quota["total_remaining"] == 0



def test_acceptance_aff_single_without_course_uses_matrix_and_finalizes(app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.load_entry import LoadEntry
    from app.services.billing_service import BillingService

    # Bewusst keine AFF-Kursrechnung in diesem separaten Szenario.
    student_id = _person(app, "AFF", "Einzelstudent", aff_student=True)
    entry_id = _acceptance_aff_completed_load(app, [{
        "person_id": student_id, "status": "Schueler-Aff-2", "single": True,
    }])[0]
    client = _client(app)

    quota = _quota(app, student_id)
    assert quota["entitlement"] == 0
    assert quota["regular_2"] == 0
    assert quota["single_2"] == 1

    with app.app_context():
        invoice = BillingService.create_invoice_for_person(student_id)
        assert invoice is not None
        db.session.commit()
        invoice_id = invoice.id
        draft = db.session.get(Invoice, invoice_id)
        assert draft.stage == "draft"
        assert Decimal(str(draft.total_amount)) == Decimal("180.00")
        assert len(draft.items) == 1
        assert Decimal(str(draft.items[0].amount)) == Decimal("180.00")
        entry = db.session.get(LoadEntry, entry_id)
        assert entry.billed is False

    _acceptance_aff_finalize(client, invoice_id)
    _acceptance_aff_finalize(client, invoice_id)
    with app.app_context():
        final = db.session.get(Invoice, invoice_id)
        assert final.stage == "final"
        assert final.seq_number is not None
        assert Decimal(str(final.total_amount)) == Decimal("180.00")
        assert len(final.items) == 1
        entry = db.session.get(LoadEntry, entry_id)
        assert entry.billed is True
        assert entry.billed_at is not None
        assert BillingService.create_invoice_for_person(student_id) is None

    quota = _quota(app, student_id)
    assert quota["entitlement"] == 0
    assert quota["regular_2"] == 0
    assert quota["regular_1"] == 0
    assert quota["single_2"] == 1
    assert quota["repeat_2"] == 0
