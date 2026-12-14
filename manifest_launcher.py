# manifest_launcher.py
import os
import sys
import threading
import time


def _signal_splash_close() -> None:
    """Meldet der HTA-Startmeldung, dass die Anwendung bereit ist.

    ``splash.hta`` wartet auf eine Signaldatei in ``%TEMP%``; den Pfad
    uebergibt ``start_manifest_prod.vbs`` ueber ``MANIFEST_SPLASH_SIGNAL``.
    Ohne diese Umgebungsvariable (z. B. Entwicklungsstart ueber
    ``start_manifest_prod.bat``) ist der Aufruf wirkungslos.
    """
    signal_path = os.environ.get("MANIFEST_SPLASH_SIGNAL", "").strip()
    if not signal_path:
        return
    try:
        with open(signal_path, "w", encoding="utf-8") as signal_file:
            signal_file.write(str(int(time.time())))
    except OSError:
        # Die Startmeldung schliesst sich spaetestens nach ihrem Timeout.
        pass


def _signal_splash_handoff() -> None:
    """Meldet der Startmeldung einen Handoff an die bereits laufende Instanz.

    Zusaetzlich zur normalen Schliessdatei wird ``<signal>.handoff`` angelegt.
    ``splash.hta`` erkennt daran, dass kein neuer Server startet, zeigt die
    passende Meldung und schliesst deutlich frueher als beim Erststart.
    """
    signal_path = os.environ.get("MANIFEST_SPLASH_SIGNAL", "").strip()
    if not signal_path:
        return
    for path in (signal_path, signal_path + ".handoff"):
        try:
            with open(path, "w", encoding="utf-8") as signal_file:
                signal_file.write(str(int(time.time())))
        except OSError:
            pass


def _show_native_error(message: str, title: str = "MANIFeST OU") -> None:
    if os.name != "nt":
        return
    try:
        import ctypes

        MB_ICONERROR = 0x10
        ctypes.windll.user32.MessageBoxW(0, message, title, MB_ICONERROR)
    except Exception:
        pass


import socket
import logging
import webbrowser
import signal
import time
import json
import subprocess
import hmac
import hashlib
import datetime as dt
import urllib.error
import urllib.request
from contextlib import closing

from waitress import serve
from app.security.credentials import get_default_secrets_path, get_runtime_home_dir, random_secret_key
from app.security.hardware_fingerprint import get_machine_fingerprint
from app.security.license import validate_license_key
from app.helpers.single_instance import (
    acquire_instance_guard,
    handoff_to_existing_instance,
    is_manifest_health_ok,
)

# ------------------------------------------------------------
# Konfiguration
# ------------------------------------------------------------
HOST = "0.0.0.0"
PORT = 5000
OPEN_URL = f"http://localhost:5000/pwa"
HEALTH_URL = f"http://127.0.0.1:5000/pwa/health"
THREADS = 6


def port_in_use(port: int) -> bool:
    """Sekundäre Prüfung: lauscht bereits ein Prozess auf dem Port?"""
    with closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0

# 0 disables inactivity auto-shutdown so standby/long idle does not kill the server.
def _read_positive_int_env(name: str, default: int) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value


WATCHDOG_INACTIVITY_SECONDS = _read_positive_int_env("MANIFEST_WATCHDOG_INACTIVITY_SECONDS", 0)
# Muss deutlich groesser sein als das 20s-Heartbeat-Intervall des Frontends
# (app/templates/base.html), sonst kann normale Netzwerk-/Serverlatenz die
# Grace-Periode knapp verfehlen und den Produktivserver faelschlich beenden.
DISCONNECT_GRACE_SECONDS = 45
CLOCK_SKEW_TOLERANCE_SECONDS = 300

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
_default_log_dir = os.path.join(BASE_DIR, "logs")
_runtime_log_dir = os.path.join(get_runtime_home_dir(), "logs")
LOG_DIR = _default_log_dir
try:
    os.makedirs(_default_log_dir, exist_ok=True)
