"""Technische Isolationstests; keine fachlichen MANIFeST-Funktionstests.

Voraussetzung: MANIFEST_TEST_ISOLATION_ROOT zeigt auf ein dediziertes
manifest_isolation_-Verzeichnis und pytest --basetemp liegt darunter.
"""
from __future__ import annotations

import ast
import json
import multiprocessing
import os
from pathlib import Path
import smtplib
import socket
import sqlite3
import subprocess
import urllib.request

import pytest
import requests

import conftest as isolation


pytestmark = pytest.mark.skipif(
    not os.environ.get(isolation.STRICT_ROOT_ENV, "").strip(),
    reason="Technischer Preflight nur mit MANIFEST_TEST_ISOLATION_ROOT ausführen",
)

# pytest_configure installiert die Guards vor diesem Collection-Import.
import app as _app_at_collection

_COLLECTION_SQLITE_CONNECT = sqlite3.connect
_COLLECTION_CREATE_APP = _app_at_collection.create_app
_COLLECTION_SOCKET_CREATE_CONNECTION = socket.create_connection
_COLLECTION_SMTP = smtplib.SMTP
_COLLECTION_URLOPEN = urllib.request.urlopen
_COLLECTION_REQUEST = requests.sessions.Session.request
_COLLECTION_SUBPROCESS_RUN = subprocess.run
_COLLECTION_PROCESS_START = multiprocessing.process.BaseProcess.start


def test_guards_are_installed_before_collection():
    assert sqlite3.connect is _COLLECTION_SQLITE_CONNECT
    assert sqlite3.connect.__name__ == "guarded_connect"
    assert _app_at_collection.create_app is _COLLECTION_CREATE_APP
    assert _app_at_collection.create_app.__name__ == "guarded_create_app"


def _root() -> Path:
    return Path(os.environ[isolation.STRICT_ROOT_ENV]).resolve()


def _inside(path: Path) -> bool:
    return isolation._is_within(path.resolve(strict=False), _root())


def _migration_heads() -> list[str]:
    revisions: set[str] = set()
    down_revisions: set[str] = set()
    for path in (isolation.PROJECT_ROOT / "migrations" / "versions").glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        revision = None
        down_revision = None
        for node in tree.body:
            if not isinstance(node, (ast.Assign, ast.AnnAssign)):
                continue
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                if not isinstance(target, ast.Name) or target.id not in ("revision", "down_revision"):
                    continue
                try:
                    value = ast.literal_eval(node.value)
                except (ValueError, TypeError):
                    continue
                if target.id == "revision":
                    revision = value
                else:
                    down_revision = value
        if revision:
            revisions.add(str(revision))
            if isinstance(down_revision, (tuple, list, set)):
                down_revisions.update(str(item) for item in down_revision if item)
            elif down_revision:
                down_revisions.add(str(down_revision))
    heads = sorted(revisions - down_revisions)
    assert heads, "Keine Migrationsköpfe aus den Quelldateien ableitbar"
    return heads


def test_strict_root_cannot_be_changed_during_session(monkeypatch):
    other = _root().parent / "manifest_isolation_other"
    monkeypatch.setenv(isolation.STRICT_ROOT_ENV, str(other))
    with pytest.raises(isolation.LiveDatabaseProtectionError, match="Session"):
        isolation._strict_isolation_root()


def test_sqlite_guard_blocks_live_and_outside_uris_without_connecting():
    root = _root()
    artificial_db = root / "db" / "manifest_test.db"
    calls = []

    def fake_connect(database, *args, **kwargs):
        calls.append(database)
        return "artificial-ok"

    guarded = isolation._make_guarded_connect(fake_connect)
    assert guarded(str(artificial_db)) == "artificial-ok"
    assert guarded("file:///" + artificial_db.as_posix() + "?mode=ro") == "artificial-ok"
    assert calls == [str(artificial_db), "file:///" + artificial_db.as_posix() + "?mode=ro"]

    blocked = []
    for live_path in isolation.LIVE_DB_PATHS:
        blocked.extend((
            str(live_path),
            "file:" + str(live_path) + "?mode=ro",
            "file:///" + live_path.as_posix(),
            "file://localhost/" + live_path.as_posix(),
        ))
    blocked.extend((
        str(root.parent / "outside.db"),
        "relative-outside.db",
        "",
        None,
    ))
    for target in blocked:
        with pytest.raises(isolation.LiveDatabaseProtectionError):
            guarded(target)
    assert len(calls) == 2, "Ein blockierter Zielpfad hat den Fake-Connector erreicht"

    for memory in (":memory:", "file::memory:", "file::memory:?cache=shared"):
        isolation._assert_database_allowed(memory, "memory test")


