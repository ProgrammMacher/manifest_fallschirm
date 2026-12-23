import pytest

from app.helpers.status_code import OFFICIAL_STATUS_CODES
from app.routes.pricing import _clean_label


@pytest.mark.parametrize("official_code", OFFICIAL_STATUS_CODES)
def test_pricing_matrix_uses_central_status_label(official_code):
    expected_labels = {
        "Aff-Lehrer": "AFF-Lehrer",
        "Schueler-Aff-1": "Schüler-AFF-1",
        "Schueler-Aff-2": "Schüler-AFF-2",
    }
    assert _clean_label(official_code, "legacy label") == expected_labels.get(
        official_code, official_code
    )


def test_pricing_matrix_preserves_non_official_technical_label():
    assert _clean_label("Orga", "Organisation") == "Organisation"
