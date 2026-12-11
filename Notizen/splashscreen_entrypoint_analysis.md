# Splash-Screen-Einstiegspunkt-Analyse

**Datum:** 10.12.2026
**Frage:** Ist der Splash am falschen Einstiegspunkt angebunden?

## 1. Alle Einstiegspunkte

| Einstiegspunkt | Was wird ausgefuhrt? | __name__ | Splash? |
|---|---|---|---|
| `python manifest_launcher.py` (Dev) | manifest_launcher.py direkt | `"__main__"` | Ja |
| `start_manifest_prod.vbs` Zeile 66 | pythonw.exe → manifest_launcher.py(c) | `"__main__"` | Ja |
| `start_manifest_prod.vbs` Zeile 54 (Fallback) | cmd /c start_manifest_prod.bat → pythonw.exe | `"__main__"` | Ja |
| `start_manifest_prod.bat` (Nuitka) | manifest_launcher.exe direkt | `"__main__"` | Ja |
| Installer `[Run]` postinstall | start_manifest_prod.vbs (shellexec nowait) | `"__main__"` | Ja |
| Desktop-Verknupfung | start_manifest_prod.vbs | `"__main__"` | Ja |
| Startmenu | start_manifest_prod.vbs | `"__main__"` | Ja |

**Alle sieben Einstiegspunkte laufen uber `__name__ == "__main__"`.**

## 2. Der Splash ist am RICHTIGEN Ort

```python
# manifest_launcher.py, Zeile 302
if __name__ == "__main__" and os.name == "nt":
    threading.Thread(target=_show_native_notice, ...).start()  # Zeile 308-312
    _startup_window_ready.wait(timeout=2.0)                    # Zeile 313
```

Dieser Block ist der erste ausfuhrbare Code nach den Funktionsdefinitionen.
Er wird in JEDEM Startmodus erreicht. Das Problem ist NICHT der Einstiegspunkt.

## 3. Frühere EXE-Version vs. heute

Fruhere EXE (vor den Anderungen):
- Splash-Faden startete, dann sofort schwere Imports
- Kein Ready-Handshake, kein TopMost
- Splash erschien manchmal, manchmal nicht (Race)

Heutige EXE (nach den Anderungen):
- Ready-Handshake: Haupt-Thread wartet bis zu 2 s auf Splash
- TopMost: Fenster sollte im Vordergrund erscheinen
- Pfad-Fix: os.path.abspath() statt Path().resolve()
- Fehlerlogging: splash_error.log

## 4. Kritischer Pfad: Stille Ruckkehr bei Fehler

```python
# Zeile 118-124
hwnd = user32.CreateWindowExW(0x00040008, "STATIC", title, ...)
if not hwnd:
    return            # ← STILLE RUCKKEHR!
```

Wenn `CreateWindowExW` NULL zuruckgibt, passiert folgendes:
- Splash-Thread kehrt zuruck, OHNE `_startup_window_ready` zu setzen
- **KEIN Fehler-Log** (der `except Exception`-Block wird nicht erreicht)
- Haupt-Thread wartet 2 s (Timeout), lauft dann weiter
- Benutzer sieht NICHTS - kein Fenster, kein Log

## 5. Warum CreateWindowExW fehlschlagen konnte

Keine `splash_error.log` existiert → Entweder kein Fehler ODER Fehler vor dem Logging.

Mogliche Ursachen fur NULL-Ruckgabe:
- Thread hat keine Message-Queue (CreateWindowExW sollte implizit eine erstellen, aber...)
- HINSTANCE = NULL von GetModuleHandleW (unwahrscheinlich)
- Systemressource erschopft (unwahrscheinlich)
- Window-Class "STATIC" in diesem Kontext nicht verfugbar (theoretisch moglich)

## 6. Sauberere Architektur

Der jetzige Ansatz (Splash im `__main__`-Block vor Importen) IST der richtige Ort.
Die Alternative (Splash in `create_app()` oder spater) wurde die Wartezeit vor
dem ersten sichtbaren Signal verlangern - das ware schlechter.

**Empfohlene Absicherung des jetzigen Ansatzes:**
- `if not hwnd: return` durch Logging + `_startup_window_ready.set()` ersetzen
- `GetLastError()` nach fehlgeschlagenem `CreateWindowExW` auslesen und loggen
- Optional: Fallback auf `MessageBox` als letztes sichtbares Signal

## 7. Fazit

- Splash ist am **richtigen** zentralen Einstiegspunkt (Zeile 302)
- Alle sieben Startpfade erreichen diesen Punkt
- Problem ist **nicht** die Anbindung, sondern die **Fehlertoleranz**
- Zeile 124 (`if not hwnd: return`) ist die wahrscheinlichste stille Abbruchstelle
- `splash_error.log` fehlt → kein Fehler im `except`-Block, also Fehler VORHER