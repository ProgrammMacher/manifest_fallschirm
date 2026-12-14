"""Schutz vor unbeabsichtigter Neuanlage einer leeren Datenbank.

Die Prüfung wird nur aufgerufen, wenn der ermittelte Datenbankpfad fehlt.
Existieren Hinweise auf eine bereits verwendete Installation, muss der Nutzer
die Neuanlage ausdrücklich bestätigen.
"""

from __future__ import annotations

import ctypes
import os
from pathlib import Path


class DatabaseCreationCancelled(RuntimeError):
    """Der Nutzer hat die Neuanlage einer leeren Datenbank abgelehnt."""


_MARKER_FILES = ("upgrade_report.txt", "migration_notice.json")


def existing_installation_markers(database_path: str) -> list[str]:
    """Liefert vorhandene Hinweise auf eine bereits verwendete Installation.

    Bewusst nur bestehende Marker, keine neue Installationsdatei:
    - data/backup (wird bei vorhandener DB angelegt),
    - upgrade_report.txt,
    - migration_notice.json.
    """
    data_dir = Path(database_path).resolve().parent
    markers: list[str] = []
    backup_dir = data_dir / "backup"
    if backup_dir.is_dir():
        markers.append(str(backup_dir))
    for filename in _MARKER_FILES:
        marker = data_dir / filename
        if marker.is_file():
            markers.append(str(marker))
    return markers


def _ask_user(message: str, *, messagebox=None) -> bool:
    """Fragt nativ nach; nur IDYES gilt als Zustimmung.

    ``messagebox`` ist im Test injizierbar. Das Schließen des Fensters (X)
    liefert IDCANCEL und wird damit wie „Nein“ behandelt.
    """
    if messagebox is None:
        if os.name != "nt":
            # Auf Nicht-Windows-Systemen sicher abbrechen, statt still eine
            # leere DB anzulegen.
            return False
        messagebox = ctypes.windll.user32.MessageBoxW
    MB_YESNO = 0x00000004
    MB_ICONWARNING = 0x00000030
    result = messagebox(0, message, "MANIFeST OU - Datenbank fehlt", MB_YESNO | MB_ICONWARNING)
    return result == 6  # IDYES


def confirm_create_missing_database(database_path: str, *, confirm=None) -> None:
    """Bricht ab, wenn eine bestehende Installation ihre DB verloren hat.

    Ohne Marker (Erstinstallation) wird ohne Dialog fortgefahren.
    Mit Markern muss der Nutzer die Neuanlage bestätigen; Nein/X lösen
    ``DatabaseCreationCancelled`` aus.
    """
    markers = existing_installation_markers(database_path)
    if not markers:
        return

    message = (
        "Die erwartete Datenbank wurde nicht gefunden.\n\n"
        f"Erwarteter Speicherort:\n{database_path}\n\n"
        "Es würde eine neue leere Datenbank erstellt werden.\n"
        "Vorhandene Sicherungen bleiben unverändert.\n\n"
        "Möchten Sie fortfahren?"
    )
    accepted = confirm() if confirm is not None else _ask_user(message)
    if not accepted:
        raise DatabaseCreationCancelled(
            "Die Neuanlage der Datenbank wurde vom Nutzer abgelehnt."
        )
