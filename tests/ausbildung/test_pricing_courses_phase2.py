"""Phase 2 – Ausbildungskurse in der Preismatrix (isolierte Test-DB)."""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest

_COURSE_NAMES = [
    "Einweisungskurs 1",
    "Einweisungskurs 2",
    "Ergänzungskurs 4",
    "Grundkurs 6",
    "Freifallkurs",
    "Refresh-Kurs",
    "AFF-Kurs",
]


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
    from app.models.billing_config import BillingConfig, BillingPrice, BillingPricePeriod
    from app.models.status_definition import StatusDefinition
    from app.models.course import Course
    from app.services.neutral_install_seed import _COURSES

    app = create_app()
    app.config.update(TESTING=True)
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)
        db.drop_all()
        db.create_all()
        db.session.add(BillingConfig(company_name="Test", street="S", zip_code="1", city="C"))
        period = BillingPricePeriod(name="P1", valid_from=date(2020, 1, 1), valid_to=None)
        db.session.add(period)
        db.session.flush()
        db.session.add(StatusDefinition(
            code="Gast", label="Gast", sort_order=10, vat_rate=Decimal("19.00"),
            is_active=True, valid_from=datetime(2020, 1, 1),
        ))
        db.session.add(BillingPrice(
            period_id=period.id, status_code="Gast", height_m=3000,
            price_eur=Decimal("35.00"), ku_credit_payout_basis="gross",
        ))
        for code, name, jumps, student_status, sort in _COURSES:
            db.session.add(Course(
                code=code, name=name, jumps=jumps, student_status=student_status,
                is_active=True, sort_order=sort,
            ))
        db.session.commit()
    yield app
    with app.app_context():
        from app import db
        db.session.remove()


_CANOPY = {
    "canopy_rent_verein_eur": "15,00", "canopy_rent_verein_max_count": "3", "canopy_rent_verein_vat_rate": "7,00",
    "canopy_rent_partner_verein_eur": "15,00", "canopy_rent_partner_verein_max_count": "3", "canopy_rent_partner_verein_vat_rate": "7,00",
    "canopy_rent_gast_eur": "20,00", "canopy_rent_gast_max_count": "3", "canopy_rent_gast_vat_rate": "7,00",
    "canopy_rent_tandemmaster_eur": "25,00", "canopy_rent_tandemmaster_max_count": "50", "canopy_rent_tandemmaster_vat_rate": "19,00",
    "orga_fee_eur": "00,00",
}


def _client(app):
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["is_admin"] = True
        sess["active_pricing_model_id"] = 1
    return client


def _post(app, course_fields, *, period_id=1):
    data = {
        "period_id": str(period_id),
        "status_code": ["Gast"],
        "vat_Gast": "19.00",
        "price_Gast_3000": "35,00",
        **_CANOPY,
    }
    data.update(course_fields)
    return _client(app).post("/pricing/save", data=data, follow_redirects=False)


def test_display_all_seven_courses_in_order_without_height(app):
    client = _client(app)
    html = client.get("/pricing/?period_id=1").get_data(as_text=True)
    positions = [html.index(name) for name in _COURSE_NAMES]
    assert positions == sorted(positions), "Kurse müssen in fachlicher Reihenfolge erscheinen"
    for code in ("course_ek1", "course_ek2", "course_ergaenz", "course_gk",
                 "course_ffk", "course_refresh", "course_aff"):
        assert f'name="course_price_{code}"' in html
    assert "course_price_course_ek1_1500" not in html
    assert "nicht eingerichtet" in html


def test_get_creates_no_course_price_rows(app):
    from app.models.course import CoursePrice

    client = _client(app)
    client.get("/pricing/?period_id=1")
    with app.app_context():
        assert CoursePrice.query.count() == 0


def test_save_creates_course_prices(app):
    from app.models.course import Course, CoursePrice

    resp = _post(app, {
        "course_code": ["course_ek1", "course_aff"],
        "course_price_course_ek1": "230,00", "course_vat_course_ek1": "0,00",
        "course_price_course_aff": "1.600,00", "course_vat_course_aff": "0,00",
    })
    assert resp.status_code == 302
    with app.app_context():
        ek1 = Course.query.filter_by(code="course_ek1").one()
        aff = Course.query.filter_by(code="course_aff").one()
        cp_ek1 = CoursePrice.query.filter_by(period_id=1, course_id=ek1.id).one()
        cp_aff = CoursePrice.query.filter_by(period_id=1, course_id=aff.id).one()
        assert cp_ek1.price_eur == Decimal("230.00")
        assert cp_ek1.vat_rate == Decimal("0.00")
        assert cp_aff.price_eur == Decimal("1600.00")


