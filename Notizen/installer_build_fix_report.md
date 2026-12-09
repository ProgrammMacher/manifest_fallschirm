# Abschlussbericht: Installer-Build-Blocker

**Datum:** 09.12.2026  
**Projekt:** `C:\manifest_fallschirm`  
**Ziel:** Beseitigung von `DatabaseChoiceRequired` und dem SQLAlchemy-Mappingfehler `SepaExportInvoice`.

## 1. Tatsächliche Ursache Fehler 1 – `DatabaseChoiceRequired`

`tools/verify_nuitka_load_regressions.py` ruft in `test_save_height_and_status_match_hardened_bytecode` `create_app()` auf, weil dieser Regressionstest neben dem Vergleich der Load-Regeln auch das Speichern einer Load über den Flask-Endpunkt testet. Dazu werden `Load`, `Aircraft`, `Flugplatz` und `Person` in der App-Sitzung verwendet.

Der Test setzte bisher einen noch nicht existierenden Dateipfad als `MANIFEST_DB_PATH`. `app.create_app()` leitete diesen Pfad an `select_database_path()` weiter. Die Auswahlfunktion suchte trotz des expliziten Pfades zusätzliche Kandidaten, insbesondere unter `PROGRAMDATA`, Projekt- und Program-Files-Verzeichnissen. Wenn der explizite Zielpfad noch nicht existierte, führten vorhandene Alternativen zu `DatabaseChoiceRequired`. Damit wirkten installierte Kundendatenbanken versehentlich auf einen Build-Regressionstest ein.

Die Korrektur ist für diesen Testpfad ausdrücklich `MANIFEST_DB_PATH=:memory:`. `select_database_path()` behandelt diesen Wert nun vor jeder Kandidatensuche als direkte Anweisung, ausschließlich SQLite-In-Memory zu verwenden. Der Test startet dadurch weiterhin die echte App und kann deren Schema und Requests testen, erstellt aber keine persistente Datenbank und untersucht keine vorhandenen Systemdatenbanken. Das reguläre Auswahlverhalten für normale persistente Laufzeitpfade bleibt unverändert.

## 2. Tatsächliche Ursache Fehler 2 – `SepaExportInvoice`

`SepaExportInvoice` ist in `app/models/sepa_export.py` definiert und wird als Nuitka-Modul (`app.models.sepa_export`) kompiliert. Die Beziehung `Invoice.sepa_exports` in `app/models/invoice.py` benennt diese Klasse als SQLAlchemy-Stringbeziehung.

Die Modellimporte in `create_app()` luden bisher `Invoice` vor `SepaExportInvoice`. SQLAlchemy löst solche Stringziele nicht zwingend bei der Klassendefinition auf; die Auflösung erfolgt bei Mapper-Konfiguration. Die Reihenfolge war damit fragil, insbesondere beim Import- und Mapper-Setup der Regression.

Die Korrektur lädt `SepaExport` und `SepaExportInvoice` in `create_app()` vor `Invoice`. Außerdem wurde `app.models.sepa_export` in der Nuitka-Modulliste vor `app.models.invoice` platziert. Die Modellregistrierung in `app/models/__init__.py` wurde bewusst nicht verändert, da sie aktuell absichtlich minimal gehalten ist und der Fehler mit der gezielten Importreihenfolge behoben wird. Es wurde kein zirkulärer Modellimport festgestellt.

## 3. Geänderte Dateien

- `C:\manifest_fallschirm\app\helpers\upgrade_review.py`
  - `:memory:` wird vor der Kandidatensuche zurückgegeben.
- `C:\manifest_fallschirm\app\__init__.py`
  - SEPA-Exportmodelle werden vor `Invoice` importiert.
- `C:\manifest_fallschirm\tools\verify_nuitka_load_regressions.py`
  - Regressionstest verwendet `MANIFEST_DB_PATH=:memory:`.
- `C:\manifest_fallschirm\tools\harden_installer_stage.py`
  - Nuitka-Reihenfolge: `app.models.sepa_export` vor `app.models.invoice`.
- `C:\manifest_fallschirm\tests\test_upgrade_review.py`
  - Test ergänzt, der sicherstellt, dass `:memory:` keine Datenbankkandidatensuche auslöst.

## 4. Durchgeführte Änderungen

Die Änderungen sind auf die beiden Build-Blocker beschränkt. Es wurden keine Architekturänderungen an der persistenten Datenbankauswahl, keine Refactorings der Modellpakete und keine Datenbankmigrationen vorgenommen.

Die zuvor versehentlich von einem Plan-Modus-Aktionsfehler angelegte Datei `Notizen/installer_build_failure_analysis.md` enthielt nur den Text `test`; sie wurde entfernt. Der vollständige Bericht liegt ausschließlich in der hier angeforderten Datei.

## 5. Durchgeführte Tests und Ergebnisse

