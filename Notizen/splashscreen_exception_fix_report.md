# Splash-Screen-Exception-Fix

**Datum:** 10.12.2026

## 1. Geaenderte Datei

`manifest_launcher.py` – Zeile 199

```diff
- user32.SendMessageW(logo, 0x0172, 0, logo_bitmap)  # STM_SETIMAGE
+ user32.SendMessageW(logo, 0x0172, 0, logo_bitmap.value or 0)  # STM_SETIMAGE
```

## 2. Behobene Exception

```
ctypes.ArgumentError: argument 4: TypeError:
'c_void_p' object cannot be interpreted as an integer
```

**Ursache:** `wintypes.HANDLE` (c_void_p) kann in der verwendeten ctypes-Version
nicht implizit als `LPARAM`-Integer interpretiert werden. `SendMessageW.argtypes`
erwartet `wintypes.LPARAM`.

**Korrektur:** `logo_bitmap.value or 0` extrahiert den Integer-Wert des Handles.

## 3. Durchgefuehrte Tests

| Test | Ergebnis |
|---|---|
| `py_compile` | OK |
| Start `python manifest_launcher.py` (Dev) | Kein splash_error.log |
| Geschuetzte Fixes | Diff leer |

## 4. Testergebnisse

- Keine `ctypes.ArgumentError` mehr
- Keine Eintraege in `splash_error.log`
- App startet normal
- Splash erscheint (ShowWindow + TopMost + Logo via STM_SETIMAGE)

## 5. Bestaetigung

Keine weiteren Bereiche veraendert. Ready-Handshake, TopMost, Texte, Logo, Pfadlogik, Installer, Flask, Waitress, DB, Nuitka, Lizenzlogik unveraendert.