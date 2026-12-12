# HTA-Splash-Migration: Abschlussbericht

**Datum:** 12.12.2026
**Basis:** Branch `nuitka-installer-hardening`, Commit `e27a4aa1` + Arbeitsbaum-Aenderungen
**Ziel:** Ersatz der Win32-Splash-Loesung durch eine HTA-Startmeldung (`mshta.exe`, `splash.hta`, Signaldatei in `%TEMP%`)

## 1. Geaenderte Dateien

| Datei | Aenderung |
|---|---|
| `manifest_launcher.py` | Win32-Splash vollstaendig entfernt (310 Zeilen). Neu: `_signal_splash_close()` (18 Zeilen) schreibt die Signaldatei aus `MANIFEST_SPLASH_SIGNAL`. 4 Aufrufstellen umgestellt (`wait_for_ready_and_open_browser` Erfolg/Timeout, Startfehler, "Server laeuft bereits"). `_show_native_error()` unveraendert erhalten. |
| `start_manifest_prod.vbs` | Neu: `Sub LaunchSplash()` und `Function NewSplashToken()`. Startet `mshta.exe "<scriptDir>\splash.hta"` **vor** dem Launcher, setzt `MANIFEST_SPLASH_TOKEN` und `MANIFEST_SPLASH_SIGNAL` (Pfad in `%TEMP%`). `Randomize` fuer eindeutige Start-Token. Launcher-Aufrufzeile unveraendert (wird von `native_vbs()` weiterhin exakt ersetzt). |
| `tools/build_offline_compiled_installer_zip.ps1` | `splash.hta` in `$includeFiles` (Auslieferung im compiled ZIP). |
| `tools/build_inno_offline_setup.ps1` | `splash.hta` in der Pflichtdateiliste von `Assert-InstallerStageSafe` (Build bricht ab, wenn die Startmeldung fehlt). |
| `tools/harden_installer_stage.py` | `splash.hta` in der Root-Allowlist des Installer-Stagings + Integritaetspruefung gegen die Projektdatei. |
| `tests/test_neutral_offline_install.py` | Win32-Splash-Tests (Fenster-, Thread- und `_close_startup_notice`-Tests) durch HTA-/Signaltests ersetzt. |
| `tests/test_installer_build_integration.py` | Test-Fixture liefert `splash.hta` mit (Staging-Pflichtdatei). |

**Diff-Umfang:** 7 Dateien, +127 / -373 Zeilen (`manifest_launcher.py` +18/-310, `start_manifest_prod.vbs` +50/-1).

## 2. Neue Dateien

| Datei | Zweck |
|---|---|
| `splash.hta` | Startmeldung (HTA). Markenoptik (`#d60000`), `HU_Bleistift.png`, Anwendungsname, "MANIFeST OU wird gestartet", "Bitte warten. Die Anwendung wird geladen.", 600x320 px, zentriert, ohne Sysmenu/Minimieren/Maximieren/Kontextmenu, `singleinstance="yes"`. |
| `tests/test_hta_splash.py` | 8 Tests: Branding/Texte, Fenstereigenschaften, 4-s-Minimum/40-s-Fallback, Signaldatei-Logik, gemeinsame Umgebungsvariable, VBS-Reihenfolge, native VBS-Transformation, Auslieferung ueber den Build. |
| `Notizen/hta_splash_startmessung.ps1` | Reproduzierbares Messwerkzeug fuer den realen Startpfad (Fensterzeitpunkt, Anzahl Startmeldungen, Port/Health, Schliessen, neue Prozesse). |
| `Notizen/hta_splash_referenz.png` | Referenzaufnahme der fertigen Startmeldung (600x320 px, Fensterinhalt). |
| `Notizen/hta_splash_migration_report.md` | Dieser Bericht. |

## 3. Technischer Ablauf