def test_runtime_and_project_development_fallbacks_are_blocked(monkeypatch):
    import app
    from app.helpers import upgrade_review

    with pytest.raises(isolation.LiveDatabaseProtectionError):
        app.create_app(project_development=True)

    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(_root().parent / "outside-runtime"))
    with pytest.raises(isolation.LiveDatabaseProtectionError):
        app.get_runtime_home_dir()

    with pytest.raises(isolation.LiveDatabaseProtectionError):
        upgrade_review.select_database_path(
            str(isolation.PROJECT_ROOT),
            str(_root() / "runtime"),
            str(_root() / "runtime" / "data"),
            str(_root().parent / "outside.db"),
        )


def test_removed_db_path_is_rejected_before_fallback(monkeypatch):
    from app import create_app

    monkeypatch.delenv("MANIFEST_DB_PATH", raising=False)
    monkeypatch.setenv("MANIFEST_ENV", "production")
    with pytest.raises(isolation.LiveDatabaseProtectionError, match="explizit"):
        create_app()


def test_missing_database_initialization_stops_before_schema_or_seed(monkeypatch):
    from app import create_app

    missing = _root() / "db" / "must_not_be_created.db"
    assert not missing.exists(), "Der künstliche Negativtest erwartet eine neue Temp-DB"
    monkeypatch.setenv("MANIFEST_DB_PATH", str(missing))
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(_root() / "runtime"))
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "0")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_ENABLE_MIGRATIONS", "0")

    with pytest.raises(isolation.LiveDatabaseProtectionError, match="Fehlende DB"):
        create_app()
    assert not missing.exists(), "Bei AUTO_CREATE_DB=0 wurde unerwartet eine DB initialisiert"


def test_network_smtp_http_and_process_guards_are_active():
    # Identität und Name werden vor jedem blockierten Aufruf geprüft. So kann ein
    # fehlender Guard nicht versehentlich einen echten Netzwerk-/Prozessaufruf starten.
    assert socket.create_connection is _COLLECTION_SOCKET_CREATE_CONNECTION
    assert socket.create_connection.__name__ == "_blocked_network"
    with pytest.raises(isolation.TestNetworkProtectionError):
        socket.create_connection(("127.0.0.1", 9), timeout=0.01)

    assert smtplib.SMTP is _COLLECTION_SMTP
    assert smtplib.SMTP.__name__ == "_BlockedSMTP"
    with pytest.raises(isolation.TestNetworkProtectionError):
        smtplib.SMTP("127.0.0.1", 25, timeout=0.01)

    assert urllib.request.urlopen is _COLLECTION_URLOPEN
    assert urllib.request.urlopen.__name__ == "_blocked_network"
    with pytest.raises(isolation.TestNetworkProtectionError):
        urllib.request.urlopen("http://127.0.0.1:9/", timeout=0.01)

    assert requests.sessions.Session.request is _COLLECTION_REQUEST
    assert requests.sessions.Session.request.__name__ == "_blocked_network"
    with pytest.raises(isolation.TestNetworkProtectionError):
        requests.sessions.Session().request("GET", "http://127.0.0.1:9/")

    assert subprocess.run is _COLLECTION_SUBPROCESS_RUN
    assert subprocess.run.__name__ == "guarded_run"
    with pytest.raises(isolation.TestExternalProcessProtectionError):
        subprocess.run(["artificial-command-must-not-run"])
    assert subprocess.Popen.__name__ == "_BlockedPopen"
    with pytest.raises(isolation.TestExternalProcessProtectionError):
        subprocess.Popen(["artificial-command-must-not-run"])

    assert multiprocessing.process.BaseProcess.start is _COLLECTION_PROCESS_START
    assert multiprocessing.process.BaseProcess.start.__name__ == "_blocked_process"
    process = multiprocessing.Process(target=lambda: None)
    with pytest.raises(isolation.TestExternalProcessProtectionError):
        process.start()


