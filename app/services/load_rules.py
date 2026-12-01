"""Fachregeln fuer die Belegung eines Loads."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations
from typing import Optional, Sequence

from app.helpers.status_code import normalize_status_code


@dataclass(frozen=True)
class RuleSeat:
    seat: int
    person_id: int
    status: str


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
        index: int, used: int, assignments: tuple[tuple[int, int], ...],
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
                rest = assign(index + 1, next_used, tuple(sorted(next_assignments.items())))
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
        "G-TD", "G-TD-Video", "TD", "TD-Vereins-Schirm", "Video", "Lehrer",
        "Schüler", "Schüler Ek 1", "Schüler Ek 2", "Schüler GK 6",
        "Aff-Lehrer", "Schueler-Aff-1", "Schueler-Aff-2", "Mitflieger",
        "Auffüller Verein", "Auffüller Gast", "Auffüller Partner-Verein",
    }
    incompatible = sorted({status for _, status in statuses if status not in allowed})
    if incompatible:
        errors.append("Nicht erlaubt mit Auffüller: " + ", ".join(incompatible) + ".")
    if any(status == "Lehrer" for _, status in statuses) and not any(
        status in {"Schüler", "Schüler Ek 1", "Schüler Ek 2", "Schüler GK 6"}
        for _, status in statuses
    ):
        errors.append("Auffüller erfordert für jeden Lehrer einen Schüler.")
    return errors
