"""Anzeige-/Klassifikationslogik für die aktive Datenbank.

Wird von der Admin-Datenbankseite und der allgemeinen Serverstatus-Anzeige
genutzt, damit beide Bereiche dieselbe Einordnung liefern.
"""

from __future__ import annotations

import os

STANDARD_DB_FILENAME = "manifest.db"
STANDARD_DB_DIRNAME = os.path.join("ManifestFallschirm", "data")


def standard_database_path(environ: dict | None = None) -> str:
    """Standarddatenbank der installierten Anwendung (ProgramData)."""
    env = environ or os.environ
    programdata = str(env.get("PROGRAMDATA", "") or "").strip() or r"C:\ProgramData"
    return os.path.abspath(os.path.join(programdata, STANDARD_DB_DIRNAME, STANDARD_DB_FILENAME))


def active_database_info(database_path: str, manifest_env: str = "",
                         environ: dict | None = None) -> dict:
    """Liefert Pfad, Typ und Anzeige-Attribute der aktiven Datenbank."""
    raw_path = str(database_path or "").strip()
    active_path = os.path.abspath(raw_path) if raw_path else ""
    standard_path = standard_database_path(environ)
    is_standard = bool(active_path) and os.path.normcase(active_path) == os.path.normcase(standard_path)
    env_name = str(manifest_env or "").strip().lower()
    is_development = env_name in {"dev", "development"}

    if is_standard:
        db_kind = "standard"
        db_label = "Standarddatenbank (ProgramData)"
        tone = "success"
    elif is_development:
        db_kind = "development"
        db_label = "Entwicklungsdatenbank (Projektordner)"
        tone = "warning"
    else:
        db_kind = "custom"
        db_label = "Benutzerdefinierte Datenbank"
        tone = "danger"

    return {
        "path": active_path or "unbekannt",
        "standard_path": standard_path,
        "is_standard": is_standard,
        "is_development": is_development,
        "kind": db_kind,
        "label": db_label,
        "tone": tone,
    }
