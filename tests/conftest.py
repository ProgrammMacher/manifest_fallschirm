"""Zentrale Schutz-Absicherung für die Testsuite.

Die geschützte Entwicklungsdatenbank wird immer blockiert. Zusätzlich kann ein
strenger, opt-in Isolationsmodus über ``MANIFEST_TEST_ISOLATION_ROOT`` aktiviert
werden. Dann sind SQLite-Ziele, Runtime-/Secrets-Pfade und ``tmp_path`` auf ein
eindeutiges Verzeichnis unterhalb des System-Temp-Ordners beschränkt. Der Modus
blockiert außerdem automatische Upgrades, nicht freigegebene Initialisierungen,
Netzwerk-/SMTP-Zugriffe und externe Prozesse. Ohne die Variable bleibt das
bisherige Testverhalten erhalten.
"""

from __future__ import annotations

import os
import sqlite3
import tempfile
from pathlib import Path
from typing import Any, Callable
from urllib.parse import unquote, urlsplit

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
LIVE_DB_PATHS = (
    (PROJECT_ROOT / "data" / "manifest.db").resolve(),
    (PROJECT_ROOT / "data" / "database" / "manifest.db").resolve(),
    Path(r"C:\ProgramData\ManifestFallschirm\data\manifest.db").resolve(),
    Path(r"C:\ProgramData\ManifestFallschirm\data\database\manifest.db").resolve(),
)
# Kompatibilität für bestehende Isolationstests; geschützt sind alle vier Pfade.
LIVE_DB_PATH = LIVE_DB_PATHS[0]
_LIVE_DB_NORMS = {os.path.normcase(str(path)) for path in LIVE_DB_PATHS}
LIVE_DB_PATH_LIST = ", ".join(str(path) for path in LIVE_DB_PATHS)
STRICT_ROOT_ENV = "MANIFEST_TEST_ISOLATION_ROOT"
_CONFIGURE_MONKEYPATCH: pytest.MonkeyPatch | None = None
_STRICT_ROOT_CONFIGURED = False
_PINNED_STRICT_ROOT: Path | None = None
_PINNED_STRICT_ROOT_RAW: str | None = None


class LiveDatabaseProtectionError(RuntimeError):
    """Ausgelöst, wenn ein Test ein nicht freigegebenes DB-Ziel öffnen würde."""


class TestNetworkProtectionError(RuntimeError):
    """Ausgelöst bei einem Netzwerk-/SMTP-Zugriff im strikten Testmodus."""


class TestExternalProcessProtectionError(RuntimeError):
    """Ausgelöst bei einem externen Prozess im strikten Testmodus."""


def _target_text(database: Any) -> str | None:
    if isinstance(database, bytes):
        database = database.decode("utf-8", "ignore")
    if isinstance(database, os.PathLike):
        database = os.fspath(database)
    return database if isinstance(database, str) else None


def _is_memory_target(database: Any) -> bool:
    raw = _target_text(database)
    if raw is None:
        return False
    raw = raw.strip()
    if raw.lower() == ":memory:":
        return True
    if not raw.lower().startswith("file:"):
        return False
    target = raw[5:].split("?", 1)[0].split("#", 1)[0]
    return target.lower() == ":memory:"


def _normalize_target(database: Any) -> Path | None:
    """Ermittelt den Dateipfad nativer und URI-basierter SQLite-Ziele."""
    raw = _target_text(database)
    if raw is None:
        return None
    raw = raw.strip()
    if not raw or raw.lower() == ":memory:":
        return None

    if raw.lower().startswith("file:"):
        uri = raw
        raw = raw[5:].split("?", 1)[0].split("#", 1)[0]
        if not raw or raw.lower() == ":memory:":
            return None
        if raw.startswith("//"):
            parsed = urlsplit(uri)
            raw = unquote(parsed.path)
            if parsed.netloc and parsed.netloc.lower() != "localhost":
                raw = f"//{parsed.netloc}{raw}"
        else:
            raw = unquote(raw)
        # file:///C:/... und file:/C:/... sind Windows-Laufwerkspfade.
        if os.name == "nt" and len(raw) >= 3 and raw[0] == "/" and raw[2] == ":":
            raw = raw[1:]

    try:
        path = Path(raw)
        if not path.is_absolute():
            path = Path.cwd() / path
        return path.resolve(strict=False)
    except (OSError, ValueError):
        return None


