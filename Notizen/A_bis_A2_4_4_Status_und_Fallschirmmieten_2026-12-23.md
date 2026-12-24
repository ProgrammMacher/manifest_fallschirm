# Abschluss A bis A2.4.4
## Statusbereinigung, Fallschirmmieten und Datenbankkonsistenz

**Projekt:** manifest_fallschirm
**Abschluss:** 23.12.2026
**Status:** Erfolgreich abgeschlossener fachlicher Stand; Beleggrenzen sind in den Abschnitten 2, 3, 9, 10 und 12 ausdrücklich markiert.

### 1. Ausgangslage und Ziel

Ziel war eine zuverlässig funktionierende Anwendung
mit einheitlichen Statuscodes, verständlichen
Bezeichnungen, sauberem Anwendungscode und einer
konsistenten Entwicklungsdatenbank.

Historische und nicht mehr benötigte Statusdefinitionen
sollten aus der aktiven Fachlogik entfernt werden.

Vorhandene Loads, Rechnungen, Rechnungsnummern,
Preise und historische Preismatrixzuordnungen
mussten erhalten bleiben.

**Beleggrundlage:** Der fachliche Abschluss-Commit
`6544cbb83296d87811529316c951258a16075051`, seine
62 geänderten Dateien, die Migrationen
`20261223_a2_status_cleanup` und
`20261223_a2_4_4_label_cleanup`, der vorhandene
Anwendungscode und die versionierten Regressionstests.
Für diese Dokumentation wurden keine Datenbank geöffnet,
keine Migration ausgeführt und keine Tests gestartet.

### 2. Bereinigung historischer Statuscodes

Die zentrale Registry in `app/helpers/status_code.py`
enthält 20 eindeutige offizielle Sprungstatus:

`Verein`, `Partner-Verein`, `Gast`, `Lehrer`,
`Aff-Lehrer`, `Schüler`, `Schüler Ek 1`,
`Schüler Ek 2`, `Schüler Ergänz 4`, `Schüler GK 6`,
`Schueler-Aff-1`, `Schueler-Aff-2`, `G-TD`,
`G-TD-Video`, `TD`, `Video`, `Mitflieger`,
`Auffüller Verein`, `Auffüller Gast` und
`Auffüller Partner-Verein`.

Technische Miet-/Orga-Codes werden davon getrennt
behandelt. `app/constants.py` bezieht die Fachgruppen
inzwischen aus dieser zentralen Registry, statt sie
in mehreren Dateien unabhängig zu pflegen.

#### Nachgewiesene Kanonisierung und Bereinigung

| Ausgangscode beziehungsweise Variante | Verbindlicher Zielcode und sichtbarer Text | Nachgewiesener Geltungsbereich |
|---|---|---|
| `AFF-LEHRER`, auch Unterstrichvariante | Code `Aff-Lehrer`, Label `AFF-Lehrer` | A2.2 aktualisiert die vorhandene Statusdefinition unter Erhalt von ID und MwSt-Satz. |
| `SCHUELER-AFF-1`, auch Unterstrichvariante | Code `Schueler-Aff-1`, Label `Schüler-AFF-1` | A2.2 aktualisiert Code und Label der Statusdefinition; der historische MwSt-Satz bleibt erhalten. |
| `SCHUELER-AFF-2`, auch Unterstrichvariante | Code `Schueler-Aff-2`, Label `Schüler-AFF-2` | Wie AFF-1; keine stille Angleichung der historischen MwSt-Werte. |
| `Schueler_Ek1` | `Schüler Ek 1` | Doppelte Alias-Preiszeilen in Periode 2 werden nur bei vorhandenem kanonischem Datensatz und identischem Preis/KU-Kontext entfernt. |
| `Schueler_Ek2` | `Schüler Ek 2` | Gleicher kontrollierter Geltungsbereich wie Ek1. |
| `Schueler_Gk6` | `Schüler GK 6` | Gleicher kontrollierter Geltungsbereich wie Ek1/Ek2. |

Die A2.2-Migration bricht bei Zielkonflikten,
fehlenden kanonischen Preisen, abweichenden Preisen
oder KU-Basis und bei Fachreferenzen ab, statt Daten
zu schätzen oder zu überschreiben. Ihr Downgrade
stellt abgeschaffte Aliasse nicht automatisch wieder her.