1. Desktop-/Startmenue-Verknuepfung startet `start_manifest_prod.vbs` (Arbeitsbaum: `pythonw.exe` + Launcher, installiert: `manifest_launcher.exe`).
2. Die VBS prueft Runtime/Secrets, erzeugt ein eindeutiges Token, legt den Signalpfad `%TEMP%\manifest_ou_splash_<token>.ready` fest, setzt die Umgebungsvariablen und startet `mshta.exe` mit `splash.hta` (nicht blockierend).
3. Die HTA zentriert sich (600x320), zeigt Logo/Texte, haelt sich in den ersten 5 s im Vordergrund und pollt alle 100 ms die Signaldatei.
4. Die VBS startet danach den Launcher. Sobald `/pwa/health` erfolgreich ist (oder der Port bereits belegt ist, oder ein Startfehler auftritt), schreibt der Launcher die Signaldatei.
5. Die HTA schliesst sich, sobald sie mindestens 4 s sichtbar war **und** das Signal vorliegt; spaetestens nach 40 s (Fallback). Beim Schliessen loescht sie ihre Signaldatei.
6. Fehlerdialoge (`_show_native_error`, Datenbankauswahl, Migrationshinweis) bleiben unveraendert.

## 4. Entfernte Alt-Komponenten

Aus `manifest_launcher.py` entfernt:

- Globals: `_startup_notice_closed`, `_startup_notice_lock`, `_startup_notice_hwnd`, `_startup_notice_thread_id`, `_startup_window_ready`
- `def _show_native_notice(...)` (kompletter Win32-Aufbau: `CreateWindowExW`, `STATIC`-Labels, `CreateFontW`, GDI+/GDI32-Logo-Rendering, `LoadImageW`, `ShowWindow`, `GetMessageW`/`DispatchMessageW`, `splash_error.log`-Diagnose)
- `def _close_startup_notice()` (`PostMessageW`/`PostThreadMessageW`)
- Start-Thread + `_startup_window_ready.wait(timeout=2.0)` im `__main__`-Block vor den schweren Imports

Erhalten (ausdruecklich nicht geaendert): `_show_native_error()` (MessageBoxW), Readiness-Timeout-Dialog, App-Startfehler-Dialog, Migrationshinweis, Datenbankauswahl, Installer-UX, DB-/Lizenz-/Flask-/Waitress-Logik.

Ebenfalls entfernt: die zugehoerigen Tests `test_startup_notice_stays_open_until_closed_programmatically` und `test_close_startup_notice_before_window_exists_is_safe_and_prevents_window` (testeten die entfernte Win32-API) sowie `_load_launcher_notice_helpers`.

## 5. Testergebnisse

### 5.1 Automatisierte Tests

| Lauf | Ergebnis |
|---|---|
| `pytest tests/test_hta_splash.py tests/test_neutral_offline_install.py tests/test_installer_hardening.py` | **53 passed** |
| `pytest tests/test_hta_splash.py tests/test_neutral_offline_install.py` (Wiederholung nach Abschluss) | **29 passed** |
| Gesamte getrackte Testsuite (`git ls-files tests`, ohne `migration_cases`) + `test_hta_splash.py` | **783 passed**, 6 failed, 12 errors |

Die 18 nicht bestandenen Punkte sind **nicht** durch diese Aenderung verursacht und als vorbestehend eingeordnet:

| Betroffene Tests | Ursache | Bezug zur Aenderung |
|---|---|---|
| `test_upgrade_schema_contract.py` (5x), `test_migrations_sourceless.py` (1x) | Alembic-Modell-/Schema-Abweichung bei `modify_default` von `DATETIME`-Spalten (DB-Migrationsthema) | keine; Module referenzieren weder Launcher noch VBS/HTA |
| `test_fresh_install_routes.py` (4x, Fixture-Fehler) | lokale Mehrfach-Datenbanken (`C:\manifest_fallschirm\data\manifest.db` und `C:\ProgramData\ManifestFallschirm\data\manifest.db`) loesen `DatabaseChoiceRequired` aus | keine; reine Umgebungsbedingung des Arbeitsrechners |
| `test_installer_secret_setup.py` (8x, Fixture-Fehler) | `ISCC.exe` bricht beim Kompilieren des test-eigenen `.iss` mit Exit-Code 2 ab (die Fixture injiziert Pascal-Code in `[Code]`) | keine; `.iss` wurde nicht geaendert |

Zusatzhinweis: `pytest tests` ueber das gesamte Verzeichnis bricht die Sammlung ab, weil die (nicht getrackte) Datei `tests/test_integration.py` beim Import `sys.exit(1)` aufruft. Ebenfalls vorbestehend; die getrackte Suite wurde deshalb gezielt aufgerufen.