def test_empty_course_price_is_not_created_as_zero(app):
    from app.models.course import Course, CoursePrice

    resp = _post(app, {
        "course_code": ["course_gk"],
        "course_price_course_gk": "", "course_vat_course_gk": "",
    })
    assert resp.status_code == 302
    with app.app_context():
        gk = Course.query.filter_by(code="course_gk").one()
        assert CoursePrice.query.filter_by(period_id=1, course_id=gk.id).count() == 0


def test_invalid_course_price_is_rejected(app):
    from app.models.course import Course, CoursePrice

    resp = _post(app, {
        "course_code": ["course_ek2"],
        "course_price_course_ek2": "abc", "course_vat_course_ek2": "0,00",
    })
    assert resp.status_code == 302
    with app.app_context():
        ek2 = Course.query.filter_by(code="course_ek2").one()
        assert CoursePrice.query.filter_by(period_id=1, course_id=ek2.id).count() == 0


def test_negative_course_price_is_rejected(app):
    from app.models.course import Course, CoursePrice

    resp = _post(app, {
        "course_code": ["course_ek2"],
        "course_price_course_ek2": "-5,00", "course_vat_course_ek2": "0,00",
    })
    assert resp.status_code == 302
    with app.app_context():
        ek2 = Course.query.filter_by(code="course_ek2").one()
        assert CoursePrice.query.filter_by(period_id=1, course_id=ek2.id).count() == 0


def test_vat_out_of_range_is_rejected(app):
    from app.models.course import Course, CoursePrice

    resp = _post(app, {
        "course_code": ["course_ek2"],
        "course_price_course_ek2": "290,00", "course_vat_course_ek2": "150,00",
    })
    assert resp.status_code == 302
    with app.app_context():
        ek2 = Course.query.filter_by(code="course_ek2").one()
        assert CoursePrice.query.filter_by(period_id=1, course_id=ek2.id).count() == 0


def test_edit_existing_course_price(app):
    from app import db
    from app.models.course import Course, CoursePrice

    with app.app_context():
        ek1 = Course.query.filter_by(code="course_ek1").one()
        db.session.add(CoursePrice(period_id=1, course_id=ek1.id,
                                   price_eur=Decimal("230.00"), vat_rate=Decimal("0.00")))
        db.session.commit()

    resp = _post(app, {
        "course_code": ["course_ek1"],
        "course_price_course_ek1": "250,00", "course_vat_course_ek1": "7,00",
    })
    assert resp.status_code == 302
    with app.app_context():
        ek1 = Course.query.filter_by(code="course_ek1").one()
        cp = CoursePrice.query.filter_by(period_id=1, course_id=ek1.id).one()
        assert cp.price_eur == Decimal("250.00")
        assert cp.vat_rate == Decimal("7.00")


def test_price_change_is_audited(app):
    from app.models.course import Course, CoursePrice
    from app.models.price_audit_log import PriceAuditLog

    _post(app, {
        "course_code": ["course_ek1"],
        "course_price_course_ek1": "230,00", "course_vat_course_ek1": "0,00",
    })
    with app.app_context():
        before = PriceAuditLog.query.count()
    _post(app, {
        "course_code": ["course_ek1"],
        "course_price_course_ek1": "240,00", "course_vat_course_ek1": "0,00",
    })
    with app.app_context():
        assert PriceAuditLog.query.count() == before + 1