except (OSError, PermissionError):
    LOG_DIR = _runtime_log_dir
LOG_FILE = os.path.join(LOG_DIR, "manifest_launcher.log")


def _configure_launcher_logger() -> logging.Logger:
    """Konfiguriert den Launcher-Logger (idempotent, überlebt Alembic-fileConfig).

    ``migrations/env.py`` ruft ``fileConfig`` auf, das vorhandene Logger
    deaktiviert. Nach ``create_app`` wird der Logger daher erneut aktiviert.
    """
    logger = logging.getLogger("manifest-launcher")
    logger.disabled = False
    logger.setLevel(logging.INFO)
    logger.propagate = False
    for existing in list(logger.handlers):
        logger.removeHandler(existing)
        try:
            existing.close()
        except Exception:
            pass
    handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    logger.addHandler(handler)
    return logger


# ------------------------------------------------------------
# Logging (Datei, kein Fenster)
# Muss VOR dem Single-Instance-Guard laufen, damit auch der
# Zweitstart-/Handoff-Pfad protokolliert wird.
# ------------------------------------------------------------
os.makedirs(LOG_DIR, exist_ok=True, mode=0o777)
log = _configure_launcher_logger()


def _abort_port_in_use() -> None:
    """Bricht den Start ab, wenn der Port durch eine fremde Instanz belegt ist.

    Der eigene Single-Instance-Fall wird bereits über den Mutex erkannt und
    führt zu einem Handoff. Ist der Mutex frei und der Port trotzdem belegt,
    läuft eine andere MANIFeST-Installation (z. B. ältere EXE oder Dev-Server)
    oder ein fremdes Programm. In diesem Fall darf die Produktion weder Secrets
    noch die Datenbank anfassen.
    """
    log.error(
        "Port %s ist belegt, obwohl keine Instanz dieser Installation läuft – Start abgebrochen",
        PORT,
    )
    _signal_splash_close()
    _show_native_error(
        f"Port {PORT} ist bereits belegt.\n\n"
        "Möglicherweise läuft noch eine ältere MANIFeST-Instanz, der Entwicklungs-Server "
        "oder ein anderes Programm.\n\n"
        "Bitte die andere Anwendung zuerst beenden und MANIFeST OU erneut starten.\n\n"
        f"Logdatei: {LOG_FILE}"
    )
    _instance_guard.release()
    sys.exit(5)


# ------------------------------------------------------------
# Single-Instance-Schutz
# Muss VOR _apply_runtime_secrets(), create_app(), DB-Backup,
# Migrationen und waitress.serve() entschieden sein. Ein
# Zweitstart darf keine Secrets/DB-Aktivität auslösen.
# ------------------------------------------------------------
try:
    _instance_guard = acquire_instance_guard(get_runtime_home_dir())
    if not _instance_guard.acquire():
        # Ein gerade hart beendeter Vorgänger kann sein Mutex-Handle fuer wenige
        # Millisekunden noch halten. Nur wenn keine MANIFeST-Instanz antwortet,
        # kurz auf die Freigabe warten (kein DB-/Secret-Zugriff in dieser Zeit).
        if not is_manifest_health_ok(HEALTH_URL, timeout=0.5):
            log.info(
                "Mutex belegt, aber keine MANIFeST-Antwort – prüfe auf gerade beendeten Vorgänger"
            )
            _retry_deadline = time.monotonic() + 2.0
            while time.monotonic() < _retry_deadline:
                time.sleep(0.25)
                _candidate_guard = acquire_instance_guard(get_runtime_home_dir())
                if _candidate_guard.acquire():
                    _instance_guard = _candidate_guard
                    break
    if not _instance_guard.acquired:
        log.info(
            "Bestehende MANIFeST-Instanz erkannt (%s, PID %s) – kein Start",
            _instance_guard.describe_existing(),
            os.getpid(),
        )
        _signal_splash_handoff()
        _handoff_exit_code = handoff_to_existing_instance(OPEN_URL, HEALTH_URL)
        if _handoff_exit_code == 0:
            log.info("Handoff durchgeführt: Browser auf bestehende Instanz geöffnet")
        else:
            log.error(
                "Handoff fehlgeschlagen: bestehende Instanz antwortet nicht (Exit %s)",
                _handoff_exit_code,
            )
        sys.exit(_handoff_exit_code)
    log.info(
        "Single-Instance-Mutex erhalten (%s) – Start freigegeben (PID %s, EXE %s)",
        _instance_guard.name,
        os.getpid(),
        sys.argv[0],
    )
    # Kein DB-/Secret-Zugriff, wenn eine fremde Instanz den Port hält.
    if port_in_use(PORT):
        _abort_port_in_use()
