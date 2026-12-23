"""
Zentrale Konstanten für Status-Codes, Validierung, etc.
"""

from app.helpers.status_code import status_group_codes

# ============================================================
# Status-Kategorien aus der zentralen Registry
# ============================================================

STUDENT_STATUSES = status_group_codes("student")
TANDEM_GUEST_STATUSES = status_group_codes("tandem_guest")
NO_RENT_STATUSES = status_group_codes("gear_rental_forbidden")
TM_STATUSES = status_group_codes("tandem_pilot")
VIDEO_STATUSES = status_group_codes("video")

# Gäste
GUEST_STATUSES = status_group_codes("guest")

# Partner-Verein
PARTNER_MEMBER_STATUSES = status_group_codes("partner_member")

# Vereinsmitglieder
MEMBER_STATUSES = status_group_codes("member")

# Kosten-relevante Status
COST_STATUSES = status_group_codes("cost_eligible")

# ============================================================
# Absprunghöhen (zentrale Single Source of Truth)
# ------------------------------------------------------------
# Gültige Höhen für Flüge (fachlich erlaubte Absprunghöhen).
# Neue Höhen NUR hier ergänzen – alle anderen Stellen im Projekt
# leiten ihre Höhenlisten ausschließlich aus dieser Quelle ab.
#
# Reihenfolge:
#   - get_valid_heights()      -> aufsteigend (Preislisten, PDF)
#   - get_valid_heights_desc() -> absteigend (Aircraft-Checkboxen, Load-Dropdowns)
# ============================================================
_VALID_HEIGHTS_SET = {600, 1500, 3000, 3500, 4000, 6000, 7500}

# Rückwärtskompatibles Set für bestehende Validierungen ("x in VALID_HEIGHTS").
VALID_HEIGHTS = _VALID_HEIGHTS_SET


def get_valid_heights() -> list:
    """Aufsteigend sortierte Liste der gültigen Absprunghöhen (für Preislisten/PDF)."""
    return sorted(_VALID_HEIGHTS_SET)


def get_valid_heights_desc() -> list:
    """Absteigend sortierte Liste der gültigen Absprunghöhen (für Dropdowns/Checkboxen)."""
    return sorted(_VALID_HEIGHTS_SET, reverse=True)

# ============================================================
# Billing-spezifische Konstanten
# ============================================================

# Zahlungsstatus fuer Rechnungen
INVOICE_PAYMENT_STATE_OPEN = "open"
INVOICE_PAYMENT_STATE_SEPA_PENDING = "sepa_pending"
INVOICE_PAYMENT_STATE_SEPA_EXPORTED = "sepa_exported"
INVOICE_PAYMENT_STATE_PAID = "paid"
INVOICE_PAYMENT_STATE_SEPA_RETURNED = "sepa_returned"

INVOICE_PAYMENT_STATES = {
    INVOICE_PAYMENT_STATE_OPEN,
    INVOICE_PAYMENT_STATE_SEPA_PENDING,
    INVOICE_PAYMENT_STATE_SEPA_EXPORTED,
    INVOICE_PAYMENT_STATE_PAID,
    INVOICE_PAYMENT_STATE_SEPA_RETURNED,
}

# Lehrer-Status
TEACHER_STATUSES = status_group_codes("teacher")

# Alle "echten" Statuses (nicht Besatzer/Gast)
PERSON_STATUSES = (
    STUDENT_STATUSES
    | TEACHER_STATUSES
    | TM_STATUSES
    | GUEST_STATUSES
    | PARTNER_MEMBER_STATUSES
    | MEMBER_STATUSES
)


# ============================================================
# Ausbildungskurse (Phase 1) – technische Kurskennungen
# ------------------------------------------------------------
# Kursreferenz auf Rechnungen erfolgt über invoice_item.manual_position_code.
# Vollständige Kursrechnungen verwenden FULL_COURSE_CODES (geben Ausbildungssprünge
# frei). Anzahlungen verwenden DEPOSIT_COURSE_CODES (geben KEINE Sprünge frei).
# ============================================================
FULL_COURSE_CODES = frozenset({
    "course_ek1",
    "course_ek2",
    "course_ergaenz",
    "course_gk",
    "course_ffk",
    "course_refresh",
    "course_aff",
})

DEPOSIT_COURSE_CODES = frozenset({
    "course_ek1_deposit",
    "course_ek2_deposit",
    "course_ergaenz_deposit",
    "course_gk_deposit",
    "course_ffk_deposit",
    "course_refresh_deposit",
    "course_aff_deposit",
})

TRAINING_STATUSES_ORDERED = (
    "Schüler Ek 1",
    "Schüler Ek 2",
    "Schüler Ergänz 4",
    "Schüler GK 6",
)

# Statuscodes, die als verbrauchte klassische Ausbildungssprünge zählen.
# Basisstatus "Schüler" ist bewusst NICHT enthalten; AFF-Status werden separat
# (getrennt nach Lehreranzahl) behandelt.
TRAINING_STATUSES = frozenset(TRAINING_STATUSES_ORDERED)