def test_course_prices_are_period_specific(app):
    from app import db
    from app.models.billing_config import BillingPricePeriod
    from app.models.course import Course, CoursePrice

    with app.app_context():
        ek1 = Course.query.filter_by(code="course_ek1").one()
        db.session.add(CoursePrice(period_id=1, course_id=ek1.id,
                                   price_eur=Decimal("230.00"), vat_rate=Decimal("0.00")))
        p2 = BillingPricePeriod(name="P2", valid_from=date(2021, 1, 1), valid_to=None)
        db.session.add(p2)
        db.session.commit()
        p2_id = p2.id

    resp = _post(app, {
        "course_code": ["course_ek1"],
        "course_price_course_ek1": "300,00", "course_vat_course_ek1": "0,00",
    }, period_id=p2_id)
    assert resp.status_code == 302
    with app.app_context():
        ek1 = Course.query.filter_by(code="course_ek1").one()
        cp1 = CoursePrice.query.filter_by(period_id=1, course_id=ek1.id).one()
        cp2 = CoursePrice.query.filter_by(period_id=p2_id, course_id=ek1.id).one()
        assert cp1.price_eur == Decimal("230.00"), "Periode A darf nicht durch Periode B verändert werden"
        assert cp2.price_eur == Decimal("300.00")


def test_copy_from_matrix_copies_course_prices(app):
    from app import db
    from app.models.billing_config import BillingPricePeriod
    from app.models.course import Course, CoursePrice

    with app.app_context():
        ek2 = Course.query.filter_by(code="course_ek2").one()
        gk = Course.query.filter_by(code="course_gk").one()
        ek2_id, gk_id = ek2.id, gk.id
        db.session.add(CoursePrice(period_id=1, course_id=ek2.id,
                                   price_eur=Decimal("290.00"), vat_rate=Decimal("0.00")))
        db.session.add(CoursePrice(period_id=1, course_id=gk.id,
                                   price_eur=Decimal("600.00"), vat_rate=Decimal("7.00")))
        db.session.commit()

    client = _client(app)
    resp = client.post("/pricing/copy-from-matrix", data={
        "source_period_id": "1", "name": "CopyP", "valid_from": "2021-01-01",
    }, follow_redirects=False)
    assert resp.status_code == 302
    with app.app_context():
        newp = BillingPricePeriod.query.filter_by(name="CopyP").one()
        copied = CoursePrice.query.filter_by(period_id=newp.id).all()
        assert len(copied) == 2
        by_course = {cp.course_id: cp for cp in copied}
        assert by_course[ek2_id].price_eur == Decimal("290.00")
        assert by_course[gk_id].price_eur == Decimal("600.00")
        assert by_course[gk_id].vat_rate == Decimal("7.00")


def test_used_course_price_is_locked(app):
    from app import db
    from app.models.course import Course, CoursePrice
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.person import Person

    with app.app_context():
        person = Person(first_name="Test", last_name="Kunde", phone="1", weight_kg=80)
        db.session.add(person)
        db.session.flush()
        invoice = Invoice(person_id=person.id, stage="final",
                          pricing_period_id=1, total_amount=Decimal("600.00"))
        db.session.add(invoice)
        db.session.flush()
        gk = Course.query.filter_by(code="course_gk").one()
        db.session.add(CoursePrice(period_id=1, course_id=gk.id,
                                   price_eur=Decimal("600.00"), vat_rate=Decimal("0.00")))
        db.session.add(InvoiceItem(
            invoice_id=invoice.id, amount=Decimal("600.00"), item_source="manual",
            manual_position_code="course_gk", description="Grundkurs 6",
        ))
        db.session.commit()

    html = _client(app).get("/pricing/?period_id=1").get_data(as_text=True)
    assert "verwendet" in html

    _post(app, {
        "course_code": ["course_gk"],
        "course_price_course_gk": "700,00", "course_vat_course_gk": "0,00",
    })
    with app.app_context():
        gk = Course.query.filter_by(code="course_gk").one()
        cp = CoursePrice.query.filter_by(period_id=1, course_id=gk.id).one()
        assert cp.price_eur == Decimal("600.00"), "verwendeter Kurspreis darf nicht geändert werden"


def test_normal_jump_price_matrix_still_works(app):
    from app.models.billing_config import BillingPrice
    from app.models.course import CoursePrice

    resp = _post(app, {})
    assert resp.status_code == 302
    with app.app_context():
        row = BillingPrice.query.filter_by(period_id=1, status_code="Gast", height_m=3000).first()
        assert row is not None and row.price_eur == Decimal("35.00")
        assert CoursePrice.query.count() == 0


def test_no_course_definitions_shows_hint(app):
    from app import db
    from app.models.course import Course, CoursePrice

    with app.app_context():
        CoursePrice.query.delete()
        Course.query.delete()
        db.session.commit()

    html = _client(app).get("/pricing/?period_id=1").get_data(as_text=True)
    assert "noch keine Kursdefinitionen" in html


