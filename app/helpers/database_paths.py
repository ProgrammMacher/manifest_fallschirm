"""Zentrale Dateinamen und Verzeichnisbeziehungen für die SQLite-Datenbank."""

from __future__ import annotations

import os
from pathlib import Path

DATABASE_FILENAME = "manifest.db"
DATABASE_DIRNAME = "database"
BACKUP_DIRNAME = "backup"
ARCHIVE_DIRNAME = "archive"
TEMP_DIRNAME = "temp"
UPGRADE_REPORT_FILENAME = "upgrade_report.txt"

# Bestehende Importnamen in database_status bleiben kompatibel.
STANDARD_DB_FILENAME = DATABASE_FILENAME
STANDARD_DB_DIRNAME = os.path.join("ManifestFallschirm", "data", DATABASE_DIRNAME)


def active_database_path(data_dir: str | os.PathLike) -> Path:
    """Aktive Datenbank innerhalb der ausgewählten Datenwurzel."""
    return Path(data_dir) / DATABASE_DIRNAME / DATABASE_FILENAME


def development_database_path(project_root: str | os.PathLike) -> Path:
    """Datenbankpfad für den Flask-Start aus dem Projektverzeichnis."""
    return active_database_path(Path(project_root) / "data")


def program_data_database_path(environ: dict | None = None) -> Path:
    """Standarddatenbank der installierten Anwendung unter ProgramData."""
    env = os.environ if environ is None else environ
    programdata = str(env.get("PROGRAMDATA", "") or "").strip() or r"C:\ProgramData"
    return active_database_path(Path(programdata) / "ManifestFallschirm" / "data")


def backup_dir(data_dir: str | os.PathLike) -> Path:
    return Path(data_dir) / BACKUP_DIRNAME


def archive_dir(data_dir: str | os.PathLike) -> Path:
    return Path(data_dir) / ARCHIVE_DIRNAME


def temp_dir(data_dir: str | os.PathLike) -> Path:
    return Path(data_dir) / TEMP_DIRNAME


def upgrade_report_path(data_dir: str | os.PathLike) -> Path:
    return Path(data_dir) / UPGRADE_REPORT_FILENAME


def resolve_data_dir(
    database_path: str | os.PathLike,
    data_dir: str | os.PathLike | None = None,
) -> Path:
    """Liefert die Datenwurzel, auch für ältere Aufrufkontexte ohne DATA_DIR."""
    if data_dir is not None and str(data_dir).strip():
        return Path(data_dir).resolve()
    active_path = Path(database_path).resolve()
    if active_path.parent.name.casefold() == DATABASE_DIRNAME.casefold():
        return active_path.parent.parent
    return active_path.parent