#### Weitere aus aktiven Fachgruppen entfernte Codes

`Lehrer Ek 1`, `Lehrer Ek 2`, `Lehrer GK 6` und
`Auffüller Lehrer` sind nicht mehr Bestandteil der
offiziellen Registry beziehungsweise der aktiven
Lehrer-/Mitgliedsgruppen. Der Commit entfernt außerdem
`TD-Vereins-Schirm` aus den Tandemmaster-Gruppen.
Für diese Lehrervarianten ist im A2.2-Migrationscode
kein eigener Datenbank-DELETE belegt; der nachgewiesene
Eingriff betrifft hier die aktiven Codegruppen und
Schreibpfade, nicht eine behauptete zusätzliche
Datenbanklöschung.

Zahlreiche frühere Alias-Schreibweisen, darunter
`AFF-LEHRER`, `SCHUELER-AFF-1`, `Videomann`,
`PARTNERVEREIN`, `TANDEMMASTER`, `G TD` und
abweichende Groß-/Klein- oder Trennzeichenformen,
werden nicht mehr still in einen aktiven Fachcode
umgewandelt. `normalize_status_code` entfernt nur
äußere Leerzeichen. Das ist eine Änderung der
Normalisierungs- und Schreiblogik, nicht der Beleg,
dass jede dieser Schreibweisen früher eine eigene
Datenbankdefinition besessen hätte.

#### Verbindliche Beispiele und Schreibschutz

- Interner Code `Aff-Lehrer` → sichtbare Bezeichnung `AFF-Lehrer`.
- Interner Code `Schueler-Aff-1` → `Schüler-AFF-1`.
- Interner Code `Schueler-Aff-2` → `Schüler-AFF-2`.
- `Video` wird einheitlich als `Video` bezeichnet.

`status_code_write_error` lässt für normale Sprungstatus
nur die exakten offiziellen Codes zu. LoadEntry-ORM,
Preisverwaltung, Matrixkopie und Seed-Pfade lehnen
abgeschaffte beziehungsweise nichtkanonische Codes ab.
Dadurch dürfen alte Sprungstatus nicht erneut als
aktive Fachdefinitionen eingeführt werden. Technische
Miet-/Orga-Codes bleiben ein separat validierter
Definitionsbereich.

### 3. Entfernung von TD-Vereins-Schirm

Der historische Sonderstatus TD-Vereins-Schirm wurde
als eigenständiger Sprungstatus entfernt. Die A2.2-Migration
erkennt kompakte Schreibvarianten über die Schlüssel
`TDVEREINSCHIRM`, `TDVEREINSSCHIRM`,
`TDVEREINSSCHIRMS`, `TDVERREINSCHIRM` und
`TDVERREINSSCHIRM`; Groß-/Kleinschreibung sowie
Bindestriche, Unterstriche und Leerzeichen werden dafür
normalisiert.

Der nachgewiesene Datenbank-Eingriff betrifft Zeilen in
`status_definitions`, `billing_price` und
`billing_orga_rule`. Vor dem Löschen prüft die Migration
Fremdschlüssel und Code-Referenzen in LoadEntries,
Rechnungspositionen, Kursen und Sonderstatus. Bei einer
solchen Referenz bricht sie mit Rollback ab. Es werden
keine LoadEntries oder Rechnungspositionen allein zur
Ermöglichung der Bereinigung umgeschrieben oder gelöscht.

In den aktiven Codepfaden wird TD-Vereins-Schirm nicht
auf `TD` abgebildet. Die offizielle Registry, die
Statuslisten, die Höhenabfrage, LoadEntry-Validierung,
Preisverwaltung und Matrixkopie weisen die alten
Varianten zurück. Die fachliche Abbildung erfolgt
stattdessen über:

- Sprungstatus `TD`;
- gegebenenfalls aktivierte Schirmmiete mit
  Mietkategorie `tm`.

Ein zusätzlicher Vereins-TD-Status ist nicht erforderlich.
Die versionierten TD-Tests unterscheiden einen TD-Sprung
ohne Miete, der nur eine Sprungposition erzeugt, von einem
TD-Sprung mit `gear_rental=True`, der eine separate
Position `Fallschirmmiete Tandemmaster` erhält.

