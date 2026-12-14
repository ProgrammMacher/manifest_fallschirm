# Analyse: Datenbank-Startverhalten und notwendige Benutzermeldungen

**Datum:** 14.12.2026  
**Auftrag:** Analyse und Empfehlung; **keine Implementierung, keine Code-/Installer-/Launcher-Änderung, kein Commit, kein Push.**  
**Kontext:** Die installierte Anwendung funktioniert manuell; Standarddatenbank ist `C:\ProgramData\ManifestFallschirm\data\manifest.db`. Es existieren derzeit keine mehreren realen Produktivdatenbanken.

---

## 0. Kurzfazit

Die bisherige Philosophie

> „Wenn alles funktioniert, keine Meldung. Nur bei Problemen oder notwendiger Migration informieren.“

ist für MANIFeST OU **grundsätzlich richtig**, aber in der aktuellen Umsetzung
nicht konsequent:

- Der normale Start einer vorhandenen, aktuellen Datenbank erzeugt **keine**
  Meldung – gut.
- Ein **erfolgreicher Upgrade-Start mit Migration** blockiert den Serverstart
  jedoch durch einen nativen, technischen Dialog („Migrationsergebnis“ mit
  Versionen, Revisionen und Reportpfad). Das ist für normale Vereinsnutzer zu
  viel und widerspricht dem „keine Meldung bei Erfolg“-Grundsatz.
- Bei **Fehlern** erscheint häufig nur ein generischer Dialog mit der rohen
  Exception und dem Logpfad. Das ist ein Fehlerdialog, aber ohne
  verständliche Ursache oder konkrete Handlungsoption.
- Eine **fehlende Datenbank** wird wie eine Erstinstallation behandelt und
  automatisch neutral angelegt – auch bei einem Upgrade. Ohne Unterscheidung
  „Erstinstallation“ vs. „bestehende Installation mit verlorener DB“ ist das
  ein stilles Datenverlust-Risiko.
- Jeder Start einer bestehenden Datenbank erstellt **immer** eine vollständige
  Sicherung und ein Upgrade-Protokoll, auch wenn keine Migration nötig ist.
  Das ist kein UI-Problem, erzeugt aber technisches Rauschen und Backups.

**Empfehlung:** Grundphilosophie beibehalten, aber erfolgreiche Migrationen
**nicht modal und nicht mit technischen Details** anzeigen, Fehlerdialoge
verständlich mit Handlungsoption formulieren, „fehlende DB bei bestehender
Installation“ als Warnfall behandeln und technische Details in Log/Adminbericht
belassen.

---

## 1. Aktueller Datenbank-Startablauf

### 1.1 Pfadermittlung

`create_app()` ermittelt den Datenbankpfad in `app/__init__.py:181-204`:

1. `RUNTIME_HOME_ROOT` kommt aus `get_runtime_home_dir()`.
   In der installierten Anwendung ist das `C:\ProgramData\ManifestFallschirm`.
2. `DATA_DIR` wird über `_ensure_writable_dir(
   RUNTIME_HOME_ROOT/data, PROJECT_ROOT/data)` bestimmt.
   - Bevorzugt wird `C:\ProgramData\ManifestFallschirm\data`.
   - Ist dieses Verzeichnis nicht schreibbar, wird **still** auf
     `<Projekt-/Installationsordner>\data` ausgewichen; erst wenn auch das scheitert, bricht
     der Start mit einem Fehler ab.
3. `MANIFEST_DB_PATH` kann eine explizite Datenbank vorgeben. Ein relativer
   Pfad wird gegen `app.instance_path` aufgelöst (`:187-189`).
4. `select_database_path()` (`app/helpers/upgrade_review.py:57-97`) entscheidet
   anschließend über den endgültigen Pfad.

### 1.2 Auswahlregeln

`select_database_path()` prüft Kandidaten in mehreren Wurzeln
(`database_candidates`, `app/helpers/upgrade_review.py:23-54`):

