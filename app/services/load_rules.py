"""Fachregeln fuer die Belegung eines Loads."""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from functools import lru_cache
from itertools import combinations
from typing import Optional, Sequence

from app.helpers.status_code import normalize_status_code


TEACHER_STATUS = "Lehrer"
STUDENT_STATUSES = frozenset(
    {"Schüler", "Schüler Ek 1", "Schüler Ek 2", "Schüler Ergänz 4", "Schüler GK 6"}
)
MAX_EXTRA_SEATS_PER_LOAD = 4
MAX_INSTRUCTION_SEAT_DISTANCE = 3


def _is_aff_teacher_status(code: str) -> bool:
    return (code or "").strip().upper() == "AFF-LEHRER"


def _aff_student_level(code: str) -> int:
    raw = (code or "").strip().upper().replace("Ü", "UE")
    compact = (
        raw
        .replace("_", "")
        .replace("-", "")
        .replace(" ", "")
        .replace(".", "")
    )
    if "SCHUELERAFF2" in compact:
        return 2
    if "SCHUELERAFF1" in compact:
        return 1
    return 0


@dataclass(frozen=True)
class RuleSeat:
    seat: int
    person_id: Optional[int]
    status: str
    is_special_status: bool = False


@dataclass(frozen=True)
class InstructionAssignment:
    blocks: tuple[tuple[RuleSeat, ...], ...]
    secondary_students: tuple[RuleSeat, ...]


class LoadValidationState(str, Enum):
    VALID = "valid"
    INVALID = "invalid"


@dataclass(frozen=True)
class LoadRuleViolation:
    code: str
    details: tuple[tuple[str, str], ...] = ()
    seat_numbers: tuple[int, ...] = ()
    person_ids: tuple[int, ...] = ()
    block_ids: tuple[str, ...] = ()
    severity: str = "ERROR"


@dataclass(frozen=True)
class CompleteLoadValidationResult:
    state: LoadValidationState
    violations: tuple[LoadRuleViolation, ...]
    entries: tuple[RuleSeat, ...]
    base_capacity: int
    capacity_override: Optional[int]
    has_tandem_block: bool
    has_aff_instruction_block: bool


def _load_rule_violation(
    code: str,
    entries: Sequence[RuleSeat] = (),
    *,
    details: tuple[tuple[str, str], ...] = (),
    seat_numbers: Sequence[int] = (),
    block_type: Optional[str] = None,
) -> LoadRuleViolation:
    participants = tuple(entries)
    seats = tuple(sorted(
        {int(entry.seat) for entry in participants}
        | {int(seat) for seat in seat_numbers}
    ))
    people = tuple(sorted({
        int(entry.person_id)
        for entry in participants
        if entry.person_id is not None
    }))
    block_ids = (
        (f"{block_type}:{'-'.join(str(seat) for seat in seats)}",)
        if block_type and seats
        else ()
    )
    return LoadRuleViolation(
        code=code,
        details=details,
        seat_numbers=seats,
        person_ids=people,
        block_ids=block_ids,
    )


