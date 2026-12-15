"""Zentrale Schutz-Absicherung für die Testsuite.

Verbindliche Regel (siehe `.clinerules`):
`C:\\manifest_fallschirm\\data\\manifest.db` ist eine Echtdatenbank und
darf von automatisierten Tests NIEMALS beschrieben werden.

Drei Schutzebenen:
1. Fail-Fast beim Start (`pytest_configure`): Zeigt die Testumgebung auf die
   Echtdatenbank, wird die Session sofort abgebrochen.
2. Kapselung von `app.helpers.upgrade_review.select_database_path`: Ein
   aufgelöster Pfad == Echtdatenbank bricht hart ab.
3. Kapselung von `sqlite3.connect`: Direkte/SQLAlchemy-Verbindungen zur
   Echtdatenbank brechen hart ab.

Zusätzlich setzt eine autouse-Fixture je Test eine sichere, temporäre
`MANIFEST_RUNTIME_HOME`, damit vergessene Isolation nicht auf den
Projekt-Datenordner zurückfällt.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LIVE_DB_PATH = (PROJECT_ROOT / "data" / "manifest.db").resolve()
_LIVE_DB_NORM = os.path.normcase(str(LIVE_DB_PATH))


class LiveDatabaseProtectionError(RuntimeError):
    """Ausgelöst, wenn ein Test die geschützte Echtdatenbank öffnen würde."""


def _normalize_target(database: Any) -> Path | None:
    """Ermittelt den Dateipfad einer SQLite-Zielangabe (str/bytes/PathLike)."""
    if isinstance(database, bytes):
        database = database.decode("utf-8", "ignore")
    if isinstance(database, os.PathLike):
        database = os.fspath(database)
    if not isinstance(database, str):
        return None

    raw = database.strip()
    if not raw or raw == ":memory:":
        return None

    # SQLite-URI: file:<pfad>?params bzw. file::memory:
    if raw.startswith("file:"):
        raw = raw[5:]
        raw = raw.split("?", 1)[0].split("#", 1)[0]
        if raw in ("", ":memory:"):
            return None

    try:
        path = Path(raw)
        if not path.is_absolute():
            path = Path.cwd() / path
        return path.resolve(strict=False)
    except (OSError, ValueError):
        return None


def _is_live_database(database: Any) -> bool:
    """True, wenn die Zielangabe auf die geschützte Echtdatenbank zeigt."""
    path = _normalize_target(database)
    if path is None:
        return False
    return os.path.normcase(str(path)) == _LIVE_DB_NORM


def _assert_not_live_database(database: Any, context: str) -> None:
    if _is_live_database(database):
        raise LiveDatabaseProtectionError(
            "ABBRUCH: Automatischer Test/Prozess würde die geschützte "
            f"Echtdatenbank öffnen ({LIVE_DB_PATH}). Kontext: {context}. "
            "Tests müssen In-Memory-, Temp- oder Fixture-Datenbanken verwenden."
        )


def _ambient_env_uses_live_database() -> bool:
    """Prüft die Umgebung so, wie `create_app` den DB-Pfad auflöst.

    `MANIFEST_DB_PATH` wird von der App nur als absoluter Pfad direkt genutzt;
    relative Werte werden gegen das Instance-Verzeichnis aufgelöst und können
    daher nicht die Projekt-Echtdatenbank treffen.
    """
    raw = os.environ.get("MANIFEST_DB_PATH", "").strip()
    if raw and raw != ":memory:":
        candidate = raw
        if candidate.startswith("file:"):
            candidate = candidate[5:].split("?", 1)[0]
        if os.path.isabs(candidate) and _is_live_database(candidate):
            return True

    runtime_home = os.environ.get("MANIFEST_RUNTIME_HOME", "").strip()
    if runtime_home:
        data_dir = Path(runtime_home) / "data" / "manifest.db"
        if _is_live_database(data_dir):
            return True

    return False


def pytest_configure(config: pytest.Config) -> None:
    """Fail-Fast: Session sofort abbrechen, wenn die Env auf Echtdaten zeigt."""
    if _ambient_env_uses_live_database():
        pytest.exit(
            "ABBRUCH: Die Testumgebung zeigt auf die geschützte Echtdatenbank "
            f"{LIVE_DB_PATH}. Bitte MANIFEST_DB_PATH/MANIFEST_RUNTIME_HOME auf "
            "ein temporäres Testverzeichnis setzen.",
            returncode=2,
        )


@pytest.fixture(scope="session", autouse=True)
def _manifest_live_db_guard():
    """Kapselt App-Pfadauflösung und direkte sqlite3-Verbindungen (Session)."""
    monkeypatch = pytest.MonkeyPatch()

    original_connect = sqlite3.connect

    def guarded_connect(database, *args, **kwargs):
        _assert_not_live_database(database, "sqlite3.connect")
        return original_connect(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", guarded_connect)

    try:
        from app.helpers import upgrade_review
    except Exception:
        upgrade_review = None  # App (noch) nicht importierbar: sqlite-Guard bleibt aktiv.

    if upgrade_review is not None:
        original_select = upgrade_review.select_database_path

        def guarded_select_database_path(*args, **kwargs):
            selected = original_select(*args, **kwargs)
            _assert_not_live_database(selected, "select_database_path")
            return selected

        monkeypatch.setattr(
            upgrade_review, "select_database_path", guarded_select_database_path
        )

    try:
        yield
    finally:
        monkeypatch.undo()


@pytest.fixture(autouse=True)
def _isolate_manifest_runtime_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Setzt pro Test ein sicheres, temporäres Runtime-Home (kein Live-Fallback)."""
    if _ambient_env_uses_live_database():
        pytest.exit(
            "ABBRUCH: Test würde gegen die geschützte Echtdatenbank laufen. "
            "Bitte MANIFEST_DB_PATH/MANIFEST_RUNTIME_HOME auf temporäre Pfade setzen.",
            returncode=2,
        )

    runtime_home = tmp_path / "manifest_runtime_home"
    (runtime_home / "data").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime_home))
    yield

