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

CLASSIC_STUDENT_STATUS = "Schüler"
CLASSIC_WARNING_NO_COURSE = (
    "Für diese Person sind keine Ausbildungskurse in der Anwendung dokumentiert. "
    "Bitte prüfen, ob die Auswahl als Schüler korrekt ist."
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


def classic_status_course_map() -> dict[str, str]:
    """Kanonischer Kursstatus -> Kurskennung aus der bestehenden Kursdefinition."""
    mapping: dict[str, str] = {}
    for course_code in PHASE6_QUOTA_CODES:
        for status_code in _course_statuses(course_code):
            mapping[status_code] = course_code
    return mapping


def classic_status_is_available(
    quotas: dict[str, CourseQuota],
    status_code: str,
    status_course_map: dict[str, str] | None = None,
) -> bool:
    """Dropdown-Regel für klassische Ausbildungskurse und den Status Schüler.

    - Kursstatus nur mit gültiger Kursrechnung und Restkontingent.
    - ``Schüler`` nur, wenn kein klassischer Kurs gebucht ist oder alle
      gebuchten Kurskontingente verbraucht sind.
    - Alle anderen Statusgruppen bleiben unberührt (True).
    """
    canon = normalize_status_code(status_code)
    if canon == CLASSIC_STUDENT_STATUS:
        booked = [q for q in quotas.values() if int(q.entitlement) > 0]
        return not booked or all(int(q.remaining) <= 0 for q in booked)
    if status_course_map is not None:
        course_code = status_course_map.get(canon)
    else:
        course_code = _course_code_for_status(canon)
    if course_code is None:
        return True
    quota = quotas.get(course_code)
    return bool(
        quota is not None
        and int(quota.entitlement) > 0
        and int(quota.remaining) > 0
    )


def classic_preselection_candidates(
    quotas: dict[str, CourseQuota],
    status_course_map: dict[str, str] | None = None,
) -> list[str]:
    """Empfehlungskandidaten aus der bestehenden klassischen Statusfreigabe.

    Die Funktion verändert weder Kontingente noch Dropdown-Filter. Sie liefert
    alle offenen Kursstatus; nur wenn keiner offen ist, kommt der bereits durch
    ``classic_status_is_available`` freigegebene normale Schülerstatus hinzu.
    """
    mapping = status_course_map or classic_status_course_map()
    course_order = {code: index for index, code in enumerate(PHASE6_QUOTA_CODES)}
    ordered_statuses = sorted(
        mapping.items(),
        key=lambda item: (course_order.get(item[1], len(course_order)), item[0]),
    )
    candidates = [
        status_code
        for status_code, _course_code in ordered_statuses
        if classic_status_is_available(quotas, status_code, mapping)
    ]
    if candidates:
        return candidates
    if classic_status_is_available(quotas, CLASSIC_STUDENT_STATUS, mapping):
        return [CLASSIC_STUDENT_STATUS]
    return []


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

    quotas_by_person: dict[int, dict[str, CourseQuota]] = {}

    def quotas_for(person_id: int) -> dict[str, CourseQuota]:
        if person_id not in quotas_by_person:
            quotas_by_person[person_id] = get_course_quotas(person_id)
        return quotas_by_person[person_id]

    for (person_id, canon_status), desired_n in desired_counts.items():
        course_code = _course_code_for_status(canon_status)
        if course_code is None:
            continue
        existing_n = existing_counts.get((person_id, canon_status), 0)
        quota = quotas_for(person_id).get(course_code)
        entitlement = int(quota.entitlement) if quota is not None else 0
        consumed_db = int(quota.consumed) if quota is not None else 0
        course_name = quota.course_name if quota is not None else course_code
        consumed_after = consumed_db - existing_n + desired_n
        allowed = max(entitlement, consumed_db)
        if consumed_after <= allowed:
            continue

        person = db.session.get(Person, person_id)
        name = (person.full_name if person is not None else "").strip()
        if entitlement <= 0:
            reason = (
                f"für {course_name} keine gültige vollständige Kursrechnung "
                "vorliegt"
            )
        else:
            reason = (
                f"das Sprungkontingent für {course_name} bereits verbraucht ist "
                f"({consumed_db}/{entitlement} genutzt)"
            )
        prefix = f"{name}: " if name else ""
        return (
            f"{prefix}Der Status '{canon_status}' kann nicht gespeichert werden, "
            f"weil {reason}."
        )

    for (person_id, canon_status), desired_n in desired_counts.items():
        if canon_status != CLASSIC_STUDENT_STATUS:
            continue
        existing_n = existing_counts.get((person_id, canon_status), 0)
        if desired_n <= existing_n:
            continue
        open_quotas = [
            quota
            for quota in quotas_for(person_id).values()
            if int(quota.entitlement) > 0 and int(quota.remaining) > 0
        ]
        if not open_quotas:
            continue
        person = db.session.get(Person, person_id)
        name = (person.full_name if person is not None else "").strip()
        prefix = f"{name}: " if name else ""
        details = ", ".join(
            f"{quota.course_name} ({quota.remaining} offen)" for quota in open_quotas
        )
        return (
            f"{prefix}Der Status '{CLASSIC_STUDENT_STATUS}' kann nicht gespeichert "
            f"werden, weil noch offene Ausbildungskurs-Sprünge vorhanden sind: "
            f"{details}."
        )
    return None


# ============================================================
# AFF-Kontingent (Phase 7)
# ============================================================
AFF_COURSE_CODE = "course_aff"
AFF_STATUS_2 = "Schueler-Aff-2"
AFF_STATUS_1 = "Schueler-Aff-1"
AFF_STATUS_CODES: tuple[str, ...] = (AFF_STATUS_2, AFF_STATUS_1)
AFF_TOTAL_JUMPS = 7
AFF_PHASE2_JUMPS = 3
AFF_PHASE1_JUMPS = 4


def aff_repeat_available(*, entitlement: int, regular_2: int, regular_1: int) -> bool:
    """Wiederholung wählbar: gültiger Kurs und mindestens ein gespeicherter
    regulärer AFF-Kurssprung vorhanden (AFF-1/AFF-2 unabhängig)."""
    return int(entitlement) > 0 and (int(regular_2) + int(regular_1)) > 0


@dataclass(frozen=True)
class AffQuota:
    entitlement: int
    regular_2: int
    regular_1: int
    repeat_2: int
    repeat_1: int
    single_2: int = 0
    single_1: int = 0

    @property
    def has_invoice(self) -> bool:
        return int(self.entitlement) > 0

    @property
    def phase2_capacity(self) -> int:
        return min(AFF_PHASE2_JUMPS, int(self.entitlement))

    @property
    def phase2_remaining(self) -> int:
        return max(0, self.phase2_capacity - int(self.regular_2))

    @property
    def phase1_capacity(self) -> int:
        completed_2 = min(int(self.regular_2), AFF_PHASE2_JUMPS)
        return min(AFF_PHASE1_JUMPS, max(0, int(self.entitlement) - completed_2))

    @property
    def phase1_remaining(self) -> int:
        return max(0, self.phase1_capacity - int(self.regular_1))

    @property
    def total_remaining(self) -> int:
        return max(0, int(self.entitlement) - int(self.regular_2) - int(self.regular_1))

    @property
    def regular_completed(self) -> bool:
        return self.has_invoice and self.total_remaining <= 0

    @property
    def next_regular_status(self) -> Optional[str]:
        """Nächster regulärer AFF-Status aus den vorhandenen Phasenresten."""
        if not self.has_invoice or self.regular_completed:
            return None
        if self.phase2_remaining > 0:
            return AFF_STATUS_2
        if self.phase1_remaining > 0:
            return AFF_STATUS_1
        return None

    @property
    def repeat_count(self) -> int:
        return int(self.repeat_2) + int(self.repeat_1)

    @property
    def single_count(self) -> int:
        return int(self.single_2) + int(self.single_1)

    @property
    def paid_count(self) -> int:
        return self.repeat_count + self.single_count

    @property
    def repeat_available(self) -> bool:
        return aff_repeat_available(
            entitlement=self.entitlement,
            regular_2=self.regular_2,
            regular_1=self.regular_1,
        )


def get_aff_entitlement(person_id: int) -> int:
    """Reguläre AFF-Sprünge aus vollständigen, finalen, nicht stornierten AFF-Rechnungen."""
    if not person_id:
        return 0
    invoice_count = (
        db.session.query(func.count(InvoiceItem.id))
        .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
        .filter(
            Invoice.person_id == int(person_id),
            Invoice.stage == "final",
            Invoice.is_deleted.is_(False),
            InvoiceItem.item_source == "manual",
            InvoiceItem.manual_position_code == AFF_COURSE_CODE,
        )
        .scalar()
    )
    return AFF_TOTAL_JUMPS * int(invoice_count or 0)


def _aff_counts(person_id: int) -> tuple[int, int, int, int, int, int]:
    rows = (
        db.session.query(
            LoadEntry.status_code,
            LoadEntry.is_aff_repeat,
            LoadEntry.is_aff_single,
        )
        .filter(LoadEntry.person_id == int(person_id))
        .all()
    )
    regular_2 = regular_1 = repeat_2 = repeat_1 = single_2 = single_1 = 0
    for status_code, is_repeat, is_single in rows:
        canon = normalize_status_code(status_code)
        repeat = bool(is_repeat)
        single = bool(is_single) and not repeat
        if canon == AFF_STATUS_2:
            if single:
                single_2 += 1
            elif repeat:
                repeat_2 += 1
            else:
                regular_2 += 1
        elif canon == AFF_STATUS_1:
            if single:
                single_1 += 1
            elif repeat:
                repeat_1 += 1
            else:
                regular_1 += 1
    return regular_2, regular_1, repeat_2, repeat_1, single_2, single_1


def get_aff_quota(person_id: int) -> AffQuota:
    regular_2, regular_1, repeat_2, repeat_1, single_2, single_1 = _aff_counts(
        person_id
    )
    return AffQuota(
        entitlement=get_aff_entitlement(person_id),
        regular_2=regular_2,
        regular_1=regular_1,
        repeat_2=repeat_2,
        repeat_1=repeat_1,
        single_2=single_2,
        single_1=single_1,
    )



def validate_aff_quota_for_save(
    existing_entries: Iterable[tuple[int, int, str, bool]],
    desired_entries: Iterable[tuple[int, int, str, bool]],
) -> Optional[str]:
    """Prüft das reguläre AFF-Kontingent und die AFF-Phasenreihenfolge.

    Tupel: (seat, person_id, status_code, is_aff_repeat, is_aff_single).
    - regulär: Kontingentverbrauch, Kursrechnung + Reihenfolge erforderlich
    - repeat: Matrixpreis, Kursrechnung erforderlich, kein Kontingent, keine Phase
    - single: Matrixpreis, ohne Kursrechnung, kein Kontingent, keine Phase
    Geprüft werden nur **Erhöhungen** gegenüber dem bestehenden Zustand, damit
    historische Bestände nicht nachträglich blockiert werden.
    """
    existing_counts: Counter[tuple[int, str, str]] = Counter()
    for entry in existing_entries:
        _seat, person_id, status_code, is_repeat = entry[:4]
        is_single = bool(entry[4]) if len(entry) > 4 else False
        if person_id is None:
            continue
        canon = normalize_status_code(status_code)
        if canon in AFF_STATUS_CODES:
            kind = "repeat" if is_repeat else ("single" if is_single else "regular")
            existing_counts[(int(person_id), canon, kind)] += 1

    desired_counts: Counter[tuple[int, str, str]] = Counter()
    for entry in desired_entries:
        _seat, person_id, status_code, is_repeat = entry[:4]
        is_single = bool(entry[4]) if len(entry) > 4 else False
        if person_id is None:
            continue
        canon = normalize_status_code(status_code)
        if canon in AFF_STATUS_CODES:
            kind = "repeat" if is_repeat else ("single" if is_single else "regular")
            desired_counts[(int(person_id), canon, kind)] += 1

    person_ids = {pid for pid, _status, _kind in desired_counts}
    for person_id in person_ids:
        ent = get_aff_entitlement(person_id)
        reg2_db, reg1_db, _r2, _r1, _s2, _s1 = _aff_counts(person_id)

        def existing(status: str, kind: str) -> int:
            return existing_counts.get((person_id, status, kind), 0)

        def desired(status: str, kind: str) -> int:
            return desired_counts.get((person_id, status, kind), 0)

        def increase(status: str, kind: str) -> bool:
            return desired(status, kind) > existing(status, kind)

        reg2_after = (
            reg2_db - existing(AFF_STATUS_2, "regular") + desired(AFF_STATUS_2, "regular")
        )
        reg1_after = (
            reg1_db - existing(AFF_STATUS_1, "regular") + desired(AFF_STATUS_1, "regular")
        )

        def fail(reason: str) -> str:
            person = db.session.get(Person, person_id)
            name = (person.full_name if person is not None else "").strip()
            prefix = f"{name}: " if name else ""
            return f"{prefix}Der AFF-Sprung kann nicht gespeichert werden, weil {reason}."

        regular_increase = (
            increase(AFF_STATUS_2, "regular") or increase(AFF_STATUS_1, "regular")
        )
        repeat_increase = (
            increase(AFF_STATUS_2, "repeat") or increase(AFF_STATUS_1, "repeat")
        )
        single_increase = (
            increase(AFF_STATUS_2, "single") or increase(AFF_STATUS_1, "single")
        )
        if not (regular_increase or repeat_increase or single_increase):
            continue

        # Reguläre AFF-Kurssprünge benötigen eine gültige AFF-Kursrechnung.
        if regular_increase and ent <= 0:
            return fail("keine gültige vollständige AFF-Kursrechnung vorliegt")

        # Wiederholungen setzen einen gebuchten AFF-Kurs und mindestens einen
        # gespeicherten regulären AFF-Kurssprung voraus.
        if repeat_increase and ent <= 0:
            return fail(
                "eine AFF-Wiederholung eine gültige vollständige AFF-Kursrechnung "
                "voraussetzt (ohne Kurs bitte einzelner kostenpflichtiger AFF-Sprung)"
            )
        if repeat_increase and not aff_repeat_available(
            entitlement=ent, regular_2=reg2_db, regular_1=reg1_db
        ):
            return fail(
                "eine AFF-Wiederholung erst nach einem gespeicherten regulären "
                "AFF-Kurssprung möglich ist"
            )

        # Einzelne kostenpflichtige AFF-Sprünge sind ohne Kurs zulässig und
        # verbrauchen kein reguläres Kontingent.

        # Reguläre AFF-2-Sprünge: maximal drei.
        if increase(AFF_STATUS_2, "regular"):
            cap2 = min(AFF_PHASE2_JUMPS, ent)
            if reg2_after > max(cap2, reg2_db):
                return fail(
                    f"das reguläre AFF-2-Kontingent erschöpft ist "
                    f"(maximal {AFF_PHASE2_JUMPS} Sprünge mit zwei AFF-Lehrern)."
                )

        # Reguläre AFF-1-Sprünge: erst nach der AFF-2-Phase, maximal vier.
        if increase(AFF_STATUS_1, "regular"):
            if reg2_after < min(AFF_PHASE2_JUMPS, ent):
                return fail(
                    "zuerst die drei regulären AFF-2-Sprünge absolviert werden müssen."
                )
            cap1 = min(AFF_PHASE1_JUMPS, max(0, ent - min(reg2_after, AFF_PHASE2_JUMPS)))
            if reg1_after > max(cap1, reg1_db):
                return fail(
                    f"das reguläre AFF-1-Kontingent erschöpft ist "
                    f"(maximal {AFF_PHASE1_JUMPS} Sprünge mit einem AFF-Lehrer)."
                )

        if regular_increase and reg2_after + reg1_after > max(ent, reg2_db + reg1_db):
            return fail("das reguläre AFF-Gesamtkontingent überschritten würde.")

        # Wiederholungen und Einzelsprünge verbrauchen kein Kontingent und sind
        # unabhängig vom aktuellen AFF-Ausbildungsabschnitt zulässig.
    return None



AFF_WARNING_NO_COURSE = (
    "Kein AFF-Kurs vorhanden. Soll dennoch ein AFF-Sprung eingetragen werden?"
)
AFF_WARNING_COMPLETED = (
    "AFF-Kurs abgeschlossen. Soll dennoch ein weiterer AFF-Sprung eingetragen werden?"
)


def get_aff_repeat_warning_for_save(
    existing_entries: Iterable[tuple],
    desired_entries: Iterable[tuple],
    confirmed_seats: Iterable[int] | None = None,
) -> Optional[str]:
    """Liefert die Warnung für unbestätigte kostenpflichtige AFF-Sprünge.

    Tupel: (seat, person_id, status_code, is_aff_repeat[, is_aff_single]).
    Warnungen gelten nur für ``is_aff_repeat=True``:
    - keine gültige AFF-Kursrechnung vorhanden
    - reguläres AFF-Kontingent (nach diesem Speichervorgang) vollständig verbraucht

    Unveränderte Wiederholungen (gleicher Sitz, Person, Status) werden nicht
    erneut gemeldet, damit historische Einträge bearbeitbar bleiben.
    Bereits bestätigte Sitze (``confirmed_seats``) werden nicht erneut gemeldet.
    Es wird höchstens eine Warnung zurückgegeben (keine Doppelmeldung).
    """
    confirmed = {int(seat) for seat in (confirmed_seats or set())}

    existing_regular: Counter[tuple[int, str]] = Counter()
    existing_repeat: set[tuple[int, int, str]] = set()
    for entry in existing_entries:
        seat, person_id, status_code, is_repeat = entry[:4]
        if person_id is None:
            continue
        canon = normalize_status_code(status_code)
        if canon not in AFF_STATUS_CODES:
            continue
        if is_repeat:
            existing_repeat.add((int(seat), int(person_id), canon))
        else:
            existing_regular[(int(person_id), canon)] += 1

    desired_regular: Counter[tuple[int, str]] = Counter()
    repeat_seats: list[tuple[int, int, str]] = []
    for entry in desired_entries:
        seat, person_id, status_code, is_repeat = entry[:4]
        if person_id is None:
            continue
        canon = normalize_status_code(status_code)
        if canon not in AFF_STATUS_CODES:
            continue
        if is_repeat:
            repeat_seats.append((int(seat), int(person_id), canon))
        else:
            desired_regular[(int(person_id), canon)] += 1

    if not repeat_seats:
        return None

    for seat, person_id, canon in repeat_seats:
        if seat in confirmed:
            continue
        if (seat, person_id, canon) in existing_repeat:
            continue
        entitlement = get_aff_entitlement(person_id)
        reg2_db, reg1_db, _r2, _r1, _s2, _s1 = _aff_counts(person_id)
        reg2_after = (
            reg2_db
            - existing_regular[(person_id, AFF_STATUS_2)]
            + desired_regular[(person_id, AFF_STATUS_2)]
        )
        reg1_after = (
            reg1_db
            - existing_regular[(person_id, AFF_STATUS_1)]
            + desired_regular[(person_id, AFF_STATUS_1)]
        )
        if entitlement <= 0:
            return AFF_WARNING_NO_COURSE
        if reg2_after + reg1_after >= entitlement:
            return AFF_WARNING_COMPLETED
    return None