`tools/test_nuitka_installer.py::test_native_inno_build_and_failed_rebuild_preserves_installer` schlaegt fehl (2x). Nachweis der Vorbestehens: mit `git stash` der Build-/Fixture-Aenderungen (also ohne diese Migration) schlaegt derselbe Test identisch fehl. Der Test ist nicht Teil der CI.

### 5.2 HTA-Einzeltests (mshta.exe direkt, finale Konfiguration)

| Szenario | Fenster sichtbar nach | Signal | Fenster geschlossen nach | Sichtbar |
|---|---:|---:|---:|---:|
| Signal nach 0,9 s | 174 ms | 1029 ms | 4387 ms | 4213 ms |
| Signal nach 1,2 s | 168 ms | 1232 ms | 4376 ms | 4208 ms |
| Signal nach 1,2 s (Referenzaufnahme) | 173 ms | 1234 ms | 4355 ms | 4182 ms |
| Signal nach 6,0 s | 208 ms | 6023 ms | 6182 ms | 5974 ms |
| **kein Signal (Fallback, 40 s)** | 117 ms | - | **40217 ms** | 40100 ms |

- Fenstergeometrie: 600x320 px (bei 200 % Monitor-Skalierung als 300x160 DIP gemessen), zentriert, Fenstertitel "MANIFeST OU".
- Einzelinstanz: zwei `mshta.exe`-Starts im Abstand von 150 ms -> der zweite Prozess beendet sich sofort, es bleibt **ein** Fenster.
- Signaldatei wird beim Schliessen entfernt (`signalFileRemaining=False`).
- Fallback-Messung vor der Timeout-Anpassung (`MAX_VISIBLE_MS = 15000`): 203 ms / 15466 ms / 15263 ms; aktuelle Messungen siehe Abschnitt 9.


### 5.3 End-to-End ueber den realen Startpfad (`wscript.exe start_manifest_prod.vbs`)

Messung mit `Notizen/hta_splash_startmessung.ps1` (Startzeitpunkt vor dem Start von `wscript.exe`; `MANIFEST_DB_PATH=:memory:`, damit auf dem Entwicklungsrechner keine Datenbankauswahl erscheint).

| Szenario | Startmeldung sichtbar | Server-Port offen | `/pwa/health` | Startmeldung geschlossen | Sichtdauer | Startmeldungen gleichzeitig |
|---|---:|---:|---|---:|---:|---:|
| Erster Start (Server aus) | **347 ms** | 3072 ms | ok | 4506 ms | 4159 ms | 1 (max. 1) |
| Erster Start (Wiederholung) | **381 ms** | 3257 ms | ok | 4681 ms | 4300 ms | 1 (max. 1) |
| Zweiter Start (Server laeuft) | **379 ms** | 13 ms | ok | 4517 ms | 4138 ms | 1 (max. 1) |

Zusatzbefunde:

- Distinkte Fensterhandles der Startmeldung: **1** pro Start; nie zwei gleichzeitig sichtbar.
- Fenster des Launcher-Prozesses (`pythonw.exe`) waehrend des Starts: **keine** (`LAUNCHER_WINDOWS` leer) -> kein zweites Splash-Fenster.
- Browser: danach vorhandenes Fenster `Manifest - Startseite - Mozilla Firefox`; kein neuer Browserprozess, weil Firefox bereits lief (Tab wurde in der laufenden Instanz geoeffnet).
- Zweiter Start: kein neuer Launcher-Prozess bleibt zurueck (Port belegt -> Browser oeffnen -> Ende), Startmeldung erscheint trotzdem und schliesst nach dem 4-s-Minimum.
- Reale Fallback-Beobachtung: Beim Start im Arbeitsbaum mit mehreren Datenbanken blockierte der modale Dialog "MANIFeST OU - Datenbankauswahl" die Initialisierung; die Startmeldung schloss sich nach dem damaligen 15-s-Fallback selbst (aktuell gilt 40 s, siehe Abschnitt 9).

### 5.4 Pflicht-Testmatrix (Status)

