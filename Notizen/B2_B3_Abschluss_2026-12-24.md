# Projektabschluss B2/B3: SQLite-Fremdschlüssel und Datenbankintegrität

**Projekt:** manifest_fallschirm
**Abschlussdatum:** 24.12.2026
**Status:** Erfolgreich abgeschlossen, committet und gepusht

## 1. Ziel

Verbesserung der Zuverlässigkeit und Datenbankintegrität der
Flask-Anwendung manifest_fallschirm.

Insbesondere sollte die Zuordnung zwischen Loads und
historischen Preisperioden durch einen physischen
SQLite-Fremdschlüssel abgesichert werden.

Bestehende Loads, Rechnungen, Rechnungsnummern, Preise
und Preismatrixzuordnungen mussten vollständig erhalten bleiben.

Die Arbeiten bauen auf der abgeschlossenen Status- und
Fallschirmmietenbereinigung A bis A2.4.4 auf.

Gesicherter Vorgänger-Commit:

`6544cbb83296d87811529316c951258a16075051`

## 2. Durchgeführte Arbeiten

### B2: SQLite-Fremdschlüssel aktivieren

- Zentrale Aktivierung von `PRAGMA foreign_keys=ON`
  für SQLite-Verbindungen.
- Strengere Prüfung der Datenbankstruktur.
- Korrektur der Startup-Schemaergänzung für
  `load.pricing_model_id`.
- Entfernung von drei ungenutzten KU-Hilfsfunktionen.
- Keine Änderung der fachlichen Rechnungslogik.
- Keine Änderung der Fallschirmmietberechnung.
- Keine Änderung der Rechnungsnummerierung.

### B3.1: Fremdschlüssel-Migration entwickeln

Neue Alembic-Migration:

`20261223_b3_load_pricing_fk`

Vorgängerrevision:

`20261223_a2_4_4_label_cleanup`

Ziel:

`load.pricing_model_id → billing_price_period.id`

Die Migration umfasst:

- Strenge Schema- und Datenvorprüfung.
- Prüfung von Spalten, Indizes und Fremdschlüsseln.
- Prüfung vorhandener Referenzen.
- Prüfung der Datenintegrität.
- Kontrollierten Neuaufbau der SQLite-Tabelle `load`.
- Übernahme sämtlicher vorhandener Load-Daten.
- Erhaltung bestehender IDs und Referenzen.
- Dedizierten Migrationsrunner.
- Transaktions- und Rollback-Schutz.
- Abschließende Prüfung des Zielschemas.

Der Tabellenumbau wurde zunächst ausschließlich
auf isolierten Datenbanken erfolgreich getestet.

Ein Downgrade der B3-Migration ist bewusst gesperrt.

### B3.1a: Anwendungsstart korrigieren

Nach Einführung der B3-Migration entstand zwischenzeitlich
ein Startup-Problem.

Ursache:

Der normale Anwendungsstart versuchte, die neue
B3-Revision automatisch auszuführen.

Der Legacy-Tabellenumbau war jedoch aus Sicherheitsgründen
ausschließlich über den dedizierten Runner zulässig.

Die Korrektur bewirkte:

- Normaler Start mit dem bekannten Legacy-Schema möglich.
- B3 wird im genau definierten Legacy-Zustand aufgeschoben.
- Keine automatische Ausführung des Tabellenumbaus.
- Keine künstliche Änderung der Alembic-Version.
- Kein Alembic-Stamp als Umgehung.
- Unerwartete Schemata werden weiterhin abgelehnt.
- Nach erfolgter B3-Migration greift die Ausnahme nicht mehr.

Die fokussierte Abschlussprüfung ergab:

**24 Tests bestanden.**

Zusätzlich wurden vier zentrale Anwendungsseiten
auf isolierten Testdaten erfolgreich aufgerufen.

### B3.2: Entwicklungsdatenbank migrieren

Nach erfolgreicher Read-only-Vorprüfung wurde
die echte Entwicklungsdatenbank über den vorhandenen
dedizierten Runner migriert.

Datenbank:

`C:\manifest_fallschirm\data\database\manifest.db`

Freigegebener Ausgangs-SHA-256:

`d9f52b18120e53e4801c0a27505f83a1fc0c61aa224ef42a05779eeed7600964`

Migrationsergebnis:

