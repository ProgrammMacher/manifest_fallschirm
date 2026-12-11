# Splash-Screen-Diagnose-Report

**Datum:** 10.12.2026

## 1. Geänderte Datei

`manifest_launcher.py` – Zeile 123-139: `if not hwnd: return` um Diagnose-Logging + Fail-Open erweitert.

## 2. Implementierte Diagnose

```python
if not hwnd:
    _startup_window_ready.set()       # Fail-Open
    try:
        error_code = ctypes.get_last_error()
        # schreibt nach splash_error.log:
        #   - Zeitstempel
        #   - GetLastError (dezimal + hex)
        #   - Fensterklasse, Titel, Größe, Position, Styles
    except Exception: pass
    return
```

## 3. Speicherort der Logdatei

`splash_error.log` im Launcher-Verzeichnis (neben `manifest_launcher.py`).

## 4. Testergebnis

**splash_error.log wurde gefunden – mit realem Fehler:**

```
MANIFeST OU Splash-Error:
Traceback (most recent call last):
  File "manifest_launcher.py", line 199, in _show_native_notice
    user32.SendMessageW(logo, 0x0172, 0, logo_bitmap)  # STM_SETIMAGE
ctypes.ArgumentError: argument 4: TypeError: 'c_void_p' object cannot be interpreted as an integer
```

## 5. Analyse des gefundenen Fehlers

**CreateWindowExW ist NICHT das Problem.** Das Fenster wird erfolgreich erstellt, `ShowWindow` wird aufgerufen – der Splash erscheint. ABER:

1. Nach `ShowWindow` wird das Logo geladen (GDI+/PNG)
2. `user32.SendMessageW(logo, 0x0172, 0, logo_bitmap)` scheitert mit `ctypes.ArgumentError`
3. Die Exception wird vom `except Exception`-Handler gefangen und geloggt
4. `finally: DestroyWindow(hwnd)` zerstört das Fenster SOFORT wieder

**Der Benutzer sieht das Fenster nur für Millisekunden – dann ist es weg.**

### Ursache

`wintypes.HANDLE` (ein `c_void_p`-Subtyp) kann in der verwendeten ctypes-Version
nicht implizit als `LPARAM`-Integer interpretiert werden. `SendMessageW.argtypes`
erwartet für Argument 4 `wintypes.LPARAM`, aber `logo_bitmap` ist `wintypes.HANDLE`.

### Korrektur

```python
# Statt:
user32.SendMessageW(logo, 0x0172, 0, logo_bitmap)

# Korrektur:
user32.SendMessageW(logo, 0x0172, 0, logo_bitmap.value or 0)
```

## 6. Fazit

- **CreateWindowExW** schlägt NICHT fehl – die Diagnose dafür ist korrekt implementiert, wird aber nicht ausgelöst.
- **Der tatsächliche Fehler** ist `ctypes.ArgumentError` beim `SendMessageW`-Aufruf für STM_SETIMAGE (Logo setzen).
- Das Fenster erscheint, aber die Exception führt zum sofortigen `DestroyWindow`.
- Eine einfache Typ-Korrektur (`logo_bitmap.value`) behebt das Problem.