def _validate_filler_rules(
    entries: Sequence[RuleSeat],
    base_capacity: int,
    *,
    legacy: bool,
    has_tandem_block: bool,
    has_aff_instruction_block: bool,
    has_instruction_block: bool,
    teacher_without_student: bool,
) -> tuple[LoadRuleViolation, ...]:
    filler_statuses = {
        "Auffüller Verein",
        "Auffüller Gast",
        "Auffüller Partner-Verein",
    }
    invalid_status_entries = [
        entry
        for entry in entries
        if entry.status.strip().startswith("Auffüller")
        and entry.status not in filler_statuses
    ]
    invalid_statuses = sorted({
        entry.status for entry in invalid_status_entries
    })
    violations = []
    if invalid_statuses:
        violations.append(
            _load_rule_violation(
                code="invalid_filler_status",
                entries=invalid_status_entries,
                details=(("statuses", ", ".join(invalid_statuses)),),
                block_type="filler",
            )
        )

    statuses = (
        [(entry, entry.status) for entry in entries]
        if legacy
        else [(entry, normalize_status_code(entry.status)) for entry in entries]
    )
    fillers = [
        (entry, status)
        for entry, status in statuses
        if status in filler_statuses
    ]
    if len(fillers) > 1:
        violations.append(
            _load_rule_violation(
                code="filler_count_exceeded",
                entries=[entry for entry, _ in fillers],
                block_type="filler",
            )
        )
        return tuple(violations)
    if not fillers:
        return tuple(violations)

    if legacy:
        extra_seat_fillers = [
            entry for entry, _ in fillers if int(entry.seat) > base_capacity
        ]
        if extra_seat_fillers:
            violations.append(
                _load_rule_violation(
                    code="filler_on_extra_seat",
                    entries=extra_seat_fillers,
                    block_type="filler",
                )
            )

        if not (
            has_tandem_block
            or has_instruction_block
            or has_aff_instruction_block
        ):
            violations.append(
                _load_rule_violation(
                    code="filler_requires_block",
                    entries=[entry for entry, _ in fillers],
                    block_type="filler",
                )
            )

        occupied = {
            int(entry.seat)
            for entry, _ in statuses
            if 1 <= int(entry.seat) <= base_capacity
        }
        if len(occupied) != base_capacity:
            missing_seats = set(range(1, base_capacity + 1)) - occupied
            violations.append(
                _load_rule_violation(
                    code="filler_not_full_legacy",
                    entries=[entry for entry, _ in fillers],
                    seat_numbers=sorted(missing_seats),
                    block_type="filler",
                )
            )

        allowed_block_statuses = {
            "G-TD", "G-TD-Video", "TD", "TD-Vereins-Schirm", "Video",
            "Videomann", "Lehrer", "Schüler", "Schüler Ek 1", "Schüler Ek 2",
            "Schüler Ergänz 4", "Schüler GK 6",
        }
        incompatible_entries = [
            entry
            for entry, status in statuses
            if status not in filler_statuses
            and status not in allowed_block_statuses
            and not _is_aff_teacher_status(status)
            and _aff_student_level(status) == 0
        ]
        incompatible = sorted({
            status for entry, status in statuses
            if entry in incompatible_entries
        })
        if incompatible:
            violations.append(
                _load_rule_violation(
                    code="filler_incompatible_legacy",
                    entries=incompatible_entries,
                    details=(("statuses", ", ".join(incompatible)),),
                    block_type="filler",
                )
            )
        return tuple(violations)

    occupied = {
        entry.seat
        for entry, _ in statuses
        if 1 <= entry.seat <= base_capacity
    }
    if len(occupied) != base_capacity:
        missing_seats = set(range(1, base_capacity + 1)) - occupied
        violations.append(
            _load_rule_violation(
                code="filler_not_full_strict",
                entries=[entry for entry, _ in fillers],
                seat_numbers=sorted(missing_seats),
                block_type="filler",
            )
        )
    allowed_statuses = {
        "G-TD", "G-TD-Video", "TD", "TD-Vereins-Schirm", "Video",
        "Aff-Lehrer", "Schueler-Aff-1", "Schueler-Aff-2", "Mitflieger",
        "Auffüller Verein", "Auffüller Gast", "Auffüller Partner-Verein",
    } | STUDENT_STATUSES | {TEACHER_STATUS}
    incompatible_entries = [
        entry for entry, status in statuses if status not in allowed_statuses
    ]
    incompatible = sorted({
        status for entry, status in statuses
        if entry in incompatible_entries
    })
    if incompatible:
        violations.append(
            _load_rule_violation(
                code="filler_incompatible_strict",
                entries=incompatible_entries,
                details=(("statuses", ", ".join(incompatible)),),
                block_type="filler",
            )
        )
    if teacher_without_student:
        teachers = [
            entry for entry in entries if entry.status == TEACHER_STATUS
        ]
        violations.append(
            _load_rule_violation(
                code="filler_teacher_without_student",
                entries=teachers,
                block_type="instruction",
            )
        )
    return tuple(violations)