- `rebuild=true`
- `committed=true`
- Physischer Preismatrix-Fremdschlüssel vorhanden.
- Alembic-Zielrevision erreicht.
- Bestehende Fremdschlüssel erhalten.
- Indizes erhalten.
- Keine temporäre B3-Tabelle verblieben.
- Keine Fremdschlüsselverletzungen.
- Datenbankintegrität erfolgreich geprüft.

SHA-256 unmittelbar nach der Migration:

`aaec2c7c0f9f1afec2463d845c1d505cc1178452345c231e39e874ff75820f3e`

Alle 27 Fachtabellen wurden vollständig verglichen.

**Es wurden keine unbeabsichtigten fachlichen Datenänderungen festgestellt.**

## 3. Klärung der zwischenzeitlichen Hash-Abweichung

Vor der Migration wurde eine Abweichung zwischen
einem früheren Datenbank-Hash und dem aktuellen
Entwicklungsbestand festgestellt.

Zur Klärung wurden die aktuelle Datenbank und
eine vorhandene Sicherung vollständig read-only verglichen.

Ergebnis:

- Alle 27 Fachtabellen identisch.
- Sämtliche aktiven Datensätze identisch.
- Schemaobjekte identisch.
- Rechnungen und Rechnungspositionen identisch.
- Preisperioden und Matrixzuordnungen identisch.
- Rechnungsnummern identisch.
- Personenstammdaten identisch.

Zwischen den beiden untersuchten Dateien unterschieden
sich lediglich 219 Bytes auf drei SQLite-Seiten.

Die Unterschiede lagen in:

- Technischen SQLite-Headerwerten.
- Einem ungenutzten Freeblock.
- Einem unbenutzten Seitenbereich.

Aktive Datenbankeinträge waren nicht betroffen.

Der konkrete Entstehungsweg dieser Unterschiede
konnte nicht abschließend nachgewiesen werden.

Der aktuelle Datenbankstand wurde anschließend
ausdrücklich als neue B3.2-Ausgangsbasis akzeptiert.

## 4. Manuelle Funktionsprüfung

Nach erfolgreicher Migration wurde die Anwendung
manuell über `run.py` gestartet.

Der Anwendungsstart verlief ohne sichtbaren
Migrations- oder Anwendungsfehler.

Erfolgreich geprüft wurden:

- PWA-Oberfläche
- Loadverwaltung
- Loadeditor
- Statusabfragen
- Preisverwaltung
- Rechnungsübersicht
- Einzelrechnungen 2026-223 und 2026-177
- Statistik
- Personenverwaltung
- Kontrolliertes Herunterfahren

Die aufgerufenen Seiten und APIs lieferten
die erwarteten HTTP-Antworten.

### Manueller Load-Test

Ein Test-Load mit ID 127 wurde angelegt
und anschließend über die Anwendung gelöscht.

Die abschließende Kontrolle bestätigte:

- Load 127 nicht mehr vorhanden.
- Keine LoadEntries zu Load 127.
- Keine verwaisten LoadEntries.
- Weiterhin 126 bestehende Loads.
- Bestehende Loads und LoadEntries unverändert.

Die Anwendung verwendet hierbei einen Hard-Delete
mit anschließender Tages-Neunummerierung.

Der manuelle Test führte zu einer Änderung des
Datenbank-Datei-Hashes, jedoch nicht zu einer
festgestellten unerwünschten Änderung der Bestandsdaten.

## 5. Abschließender Datenbankzustand

Entwicklungsdatenbank:

`C:\manifest_fallschirm\data\database\manifest.db`

Alembic-Version:

`20261223_b3_load_pricing_fk`

Letzter bestätigter SHA-256:

`104ed00c455d469dbe4c043ac64d4acedf50c232dfee44d7700f0a6cced07285`

### Integritätsprüfung

| Prüfung | Ergebnis |
|---|---|
| integrity_check | OK |
| foreign_key_check | Keine Verletzungen |
| B3-Schema-Preflight | target |
| Loads | 126 |
| LoadEntries | 548 |
| Rechnungen | 224 |
| Rechnungspositionen | 604 |
| Rechnungsnummerierung | Unverändert |
| Preisperiodenreferenzen | Gültig |
| Test-Load 127 | Vollständig entfernt |
| Verwaiste LoadEntries | Keine |
| B3-Temp-Tabelle | Nicht vorhanden |

### Physische Fremdschlüssel der Tabelle load

1. `pricing_model_id → billing_price_period.id`
2. `aircraft_id → aircraft.id`
3. `airfield_id → flugplatz.id`