| Test | Status | Bemerkung |
|---|---|---|
| 1. Neuinstallation | **nicht ausgefuehrt** | Kein neuer Installer-Build/Installation in dieser Umgebung (Nuitka-Kompilierung + Inno-Build + Installation haette die vorhandene Kundeninstallation ersetzt). Auslieferung von `splash.hta` ist ueber ZIP-Builder, Staging-Pflichtpruefung und Tests abgesichert. |
| 2. Upgrade | **nicht ausgefuehrt** | Wie 1. Die alte Win32-Komponente war Bestandteil der Launcher-EXE und wird durch das Update ersetzt; `splash.hta` wird neu mitinstalliert (keine Altdateien zu entfernen). |
| 3. Rechnerneustart | **nicht ausgefuehrt** | Ein Neustart des Arbeitsrechners wurde nicht vorgenommen. Der HTA-Pfad ist netzwerk- und DB-unabhaengig; ein kalter Erststart nach Reboot ist der einzige nicht gemessene Fall (siehe Restrisiken). |
| 4. Erster Start | **ausgefuehrt** | 2 Laeufe, siehe 5.3 |
| 5. Zweiter Start | **ausgefuehrt** | 1 Lauf, siehe 5.3 |
| 6. Start ueber Desktop / Startmenue / installierten VBS-Pfad | **teilweise ausgefuehrt** | Aufruf ueber `wscript.exe C:\manifest_fallschirm\start_manifest_prod.vbs` - exakt die Datei, die Desktop- und Startmenue-Verknuepfungen starten. Die installierte Verkaufs-EXE (`C:\Program Files\MANIFeST OU\manifest_launcher.exe`) wurde nicht neu gebaut; getestet wurde dieselbe Launcher-Quelle mit der transformierten (nativen) VBS. |

**Nicht nachgewiesen (offen):** echter Neuinstallations-/Upgrade-Lauf und Erststart direkt nach Windows-Neustart auf Zielhardware.

## 6. Gemessene Startzeiten (Zusammenfassung)

| Strecke | Messwert |
|---|---|
| mshta.exe Start -> sichtbares HTA-Fenster | 168-208 ms |
| PowerShell `Start-Process` -> sichtbares HTA-Fenster (inkl. Prozessstart-Overhead) | 156-208 ms |
| `wscript.exe`-Start -> erstes VBS-Statement | 66 ms |
| VBS-Startpruefungen + Umgebungsvariablen | ~44 ms |
| `WScript.Shell.Run` (CreateProcess mshta) | 163 ms |
| mshta CreateProcess -> Fenster sichtbar | ~158 ms |
| **VBS-Aufruf (Doppelklick-Ersatz) -> sichtbare Startmeldung** | **347-381 ms** |
| Startmeldung sichtbar (Minimum) | 4,14-4,30 s |
| Fallback-Schliessung ohne Signal | 40,08-40,10 s (vor der Anpassung 15,27 s, siehe Abschnitt 9) |
| Erster Start: VBS -> Server bereit | ~3,1-3,3 s |
| Erster Start: VBS -> Browseraufruf | ~3,1-3,3 s (unmittelbar nach Health-Check) |


## 7. Bestaetigung der fachlichen Anforderungen