**Nicht unabhängig nachgewiesen:** Die Vorgabe nennt
47 vorhandene TD-Sprünge ohne Schirmmiete. Diese Anzahl
ist im Abschluss-Commit, in den Migrationen, im
Schema-Fixture und in den vorhandenen Markdown-Notizen
nicht belegt. Sie wird deshalb nicht als verifizierter
Datenbankbestand ausgegeben. Eine Datenbankabfrage zur
nachträglichen Bestätigung war nicht Bestandteil dieses
Auftrags. Die ältere Betriebsnotiz vom 03.08.2026
beschreibt außerdem einen früheren Bereinigungsstand
und ist nicht der maßgebliche Nachweis für den
späteren A2.4.4-Endstand.

### 4. Vereinheitlichung der Fallschirmmieten

Es existieren genau vier technische Mietkategorien.
Die folgende Tabelle gibt die im Modell `BillingConfig`
hinterlegten Standardwerte wieder; Preise und Grenzen
sind konfigurierbar und werden nicht als unveränderliche
Konstanten behandelt.

| Kategorie | Bruttomiete (Standard) | Tagesmaximum (Standard) |
|---|---:|---:|
| `member` | 15 EUR | 3 |
| `partner_member` | 15 EUR | 3 |
| `guest` | 20 EUR | 3 |
| `tm` | 25 EUR | 50 |

Die zentralen sichtbaren Bezeichnungen lauten:

- `member` → Fallschirmmiete Verein
- `partner_member` → Fallschirmmiete Partnerverein
- `guest` → Fallschirmmiete Gast
- `tm` → Fallschirmmiete Tandemmaster

`app/routes/pricing.py` validiert vor dem Speichern alle
vier Preis-/Cap-Paare. `_validated_rent_price` verlangt
einen endlichen positiven Bruttobetrag;
`_validated_rent_cap` verlangt eine ganze Zahl >= 1 und
lehnt boolesche Werte, Dezimalbrüche und ungültige
Texte ab. Die zugehörigen MwSt-Felder bleiben ebenfalls
konfigurierbar.

Das technische Modellfeld heißt weiterhin `gear_rental`.
Im Loadeditor lautet der Formularname pro Sitzplatz
`seat_<n>_gear_rental`; der sichtbare Text lautet Fallschirmmiete.

### 5. Mietberechtigung

Die Miete wird nicht allein aus einem Personen-Role-Flag
abgeleitet. Verbindlich sind der konkrete
`LoadEntry.status_code`, das Feld `gear_rental` und –
für die normalen Kategorien – die Personenmerkmale.

- `Video`, `Lehrer` und `Aff-Lehrer` können bei
  aktiviertem `gear_rental` Fallschirmmiete auslösen.
  Sie besitzen keine eigenen Mietkategorien.
- Bei normalen Status entscheidet `_person_main_status`
  in der Reihenfolge Tandemgast, Partner-Verein,
  Vereinsmitglied, Gast über `guest`, `partner_member`
  oder `member`.
- `TD` verwendet ausschließlich die Kategorie `tm`,
  unabhängig davon, ob die Person zusätzlich als
  Vereinsmitglied oder Partnerverein eingeordnet wäre.
- `Schüler`, `Schüler Ek 1`, `Schüler Ek 2`,
  `Schüler Ergänz 4`, `Schüler GK 6`,
  `Schueler-Aff-1` und `Schueler-Aff-2` bleiben
  ausgeschlossen, auch bei erzwungenem `gear_rental`.
- `G-TD`, `G-TD-Video` und `Mitflieger` bleiben als
  Tandemgäste ausgeschlossen.
- Technische, sonderstatusbezogene und unbekannte Codes
  werden nicht erraten. Fehlt der Personenkontext,
  wird keine Ersatzkategorie erzeugt.

Ohne `gear_rental=True` ist `_is_rent_eligible` falsch;
eine bestehende Kategorie allein löst also keine Miete aus.

### 6. Chronologische Tageshöchstgrenzen

Der Gruppierungsschlüssel in `_calculate_rent_lines` lautet:

`person_id + Load.actual_time.date() + Mietkategorie`

Die chronologische Reihenfolge innerhalb dieser Gruppe lautet:

1. `Load.actual_time`
2. `Load.id`
3. `LoadEntry.id`

Für mietberechtigte Entries ohne `actual_time` wird ein
konfigurationsbezogener Fehler ausgelöst. `created_at`,
`scheduled_time` und die technische Erfassungsreihenfolge
steuern die Mietauswahl nicht. Auch ein zusätzlicher
Sprungstatus innerhalb derselben Mietkategorie erzeugt
keinen eigenen Cap.

