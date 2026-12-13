"""Single-Instance-Schutz für die Produktions-Startlogik von MANIFeST OU.

Dieses Modul wird ausschließlich vom Launcher (``manifest_launcher.py``) genutzt
und muss deshalb **vor** allen anderen Launcher-Funktionen sowie ohne weitere
App-Abhängigkeiten nutzbar sein.

Mechanismus (Windows):
* Beim Start wird ein Named Mutex erzeugt. Der Name hat das Präfix
  ``Global\\MANIFeST-OU-Server-5000`` und wird um einen Hash des Runtime-Homes
  (Installation/Datenbasis) ergänzt, damit alle Starts derselben Installation
  denselben Mutex verwenden.
* Existiert er bereits (``ERROR_ALREADY_EXISTS``), läuft MANIFeST OU bereits; der
  Zweitstart leitet an die bestehende Instanz weiter und beendet sich.
* Der Mutex wird vom Betriebssystem automatisch freigegeben, wenn der Prozess
  endet (auch bei Absturz/Kill) – es entstehen keine Stale-Locks.

Der Health-Check/Handoff ist absichtlich self-contained (nur ``urllib``,
``ctypes``, ``os``, ``webbrowser``), weil er im Launcher vor dem Logging-Setup
und vor allen später definierten Hilfsfunktionen laufen muss.
"""

from __future__ import annotations

import atexit
import ctypes
import hashlib
import json
import os
import subprocess
import urllib.error
import urllib.request
import webbrowser
from ctypes import wintypes
from typing import Any

__all__ = [
    "GLOBAL_MUTEX_NAME",
    "LOCAL_MUTEX_NAME",
    "InstanceGuard",
    "acquire_instance_guard",
    "handoff_to_existing_instance",
    "is_manifest_health_ok",
]

GLOBAL_MUTEX_NAME = r"Global\MANIFeST-OU-Server-5000"
LOCAL_MUTEX_NAME = r"Local\MANIFeST-OU-Server-5000"

# ------------------------------------------------------------
# Windows-API-Konstanten
# ------------------------------------------------------------
_ERROR_FILE_NOT_FOUND = 2
_ERROR_ACCESS_DENIED = 5
_ERROR_ALREADY_EXISTS = 183
_SYNCHRONIZE = 0x00100000
_MB_ICONERROR = 0x00000010

_KERNEL32: Any | None = None


def _kernel32() -> Any:
    """Liefert das (einmalig geladene) kernel32-Handle mit korrekten Signaturen."""
    global _KERNEL32
    if _KERNEL32 is not None:
        return _KERNEL32

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.OpenMutexW.restype = wintypes.HANDLE
    kernel32.OpenMutexW.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)
    kernel32.CloseHandle.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
    _KERNEL32 = kernel32
    return kernel32


def _try_create_mutex(name: str) -> tuple[str, Any | None, int]:
    """Erzeugt einen Named Mutex.

    Returns:
        (status, handle, winerror) mit status aus
        ``"acquired"`` (Handle gehört dem Guard),
        ``"exists"`` (Mutex existiert bereits; Handle wurde geschlossen),
        ``"unavailable"`` (Zugriff verweigert, Objekt nicht nachweisbar),
        ``"error"`` (unerwarteter Fehler).
    """
    kernel32 = _kernel32()
    handle = kernel32.CreateMutexW(None, False, name)
    error = ctypes.get_last_error()

    if handle:
        if error == _ERROR_ALREADY_EXISTS:
            kernel32.CloseHandle(handle)
            return "exists", None, error
        return "acquired", handle, 0

    if error == _ERROR_ACCESS_DENIED:
        # Entweder existiert das Objekt mit restriktiver Sicherheitsbeschreibung
        # (anderer Benutzer) oder der Namespace darf nicht beschrieben werden.
        existing = kernel32.OpenMutexW(_SYNCHRONIZE, False, name)
        open_error = ctypes.get_last_error()
        if existing:
            kernel32.CloseHandle(existing)
            return "exists", None, open_error
        if open_error == _ERROR_FILE_NOT_FOUND:
            return "unavailable", None, error
        # Nicht unterscheidbar: fail-safe als "läuft bereits" behandeln.
        return "exists", None, open_error

    return "error", None, error