def validate_complete_load(
    entries: Sequence[RuleSeat],
    base_capacity: int,
    *,
    capacity_override: Optional[int] = None,
    legacy: bool = True,
) -> CompleteLoadValidationResult:
    """Evaluate centralized load rules and preserve an input snapshot."""
    entry_snapshot = tuple(entries)
    rule_entries = tuple(
        entry for entry in entry_snapshot if not entry.is_special_status
    )
    violations: tuple[LoadRuleViolation, ...] = ()
    teacher_entries = tuple(
        entry for entry in rule_entries if entry.status == TEACHER_STATUS
    )
    student_entries = tuple(
        entry for entry in rule_entries if entry.status in STUDENT_STATUSES
    )
    has_teacher = bool(teacher_entries)
    has_student = bool(student_entries)
    teacher_without_student = has_teacher and not has_student
    if teacher_without_student:
        violations = (
            _load_rule_violation(
                code="teacher_without_student",
                entries=teacher_entries,
                block_type="instruction",
            ),
        )

    count_teacher = sum(entry.status == TEACHER_STATUS for entry in rule_entries)
    count_students = sum(entry.status in STUDENT_STATUSES for entry in rule_entries)
    has_instruction_block = count_teacher > 0 and count_students > 0
    if not legacy and count_teacher > 2 * count_students:
        violations += (
            _load_rule_violation(
                code="teacher_student_ratio_exceeded",
                entries=teacher_entries + student_entries,
                details=(
                    ("teachers", str(count_teacher)),
                    ("students", str(count_students)),
                ),
                block_type="instruction",
            ),
        )
    if legacy and count_teacher and count_students:
        student_seats = tuple(
            int(entry.seat)
            for entry in rule_entries
            if entry.status in STUDENT_STATUSES
        )
        for teacher_seat in sorted(
            int(entry.seat)
            for entry in rule_entries
            if entry.status == TEACHER_STATUS
        ):
            if not any(
                abs(teacher_seat - student_seat) <= MAX_INSTRUCTION_SEAT_DISTANCE
                for student_seat in student_seats
            ):
                violations += (
                    _load_rule_violation(
                        code="teacher_student_distance_exceeded",
                        entries=tuple(
                            entry for entry in teacher_entries
                            if int(entry.seat) == teacher_seat
                        ),
                        details=(
                            ("teacher_seat", str(teacher_seat)),
                            ("max_distance", str(MAX_INSTRUCTION_SEAT_DISTANCE)),
                        ),
                        block_type="instruction",
                    ),
                )

    max_supported_capacity = base_capacity + MAX_EXTRA_SEATS_PER_LOAD
    highest_used_seat = max(
        (int(entry.seat) for entry in entry_snapshot if entry.seat is not None),
        default=0,
    )
    capacity = int(
        capacity_override
        if capacity_override is not None
        else max(base_capacity, min(max_supported_capacity, highest_used_seat))
    )
    invalid_seats = sorted({
        int(entry.seat)
        for entry in entry_snapshot
        if entry.seat is not None and int(entry.seat) > capacity
    })
    if invalid_seats:
        invalid_seat_entries = tuple(
            entry for entry in entry_snapshot
            if entry.seat is not None and int(entry.seat) in invalid_seats
        )
        violations += (
            _load_rule_violation(
                code="capacity_exceeded",
                entries=invalid_seat_entries,
                details=(
                    ("invalid_seats", ", ".join(str(seat) for seat in invalid_seats)),
                    ("capacity", str(capacity)),
                ),
            ),
        )

    count_g_td = sum(entry.status == "G-TD" for entry in rule_entries)
    count_g_td_video = sum(entry.status == "G-TD-Video" for entry in rule_entries)
    count_td = sum(
        entry.status in ("TD", "TD-Vereins-Schirm")
        for entry in rule_entries
    )
    count_video = sum(entry.status in ("Video", "Videomann") for entry in rule_entries)
    tandem_role_entries = tuple(
        entry
        for entry in rule_entries
        if entry.status in {
            "G-TD", "G-TD-Video", "TD", "TD-Vereins-Schirm",
            "Video", "Videomann",
        }
    )
    tandem_video_entries = tuple(
        entry for entry in rule_entries
        if entry.status in ("G-TD-Video", "Video", "Videomann")
    )
    video_guest_entries = tuple(
        entry for entry in rule_entries if entry.status == "G-TD-Video"
    )
    video_entries = tuple(
        entry for entry in rule_entries
        if entry.status in ("Video", "Videomann")
    )
    tandem_pilot_entries = tuple(
        entry for entry in rule_entries
        if entry.status in ("TD", "TD-Vereins-Schirm")
    )
    total_tandem_guests = count_g_td + count_g_td_video
    has_tandem_block = total_tandem_guests > 0 and count_td > 0

    if count_td > 0 and total_tandem_guests == 0:
        violations += (
            _load_rule_violation(
                code="tandem_pilot_without_guest",
                entries=tandem_pilot_entries,
                block_type="tandem",
            ),
        )
    if count_td != total_tandem_guests:
        violations += (
            _load_rule_violation(
                code="tandem_count_mismatch",
                entries=tandem_role_entries,
                details=(
                    ("td_count", str(count_td)),
                    ("guest_count", str(total_tandem_guests)),
                ),
                block_type="tandem",
            ),
        )
    if count_g_td_video > 0 and count_video != count_g_td_video:
        violations += (
            _load_rule_violation(
                code="tandem_video_count_mismatch",
                entries=tandem_video_entries,
                details=(("g_td_video_count", str(count_g_td_video)),),
                block_type="tandem-video",
            ),
        )
    if count_video > 0 and count_g_td_video == 0:
        violations += (
            _load_rule_violation(
                code="video_without_video_guest",
                entries=video_entries + video_guest_entries,
                block_type="tandem-video",
            ),
        )
    if count_video > 0 and count_td == 0:
        violations += (
            _load_rule_violation(
                code="video_without_tandem_pilot",
                entries=video_entries + video_guest_entries,
                block_type="tandem-video",
            ),
        )
    if not legacy and match_tandem_blocks(rule_entries) is None:
        tandem_person_counts: dict[int, int] = {}
        for entry in tandem_role_entries:
            if entry.person_id is not None:
                person_id = int(entry.person_id)
                tandem_person_counts[person_id] = (
                    tandem_person_counts.get(person_id, 0) + 1
                )
        duplicate_tandem_people = {
            person_id for person_id, count in tandem_person_counts.items()
            if count > 1
        }
        affected_tandem_entries = tuple(
            entry for entry in tandem_role_entries
            if entry.person_id is not None
            and int(entry.person_id) in duplicate_tandem_people
        ) or tandem_role_entries
        violations += (
            _load_rule_violation(
                code="tandem_people_not_distinct",
                entries=affected_tandem_entries,
                block_type="tandem",
            ),
        )

    aff_teacher_entries = tuple(
        entry for entry in rule_entries
        if _is_aff_teacher_status(entry.status)
    )
    aff_student_1_entries = tuple(
        entry for entry in rule_entries
        if _aff_student_level(entry.status) == 1
    )
    aff_student_2_entries = tuple(
        entry for entry in rule_entries
        if _aff_student_level(entry.status) == 2
    )
    aff_student_entries = aff_student_1_entries + aff_student_2_entries
    aff_role_entries = aff_teacher_entries + aff_student_entries
    count_aff_teacher = len(aff_teacher_entries)
    count_aff_student_1 = len(aff_student_1_entries)
    count_aff_student_2 = len(aff_student_2_entries)
    required_aff_teachers = count_aff_student_1 + (2 * count_aff_student_2)
    has_aff_instruction_block = (
        count_aff_teacher > 0
        and (count_aff_student_1 + count_aff_student_2) > 0
    )

    if count_aff_teacher > 0 and required_aff_teachers == 0:
        violations += (
            _load_rule_violation(
                code="aff_teacher_without_aff_student",
                entries=aff_teacher_entries,
                block_type="aff",
            ),
        )

    aff2_missing = (
        count_aff_student_2 > 0
        and count_aff_teacher < (2 * count_aff_student_2)
    )
    if aff2_missing:
        violations += (
            _load_rule_violation(
                code="aff2_missing_teachers",
                entries=aff_student_2_entries,
                block_type="aff",
            ),
        )
    elif required_aff_teachers > 0 and count_aff_teacher < required_aff_teachers:
        violations += (
            _load_rule_violation(
                code="aff_teachers_insufficient",
                entries=aff_student_entries,
                details=(
                    ("required", str(required_aff_teachers)),
                    ("actual", str(count_aff_teacher)),
                ),
                block_type="aff",
            ),
        )

    if required_aff_teachers > 0 and count_aff_teacher > required_aff_teachers:
        if count_aff_student_2 == 0 and count_aff_student_1 > 0:
            violations += (
                _load_rule_violation(
                    code="aff1_extra_teacher",
                    entries=aff_teacher_entries,
                    block_type="aff",
                ),
            )
        else:
            violations += (
                _load_rule_violation(
                    code="aff_teachers_excess",
                    entries=aff_teacher_entries,
                    details=(
                        ("required", str(required_aff_teachers)),
                        ("actual", str(count_aff_teacher)),
                    ),
                    block_type="aff",
                ),
            )

    if not legacy and assign_aff_blocks(rule_entries, complete=True) is None:
        violations += (
            _load_rule_violation(
                code="aff_assignment_invalid",
                entries=aff_role_entries,
                block_type="aff",
            ),
        )

    violations += _validate_filler_rules(
        rule_entries,
        base_capacity,
        legacy=legacy,
        has_tandem_block=has_tandem_block,
        has_aff_instruction_block=has_aff_instruction_block,
        has_instruction_block=has_instruction_block,
        teacher_without_student=teacher_without_student,
    )

    return CompleteLoadValidationResult(
        state=(
            LoadValidationState.INVALID
            if violations
            else LoadValidationState.VALID
        ),
        violations=violations,
        entries=entry_snapshot,
        base_capacity=base_capacity,
        capacity_override=capacity_override,
        has_tandem_block=has_tandem_block,
        has_aff_instruction_block=has_aff_instruction_block,
    )


