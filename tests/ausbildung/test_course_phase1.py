"""Phase 1 – Kursdatenmodell und Statusdefinitionen (isolierte Test-DB)."""
from __future__ import annotations

import pytest


EXPECTED_COURSES = {
    "course_ek1": (1, "Schüler Ek 1"),
    "course_ek2": (2, "Schüler Ek 2"),
    "course_ergaenz": (4, "Schüler Ergänz 4"),
    "course_gk": (6, "Schüler GK 6"),
    "course_ffk": (0, ""),
    "course_refresh": (0, ""),
    "course_aff": (7, "Schueler-Aff-2,Schueler-Aff-1"),
}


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


def test_seed_creates_seven_courses_with_prices(app):
    from app import db
    from app.models.course import Course, CoursePrice

    with app.app_context():
        courses = {c.code: c for c in Course.query.all()}
        assert set(courses) == set(EXPECTED_COURSES)
        for code, (jumps, status) in EXPECTED_COURSES.items():
            course = courses[code]
            assert course.jumps == jumps
            assert course.student_status == status
            assert course.is_active is True
        # Je Kurs ein Preis der Startperiode vorhanden.
        assert CoursePrice.query.count() == len(EXPECTED_COURSES)
        for code in EXPECTED_COURSES:
            price = (
                CoursePrice.query.filter_by(course_id=courses[code].id).one()
            )
            assert price.period_id is not None
            assert price.vat_rate is not None


def test_course_code_is_unique(app):
    from app import db
    from app.models.course import Course

    with app.app_context():
        db.session.add(
            Course(code="course_ek1", name="Doppelt", jumps=1, student_status="x")
        )
        with pytest.raises(Exception):
            db.session.commit()
        db.session.rollback()


def test_course_price_unique_per_period_and_no_height(app):
    from app import db
    from app.models.course import Course, CoursePrice

    with app.app_context():
        columns = {c.name for c in CoursePrice.__table__.columns}
        assert "height_m" not in columns  # keine Höhenabhängigkeit

        course = Course.query.filter_by(code="course_ek2").one()
        existing = CoursePrice.query.filter_by(course_id=course.id).one()
        db.session.add(
            CoursePrice(
                period_id=existing.period_id,
                course_id=course.id,
                price_eur=1,
                vat_rate=0,
            )
        )
        with pytest.raises(Exception):
            db.session.commit()
        db.session.rollback()


def test_seed_is_idempotent(app):
    from app import db
    from app.models.course import Course, CoursePrice
    from app.models.status_definition import StatusDefinition
    from app.services.neutral_install_seed import seed_neutral_installation

    with app.app_context():
        before_courses = Course.query.count()
        before_prices = CoursePrice.query.count()
        before_status = StatusDefinition.query.count()
        # Startet die App-Installation bereits, seedet erneut nichts (Duplikatschutz).
        result = seed_neutral_installation()
        assert result is False
        assert Course.query.count() == before_courses == 7
        assert CoursePrice.query.count() == before_prices
        assert StatusDefinition.query.count() == before_status


def test_seed_creates_new_status_definitions_and_prices(app):
    from app import db
    from app.models.billing_config import BillingPrice
    from app.models.status_definition import StatusDefinition

    with app.app_context():
        codes = {s.code for s in StatusDefinition.query.all()}
        assert "Schüler Ergänz 4" in codes
        # Ergänz 4 ist im Kurs enthalten -> 0 € über alle angebotenen Höhen.
        erg_prices = BillingPrice.query.filter_by(status_code="Schüler Ergänz 4").all()
        assert erg_prices, "Ergänz 4 muss Preise in der Preismatrix besitzen"
        assert all(p.price_eur == 0 for p in erg_prices)
        # Keine zusätzlichen AFF-Wiederholungs-Status/Preise.
        assert "AFF-Wiederholung-1" not in codes
        assert "AFF-Wiederholung-2" not in codes
        assert BillingPrice.query.filter_by(status_code="AFF-Wiederholung-1").count() == 0
        assert BillingPrice.query.filter_by(status_code="AFF-Wiederholung-2").count() == 0


def test_load_entry_is_aff_repeat_default_false(app):
    from app import db
    from app.models.load_entry import LoadEntry

    with app.app_context():
        # Modell-Spalte vorhanden + Python-/Server-Default.
        col = LoadEntry.__table__.c.is_aff_repeat
        assert col is not None
        assert col.default is not None and col.default.arg is False
        assert col.server_default is not None

        # DB-Definition: NOT NULL mit Default '0' (Bestandszeilen -> False).
        rows = db.session.execute(db.text("PRAGMA table_info(load_entry)")).fetchall()
        by_name = {r[1]: r for r in rows}
        assert "is_aff_repeat" in by_name
        notnull = by_name["is_aff_repeat"][3]
        dflt = by_name["is_aff_repeat"][4]
        assert notnull == 1
        # dflt_value kann je nach SQLite/SQLAlchemy als 0, '0' oder "0" kommen.
        assert dflt is not None and str(dflt).strip("'\"") == "0"


def test_new_status_normalization_and_classification():
    from app.helpers.status_code import (
        classify_status_code,
        normalize_status_code,
    )

    assert normalize_status_code("Schüler Ergänz 4") == "Schüler Ergänz 4"
    assert normalize_status_code("SCHUELER ERGAENZ 4") == "Schüler Ergänz 4"

    erg = classify_status_code("Schüler Ergänz 4")
    assert "student" in erg.groups
    assert "instruction_student" in erg.groups