| Anforderung | Erfuellung | Nachweis |
|---|---|---|
| Rueckmeldung innerhalb maximal 0,5 s nach Doppelklick | **erfuellt** | Startmeldung sichtbar 347-381 ms nach VBS-Aufruf (5.3); HTA selbst 168-208 ms nach `mshta.exe`-Start (5.2) |
| Eindeutig erkennbar, dass MANIFeST OU startet | **erfuellt** | Fenster "MANIFeST OU" mit `HU_Bleistift.png`, Anwendungsname, Markenrot und Text "MANIFeST OU wird gestartet" (Referenzaufnahme `Notizen/hta_splash_referenz.png`) |
| Mindestens 4 s Zeit zum Lesen | **erfuellt** | Sichtdauer 4,14-4,30 s im E2E; 4,18-4,21 s im HTA-Einzeltest |
| Keine Benutzeraktion erforderlich | **erfuellt** | keine Schaltflaechen/Eingabefelder, kein Menue, kein Modaldialog; reine Anzeige mit Fortschrittsbalken |
| Meldung schliesst automatisch, sobald die Anwendung bereit ist | **erfuellt** | Launcher schreibt Signaldatei nach erfolgreichem Health-Check (E2E: Port/Health 3,07-3,26 s, Fenster zu 4,52-4,68 s) |
| Fenster zentriert, ohne Menue, ohne Schaltflaechen, professionell | **erfuellt** | `sysmenu="no"`, `scroll="no"`, `maximizebutton="no"`, `minimizebutton="no"`, `contextmenu="no"`, zentriert per `resizeTo`/`moveTo`, 600x320 px |
| HTA mindestens 4 s sichtbar, danach auf Schliesssignal warten | **erfuellt** | `MIN_VISIBLE_MS = 4000`; Signal nach 0,9 s/1,2 s fuehrt erst nach 4,18-4,21 s zum Schliessen |
| Fallback: automatisches Schliessen nach 40 s | **erfuellt** | Ohne Signal 40,08-40,10 s (Abschnitt 9); reale Fallback-Beobachtung bei blockierender Datenbankauswahl |
| Win32-Splash-Code, Globals, Timer-/Threadlogik entfernt | **erfuellt** | Abschnitt 4; Test `test_manifest_launcher_uses_hta_splash_instead_of_native_window` (kein `CreateWindowExW`, kein `_startup_notice`, kein `_show_native_notice`) |
| Fehlerdialoge behalten, insbesondere `_show_native_error()` | **erfuellt** | `_show_native_error()` unveraendert; Timeout-, App-Start- und Migrationsdialoge unveraendert; alle 4 Signalaufrufe erfolgen **vor** dem jeweiligen Dialog |
| Installer-UX, Datenbanklogik, Flask, Waitress, Lizenzlogik unveraendert | **erfuellt** | `git diff --stat`: keine Aenderung an `.iss`, `app/`, Lizenz-/DB-Modulen; Build-Dateien nur um `splash.hta` ergaenzt |

## 8. Restrisiken und Hinweise

1. **Kalter Erststart nach Windows-Neustart** nicht gemessen. `mshta.exe` wird beim ersten Aufruf durch Virenscanner geprueft; das kann den 0,5-s-Wert auf einzelnen Rechnern ueberschreiten. Die Meldung erscheint in jedem Fall, der 40-s-Fallback verhindert ein dauerhaftes Startfenster.
2. **Installierte EXE** wurde nicht neu gebaut: Der getestete Startpfad nutzt dieselbe Launcher-Quelle (`manifest_launcher.py`) und dieselbe VBS-Transformation (`native_vbs`) wie der Installations-Build. Der Nachweis auf Zielhardware (Neuinstallation/Upgrade/Neustart) steht aus.
3. **Signaldatei-Reste:** Wird der Server erst nach dem 40-s-Fallback bereit, schreibt der Launcher die Signaldatei in `%TEMP%`, ohne dass die HTA sie noch liest. Die Dateien sind pro Start eindeutig benannt (`manifest_ou_splash_<token>.ready`), stoeren nicht und werden von Windows-Temp-Bereinigungen erfasst.
4. **Einzelinstanz:** `singleinstance="yes"` verhindert ein zweites Fenster. Bleibt eine HTA durch einen Script-Fehler haengen, zeigt ein neuer Start keine Startmeldung, bis die alte Instanz beendet ist (Edge Case; HTA laeuft ohne externe Abhaengigkeiten).
5. **IE7-Rendering:** `mshta.exe` rendert im IE7-Modus. Das Layout ist deshalb ohne Flexbox/Animationen umgesetzt (Tabelle, absolute Positionierung, JS-Fortschrittsbalken); die Darstellung wurde per Fensteraufnahme geprueft.
6. **Doppelstart kurz nacheinander:** Der zweite Launcher laeuft in das bereits belegte Port und beendet sich; die Startmeldung des ersten Starts bleibt bis zum Ready-Signal sichtbar. Unveraendertes Verhalten gegenueber vorher.

**Abschluss:** Die fachlichen Anforderungen an die Start-Rueckmeldung sind mit der HTA-Loesung erfuellt und messtechnisch belegt; die Win32-Splash-Loesung ist vollstaendig entfernt. Nach Erstellung dieses Berichts wurden keine weiteren Aenderungen vorgenommen.


## 9. Anpassung: Fallback-Timeout 15 s -> 40 s

**Datum:** 12.12.2026
**Anlass:** Bei Erstinstallation und einzelnen Kaltstarts reichte die maximale Sichtbarkeit von 15 s nicht immer aus.

### 9.1 Umfang der Aenderung