def _is_live_database(database: Any) -> bool:
    """True, wenn die Zielangabe auf eine geschützte Echtdatenbank zeigt."""
    path = _normalize_target(database)
    if path is None:
        return False
    return os.path.normcase(str(path)) in _LIVE_DB_NORMS


def _assert_not_live_database(database: Any, context: str) -> None:
    if _is_live_database(database):
        raise LiveDatabaseProtectionError(
            "ABBRUCH: Automatischer Test/Prozess würde die geschützte "
            f"Echtdatenbank öffnen ({database}). Kontext: {context}. "
            "Tests müssen In-Memory-, Temp- oder Fixture-Datenbanken verwenden."
        )


def _is_within(path: Path, root: Path) -> bool:
    try:
        normalized_path = os.path.normcase(str(path.resolve(strict=False)))
        normalized_root = os.path.normcase(str(root.resolve(strict=False)))
        return os.path.commonpath([normalized_path, normalized_root]) == normalized_root
    except (OSError, ValueError):
        return False


def _strict_isolation_root() -> Path | None:
    raw = os.environ.get(STRICT_ROOT_ENV, "").strip()
    if _STRICT_ROOT_CONFIGURED:
        if raw != (_PINNED_STRICT_ROOT_RAW or ""):
            raise LiveDatabaseProtectionError(
                f"ABBRUCH: {STRICT_ROOT_ENV} darf während der Session weder "
                "geändert noch nachträglich aktiviert werden."
            )
        return _PINNED_STRICT_ROOT
    if not raw:
        return None
    root = Path(raw).expanduser().resolve(strict=False)
    temp_root = Path(tempfile.gettempdir()).resolve(strict=False)
    project_root = PROJECT_ROOT.resolve(strict=False)
    if not root.name.startswith("manifest_isolation_") or not _is_within(root, temp_root):
        raise LiveDatabaseProtectionError(
            f"ABBRUCH: {STRICT_ROOT_ENV} muss ein Verzeichnis mit Präfix "
            f"'manifest_isolation_' unterhalb von {temp_root} sein; erhalten: {root}."
        )
    if _is_within(root, project_root) or _is_within(project_root, root):
        raise LiveDatabaseProtectionError(
            f"ABBRUCH: Isolationsroot und Projektverzeichnis dürfen nicht überlappen: {root}."
        )
    if not root.is_dir():
        raise LiveDatabaseProtectionError(f"ABBRUCH: Isolationsroot fehlt: {root}.")
    return root


def _assert_within_strict_root(
    target: Any, context: str, *, allow_memory: bool = True
) -> None:
    root = _strict_isolation_root()
    if root is None:
        return
    path = _normalize_target(target)
    if path is None:
        if allow_memory and _is_memory_target(target):
            return
        raise LiveDatabaseProtectionError(
            f"ABBRUCH: Nicht auflösbares oder leeres Ziel im strikten Testmodus. "
            f"Kontext: {context}; Ziel: {target!r}."
        )
    if not _is_within(path, root):
        raise LiveDatabaseProtectionError(
            f"ABBRUCH: Ziel liegt außerhalb des isolierten Testverzeichnisses {root}. "
            f"Kontext: {context}; Ziel: {path}."
        )


def _assert_database_allowed(database: Any, context: str) -> None:
    _assert_not_live_database(database, context)
    _assert_within_strict_root(database, context)


def _env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    return raw in ("1", "true", "yes", "on")