| Prüfung | Ergebnis |
|---|---|
| `python -m pytest tests/test_upgrade_review.py -q` | **14 passed** (14 Deprecation-Warnungen aus bestehenden Flask-/SQLAlchemy-Schnittstellen) |
| Mapperprüfung mit isoliertem `MANIFEST_DB_PATH=:memory:` | **Erfolgreich**; `SepaExportInvoice` ist registriert und `configure_mappers()` läuft durch |
| Nuitka-Importprüfung `check_imports()` im vorhandenen Staging | **Erfolgreich**; alle Module der Native-Liste, einschließlich SEPA-Export, Invoice und Load-Route, importiert |
| `verify_nuitka_load_regressions.py` im vorhandenen Native-Staging | **3 passed** |
| Vollständiger Nuitka-/Offline-Installer-Build | **Erfolgreich abgeschlossen**; Inno Setup erzeugte `C:\manifest_fallschirm\build\installer\manifest_ou_1_3.exe` (zuletzt geprüft: 09.12.2026, 14:56; 113.203.055 Bytes) |
| Direkter Einstieg über `tools\Installer bauen.bat` | **Erfolgreich abgeschlossen**; erneuter Build erzeugte `C:\manifest_fallschirm\build\installer\manifest_ou_1_3.exe` (09.12.2026, 15:19; 113.209.185 Bytes) |
| `git diff --check` | **Erfolgreich**, keine Whitespace-/Patchfehler |

Der erste direkte manuelle Aufruf des PowerShell-Buildskripts brach vor dem Build ab, da die aktuelle PowerShell-Umgebung `MANIFEST_NUITKA_PYTHON` nicht gesetzt hatte. Danach lief der Build mit der vorhandenen Python-3.14-/Nuitka-4.2-/Zig-Toolchain vollständig durch. Zusätzlich wurde `C:\manifest_fallschirm\tools\Installer bauen.bat` selbst erfolgreich ausgeführt; es konfigurierte die Toolchain wie vorgesehen und erstellte den Installer erneut.

Der native Regressionstest direkt aus dem Projektverzeichnis ist erwartungsgemäß nicht lauffähig, weil dort keine `app/routes/load.cp314-win_amd64.pyd` liegt. Im Build-Staging war das kompilierte Modul vorhanden; der Test lief dort mit dem Staging als Arbeitsverzeichnis und bestand.

## 6. Verbleibende Risiken

- `:memory:` ist flüchtig. Der Regressionstest prüft damit das App-/ORM-/Requestverhalten, nicht Persistenz über Prozessneustarts hinweg. Für diesen Regressionstest ist Persistenz nicht erforderlich.
- Der vollständige Build bestätigt den getesteten Stand auf diesem Entwicklerrechner. Andere Rechner benötigen weiterhin eine kompatible Python-3.14-/Nuitka-4.2-Toolchain samt konfiguriertem Compiler.
- Bestehende Deprecation-Warnungen von Flask-Session, Flask-Migrate/SQLAlchemy und älteren Query-APIs bleiben unberührt und waren nicht buildblockierend.
- Die normale Datenbankauswahl für produktive persistente Datenbankpfade sucht weiterhin nach vorhandenen Datenbanken und kann bei Mehrdeutigkeit eine ausdrückliche Auswahl verlangen. Build-/Regressionstests umgehen diese Laufzeitfunktion gezielt, indem sie SQLite `:memory:` fest vorgeben.

## 7. Datenbank-Isolation / Bestätigung

- `C:\manifest_fallschirm\data\manifest.db` wurde für diese Korrektur und die Regressionstests nicht als Datenbank geöffnet oder verwendet. Änderungen betrafen nur Code und temporäre Build-/Testartefakte.
- `C:\ProgramData\ManifestFallschirm` wurde nicht als Datenbank geöffnet oder verwendet. Sein Vorhandensein beeinflusste weder den isolierten Regressionstest noch den erfolgreichen Build.
- Der Regressionstest erzwingt `:memory:` und überspringt dadurch die Suche nach installierten Datenbanken.
- Das Installer-Staging wurde im Build durch die vorhandenen Stage-Sicherheitsprüfungen verifiziert; Datenbankdateien (`.db`, `.sqlite`, `.sqlite3`) sind dort verbotene Inhalte. Die Entwicklerdatenbank ist kein Installer-Eingang und wurde nicht übernommen.
- Der Installer erzeugt seine eigene Laufzeitdatenbank über die vorhandene Neuinstallations-/Seed-Funktion. Eine Übernahme von Personen, Rechnungen, SEPA-Daten, Mitgliedsbeiträgen, Loads oder anderen Entwicklungsdaten war nicht Teil des Builds.

**Ergebnis:** Beide identifizierten Blocker sind behoben. Der vollständige Offline-Installer-Build wurde erfolgreich erstellt, ohne die Entwicklungsdatenbank oder ProgramData-Datenbanken zu verwenden.