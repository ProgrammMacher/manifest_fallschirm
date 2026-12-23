from dataclasses import dataclass
from typing import Dict


@dataclass(frozen=True)
class StatusClassification:
    canonical_code: str
    groups: frozenset[str]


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
    "Video",
    "Mitflieger",
    "Auffüller Verein",
    "Auffüller Gast",
    "Auffüller Partner-Verein",
)

# Zentrale sichtbare Labels; interne Codes bleiben davon unabhängig.
DISPLAY_LABELS: Dict[str, str] = {code: code for code in OFFICIAL_STATUS_CODES}
DISPLAY_LABELS.update({
    "Aff-Lehrer": "AFF-Lehrer",
    "Schueler-Aff-1": "Schüler-AFF-1",
    "Schueler-Aff-2": "Schüler-AFF-2",
    "Miete Verein": "Fallschirmmiete Verein",
    "Miete Gast": "Fallschirmmiete Gast",
    "Miete Tandemmaster": "Fallschirmmiete Tandemmaster",
})

_STATUS_GROUPS: Dict[str, frozenset[str]] = {
    "student": frozenset({
        "Schüler", "Schüler Ek 1", "Schüler Ek 2", "Schüler Ergänz 4", "Schüler GK 6",
        "Schueler-Aff-1", "Schueler-Aff-2",
    }),
    "instruction_student": frozenset({
        "Schüler", "Schüler Ek 1", "Schüler Ek 2", "Schüler Ergänz 4", "Schüler GK 6",
    }),
    "teacher": frozenset({"Lehrer", "Aff-Lehrer"}),
    "member": frozenset({"Verein", "Auffüller Verein", "Lehrer", "Aff-Lehrer"}),
    "partner_member": frozenset({"Partner-Verein", "Auffüller Partner-Verein"}),
    "guest": frozenset({"Gast", "Auffüller Gast"}),
    "aff_teacher": frozenset({"Aff-Lehrer"}),
    "aff_student": frozenset({"Schueler-Aff-1", "Schueler-Aff-2"}),
    "aff_student_1": frozenset({"Schueler-Aff-1"}),
    "aff_student_2": frozenset({"Schueler-Aff-2"}),
    "tandem_guest": frozenset({"G-TD", "G-TD-Video", "Mitflieger"}),
    "tandem_pilot": frozenset({"TD"}),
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


def get_status_groups() -> Dict[str, list[str]]:
    """Serialisiert die vorhandene Gruppenregistry für Templates/JavaScript."""
    return {name: sorted(codes) for name, codes in _STATUS_GROUPS.items()}


def status_group_codes(name: str) -> frozenset[str]:
    return _STATUS_GROUPS[name]


def normalize_status_code(raw: str | None) -> str:
    """Entfernt nur Leerzeichen; Aliasse oder Schreibweisen werden nicht umgewandelt."""
    return str(raw or "").strip()


def is_technical_status_code(raw: str | None) -> bool:
    """Technische Miet-/Orga-Codes sind keine normalen Sprungstatus."""
    code = normalize_status_code(raw)
    return code in {"Orga", "Miete", "Schirmmiete"} or code.startswith("Miete ")


def is_official_or_technical_status_code(raw: str | None) -> bool:
    code = normalize_status_code(raw)
    return code in OFFICIAL_STATUS_CODES or is_technical_status_code(code)


def status_code_write_error(raw: str | None) -> str | None:
    """Validiert neue normale Status exakt; technische Domänen bleiben separat."""
    code = normalize_status_code(raw)
    if not code:
        return "Statuscode fehlt."
    if is_technical_status_code(code):
        return None
    if code not in OFFICIAL_STATUS_CODES:
        return (
            f"Der Statuscode '{code}' ist kein offizieller Sprungstatus. "
            "Es sind ausschließlich die exakten offiziellen Codes zulässig."
        )
    return None


def status_display_label(raw: str | None) -> str:
    code = normalize_status_code(raw)
    return DISPLAY_LABELS.get(code, code)


def is_ku_credit_payout_applicable_status(raw: str | None) -> bool:
    """Gibt an, ob ein Status die KU-Gutschrift-Basissteuerung anzeigen darf."""
    return normalize_status_code(raw) in {"TD", "Video", "Aff-Lehrer"}


def classify_status_code(raw: str | None) -> StatusClassification:
    """Ordnet ausschließlich exakte Codes den vorhandenen Fachgruppen zu."""
    code = normalize_status_code(raw)
    groups = frozenset(
        group for group, codes in _STATUS_GROUPS.items()
        if code in codes
    )
    return StatusClassification(canonical_code=code, groups=groups)