def assign_tandem_blocks(
    entries: Sequence[RuleSeat], *, complete: bool = True,
) -> Optional[list[tuple[RuleSeat, ...]]]:
    """Findet eine moeglichst vollstaendige, personenverschiedene Zuordnung."""
    entries = tuple(entry for entry in entries if not entry.is_special_status)
    normalized = [(entry, normalize_status_code(entry.status)) for entry in entries]
    guests = sorted(
        ((entry, status) for entry, status in normalized if status in {"G-TD", "G-TD-Video"}),
        key=lambda item: (item[1] != "G-TD-Video", item[0].seat),
    )
    pilots = sorted((entry for entry, status in normalized if status in {"TD", "TD-Vereins-Schirm"}), key=lambda entry: entry.seat)
    videos = sorted((entry for entry, status in normalized if status == "Video"), key=lambda entry: entry.seat)
    if complete and (
        len(pilots) != len(guests)
        or len(videos) != sum(status == "G-TD-Video" for _, status in guests)
    ):
        return None

    @lru_cache(maxsize=None)
    def assign(index: int, used_pilots: int, used_videos: int) -> tuple[tuple[RuleSeat, ...], ...]:
        if index == len(guests):
            return ()
        guest, status = guests[index]
        remaining = guests[index:]
        free_pilots = len(pilots) - used_pilots.bit_count()
        free_videos = len(videos) - used_videos.bit_count()
        no_video = sum(kind == "G-TD" for _, kind in remaining)
        upper_bound = min(len(remaining), free_pilots, no_video + free_videos)
        pilot_order = sorted(range(len(pilots)), key=lambda i: (abs(pilots[i].seat - guest.seat), pilots[i].seat))
        video_order = sorted(range(len(videos)), key=lambda i: (abs(videos[i].seat - guest.seat), videos[i].seat))
        best: tuple[tuple[RuleSeat, ...], ...] = ()
        for pilot_index in pilot_order:
            pilot = pilots[pilot_index]
            if used_pilots & (1 << pilot_index) or pilot.person_id == guest.person_id:
                continue
            candidates = video_order if status == "G-TD-Video" else [None]
            for video_index in candidates:
                if video_index is None:
                    block = (guest, pilot)
                    next_videos = used_videos
                else:
                    video = videos[video_index]
                    if used_videos & (1 << video_index) or video.person_id in {guest.person_id, pilot.person_id}:
                        continue
                    block = (guest, pilot, video)
                    next_videos = used_videos | (1 << video_index)
                rest = assign(index + 1, used_pilots | (1 << pilot_index), next_videos)
                result = (block,) + rest
                if len(result) > len(best):
                    best = result
                if len(best) == upper_bound:
                    return best
        skipped = assign(index + 1, used_pilots, used_videos)
        return skipped if len(skipped) > len(best) else best

    result = assign(0, 0, 0)
    if complete and len(result) != len(guests):
        return None
    return list(result)


