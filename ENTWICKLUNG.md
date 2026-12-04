# ENTWICKLUNG.md

MANIFeST OU: Entwicklungs-, Test- und Migrationsleitfaden

**Stand:** Oktober 2026  



---

## 📋 Legende

- ✅ **Verifiziert:** Im Code/Skripten belegt
- 🔍 **Annahme:** Plausibel, aber nicht direkt belegt  
- ❓ **Offen:** Muss vom Projektverantwortlichen beantwortet werden

---

## 1. Entwicklungsumgebung

### 1.1 Python und Abhängigkeiten

✅ **Python Version:** 3.14.2 (Entwicklung und CI)  
✅ **Hauptabhängigkeiten:** 
- Flask 3.1.2
- SQLAlchemy 2.0.46  
- Flask-Migrate 4.1.0
- Alembic 1.18.4
- WeasyPrint 68.1
- Waitress 3.0.2

✅ **Testframework:** pytest 9.1.1 (nicht in requirements.txt gepinnt)

### 1.2 Betriebssystem

✅ **Zielplattform:** Windows  
- BAT/VBS-Skripte vorhanden
- GTK-Runtime für WeasyPrint erforderlich
- Ein Test explizit Windows-only (`test_license_mfs2.py`)

### 1.3 Konfiguration

✅ **Keine Linter/Formatter-Konfiguration** vorhanden (pytest.ini, pyproject.toml, setup.cfg, tox.ini, conftest.py)

---

## 2. Anwendung starten

### 2.1 Startskripte

✅ **Entwicklung:** `python run.py`
- Flask debug mode auf 0.0.0.0:5000
- Öffnet automatisch Browser unter `http://127.0.0.1:5000/pwa/`
- Verwendet immer `<Projektverzeichnis>/data/manifest.db`, auch wenn
  `MANIFEST_DB_PATH` oder `MANIFEST_RUNTIME_HOME` gesetzt ist; die produktive
  Datenbankauswahl wird bei diesem Entwicklungsstart nicht aufgerufen.

✅ **Produktion:** `manifest_launcher.py` über Batch/VBS-Skripte

### 2.2 Umgebungsvariablen

✅ **Wichtige ENV-Variablen** (alle in `app/__init__.py` ausgewertet):

| Variable | Standardwert | Beschreibung |
|----------|-------------|-------------|
| `MANIFEST_ENV` | `development` | Laufzeitumgebung |
| `MANIFEST_DB_PATH` | - | Gewünschter Datenbankpfad außerhalb von `run.py`; bei weiteren Funden ist eine Auswahl erforderlich |
| `MANIFEST_RUNTIME_HOME` | - | Runtime-Verzeichnis |
| `MANIFEST_SECRET_KEY` | `"bitte-später-ändern"` | Session-Schlüssel |
| `MANIFEST_AUTO_DB_UPGRADE` | `1` | Automatische DB-Upgrades; bei `0` wird eine abweichende Revision nicht gestartet |
| `MANIFEST_AUTO_CREATE_DB` | `1` | Automatische DB-Erstellung |
| `MANIFEST_ENABLE_MIGRATIONS` | `0` | Migrations-Tools aktivieren |

✅ **Datenbankpfad-Logik außerhalb von `run.py`:** Vor einer Neuerstellung werden `manifest.db` im
Programm- und Runtime-Verzeichnis sowie deren `data`-Unterverzeichnissen, unter
`ProgramData\ManifestFallschirm` und unter den Standard-Programmverzeichnissen
`MANIFeST OU` gesucht. `MANIFEST_DB_PATH` wird zusätzlich berücksichtigt.
Bei mehreren Funden wird im Windows-Launcher eine ausdrückliche Auswahl
verlangt; ohne interaktive Auswahl wird abgebrochen. Ein bestehender Fund an
einem anderen Ort als dem angegebenen, fehlenden Pfad verlangt ebenfalls eine
Auswahl. Die Auswahl wird beim nächsten Start erneut abgefragt.

⚠️ **Grenze:** Beliebige frühere, benutzerdefinierte Installationsorte und
anders benannte Datenbanken werden nicht automatisch gefunden. Wenn kein
Kandidat gefunden wird, kann weiterhin eine neue Datenbank entstehen.
Vor einem Upgrade muss deshalb insbesondere bei solchen Installationen der
alte Pfad ermittelt und gegebenenfalls `MANIFEST_DB_PATH` gesetzt werden.

