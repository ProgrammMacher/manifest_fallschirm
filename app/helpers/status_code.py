# C:\manifest_fallschirm\app\helpers\status_code.py

from dataclasses import dataclass
from typing import Dict


@dataclass(frozen=True)
class StatusClassification:
    canonical_code: str
    groups: frozenset[str]


# =========================================================
# Kanonische Statuscodes
# Alle Varianten (technisch, historisch, UI) werden
# auf EINEN fachlichen Code normalisiert.
# =========================================================
CANONICAL: Dict[str, str] = {

    # -------------------------
    # Verein / Gast
    # -------------------------
    "VEREIN": "Verein",
    "VEREINSMITGLIED": "Verein",

    "PARTNER VEREIN": "Partner-Verein",
    "PARTNERVEREIN": "Partner-Verein",
    "PARTNER_VEREIN": "Partner-Verein",
    "PARTNER-VEREIN": "Partner-Verein",

    "GAST": "Gast",

    # -------------------------
    # Schüler
    # -------------------------
    "SCHUELER": "Schüler",
    "SCHÜLER": "Schüler",

    "SCHUELER EK1": "Schüler Ek 1",
    "SCHUELER EK 1": "Schüler Ek 1",
    "SCHÜLER EK 1": "Schüler Ek 1",

    "SCHUELER EK2": "Schüler Ek 2",
    "SCHUELER EK 2": "Schüler Ek 2",
    "SCHÜLER EK 2": "Schüler Ek 2",

    "SCHUELER GK6": "Schüler GK 6",
    "SCHUELER GK 6": "Schüler GK 6",
    "SCHÜLER GK 6": "Schüler GK 6",

    "SCHUELER ERGAENZ 4": "Schüler Ergänz 4",
    "SCHUELER ERGÄNZ 4": "Schüler Ergänz 4",
    "SCHÜLER ERGAENZ 4": "Schüler Ergänz 4",
    "SCHÜLER ERGÄNZ 4": "Schüler Ergänz 4",

    # -------------------------
    # Lehrer
    # -------------------------
    "LEHRER": "Lehrer",
    "AFF LEHRER": "Aff-Lehrer",
    "AFF-LEHRER": "Aff-Lehrer",
    "AFF_LEHRER": "Aff-Lehrer",

    # -------------------------
    # AFF-Schüler
    # -------------------------
    "SCHUELER AFF 1": "Schueler-Aff-1",
    "SCHUELER-AFF-1": "Schueler-Aff-1",
    "SCHUELER_AFF_1": "Schueler-Aff-1",
    "SCHÜLER AFF 1": "Schueler-Aff-1",

    "SCHUELER AFF 2": "Schueler-Aff-2",
    "SCHUELER-AFF-2": "Schueler-Aff-2",
    "SCHUELER_AFF_2": "Schueler-Aff-2",
    "SCHÜLER AFF 2": "Schueler-Aff-2",

    # -------------------------
    # Tandem
    # -------------------------
    "TD": "TD",
    "TANDEMMASTER": "TD",

    "TD_VEREIN_SCHIRM": "TD-Vereins-Schirm",
    "TD-VEREINS-SCHIRM": "TD-Vereins-Schirm",
    "TD VEREIN SCHIRM": "TD-Vereins-Schirm",
    "TD VEREINS SCHIRM": "TD-Vereins-Schirm",
    "TD-VEREINS SCHIRM": "TD-Vereins-Schirm",
    "TD-VEREINS-SCHIRMS": "TD-Vereins-Schirm",
    "TD-VEREINSSCHIRM": "TD-Vereins-Schirm",
    "TD VERREINS SCHIRM": "TD-Vereins-Schirm",
    "TD VERREINS-SCHIRM": "TD-Vereins-Schirm",
    "TD VEREINS-SCHIRM": "TD-Vereins-Schirm",
    "TD VEREINS SCHIRMS": "TD-Vereins-Schirm",
    "TD VEREINS-SCHIRMS": "TD-Vereins-Schirm",
    "TD_VEREINS_SCHIRM": "TD-Vereins-Schirm",
    "TD_VEREINS_SCHIRMS": "TD-Vereins-Schirm",
    "TD_VEREINSCHIRM": "TD-Vereins-Schirm",
    "TD_VERREINS_SCHIRM": "TD-Vereins-Schirm",
    "TD VERREIN SCHIRM": "TD-Vereins-Schirm",
    "TD VERREIN-SCHIRM": "TD-Vereins-Schirm",
    "TD VERREIN S SCHIRM": "TD-Vereins-Schirm",
    "TD-VEREIN-SCHIRM": "TD-Vereins-Schirm",
    "TD-VEREIN SCHIRM": "TD-Vereins-Schirm",
    "TD-VEREINSCHIRM": "TD-Vereins-Schirm",

    "G-TD": "G-TD",
    "G TD": "G-TD",
    "G_TD": "G-TD",

    "G-TD-VIDEO": "G-TD-Video",
    "G TD VIDEO": "G-TD-Video",
    "G_TD_VIDEO": "G-TD-Video",

    # -------------------------
    # Video
    # -------------------------
    "VIDEO": "Video",
    "VIDEOMANN": "Video",

    # -------------------------
    # Mitflieger
    # -------------------------
    "MITFLIEGER": "Mitflieger",

    # -------------------------
    # Auffüller
    # -------------------------
    "AUFFUELLER VEREIN": "Auffüller Verein",
    "AUFFUELLER_VEREIN": "Auffüller Verein",
    "AUFFÜLLER VEREIN": "Auffüller Verein",

    "AUFFUELLER GAST": "Auffüller Gast",
    "AUFFUELLER_GAST": "Auffüller Gast",
    "AUFFÜLLER GAST": "Auffüller Gast",

    "AUFFUELLER PARTNER VEREIN": "Auffüller Partner-Verein",
    "AUFFUELLER_PARTNER_VEREIN": "Auffüller Partner-Verein",
    "AUFFÜLLER PARTNER VEREIN": "Auffüller Partner-Verein",
    "AUFFÜLLER PARTNER-VEREIN": "Auffüller Partner-Verein",

    # -------------------------
    # Organisation
    # -------------------------
    "ORGA": "Orga",
}