Neue SQLAlchemy-Verbindungen aktivieren
die SQLite-Fremdschlüsselprüfung.

Kontrollwert:

`PRAGMA foreign_keys = 1`

## 6. Schutz bestehender Rechnungen und Preiszuordnungen

Besonders wichtig war der Erhalt sämtlicher
verbindlicher historischer Abrechnungsdaten.

Abschließend bestätigt:

- 224 bestehende Rechnungen unverändert.
- 604 Rechnungspositionen unverändert.
- Rechnungsnummern unverändert.
- Keine doppelten öffentlichen Rechnungsnummern.
- Keine Rechnungen ohne endgültige Nummer.
- Historische Preismatrixzuordnungen erhalten.
- Keine ungültigen Preisperiodenreferenzen.
- Personenstammdaten unverändert.
- Keine fachliche Neuberechnung durchgeführt.

Die öffentliche Rechnungsnummerierung bleibt
von der technischen Rechnungs-ID getrennt.

Die jährliche Rechnungsnummerierung beginnt
weiterhin bei 1.

## 7. Datensicherung

Vor B3.2 wurde eine vollständige manuelle
Sicherungskopie des Entwicklungsordners angelegt.

Die folgende Datenbanksicherung enthält den
freigegebenen Ausgangsstand vor der Migration:

`C:\manifest_fallschirm\data\backup\manifest_2026-12-24_01-42-57.db`

SHA-256 dieser Sicherung:

`d9f52b18120e53e4801c0a27505f83a1fc0c61aa224ef42a05779eeed7600964`

Die Sicherung wurde während B3.2 nicht verändert.

Die während der Entwicklung angesammelten
Datenbanksicherungen wurden anschließend
beziehungsweise zuvor manuell bereinigt.

Im Entwicklungsordner verblieben drei
Datenbanksicherungen.

Es wurden keine Produktionsdatenbanken migriert.

## 8. Git-Abschluss

Branch:

`nuitka-installer-hardening`

Commit:

`fb9f70d3bb4b5e983636125266b487331ccb183c`

Commit-Nachricht:

`SQLite-Fremdschlüssel und sichere B3-Migration abgeschlossen`

Genau acht Projektdateien wurden committet:

1. `app/__init__.py`
2. `app/helpers/db_migrations.py`
3. `app/routes/billing.py`
4. `app/services/billing_service.py`
5. `migrations/versions/20261223_b3_load_pricing_fk.py`
6. `tests/migration_cases/test_20261223_b3_load_pricing_fk.py`
7. `tests/test_b2_sqlite_integrity.py`
8. `tests/test_b31a_startup.py`

Der Push erfolgte erfolgreich auf:

`origin/nuitka-installer-hardening`

Abschließender Git-Zustand:

- Lokaler HEAD entspricht dem Remote-Commit.
- Remote-Tracking-Branch synchron.
- Vor-/Rückstand 0/0.
- Git-Worktree sauber.
- Git-Index leer.
- Keine ausstehenden Änderungen.
- Keine Datenbanken oder Sicherungen versioniert.

## 9. Abschlussbewertung

Die Arbeiten B2/B3 wurden erfolgreich abgeschlossen.

Erreicht wurden:

- Funktionierender Anwendungsstart.
- Zentrale Aktivierung der SQLite-Fremdschlüsselprüfung.
- Physischer Fremdschlüssel für die Preismatrixzuordnung.
- Übereinstimmung zwischen SQLAlchemy-Modell und
  physischem Datenbankschema hinsichtlich dieses FKs.
- Erhaltung der vorhandenen Loads und LoadEntries.
- Erhaltung sämtlicher bestehender Rechnungen.
- Unveränderte Rechnungsnummerierung.
- Erhaltung historischer Preiszuordnungen.
- Erfolgreiche Datenbankmigration.
- Erfolgreiche manuelle Funktionsprüfung.
- Abschließend bestätigte Datenbankintegrität.
- Erfolgreicher Git-Commit und Push.

### Abschließende Entscheidung

**Der Entwicklungsabschnitt B2/B3 ist abgeschlossen.**

Weitere Migrationen, umfangreiche Testläufe oder
zusätzliche Refaktorierungen sind für diesen
Abschluss nicht erforderlich.

Der erreichte Entwicklungsstand bildet die
neue Grundlage für die weitere Arbeit an
`manifest_fallschirm`.
