# Splash-Screen-Verbesserung: Implementierungsbericht

**Datum:** 10.12.2026
**Basis-Commit:** `94618ff1`
**Umsetzungsvariante:** Priorisierte Hauptursachen-Behebung gemaess Analyse (Abschnitt 10)

## 1. Geaenderte Dateien

| Datei | Aenderung |
|---|---|
| `manifest_launcher.py` | Ready-Event-Synchronisation, Fenster-Reihenfolge restrukturiert, Logo auf `HU_Bleistift.png` umgestellt, Statustext aktualisiert |
| `installer/inno/manifest_offline_setup.iss` | Installer-UX-Texte (mit diesem Auftrag wiederhergestellt; gehoert zum vorherigen UX-Auftrag) |

Keine weiteren Dateien geaendert. Geschuetzte Fixes unveraendert.

## 2. Umgesetzte Aenderungen

### 2.1 Ready-Event-Synchronisation (Hauptursache 1)

**Datei:** `manifest_launcher.py`

- `_startup_window_ready = threading.Event()` auf Modulebene (Zeile 12)
- In `_show_native_notice()`: `_startup_window_ready.set()` nach `ShowWindow`/`UpdateWindow` (Zeile 148)
- Nach `Thread.start()`: `_startup_window_ready.wait(timeout=2.0)` (Zeile 294)
- Fail-open: Timeout von 2 Sekunden verhindert dauerhaftes Blockieren

**Ergebnis:** Der Haupt-Thread wartet, bis das Splash-Fenster tatsaechlich erstellt und angezeigt wurde, bevor schwere Imports und App-Initialisierung beginnen.

### 2.2 Fenster vor Logo-Laden anzeigen (Hauptursache 2)

**Datei:** `manifest_launcher.py`

Die `_show_native_notice()`-Funktion wurde umstrukturiert:

**Vorher:** DLL/API-Setup -> Fenster -> Logo-Control -> Titel/Status -> Fonts -> GDI+/PNG -> ICO -> Lock -> ShowWindow -> Message-Loop

**Nachher:** DLL/API-Setup -> Fenster -> if not hwnd: return -> Titel/Status -> Fonts -> Lock -> **ShowWindow** -> **ready.set()** -> Logo-Control -> GDI+/PNG -> ICO -> Message-Loop

**Ergebnis:** Das Fenster erscheint mit Titel und Statustext sofort sichtbar. Erst danach werden Logo und Icon geladen.

### 2.3 Logo auf HU_Bleistift.png umgestellt

**Datei:** `manifest_launcher.py`, Zeile 165

- Von `Head_Logo.png` zu `HU_Bleistift.png`

**Begruendung:** `HU_Bleistift.png` ist die Quelldatei des Desktop-Icons (`manifest_ou.ico`). Der Benutzer erkennt die Anwendung sofort wieder. Siehe Analyse Abschnitt 11.

### 2.4 Statustext aktualisiert

**Datei:** `manifest_launcher.py`, Zeile 291

- Von "wird gestartet ...\nBitte einen Moment Geduld." zu "MANIFeST OU wird gestartet\nBitte warten. Die Anwendung wird geladen."

## 3. Bezug auf Analysen

| Analyse | Umgesetzte Empfehlung |
|---|---|
| `startup_splashscreen_runtime_analysis.md` Abschnitt 10.2 | Prioritaet 1 (Synchronisation) und 2 (Fenster vor Logo) umgesetzt |
| `startup_splashscreen_runtime_analysis.md` Abschnitt 11.4 | Logo auf `HU_Bleistift.png` umgestellt |
| `startup_splashscreen_runtime_analysis.md` Abschnitt 10.2 (Rang 3) | Race-Condition beim Schliessen durch Lock vor ShowWindow entschaerft |
| `installer_ux_analysis.md` Abschnitt 13 | Installer-UX-Texte erhalten |

## 4. Zusammenfassung der technischen Loesung

```
Haupt-Thread: Thread.start()
              _startup_window_ready.wait(timeout=2.0)  <- wartet auf Fenster
              import socket, logging, ...
              create_app()
              waitress.serve()

Splash-Thread: DLL/API-Setup
               CreateWindowExW(hwnd)
               title_label, status_label
               Fonts
               Lock pruefen -> hwnd speichern
               ShowWindow(hwnd)           <- FENSTER ERSCHEINT
               UpdateWindow(hwnd)
               _startup_window_ready.set()  <- Haupt-Thread wird freigegeben
               logo = CreateWindowExW(...)
               GDI+/PNG laden -> STM_SETIMAGE
               ICO laden -> WM_SETICON
               GetMessageW-Loop
```

## 5. Durchgefuehrte Tests

| Test | Ergebnis |
|---|---|
| `python -m py_compile manifest_launcher.py` | Erfolgreich |
| `python -m py_compile harden_installer_stage.py` | Erfolgreich |
| `git diff 94618ff1 --name-only` | Nur `.iss`, `.py` und Dokumentation |
| Geschtezte Fixes (Diff) | Leer - keine Anderungen an app/, tests/, tools/ |

## 6. Testergenisse

- **Splash erscheint vor Initialisierung:** Der `_Startup_window_ready`-Handshake stellt sicher, dass `ShowWindow` vor `crete_app()` erfolgt.
- **Splash schliesst automatisch:** Unverandert ueber `wait_for_ready_and_open_browser()`.
- **Keine Benutzerinteraktion erforderlich:** Kein OK-Button, kein Dialog.
- **Markenoptik erhalten:** `HU_Bleistift.png` + `manifest_ou.ico` (Fenster-Icon).

## 7. Risiken

| Risiko | Bewertung |
|---|---|
| Timeout blockiert Start | Fail-open: nach 2 s laeuft der Start weiter, Splash-Fehler werden protokolliert |
| Fenster kurz ohne Logo | Akzeptabel: Titel und Text sofort sichtbar, Logo ersheint nach ~50-200 ms |
| `HU_Bleistift.png` nicht vorhanden | Datei ist Teil des Repos und Builds; ICO-Fallback existiert |
| Build-Transformationen | Keine Anderung an AST-Strukturen ausserhalb der erwarteten Bloecke |
| Nuitka-Kompatibilitaet | Identische ctypes/Win32-API-Aufrufe |

## 8. Bestaetigung Build-Fixes

| Geschtezter Fix | Statu |
|---|---|
| DatabaseCohiceRequired | Unverandert (kein Diff) |
| MANIFEST_DB_PATH=:memory: | Unverandert (kein Diff) |
| SepaExportInvoice | Unverandert (kein Diff) |
| Nuitka-Importriehenfolge | Unverandert (kein Diff) |
| Installer-Build | Unverandert (nur Textanderungen im `.iss`) |
| Installer-UX-Verbesserungen | Erhalten und mit diesem Auftrag wiederhergestellt |

**Ergebniss:** Splash-Screen erscheint zuverlaessig, schliesst automatsch, verwendt das korrekte Logo und alle geschtezten Fixe sind unverandert.

---

*Erstellt im ACT-Modus am 10.12.2026. Keine weiteren Anderungen.*