Die Begrenzung wird je Person, Tag und Mietkategorie
genau einmal angewandt. Erst nach der Auswahl der
begrenzten Entries erfolgt die Gruppierung nach dem
effektivem MwSt-Satz. Gemischte Steuersätze vervielfachen
das gemeinsame Tagesmaximum daher nicht.

Finale Rechnungs-Snapshots werden über
`_billed_rent_snapshots` und `_rent_counts_from_snapshots`
auf denselben Schlüssel aggregiert. Offene Entries erhalten
nur das nachweisbare Rest-Cap. Eine rückwirkende Entry,
die die chronologische Auswahl bereits abgerechneter
Positionen verändern würde, erzeugt einen
`retroactive_cap`-Konflikt, statt die History still zu
verändern. Unvollständiger historischer Kollisionskontext
wird separat als `incomplete_billed_context` gemeldet.

### 7. Mehrwertsteuer und Kleinunternehmerregelung

- Mietpreise sind Bruttopreise; Netto und MwSt werden
  mit `split_gross_into_net_and_vat` daraus abgeleitet.
- `get_entry_vat_rate` verwendet den exakten
  LoadEntry-Status und die passende aktive
  Statusdefinition. Video kann dadurch eine andere
  steuerliche Behandlung besitzen als normale
  Vereinssprünge.
- `_is_ku_active_for_entry` wertet zuerst die
  rechnungsbezogenen KU-Flags für TD, Video und
  AFF-Lehrer aus; ohne Rechnungskontext dienen die
  Personen-Defaults als Grundlage. Ein aktiver
  KU-Fall führt zu 0 % MwSt.
- Die MwSt-Gruppierung erfolgt erst nach der gemeinsamen
  Cap-Auswahl. Unterschiedliche effektive Steuersätze
  teilen die bereits begrenzte Menge auf, ohne das
  Tagesmaximum mehrfach auszulösen.

Im gemeinsamen Cap-, Vorschau- und Statistikpfad
bleiben finale Miet-Snapshots unverändert. Separate
Funktionen für DEV-Neuberechnung und
`recalculate_invoice_ku_tax` existieren weiterhin; ihre
Existenz ist nicht als stillschweigende Neuberechnung jeder
historischen Rechnung zu verstehen. KU-Steuerwerte können
an noch nicht versendeten Belegen aktualisiert werden.
Nach `email_sent_ok=True` ist die KU-Änderung gesperrt.

### 8. Rechnungen und Statistik

Rechnungsvorschau, Finalisierung und Statistik verwenden
die gemeinsame Berechnung in `_calculate_rent_lines` und
`compute_extras_for_entries`. Offene Mietvorgänge werden
dabei live mit dem verbleibenden Cap berechnet. Bereits
abgerechnete Mietpositionen werden aus finalen
Rechnungs-Snapshots gelesen und nicht allein aufgrund des
technischen `billed`-Flags neu bestimmt.

Doppelte Ausgaben werden auf zwei Ebenen vermieden:

- `_select_rent_snapshots_for_entries` dedupliziert
  Snapshots über `InvoiceItem.id`.
- Beim Live-Anteil werden die LoadEntry-IDs bereits
  enthaltener Snapshots ausgeschlossen; die Snapshots
  liefern zugleich die bereits verbrauchten Cap-Zähler.

Die A2.4-Regressionen vergleichen Vorschau, Rechnung und
Statistik auf übereinstimmende Kategorien, Anzahlen,
Brutto-, Netto- und MwSt-Werte. Ein wiederholter
Finalisierungsaufruf lässt Nummer und Positions-IDs
unverändert und erzeugt keine zweite aktive Rechnung.

Für die Statistik ist zusätzlich ausdrücklich getestet,
dass HTML, das an die PDF-Erzeugung übergebene HTML, CSV
und XLSX dieselben Miet-Snapshots und Rechnungslabels
verwenden. Der PDF-Test prüft das erzeugte HTML und den
PDF-Aufruf; er ist kein zusätzlicher Beleg für ein
unabhängig geprüftes binäres PDF-Layout. Die separaten
Rechnungslisten-CSV-/XLSX-Routinen sind im Commit
enthalten, für sie wird hier kein gesondertes
Abnahmeergebnis behauptet.

