"""
Validierungs-Utilities für App.
Zentralisiert Validierungslogik aus verschiedenen Routes/Services.
"""

from typing import Optional
from app.constants import VALID_HEIGHTS
from app.helpers.status_code import (
    is_official_or_technical_status_code,
    status_group_codes,
)
from app.models.person import Person


def slot_for_person(person: Optional[Person]) -> str:
    """
    Bestimmt den Slot (Kategorie) einer Person.
    Wird für Status-Validierung verwendet.
    """
    if not person:
        return "unknown"
    
    if person.category == "Guest":
        return "guest"
    elif person.category == "Student":
        return "student"
    elif person.category == "Instructor":
        return "instructor"
    elif person.category == "Staff":
        return "staff"
    else:
        return "other"


def status_allowed_for_person_and_slot(
    code: str, label: str, person: Optional[Person], slot: str
) -> bool:
    """Validiert exakte offizielle Codes für die vorhandene Slot-Logik."""
    code = (code or "").strip()
    if slot == "student":
        return code in status_group_codes("student")
    if slot == "instructor":
        return code in status_group_codes("teacher")
    if slot == "guest":
        return code in status_group_codes("tandem_guest")
    return is_official_or_technical_status_code(code)


def validate_load_entry_height(height: Optional[int]) -> bool:
    """Validiert, ob eine Höhe erlaubt ist (zentrale Höhenquelle)."""
    return height in VALID_HEIGHTS if height else False


def validate_email(email: str) -> bool:
    """Basis-Email-Validierung."""
    if not email or "@" not in email:
        return False
    return len(email) > 5 and "." in email.split("@")[1]
