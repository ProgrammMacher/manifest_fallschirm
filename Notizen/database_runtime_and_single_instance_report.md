# Bericht: Produktions-Datenbankauswahl und Single-Instance-Verhalten

**Datum:** 13.12.2026  
**Umgebung:** Windows, installierte Anwendung `C:\Program Files\MANIFeST OU`, Laufzeitdaten `C:\ProgramData\ManifestFallschirm`  
**Auftrag:** Datenbankauswahl in der Produktion eindeutig feststellen/korrigieren, aktive Datenbank auf `/admin/database/` sichtbar machen, reales Single-Instance-Verhalten prüfen.

---

## 1. Tatsächlich verwendete Datenbank vor der Änderung

### 1.1 Installierte Anwendung (native EXE)

Die installierte EXE hat `create_app()` tatsächlich mit der ProgramData-Datenbank ausgeführt. Belege:

- `C:\ProgramData\ManifestFallschirm\data\upgrade_report.txt`, Zeile 3:
  `Datenbank: C:\ProgramData\ManifestFallschirm\data\manifest.db`
- Neue Backups ausschließlich unter
  `C:\ProgramData\ManifestFallschirm\data\backup\`
  (z. B. `manifest_20261213_220517_994236.db`, `manifest_20261213_222253_343599.db`).
- Die EXE-Startlogs enthalten den Single-Instance-Mutex und die Alembic-Schritte,
  aber **keine** Zeile `Starte Waitress` und **kein** `http_requests.log` unter ProgramData.

Die EXE hat also ProgramData benutzt, aber **nie einen HTTP-Server gestartet** (siehe 2.1).

### 1.2 Sichtbare Daten im Browser

Der Browser zeigte Daten aus:

`C:\manifest_fallschirm\data\manifest.db`

Belege:

- Auf Port 5000 lauschte ausschließlich `PID 18720` mit Kommandozeile
  `"C:\manifest_fallschirm\venv\Scripts\python.exe" run.py`.
- `run.py:12` ruft `create_app(project_development=True)` auf; dadurch liefert
  `select_database_path()` in `app/helpers/upgrade_review.py:61-62` fest
  `<Projektordner>\data\manifest.db` zurück – also die Entwicklerdatenbank.
- Die Repo-Datenbank wurde um `22:08:28` beschrieben; das Repo-HTTP-Log zeigte
  um `22:08` laufende Requests und um `22:09:55` ein
  `POST /pwa/runtime/shutdown`.
- Ein `http_requests.log` unter ProgramData existierte nicht.

### 1.3 Bewertung

Die **Datenbankauswahl selbst war korrekt** (ProgramData bei der installierten EXE).
Der Eindruck „installierte Anwendung zeigt Entwicklerdaten“ entstand, weil im
Browser der parallel laufende Dev-Server auf Port 5000 zu sehen war. Die
installierte EXE konnte wegen 2.1 keinen eigenen Server bereitstellen und
übergab/öffnete im alten Port-Zweig ggf. sogar den fremden Dev-Server.

---

## 2. Ursachen des Fehlers

### 2.1 Native EXE führte den `__main__`-Block nicht aus

Die EXE wurde mit Nuitka `--mode=accelerated` gebaut
(`tools/build_nuitka_protected.py:132`). In diesem Modus wird das Hauptmodul
importiert; `__name__` ist dann nicht `"__main__"`. Die Logbelege:

- `manifest_launcher.py` lief bis einschließlich `create_app()`/Alembic.
- Danach endete der Prozess mit Exit-Code 0 (gemessen: 3–7 s).
- `MANIFeST OU – Produktivstart`, `Aktive Datenbank`, `Starte Waitress` fehlten.
- `sys.argv[0]` ist bei der EXE nachweislich der EXE-Pfad
  (Logzeile „EXE C:\Program Files\MANIFeST OU\manifest_launcher.exe“).

Damit wurde bei jedem Klick nur Modul-Initialisierung (Mutex, Secrets,
`create_app` inkl. Backup) ausgeführt, aber kein Waitress-Server gestartet.

### 2.2 Dev-Server auf Port 5000 ohne funktionierendes Beenden

`run.py:71` startet den Flask-Dev-Server mit `debug=True, use_reloader=False`.
Ein `POST /pwa/runtime/shutdown` setzt zwar das Shutdown-Flag, aber `run.py`
startet **keinen Watchdog**. Am 13.12. wurde der Shutdown um `22:09:55`
quittiert; der Prozess `18720` lauschte um `22:22` weiterhin auf Port 5000.
Deshalb blieb das Browserfenster nach „Anwendung beenden“ funktionsfähig.

### 2.3 Alter Port-Zweig hätte an fremde Instanz übergeben

Der bisherige Port-Zweig prüfte nur `/pwa/health` und öffnete bei Erfolg den
Browser auf dem belegenden Server. Damit konnte die Produktion optisch die
Dev-Datenbank anzeigen, obwohl die eigene DB korrekt gewesen wäre.

### 2.4 Alembic deaktivierte den Launcher-Logger

`migrations/env.py:14` ruft `fileConfig(config.config_file_name)` auf. Das
deaktiviert standardmäßig vorhandene Logger. Deshalb fehlten nach `create_app`
alle Launcher-Logzeilen, u. a. die aktive Datenbank, `Starte Waitress` und der
Watchdog-Grund. Das erschwerte die Diagnose erheblich.


---

## 3. Umgesetzte Korrektur

### 3.1 Sicherer EXE-/Skript-Einstieg

`manifest_launcher.py:614` (`_is_program_entry`) erkennt den Start jetzt auch,
wenn Nuitka das Hauptmodul importiert:

```python
if __name__ == "__main__":
    return True