Historische Rechnungen werden im gemeinsamen
Cap-/Statistikpfad nicht neu berechnet. Die separat
vorhandene, ausdrücklich als DEV gekennzeichnete
Neuberechnungsfunktion ist davon zu unterscheiden und
wurde für diese Dokumentation nicht ausgeführt.

### 9. Bereinigung sichtbarer Bezeichnungen

Die zentralen Labels vereinheitlichen:

- `Video` statt `Videomann`;
- `AFF-Lehrer`, `Schüler-AFF-1` und `Schüler-AFF-2`;
- `Fallschirmmiete Verein`, `Fallschirmmiete Partnerverein`,
  `Fallschirmmiete Gast` und `Fallschirmmiete Tandemmaster`.

Die A2.4.4-Migration ändert ausschließlich vier Labels
in `status_definitions`:

| ID | Code | Früheres Label | Neues Label |
|---:|---|---|---|
| 7 | `Video` | `Videomann` | `Video` |
| 16 | `Miete Verein` | `Miete Fallschirm Verein (max. 45 €/Tag)` | `Fallschirmmiete Verein` |
| 17 | `Miete Gast` | `Miete Fallschirm Gast (max. 60 €/Tag)` | `Fallschirmmiete Gast` |
| 18 | `Miete Tandemmaster` | `Miete Fallschirm Tandemmaster (ohne Maximalgrenze)` | `Fallschirmmiete Tandemmaster` |

Codes, IDs, MwSt-Sätze und alle übrigen Zeilen bleiben
bei dieser Migration unverändert. Bereits korrigierte
Labels sind ein No-op; unerwartete Codes, Labels oder
fehlende Zeilen lösen einen Rollback aus.

Seed- und Preis-Seed-Pfade verwenden die offiziellen
Codes ohne Duplikate. Die aktiven Schreibpfade verhindern
die erneute Anlage oder Reaktivierung nichtkanonischer
Definitionen und erzwingen bei AFF auch das zentrale Label.

Rechnungsanzeigen verwenden `compose_invoice_label`
beziehungsweise `format_invoice_label` und leiten die
sichtbare Nummer aus Rechnungsjahr und `seq_number` ab,
nicht aus `invoice.id`. Die Statistik übernimmt diese
zentrale Bezeichnung über `_format_statistics_invoice_label`.
**Nicht eindeutig nachgewiesen:** Eine konkrete historische
Doppelprefix-Instanz ist im untersuchten Commit-Diff nicht
eindeutig belegt. Dokumentiert wird daher die nachweisbare
Zentralisierung der Labelbildung, nicht eine erfundene
Einzelkorrektur.

`_parse_rent_description` liest alte und neue automatische
Mietbeschreibungen, einschließlich früherer Präfixe und
Labelzusätze. Dadurch bleiben historische
Rechnungsbeschreibungen lesbar, ohne ihren gespeicherten
Text umzuschreiben. Eindeutig nicht interpretierbare
Angaben werden als kontrollierter Konflikt gemeldet.

### 10. Entwicklungsdatenbank und Speicherort

Verbindlich untersuchte Entwicklungsdatenbank:

`C:\manifest_fallschirm\data\database\manifest.db`

Die Datenbank unter

`C:\ProgramData\ManifestFallschirm\data\database\manifest.db`

war ausdrücklich nicht Gegenstand dieser Arbeiten und
wurde dafür weder geöffnet noch verändert.

Die Pfadhistorie wird getrennt nach Codebeleg
dokumentiert:

1. **Ursprünglicher Entwicklungspfad:** Vor Commit
   `a552d19b` gab `select_database_path(..., project_development=True)`
   `Path(project_root) / "data" / "manifest.db"` zurück.
    Damit ist `C:\manifest_fallschirm\data\manifest.db`
    als ursprünglicher Codepfad nachgewiesen.

2. **Tatsächlich durchgeführte Codeänderung:** Commit
   `a552d19b` („Datenbank: Pfadverwaltung,
   Schutzmechanismen und Upgrade verbessern“) führte
   `app/helpers/database_paths.py` ein und änderte die
   Projektauswahl auf `data/database/manifest.db`.
   Der alte Pfad blieb als Legacy-Fallback erhalten.
   Diese Änderung gehört nicht zum späteren Commit
   `6544cbb8`. Eine physische Verschiebung oder Kopie
   der Datenbankdatei ist aus dem Git-Diff nicht
   nachweisbar und wird nicht behauptet.