- `DATA_DIR/manifest.db` (Standardpfad),
- Projekt-/Installationsordner,
- Runtime-Home,
- Elternordner von `DATA_DIR`,
- `%PROGRAMDATA%\ManifestFallschirm`,
- `%PROGRAMFILES%\MANIFeST OU` und `%PROGRAMFILES(X86)%\MANIFeST OU`,
- einen expliziten `MANIFEST_DB_PATH`.

Regeln:

| Situation | Verhalten |
|---|---|
| Entwicklungsstart (`project_development=True`) | immer `<Projektordner>\data\manifest.db` (`:61-62`), keine Maschinen-Kandidaten |
| `MANIFEST_DB_PATH = :memory:` | In-Memory-DB, keine Kandidatensuche (`:63-67`) |
| explizite Datenbank vorhanden, nur ein Kandidat | diese wird verwendet |
| explizite Datenbank vorhanden, mehrere Kandidaten | `DatabaseChoiceRequired` → manuelle Auswahl |
| explizite Datenbank fehlt, Alternativen vorhanden | `DatabaseChoiceRequired` → manuelle Auswahl |
| keine explizite Vorgabe, Standarddatei `DATA_DIR/manifest.db` vorhanden | **Standarddatenbank hat Vorrang** (`:88-92`) |
| keine Standarddatei, genau ein Kandidat | dieser Kandidat wird automatisch übernommen |
| keine Standarddatei, mehrere Kandidaten | `DatabaseChoiceRequired` → manuelle Auswahl |
| kein Kandidat | `DATA_DIR/manifest.db` (wird später als neue DB angelegt) |

Wichtig:

- Die **Standarddatenbank der Installation** ist
  `%PROGRAMDATA%\ManifestFallschirm\data\manifest.db`, sofern ProgramData
  schreibbar ist.
- Die manuelle Auswahl wird **nicht dauerhaft gespeichert**. Sie gilt für den
  laufenden Start; beim nächsten Start kann die Auswahl erneut nötig sein.
- `MANIFEST_DB_PATH` ist die technische Möglichkeit für eine dauerhafte
  bewusste Vorgabe; sie wird nicht über die Oberfläche verwaltet.
- Die manuelle Auswahl (`_choose_customer_database`,
  `manifest_launcher.py:492-520`) listet Kandidaten, eine automatische
  Vorprüfung und Warnungen in einem nativen MessageBox. Sie ist technisch und
  für normale Nutzer schwer verständlich.

### 1.3 Start einer vorhandenen Datenbank

`database_was_missing = not os.path.exists(db_path)` (`app/__init__.py:204`).

Bei vorhandener DB (`:431-474`):

1. `run_safe_startup_migrations(db_path, migrations_dir, auto_upgrade=...,
   auto_create=...)` wird ausgeführt.
2. Standardmäßig ist `MANIFEST_AUTO_DB_UPGRADE=1` und
   `MANIFEST_AUTO_CREATE_DB=1` (`:431-441`).
3. Die Funktion öffnet `BEGIN IMMEDIATE`, ermittelt Alembic-Versionen und
   erstellt **vor** einem möglichen Upgrade eine vollständige SQLite-Sicherung
   (`app/helpers/db_migrations.py:51-67`), inklusive `PRAGMA quick_check`.
4. Bei `auto_upgrade` wird `alembic upgrade heads` ausgeführt
   (`:69-74`), danach laufen die internen Startup-Migrationen
   (`run_startup_migrations`) und ggf. `db.metadata.create_all`.
5. Das Ergebnis wird geprüft: erwartete Version, fehlende Tabellen/Spalten
   (`:77-104`), Plausibilitätsprüfung (`review_database`).
6. Bei Änderungen (angewendete Migration, Daten- oder Schemaänderung) wird ein
   **Migrationshinweis** außerhalb der DB in
   `%RUNTIME_HOME%\data\migration_notice.json` gespeichert
   (`db_migrations.py:138-160`; `migration_notice.py`). Der native Dialog
   erscheint **im selben Start** nach `create_app()` und vor dem Waitress-Start.
   Wird er nicht mit „OK“ bestätigt, bleibt der Hinweis für den nächsten Start
   gespeichert; die Anwendung startet nach dem Schließen trotzdem.