except SystemExit:
    raise
except Exception as exc:
    log.exception("Single-Instance-Guard konnte nicht initialisiert werden")
    _show_native_error(
        "MANIFeST OU konnte den Single-Instance-Schutz nicht initialisieren.\n\n"
        f"{exc}\n\nLogdatei: {LOG_FILE}"
    )
    sys.exit(4)


# ------------------------------------------------------------
# Umgebung (Produktiv)
# ------------------------------------------------------------
os.environ.setdefault("MANIFEST_ENV", "production")
# GLib/GIO-Warnungen über UWP-Apps unterdrücken (harmlose GTK-Windows-Eigenheit)
os.environ.setdefault("GIO_USE_VFS", "local")


def _load_runtime_secrets() -> dict:
    cfg_path = os.environ.get("MANIFEST_SECRETS_PATH", "").strip() or get_default_secrets_path()
    if not os.path.exists(cfg_path):
        raise RuntimeError(
            "Secrets-Datei fehlt. Erwartet: "
            f"{cfg_path}. Bitte Installer erneut ausfuehren."
        )

    with open(cfg_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict):
        raise RuntimeError("Secrets-Datei hat ungueltiges Format")
    return {"path": cfg_path, "data": data}


def _utc_now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _parse_iso_utc(raw: str) -> dt.datetime | None:
    value = (raw or "").strip()
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def _derive_license_tier(payload: dict) -> str:
    tier = str((payload or {}).get("tier", "")).strip()
    if tier:
        return tier

    exp_dt = _parse_iso_utc(str((payload or {}).get("exp", "")))
    if exp_dt is None:
        return "Unbegrenzt"

    nbf_dt = _parse_iso_utc(str((payload or {}).get("nbf", ""))) or _utc_now()
    duration_days = max(0, int((exp_dt - nbf_dt).total_seconds() // 86400))
    if duration_days <= 100:
        return "3 Monate"
    if duration_days <= 400:
        return "12 Monate"
    return f"{duration_days} Tage"


def _runtime_state_payload(secrets_cfg: dict) -> str:
    state = {
        "license_key": str(secrets_cfg.get("license_key", "")),
        "license_hwfp": str(secrets_cfg.get("license_hwfp", "")),
        "machine_fingerprint": str(secrets_cfg.get("machine_fingerprint", "")),
        "last_validated_utc": str(secrets_cfg.get("last_validated_utc", "")),
        "clock_tamper_locked": bool(secrets_cfg.get("clock_tamper_locked", False)),
        "clock_tamper_reason": str(secrets_cfg.get("clock_tamper_reason", "")),
    }
    return json.dumps(state, separators=(",", ":"), sort_keys=True)


def _runtime_state_signature(secrets_cfg: dict) -> str:
    payload = _runtime_state_payload(secrets_cfg).encode("utf-8")
    state_key = str(secrets_cfg.get("runtime_state_key", "")).strip()
    if not state_key:
        raise RuntimeError("Runtime-State-Schlüssel fehlt in der Secrets-Datei")
    return hmac.new(state_key.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def _persist_runtime_secrets(cfg_path: str, secrets_cfg: dict) -> None:
    secrets_cfg["runtime_state_sig"] = _runtime_state_signature(secrets_cfg)
    try:
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump(secrets_cfg, f, indent=2, ensure_ascii=False)
    except PermissionError:
        # Schreibzugriff verweigert (z.B. fehlende Rechte auf das Laufzeit-Home).
        # Lizenzprüfung war erfolgreich – Start trotzdem zulassen.
        print(
            f"[WARNUNG] Laufzeit-Secrets konnten nicht gespeichert werden "
            f"(Zugriff verweigert: {cfg_path}). "
            "Bitte als Administrator starten, um diesen Hinweis zu vermeiden.",
            flush=True,
        )


def _apply_runtime_secrets() -> None:
    loaded = _load_runtime_secrets()
    cfg_path = loaded["path"]
    secrets_cfg = loaded["data"]
    runtime_state_key = str(secrets_cfg.get("runtime_state_key", "")).strip()
    if not runtime_state_key:
        raise RuntimeError("Runtime-State-Schlüssel fehlt in der Secrets-Datei")

    existing_sig = str(secrets_cfg.get("runtime_state_sig", "")).strip()
    if existing_sig:
        expected_sig = _runtime_state_signature(secrets_cfg)
        if not hmac.compare_digest(existing_sig, expected_sig):
            raise RuntimeError("Secrets-Datei manipuliert (Signatur ungueltig)")

    admin_hash = str(secrets_cfg.get("admin_password_hash", "")).strip()
    db_admin_hash = str(secrets_cfg.get("db_admin_password_hash", "")).strip()
    if not admin_hash and not db_admin_hash:
        raise RuntimeError("Keine Admin-Passwort-Hashes in Secrets-Datei")

    license_key = str(secrets_cfg.get("license_key", "")).strip()
    if not license_key:
        raise RuntimeError("Lizenzschluessel fehlt in Secrets-Datei")

    machine_fingerprint = get_machine_fingerprint()
    ok, msg, payload = validate_license_key(
        license_key,
        machine_fingerprint=machine_fingerprint,
    )
    if not ok:
        raise RuntimeError(f"Lizenzpruefung fehlgeschlagen: {msg}")

    if not payload or not str(payload.get("hwfp", "")).strip():
        raise RuntimeError("Lizenzpruefung fehlgeschlagen: Maschinenbindung (hwfp) fehlt")

    stored_machine_fingerprint = str(secrets_cfg.get("machine_fingerprint", "")).strip().lower()
    if stored_machine_fingerprint and stored_machine_fingerprint != machine_fingerprint.lower():
        raise RuntimeError("Installations-Secrets gehoeren zu einer anderen Maschine")

    now_utc = _utc_now()
    if bool(secrets_cfg.get("clock_tamper_locked", False)):
        reason = str(secrets_cfg.get("clock_tamper_reason", "Datum-Manipulationsschutz aktiv")).strip()
        raise RuntimeError(f"Start gesperrt: {reason}")

    last_validated_utc = _parse_iso_utc(str(secrets_cfg.get("last_validated_utc", "")))
    if last_validated_utc and (now_utc + dt.timedelta(seconds=CLOCK_SKEW_TOLERANCE_SECONDS) < last_validated_utc):
        secrets_cfg["clock_tamper_locked"] = True
        secrets_cfg["clock_tamper_reason"] = "Systemzeit wurde zurueckgestellt"
        secrets_cfg["clock_tamper_detected_at_utc"] = now_utc.isoformat()
        _persist_runtime_secrets(cfg_path, secrets_cfg)
        raise RuntimeError("Start gesperrt: Systemzeit wurde zurueckgestellt")

    secrets_cfg["machine_fingerprint"] = machine_fingerprint
    secrets_cfg["license_exp"] = str(payload.get("exp", "")) if payload else ""
    secrets_cfg["license_hwfp"] = str(payload.get("hwfp", "")) if payload else ""
    secrets_cfg["license_tier"] = _derive_license_tier(payload or {})
    secrets_cfg["last_validated_utc"] = now_utc.isoformat()
    secrets_cfg["clock_tamper_locked"] = False
    secrets_cfg["clock_tamper_reason"] = ""
    _persist_runtime_secrets(cfg_path, secrets_cfg)

    os.environ["MANIFEST_ADMIN_PASSWORD_HASH"] = admin_hash
    os.environ["MANIFEST_DB_ADMIN_PASSWORD_HASH"] = db_admin_hash
    os.environ.setdefault("MANIFEST_SECRET_KEY", str(secrets_cfg.get("secret_key", "")).strip() or random_secret_key())
    os.environ["MANIFEST_LICENSE_EXPIRES_AT"] = str(payload.get("exp", "")) if payload else ""
    os.environ["MANIFEST_LICENSE_HWFP"] = str(payload.get("hwfp", "")) if payload else ""
    os.environ["MANIFEST_LICENSE_TIER"] = str(secrets_cfg.get("license_tier", "Unbekannt")).strip() or "Unbekannt"
    os.environ["MANIFEST_LICENSE_CUSTOMER"] = str((payload or {}).get("customer", "")).strip()


_IS_DEV = os.environ.get("MANIFEST_ENV", "").strip().lower() == "dev"

if not _IS_DEV:
    _apply_runtime_secrets()
else:
    # Dev-Modus: Lizenz-/Secrets-Prüfung überspringen.
    # Passwörter kommen aus MANIFEST_ADMIN_PASSWORD / MANIFEST_DB_ADMIN_PASSWORD
    # (Klartextfall – wird in app/__init__.py automatisch gehashed).
    print("[DEV] Lizenz- und Secrets-Prüfung übersprungen (MANIFEST_ENV=dev)", flush=True)

# ------------------------------------------------------------
# Browser öffnen
# ------------------------------------------------------------
def open_browser():
    try:
        if os.name == "nt":
            subprocess.Popen(
                ["cmd", "/c", "start", "", OPEN_URL],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        else:
            webbrowser.open(OPEN_URL)
        log.info("Browser geöffnet: %s", OPEN_URL)
    except Exception:
        try:
            webbrowser.open(OPEN_URL)
            log.info("Browser geöffnet (Fallback): %s", OPEN_URL)
        except Exception:
            log.exception("Browser konnte nicht geöffnet werden")


# ------------------------------------------------------------
# Serverbereitschaft abwarten (kein fester sleep, echter Readiness-Check)
# ------------------------------------------------------------
STARTUP_READY_TIMEOUT_SECONDS = _read_positive_int_env("MANIFEST_STARTUP_TIMEOUT_SECONDS", 30)
STARTUP_POLL_INTERVAL_SECONDS = 0.15


def wait_for_ready_and_open_browser() -> None:
    deadline = time.monotonic() + STARTUP_READY_TIMEOUT_SECONDS
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(
                f"http://127.0.0.1:{PORT}/pwa/health", timeout=0.5
            ) as response:
                ready = response.status == 200 and json.loads(response.read().decode("utf-8")).get("ok") is True
        except (OSError, ValueError, urllib.error.URLError):
            ready = False
        if ready:
            log.info("Server bereit nach Readiness-Check, schliesse Startmeldung, öffne Browser")
            _signal_splash_close()
            open_browser()
            return
        time.sleep(STARTUP_POLL_INTERVAL_SECONDS)

    log.error(
        "Server war nach %ss nicht erreichbar (Readiness-Timeout). Logdatei: %s",
        STARTUP_READY_TIMEOUT_SECONDS,
        LOG_FILE,
    )
    # Startfenster zuerst schliessen, damit die Fehlermeldung nicht dahinter
    # oder neben einem scheinbar "noch startenden" Fenster erscheint.
    _signal_splash_close()
    _show_native_error(
        "MANIFeST OU konnte nicht rechtzeitig gestartet werden.\n\n"
        f"Details in der Logdatei:\n{LOG_FILE}"
    )


# ------------------------------------------------------------
# Sauberer Shutdown
# ------------------------------------------------------------
def shutdown(signum, frame):
    log.info("Shutdown-Signal empfangen (%s), beende Anwendung", signum)
    sys.exit(0)

signal.signal(signal.SIGINT, shutdown)
signal.signal(signal.SIGTERM, shutdown)

# ------------------------------------------------------------
# App laden
# ------------------------------------------------------------
from app import create_app
from app.helpers.runtime_control import should_shutdown


def _choose_customer_database(candidates):
    if os.name != "nt":
        raise RuntimeError(
            "Eine interaktive Datenbankauswahl ist auf diesem System nicht verfügbar:\n"
            + "\n".join(str(path) for path in candidates)
        )
    import ctypes
    from app.helpers.upgrade_review import review_candidate

    classifications = [(path, *review_candidate(path)) for path in candidates]
    listing = "\n".join(
        f"{index}. {path}\n   {classification}"
        for index, (path, classification, _) in enumerate(classifications, start=1)
    )
    for index, (path, classification, warnings) in enumerate(classifications, start=1):
        details = "\n".join(warnings[:5])
        if len(warnings) > 5:
            details += f"\n... und {len(warnings) - 5} weitere Hinweise."
        message = (
            f"Gefundene Datenbanken:\n{listing}\n\n"
            f"Datenbank {index} auswählen?\n{path}\n{classification}"
        )
        if details:
            message += "\n\n" + details
        message += "\n\nJa: auswählen. Nein: nächste Datenbank. Abbrechen: Start beenden."
        result = ctypes.windll.user32.MessageBoxW(0, message, "MANIFeST OU - Datenbankauswahl", 0x23)
        if result == 6:
            return str(path)
        if result != 7:
            break
    raise RuntimeError("Keine Datenbank ausgewählt. Der Start wurde abgebrochen.")


def _show_pending_migration_notice(app) -> None:
    if app is None:
        return
    if app.config.get("MIGRATION_NOTICE_STATUS_ERROR"):
        _show_native_error(
            "Der Status des Migrationshinweises konnte nicht gelesen werden. "
            "Der Hinweis wird zur Sicherheit nicht als bestätigt behandelt.\n\n"
            f"Details: {app.config['MIGRATION_NOTICE_STATUS_ERROR']}"
        )
        return
    if os.name != "nt":
        return

    from app.helpers.migration_notice import (
        acknowledge_migration_notice,
        get_pending_migration_notice,
    )

    while True:
        try:
            event = get_pending_migration_notice(
                app.config["RUNTIME_HOME_ROOT"], app.config["DATABASE_PATH"]
            )
        except (OSError, ValueError):
            log.exception("Ausstehender Migrationshinweis konnte nicht gelesen werden")
            _show_native_error("Der ausstehende Migrationshinweisstatus kann nicht gelesen werden.")
            return
        if not event:
            return

        applied = event.get("applied_revisions", [])
        revisions = "\n".join(f"- {revision}" for revision in applied) or "- Erweiterung der bestehenden Datenbankstruktur"
        message = (
            "Die Datenbankmigration wurde erfolgreich abgeschlossen.\n\n"
            f"Anwendungsversion: {event.get('app_version', 'unbekannt')}\n"
            f"Ausgangsstand: {', '.join(event.get('source_versions', [])) or 'unversioniert'}\n"
            f"Zielstand: {', '.join(event.get('target_versions', [])) or 'unversioniert'}\n\n"
            f"Ausgeführte Migrationen:\n{revisions}\n\n"
            f"Vollständiger Bericht:\n{event.get('report_path', '')}\n\n"
            "Bitte bestätigen Sie, dass Sie diese Information gelesen haben."
        )
        try:
            import ctypes

            result = ctypes.windll.user32.MessageBoxW(
                0, message, "MANIFeST OU - Migrationsergebnis", 0x40 | 0x1
            )
        except Exception:
            log.exception("Migrationshinweis konnte nicht angezeigt werden")
            return

        if result != 1:
            return
        try:
            acknowledged = acknowledge_migration_notice(
                app.config["RUNTIME_HOME_ROOT"],
                app.config["DATABASE_PATH"],
                event["event_id"],
            )
            if not acknowledged:
                log.warning("Migrationshinweis wurde zwischen Anzeige und Bestätigung ersetzt")
                return
        except (OSError, ValueError, KeyError):
            log.exception("Bestätigung des Migrationshinweises konnte nicht gespeichert werden")
            _show_native_error(
                "Die Bestätigung konnte nicht dauerhaft gespeichert werden. "
                "Der Hinweis kann beim nächsten Start erneut erscheinen."
            )
            return


try:
    try:
        app = create_app()
    except Exception as choice:
        from app.helpers.upgrade_review import DatabaseChoiceRequired

        if not isinstance(choice, DatabaseChoiceRequired):
            raise
        app = create_app(selected_database=_choose_customer_database(choice.candidates))
except Exception as exc:
    log = _configure_launcher_logger()
    from app.helpers.database_creation_guard import DatabaseCreationCancelled

    if isinstance(exc, DatabaseCreationCancelled):
        log.info("Start abgebrochen: Neuanlage der fehlenden Datenbank abgelehnt")
        _signal_splash_close()
        raise SystemExit(0) from exc
    log.exception("Anwendungsstart fehlgeschlagen")
    _signal_splash_close()
    _show_native_error(f"MANIFeST OU konnte nicht gestartet werden.\n\n{exc}\n\nLogdatei: {LOG_FILE}")
    raise SystemExit(1) from exc

# Alembic-fileConfig deaktiviert vorhandene Logger; fuer den Startpfad wiederherstellen.
log = _configure_launcher_logger()
_ACTIVE_DB_PATH = str(app.config.get("DATABASE_PATH", "") or "").strip() if app else ""
log.info("Aktive Datenbank: %s", _ACTIVE_DB_PATH or "<unbekannt>")

_show_pending_migration_notice(app)


def watchdog_loop():
    while True:
        shutdown, reason = should_shutdown(
            inactivity_timeout_seconds=WATCHDOG_INACTIVITY_SECONDS,
            disconnect_grace_seconds=DISCONNECT_GRACE_SECONDS,
        )
        if shutdown:
            log.info("Watchdog beendet Waitress: %s", reason)
            _instance_guard.release()
            os._exit(0)
        time.sleep(1.0)

def _is_program_entry() -> bool:
    """Erkennt den Programmstart – auch bei Nuitka ``--mode=accelerated``.

    In diesem Modus wird das Hauptmodul importiert und behält seinen Modulnamen;
    ``__name__ == "__main__"`` allein genügt daher nicht. Beim EXE-Start ist
    ``sys.argv[0]`` der Pfad der ``manifest_launcher.exe``.
    """
    if __name__ == "__main__":
        return True
    return os.path.basename(str(sys.argv[0] or "")).lower() == "manifest_launcher.exe"


# ------------------------------------------------------------
# Start
# ------------------------------------------------------------
if _is_program_entry():
    log.info("MANIFeST OU – Produktivstart")

    # Nach dem Mutex darf der Port nicht belegt sein. Ist er es doch, läuft eine
    # fremde oder ältere Instanz (z. B. Dev-Server). Kein Handoff, damit die
    # Produktion niemals fremde Datenbanken im Browser zeigt.
    if port_in_use(PORT):
        _abort_port_in_use()

    threading.Thread(target=watchdog_loop, daemon=True).start()
    threading.Thread(target=wait_for_ready_and_open_browser, daemon=True).start()

    log.info("Starte Waitress auf %s:%s", HOST, PORT)
    try:
        serve(app, host=HOST, port=PORT, threads=THREADS)
    except OSError as exc:
        log.exception("Waitress konnte Port %s nicht binden", PORT)
        _show_native_error(
            f"MANIFeST OU konnte Port {PORT} nicht belegen.\n\n{exc}\n\nLogdatei: {LOG_FILE}"
        )
        sys.exit(3)
    finally:
        _instance_guard.release()