3. **Verbindlicher aktueller Entwicklungspfad:**
   `development_database_path` bildet
   `<project_root>/data/database/manifest.db`.
   `run.py` ruft `create_app(project_development=True)`
   auf. Existiert die neue Datei, hat sie Vorrang;
   andernfalls wird eine vorhandene Legacy-Datei
   `data/manifest.db` verwendet, damit kein leerer
   Neubestand deren Platz einnimmt.

4. **Abgrenzung zur installierten Anwendung:**
   `program_data_database_path` bildet standardmäßig
   `C:\ProgramData\ManifestFallschirm\data\database\manifest.db`.
   Auch hier bleibt `data/manifest.db` als Legacy-Fallback
   vorgesehen. Projektentwicklung und installierter
   Betrieb verwenden damit getrennte Datenwurzeln.

5. **Schutz vor versehentlichem Zugriff auf eine andere
   Datenbank:** `MANIFEST_DB_PATH` und
   `selected_database` ermöglichen eine ausdrückliche
   Pfadwahl. Bei mehrdeutigen Kandidaten außerhalb des
   Projektentwicklungsmodus wird `DatabaseChoiceRequired`
   ausgelöst. Die Standarddatenbank hat Vorrang, bis eine
   Legacy-Datei vorhanden ist; `:memory:` bricht vor jeder
   Kandidatensuche ab. Die strikte Testisolierung in
   `tests/conftest.py` verlangt temporäre Pfade und
   blockiert `project_development=True` sowie Live-DB-
   Umgebungen. Die Repository-Regeln behandeln die
   genannten Entwicklungs- und Produktionsdatenbanken
   zusätzlich als read-only Echtdatenbestände.

### 11. Schutz historischer Daten

Die A2-Migrationen enthalten keine DML auf `load`,
`load_entry`, `invoice` oder `invoice_item`. Ihre
Löschungen beschränken sich auf die ausdrücklich
geprüften Status-, Preis- und Orga-Zeilen. Fachreferenzen
auf abgeschaffte Codes führen zum Abbruch statt zu einer
stillen Umschreibung der History. Die Migrationstests
vergleichen Schema und Daten vollständig und prüfen den
Rollback bei Konflikten.

- Bestehende Loads und LoadEntries bleiben im
  nachgewiesenen Migrationsumfang erhalten.
- Bestehende Rechnungen und Rechnungspositionen werden
  von den A2-Datenmigrationen nicht verändert.
- Rechnungsnummern und technische Rechnungs-IDs werden von
  diesen Migrationen nicht geändert oder künstlich neu
  vergeben; eine nachträgliche fachliche Umnummerierung
  ist nicht enthalten. Rechnungspositionen werden dort
  nicht neu berechnet.
- Historische Preismatrixzuordnungen bleiben bindend:
  `get_load_work_period` liest die am Load gespeicherte
  `pricing_model_id` und wählt keine Ersatzmatrix.
- Im gemeinsamen Cap-/Statistikpfad bleiben finale
  Miet-Snapshots und ihre Steuerwerte erhalten. Die
  separate DEV-Neuberechnungsfunktion wurde nicht
  ausgeführt.

`_next_invoice_number_for_year` und
`_assign_invoice_number` sind zwischen Parent und
Abschluss-Commit unverändert. Die öffentliche Nummer
wird genau einmal vergeben und danach nicht verändert.
Pro Jahr beginnt sie bei 1; der Code kommentiert keine
Lückenfülle, außer dass nach dem DEV-Löschen der höchsten
Nummer diese wieder die nächste freie Nummer sein kann.
Für eine bereits nummerierte alte Rechnung ohne
`invoice_year` wird beim Finalisieren das Jahr aus
`created_at` abgeleitet; `seq_number` bleibt davon
unberührt. Eine pauschale Aussage, dass niemals ein
Anzeigejahr ergänzt wird, wäre daher zu weit.

Der Unique-Index `ux_invoice_year_seq` sichert die
Kombination aus Rechnungsjahr und Nummer. Technische
`invoice.id` und die öffentliche Rechnungsnummer erfüllen
unterschiedliche Funktionen.

### 12. Abschlussprüfung

