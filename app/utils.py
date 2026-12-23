"""
Utility-Funktionen für App (Parse, Validierung, Format).
Extrahiert aus routes/load.py und anderen für Wiederverwendbarkeit.
"""

from app.constants import STUDENT_STATUSES, TANDEM_GUEST_STATUSES, COST_STATUSES
from app.helpers.status_code import (
    classify_status_code,
    is_technical_status_code,
    status_group_codes,
)

# ============================================================
# Parse-Utilities
# ============================================================

def parse_int(raw) -> int | None:
    """Parst einen Integer aus String/None, robust."""
    s = (str(raw).strip() if raw is not None else "")
    if not s:
        return None
    try:
        return int(s)
    except Exception:
        return None


def parse_float(raw) -> float | None:
    """Parst einen Float aus String/None."""
    if raw is None:
        return None
    s = str(raw).strip()
    if s == "":
        return None
    try:
        return float(s.replace(",", "."))
    except Exception:
        return None


def parse_bool(raw) -> bool:
    """
    Parst Boolean aus String/None.
    True: "yes", "true", "1", "on", True
    False: alles andere (inclusive None/empty)
    """
    if raw is None or raw is False or raw == "":
        return False
    s = str(raw).lower().strip()
    return s in ("yes", "true", "1", "on")


# ============================================================
# Status-Code Utilities
# ============================================================


def _is_student_specific_status(code: str, label: str) -> bool:
    return code in status_group_codes("student")


def _is_teacher_specific_status(code: str, label: str) -> bool:
    return code in status_group_codes("teacher") and not _is_aff_student_status(code)


def _is_aff_teacher_status(code: str) -> bool:
    """Ist der kanonische Status ein AFF-Lehrer?"""
    return "aff_teacher" in classify_status_code(code).groups


def _aff_student_level(code: str) -> int:
    groups = classify_status_code(code).groups
    if "aff_student_1" in groups:
        return 1
    if "aff_student_2" in groups:
        return 2
    return 0


def _is_aff_student_status(code: str) -> bool:
    """Ist der kanonische Status ein AFF-Schüler?"""
    return "aff_student" in classify_status_code(code).groups


def _is_cost_status(code: str, label: str) -> bool:
    """Zählt dieser Status für Kosten-Berechnung? (nicht z.B. Besatzer)."""
    return code in COST_STATUSES or is_technical_status_code(code)


def _is_gear_rental_forbidden_status(code: str) -> bool:
    """
    Für diese Statuses ist Schirmmiete NICHT erlaubt.
    (Schüler haben Schirme, Tandem-Gäste auch, etc.)
    """
    return code in STUDENT_STATUSES or code in TANDEM_GUEST_STATUSES