return os.path.basename(str(sys.argv[0] or "")).lower() == "manifest_launcher.exe"
```

`sys.argv[0]` ist bei der EXE der EXE-Pfad (siehe 2.1). Nicht-native Starts
(`pythonw manifest_launcher.py`) werden weiterhin über `__name__ == "__main__"`
erkannt. Tests, die das Skript per `runpy` ohne `__main__` laden, starten
weiterhin keinen Server.

### 3.2 Portsperre vor Secrets und Datenbank

Neue Reihenfolge:

1. Logging (`:109`)
2. Single-Instance-Mutex (`:167` ff.)
3. Bei eigener laufender Instanz: Handoff (`:190`, `:195`)
4. **Portprüfung (`:211`)**: Ist der Mutex frei, der Port aber belegt, wird
   abgebrochen (`_abort_port_in_use`, `:140`) – **vor** Secrets (`:390`),
   `create_app()` (`:580`), DB-Backup und Migrationen.
5. Secrets → `create_app` → DB-Auswahl
6. Portprüfung erneut als Rennabsicherung (`:635`)
7. Waitress (`:643`)

Ein fremder/alter Server auf Port 5000 führt damit zu einer klaren Meldung und
**keinem Handoff** mehr. Die eigene zweite Instanz wird weiterhin über den
Mutex erkannt und öffnet den Browser auf der bestehenden Instanz.

### 3.3 Logger überlebt Alembic

`_configure_launcher_logger()` (`:109`) setzt `disabled=False`, eigenes
`FileHandler` und `propagate=False`. Der Logger wird nach `create_app`
(`:594`) erneut konfiguriert. Dadurch erscheinen wieder:

- `Aktive Datenbank: <Pfad>` (`:597`)
- `Produktivstart`
- `Starte Waitress`
- Handoff-/Watchdog-Zeilen

### 3.4 Standarddatenbank hat Vorrang

`app/helpers/upgrade_review.py:88-92`: Ohne explizite Vorgabe
(`MANIFEST_DB_PATH`/`selected_database`) wird die vorhandene Standarddatei
`<data_dir>\manifest.db` gewählt, auch wenn zusätzlich Alt-/Projektdatenbanken
gefunden werden. Damit gewinnt in der installierten Umgebung
`C:\ProgramData\ManifestFallschirm\data\manifest.db` gegenüber
`C:\manifest_fallschirm\data\manifest.db`.

Die bewusste manuelle Auswahl bleibt erhalten: Eine explizite Datenbank wird
weiterhin verwendet; bei Mehrdeutigkeit erscheint die bestehende Auswahl.

### 3.5 Datenbanktransparenz auf `/admin/database/`

`app/routes/admin_database.py`:

- `_active_db_path()` (`:39`) liest `current_app.config["DATABASE_PATH"]`
- `_standard_db_path()` (`:52`) berechnet
  `%PROGRAMDATA%\ManifestFallschirm\data\manifest.db`
- `_active_db_info()` (`:58`) klassifiziert:
  - `Standarddatenbank (ProgramData)`
  - `Benutzerdefinierte Datenbank`
  - `Entwicklungsdatenbank (Projektordner)`
- Die Seite erhält `db_info` (`:154`).

`app/templates/admin/database.html:15-52` zeigt oben:

- **Aktive Datenbank:** vollständiger Pfad
- **Datenbanktyp:** Badge
- Bei Nicht-Standard: deutlich sichtbarer Warnhinweis inkl. Standardpfad,
  bei Dev zusätzlich „Dies ist die Entwicklungsdatenbank …“.

Zusätzlich nutzen Export/Import jetzt den tatsächlichen aktiven Pfad
(`_runtime_db_path`) statt hart `data\manifest.db`. Das vermeidet falsche
Export-/Importziele bei benutzerdefinierten Dateinamen.

### 3.6 Keine unerwünschten Änderungen

- Keine Änderung an Datenbankstruktur, Migrationen oder echten Daten.
- Keine Änderung an Rechnungs-/Mitgliederfunktionen.
- Keine Änderung an Flask-Entwicklungspfaden (`run.py` bleibt Dev).
- Keine Änderung an `installer/inno/*.iss`.


---

## 4. Tatsächlich laufende Prozesse (gemessen)

### 4.1 Zustand vor der Korrektur

| Zeit | Prozess | Port 5000 | Beobachtung |
|---|---|---|---|
| 12.12. 15:33 | `python.exe` PID 15120/18720 (`run.py`) | Listen, PID 18720 | Dev-Server, Repo-DB |
| 13.12. 21:49 | `manifest_launcher.exe` PID 29100 | – | Backup ProgramData, dann Exit 0 |
| 13.12. 22:05 | `manifest_launcher.exe` PID 15568 | – | Backup ProgramData, dann Exit 0 |
| 13.12. 22:22 | `manifest_launcher.exe` PID 6740 | – | Backup ProgramData, dann Exit 0 |
| 13.12. 22:23/22:24 | EXE PID 18452, 29236, 9388 | – | jeweils Exit 0, kein Listener |
| 13.12. 22:22 | `run.py` PID 18720 | Listen | nach Shutdown 22:09 noch aktiv |
| 13.12. 22:22 | Repo-DB | – | `LastWriteTime 22:08:28` |
| 13.12. 22:22 | ProgramData-DB | – | `LastWriteTime 21:49:21`, Backups vorhanden |

Ergebnis: **eine** Dev-Server-Instanz; **keine** laufende
Produktions-Waitress-Instanz.

### 4.2 Zustand nach der Korrektur (Produktionspfad ProgramData, Quellstart)

Getestet mit `start_manifest_prod.vbs` (nutzt ProgramData-Secrets und
ProgramData-DB, führt den korrigierten Quellcode aus):

| Aktion | Prozess | Port 5000 | Log/DB |
|---|---|---|---|
| Erststart 22:42:32 | `pythonw.exe` PID 26012 | Listen PID 26012 | `Aktive Datenbank: C:\ProgramData\ManifestFallschirm\data\manifest.db`; `Starte Waitress`; Backup 22:42:35 |
| Zweitstart 22:42:58 | `pythonw.exe` PID 21652 (kurz) | unverändert 26012 | `Bestehende MANIFeST-Instanz erkannt`; `Handoff durchgeführt`; Backupanzahl unverändert; DB unverändert |
| Beenden 22:43:10 | – | – | Watchdog 22:43:17: `manual shutdown via pwa UI`; Prozess weg, Port frei |
| Neustart 22:43:39 | `pythonw.exe` PID 14316 | Listen PID 14316 | erneut `Aktive Datenbank: ProgramData`, `Starte Waitress`, Backup 22:43:41 |
| Beenden 22:44 | – | – | Watchdog; Port frei |

Die Repo-DB blieb während aller Produktionsstarts bei `LastWriteTime 22:08:28`.
Die ProgramData-DB blieb bei `21:49:21` (keine Migration nötig); die Backups
wurden unter ProgramData angelegt.

### 4.3 Browserfenster

Beim Handoff wird bewusst ein Browser auf die bestehende Instanz geöffnet.
Mehrere Browserfenster/-tabs bedeuten daher **nicht** mehrere Server. Die
Prozess-/Portmessung zeigt jeweils genau einen Listener.

---

## 5. Nachweis: mehrere Waitress-Instanzen?

**Nein.** In allen Messungen existierte höchstens ein Listener auf Port 5000:

- Vor der Korrektur: nur der Dev-Server PID 18720 (keine Produktions-Waitress).
- Nach der Korrektur: PID 26012 bzw. 14316; Zweitstart 21652 beendete sich per
  Handoff, ohne neuen Listener.
- Nach „Anwendung beenden“: Watchdog beendet Waitress, Port frei; kein
  weiterlaufender Server. Das frühere Weiterlaufen des Browserfensters kam vom
  Dev-Server ohne Watchdog.

Die frühere Wahrnehmung „mehrere Instanzen“ entstand aus:

1. Splash-/Startdialog bei jedem Klick,
2. zusätzlichem Browserfenster beim Handoff,
3. dem dauerhaft laufenden Dev-Server auf Port 5000.



---

## 6. Geänderte Dateien

| Datei | Änderung |
|---|---|
| `manifest_launcher.py` | EXE-Einstiegserkennung; frühe Portsperre vor Secrets/DB; kein Handoff an fremde Instanzen; Logger-Wiederherstellung nach Alembic; Log der aktiven DB |
| `app/helpers/upgrade_review.py` | Standarddatenbank (ProgramData) hat ohne explizite Vorgabe Vorrang |
| `app/routes/admin_database.py` | Aktive DB aus `DATABASE_PATH`; Typklassifikation; Export/Import nutzt echten Pfad |
| `app/templates/admin/database.html` | Anzeige „Aktive Datenbank“, Typ-Badge, Warnhinweis bei Nicht-Standard/Dev |
| `tests/test_launcher_single_instance.py` | Port-Simulation, Abbruch vor DB/Secrets, Nuitka-EXE-Einstiegstest |
| `tests/test_installer_hardening.py` | Port-Simulation für isolierte Lizenzprüfungen |
| `tests/test_neutral_offline_install.py` | Angepasste Erwartung: Port belegt = Abbruch, kein Handoff |
| `tests/test_upgrade_review.py` | Tests für Standard-Vorrang und manuelle explizite Auswahl |
| `tests/test_admin_database_active_path.py` | **Neu:** Standard-/Custom-/Dev-Anzeige und Exportpfad |

Nicht committet wurden bewusst vorhandene Dev-/Debug-Artefakte und
generierte Dateien (u. a. `data/upgrade_report.txt`, `launcher.patch`,
`manifest_launcher*.broken*`, diverse Debug-Tests).


---

## 7. Testergebnisse

### 7.1 Automatisierte Tests

```
101 passed
```

Fokussierte Suite:

- `tests/test_single_instance_guard.py`
- `tests/test_launcher_single_instance.py`
- `tests/test_installer_hardening.py`
- `tests/test_neutral_offline_install.py`
- `tests/test_admin_database_active_path.py`
- `tests/test_admin_database_datetime_metadata.py`
- `tests/test_upgrade_review.py`
- `tests/test_invoice_filename_service.py`

Zusätzlich:

```
tools/test_nuitka_packaging.py: 7 passed, 54 subtests passed
```

Die vier Fehler in `tests/test_fresh_install_routes.py` sind
Umgebungsartefakte: Auf dem Entwicklerrechner existieren gleichzeitig
Repo- und ProgramData-DB; der Fixture startet ohne `MANIFEST_DB_PATH` und
stößt daher auf die bestehende Mehrfachauswahl. Sie sind nicht durch diese
Änderung entstanden. Der neue isolierte Test
`test_standard_programdata_database_wins_without_explicit_path` deckt den
Standard-Vorrang ohne reale DBs ab.

### 7.2 Live-Tests

| Test | Ergebnis |
|---|---|
| Standardstart (ProgramData) | OK: PID 26012/14316, Port 5000, Logpfad ProgramData |
| Zweitstart | OK: Handoff, kein zweiter Prozess/Listener, kein Backup, DB unverändert |
| Anwendung beenden | OK: Watchdog beendet Prozess, Port frei |
| Neustart | OK: neuer PID/Listener, ProgramData |
| Repo-DB unberührt | OK: `LastWriteTime 22:08:28` während aller Produktionsstarts |
| DB-Seite | Mit Testclient gerendert: Pfad, Typ, Warnhinweis geprüft; Live-Login im Produktionslauf nicht möglich (Admin-Passwort unbekannt) |
| Neuinstallation/Upgrade | Nicht als echter Installer durchgeführt (siehe Restrisiko); DB-Auswahl isoliert getestet |

---

## 8. Offene Restrisiken

1. **Die installierte EXE ist noch der alte Build (13.12. 01:35).**
   Der `__main__`-Fix, die frühe Portsperre, der Logger-Fix und die DB-Seite
   wirken erst nach **Neubau und Neuinstallation** über die bestehende
   Nuitka/Inno-Pipeline. Die installierte EXE bleibt bis dahin funktional
   unvollständig (kein Waitress-Start). Das ist das wichtigste offene Risiko.
2. **Nuitka/Inno-Build wurde hier nicht ausgeführt** (Toolchain in dieser
   Umgebung nicht vorhanden). Die Quelltransformationen sind getestet
   (`tools/test_nuitka_packaging.py`), der native EXE-Start ist erst nach dem
   Rebuild live verifizierbar.
3. **Fremde/ältere Instanz auf Port 5000**: Der Start bricht jetzt bewusst ab,
   statt fremde Daten anzuzeigen. Der Nutzer muss die andere Anwendung
   (Dev-Server/alte EXE) zuerst beenden.
4. **Handoff öffnet ein weiteres Browserfenster**: fachlich gewollt; es ist
   kein zweiter Server. Splash-/HTA-Verhalten wurde nicht geändert.
5. **Manuelle DB-Auswahl wird nicht dauerhaft gespeichert** (bestehendes
   Verhalten): Sie gilt für den Start; eine bewusste Vorgabe kann über
   `MANIFEST_DB_PATH` erfolgen. Bei vorhandener Standard-DB wird ohne
   explizite Vorgabe die Standard-DB gewählt.
6. **Live-DB-Seite** wurde wegen unbekanntem Admin-Passwort nicht im
   laufenden Produktionsserver geöffnet; die exakte Darstellung ist durch
   Template-/Routentests abgesichert.
7. **Testumgebung mit zwei realen DBs** führt bei einigen älteren
   Frischinstallations-Fixtures weiterhin zu Auswahlfehlern; das betrifft
   Tests, nicht den Installationspfad (Installer legt ProgramData-DB an).

---

## 9. Empfohlenes Vorgehen

1. Änderungen committen (nur die in Abschnitt 6 genannten Dateien).
2. `manifest_launcher.exe` und Installer mit der bestehenden Pipeline neu
   bauen (`tools/build_nuitka_protected.py` + `tools/build_inno_offline_setup.ps1`).
3. Dev-Server und alte MANIFeST-Prozesse beenden.
4. Neu installieren (Neuinstallation und Upgrade testen).
5. Smoke-Test:
   - Erststart → Log `Single-Instance-Mutex erhalten`, `Aktive Datenbank:
     C:\ProgramData\ManifestFallschirm\data\manifest.db`, `Starte Waitress`.
   - Zweitstart → `Bestehende MANIFeST-Instanz erkannt`, Handoff, **kein**
     zweiter Listener, **kein** neues Backup.
   - `/admin/database/` → Pfad + „Standarddatenbank (ProgramData)“.
   - „Anwendung beenden“ → Prozess weg, Port frei.
   - Danach Dev-Server starten und Produktion erneut starten → klare
     Abbruchmeldung, **kein** Dev-Datenfenster.