7. Der Vorgang wird in einer Transaktion committet; danach wird
   `upgrade_report.txt` im Datenverzeichnis geschrieben (`:170-181`).

### 1.4 Start mit fehlender Datenbank

Ist die Datei nicht vorhanden (`database_was_missing=True`):

- Der vorhandene-DB-Migrationspfad wird **nicht** ausgeführt.
- `db.create_all()` legt das vollständige Schema an (`app/__init__.py:443-444`).
- Alembic wird auf `heads` gestempelt (`:445-452`).
- `seed_neutral_installation()` legt neutrale Stammdaten an
  (`:454-456`; `app/services/neutral_install_seed.py`).
- Es gibt **keine** Sicherung (die DB existierte nicht) und **keinen**
  Migrationshinweis; der Start läuft normal weiter.

Der Installer selbst legt nach den geprüften Dateien **keine**
`manifest.db` an: Er erstellt nur das ProgramData-Verzeichnis
`...\data` mit `users-modify` (`installer/inno/manifest_offline_setup.iss:75-81`)
und startet nach der Installation die Anwendung (`[Run]`, `:102`). Die DB
entsteht beim ersten App-Start.


---

## 2. Aktuelles Upgrade-Verhalten

### 2.1 Installer

- `[Files]` kopiert ausschließlich den Anwendungsordner
  (`installer/inno/manifest_offline_setup.iss:37-38`).
- ProgramData-Verzeichnisse werden nur angelegt bzw. mit Rechten versehen
  (`:75-81`); die vorhandene `manifest.db` wird **nicht kopiert, nicht
  überschrieben und nicht gelöscht**.
- Der Installer prüft und erzeugt die Runtime-Secrets. Liegt eine bestehende
  Konfiguration außerhalb des ProgramData-Standardpfads, bricht
  `PrepareToInstall` mit einer Meldung ab
  („Das Upgrade wird zum Schutz der bisherigen Daten abgebrochen …“,
  `:403-424`). Diese Prüfung betrifft Secrets/Konfiguration, nicht die
  Datenbankdatei selbst.
- Nach der Installation startet der Installer die Anwendung
  (`[Run]`, `:102`; `postinstall`).

### 2.2 Anwendungsstart nach Upgrade

Bei vorhandener ProgramData-DB:

1. Die DB wird **in place geöffnet**; es wird keine neue Datei angelegt.
2. Vor der Prüfung/Migration wird eine Sicherung im selben `data\backup`
   erstellt (`db_migrations.py:51-67`).
3. Alembic und Startup-Migrationen werden ausgeführt, falls die DB-Version
   älter ist (`auto_upgrade=1`).
4. Danach wird die DB-Plausibilität geprüft und ein Upgrade-Protokoll
   (`data\upgrade_report.txt`) geschrieben.
5. Nur wenn tatsächlich Migrationen, Daten- oder Schemaänderungen stattfanden,
   wird ein **einmaliger** Migrationshinweis gespeichert. Der native Dialog
   „MANIFeST OU - Migrationsergebnis“ erscheint direkt in diesem Start nach
   `create_app()` und vor dem Waitress-Start; ohne „OK“ bleibt er für den
   nächsten Start gespeichert.

### 2.3 Wird die bestehende DB kopiert?

