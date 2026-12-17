# C:\manifest_fallschirm\app\services\jump_balance.py
"""Kursbezogene Sprungzählung (Phase 6).

Ermittelt je Person und Ausbildungskurs das durch vollständige, endgültige und
nicht stornierte Kursrechnungen freigegebene Sprungkontingent sowie den
tatsächlich verbrauchten Anteil aus gespeicherten ``LoadEntry``-Einträgen.

Fachregeln:
- Kontingente werden **je Kursstatus getrennt** gezählt (kein globales FIFO).
- Nur vollständige Kursrechnungen (``course_ek1``/``course_ek2``/
  ``course_ergaenz``/``course_gk``) geben Sprünge frei; Anzahlungen nicht.
- Ein gespeicherter Sprung zählt als verbraucht (Load muss nicht durchgeführt sein).
- Normale ``Schüler``-Sprünge verbrauchen kein Kurskontingent.
- AFF ist in Phase 6 ausdrücklich nicht Teil dieser Zählung.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Iterable, Optional

from sqlalchemy import func

from app import db
from app.helpers.status_code import normalize_status_code
from app.models.course import Course
from app.models.invoice import Invoice
from app.models.invoice_item import InvoiceItem
from app.models.load_entry import LoadEntry
from app.models.person import Person

PHASE6_QUOTA_CODES: tuple[str, ...] = (
    "course_ek1",
    "course_ek2",
    "course_ergaenz",
    "course_gk",
)

_FALLBACK_JUMPS = {
    "course_ek1": 1,
    "course_ek2": 2,
    "course_ergaenz": 4,
    "course_gk": 6,
}
_FALLBACK_STATUS = {
    "course_ek1": "Schüler Ek 1",
    "course_ek2": "Schüler Ek 2",
    "course_ergaenz": "Schüler Ergänz 4",
    "course_gk": "Schüler GK 6",
}


@dataclass(frozen=True)
class CourseQuota:
    course_code: str
    course_name: str
    entitlement: int
    consumed: int

    @property
    def remaining(self) -> int:
        return max(0, int(self.entitlement) - int(self.consumed))

    @property
    def exhausted(self) -> bool:
        return self.remaining <= 0

    @property
    def available(self) -> bool:
        return self.remaining > 0


def _course(course_code: str) -> Optional[Course]:
    return Course.query.filter_by(code=course_code).first()


def _course_jumps(course_code: str) -> int:
    course = _course(course_code)
    if course is not None:
        try:
            return int(course.jumps or 0)
        except Exception:
            return 0
    return int(_FALLBACK_JUMPS.get(course_code, 0))


def _course_statuses(course_code: str) -> frozenset[str]:
    course = _course(course_code)
    raw = (course.student_status if course is not None else _FALLBACK_STATUS.get(course_code, "")) or ""
    statuses = {
        normalize_status_code(part.strip())
        for part in raw.split(",")
        if part and part.strip()
    }
    return frozenset(statuses - {""})


def get_entitlement_jumps(person_id: int, course_code: str) -> int:
    """Durch vollständige, finale, nicht stornierte Kursrechnungen freigegebene Sprünge."""
    if not person_id or course_code not in PHASE6_QUOTA_CODES:
        return 0
    invoice_count = (
        db.session.query(func.count(InvoiceItem.id))
        .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
        .filter(
            Invoice.person_id == int(person_id),
            Invoice.stage == "final",
            Invoice.is_deleted.is_(False),
            InvoiceItem.item_source == "manual",
            InvoiceItem.manual_position_code == course_code,
        )
        .scalar()
    )
    return _course_jumps(course_code) * int(invoice_count or 0)


def get_consumed_jumps(person_id: int, course_code: str) -> int:
    """Anzahl gespeicherter Einträge im Kursstatus der Person (unabhängig vom Load-Status)."""
    statuses = _course_statuses(course_code)
    if not person_id or not statuses:
        return 0
    rows = (
        db.session.query(LoadEntry.status_code)
        .filter(LoadEntry.person_id == int(person_id))
        .all()
    )
    return sum(
        1
        for (status_code,) in rows
        if normalize_status_code(status_code) in statuses
    )


def get_course_quota(person_id: int, course_code: str) -> CourseQuota:
    course = _course(course_code)
    return CourseQuota(
        course_code=course_code,
        course_name=(course.name if course is not None else course_code),
        entitlement=get_entitlement_jumps(person_id, course_code),
        consumed=get_consumed_jumps(person_id, course_code),
    )


def get_course_quotas(person_id: int) -> dict[str, CourseQuota]:
    return {code: get_course_quota(person_id, code) for code in PHASE6_QUOTA_CODES}


def _course_code_for_status(status_code: str) -> Optional[str]:
    canon = normalize_status_code(status_code)
    if not canon:
        return None
    for code in PHASE6_QUOTA_CODES:
        if canon in _course_statuses(code):
            return code
    return None


def validate_course_quota_for_save(
    existing_entries: Iterable[tuple[int, int, str]],
    desired_entries: Iterable[tuple[int, int, str]],
) -> Optional[str]:
    """Prüft das Kurskontingent für einen Speichervorgang.

    ``existing_entries``: (seat, person_id, status_code) der aktuell gespeicherten,
    editierbaren Einträge des Loads (bezahlte Sitze ausgenommen, da unverändert).
    ``desired_entries``: (seat, person_id, status_code) nach dem Speichern.

    Ein Überschreiten wird nur verhindert, wenn der Speichervorgang den Verbrauch
    eines Kursstatus **erhöht**. Bereits historisch über dem Kontingent liegende
    Daten werden nicht blockiert, solange sie nicht weiter erhöht werden.
    """
    existing_counts: Counter[tuple[int, str]] = Counter()
    for _seat, person_id, status_code in existing_entries:
        if person_id is None:
            continue
        existing_counts[(int(person_id), normalize_status_code(status_code))] += 1

    desired_counts: Counter[tuple[int, str]] = Counter()
    for _seat, person_id, status_code in desired_entries:
        if person_id is None:
            continue
        desired_counts[(int(person_id), normalize_status_code(status_code))] += 1

    for (person_id, canon_status), desired_n in desired_counts.items():
        course_code = _course_code_for_status(canon_status)
        if course_code is None:
            continue
        existing_n = existing_counts.get((person_id, canon_status), 0)
        entitlement = get_entitlement_jumps(person_id, course_code)
        consumed_db = get_consumed_jumps(person_id, course_code)
        consumed_after = consumed_db - existing_n + desired_n
        allowed = max(entitlement, consumed_db)
        if consumed_after <= allowed:
            continue

        person = db.session.get(Person, person_id)
        name = (person.full_name if person is not None else "").strip()
        course = _course(course_code)
        course_name = course.name if course is not None else course_code
        if entitlement <= 0:
            reason = f"für {course_name} liegt keine gültige vollständige Kursrechnung vor"
        else:
            reason = (
                f"das Kontingent für {course_name} ist erschöpft "
                f"({consumed_db}/{entitlement} verbraucht)"
            )
        prefix = f"{name}: " if name else ""
        return (
            f"{prefix}Der Status '{canon_status}' kann nicht gespeichert werden, "
            f"weil {reason}."
        )
    return None
