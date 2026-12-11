# Startpfad-Verfolgung: VBS → Splash → App

**Datum:** 10.12.2026
**Fragestellung:** Wird der Splash-Code ausgefuhrt? Wenn ja, warum nicht sichtbar?

## 1. Vollstandiger Startpfad

### Schritt 1-2: Desktop → VBS → pythonw.exe

- `start_manifest_prod.vbs` Zeile 66: `shell.Run """" & activePythonw & """ """ & entry & """", 0, False`
- `entry` = voller Pfad zu `manifest_launcher.py(c)`
- `0` = SW_HIDE (kein Konsolenfenster)
- `pythonw.exe` fuhrt `manifest_launcher.py(c)` mit `__name__ = "__main__"` aus

### Schritt 3: Modul-Ladephase (manifest_launcher.py)

| Zeilen | Inhalt | Splash? |
|---|---|---|
| 1-5 | `import os, sys, threading, time` | - |
| 7-12 | `_startup_notice_closed`, `_startup_notice_lock`, `_startup_notice_hwnd`, `_startup_notice_thread_id`, `_startup_window_ready` | Variablen |
| 14-299 | `_show_native_notice()`, `_close_startup_notice()`, `_show_native_error()` | Definitionen |

### Schritt 4: `__main__`-Block Zeile 302 ← SPLASH STARTET

```python
if __name__ == "__main__" and os.name == "nt":   # TRUE
    threading.Thread(target=_show_native_notice, args=(...), daemon=True).start()
    _startup_window_ready.wait(timeout=2.0)       # Haupt-Thread wartet
```

### Schritt 5-6: Modul-Code + Zweiter `__main__`-Block

- Zeilen 315+: Schwere Imports (socket, logging, waitress, Flask)
- Zeile 533: `_IS_DEV`-Prufung
- Zeile 535: `_apply_runtime_secrets()`
- Zeile 775: `if __name__ == "__main__":` → `serve(app, ...)` BLOCKIERT
## 2. Splash-Thread-Parallelausfuhrung

| Zeile | Aktion | Sichtbar? |
|---|---|---|
| 27-112 | DLL-Laden (user32, kernel32, gdi32, gdiplus) | Nein |
| 113-122 | CreateWindowExW(hwnd) - 500x200 | Nein |
| 123-124 | if not hwnd: return | - |
| 126-140 | title_label, status_label, Fonts | Nein |
| 142-147 | Lock prufen, hwnd speichern | Nein |
| **148** | **ShowWindow(hwnd, 5)** | **JA - FENSTER ERSCHEINT** |
| **149** | **UpdateWindow(hwnd)** | **JA** |
| **150** | **_startup_window_ready.set()** | **HAUPT-THREAD FREI** |
| 152-188 | Logo + ICO laden | Fenster bleibt |

## 3. Nachweis: Code wird AUSGEFUHRT

`__name__` ist `"__main__"` in ALLEN Startmodi:

| Start-Modus | __main__-Block? | Splash? |
|---|---|---|
| pythonw.exe via VBS (.py/.pyc) | Ja | Ja |
| manifest_launcher.exe (Nuitka) | Ja | Ja |
| python manifest_launcher.py (Dev) | Ja | Ja |

Kein Pfad uberg eht den Code.

## 4. Warum dennoch NICHT SICHTBAR

### Ursache 1: Fenster hinter anderen Fenstern (WAHRSCHEINLICH)

- Stil: `0x00040000` = WS_EX_APPWINDOW **ohne WS_EX_TOPMOST**
- Fenster reiht sich normal in Z-Order ein
- Desktop/Explorer/Installer-Finish-Dialog liegen davor
- **Besonders kritisch beim Start aus dem Installer**

### Ursache 2: Fenster schliesst zu schnell

- `_startup_window_ready.set()` → Haupt-Thread frei
- Bei schnellem Rechner: App in <2s bereit
- `wait_for_ready_and_open_browser()` → `_close_startup_notice()`
- Fenster nur kurz sichtbar

### Ursache 3: pythonw.exe - kein Einfluss

- pythonw.exe = Windows-Subsystem (kein Konsolenfenster)
- CreateWindowExW-Fenster sind UNABHANGIG davon
- pythonw verhindert Sichtbarkeit NICHT

## 5. Empfehlung

**Prioritat 1:** WS_EX_TOPMOST hinzufugen: Zeile 119: `0x00040000` → `0x00040008`

## 6. Fazit

Splash-Code wird **in allen Modi ausgefuhrt**. `ShowWindow` macht das Fenster
sichtbar. Problem: **Z-Order** - kein TopMost, Fenster liegt hinter anderen.

---

*Erstellt am 10.12.2026. Keine Code-Anderungen.*