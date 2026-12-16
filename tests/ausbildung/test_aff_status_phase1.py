"""Phase 1 – AFF-Status bleiben unverändert; keine zusätzlichen Wiederholungsstatus."""
from __future__ import annotations


def test_student_statuses_include_ergaenz_4():
    from app.constants import TRAINING_STATUSES, STUDENT_STATUSES
    from app.services import load_rules

    assert "Schüler Ergänz 4" in STUDENT_STATUSES
    assert "Schüler Ergänz 4" in load_rules.STUDENT_STATUSES
    assert "Schüler Ergänz 4" in TRAINING_STATUSES
    # Basisstatus "Schüler" gibt kein Ausbildungskontingent frei.
    assert "Schüler" not in TRAINING_STATUSES


def test_no_extra_aff_repeat_statuses_exist():
    from app.helpers.status_code import _STATUS_GROUPS, normalize_status_code
    from app.constants import STUDENT_STATUSES

    # Nur die beiden vorhandenen AFF-Schülerstatus; keine Wiederholungsstatus.
    assert "Schueler-Aff-1" in STUDENT_STATUSES
    assert "Schueler-Aff-2" in STUDENT_STATUSES
    # Nicht als kanonischer Status bekannt -> normalize liefert Fallback (Titel-Case).
    assert normalize_status_code("AFF-Wiederholung-1") != "AFF-Wiederholung-1"
    assert normalize_status_code("AFF-Wiederholung-2") != "AFF-Wiederholung-2"
    assert _STATUS_GROUPS["aff_student"] == frozenset({"Schueler-Aff-1", "Schueler-Aff-2"})


def test_aff_student_level_original_only():
    from app.services.load_rules import _aff_student_level

    assert _aff_student_level("Schueler-Aff-1") == 1
    assert _aff_student_level("Schueler-Aff-2") == 2
    assert _aff_student_level("Schüler") == 0


def test_aff_block_two_teachers():
    from app.services.load_rules import RuleSeat, assign_aff_blocks

    entries = (
        RuleSeat(1, 100, "Schueler-Aff-2"),
        RuleSeat(2, 200, "Aff-Lehrer"),
        RuleSeat(3, 201, "Aff-Lehrer"),
    )
    blocks = assign_aff_blocks(entries, complete=True)
    assert blocks is not None
    assert len(blocks) == 1
    assert len(blocks[0]) == 3  # Schüler + 2 AFF-Lehrer


def test_aff_block_one_teacher():
    from app.services.load_rules import RuleSeat, assign_aff_blocks

    entries = (
        RuleSeat(1, 100, "Schueler-Aff-1"),
        RuleSeat(2, 200, "Aff-Lehrer"),
    )
    blocks = assign_aff_blocks(entries, complete=True)
    assert blocks is not None
    assert len(blocks) == 1
    assert len(blocks[0]) == 2  # Schüler + 1 AFF-Lehrer