**Vom Auftrag vorgegebener Abschlussstand:** 409 bestandene
fokussierte Tests. Ein eigenständiger Testbericht, der
diese Zahl im Abschluss-Commit oder in den vorhandenen
Notizen belegt, wurde nicht gefunden. Die Zahl wird deshalb
als Auftragsangabe gekennzeichnet und nicht als in diesem
Dokumentationslauf erneut verifiziertes Ergebnis ausgegeben.
Es wurden keine Tests ausgeführt.

Unabhängig davon ist die im Commit versionierte
Testabdeckung selbst code-seitig nachgewiesen:

- `test_20261223_a2_status_cleanup.py`: erfolgreicher
  Cleanup, No-op bei Wiederholung, MwSt-Erhalt und
  vollständiger Rollback bei Konflikten/Referenzen.
- `test_20261223_a2_4_4_label_cleanup.py`: vier Labels,
  No-op, Downgrade/Upgrade und Rollback bei Abweichungen.
- `test_status_code_normalization.py` und
  `test_status_write_paths.py`: offizielle Registry,
  abgelehnte Aliasse und geschützte Schreibpfade.
- `test_td_canopy_rent_a21.py`: TD ohne/mit Miete,
  separate Mietposition, Cap und periodenbezogene KU-Werte.
- `test_canopy_rent_a24.py`: vier Kategorien,
  Berechtigungen, chronologische Caps, gemischte MwSt,
  KU-Overrides, Snapshots, Vorschau/Finalisierung/
  Statistik sowie HTML/PDF-HTML/CSV/XLSX.

Die Existenz dieser Tests ist ein Beleg für die
versionierte Abdeckung, nicht für einen neuen Testlauf.
Weitere zusätzliche Abnahmeergebnisse werden nicht
behauptet.

### 13. Git-Abschluss

Branch:

`nuitka-installer-hardening`

Commit:

`6544cbb83296d87811529316c951258a16075051`

Commit-Nachricht:

`Statuscodes und Fallschirmmieten vereinheitlicht`

Der Commit enthält nach `git diff-tree` genau **62 Dateien**.
Er ist in `origin/nuitka-installer-hardening`
enthalten; damit ist auch sein Push in die gemeinsame
Remote-Historie nachgewiesen. Die Dateiliste enthält
**keine** Datenbank-, SQLite- oder Sicherungsdatei.

### 14. Fachliches Ergebnis

Die Arbeiten A bis A2.4.4 sind im vorgegebenen
fachlichen Abschlussstand abgeschlossen. Im nachgewiesenen
Code- und Migrationsumfang wurden erreicht:

- Einheitliche Statuscodes und zentrale Labels.
- Entfernung historischer Sonderstatusdefinitionen aus
  den aktiven Fachpfaden.
- Kontrollierte Entfernung von TD-Vereins-Schirm ohne
  stillschweigende Umschreibung fachlicher Referenzen.
- Einheitliche AFF- und Video-Bezeichnungen.
- Vier verbindliche Fallschirmmietkategorien.
- Nach LoadEntry-Status und Personenkontext differenzierte
  Mietberechtigung.
- Chronologische Tageshöchstgrenzen je Person, Tag und
  Kategorie.
- MwSt-Aufteilung erst nach der Cap-Auswahl und
  rechnungsbezogene KU-Overrides.
- Gemeinsame Berechnungsbasis für Vorschau, Rechnung und
  Statistik einschließlich der geprüften Exportpfade.
- Erhaltene historische Rechnungs-Snapshots und
  unveränderte Rechnungsnummern.
- Nachgewiesene code-seitige Trennung von Entwicklungs-
  und Installationsdatenbank einschließlich Legacy-
  Fallbacks und Zugriffsschutz.
- Gesicherter Git-Stand in Commit `6544cbb8` und im
  Remote-Branch.

Die in den Abschnitten 2, 3, 9, 10 und 12 genannten
Beleggrenzen bleiben Bestandteil dieses Abschlusses:
Insbesondere werden die 47er-Angabe, der eigene
409er-Testbericht, eine konkrete Doppelprefix-Instanz
und eine physische Datenbankdatei-Verschiebung nicht
als unabhängige Tatsachen ausgegeben.

Der fachliche Bereinigungsstand bildet die Grundlage
für die anschließenden technischen Arbeiten B1 bis B3.