def _assert_strict_environment_paths() -> None:
    if _strict_isolation_root() is None:
        return
    for name in (
        "MANIFEST_DB_PATH",
        "MANIFEST_RUNTIME_HOME",
        "MANIFEST_SECRETS_PATH",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "PROGRAMFILES(X86)",
        "COMMONPROGRAMFILES",
        "COMMONPROGRAMFILES(X86)",
    ):
        raw = os.environ.get(name, "").strip()
        if not raw:
            continue
        if name == "MANIFEST_DB_PATH" and _is_memory_target(raw):
            continue
        if not raw.lower().startswith("file:") and not Path(raw).expanduser().is_absolute():
            raise LiveDatabaseProtectionError(
                f"ABBRUCH: {name} muss im strikten Testmodus absolut sein: {raw!r}."
            )
        _assert_within_strict_root(
            raw,
            f"Umgebungsvariable {name}",
            allow_memory=name == "MANIFEST_DB_PATH",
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
        candidates = (
            Path(runtime_home) / "data" / "manifest.db",
            Path(runtime_home) / "data" / "database" / "manifest.db",
        )
        if any(_is_live_database(candidate) for candidate in candidates):
            return True

    return False


def _configure_strict_isolation() -> None:
    root = _strict_isolation_root()
    if root is None:
        return
    _assert_strict_environment_paths()
    os.environ.setdefault("MANIFEST_RUNTIME_HOME", str(root / "runtime"))
    os.environ.setdefault("MANIFEST_DB_PATH", str(root / "db" / "manifest_test.db"))
    os.environ.setdefault("MANIFEST_SECRETS_PATH", str(root / "secrets" / "auth_config.json"))
    os.environ.setdefault("MANIFEST_ENV", "dev")
    os.environ.setdefault("MANIFEST_AUTO_DB_UPGRADE", "0")
    os.environ.setdefault("MANIFEST_AUTO_CREATE_DB", "0")
    os.environ.setdefault("MANIFEST_ENABLE_MIGRATIONS", "0")
    _assert_strict_environment_paths()
    if os.environ.get("MANIFEST_ENV", "").strip().lower() != "dev":
        raise LiveDatabaseProtectionError(
            "ABBRUCH: Der strikte Isolationstest benötigt MANIFEST_ENV=dev."
        )
    if _env_flag("MANIFEST_AUTO_DB_UPGRADE") or _env_flag("MANIFEST_ENABLE_MIGRATIONS"):
        raise LiveDatabaseProtectionError(
            "ABBRUCH: Automatische Upgrades/Migrationen sind im strikten Testmodus deaktiviert."
        )


def pytest_configure(config: pytest.Config) -> None:
    """Validiert die Umgebung und installiert Guards vor der Collection."""
    global _CONFIGURE_MONKEYPATCH, _STRICT_ROOT_CONFIGURED
    global _PINNED_STRICT_ROOT, _PINNED_STRICT_ROOT_RAW
    try:
        if _ambient_env_uses_live_database():
            raise LiveDatabaseProtectionError(
                "ABBRUCH: Die Testumgebung zeigt auf die geschützte Echtdatenbank "
                f"{LIVE_DB_PATH_LIST}."
            )
        _configure_strict_isolation()
        _PINNED_STRICT_ROOT = _strict_isolation_root()
        _PINNED_STRICT_ROOT_RAW = os.environ.get(STRICT_ROOT_ENV, "").strip() or None
        _STRICT_ROOT_CONFIGURED = True
        if _CONFIGURE_MONKEYPATCH is None:
            _CONFIGURE_MONKEYPATCH = pytest.MonkeyPatch()
            _install_guard_impl(_CONFIGURE_MONKEYPATCH)
    except LiveDatabaseProtectionError as exc:
        if _CONFIGURE_MONKEYPATCH is not None:
            _CONFIGURE_MONKEYPATCH.undo()
            _CONFIGURE_MONKEYPATCH = None
        _STRICT_ROOT_CONFIGURED = False
        _PINNED_STRICT_ROOT = None
        _PINNED_STRICT_ROOT_RAW = None
        pytest.exit(str(exc), returncode=2)


def pytest_unconfigure(config: pytest.Config) -> None:
    global _CONFIGURE_MONKEYPATCH, _STRICT_ROOT_CONFIGURED
    global _PINNED_STRICT_ROOT, _PINNED_STRICT_ROOT_RAW
    if _CONFIGURE_MONKEYPATCH is not None:
        _CONFIGURE_MONKEYPATCH.undo()
        _CONFIGURE_MONKEYPATCH = None
    _STRICT_ROOT_CONFIGURED = False
    _PINNED_STRICT_ROOT = None
    _PINNED_STRICT_ROOT_RAW = None


def _make_guarded_connect(original_connect: Callable) -> Callable:
    def guarded_connect(database, *args, **kwargs):
        _assert_database_allowed(database, "sqlite3.connect")
        return original_connect(database, *args, **kwargs)

    return guarded_connect


def _blocked_network(*args, **kwargs):
    raise TestNetworkProtectionError(
        "ABBRUCH: Netzwerk-, HTTP-, DNS- oder SMTP-Zugriff im strikten Testmodus blockiert."
    )


def _blocked_process(*args, **kwargs):
    raise TestExternalProcessProtectionError(
        "ABBRUCH: Externer Prozess im strikten Testmodus blockiert. "
        "Prozessbasierte Tests benötigen eine gesonderte Allowlist-Prüfung."
    )


def _install_strict_network_and_process_guards(monkeypatch: pytest.MonkeyPatch) -> None:
    import multiprocessing.process
    import smtplib
    import socket
    import subprocess
    import urllib.request
    import webbrowser

    class _BlockedSMTP(smtplib.SMTP):
        def __init__(self, *args, **kwargs):
            _blocked_network()

    class _BlockedSMTPSsl(smtplib.SMTP_SSL):
        def __init__(self, *args, **kwargs):
            _blocked_network()

    for owner, names in (
        (socket.socket, ("connect", "connect_ex", "send", "sendall", "sendto", "sendmsg")),
        (socket, ("create_connection", "getaddrinfo", "gethostbyname", "gethostbyname_ex", "gethostbyaddr", "getnameinfo")),
        (subprocess, ("call", "check_call", "check_output")),
        (os, ("system", "popen", "spawnl", "spawnlp", "spawnv", "spawnvp", "spawnve", "spawnlpe")),
    ):
        for name in names:
            if hasattr(owner, name):
                monkeypatch.setattr(owner, name, _blocked_network if owner in (socket, socket.socket) else _blocked_process)

    monkeypatch.setattr(smtplib, "SMTP", _BlockedSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", _BlockedSMTPSsl)
    monkeypatch.setattr(urllib.request, "urlopen", _blocked_network)
    monkeypatch.setattr(multiprocessing.process.BaseProcess, "start", _blocked_process)
    monkeypatch.setattr(webbrowser, "open", _blocked_process)
    if hasattr(os, "startfile"):
        monkeypatch.setattr(os, "startfile", _blocked_process)
    try:
        import requests
    except ImportError:
        requests = None
    if requests is not None:
        monkeypatch.setattr(requests.sessions.Session, "request", _blocked_network)

    import chrome_isolation
    chrome_isolation.install(
        monkeypatch=monkeypatch,
        subprocess_module=subprocess,
        root_provider=_strict_isolation_root,
        project_root=PROJECT_ROOT,
        error_class=TestExternalProcessProtectionError,
        blocked_process=_blocked_process,
    )


def _install_strict_app_guards(
    monkeypatch: pytest.MonkeyPatch, app_module: Any
) -> None:
    original_create_app = app_module.create_app

    def guarded_create_app(*args, **kwargs):
        if kwargs.get("project_development"):
            raise LiveDatabaseProtectionError(
                "ABBRUCH: project_development=True ist im strikten Testmodus verboten."
            )
        if not os.environ.get("MANIFEST_DB_PATH", "").strip():
            raise LiveDatabaseProtectionError(
                "ABBRUCH: MANIFEST_DB_PATH muss im strikten Testmodus explizit "
                "auf eine Temp-DB oder :memory: gesetzt sein; kein Fallback erlaubt."
            )
        selected = kwargs.get("selected_database")
        if selected is not None:
            _assert_database_allowed(selected, "create_app(selected_database)")
        _assert_strict_environment_paths()
        return original_create_app(*args, **kwargs)

    monkeypatch.setattr(app_module, "create_app", guarded_create_app)

    original_runtime_home = app_module.get_runtime_home_dir

    def guarded_runtime_home():
        selected = original_runtime_home()
        _assert_within_strict_root(
            selected, "get_runtime_home_dir", allow_memory=False
        )
        return selected

    monkeypatch.setattr(app_module, "get_runtime_home_dir", guarded_runtime_home)
    from app.security import credentials
    monkeypatch.setattr(credentials, "get_runtime_home_dir", guarded_runtime_home)

    original_ensure_writable_dir = app_module._ensure_writable_dir

    def guarded_ensure_writable_dir(primary_dir: str, fallback_dir: str) -> str:
        _assert_within_strict_root(
            primary_dir, "_ensure_writable_dir", allow_memory=False
        )
        # Im strikten Modus existiert kein Fallback außerhalb des Temp-Roots.
        return original_ensure_writable_dir(primary_dir, primary_dir)

    monkeypatch.setattr(
        app_module, "_ensure_writable_dir", guarded_ensure_writable_dir
    )

    from app.helpers import database_creation_guard, db_migrations
    original_startup_migrations = db_migrations.run_safe_startup_migrations

    def guarded_startup_migrations(
        db_path: str, migrations_dir: str, *, auto_upgrade: bool, auto_create: bool
    ) -> None:
        _assert_database_allowed(db_path, "run_safe_startup_migrations")
        if auto_upgrade:
            raise LiveDatabaseProtectionError(
                "ABBRUCH: Automatische Upgrades sind im strikten Testmodus verboten."
            )
        return original_startup_migrations(
            db_path,
            migrations_dir,
            auto_upgrade=auto_upgrade,
            auto_create=auto_create,
        )

    monkeypatch.setattr(
        db_migrations, "run_safe_startup_migrations", guarded_startup_migrations
    )

    original_confirm_create = database_creation_guard.confirm_create_missing_database

    def guarded_confirm_create(
        database_path: str,
        *,
        data_dir=None,
        confirm=None,
    ) -> None:
        _assert_database_allowed(database_path, "confirm_create_missing_database")
        if data_dir is not None:
            _assert_within_strict_root(
                data_dir,
                "confirm_create_missing_database DATA_DIR",
                allow_memory=False,
            )
        if not _env_flag("MANIFEST_AUTO_CREATE_DB"):
            raise LiveDatabaseProtectionError(
                "ABBRUCH: Fehlende DB bei MANIFEST_AUTO_CREATE_DB=0; "
                "Initialisierung wurde vor Schema-/Seed-Ausführung gestoppt."
            )
        if confirm is None and database_creation_guard.existing_installation_markers(
            database_path, data_dir
        ):
            raise LiveDatabaseProtectionError(
                "ABBRUCH: Interaktive DB-Erstellungsbestätigung ist in Tests verboten."
            )
        return original_confirm_create(
            database_path,
            data_dir=data_dir,
            confirm=confirm,
        )

    monkeypatch.setattr(
        database_creation_guard,
        "confirm_create_missing_database",
        guarded_confirm_create,
    )

    from app.services import neutral_install_seed
    original_seed = neutral_install_seed.seed_neutral_installation

    def guarded_seed():
        _assert_database_allowed(
            app_module.db.engine.url.database, "seed_neutral_installation"
        )
        if not _env_flag("MANIFEST_AUTO_CREATE_DB"):
            raise LiveDatabaseProtectionError(
                "ABBRUCH: Neutral-Seed bei MANIFEST_AUTO_CREATE_DB=0 blockiert."
            )
        return original_seed()

    monkeypatch.setattr(
        neutral_install_seed, "seed_neutral_installation", guarded_seed
    )


def _install_guard_impl(monkeypatch: pytest.MonkeyPatch) -> None:
    """Installiert die Guards vor der Collection, nicht erst vor dem ersten Test."""
    strict = _strict_isolation_root() is not None
    monkeypatch.setattr(
        sqlite3, "connect", _make_guarded_connect(sqlite3.connect)
    )
    if strict:
        # Auch Imports während der Collection dürfen keine Prozesse/Netzwerke starten.
        _install_strict_network_and_process_guards(monkeypatch)

    try:
        import app as app_module
        from app.helpers import upgrade_review
    except Exception:
        if strict:
            raise
        app_module = None
        upgrade_review = None

    if upgrade_review is not None:
        original_select = upgrade_review.select_database_path

        def guarded_select_database_path(*args, **kwargs):
            if strict:
                if kwargs.get("project_development"):
                    raise LiveDatabaseProtectionError(
                        "ABBRUCH: project_development=True ist im strikten Testmodus verboten."
                    )
                explicit = args[3] if len(args) > 3 else kwargs.get("explicit_path")
                selected_path = args[4] if len(args) > 4 else kwargs.get("selected_path")
                if explicit is None and selected_path is None:
                    raise LiveDatabaseProtectionError(
                        "ABBRUCH: select_database_path benötigt im strikten Testmodus "
                        "einen expliziten Temp-Pfad; kein Fallback erlaubt."
                    )
                for target in (explicit, selected_path):
                    if target is not None:
                        _assert_database_allowed(target, "select_database_path input")
            selected = original_select(*args, **kwargs)
            _assert_database_allowed(selected, "select_database_path")
            return selected

        monkeypatch.setattr(
            upgrade_review, "select_database_path", guarded_select_database_path
        )

    if app_module is not None and strict:
        _install_strict_app_guards(monkeypatch, app_module)


@pytest.fixture(scope="session", autouse=True)
def _manifest_live_db_guard():
    """Die eigentliche Installation erfolgt bereits in pytest_configure."""
    yield


@pytest.fixture(autouse=True)
def _isolate_manifest_runtime_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Setzt pro Test sichere Temp-Pfade und prüft den strikten Root."""
    try:
        if _ambient_env_uses_live_database():
            raise LiveDatabaseProtectionError(
                "ABBRUCH: Test würde gegen die geschützte Echtdatenbank laufen."
            )
        root = _strict_isolation_root()
        if root is not None:
            if not _is_within(tmp_path.resolve(strict=False), root):
                raise LiveDatabaseProtectionError(
                    f"ABBRUCH: tmp_path liegt außerhalb des Isolationsroots {root}: {tmp_path}. "
                    "pytest mit --basetemp innerhalb des Roots starten."
                )
            _assert_strict_environment_paths()
    except LiveDatabaseProtectionError as exc:
        pytest.exit(str(exc), returncode=2)

    runtime_home = tmp_path / "manifest_runtime_home"
    (runtime_home / "data").mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime_home))
    if root is not None:
        monkeypatch.setenv("MANIFEST_DB_PATH", str(tmp_path / "manifest_test.db"))
        monkeypatch.setenv(
            "MANIFEST_SECRETS_PATH", str(tmp_path / "secrets" / "auth_config.json")
        )
        monkeypatch.setenv("MANIFEST_ENV", "dev")
        monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
        monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "0")
        monkeypatch.setenv("MANIFEST_ENABLE_MIGRATIONS", "0")
    yield