class InstanceGuard:
    """Named-Mutex-Wächter für genau eine MANIFeST-Produktivinstanz."""

    def __init__(self, name: str = GLOBAL_MUTEX_NAME, *, allow_local_fallback: bool = True):
        self.name = name
        self._allow_local_fallback = allow_local_fallback
        if name.startswith(GLOBAL_MUTEX_NAME):
            suffix = name[len(GLOBAL_MUTEX_NAME):]
            self._local_name = LOCAL_MUTEX_NAME + suffix
        else:
            self._local_name = LOCAL_MUTEX_NAME
        self._handle: Any | None = None
        self._acquired = False
        self.last_error = 0

    @property
    def acquired(self) -> bool:
        return self._acquired

    def acquire(self) -> bool:
        """True, wenn diese Instanz den Mutex erhalten hat (Start erlaubt)."""
        if os.name != "nt":
            # Nicht-Windows: kein Mutex, Start immer erlaubt (Dev/CI).
            self._acquired = True
            return True

        names = [self.name]
        if self._allow_local_fallback and self.name == GLOBAL_MUTEX_NAME:
            names.append(LOCAL_MUTEX_NAME)
        elif self._allow_local_fallback and self.name.startswith(GLOBAL_MUTEX_NAME):
            names.append(self._local_name)

        last_winerror = 0
        for index, name in enumerate(names):
            status, handle, winerror = _try_create_mutex(name)
            last_winerror = winerror
            if status == "acquired":
                self.name = name
                self._handle = handle
                self._acquired = True
                self.last_error = 0
                atexit.register(self.release)
                return True
            if status == "exists":
                self.name = name
                self.last_error = winerror
                return False
            if status == "unavailable" and index < len(names) - 1:
                # Global-Namespace nicht verfügbar -> Local versuchen.
                continue
            if status == "unavailable":
                raise RuntimeError(
                    f"Named Mutex konnte nicht angelegt werden (WinError {winerror}): {name}"
                )
            raise RuntimeError(
                f"CreateMutexW ist fehlgeschlagen (WinError {winerror}): {name}"
            )

        raise RuntimeError(
            f"Named Mutex konnte nicht angelegt werden (WinError {last_winerror})"
        )

    def describe_existing(self) -> str:
        return f"Named-Mutex '{self.name}' ist bereits geöffnet (WinError {self.last_error})"

    def release(self) -> None:
        """Gibt den Mutex frei; mehrfacher Aufruf ist unschädlich."""
        handle = self._handle
        self._handle = None
        self._acquired = False
        if os.name == "nt" and handle:
            try:
                _kernel32().CloseHandle(handle)
            except Exception:
                # Prozessende gibt das Handle ohnehin frei.
                pass


def acquire_instance_guard(scope: str | None = None) -> InstanceGuard:
    """Erzeugt den Guard für die Produktionsinstanz.

    ``scope`` (in der Regel das Runtime-Home) bindet den Mutex an die jeweilige
    Installation/Datenbasis. Produktiv ist das ``%ProgramData%\\ManifestFallschirm``,
    wodurch alle Starts derselben Installation denselben Mutex verwenden.
    Ohne ``scope`` wird der feste, maschinenweite Name benutzt.
    """
    if not scope:
        return InstanceGuard(GLOBAL_MUTEX_NAME)
    normalized = os.path.normcase(os.path.abspath(scope))
    suffix = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]
    return InstanceGuard(f"{GLOBAL_MUTEX_NAME}-{suffix}")


def is_manifest_health_ok(health_url: str, timeout: float = 1.0) -> bool:
    """Prüft, ob unter ``health_url`` eine MANIFeST-Instanz antwortet (``{"ok": true}``)."""
    try:
        with urllib.request.urlopen(health_url, timeout=timeout) as response:
            if response.status != 200:
                return False
            payload = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError, urllib.error.URLError):
        return False
    return isinstance(payload, dict) and payload.get("ok") is True


def _open_url(url: str) -> bool:
    """Öffnet eine URL im Standardbrowser; liefert True bei Erfolg."""
    if os.name == "nt":
        try:
            os.startfile(url)  # type: ignore[attr-defined]
            return True
        except OSError:
            pass
        try:
            subprocess.Popen(
                ["cmd", "/c", "start", "", url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except OSError:
            pass
    try:
        return bool(webbrowser.open(url))
    except Exception:
        return False


def _show_error(message: str, title: str = "MANIFeST OU") -> None:
    """Zeigt eine native Fehlermeldung ohne Konsolenfenster."""
    if os.name != "nt":
        return
    try:
        ctypes.windll.user32.MessageBoxW(0, message, title, _MB_ICONERROR)
    except Exception:
        pass


def handoff_to_existing_instance(
    open_url: str,
    health_url: str,
    *,
    timeout: float = 1.0,
) -> int:
    """Leitet einen Zweitstart an die bereits laufende Instanz weiter.

    Returns:
        0 = bestehende Instanz erkannt und Browser geöffnet
        2 = bestehende Instanz nicht erreichbar bzw. Browser konnte nicht öffnen
    """
    if not is_manifest_health_ok(health_url, timeout=timeout):
        _show_error(
            "MANIFeST OU läuft bereits, antwortet aber nicht.\n\n"
            "Port 5000 ist belegt, aber der Health-Check schlägt fehl. "
            "Bitte den laufenden Prozess beenden\n"
            "(Task-Manager: manifest_launcher.exe) oder den Rechner neu starten."
        )
        return 2

    if _open_url(open_url):
        return 0

    _show_error(
        "MANIFeST OU läuft bereits, aber der Browser konnte nicht geöffnet werden.\n\n"
        f"Bitte die Anwendung manuell öffnen:\n{open_url}"
    )
    return 2
