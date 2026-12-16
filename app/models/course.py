# C:\manifest_fallschirm\app\models\course.py
"""
Ausbildungskurse und deren Preise (Phase 1 – Datenmodell).

Fachlicher Hintergrund:
- Ein Ausbildungskurs (z. B. Einweisungskurs 2, Grundkurs 6, AFF) enthält eine
  feste Anzahl Ausbildungssprünge und ist genau einem Schülerstatus zugeordnet.
- Der Kurspreis ist ein Pauschalpreis (NICHT höhenabhängig) und wird je
  Preisperiode (BillingPricePeriod) gepflegt, damit er über die Preismatrix
  editierbar ist und historische Rechnungen unverändert bleiben.

Wichtig:
- Dieses Modul erzeugt KEINE Sprungkontingente und greift NICHT in bestehende
  Rechnungen/Loads ein. Es stellt ausschließlich Stammdaten bereit.
- Die Kursreferenz auf Rechnungen erfolgt über das bereits vorhandene Feld
  `invoice_item.manual_position_code` (Konvention: course_ek2 usw.), ohne
  Schema-Änderung an `invoice`/`invoice_item`/`load_entry`.
"""
from __future__ import annotations

from decimal import Decimal

from app import db


class Course(db.Model):
    __tablename__ = "course"

    id = db.Column(db.Integer, primary_key=True)

    # Eindeutige technische Kurskennung, z. B. "course_ek2".
    code = db.Column(db.String(20), nullable=False, unique=True, index=True)

    # Anzeigename, z. B. "Einweisungskurs 2".
    name = db.Column(db.String(100), nullable=False)

    # Anzahl enthaltener Ausbildungssprünge (festes Fachmodell).
    # 0 bedeutet: Kurs ohne Sprungkontingent (z. B. Freifallkurs/Refresh).
    jumps = db.Column(db.Integer, nullable=False, default=0)

    # Zugeordneter Schülerstatus, z. B. "Schüler Ek 2".
    # AFF verwendet eine kommaseparierte Liste ("Schueler-Aff-2,Schueler-Aff-1").
    student_status = db.Column(db.String(50), nullable=False, default="")

    # Aktiv/Inaktiv (nur aktive Kurse werden zur Auswahl angeboten).
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    # Sortierung in Listen/Preismatrix.
    sort_order = db.Column(db.Integer, nullable=False, default=100)

    prices = db.relationship(
        "CoursePrice",
        back_populates="course",
        cascade="save-update, merge",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<Course {self.code} jumps={self.jumps}>"


class CoursePrice(db.Model):
    __tablename__ = "course_price"

    id = db.Column(db.Integer, primary_key=True)

    period_id = db.Column(
        db.Integer,
        db.ForeignKey("billing_price_period.id"),
        nullable=False,
        index=True,
    )
    course_id = db.Column(
        db.Integer,
        db.ForeignKey("course.id"),
        nullable=False,
        index=True,
    )

    # Pauschalpreis (Brutto) je Periode – unabhängig von der Absprunghöhe.
    price_eur = db.Column(db.Numeric(10, 2), nullable=False, default=0)

    # MwSt-Satz in Prozent, z. B. 0.00 / 7.00 / 19.00.
    vat_rate = db.Column(
        db.Numeric(5, 2),
        nullable=False,
        default=Decimal("0.00"),
    )

    period = db.relationship("BillingPricePeriod")
    course = db.relationship("Course", back_populates="prices")

    __table_args__ = (
        db.UniqueConstraint(
            "period_id",
            "course_id",
            name="uq_course_price_period_course",
        ),
    )

    def __repr__(self) -> str:
        return f"<CoursePrice period={self.period_id} course={self.course_id} {self.price_eur}>"


# EOF