Nein. Die Produktionsdatenbank wird **nicht** als neue Datei übernommen und
auch nicht verschoben. Es wird lediglich eine **Sicherungskopie** unter
`data\backup\` erstellt. Gearbeitet wird weiter mit der Originaldatei.

### 2.4 Wann wird eine neue Datenbank angelegt?

- Nur wenn der ermittelte DB-Pfad nicht existiert
  (`database_was_missing=True`) oder `MANIFEST_DB_PATH=:memory:` gilt.
- Dann wird eine leere DB mit vollem Schema und neutralen Stammdaten erzeugt
  (`app/__init__.py:443-456`).
- Eine **fehlende ProgramData-DB bei einer bestehenden Installation** wird
  derzeit genauso behandelt wie eine Erstinstallation. Es gibt keine
  Unterscheidung und keine Warnung vor möglichem Datenverlust.

### 2.5 Upgrade ohne Änderungen

Auch wenn keine Migration nötig ist, werden bei jedem Start einer
vorhandenen DB eine Sicherung und ein neues Upgrade-Protokoll erzeugt
(`db_migrations.py:51-67`, `:170-181`). Es erscheint **kein**
Migrationsdialog, weil `applied`, `data_changed` und `schema_changed` alle
falsch sind. Für den Nutzer ist der Start unauffällig – technisch entstehen
jedoch Backups und Reports.


---

## 3. Relevante Fehlerfälle

### 3.1 Datenbankdatei fehlt

- **Aktuelles Verhalten:** `database_was_missing=True`; es wird eine neue DB
  mit Schema und neutralen Stammdaten angelegt (`app/__init__.py:443-456`).
- **Nutzererlebnis:** Start wirkt normal; keine Meldung. Bei einer
  Erstinstallation ist das korrekt. Bei einem Upgrade/Verlust der bisherigen
  DB ist es gefährlich, weil der Nutzer einen leeren Datenbestand sieht, ohne
  auf den Datenverlust hingewiesen zu werden.
- **Vorhandene Meldung:** keine.
- **Sonderfall:** Fehlt der Elternordner oder ist er nicht beschreibbar,
  schlägt `create_all` fehl; dann erscheint der generische Startfehler.

### 3.2 Datenbankdatei beschädigt

- **Aktuelles Verhalten:** Die Datei existiert, daher läuft der
  `run_safe_startup_migrations`-Pfad. `BEGIN IMMEDIATE`, Backup oder
  `PRAGMA quick_check` bzw. Alembic schlagen fehl; die Transaktion wird
  zurückgerollt, der Start abgebrochen.
- **Nutzererlebnis:** Start bricht ab; die Meldung enthält die rohe
  SQLite-/Alembic-Exception und den Logpfad, aber keine verständliche
  Erklärung oder Wiederherstellungsanleitung.
- **Vorhandene Meldung:** generischer Fehlerdialog aus
  `manifest_launcher.py:605-610`:
  „MANIFeST OU konnte nicht gestartet werden. … {Exception} … Logdatei …“.

### 3.3 Datenbank kann nicht geöffnet werden

- **Aktuelles Verhalten:** SQLite-Fehler beim Öffnen/Backup/Transaktion;
  `create_app()` bricht ab.
- **Nutzererlebnis:** wie 3.2; technische Fehlermeldung ohne konkrete
  Handlungsoption.
- **Vorhandene Meldung:** generischer Fehlerdialog.

### 3.4 Datenbank besitzt falsches Schema

- **Aktuelles Verhalten:** Bei `auto_upgrade=1` wird zunächst gesichert, dann
  per Alembic/Startup-Migrationen korrigiert. Fehlende Tabellen/Spalten werden
  nach dem Upgrade geprüft; bei Erfolg startet die App, bei Fehlern bricht sie
  ab.
- **Nutzererlebnis:** Bei erfolgreicher Korrektur normaler Start; bei
  Änderungen erscheint danach der technische Migrationsdialog. Bei Fehlern
  generischer Startfehler.
- **Vorhandene Meldung:** Migrationsergebnis-Dialog bei Änderungen
  (`manifest_launcher.py:522-594`); sonst keine; bei Fehler generischer Dialog.

### 3.5 Migration erforderlich

- **Aktuelles Verhalten:** Standardmäßig automatisch (`auto_upgrade=1`):
  Sicherung, Alembic-Upgrade, Startup-Migrationen, Prüfung, Commit. Bei
  Änderungen wird ein persistenter Migrationshinweis erzeugt.
- **Nutzererlebnis:** Der erste Start nach dem Upgrade blockiert **vor** dem
  Waitress-Start mit einem nativen Dialog „Migrationsergebnis“. Der Dialog
  enthält Anwendungsversion, Ausgangs-/Zielstand, Revisionen und Reportpfad.
  Erst nach „OK“ läuft der Server weiter. Bei Abbruch bleibt der Hinweis für
  den nächsten Start gespeichert; die App startet trotzdem.
- **Vorhandene Meldung:** technischer, modaler Dialog
  (`_show_pending_migration_notice`); zusätzlich Log und
  `upgrade_report.txt`.

### 3.6 Migration schlägt fehl

- **Aktuelles Verhalten:** Transaktion wird zurückgerollt; die zuvor erstellte
  Sicherung bleibt erhalten. `RuntimeError` mit dem Hinweis
  „Datenbankmigration fehlgeschlagen; der Start wurde abgebrochen. Sicherung:
  … Ursache: …“ (`db_migrations.py:192-201`).
- **Nutzererlebnis:** Start bricht ab; generischer Dialog mit roher Ursache
  und Sicherungspfad. Keine geführte Wiederherstellung, keine klare
  Empfehlung („Sicherung zurückspielen“ oder „Administrator kontaktieren“).
- **Vorhandene Meldung:** generischer Startfehlerdialog; technische Details im
  Log/Report.

### 3.7 Pfad nicht erreichbar

- **Aktuelles Verhalten:** `_ensure_writable_dir` versucht ProgramData und
  dann den Projekt-/Installationsordner. Gelingt der Fallback, wird **still** eine andere
  Datenbank verwendet. Gelingt beides nicht, bricht `create_app` ab.
- **Nutzererlebnis:** Bei Fallback merkt der Nutzer zunächst nichts; die
  Sidebar zeigt ggf. „Benutzerdefinierte Datenbank“/„Nicht die
  Standarddatenbank“. Bei komplettem Fehlschlag generischer Startfehler.
- **Vorhandene Meldung:** keine beim stillen Fallback; sonst generischer
  Fehlerdialog.

### 3.8 Zugriffsrechte fehlen

- **Aktuelles Verhalten:** Verzeichnisse werden geprüft und ggf. auf den
  Projekt-/Installationsordner umgeleitet. Eine vorhandene, aber nicht schreibbare
  DB-Datei führt spätestens bei `BEGIN IMMEDIATE`/Backup zum Abbruch – auch
  wenn inhaltlich keine Migration nötig wäre.
- **Nutzererlebnis:** Start bricht mit technischem Fehler ab; bei
  Verzeichnis-Fallback startet die App mit einer anderen DB, ohne
  Startdialog.
- **Vorhandene Meldung:** keine beim Fallback; sonst generischer Fehlerdialog.

### 3.9 Mehrere Datenbankkandidaten

- **Aktuelles Verhalten:** `DatabaseChoiceRequired`; der Launcher zeigt für
  jeden Kandidaten einen nativen MessageBox mit Pfad, Vorprüfungs-
  klassifikation und bis zu fünf Warnungen.
- **Nutzererlebnis:** Für normale Nutzer überfordernd; die Auswahl wird nicht
  gespeichert und kann bei jedem Start erneut erscheinen.
- **Vorhandene Meldung:** „MANIFeST OU - Datenbankauswahl“ (Ja = auswählen,
  Nein = nächste, Abbrechen = Start beenden).


---

## 4. Bewertung notwendiger Meldungen

Legende:

- **A** = keine Meldung erforderlich
- **B** = unauffällige Information ausreichend
- **C** = Warnung erforderlich
- **D** = Fehlerdialog zwingend erforderlich

| Fall | Aktuell | Nutzererlebnis | Empfehlung |
|---|---|---|---|
| Normaler Start, DB aktuell, keine Änderung | A (kein Dialog; Sidebar zeigt Status) | unauffällig, korrekt | **A** (Sidebar bleibt B) |
| Erstinstallation, neue DB wird angelegt und neutral befüllt | A (keine Meldung) | unauffällig; Nutzer sieht später Daten | **A**, optional einmalige B-Info |
| Upgrade ohne DB-Änderung | A (kein Dialog) | unauffällig | **A** |
| Upgrade mit erfolgreicher Migration | D (modaler technischer Dialog) | blockiert Start, überfordert | **B**, bei fachlichen Warnungen **C** |
| Fehlende DB bei bestehender Installation | A (stille Neuanlage) | Datenverlust nicht erkennbar | **C/D** (Warnung mit Handlungsoption) |
| DB beschädigt | D (generisch, rohe Exception) | Startabbruch, keine klare Hilfe | **D**, aber verständlich |
| DB kann nicht geöffnet werden | D (generisch) | wie oben | **D**, verständlich |
| Falsches Schema, automatisch korrigiert | B/D (technischer Dialog bei Änderung) | bei Erfolg zu technisch | **B**; Details in Report |
| Migration erforderlich, erfolgreich | D (technischer Dialog) | blockiert Start | **B** (nicht modal), ggf. **C** |
| Migration fehlgeschlagen | D (generisch) | Startabbruch, rohe Ursache | **D**, mit Sicherung/Administrator |
| Pfad nicht erreichbar, Fallback auf andere DB | A (still) | arbeitet unbemerkt auf anderer DB | **C** (deutlicher Hinweis) |
| Pfad/Verzeichnis komplett nicht erreichbar | D (generisch) | keine Handlungsoption | **D**, verständliche Anleitung |
| Zugriffsrechte fehlen, Fallback | A (still) | unbemerkt andere DB | **C** |
| Zugriffsrechte fehlen, kein Fallback | D (generisch) | Startabbruch | **D** |
| Mehrere DB-Kandidaten | D (technische Auswahl) | überfordert; wiederholt | **C** (nur wenn wirklich nötig), Standard vorauswählen |
| Migrationshinweis-Status nicht lesbar | D (technisch) | Start möglicherweise blockiert | **D**, verständlich |
| Backup/Upgrade-Report kann nicht geschrieben werden | D (generisch) | Startabbruch | **D** |
| Plausibilitätswarnungen (Preise/Status) | nur Log/Report | normaler Nutzer sieht sie nicht | **B/C** im Admin, nicht modal |

### 4.1 Bewertung des Grundsatzes

Der Grundsatz

> „Erfolgreiche Fälle: keine Meldung, keine technische Information, einfach starten. Nur Fehlerfälle: verständliche Meldung, konkrete Handlungsoption.“

ist für MANIFeST OU **sinnvoll**, weil:

- die Anwendung lokal und für ehrenamtliche Nutzer gedacht ist,
- der Normalfall (eine Standard-DB) klar und stabil ist,
- technische Versionen/Revisionen für den Arbeitsalltag irrelevant sind,
- häufige modale Meldungen Aufmerksamkeit binden und Fehler reflexartig
  wegklicken lassen („Dialogmüdigkeit“),
- die Sidebar inzwischen Serverstatus und aktive DB dauerhaft zeigt
  (unaufdringliche Information B).

Er ist aber **nur mit Ausnahmen** tragfähig:

- Eine **fehlende DB bei bestehender Installation** ist kein harmloser
  Erfolgsfall; sie kann Datenverlust bedeuten und braucht mindestens eine
  Warnung.
- Eine **Migration**, die Daten verändert, sollte nicht völlig stumm sein;
  eine einmalige, nicht blockierende Information ist angemessen.
- Ein **still auf eine andere Datenbank ausweichender Fallback** ist eine
  Warnung wert, weil der Nutzer sonst auf der falschen Datenbasis arbeitet.
- Ein **Fehlerdialog mit roher Exception** erfüllt „verständliche Meldung“
  nicht; die Existenz eines Dialogs allein genügt nicht.

### 4.2 Bewertung der bestehenden Meldungen

| Meldung | Bewertung |
|---|---|
| Sidebar Serverstatus/DB | gut (B); unaufdringlich, dauerhaft |
| Migrationsergebnis-Dialog | zu technisch, modal, blockierend; für Erfolg ungeeignet |
| Datenbankauswahl-Dialog | zu technisch, für Normalfall unnötig; nur für echte Mehrfach-DB |
| Generischer Startfehler | Dialog vorhanden, aber Inhalt (Exception) nicht nutzerorientiert |
| Migrationshinweis-Statusfehler | technisch, aber selten; Inhalt verbessern |
| Keine Meldung bei neuer DB | bei Erstinstallation okay, bei Upgrade riskant |
| Keine Meldung bei stillem Pfad-Fallback | riskant |


---

## 5. Empfohlene Informationsstrategie

### 5.1 Leitsatz

> **Erfolgreicher Standardstart: kein Dialog.**  
> **Erfolgreiche Migration: einmalige, unaufdringliche Information (kein
> blockierender Technikdialog).**  
> **Entscheidung nötig: klare Auswahl.**  
> **Fehler: verständlicher Dialog mit konkreter Handlungsoption.**

Technische Details (Versionen, Revisionen, PID, vollständige Exceptions)
gehören in Log, Upgrade-Report und Adminbereich, nicht in den normalen
Startdialog.

### 5.2 Empfehlung pro Fall

1. **Normaler Start, Standard-DB, keine Änderung**
   - Keine Meldung.
   - Sidebar zeigt Serverstatus, aktive DB und Typ (bereits vorhanden).
   - Bewertung: **A** (Sidebar **B**).

2. **Erstinstallation / neue DB**
   - Keine modale Meldung; die Anwendung startet und seeded neutral.
   - Optional einmalig ein unaufdringlicher Hinweis „Neue Datenbank angelegt“
     im Status/Toast.
   - Bewertung: **A**, optional **B**.

3. **Upgrade mit erfolgreicher Migration**
   - Kein blockierender Dialog vor dem Serverstart.
   - Nach dem Start eine einmalige, nicht modale Information:
     „Die Datenbank wurde für diese Version aktualisiert. Sicherung:
     <Pfad>. Details im Upgrade-Bericht.“
   - Bei fachlichen Warnungen (Preise/Status) ein **C**-Hinweis im
     Admin-/Statusbereich, nicht als Startblocker.
   - Bewertung: **B**, bei Warnungen **C**.

4. **Fehlende DB bei bestehender Installation**
   - Wenn eindeutig Erstinstallation: keine Meldung (**A**).
   - Wenn Upgrade/bereits vorhandene Installation (z. B. Backups oder
     Installationsmarker vorhanden, DB fehlt): **C/D**-Warnung:
     „Die bisherige Datenbankdatei wurde nicht gefunden. Es wurde eine neue
     leere Datenbank angelegt. Wenn Sie Daten erwartet haben, Anwendung
     schließen und Sicherung/Administrator prüfen.“
   - Dafür ist eine Unterscheidung Erstinstallation/Upgrade nötig
     (z. B. vorhandene Backups/Installationsmarker); ohne diese Unterscheidung
     ist die stille Neuanlage riskant.

5. **DB beschädigt / nicht zu öffnen / Zugriffsrechte**
   - **D**: Fehlerdialog vor dem Start, aber verständlich:
     „Die Datenbank konnte nicht geöffnet werden. Die Anwendung wurde nicht
     gestartet. Bitte prüfen Sie den Speicherort und die Rechte. Eine
     Sicherung finden Sie unter … Weitere Details: Logdatei …“
   - Keine rohe Exception als einzige Erklärung.

6. **Migration fehlgeschlagen**
   - **D**: „Die Datenbank konnte nicht automatisch aktualisiert werden. Die
     Anwendung wurde nicht gestartet. Eine Sicherung wurde erstellt unter …“
   - Konkrete Optionen: Anwendung schließen und Administrator kontaktieren;
     Sicherung sichern; Log/Report übermitteln.
   - Keine automatische Wiederherstellung ohne ausdrückliche Entscheidung
     (keine Implementierung in diesem Auftrag).

7. **Falsches Schema, automatisch korrigiert**
   - **B** nach erfolgreichem Start; keine technischen Revisionen im Dialog.
   - **D** nur, wenn die Korrektur fehlschlägt.

8. **Mehrere Datenbankkandidaten**
   - Nur wenn wirklich mehrere produktive DBs gefunden werden.
   - Standard-DB vorauswählen und deutlich empfehlen; technische
     Klassifikationen einklappen/als Details.
   - Auswahl sollte nach Möglichkeit gemerkt werden; sonst droht bei jedem
     Start ein Dialog.
   - Bewertung: **C** (Entscheidung), nicht der Normalfall.

9. **Stiller Fallback auf eine andere DB (Pfad/Rechte)**
   - **C**: deutlicher Hinweis „Es wird nicht die Standarddatenbank verwendet“
     mit Pfad und Typ; die Sidebar allein ist zu leicht zu übersehen.
   - Bei komplettem Fehlschlag **D**.

10. **Plausibilitätswarnungen**
    - Nicht modal beim Start; im Admin-/Upgrade-Bereich anzeigen.
    - Nur bei sicherheits-/abrechnungsrelevanten harten Fehlern **C**.


### 5.3 Konkrete Textbausteine (Empfehlung, keine Umsetzung)

- **Erfolgreiche Migration (B):**
  „Die Datenbank wurde erfolgreich für diese Version aktualisiert. Eine
  Sicherung wurde unter `<Pfad>` erstellt. Sie können normal weiterarbeiten.“
- **Fehlende DB bei bestehender Installation (C):**
  „Die bisherige Datenbankdatei wurde nicht gefunden. Es wurde eine neue,
  leere Datenbank angelegt. Falls Daten vorhanden sein sollten, bitte die
  Anwendung schließen und die Sicherung/den Administrator prüfen.“
- **DB nicht zu öffnen (D):**
  „Die Datenbank konnte nicht geöffnet werden. Die Anwendung wurde nicht
  gestartet. Bitte prüfen Sie, ob der Datenträger erreichbar und die Datei
  nicht gesperrt ist. Technische Details stehen in `<Logdatei>`.“
- **Migration fehlgeschlagen (D):**
  „Die Datenbank konnte nicht automatisch aktualisiert werden. Die Anwendung
  wurde nicht gestartet. Eine Sicherung wurde unter `<Pfad>` erstellt. Bitte
  den Administrator mit dieser Sicherung und `<Logdatei>` kontaktieren.“
- **Fallback-DB (C):**
  „Es wird nicht die Standarddatenbank verwendet. Aktive Datenbank:
  `<Pfad>` (Typ: `<Typ>`). Bitte prüfen, ob dies beabsichtigt ist.“

### 5.4 Technische Details nicht im Normalfall

Nicht im Startdialog für normale Nutzer:

- Alembic-Revisionen und Versionsnummern,
- vollständige SQLite-/Alembic-Exceptions,
- PID/Instanz-Hash,
- vollständige Warnungslisten der Plausibilitätsprüfung.

Diese Informationen bleiben in `upgrade_report.txt`, im Log und im
Adminbereich verfügbar.

### 5.5 Bewertung „Erfolg = keine Meldung“

**Ja, mit den genannten Ausnahmen.** Für MANIFeST OU ist eine ruhige,
dialogarme Anwendung wichtig. Die bestehende Sidebar liefert bereits eine
gute, dauerhafte B-Information. Der größte Handlungsbedarf liegt nicht in
zusätzlichen Erfolgsmeldungen, sondern in:

- Entschärfung des blockierenden technischen Migrationsdialogs,
- verständlicheren Fehlerdialogen,
- Warnung bei stiller DB-Neuanlage im Upgrade-Fall,
- Warnung bei stillem Fallback auf eine nicht standardmäßige DB.

---

## 6. Grenzen und offene Punkte

- Die Analyse basiert auf dem aktuellen Code und den vorhandenen Tests; es
  wurden keine Fehlerfälle künstlich erzeugt und keine echten Daten verändert.
- Die Unterscheidung „Erstinstallation“ vs. „bestehende Installation mit
  fehlender DB“ ist derzeit nicht explizit modelliert; eine spätere Lösung
  müsste ein verlässliches Merkmal (Installationsmarker, vorhandene Backups,
  Setup-Kontext) definieren.
- Ob eine Migration fachlich relevante Daten ändert, ist nicht immer sicher
  automatisch klassifizierbar; die bestehende Plausibilitätsprüfung ist
  ausdrücklich unvollständig.
- „Erfolgreiche Migration“ ist kein reiner Erfolgsfall im Sinne von
  „unsichtbar“, weil Daten/Schema verändert werden; eine einmalige B/C-Info
  ist deshalb sinnvoll.
- Die Empfehlungen sind bewusst **ohne Umsetzung**; sie beschreiben die
  Zielkommunikation für eine spätere ACT-Phase.