def test_app_uses_only_artificial_temp_database(monkeypatch):
    from sqlalchemy import text

    root = _root()
    db_path = root / "db" / "manifest_test.db"
    assert _inside(db_path)
    assert not db_path.exists(), "Die künstliche Preflight-DB darf nicht überschrieben werden"
    heads = _migration_heads()

    # Ausschließlich künstlicher technischer Bestand; keine Betriebsdaten kopieren.
    connection = sqlite3.connect(str(db_path))
    try:
        connection.execute("PRAGMA journal_mode=DELETE")
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.executemany(
            "INSERT INTO alembic_version (version_num) VALUES (?)",
            [(head,) for head in heads],
        )
        connection.execute(
            "CREATE TABLE isolation_probe (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)"
        )
        connection.execute(
            "INSERT INTO isolation_probe (id, payload) VALUES (1, 'artificial-only')"
        )
        connection.commit()
        tables_before = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    finally:
        connection.close()

    monkeypatch.setenv("MANIFEST_DB_PATH", str(db_path))
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(root / "runtime"))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(root / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "0")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_ENABLE_MIGRATIONS", "0")
    monkeypatch.setenv("MANIFEST_PDF_RUNTIME_PREFLIGHT", "0")
    monkeypatch.setenv("MANIFEST_GTK_BIN", str(root / "gtk" / "bin"))
    monkeypatch.setenv("MANIFEST_SECRET_KEY", "test-only-isolation-secret")

    from app import create_app, db

    app = create_app()
    app.config.update(TESTING=True)
    result = {
        "root": str(root),
        "expected_db": str(db_path),
        "migration_heads_from_source": heads,
        "artificial_payload": "artificial-only",
    }
    try:
        with app.app_context():
            configured = Path(app.config["DATABASE_PATH"]).resolve(strict=False)
            engine = Path(db.engine.url.database).resolve(strict=False)
            assert configured == db_path
            assert engine == db_path
            assert configured == engine
            assert _inside(configured) and _inside(engine)

            path_config = {
                "DATABASE_PATH": str(configured),
                "DATA_DIR": app.config["DATA_DIR"],
                "engine_url_database": str(engine),
                "RUNTIME_HOME_ROOT": app.config["RUNTIME_HOME_ROOT"],
                "UPLOAD_FOLDER": app.config["UPLOAD_FOLDER"],
                "SESSION_FILE_DIR": app.config["SESSION_FILE_DIR"],
                "DATABASE_UPGRADE_REPORT": app.config.get("DATABASE_UPGRADE_REPORT"),
            }
            for name in ("DATA_DIR", "RUNTIME_HOME_ROOT", "UPLOAD_FOLDER", "SESSION_FILE_DIR"):
                assert _inside(Path(path_config[name])), (name, path_config[name])
            report = path_config["DATABASE_UPGRADE_REPORT"]
            if report:
                assert _inside(Path(report)), report

            payload = db.session.execute(
                text("SELECT payload FROM isolation_probe WHERE id=1")
            ).scalar_one()
            assert payload == "artificial-only"

            operational_counts = {}
            for table in ("person", "load", "invoice", "flugplatz", "course"):
                exists = db.session.execute(
                    text("SELECT 1 FROM sqlite_master WHERE type='table' AND name=:name"),
                    {"name": table},
                ).first()
                if exists:
                    count = db.session.execute(
                        text(f'SELECT COUNT(*) FROM "{table}"')
                    ).scalar_one()
                    operational_counts[table] = count
                    assert count == 0, f"Unerwarteter Seed in künstlicher Tabelle {table}"

            result["path_config"] = path_config
            result["operational_counts"] = operational_counts
            result["sqlalchemy_probe"] = payload
            db.session.remove()
            db.engine.dispose()
    finally:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()

    uri = "file:///" + db_path.as_posix() + "?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    try:
        assert connection.execute(
            "SELECT payload FROM isolation_probe WHERE id=1"
        ).fetchone() == ("artificial-only",)
        tables_after = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
    finally:
        connection.close()

    backup_dir = Path(path_config["DATA_DIR"]) / "backup"
    backup_files = sorted(path.name for path in backup_dir.glob("*.db")) if backup_dir.is_dir() else []
    for name in backup_files:
        assert _inside(backup_dir / name)
    result["direct_uri"] = uri
    result["direct_uri_probe"] = "artificial-only"
    result["tables_before"] = sorted(tables_before)
    result["tables_after"] = sorted(tables_after)
    result["startup_tables_added_in_temp"] = sorted(tables_after - tables_before)
    result["backup_files_in_temp"] = backup_files
    result["all_checked_paths_inside_root"] = True

    output = root / "output" / "technical_app_isolation.json"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    assert _inside(output)
