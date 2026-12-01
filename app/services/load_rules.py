"""Fachregeln fuer die Belegung eines Loads."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations
from typing import Optional, Sequence

from app.helpers.status_code import normalize_status_code


TEACHER_STATUS = "Lehrer"
STUDENT_STATUSES = frozenset({"Schüler", "Schüler Ek 1", "Schüler Ek 2", "Schüler GK 6"})


@dataclass(frozen=True)
class RuleSeat:
    seat: int
    person_id: Optional[int]
    status: str


@dataclass(frozen=True)
class InstructionAssignment:
    blocks: tuple[tuple[RuleSeat, ...], ...]
    secondary_students: tuple[RuleSeat, ...]


def assign_tandem_blocks(
    entries: Sequence[RuleSeat], *, complete: bool = True,
) -> Optional[list[tuple[RuleSeat, ...]]]:
    """Findet eine moeglichst vollstaendige, personenverschiedene Zuordnung."""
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


def validate_filler(entries: Sequence[RuleSeat], base_capacity: int) -> list[str]:
    """Prueft Auffueller und die Belegung der regulaeren Sitze."""
    statuses = [(entry, normalize_status_code(entry.status)) for entry in entries]
    fillers = [(entry, status) for entry, status in statuses if status in {
        "Auffüller Verein", "Auffüller Gast", "Auffüller Partner-Verein",
    }]
    if len(fillers) > 1:
        return ["Es darf maximal ein Auffüller im Load sein."]
    if not fillers:
        return []

    errors = []
    occupied = {entry.seat for entry, _ in statuses if 1 <= entry.seat <= base_capacity}
    if len(occupied) != base_capacity:
        errors.append("Auffüller ist nur erlaubt, wenn alle regulären Sitzplätze belegt sind.")
    allowed = {
        "G-TD", "G-TD-Video", "TD", "TD-Vereins-Schirm", "Video",
        "Aff-Lehrer", "Schueler-Aff-1", "Schueler-Aff-2", "Mitflieger",
        "Auffüller Verein", "Auffüller Gast", "Auffüller Partner-Verein",
    } | STUDENT_STATUSES | {TEACHER_STATUS}
    incompatible = sorted({status for _, status in statuses if status not in allowed})
    if incompatible:
        errors.append("Nicht erlaubt mit Auffüller: " + ", ".join(incompatible) + ".")
    if any(status == TEACHER_STATUS for _, status in statuses) and not any(
        status in STUDENT_STATUSES
        for _, status in statuses
    ):
        errors.append("Auffüller erfordert für jeden Lehrer einen Schüler.")
    return errors
