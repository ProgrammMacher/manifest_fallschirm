# manifest_launcher.py
import os
import sys
import threading
import time

# Das Statusfenster bleibt bis zum erfolgreichen HTTP-Readiness-Check sichtbar.
_startup_notice_closed = threading.Event()
_startup_notice_lock = threading.Lock()
_startup_notice_hwnd = None
_startup_notice_thread_id = None
_startup_window_ready = threading.Event()


def _show_native_notice(
    message: str,
    title: str = "MANIFeST OU",
) -> None:
    global _startup_notice_hwnd, _startup_notice_thread_id, _startup_window_ready
    hwnd = None
    user32 = None
    window_icon_small = None
    window_icon_big = None
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes
        from pathlib import Path

        if _startup_notice_closed.is_set():
            return
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        gdiplus = ctypes.WinDLL("gdiplus", use_last_error=True)
        kernel32.GetModuleHandleW.argtypes = (wintypes.LPCWSTR,)
        kernel32.GetModuleHandleW.restype = wintypes.HINSTANCE
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        user32.CreateWindowExW.argtypes = (
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        )
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.GetMessageW.argtypes = (ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT)
        user32.GetMessageW.restype = ctypes.c_int
        user32.PostMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        user32.PostMessageW.restype = wintypes.BOOL
        user32.PostThreadMessageW.argtypes = (wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        user32.PostThreadMessageW.restype = wintypes.BOOL
        user32.GetSystemMetrics.argtypes = (ctypes.c_int,)
        user32.GetSystemMetrics.restype = ctypes.c_int
        user32.ShowWindow.argtypes = (wintypes.HWND, ctypes.c_int)
        user32.ShowWindow.restype = wintypes.BOOL
        user32.UpdateWindow.argtypes = (wintypes.HWND,)
        user32.UpdateWindow.restype = wintypes.BOOL
        user32.IsWindow.argtypes = (wintypes.HWND,)
        user32.IsWindow.restype = wintypes.BOOL
        user32.DestroyWindow.argtypes = (wintypes.HWND,)
        user32.DestroyWindow.restype = wintypes.BOOL
        user32.TranslateMessage.argtypes = (ctypes.POINTER(wintypes.MSG),)
        user32.TranslateMessage.restype = wintypes.BOOL
        user32.SendMessageW.argtypes = (wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
        user32.SendMessageW.restype = wintypes.LPARAM
        user32.LoadImageW.argtypes = (wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                                      ctypes.c_int, ctypes.c_int, wintypes.UINT)
        user32.LoadImageW.restype = wintypes.HANDLE
        user32.DestroyIcon.argtypes = (wintypes.HANDLE,)
        user32.DestroyIcon.restype = wintypes.BOOL
        gdi32.CreateFontW.argtypes = (
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
            wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR,
        )
        gdi32.CreateFontW.restype = wintypes.HANDLE
        gdi32.DeleteObject.argtypes = (wintypes.HANDLE,)
        gdi32.DeleteObject.restype = wintypes.BOOL

        class GdiplusStartupInput(ctypes.Structure):
            _fields_ = [
                ("GdiplusVersion", wintypes.UINT),
                ("DebugEventCallback", ctypes.c_void_p),
                ("SuppressBackgroundThread", wintypes.BOOL),
                ("SuppressExternalCodecs", wintypes.BOOL),
            ]

        gdiplus.GdiplusStartup.argtypes = (
            ctypes.POINTER(ctypes.c_size_t), ctypes.POINTER(GdiplusStartupInput), ctypes.c_void_p,
        )
        gdiplus.GdiplusStartup.restype = ctypes.c_int
        gdiplus.GdiplusShutdown.argtypes = (ctypes.c_size_t,)
        gdiplus.GdipCreateBitmapFromFile.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p))
        gdiplus.GdipCreateBitmapFromFile.restype = ctypes.c_int
        gdiplus.GdipCreateBitmapFromScan0.argtypes = (
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p),
        )
        gdiplus.GdipCreateBitmapFromScan0.restype = ctypes.c_int
        gdiplus.GdipGetImageGraphicsContext.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p))
        gdiplus.GdipGetImageGraphicsContext.restype = ctypes.c_int
        gdiplus.GdipDrawImageRectI.argtypes = (
            ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        )
        gdiplus.GdipDrawImageRectI.restype = ctypes.c_int
        gdiplus.GdipDeleteGraphics.argtypes = (ctypes.c_void_p,)
        gdiplus.GdipDisposeImage.argtypes = (ctypes.c_void_p,)
        gdiplus.GdipCreateHBITMAPFromBitmap.argtypes = (
            ctypes.c_void_p, ctypes.POINTER(wintypes.HANDLE), wintypes.DWORD,
        )
        gdiplus.GdipCreateHBITMAPFromBitmap.restype = ctypes.c_int
        user32.DispatchMessageW.argtypes = (ctypes.POINTER(wintypes.MSG),)
        width, height = 500, 200
        logo_width, logo_height = 100, 102

        x = max(0, (user32.GetSystemMetrics(0) - width) // 2)
        y = max(0, (user32.GetSystemMetrics(1) - height) // 2)
        hwnd = user32.CreateWindowExW(
            0x00040008, "STATIC", title, 0x00C80000,  # WS_EX_APPWINDOW | WS_EX_TOPMOST | WS_CAPTION | WS_SYSMENU
            x, y, width, height,
            None, None, kernel32.GetModuleHandleW(None), None,
        )
        if not hwnd:
            _startup_window_ready.set()
            try:
                import datetime
                error_code = ctypes.get_last_error()
                launcher_dir = os.path.dirname(os.path.abspath(
                    globals().get("__file__") or sys.argv[0]
                ))
                with open(os.path.join(launcher_dir, "splash_error.log"), "a") as f:
                    f.write(f"{datetime.datetime.now().isoformat()} CreateWindowExW FAILED\n")
                    f.write(f"  GetLastError={error_code} (0x{error_code:08X})\n")
                    f.write(f"  class=STATIC title={title!r}\n")
                    f.write(f"  size={width}x{height} pos=({x},{y})\n")
                    f.write(f"  exstyle=0x{0x00040008:08X} style=0x{0x00C80000:08X}\n")
                    f.write("\n")
            except Exception:
                pass
            return

        title_label = user32.CreateWindowExW(
            0, "STATIC", title, 0x50000000,  # WS_CHILD | WS_VISIBLE | SS_LEFT
            148, 42, 330, 38, hwnd, None, kernel32.GetModuleHandleW(None), None,
        )
        status_label = user32.CreateWindowExW(
            0, "STATIC", message, 0x50000000,  # WS_CHILD | WS_VISIBLE | SS_LEFT
            150, 88, 328, 58, hwnd, None, kernel32.GetModuleHandleW(None), None,
        )

        title_font = gdi32.CreateFontW(-25, 0, 0, 0, 700, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
        status_font = gdi32.CreateFontW(-18, 0, 0, 0, 400, 0, 0, 0, 1, 0, 0, 5, 0, "Segoe UI")
        if title_font:
            user32.SendMessageW(title_label, 0x0030, title_font, 1)  # WM_SETFONT
        if status_font:
            user32.SendMessageW(status_label, 0x0030, status_font, 1)  # WM_SETFONT

        with _startup_notice_lock:
            if _startup_notice_closed.is_set():
                user32.DestroyWindow(hwnd)
                return
            _startup_notice_hwnd = hwnd
            _startup_notice_thread_id = kernel32.GetCurrentThreadId()
        user32.ShowWindow(hwnd, 5)  # SW_SHOW
        user32.UpdateWindow(hwnd)
        _startup_window_ready.set()

        logo = user32.CreateWindowExW(
            0, "STATIC", "", 0x5000000E,  # WS_CHILD | WS_VISIBLE | SS_BITMAP
            24, 33, logo_width, logo_height, hwnd, None, kernel32.GetModuleHandleW(None), None,
        )


        logo_bitmap = wintypes.HANDLE()
        gdiplus_token = ctypes.c_size_t()
        startup_input = GdiplusStartupInput(1, None, False, False)
        source_image = ctypes.c_void_p()
        scaled_image = ctypes.c_void_p()
        graphics = ctypes.c_void_p()
        try:
            launcher_dir = Path(os.path.dirname(os.path.abspath(
                globals().get("__file__") or sys.argv[0]
            )))
            image_dir = launcher_dir / "app" / "static" / "img"
            logo_path = image_dir / "HU_Bleistift.png"
            if gdiplus.GdiplusStartup(ctypes.byref(gdiplus_token), ctypes.byref(startup_input), None) == 0:
                if gdiplus.GdipCreateBitmapFromFile(str(logo_path), ctypes.byref(source_image)) == 0:
                    if gdiplus.GdipCreateBitmapFromScan0(
                        logo_width, logo_height, 0, 0x26200A, None, ctypes.byref(scaled_image),
                    ) == 0 and gdiplus.GdipGetImageGraphicsContext(scaled_image, ctypes.byref(graphics)) == 0:
                        gdiplus.GdipDrawImageRectI(
                            graphics, source_image, 0, 0, logo_width, logo_height,
                        )
                        gdiplus.GdipDeleteGraphics(graphics)
                        graphics = ctypes.c_void_p()
                        if gdiplus.GdipCreateHBITMAPFromBitmap(
                            scaled_image, ctypes.byref(logo_bitmap), 0xFFFFFFFF,
                        ) == 0:
                            user32.SendMessageW(logo, 0x0172, 0, logo_bitmap.value or 0)  # STM_SETIMAGE
        finally:
            if graphics:
                gdiplus.GdipDeleteGraphics(graphics)
            if scaled_image:
                gdiplus.GdipDisposeImage(scaled_image)
            if source_image:
                gdiplus.GdipDisposeImage(source_image)
            if gdiplus_token.value:
                gdiplus.GdiplusShutdown(gdiplus_token)

        # Fall back to the existing application icon if the PNG cannot be loaded.
        icon_path = launcher_dir / "app" / "static" / "img" / "manifest_ou.ico"
        window_icon_small = user32.LoadImageW(None, str(icon_path), 1, 16, 16, 0x0010)
        window_icon_big = user32.LoadImageW(None, str(icon_path), 1, 32, 32, 0x0010)
        if window_icon_small:
            user32.SendMessageW(hwnd, 0x0080, 0, window_icon_small)  # WM_SETICON / ICON_SMALL
        if window_icon_big:
            user32.SendMessageW(hwnd, 0x0080, 1, window_icon_big)  # WM_SETICON / ICON_BIG
        if not logo_bitmap:
            logo_icon = user32.LoadImageW(None, str(icon_path), 1, 96, 96, 0x0010)
            if logo_icon:
                user32.SendMessageW(logo, 0x0170, logo_icon, 0)  # STM_SETICON

        message_record = wintypes.MSG()
        while True:
            result = user32.GetMessageW(ctypes.byref(message_record), None, 0, 0)
            if result <= 0:
                break
            user32.TranslateMessage(ctypes.byref(message_record))
            user32.DispatchMessageW(ctypes.byref(message_record))
    except Exception:
        try:
            import traceback
            try:
                launcher_dir = os.path.dirname(os.path.abspath(
                    globals().get("__file__") or sys.argv[0]
                ))
            except Exception:
                launcher_dir = os.getcwd()
            with open(os.path.join(launcher_dir, "splash_error.log"), "a") as f:
                f.write("MANIFeST OU Splash-Error:\n")
                traceback.print_exc(file=f)
                f.write("\n")
        except Exception:
            pass
    finally:
        if hwnd and user32:
            try:
                if user32.IsWindow(hwnd):
                    user32.DestroyWindow(hwnd)
            except Exception:
                pass
        if "logo_bitmap" in locals() and logo_bitmap:
            try:
                gdi32.DeleteObject(logo_bitmap)
            except Exception:
                pass
        for icon_name in ("window_icon_small", "window_icon_big"):
            icon = locals().get(icon_name)
            if icon:
                try:
                    user32.DestroyIcon(icon)
                except Exception:
                    pass
        for font_name in ("title_font", "status_font"):
            font = locals().get(font_name)
            if font:
                try:
                    gdi32.DeleteObject(font)
                except Exception:
                    pass
        with _startup_notice_lock:
            _startup_notice_hwnd = None
            _startup_notice_thread_id = None
_startup_window_ready = threading.Event()


def _close_startup_notice() -> None:
    """Closes the buttonless native status window without user input."""
    _startup_notice_closed.set()
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes

        with _startup_notice_lock:
            hwnd = _startup_notice_hwnd
            thread_id = _startup_notice_thread_id
        if hwnd:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            user32.PostMessageW.argtypes = (
                wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
            )
            user32.PostMessageW.restype = wintypes.BOOL
            user32.PostThreadMessageW.argtypes = (
                wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
            )
            user32.PostThreadMessageW.restype = wintypes.BOOL
            user32.PostMessageW(wintypes.HWND(hwnd), 0x0010, 0, 0)  # WM_CLOSE
            if thread_id:
                user32.PostThreadMessageW(thread_id, 0x0012, 0, 0)  # WM_QUIT
    except Exception:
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


if __name__ == "__main__" and os.name == "nt":
    # Muss VOR allen schweren Imports (Flask/SQLAlchemy/App-Erstellung)
    # erfolgen: beim allerersten Start nach der Installation (kalter
    # Datei-/Virenscan-Cache) koennen diese Imports mehrere Sekunden dauern,
    # bevor ueberhaupt Code danach erreicht wird. Ohne diese fruehe Meldung
    # wirkt die App in genau diesem Moment wie "es passiert nichts".
    threading.Thread(
        target=_show_native_notice,
        args=("MANIFeST OU wird gestartet\nBitte warten. Die Anwendung wird geladen.",),
        daemon=True,
    ).start()
    _startup_window_ready.wait(timeout=2.0)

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

# ------------------------------------------------------------
# Konfiguration
# ------------------------------------------------------------
HOST = "0.0.0.0"
PORT = 5000
OPEN_URL = f"http://localhost:5000/pwa"
THREADS = 6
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
# Logging (Datei, kein Fenster)
# ------------------------------------------------------------
os.makedirs(LOG_DIR, exist_ok=True, mode=0o777)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[logging.FileHandler(LOG_FILE, encoding="utf-8")]
)
log = logging.getLogger("manifest-launcher")

# ------------------------------------------------------------
# Port-Check (Doppelstart verhindern)
# ------------------------------------------------------------
def port_in_use(port: int) -> bool:
    with closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0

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
            log.info("Server bereit nach Readiness-Check, schliesse Startfenster, öffne Browser")
            _close_startup_notice()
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
    _close_startup_notice()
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
    log.exception("Anwendungsstart fehlgeschlagen")
    _close_startup_notice()
    _show_native_error(f"MANIFeST OU konnte nicht gestartet werden.\n\n{exc}\n\nLogdatei: {LOG_FILE}")
    raise SystemExit(1) from exc

_show_pending_migration_notice(app)


def watchdog_loop():
    while True:
        shutdown, reason = should_shutdown(
            inactivity_timeout_seconds=WATCHDOG_INACTIVITY_SECONDS,
            disconnect_grace_seconds=DISCONNECT_GRACE_SECONDS,
        )
        if shutdown:
            log.info("Watchdog beendet Waitress: %s", reason)
            os._exit(0)
        time.sleep(1.0)

# ------------------------------------------------------------
# Start
# ------------------------------------------------------------
if __name__ == "__main__":
    log.info("MANIFeST OU – Produktivstart")

    if port_in_use(PORT):
        log.info("Server läuft bereits – öffne Browser")
        _close_startup_notice()
        open_browser()
        sys.exit(0)

    threading.Thread(target=watchdog_loop, daemon=True).start()
    threading.Thread(target=wait_for_ready_and_open_browser, daemon=True).start()

    log.info("Starte Waitress auf %s:%s", HOST, PORT)
    serve(app, host=HOST, port=PORT, threads=THREADS)