def match_tandem_blocks(entries: Sequence[RuleSeat]) -> Optional[list[tuple[int, ...]]]:
    blocks = assign_tandem_blocks(entries)
    if blocks is None:
        return None
    return [tuple(entry.seat for entry in block) for block in blocks]


def assign_aff_blocks(
    entries: Sequence[RuleSeat], *, complete: bool = False,
) -> Optional[list[tuple[RuleSeat, ...]]]:
    entries = tuple(entry for entry in entries if not entry.is_special_status)
    normalized = [(entry, normalize_status_code(entry.status)) for entry in entries]
    students = sorted(
        ((entry, status) for entry, status in normalized if status in {"Schueler-Aff-1", "Schueler-Aff-2"}),
        key=lambda item: item[0].seat,
    )
    teachers = sorted(
        (entry for entry, status in normalized if status == "Aff-Lehrer"),
        key=lambda entry: entry.seat,
    )
    required_total = sum(1 if status == "Schueler-Aff-1" else 2 for _, status in students)
    if complete and len(teachers) != required_total:
        return None

    @lru_cache(maxsize=None)
    def assign(
        index: int, used: int, assignments: tuple[tuple[Optional[int], Optional[int]], ...],
    ) -> tuple[tuple[RuleSeat, ...], ...]:
        if index == len(students):
            return ()
        student, status = students[index]
        required = 1 if status == "Schueler-Aff-1" else 2
        assigned_students = dict(assignments)
        available = sorted(
            (i for i, teacher in enumerate(teachers)
             if not used & (1 << i)
             and assigned_students.get(teacher.person_id, student.person_id) == student.person_id),
            key=lambda i: (abs(teachers[i].seat - student.seat), teachers[i].seat),
        )
        best: tuple[tuple[RuleSeat, ...], ...] = ()
        sizes = [required] if complete else list(range(required, 0, -1))
        for size in sizes:
            for selection in combinations(available, size):
                selected = [teachers[i] for i in selection]
                if len({teacher.person_id for teacher in selected}) != len(selected):
                    continue
                next_used = used
                next_assignments = assigned_students.copy()
                for teacher_index in selection:
                    next_used |= 1 << teacher_index
                    next_assignments[teachers[teacher_index].person_id] = student.person_id
                next_assignment_state = tuple(sorted(
                    next_assignments.items(),
                    key=lambda item: (
                        item[0] is not None,
                        item[0] if item[0] is not None else 0,
                        item[1] is not None,
                        item[1] if item[1] is not None else 0,
                    ),
                ))
                rest = assign(index + 1, next_used, next_assignment_state)
                result = ((student, *selected),) + rest
                if len(result) > len(best):
                    best = result
                if len(best) == len(students) - index and (complete or len(selected) == required):
                    return best
        skipped = assign(index + 1, used, assignments)
        return skipped if len(skipped) > len(best) else best

    result = assign(0, 0, ())
    if complete and len(result) != len(students):
        return None
    return list(result)


