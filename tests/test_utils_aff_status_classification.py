import pytest

from app.utils import (
    _is_aff_student_status,
    _is_aff_teacher_status,
    _is_gear_rental_forbidden_status,
)


@pytest.mark.parametrize(
    ("code", "is_teacher", "is_student"),
    [
        ("Aff-Lehrer", True, False),
        ("Schueler-Aff-1", False, True),
        ("Schueler-Aff-2", False, True),
        ("AFF1", False, False),
        ("AFF-2", False, False),
        ("SCHUELER-AFF-1-ALT", False, False),
        ("PREFIX-AFF-LEHRER", False, False),
        ("PREFIX-SCHUELER-AFF-1", False, False),
    ],
)
def test_aff_helpers_use_classification_groups(code, is_teacher, is_student):
    assert _is_aff_teacher_status(code) is is_teacher
    assert _is_aff_student_status(code) is is_student


@pytest.mark.parametrize(
    "code",
    [
        "Schüler",
        "Schüler Ek 1",
        "Schüler Ek 2",
        "Schüler GK 6",
        "Schueler-Aff-1",
        "Schueler-Aff-2",
        "G-TD",
        "G-TD-Video",
        "Mitflieger",
    ],
)
def test_student_and_tandem_guest_statuses_forbid_gear_rental(code):
    assert _is_gear_rental_forbidden_status(code) is True


@pytest.mark.parametrize(
    "code",
    [
        "Verein",
        "Partner-Verein",
        "Gast",
        "Lehrer",
        "Aff-Lehrer",
        "TD",
        "Video",
        "Auffüller Verein",
        "Auffüller Gast",
        "Auffüller Partner-Verein",
    ],
)
def test_other_statuses_allow_gear_rental_checkbox(code):
    assert _is_gear_rental_forbidden_status(code) is False


def test_td_remains_the_only_tandemmaster_status():
    from app.constants import TM_STATUSES

    assert TM_STATUSES == {"TD"}
    assert _is_gear_rental_forbidden_status("TD") is False


@pytest.mark.parametrize("code", ["AFF-LEHRER", "SCHUELER-AFF-1", "Schueler_AFF_1"])
def test_historical_aff_aliases_are_not_classified(code):
    assert _is_aff_teacher_status(code) is False
    assert _is_aff_student_status(code) is False
