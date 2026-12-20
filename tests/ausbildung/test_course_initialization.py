"""Phase 1 – Sichere Kursinitialisierung für bestehende Datenbanken (isolierte Test-DB)."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest


@pytest.fixture()
def app(tmp_path, monkeypatch):
    runtime_home = tmp_path / "runtime"
    runtime_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime_home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime_home / "manifest_test.db"))
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    from app import create_app

    app = create_app()
    app.config.update(TESTING=True)
    yield app
    with app.app_context():
        from app import db

        db.session.remove()
        db.engine.dispose()


def _clear_courses():
    from app import db
    from app.models.course import Course, CoursePrice

    CoursePrice.query.delete()
    Course.query.delete()
    db.session.commit()


def _default_period_id():
    from app.models.billing_config import BillingPricePeriod

    return BillingPricePeriod.query.order_by(BillingPricePeriod.id.asc()).first().id


def test_initializes_seven_courses_and_prices(app):
    from app import db
    from app.models.course import Course, CoursePrice
    from app.services.course_initialization import initialize_courses

    with app.app_context():
        _clear_courses()
        period_id = _default_period_id()
        result = initialize_courses(period_id=period_id)

        assert Course.query.count() == 7
        assert CoursePrice.query.filter_by(period_id=period_id).count() == 7
        assert set(result.courses_created) == {
            "course_ek1", "course_ek2", "course_ergaenz", "course_gk",
            "course_ffk", "course_refresh", "course_aff",
        }
        assert len(result.prices_created) == 7


def test_second_run_is_idempotent(app):
    from app import db
    from app.models.course import Course, CoursePrice
    from app.services.course_initialization import initialize_courses

    with app.app_context():
        _clear_courses()
        period_id = _default_period_id()
        initialize_courses(period_id=period_id)
        second = initialize_courses(period_id=period_id)

        assert Course.query.count() == 7
        assert CoursePrice.query.filter_by(period_id=period_id).count() == 7
        assert second.courses_created == []
        assert second.prices_created == []
        assert len(second.courses_existing) == 7
        assert len(second.prices_existing) == 7


def test_partial_existing_courses_are_completed(app):
    from app import db
    from app.models.course import Course, CoursePrice
    from app.services.course_initialization import initialize_courses

    with app.app_context():
        _clear_courses()
        period_id = _default_period_id()
        db.session.add_all([
            Course(code="course_ek1", name="EK1", jumps=1, student_status="Schüler Ek 1"),
            Course(code="course_ek2", name="EK2", jumps=2, student_status="Schüler Ek 2"),
            Course(code="course_gk", name="GK", jumps=6, student_status="Schüler GK 6"),
        ])
        db.session.commit()

        result = initialize_courses(period_id=period_id)
        assert Course.query.count() == 7
        assert set(result.courses_created) == {
            "course_ergaenz", "course_ffk", "course_refresh", "course_aff",
        }
        assert len(result.courses_existing) == 3
        assert CoursePrice.query.filter_by(period_id=period_id).count() == 7


def test_existing_course_price_not_overwritten(app):
    from app import db
    from app.models.course import Course, CoursePrice
    from app.services.course_initialization import initialize_courses

    with app.app_context():
        _clear_courses()
        period_id = _default_period_id()
        initialize_courses(period_id=period_id)

        gk = Course.query.filter_by(code="course_gk").one()
        price = CoursePrice.query.filter_by(course_id=gk.id, period_id=period_id).one()
        price.price_eur = Decimal("999.00")
        db.session.commit()

        result = initialize_courses(period_id=period_id)
        assert CoursePrice.query.filter_by(
            course_id=gk.id, period_id=period_id
        ).one().price_eur == Decimal("999.00")
        assert result.prices_created == []


def test_other_period_and_orga_untouched(app):
    from app import db
    from app.models.billing_config import (
        BillingOrgaRule, BillingPrice, BillingPricePeriod,
    )
    from app.models.course import CoursePrice
    from app.services.course_initialization import initialize_courses

    with app.app_context():
        _clear_courses()
        mellen = BillingPricePeriod(
            name="Mellenthin Test", valid_from=date(2026, 4, 11), valid_to=date(2026, 5, 17),
            orga_fee_eur=Decimal("30.00"), orga_fee_mode="period",
        )
        db.session.add(mellen)
        db.session.flush()
        db.session.add(BillingPrice(period_id=mellen.id, status_code="Gast",
                                    height_m=4000, price_eur=Decimal("39.00")))
        db.session.add(BillingOrgaRule(period_id=mellen.id, status_code="Gast", apply_orga=True))
        db.session.commit()
        mellen_id = mellen.id

        initialize_courses(period_id=_default_period_id())

        assert BillingPricePeriod.query.filter_by(id=mellen_id).one().orga_fee_eur == Decimal("30.00")
        assert BillingPrice.query.filter_by(period_id=mellen_id).count() == 1
        assert BillingOrgaRule.query.filter_by(period_id=mellen_id).count() == 1
        assert CoursePrice.query.filter_by(period_id=mellen_id).count() == 0


def test_no_new_period_created(app):
    from app.models.billing_config import BillingPrice, BillingPricePeriod
    from app.services.course_initialization import initialize_courses

    with app.app_context():
        _clear_courses()
        periods_before = BillingPricePeriod.query.count()
        prices_before = BillingPrice.query.count()
        initialize_courses(period_id=_default_period_id())
        assert BillingPricePeriod.query.count() == periods_before
        assert BillingPrice.query.count() == prices_before


def test_ambiguous_periods_abort(app):
    from app import db
    from app.models.billing_config import BillingPricePeriod
    from app.models.course import Course
    from app.services.course_initialization import (
        CourseInitializationError,
        initialize_courses,
    )

    with app.app_context():
        _clear_courses()
        db.session.add(BillingPricePeriod(
            name="Zusatz aktuell", valid_from=date(2026, 1, 1), valid_to=None,
        ))
        db.session.commit()
        with pytest.raises(CourseInitializationError):
            initialize_courses(today=date(2026, 12, 16))
        assert Course.query.count() == 0


def test_missing_tables_abort(app):
    from app import db
    from app.services.course_initialization import (
        CourseInitializationError,
        initialize_courses,
    )

    with app.app_context():
        db.session.execute(db.text("DROP TABLE course_price"))
        db.session.execute(db.text("DROP TABLE course"))
        db.session.commit()
        with pytest.raises(CourseInitializationError):
            initialize_courses(period_id=_default_period_id())


def test_dry_run_writes_nothing(app):
    from app.models.course import Course
    from app.services.course_initialization import initialize_courses

    with app.app_context():
        _clear_courses()
        result = initialize_courses(period_id=_default_period_id(), dry_run=True)
        assert Course.query.count() == 0
        assert len(result.courses_created) == 7
        assert len(result.prices_created) == 7


def test_invoice_and_person_unchanged(app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.person import Person
    from app.services.course_initialization import initialize_courses

    with app.app_context():
        _clear_courses()
        person = Person(first_name="Test", last_name="Kurs", phone="1", weight_kg=80)
        db.session.add(person)
        db.session.flush()
        db.session.add(Invoice(person_id=person.id, total_amount=Decimal("10.00")))
        db.session.commit()

        persons_before = Person.query.count()
        invoices_before = Invoice.query.count()

        initialize_courses(period_id=_default_period_id())

        assert Person.query.count() == persons_before
        assert Invoice.query.count() == invoices_before
