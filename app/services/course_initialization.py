# C:\manifest_fallschirm\app\services\course_initialization.py
"""
Sichere, separat ausführbare Initialisierung der Ausbildungskurse (Phase 1).

Zweck:
- In BESTEHENDEN Datenbanken die sieben Kursdefinitionen (`course`) und je einen
  editierbaren Ausgangspreis (`course_price`) anlegen.
- NICHT automatisch beim App-Start. Der Aufruf erfolgt ausschließlich kontrolliert
  (Datensicherung + abgestimmte Ziel-Preisperiode + Freigabe).

Harte Schutzregeln (verbindlich):
- Schreibt ausschließlich in `course` und `course_price`.
- Verändert NIEMALS `billing_price_period`, `billing_price`, `billing_orga_*`,
  `invoice`, `invoice_item`, `load`, `load_entry`, `person`.
- Legt KEINE neue Preisperiode an und aktiviert KEINE Preisperiode.
- Überschreibt KEINE vorhandenen Kurse oder Kurspreise.
- Wählt KEINE Preisperiode anhand "neuestes valid_from" aus. Ohne eindeutige,
  ausdrücklich angegebene Zielperiode bricht die Funktion kontrolliert ab.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Optional

from sqlalchemy import inspect

from app import db
from app.models.billing_config import BillingPricePeriod
from app.models.course import Course, CoursePrice


class CourseInitializationError(RuntimeError):
    """Kontrollierter Abbruch der Kursinitialisierung (verständliche Meldung)."""


@dataclass
class CourseInitResult:
    period_id: int
    period_name: str
    dry_run: bool = False
    courses_created: list[str] = field(default_factory=list)
    courses_existing: list[str] = field(default_factory=list)
    prices_created: list[str] = field(default_factory=list)
    prices_existing: list[str] = field(default_factory=list)

    def format(self) -> str:
        verb = "WÜRDE anlegen" if self.dry_run else "angelegt"
        lines = [
            f"Kursinitialisierung – Zielperiode {self.period_id} ({self.period_name})"
            + ("  [DRY-RUN]" if self.dry_run else ""),
            f"  Kurse {verb}: {len(self.courses_created)}"
            + (f" {self.courses_created}" if self.courses_created else ""),
            f"  Kurse bereits vorhanden: {len(self.courses_existing)}",
            f"  Kurspreise {verb}: {len(self.prices_created)}"
            + (f" {self.prices_created}" if self.prices_created else ""),
            f"  Kurspreise bereits vorhanden: {len(self.prices_existing)}",
        ]
        return "\n".join(lines)


def _known_course_data():
    # Datenquelle bleibt der bestehende, single-source Seed (keine Duplizierung).
    from app.services.neutral_install_seed import _COURSES, _COURSE_PRICES

    return _COURSES, _COURSE_PRICES


def _period_is_active_today(period: BillingPricePeriod, today_: date) -> bool:
    if period.valid_from and period.valid_from > today_:
        return False
    if period.valid_to and period.valid_to < today_:
        return False
    return True


def _tables_present() -> bool:
    try:
        names = set(inspect(db.engine).get_table_names())
    except Exception as exc:  # pragma: no cover - defensive
        raise CourseInitializationError(
            f"Tabellenstand konnte nicht geprüft werden: {exc}"
        ) from exc
    return {"course", "course_price"} <= names


def _resolve_target_period(
    period_id: Optional[int],
    period_name: Optional[str],
    today_: date,
) -> BillingPricePeriod:
    if period_id is not None:
        period = db.session.get(BillingPricePeriod, int(period_id))
        if period is None:
            raise CourseInitializationError(
                f"Preisperiode id={period_id} existiert nicht."
            )
        return period

    if period_name:
        matches = BillingPricePeriod.query.filter_by(name=period_name).all()
        if len(matches) == 1:
            return matches[0]
        if not matches:
            raise CourseInitializationError(
                f"Preisperiode '{period_name}' existiert nicht."
            )
        raise CourseInitializationError(
            f"Preisperiode '{period_name}' ist mehrdeutig ({len(matches)} Treffer). "
            "Bitte period_id angeben."
        )

    # Ohne ausdrückliche Angabe: nur bei EXAKT einer heute gültigen Periode wählen.
    valid = [
        p for p in BillingPricePeriod.query.order_by(BillingPricePeriod.id.asc()).all()
        if _period_is_active_today(p, today_)
    ]
    if len(valid) == 1:
        return valid[0]
    if not valid:
        raise CourseInitializationError(
            "Keine heute gültige Preisperiode gefunden. Bitte Zielperiode "
            "(period_id) ausdrücklich angeben."
        )
    listing = ", ".join(f"{p.id}: {p.name}" for p in valid)
    raise CourseInitializationError(
        "Mehrere heute gültige Preisperioden gefunden – keine willkürliche Auswahl: "
        f"{listing}. Bitte period_id ausdrücklich angeben."
    )


def _log(message: str) -> None:
    try:
        from flask import current_app

        current_app.logger.info(message)
    except Exception:  # pragma: no cover - outside app context
        import logging

        logging.getLogger("manifest.course_init").info(message)


def initialize_courses(
    *,
    period_id: Optional[int] = None,
    period_name: Optional[str] = None,
    dry_run: bool = False,
    today: Optional[date] = None,
) -> CourseInitResult:
    """Legt fehlende Ausbildungskurse und Kurspreise in einer Zielperiode an.

    Idempotent: prüft jeden Kurs einzeln (per `code`) und jeden Kurspreis per
    (Kurs, Periode). Vorhandene Daten werden NIE überschrieben.

    Erfordert einen aktiven Flask-App-Kontext. Schreibt nur `course`/`course_price`.
    """
    if not _tables_present():
        raise CourseInitializationError(
            "Die Tabellen 'course'/'course_price' fehlen. Bitte zuerst die "
            "Schema-Migration (20261216_course_tables) anwenden – es wurden "
            "keine Daten geschrieben."
        )

    today_ = today or date.today()
    period = _resolve_target_period(period_id, period_name, today_)
    courses_data, prices_data = _known_course_data()

    # Bestand lesend ermitteln.
    existing_courses = {c.code: c for c in Course.query.all()}
    # Kurscodes, die bereits einen Preis in der Zielperiode besitzen.
    existing_price_codes = {
        row[0]
        for row in (
            db.session.query(Course.code)
            .join(CoursePrice, CoursePrice.course_id == Course.id)
            .filter(CoursePrice.period_id == period.id)
            .all()
        )
    }

    result = CourseInitResult(
        period_id=period.id, period_name=period.name, dry_run=dry_run
    )
    for code, _name, _jumps, _status, _sort in courses_data:
        if code in existing_courses:
            result.courses_existing.append(code)
        else:
            result.courses_created.append(code)

    for code, _price, _vat in prices_data:
        if code in existing_price_codes:
            result.prices_existing.append(code)
        else:
            result.prices_created.append(code)

    if dry_run:
        _log(result.format())
        return result

    try:
        # 1) Fehlende Kursdefinitionen anlegen (nur fehlende Codes).
        for code, name, jumps, student_status, sort_order in courses_data:
            if code in existing_courses:
                continue
            db.session.add(
                Course(
                    code=code,
                    name=name,
                    jumps=jumps,
                    student_status=student_status,
                    is_active=True,
                    sort_order=sort_order,
                )
            )
        db.session.flush()

        # 2) Fehlende Kurspreise der Zielperiode anlegen (Kurs-/Periodenpaar).
        code_to_id = {c.code: c.id for c in Course.query.all()}
        for code, price_eur, vat_rate in prices_data:
            if code in existing_price_codes:
                continue
            course_id = code_to_id.get(code)
            if course_id is None:  # pragma: no cover - defensive
                continue
            db.session.add(
                CoursePrice(
                    period_id=period.id,
                    course_id=course_id,
                    price_eur=Decimal(price_eur),
                    vat_rate=Decimal(vat_rate),
                )
            )
        db.session.flush()
        db.session.commit()
    except Exception:
        db.session.rollback()
        raise

    _log(result.format())
    return result