OFFICIAL_STATUS_CODES = (
    "Verein",
    "Partner-Verein",
    "Gast",
    "Lehrer",
    "Aff-Lehrer",
    "Schüler",
    "Schüler Ek 1",
    "Schüler Ek 2",
    "Schüler Ergänz 4",
    "Schüler GK 6",
    "Schueler-Aff-1",
    "Schueler-Aff-2",
    "G-TD",
    "G-TD-Video",
    "TD",
    "TD-Vereins-Schirm",
    "Video",
    "Mitflieger",
    "Auffüller Verein",
    "Auffüller Gast",
    "Auffüller Partner-Verein",
)


# Official labels intentionally match their official status codes.
DISPLAY_LABELS: Dict[str, str] = {
    code: code for code in OFFICIAL_STATUS_CODES
}


_STATUS_GROUPS: Dict[str, frozenset[str]] = {
    "student": frozenset({
        "Schüler", "Schüler Ek 1", "Schüler Ek 2", "Schüler Ergänz 4", "Schüler GK 6",
        "Schueler-Aff-1", "Schueler-Aff-2",
    }),
    "instruction_student": frozenset({
        "Schüler", "Schüler Ek 1", "Schüler Ek 2", "Schüler Ergänz 4", "Schüler GK 6",
    }),
    "teacher": frozenset({
        "Lehrer", "Lehrer Ek 1", "Lehrer Ek 2", "Lehrer GK 6",
        "Aff-Lehrer", "Auffüller Lehrer",
    }),
    "aff_teacher": frozenset({"Aff-Lehrer"}),
    "aff_student": frozenset({"Schueler-Aff-1", "Schueler-Aff-2"}),
    "aff_student_1": frozenset({"Schueler-Aff-1"}),
    "aff_student_2": frozenset({"Schueler-Aff-2"}),
    "tandem_guest": frozenset({"G-TD", "G-TD-Video", "Mitflieger"}),
    "tandem_pilot": frozenset({"TD", "TD-Vereins-Schirm"}),
    "video": frozenset({"Video"}),
    "filler": frozenset({
        "Auffüller Verein", "Auffüller Gast", "Auffüller Partner-Verein",
    }),
    "cost_marker": frozenset({"Miete", "Schirmmiete", "Orga"}),
    "cost_eligible": frozenset({
        "Schüler", "Schüler Ek 1", "Schüler Ek 2", "Schüler Ergänz 4", "Schüler GK 6",
        "Schueler-Aff-1", "Schueler-Aff-2",
        "G-TD", "G-TD-Video", "Mitflieger",
        "Miete", "Schirmmiete", "Orga",
    }),
    "gear_rental_forbidden": frozenset({
        "Schüler", "Schüler Ek 1", "Schüler Ek 2", "Schüler Ergänz 4", "Schüler GK 6",
        "Schueler-Aff-1", "Schueler-Aff-2",
        "G-TD", "G-TD-Video", "Mitflieger",
    }),
}


def status_display_label(raw: str | None) -> str:
    """
    Gibt die leserliche Anzeigebezeichnung für einen Statuscode zurück.
    Normalisiert zuerst auf kanonischen Code, dann schlägt es in DISPLAY_LABELS nach.
    Fallback: original (nicht verändert, damit normale Status wie 'Verein' unverändert bleiben).
    """
    if not raw:
        return ""
    canonical = normalize_status_code(raw)
    return DISPLAY_LABELS.get(canonical, canonical)


# =========================================================
# Zentrale Normalisierungsfunktion
# (WIRD IM GANZEN SYSTEM VERWENDET!)
# =========================================================
def is_ku_credit_payout_applicable_status(raw: str | None) -> bool:
    """Gibt an, ob ein Status die KU-Gutschrift-Basissteuerung anzeigen darf."""
    canonical = normalize_status_code(raw)
    return canonical in {"TD", "TD-Vereins-Schirm", "Video", "Aff-Lehrer"}


def normalize_status_code(raw: str | None) -> str:
    """
    Normalisiert beliebige Status-Eingaben auf einen
    kanonischen fachlichen Statuscode.

    - tolerant gegenüber Groß/Kleinschreibung
    - tolerant gegenüber _ / - / Leerzeichen
    - garantiert stabilen Rückgabewert
    """
    if not raw:
        return ""

    s = str(raw).strip()

    # Vereinheitlichung
    s_norm = (
        s.upper()
        .replace("-", " ")
        .replace("_", " ")
        .replace("  ", " ")
        .strip()
    )

    # Direkt-Match
    if s_norm in CANONICAL:
        return CANONICAL[s_norm]

    # Fallback: Original (Titel-Case)
    return s.title()


def classify_status_code(raw: str | None) -> StatusClassification:
    """Return canonical status groups without context-specific label heuristics."""
    canonical = normalize_status_code(raw)
    groups = frozenset(
        group for group, codes in _STATUS_GROUPS.items()
        if canonical in codes
    )
    return StatusClassification(canonical_code=canonical, groups=groups)
