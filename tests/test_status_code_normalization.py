import pytest

from app.helpers.status_code import (
    OFFICIAL_STATUS_CODES,
    classify_status_code,
    is_ku_credit_payout_applicable_status,
    normalize_status_code,
    status_display_label,
)


def test_td_vereins_schirm_status_is_normalized_and_treated_as_applicable():
    assert normalize_status_code("Td-Vereins-Schirm") == "TD-Vereins-Schirm"
    assert is_ku_credit_payout_applicable_status("Td-Vereins-Schirm") is True


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("TD_VEREIN_SCHIRM", "TD-Vereins-Schirm"),
        ("TD-VEREINS-SCHIRM", "TD-Vereins-Schirm"),
        ("TD VEREIN SCHIRM", "TD-Vereins-Schirm"),
        ("TD VEREINS SCHIRM", "TD-Vereins-Schirm"),
        ("TD-VEREINS SCHIRM", "TD-Vereins-Schirm"),
        ("TD-VEREINS-SCHIRMS", "TD-Vereins-Schirm"),
        ("TD-VEREINSSCHIRM", "Td-Vereinsschirm"),
        ("TD VERREINS SCHIRM", "TD-Vereins-Schirm"),
        ("TD VERREINS-SCHIRM", "TD-Vereins-Schirm"),
        ("TD VEREINS-SCHIRM", "TD-Vereins-Schirm"),
        ("TD VEREINS SCHIRMS", "TD-Vereins-Schirm"),
        ("TD VEREINS-SCHIRMS", "TD-Vereins-Schirm"),
        ("TD_VEREINS_SCHIRM", "TD-Vereins-Schirm"),
        ("TD_VEREINS_SCHIRMS", "TD-Vereins-Schirm"),
        ("TD_VEREINSCHIRM", "Td_Vereinschirm"),
        ("TD_VERREINS_SCHIRM", "TD-Vereins-Schirm"),
        ("TD VERREIN SCHIRM", "TD-Vereins-Schirm"),
        ("TD VERREIN-SCHIRM", "TD-Vereins-Schirm"),
        ("TD VERREIN S SCHIRM", "TD-Vereins-Schirm"),
        ("TD-VEREIN-SCHIRM", "TD-Vereins-Schirm"),
        ("TD-VEREIN SCHIRM", "TD-Vereins-Schirm"),
        ("TD-VEREINSCHIRM", "Td-Vereinschirm"),
    ],
)
def test_td_vereins_schirm_aliases_are_preserved(raw, expected):
    assert normalize_status_code(raw) == expected


@pytest.mark.parametrize(
    ("raw", "canonical"),
    [
        ("SCHUELER_EK1", "Schüler Ek 1"),
        ("SCHUELER_EK2", "Schüler Ek 2"),
        ("SCHUELER_GK6", "Schüler GK 6"),
    ],
)
def test_normalize_status_code_handles_compact_student_level_aliases(raw, canonical):
    assert normalize_status_code(raw) == canonical


@pytest.mark.parametrize(
    "official_code",
    OFFICIAL_STATUS_CODES,
)
def test_official_status_display_label_matches_official_code(official_code):
    assert status_display_label(official_code) == official_code


@pytest.mark.parametrize(
    ("raw", "canonical", "group"),
    [
        ("G TD", "G-TD", "tandem_guest"),
        ("TANDEMMASTER", "TD", "tandem_pilot"),
        ("Videomann", "Video", "video"),
        ("SCHUELER EK 1", "Schüler Ek 1", "instruction_student"),
        ("LEHRER", "Lehrer", "teacher"),
        ("AFF_LEHRER", "Aff-Lehrer", "aff_teacher"),
        ("SCHUELER_AFF_1", "Schueler-Aff-1", "aff_student_1"),
        ("SCHÜLER AFF 2", "Schueler-Aff-2", "aff_student_2"),
        ("AUFFUELLER VEREIN", "Auffüller Verein", "filler"),
        ("MITFLIEGER", "Mitflieger", "tandem_guest"),
    ],
)
def test_classify_status_code_uses_canonical_aliases(raw, canonical, group):
    classification = classify_status_code(raw)

    assert normalize_status_code(raw) == canonical
    assert classification.canonical_code == canonical
    assert group in classification.groups


@pytest.mark.parametrize(
    ("raw", "normalized"),
    [
        ("AFF1", "Aff1"),
        ("AFF-2", "Aff-2"),
        ("SCHUELER-AFF-1-ALT", "Schueler-Aff-1-Alt"),
        ("SCHÜLER_EK1", "Schüler_Ek1"),
    ],
)
def test_classify_status_code_does_not_infer_unlisted_aliases(raw, normalized):
    classification = classify_status_code(raw)

    assert normalize_status_code(raw) == normalized
    assert classification.canonical_code == normalized
    assert classification.groups == frozenset()