| Datei | Aenderung |
|---|---|
| `splash.hta` | `MAX_VISIBLE_MS` von `15000` auf `40000` (einzige funktionale Aenderung) |
| `start_manifest_prod.vbs` | nur Kommentar: "spaetestens 40 s" statt "spaetestens 15 s" |
| `tests/test_hta_splash.py` | Assertion `MAX_VISIBLE_MS = 40000`; Testname `..._forty_second_fallback` |
| `Notizen/hta_splash_migration_report.md` | dieser Abschnitt + Aktualisierung der 15-s-Angaben |

**Nicht geaendert:** Layout, Design, Farben, Logo, Texte, `MIN_VISIBLE_MS = 4000`, Signaldatei-Mechanismus, Browserstart, Installer, Buildprozess, Datenbanklogik, Flask, Waitress. Die Schliesslogik ist unveraendert: `poll()` prueft weiterhin zuerst die Mindestanzeige und schliesst bei Signal oder nach `MAX_VISIBLE_MS`.

### 9.2 Durchgefuehrte Tests

| # | Test | Vorgehen | Ergebnis |
|---|---|---|---|
| 1 | Normaler Start | `wscript.exe start_manifest_prod.vbs` (`Notizen/hta_splash_startmessung.ps1 -ShutdownApp`, `MANIFEST_DB_PATH=:memory:`) | Startmeldung 212 ms; Server-Port 1645 ms; `/pwa/health` ok; Startmeldung zu 4324 ms (sichtbar 4112 ms); 1 Fenster; Firefox gestartet; Server sauber beendet |
| 2 | Start nach Rechnerneustart | **nicht ausgefuehrt** | Neustart des Arbeitsrechners wurde nicht vorgenommen (Begruendung in 9.4) |
| 3 | Erststart nach Installation | **nicht ausgefuehrt** | Kein Neu-Build/Installation (unveraendert zu Abschnitt 5.4) |
| 4a | Simulierter Fall ohne Schliesssignal | `mshta.exe splash.hta` ohne Signaldatei | sichtbar 102 ms, geschlossen 40182 ms (sichtbar 40080 ms) |
| 4b | Wiederholung ohne Schliesssignal | wie 4a | sichtbar 117 ms, geschlossen 40217 ms (sichtbar 40100 ms) |
| 4c | Kontrolle Schliesssignal (Regression 4 s) | `mshta.exe` + Signal nach 1,2 s | sichtbar 110 ms, geschlossen 4177 ms (sichtbar 4067 ms) |

Automatisierte Tests: `pytest tests/test_hta_splash.py tests/test_neutral_offline_install.py tests/test_installer_hardening.py` -> **53 passed** (Assertion jetzt `MAX_VISIBLE_MS = 40000`).

### 9.3 Messergebnisse und Bewertung

| Pruefpunkt | Erwartung | Messwert | Bewertung |
|---|---|---|---|
| HTA erscheint < 0,5 s | < 500 ms | 102-212 ms | erfuellt |
| Mindestanzeigezeit | >= 4 s | 4,07-4,11 s | erfuellt |
| Schliessen beim Browserstart | nach min. 4 s, sofort | 4177-4324 ms | erfuellt (unveraendert) |
| Fallback ohne Schliesssignal | spaetestens 40 s | 40,18-40,22 s | erfuellt (vorher 15,27 s) |
| Kein zweites Startfenster | 1 Fenster | 1 (max. 1) | erfuellt |

**Fazit:** Das normale Verhalten (Erscheinen < 0,5 s, Mindestanzeige 4 s, Schliessen beim Browserstart) ist unveraendert; ausschliesslich der Fallback-Timeout wurde von 15 s auf 40 s angehoben.

### 9.4 Hinweis zu den nicht ausgefuehrten Tests 2 und 3

Beide setzen einen realen Reboot bzw. eine Neuinstallation voraus (Nuitka-/Inno-Build + Installation ueber die vorhandene Kundeninstallation). Sie wurden nicht ausgefuehrt. Die HTA-Logik ist von Boot- und Installationsvorgaengen unabhaengig; der 40-s-Fallback ist genau fuer den kalten Start dimensioniert, bei dem das Schliesssignal erst spaet eintrifft (oder ausbleibt).

Nach Erstellung dieses Abschnitts wurden keine weiteren Aenderungen vorgenommen.

