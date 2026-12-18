"""
Zentrale Konstanten für Status-Codes, Validierung, etc.
"""

# ============================================================
# Status-Kategorien (aus load.py + billing_service.py konsolidiert)
# ============================================================

# Schüler-Status (inkl. AFF-Schüler)
STUDENT_STATUSES = {
    "Schüler",
    "Schüler Ek 1",
    "Schüler Ek 2",
    "Schüler Ergänz 4",
    "Schüler GK 6",
    "Schueler-Aff-1",
    "Schueler-Aff-2",
}

# Tandem-Gast-Status
TANDEM_GUEST_STATUSES = {
    "G-TD",
    "G-TD-Video",
    "Mitflieger",
}

# Status die keine Schirmmiete erlauben
NO_RENT_STATUSES = STUDENT_STATUSES | TANDEM_GUEST_STATUSES

# Tandemmaster
TM_STATUSES = {
    "TD",
    "TD-Vereins-Schirm",
}

# Video-Personal
VIDEO_STATUSES = {
    "Video",
}

# Gäste
GUEST_STATUSES = {
    "Gast",
    "Auffüller Gast",
}

# Partner-Verein
PARTNER_MEMBER_STATUSES = {
    "Partner-Verein",
    "Auffüller Partner-Verein",
}

# Vereinsmitglieder
MEMBER_STATUSES = {
    "Verein",
    "Auffüller Verein",
    "Lehrer",
    "Aff-Lehrer",
    "Lehrer Ek 1",
    "Lehrer Ek 2",
    "Lehrer GK 6",
    "Auffüller Lehrer",
}

# Kosten-relevante Status
COST_STATUSES = STUDENT_STATUSES | TANDEM_GUEST_STATUSES | {"Schirmmiete", "Orga", "Miete"}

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
TEACHER_STATUSES = {
    "Lehrer",
    "Aff-Lehrer",
    "Lehrer Ek 1",
    "Lehrer Ek 2",
    "Lehrer GK 6",
    "Auffüller Lehrer",
}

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