@pytest.mark.parametrize("bad", ["NaN", "nan", "Infinity", "-Infinity", "inf", "-inf", "abc"])
def test_non_finite_or_invalid_values_rejected(app, bad):
    from app.models.course import Course, CoursePrice

    resp = _post(app, {
        "course_code": ["course_ek2"],
        "course_price_course_ek2": bad, "course_vat_course_ek2": "0,00",
    })
    assert resp.status_code == 302
    with app.app_context():
        ek2 = Course.query.filter_by(code="course_ek2").one()
        assert CoursePrice.query.filter_by(period_id=1, course_id=ek2.id).count() == 0


@pytest.mark.parametrize("raw,expected", [
    ("230,00", "230.00"),
    ("230.00", "230.00"),
    ("1.600,00", "1600.00"),
    ("0,00", "0.00"),
    ("7,00", "7.00"),
])
def test_valid_decimal_formats_accepted(app, raw, expected):
    from app.models.course import Course, CoursePrice

    resp = _post(app, {
        "course_code": ["course_ek1"],
        "course_price_course_ek1": raw, "course_vat_course_ek1": "0,00",
    })
    assert resp.status_code == 302
    with app.app_context():
        ek1 = Course.query.filter_by(code="course_ek1").one()
        cp = CoursePrice.query.filter_by(period_id=1, course_id=ek1.id).one()
        assert cp.price_eur == Decimal(expected)


def test_inactive_course_is_not_offered_and_not_saved(app):
    from app import db
    from app.models.course import Course, CoursePrice

    with app.app_context():
        ek1 = Course.query.filter_by(code="course_ek1").one()
        ek1.is_active = False
        db.session.commit()

    html = _client(app).get("/pricing/?period_id=1").get_data(as_text=True)
    assert 'name="course_price_course_ek1"' not in html

    # Manipulierter Save für inaktiven Kurs wird ignoriert.
    _post(app, {
        "course_code": ["course_ek1"],
        "course_price_course_ek1": "999,00", "course_vat_course_ek1": "0,00",
    })
    with app.app_context():
        ek1 = Course.query.filter_by(code="course_ek1").one()
        assert CoursePrice.query.filter_by(period_id=1, course_id=ek1.id).count() == 0


def _create_used_gk(app):
    """Legt eine finale Rechnung mit course_gk an -> Kurs gk wird gesperrt."""
    from app import db
    from app.models.course import Course, CoursePrice
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem
    from app.models.person import Person

    with app.app_context():
        person = Person(first_name="Test", last_name="Kunde", phone="1", weight_kg=80)
        db.session.add(person)
        db.session.flush()
        invoice = Invoice(person_id=person.id, stage="final",
                          pricing_period_id=1, total_amount=Decimal("600.00"))
        db.session.add(invoice)
        db.session.flush()
        gk = Course.query.filter_by(code="course_gk").one()
        db.session.add(CoursePrice(period_id=1, course_id=gk.id,
                                   price_eur=Decimal("600.00"), vat_rate=Decimal("0.00")))
        db.session.add(InvoiceItem(
            invoice_id=invoice.id, amount=Decimal("600.00"), item_source="manual",
            manual_position_code="course_gk", description="Grundkurs 6",
        ))
        db.session.commit()
        return gk.id


def test_locked_course_fields_are_readonly_and_red(app):
    _create_used_gk(app)
    html = _client(app).get("/pricing/?period_id=1").get_data(as_text=True)
    marker = 'name="course_price_course_gk"'
    idx = html.index(marker)
    segment = html[max(0, idx - 300): idx + 600]
    assert "pricing-locked-input" in segment
    assert "readonly" in segment
    assert "Bereits in Rechnung verwendet" in html
    assert "bg-danger" in html


def test_manipulated_locked_vat_cannot_change(app):
    from app.models.course import CoursePrice

    gk_id = _create_used_gk(app)
    _post(app, {
        "course_code": ["course_gk"],
        "course_price_course_gk": "600,00", "course_vat_course_gk": "19,00",
    })
    with app.app_context():
        cp = CoursePrice.query.filter_by(period_id=1, course_id=gk_id).one()
        assert cp.price_eur == Decimal("600.00")
        assert cp.vat_rate == Decimal("0.00"), "gesperrter MwSt-Satz darf nicht geändert werden"