🔍 **Bei Entwicklung ohne gesetztes `MANIFEST_DB_PATH`** arbeitet man gegen `data/manifest.db`, die laut `.gitignore` nicht versioniert ist.

---

## 3. Datenbank und Migrationen

Die verbindliche Richtlinie für den Schutz bestehender Datenbanken und
zukünftige Upgrades steht in der
[Migration-First-Architektur](Notizen/Migration_First_Architektur.md#abschluss-und-verbindliche-entwicklungsrichtlinie).

### 3.0 Verbindliche Regeln für künftige Releases

- Jede dauerhafte Schemaänderung an Modellen, Tabellen, Spalten, Indizes,
  Fremdschlüsseln oder Constraints erhält im selben Change eine versionierte
  Alembic-Migration. Daten- und Konfigurationsänderungen benötigen ebenfalls
  eine explizite Migration und fachliche Tests. Das gilt insbesondere für
  Sonderstatus, Payload-Felder und Preis- oder Abrechnungsregeln.
- Migrationen müssen bestehende Kundendaten erhalten. Preise, Status und Regeln
  dürfen nicht ohne fachlich eindeutige Grundlage erfunden oder überschrieben
  werden. Nicht eindeutig ableitbare Werte müssen sichtbar geprüft werden.
- Der Installer baut keine Kundendatenbank um. Beim ersten Start prüft die
  Anwendung die Revision und erstellt vor Änderungen an einer bestehenden
  Datenbank eine konsistente Sicherung. Ein Migrationsfehler bricht den Start ab.
  Die Sicherung bleibt zur Wiederherstellung erhalten.
- Jede neue Revision benötigt eine Datei
  `tests/migration_cases/test_<revisions-id>.py` mit mindestens einem
  `test_*`-Test. Der Test muss die betroffene Änderung und den Erhalt
  repräsentativer Daten prüfen. Zusätzlich müssen eingefrorene synthetische
  SQL-Schemata für die beiden unmittelbaren Vorrevisionen in
  `tests/fixtures/upgrade_schemas/<revisions-id>.sql` vorhanden sein.
  Bei einem neuen Release sind die tatsächlich veröffentlichten Stände
  unverändert aufzubewahren und auch Sprung-Upgrades zu testen.
- Die CI `Database upgrade checks` führt die Revisionstests und Upgrades aller
  eingefrorenen Schemata ohne Startup-Reparaturen aus. Sie vergleicht das
  Ergebnis mit den aktuellen Modellen, einschließlich Typen und Server-Defaults.
  Der Job muss in den Branch-Regeln als erforderlicher Statuscheck eingerichtet
  werden; eine Workflow-Datei allein verhindert keine ungeschützten Merges.
- Alembics Schemaabgleich erkennt nicht jede Änderung, insbesondere nicht alle
  CHECK-Constraints, Trigger und fachlichen Datenänderungen. Diese müssen durch
  dedizierte Migrationstests und Review geprüft werden.

Die drei ersten SQL-Schemata wurden einmalig aus einem **synthetischen**
Neuinstallationsschema erzeugt und zu älteren Revisionen heruntergestuft;
sie enthalten keine Kundendaten. Sie belegen daher keine originalen historischen
Installationen. Neue Fixtures sind aus einer synthetischen Installation des
jeweils veröffentlichten Releases zu gewinnen, ohne Kundendaten zu übernehmen,
und nachträglich nicht an neue Modelle anzupassen.

⚠️ **Noch nicht vollständig umgesetzt:** Der derzeitige Startup-Pfad verwendet
weiterhin SQL-Selbstheilung und `create_all()`; Neuinstallationen werden nicht
ausschließlich durch Alembic aufgebaut. Die automatische Migration lässt sich
deaktivieren; eine Datenbank mit abweichender Revision wird dann abgelehnt.
Die früheste historische Alembic-Kette ist nicht als vollständiger
Neuaufbau nutzbar. Vor dem ersten Kundenrelease sind eine unveränderliche
Alembic-Ausgangsbasis, der Ersatz der Startup-SQL-Hilfen durch Revisionen sowie
eine zwingende Versionsprüfung erforderlich. Die CI allein behebt diese
Laufzeitlücken nicht.

### 3.1 Migrationsmechanismen

✅ **Drei verschiedene Systeme** vorhanden:

| System | Ort | Verwendung |
|--------|-----|------------|
| **A** Alembic | `migrations/versions/*.py` | Primärsystem, idempotent |
| **B** SQL-Funktionen | `app/helpers/db_migrations.py` | Idempotente Fallback-Migrationen |
| **C** Manuelle Skripte | `migrations/*.py` (nicht versions/) | Manuelle Ausführung |

❓ **Offen:** Warum existieren System C-Skripte? Sollen sie archiviert werden?

### 3.2 Startup-Ablauf

✅ **Bestehende DB** (`database_was_missing == False`):
1. Schreibtransaktion öffnen und eine SQLite-konsistente Sicherung unter
   `backup/<Datenbankname>_YYYYMMDD_HHMMSS_mikrosekunden.db` neben der DB anlegen.
2. Wenn `MANIFEST_AUTO_DB_UPGRADE=1` (Standard): Alembic bis `heads` ausführen.
3. Die SQL-Hilfen und optional das Erzeugen fehlender Tabellen in derselben
   Transaktion ausführen; bei aktivem Alembic-Upgrade Modellspalten prüfen.
4. Bei einem Fehler alle Änderungen zurückrollen und den Start mit Fehlermeldung
   abbrechen. Die Sicherung bleibt erhalten.
5. Die rein lesende Plausibilitätsprüfung und ausgeführte Alembic-Revisionen
   werden in `upgrade_report.txt` neben der Datenbank protokolliert. Weitere
   Starts ergänzen den Bericht; Warnungen werden im Windows-Launcher angezeigt.
   Ein Fehler beim Schreiben des Berichts nach dem Commit wird ausdrücklich
   gemeldet; die Datenbankmigration ist dann bereits übernommen.

Die Prüfung meldet fehlende Sonderpreise, Nullpreise, unbekannte Statuscodes,
fehlende MwSt.-Definitionen und fehlende Orga-Regeln. Eine unvollständige Prüfung
wird als „Manuelle Prüfung erforderlich“ klassifiziert. Selbst ohne erkennbare
Lücken lautet die Klassifikation „Upgradefähig mit Warnung“, weil insbesondere
individuelle Preise und Regeln nicht vollständig automatisch überprüfbar sind.

Da die SQL-Hilfen bei jedem Start laufen, wird auch bei jedem Start einer
bestehenden Datenbank eine neue Sicherung angelegt. Sicherungen benötigen
Speicherplatz und müssen betrieblich verwaltet werden. Eine laufende andere
Anwendung darf die Datenbank während der Migration nicht beschreiben.

✅ **Neue DB** (`database_was_missing == True`):
1. `db.create_all()` erzeugt Schema aus Modellen
2. `stamp(directory="migrations", revision="heads")` markiert alle Migrationen als erledigt
3. `seed_neutral_installation()` legt Startdaten an
4. Mechanismus A und B laufen in diesem Fall **nicht**

⚠️ **Folgerung:** Eine neue Spalte muss im Modell stehen (für Neuinstallationen) **und** in einer Migration (für Bestandsdatenbanken).

### 3.2.1 Fachliche Upgrade-Befunde

| Migration / Mechanismus | Tabellen und Felder | Indizes | Stammdaten |
|---|---|---|---|
| `20260503_add_aff_status_to_person_and_pricing` | `person.is_aff_teacher`, `is_aff_student` | — | drei AFF-Statusdefinitionen; keine kundenindividuellen Preise |
| `cf1a139bc1c4` | `person.deleted_at`, `deleted_reason` | `ix_person_deleted_at` | — |
| `20261201_pricing_special` | neue Tabellen `pricing_special_status`, `pricing_special_status_price`; Referenz und Preis-/Namens-Snapshot in `load_entry` | Aktivstatus, Preisperiode, Statusreferenzen; eindeutige Preis-Kombination | keine Sonderstatus oder Preise vorgegeben |
| `20261202_invoice_special` | Statusreferenz und Namens-Snapshot in `invoice_item`; Übernahme aus Load-Einträgen | Statusreferenz | bestehende Referenzen werden übernommen |
| `20261203_special_status_active_only` | altes `is_archived` entfernen, archivierte Status deaktivieren | alter Archivindex entfällt | bestehende Status bleiben erhalten |
| `20261204_aircraft_payload` | `aircraft.max_payload_kg` | — | kein Limit vorgegeben |
| `20261205_legacy_archive_payload` | fehlende Archivfelder für `aircraft`/`flugplatz`, `flugplatz.active`, `load.max_payload_kg`, `load_entry.payload_kg` | — | keine Gewichte oder Limits erfunden |
| Startup-SQL | ergänzende Konfigurations- und Abrechnungsfelder | u. a. SEPA und Load-Preismodell | teilweise technische und fachliche Standardwerte; keine automatische Partner-Verein-Preisübernahme mehr |

Load-Archiv und zentralisierte Geschäftsregeln sind überwiegend Anwendungslogik,
keine eigenständigen Regeldefinitionstabellen. Alte Statuscodes werden bei
fachlichen Zugriffen und beim Speichern normalisiert; es gibt keine allgemeine
Umschreibung aller historischen Daten. Kundenspezifische Sonderstatus, Preise
und sonstige nicht ableitbare Konfiguration werden nicht automatisch erfunden.
Fehlende Rechnungs-Konfiguration kann die Abrechnung weiterhin verhindern.

Die früheste Alembic-Kette ist nicht als vollständiger Neuaufbau belegbar:
`9c3a1b2d4e5f` setzt `invoice_item` voraus, obwohl eine andere Revision die
Tabelle erzeugt. Auch unversionierte oder unbekannte Altdatenbanken sind nicht
pauschal rekonstruierbar; ein unvollständiges Modell-Schema bricht den
gesicherten Start ab, statt eine erfolgreiche Migration vorzutäuschen.
Die alte Revision `71bde9ba21f0` würde die Tabelle `pricing` löschen. Enthält
sie noch Daten, wird das Upgrade zum Schutz dieser Preise abgebrochen; eine
zuverlässige fachliche Übernahme dieser Altpreise ist noch nicht implementiert.

### 3.3 Alembic-Besonderheiten

✅ **`sourceless = true`** in `migrations/alembic.ini` 
- Installer liefert Migrationen nur als `.pyc` aus
- Test `test_alembic_ini_declares_sourceless` sichert dies ab

Der aktuelle Head ist `20261205_legacy_archive_payload`; ältere Zweige werden in
`20261201_pricing_special` zusammengeführt.

✅ **Revisions-IDs:** Gemischt (Hex vs. Datumsformat)
- Alt: zufällige Hex-IDs (`dd1561c497a7`)
- Neu: Datum und Beschreibung (`20260903_add_mobile_person_intake_draft`)

✅ **Struktur neuerer Migrationen:** Existenzprüfung über `sa.inspect(op.get_bind())`, `upgrade()` ohne Aktion wenn schon vorhanden

✅ **`env.py`:** DB-URL kommt aus Flask-App, `sqlalchemy.url` in `alembic.ini` wird überschrieben

### 3.4 Migrationen ausführen

✅ **Manuell:** `python run_migrations.py`
- Verwendet denselben gesicherten Startup-Pfad und aktiviert das Upgrade.
- Gibt `MIGRATION_OK` oder `MIGRATION_ERROR: ...` aus und beendet sich bei Fehler mit Exit-Code 1.

### 3.5 Details zu `app/helpers/db_migrations.py`

✅ **966 Zeilen** mit Hilfsfunktionen:
- `_table_exists()` (SQLite `sqlite_master`)
- `_column_exists()` (SQLite `PRAGMA table_info`)

✅ **`run_startup_migrations()`** ruft 23 `ensure_*`-Funktionen in fester Reihenfolge auf

⚠️ **Enthält Datenänderungen:** Die Funktion
`ensure_partner_verein_status_and_prices()` existiert noch für explizite
Aufrufe, wird aber beim Start nicht mehr aufgerufen. Andere Startup-Hilfen
setzen weiterhin Konfigurationsstandardwerte und leiten z. B. Rechnungszustände
ab; sie sind keine rein technische Schemaänderung. Die automatische Prüfung
ersetzt keine fachliche Kontrolle. Bei einer **Neuinstallation** legt
`seed_neutral_installation()` weiterhin auch Starterpreise und -regeln an.

❓ **Offen:** Muss zusätzlich ein `ensure_*` in `db_migrations.py` erstellt werden?

### 3.6 Neue Datenbankänderungen

✅ **Checkliste:**
1. Modell in `app/models/` anpassen
2. Alembic-Migration erstellen (idempotent)
3. Modell in `create_app()` importieren (Liste ab `app/__init__.py:400`)

---


## 4. Tests

### 4.1 Testausführung

🔍 **Vermuteter Befehl:** `python -m pytest tests`

✅ Umfangreiche Testabdeckung mit derzeit rund 30 Testdateien
in den Bereichen:

- Abrechnung
- SEPA
- Preise
- Migrationen
- Runtime
- Installer
- Lizenzierung
- Sicherheit
- Berechtigungen


### 4.2 Testmuster

✅ **Fixtures verwenden** `tmp_path` + Umgebungsvariablen:
```python
monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime_home))
monkeypatch.setenv("MANIFEST_DB_PATH", str(db_file)) 
monkeypatch.setenv("MANIFEST_ENV", "dev")
monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")
```

⚠️ **Achtung:** Einige Tests setzen `os.environ` direkt (`test_invoice_payment_method_clear.py`, `test_migrations_sourceless.py`) - Potenzial für Seiteneffekte

### 4.3 Manueller Test

✅ **Smoketest:** `e2e_smoketest_abrechnung_import.md`
- Manueller Testplan (90-120 Min.)
- Abrechnung, Rechnungen, Export/Import
- Stand: 04.05.2026

### 4.4 Fehlende Prüfung

❓ **Keine Testprüfung** gegen echte `data/manifest.db` oder Test-Datenbankvorlage mit Altdaten

---

## 5. CI und Build

### 5.1 GitHub Actions

✅ **Einziger Workflow:** `.github/workflows/build-installer.yml`
- Nur manuell auslösbar (`workflow_dispatch`)
- Windows-only
- `contents: read` Berechtigung
- **Keine Tests in CI integriert**

### 5.2 Installer-Build

✅ **Schritte:**
1. Python 3.14.2 einrichten (exakt)
2. Portable Runtime `runtime/python` bereitstellen
3. Inno Setup per Chocolatey installieren
4. `tools\build_inno_offline_setup.ps1 -ProjectRoot ...` ausführen
5. Prüfen, dass `build\installer\manifest_ou_1_2.exe` entsteht
6. ZIP-Inhalt validieren und Artefakt hochladen (30 Tage)

✅ **ZIP muss enthalten:** 
- `.pyc`-Dateien (`app/__init__.pyc`, `migrations/env.pyc`, `run_migrations.pyc`, etc.)
- Python- und GTK-Runtime
- Offline-Wheels in `packages/`
- `cryptography` und `flask` in Runtime-`site-packages`

✅ **ZIP darf nicht enthalten:** 
- `data/`, `logs/`, `session_data/`, `uploads/`, `noch_zu_loeschen/`
- `app_settings.json`, `auth_config.json`
- `*.db|sqlite|sqlite3`, `*.log`
- `runtime/gtk/var/cache/`

⚠️ **Folge für Entwickler:** Alle Dateien werden als `.pyc` ausgeliefert - müssen kompilierbar sein

### 5.3 Runtime-Konsistenzprüfung (`tools/check_runtime_consistency.py`)

✅ **Quelle der Wahrheit:** `requirements.txt`. `packages/` (Offline-Wheels) und `runtime/python/` (portable Runtime) müssen exakt dazu passen.

✅ **Zweck:** Erkennt Drift zwischen `requirements.txt`, `packages/` und `runtime/python/`, bevor Produktiv- oder Waitress-Starts (`start_manifest_prod.bat`, `start_manifest_waitress_dev.bat`) daran scheitern.

✅ **Aufruf (lokal, aus dem Projektordner):**
```
python tools\check_runtime_consistency.py
```
Optional: `--project-root <Pfad>`. Es genügt jeder Python-Interpreter, die Runtime selbst wird nicht gestartet.

✅ **Das Skript arbeitet ausschließlich lesend:**
- kein `pip install`, kein `pip download`, keine Netzwerkzugriffe
- keine Dateien werden geschrieben, geändert oder gelöscht
- `runtime/python/` und `packages/` bleiben unverändert
- keine automatische Reparatur

Gelesen werden nur Namen: `requirements.txt` (Format `name==version`), die Dateinamen in `packages/*.whl` und die Ordner `runtime/python/Lib/site-packages/*.dist-info`. Paketnamen werden nach PEP 503 normalisiert (`Flask-SQLAlchemy` = `flask_sqlalchemy`).

| Befund | Wirkung |
|--------|---------|
| Paket aus `requirements.txt` fehlt in `runtime/python` | **Fehler** (Exit-Code 1) |
| Paket in `runtime/python` hat andere Version | **Fehler** (Exit-Code 1) |
| Wheel `name==version` fehlt in `packages/` | **Fehler** (Exit-Code 1) |
| `requirements.txt`, `packages/` oder `site-packages` fehlt, oder Zeile ist kein `name==version`-Pin | **Fehler** (Exit-Code 1) |
| Zusätzliches Paket in `runtime/python` (nicht in `requirements.txt`) | Warnung, Exit-Code 0 |
| Zusätzliches Wheel in `packages/` (nicht in `requirements.txt`) | Warnung, Exit-Code 0 |

`pip`, `setuptools` und `wheel` in der Runtime lösen keine Warnung aus. Transitive Abhängigkeiten müssen wie bisher selbst in `requirements.txt` gepinnt stehen (aktuelle Praxis, z. B. `six`, `idna`, `cffi`).

✅ **GitHub Actions:** Der Schritt „Check runtime consistency (read-only)“ in `.github/workflows/build-installer.yml` läuft direkt nach `setup-python`, vor der Runtime-Bereitstellung. Bei Exit-Code 1 schlägt der Build fehl. Warnungen blockieren nicht.

✅ **Manuelle Reparatur** (wird vom Skript nur ausgegeben, nie ausgeführt):
```
runtime\python\python.exe -m pip install --no-index --find-links=packages -r requirements.txt
```
Fehlt ein Wheel in `packages/`, muss es zuerst ergänzt werden. Die Reparatur ändert `runtime/python/Lib/site-packages`. Da `runtime/*` in `.gitignore` steht, müssen neu hinzugekommene Dateien mit `git add -f` aufgenommen und entfernte Dateien mitcommittet werden, sonst weicht die eingecheckte Runtime weiter ab.
Hinweis:
Die langfristige Versionierungsstrategie für runtime/python
ist derzeit noch nicht abschließend geklärt
(siehe TECHNISCHE_SCHULDEN.md).
✅ **Pflegeregel:** Änderungen an Paketen immer in dieser Reihenfolge: (1) `requirements.txt` anpassen, (2) Wheels in `packages/` ergänzen/entfernen, (3) Reparaturbefehl ausführen, (4) Prüfskript ausführen, (5) alles gemeinsam committen.

✅ **Tests:** `tests/test_check_runtime_consistency.py` (u. a. Nachweis, dass das Skript nichts verändert).


---

## 6. Git

✅ **Branch:** `main` aktiv  
✅ **Commit-Konvention:** Deutsch, Indikativ/Partizip  
✅ **Gitignore:** Schließt Runtime-Daten aus (`runtime/*`)

❓ **Offen:** Wie wird `runtime/python/Lib` mit `.gitignore` gehandhabt? CI erwartet "Checked-in portable Python library tree"

---

## 7. Offene Fragen

1. **Migrations-Strategie:** Sollen neue Spalten zusätzlich in `db_migrations.py`?
2. **System C-Skripte:** Dürfen nicht-versions Skripte archiviert werden?
3. **Schema-Stände:** Welche DB-Versionen laufen bei Kunden?
4. **Runtime in Git:** Wie wird der Konflikt mit `.gitignore` gelöst?
5. **Smoketest:** Wann ist der manuelle Test Pflicht?
6. **Linting:** Soll ein Linter/Formatter eingeführt werden?
7. **Test-Daten:** Gibt es eine Test-Datenbankvorlage mit Altdaten?

---


**Hinweis:** Diese Datei basiert auf Code-Analyse vom Oktober 2026. Bei Änderungen an der Architektur bitte aktualisieren.