def assign_instruction_blocks(entries: Sequence[RuleSeat]) -> InstructionAssignment:
    """Assign regular students to nearby teachers in the supplied seat order."""
    entries = tuple(entry for entry in entries if not entry.is_special_status)
    teachers = [
        entry for entry in entries
        if entry.status.strip().upper() == TEACHER_STATUS.upper()
    ]
    students = [
        entry for entry in entries
        if entry.status in STUDENT_STATUSES
    ]
    if not teachers or not students:
        return InstructionAssignment((), ())

    teacher_seats = [teacher.seat for teacher in teachers]
    student_to_teachers: dict[int, list[int]] = {index: [] for index in range(len(students))}
    student_primary_teacher: dict[int, int] = {}
    teacher_degree = {index: 0 for index in range(len(teachers))}

    for student_index, student in enumerate(students):
        best_teacher_index = None
        best_distance = None
        for teacher_index, teacher in enumerate(teachers):
            if teacher.person_id == student.person_id:
                continue
            distance = abs(student.seat - teacher_seats[teacher_index])
            if best_teacher_index is None or best_distance is None or distance < best_distance:
                best_teacher_index = teacher_index
                best_distance = distance
        if best_teacher_index is not None:
            student_to_teachers[student_index].append(best_teacher_index)
            student_primary_teacher[student_index] = best_teacher_index
            teacher_degree[best_teacher_index] += 1

    orphan_teacher_indices = [
        index for index in range(len(teachers))
        if teacher_degree[index] == 0
    ]
    secondary_student_indices = []

    for teacher_index in orphan_teacher_indices:
        teacher = teachers[teacher_index]
        best_student_index = None
        best_distance = None

        for student_index, student in enumerate(students):
            primary_teacher_index = student_primary_teacher.get(student_index)
            if primary_teacher_index is None:
                continue
            if teacher_degree[primary_teacher_index] <= 1:
                continue
            if student.person_id == teacher.person_id:
                continue
            distance = abs(student.seat - teacher.seat)
            if best_student_index is None or best_distance is None or distance < best_distance:
                best_student_index = student_index
                best_distance = distance

        if best_student_index is not None:
            old_teacher_index = student_primary_teacher.get(best_student_index)
            if old_teacher_index is not None:
                teacher_degree[old_teacher_index] = max(0, teacher_degree[old_teacher_index] - 1)
            student_primary_teacher[best_student_index] = teacher_index
            student_to_teachers[best_student_index] = [teacher_index]
            teacher_degree[teacher_index] += 1
            continue

        secondary_index = None
        secondary_distance = None
        for student_index, student in enumerate(students):
            if student.person_id == teacher.person_id:
                continue
            if len(student_to_teachers[student_index]) >= 2:
                continue
            distance = abs(student.seat - teacher.seat)
            if secondary_index is None or secondary_distance is None or distance < secondary_distance:
                secondary_index = student_index
                secondary_distance = distance

        if secondary_index is not None:
            student_to_teachers[secondary_index].append(teacher_index)
            teacher_degree[teacher_index] += 1
            secondary_student_indices.append(secondary_index)

    teacher_to_students: dict[int, list[int]] = {
        index: [] for index in range(len(teachers))
    }
    for student_index, assigned_teachers in student_to_teachers.items():
        for teacher_index in assigned_teachers:
            teacher_to_students[teacher_index].append(student_index)

    blocks = []
    for teacher_index, teacher in enumerate(teachers):
        assigned_students = teacher_to_students[teacher_index]
        if not assigned_students:
            continue
        blocks.append((
            teacher,
            *(students[index] for index in assigned_students),
        ))

    return InstructionAssignment(
        blocks=tuple(blocks),
        secondary_students=tuple(students[index] for index in secondary_student_indices),
    )
