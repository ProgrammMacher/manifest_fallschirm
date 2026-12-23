import pytest

from app.helpers.status_code import (
    OFFICIAL_STATUS_CODES,
    classify_status_code,
    is_ku_credit_payout_applicable_status,
    is_official_or_technical_status_code,
    normalize_status_code,
    status_code_write_error,
    status_display_label,
)


def test_official_registry_has_20_unique_codes_without_extra_teachers():
    assert len(OFFICIAL_STATUS_CODES) == 20
    assert len(set(OFFICIAL_STATUS_CODES)) == 20
    assert "TD-Vereins-Schirm" not in OFFICIAL_STATUS_CODES
    assert "TD" in OFFICIAL_STATUS_CODES
    assert "tandem_pilot" in classify_status_code("TD").groups

    for code in ("Lehrer Ek 1", "Lehrer Ek 2", "Lehrer GK 6", "Auffüller Lehrer"):
        assert code not in OFFICIAL_STATUS_CODES
        assert "teacher" not in classify_status_code(code).groups

    assert "teacher" in classify_status_code("Lehrer").groups
    assert "teacher" in classify_status_code("Aff-Lehrer").groups


@pytest.mark.parametrize(
    "raw",
    [
        "TD-Vereins-Schirm", "Td-Vereins-Schirm", "TD_VEREIN_SCHIRM",
        "TD-VEREINS-SCHIRM", "TD VEREIN SCHIRM", "TD VEREINS SCHIRM",
        "TD-VEREINS SCHIRM", "TD-VEREINS-SCHIRMS", "TD-VEREINSSCHIRM",
        "TD VERREINS SCHIRM", "TD VERREINS-SCHIRM", "TD VEREINS-SCHIRM",
        "TD VEREINS SCHIRMS", "TD VEREINS-SCHIRMS", "TD_VEREINS_SCHIRM",
        "TD_VEREINS_SCHIRMS", "TD_VEREINSCHIRM", "TD_VERREINS_SCHIRM",
        "TD VERREIN SCHIRM", "TD VERREIN-SCHIRM", "TD VERREIN S SCHIRM",
        "TD-VEREIN-SCHIRM", "TD-VEREIN SCHIRM", "TD-VEREINSCHIRM",
    ],
)
def test_retired_td_variants_are_rejected_without_mapping(raw):
    assert "kein offizieller Sprungstatus" in status_code_write_error(raw)
    assert normalize_status_code(raw) == raw
    assert normalize_status_code(raw) != "TD"
    assert is_ku_credit_payout_applicable_status(raw) is False
    assert classify_status_code(raw).groups == frozenset()


@pytest.mark.parametrize(
    "raw",
    [
        "AFF-LEHRER", "AFF-Lehrer", "SCHUELER-AFF-1", "Schueler_AFF_1",
        "SCHUELER-AFF-2", "SCHÜLER AFF 2", "SCHUELER_EK1", "VEREIN",
        "PARTNERVEREIN", "TANDEMMASTER", "Videomann", "AUFFUELLER VEREIN", "G TD",
    ],
)
def test_historical_aliases_are_not_accepted_or_normalized(raw):
    assert "kein offizieller Sprungstatus" in status_code_write_error(raw)
    assert normalize_status_code(raw) == raw
    assert classify_status_code(raw).groups == frozenset()


def test_official_codes_are_writable_and_have_central_labels():
    expected_labels = {
        "Aff-Lehrer": "AFF-Lehrer",
        "Schueler-Aff-1": "Schüler-AFF-1",
        "Schueler-Aff-2": "Schüler-AFF-2",
    }
    for code in OFFICIAL_STATUS_CODES:
        assert status_code_write_error(code) is None
        assert status_display_label(code) == expected_labels.get(code, code)


def test_video_and_technical_rent_labels_use_the_central_visible_text():
    assert status_display_label("Video") == "Video"
    assert status_display_label("Miete Verein") == "Fallschirmmiete Verein"
    assert status_display_label("Miete Gast") == "Fallschirmmiete Gast"
    assert status_display_label("Miete Tandemmaster") == "Fallschirmmiete Tandemmaster"


@pytest.mark.parametrize(
    "code",
    ["Orga", "Miete", "Schirmmiete", "Miete Tandemmaster", "Miete Fallschirm Tandemmaster"],
)
def test_technical_status_domains_remain_separate(code):
    assert status_code_write_error(code) is None
    assert is_official_or_technical_status_code(code) is True


@pytest.mark.parametrize("code", ["Alter-Status", "AFF-Lehrer", "Schüler-AFF-1", "td", "G_TD"])
def test_unknown_codes_and_visible_labels_are_rejected(code):
    assert "kein offizieller Sprungstatus" in status_code_write_error(code)
    assert is_official_or_technical_status_code(code) is False


def test_normalize_only_trims_and_never_title_cases():
    assert normalize_status_code(" TD ") == "TD"
    assert normalize_status_code(" Alter-Status ") == "Alter-Status"
    assert normalize_status_code("AFF-LEHRER") == "AFF-LEHRER"


@pytest.mark.parametrize(
    ("code", "group"),
    [
        ("G-TD", "tandem_guest"), ("TD", "tandem_pilot"), ("Video", "video"),
        ("Schüler Ek 1", "instruction_student"), ("Lehrer", "teacher"),
        ("Aff-Lehrer", "aff_teacher"), ("Schueler-Aff-1", "aff_student_1"),
        ("Schueler-Aff-2", "aff_student_2"), ("Auffüller Verein", "filler"),
        ("Mitflieger", "tandem_guest"),
    ],
)
def test_classification_uses_exact_official_codes(code, group):
    classification = classify_status_code(code)
    assert classification.canonical_code == code
    assert group in classification.groups


@pytest.mark.parametrize("raw", ["AFF1", "AFF-2", "SCHUELER-AFF-1-ALT", "SCHÜLER_EK1"])
def test_classification_does_not_infer_aliases(raw):
    classification = classify_status_code(raw)
    assert classification.canonical_code == raw
    assert classification.groups == frozenset()
