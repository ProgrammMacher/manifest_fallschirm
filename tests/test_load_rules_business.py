from app.services.load_rules import RuleSeat, assign_aff_blocks, match_tandem_blocks, validate_filler
from test_load_rule_reference import load_app, new_load, person, save_and_complete


def test_tandem_assigns_distinct_people_with_alternative_matching():
    entries = [
        RuleSeat(1, 1, "G-TD-Video"), RuleSeat(2, 2, "TD"),
        RuleSeat(3, 2, "Video"), RuleSeat(4, 3, "TD"),
        RuleSeat(5, 4, "G-TD"),
    ]
    assert match_tandem_blocks(entries) == [(1, 4, 3), (5, 2)]


def test_display_uses_same_alternative_tandem_assignment():
    from types import SimpleNamespace
    from app.services.tandem_block_service import build_tandem_blocks

    definitions = [(1, 1, "G-TD-Video"), (2, 2, "TD"), (3, 2, "Video"),
                   (4, 3, "TD"), (5, 4, "G-TD")]
    entries = [
        SimpleNamespace(id=seat, seat=seat, person_id=pid, status_code=status)
        for seat, pid, status in definitions
    ]
    blocks = build_tandem_blocks(SimpleNamespace(entries=entries))
    assert {tuple(sorted(entry.seat for entry in b["entries"]))
            for b in blocks if b["type"] == "block"} == {(1, 3, 4), (2, 5)}


def test_aff_blocks_use_exact_student_levels_and_distinct_seats():
    entries = [
        RuleSeat(1, 1, "Schueler-AFF-2"), RuleSeat(2, 2, "AFF-Lehrer"),
        RuleSeat(3, 3, "Schueler-AFF-1"), RuleSeat(4, 4, "AFF-Lehrer"),
        RuleSeat(5, 5, "AFF-Lehrer"), RuleSeat(6, 6, "Lehrer"),
    ]
    blocks = assign_aff_blocks(entries)
    assert blocks is not None
    assert [tuple(entry.seat for entry in block) for block in blocks] == [(1, 2, 4), (3, 5)]


def test_aff_teacher_cannot_be_assigned_to_multiple_students():
    entries = [
        RuleSeat(1, 1, "Schueler-Aff-1"), RuleSeat(2, 9, "AFF-Lehrer"),
        RuleSeat(3, 2, "Schueler-Aff-1"), RuleSeat(4, 9, "AFF-Lehrer"),
    ]
    assert assign_aff_blocks(entries, complete=True) is None


def test_aff_two_teachers_must_be_distinct_people():
    entries = [RuleSeat(1, 1, "Schueler-Aff-2"), RuleSeat(2, 9, "AFF-Lehrer"),
               RuleSeat(3, 9, "AFF-Lehrer")]
    assert assign_aff_blocks(entries, complete=True) is None


def test_aff_display_does_not_mix_normal_teachers_and_students():
    from types import SimpleNamespace
    from app.services.tandem_block_service import build_tandem_blocks

    definitions = [(1, "Schueler-Aff-2"), (2, "Lehrer"), (3, "AFF-Lehrer"),
                   (4, "Schüler"), (5, "AFF-Lehrer")]
    entries = [
        SimpleNamespace(id=seat, seat=seat, person_id=seat, status_code=status)
        for seat, status in definitions
    ]
    blocks = build_tandem_blocks(SimpleNamespace(entries=entries))
    assert {tuple(sorted(entry.seat for entry in b["entries"]))
            for b in blocks if b["type"] == "block"} == {(1, 3, 5), (2, 4)}


def test_tandem_rejects_duplicate_people_within_a_block():
    assert match_tandem_blocks([RuleSeat(1, 1, "G-TD"), RuleSeat(2, 1, "TD")]) is None
    assert match_tandem_blocks([
        RuleSeat(1, 1, "G-TD-Video"), RuleSeat(2, 2, "TD"),
        RuleSeat(3, 2, "Video"),
    ]) is None


def test_tandem_allows_same_person_in_different_blocks():
    entries = [
        RuleSeat(1, 1, "G-TD"), RuleSeat(2, 2, "TD"),
        RuleSeat(3, 1, "G-TD"), RuleSeat(4, 3, "TD"),
    ]
    assert match_tandem_blocks(entries) == [(1, 2), (3, 4)]


def test_filler_accepts_extra_seat_with_students_and_passengers():
    entries = [
        RuleSeat(1, 1, "Schüler"), RuleSeat(2, 2, "Mitflieger"),
        RuleSeat(3, 3, "Auffüller Gast"),
    ]
    assert validate_filler(entries, 2) == []


def test_filler_rejects_free_regular_seat_and_independent_jumpers():
    filler = RuleSeat(3, 3, "Auffüller Gast")
    assert validate_filler([RuleSeat(1, 1, "Schüler"), filler], 2)
    assert validate_filler([RuleSeat(1, 1, "Verein"), RuleSeat(2, 2, "Mitflieger"), filler], 2)
    assert validate_filler([RuleSeat(1, 1, "Gast"), RuleSeat(2, 2, "Schüler"), filler], 2)


def test_extra_seat_filler_is_saved_and_completed(load_app):
    teacher = person(is_teacher=True)
    student = person(is_student=True)
    filler = person()
    load = new_load(load_app, seats=2)
    saved, status, flashes, _ = save_and_complete(load_app, load, [
        (1, teacher, "Lehrer", 3000), (2, student, "Schüler", 3000),
        (3, filler, "Auffüller Gast", 3000),
    ])
    assert len(saved) == 3 and status == "completed", flashes


def test_changed_legacy_tandem_must_satisfy_new_rules(load_app):
    from app import db
    from app.models.load_entry import LoadEntry

    guest = person(is_tandem_guest=True)
    pilot = person(is_tandemmaster=True, is_video=True)
    load = new_load(load_app)
    for seat, p, status in [(1, guest, "G-TD-Video"), (2, pilot, "TD"), (3, pilot, "Video")]:
        db.session.add(LoadEntry(load_id=load.id, seat=seat, person_id=p.id,
                                 status_code=status, height_m=3000))
    db.session.commit()
    saved, status, flashes, _ = save_and_complete(load_app, load, [
        (1, guest, "G-TD-Video", 3000), (2, pilot, "TD", 3000),
        (3, pilot, "Video", 3000),
    ], load_height=4000)
    assert len(saved) == 3 and status == "completed"
    assert any("unterschiedliche Personen" in message for _, message in flashes)


def test_instruction_block_recognized_despite_duplicate_person():
    from types import SimpleNamespace
    from app.services.tandem_block_service import build_tandem_blocks

    entries = [
        SimpleNamespace(id=1, seat=1, person_id=1, status_code="Schüler"),
        SimpleNamespace(id=2, seat=2, person_id=1, status_code="Schüler"),
        SimpleNamespace(id=7, seat=7, person_id=4, status_code="Lehrer"),
    ]
    blocks = build_tandem_blocks(SimpleNamespace(entries=entries))
    instr = [tuple(sorted(e.seat for e in b["entries"])) for b in blocks
             if b["type"] == "block" and b["block_type"] == "instruction"]
    # Mehrfachbelegung derselben Person darf die Blockerkennung nicht verhindern.
    assert (1, 2, 7) in instr
    assert any(b["css_class"].startswith("instruction-seat") for b in blocks
               if b["type"] == "block" and 7 in b["entry_ids"])
