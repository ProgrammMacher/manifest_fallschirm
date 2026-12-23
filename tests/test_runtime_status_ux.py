from __future__ import annotations

import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def runtime_app(tmp_path, monkeypatch):
    runtime_home = tmp_path / "runtime"
    runtime_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime_home))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime_home / "data" / "manifest.db"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("PROGRAMDATA", str(tmp_path / "ProgramData"))

    from app import create_app

    app = create_app()
    app.config.update(TESTING=True)
    return app


def _standard_db(tmp_path: Path) -> Path:
    return tmp_path / "ProgramData" / "ManifestFallschirm" / "data" / "database" / "manifest.db"


def test_sidebar_shows_server_status_and_standard_database(runtime_app, tmp_path):
    standard = _standard_db(tmp_path)
    standard.parent.mkdir(parents=True, exist_ok=True)
    runtime_app.config["DATABASE_PATH"] = str(standard)
    runtime_app.config["MANIFEST_ENV"] = "production"

    response = runtime_app.test_client().get("/pwa/")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert "Serverstatus" in body
    assert "Verbunden" in body
    assert "Server läuft seit" in body
    assert "Aktive Datenbank" in body
    assert os.path.abspath(str(standard)) in body
    assert "Standarddatenbank (ProgramData)" in body
    assert "Alle Tabs verwenden dieselbe Serverinstanz." in body
    assert "Nicht die Standarddatenbank" not in body


def test_sidebar_warns_about_custom_database(runtime_app, tmp_path):
    custom = tmp_path / "custom" / "andere.db"
    custom.parent.mkdir(parents=True, exist_ok=True)
    runtime_app.config["DATABASE_PATH"] = str(custom)
    runtime_app.config["MANIFEST_ENV"] = "production"

    response = runtime_app.test_client().get("/pwa/")

    assert response.status_code == 200
    body = response.get_data(as_text=True)
    assert os.path.abspath(str(custom)) in body
    assert "Benutzerdefinierte Datenbank" in body
    assert "Nicht die Standarddatenbank" in body


def test_shutdown_ui_has_explicit_scope_and_cross_tab_notification():
    base = (ROOT / "app" / "templates" / "base.html").read_text(encoding="utf-8")
    home = (ROOT / "app" / "templates" / "pwa" / "home.html").read_text(encoding="utf-8")

    for text in (base, home):
        assert "Der lokale MANIFeST-Server wird beendet." in text
        assert "Alle geöffneten Browser-Tabs verlieren die Verbindung." in text
        assert "Fortfahren?" in text

    assert "Anwendung beenden" in base
    assert "Anwendung beenden" in home
    assert "manifest-server-shutdown" in base
    assert "window.manifestServerShutdown" in base
    assert "window.manifestServerShutdown" in home
    assert "setInterval(sendHeartbeat, 5000)" in base
    assert "heartbeatFailures >= 2" in base
    assert "Der MANIFeST-Server wurde beendet." in base
    assert "serverStatusIndicator" in base
    assert "serverStatusText" in base


def test_shutdown_screen_keeps_message_without_reconnect_control():
    base = (ROOT / "app" / "templates" / "base.html").read_text(encoding="utf-8")
    home = (ROOT / "app" / "templates" / "pwa" / "home.html").read_text(encoding="utf-8")
    screen = base.split("function renderShutdownScreen(message) {", 1)[1].split(
        "function announceServerShutdown", 1
    )[0]

    assert "⏻" in screen
    assert "Server beendet" in screen
    assert '" + message + "' in screen
    assert "Du kannst den Browser schließen oder die Anwendung über das Desktop-Symbol neu starten." in base
    assert "Erneut verbinden" not in base + home
    for fragment in ("<button", "<a ", "onclick", "tabindex", "window.location.reload"):
        assert fragment not in screen


def test_splash_and_launcher_signal_existing_instance_without_restart_claim():
    splash = (ROOT / "splash.hta").read_text(encoding="utf-8")
    launcher = (ROOT / "manifest_launcher.py").read_text(encoding="utf-8")

    assert "MANIFeST OU läuft bereits" in splash
    assert "Es wird ein weiterer Browser-Tab geöffnet." in splash
    assert "HANDOFF_MIN_VISIBLE_MS = 1500" in splash
    assert 'handoffPath = signalPath ? signalPath + ".handoff" : "";' in splash

    assert "def _signal_splash_handoff()" in launcher
    assert 'signal_path + ".handoff"' in launcher
    assert "_signal_splash_handoff()" in launcher
    assert "_handoff_exit_code = handoff_to_existing_instance(" in launcher
