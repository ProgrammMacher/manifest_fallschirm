# Sonderstatus als Preis-Override

## Phase 1 — Analyse und Datenmodell

### Architekturentscheidung

Ein Sonderstatus ist ein eigenständiger Preis-Override und kein Eintrag in
`StatusDefinition`. Die normale Statusklassifikation bleibt auf
`LoadEntry.status_code` und `status_definition_id` aufgebaut. Regeln für
Lehrer, AFF, Tandem, Schirmmiete, Orga und Berechtigungen lesen weiterhin
ausschließlich den normalen Status.

Die Preisermittlung bleibt zentral in
`BillingService.calculate_price_for_entry`: Gibt es am Load-Eintrag einen
Sonderstatus, wird dessen Preis für die Höhe und das am Load fixierte
Preismodell verwendet. Andernfalls gilt der bestehende Lookup über
`status_code`. Der Override betrifft den Bruttopreis; MwSt-, KU- und
Gutschriftenregeln bleiben an den normalen Status gebunden.

### Datenmodell

| Entität | Zweck |
|---|---|
| `PricingSpecialStatus` | Globaler Name, optionale Beschreibung und `is_active`; unbenutzte Datensätze dürfen gelöscht werden |
| `PricingSpecialStatusPrice` | Preis je Sonderstatus, Preisperiode und Sprunghöhe; eindeutiger Schlüssel pro Kombination |
| `LoadEntry` | Nullable Sonderstatus-FK; der offizielle `status_code` bleibt unverändert |
| `InvoiceItem` | Nullable Sonderstatus-FK und Namenssnapshot zur dauerhaften Verwendungserkennung |

Load-Einträge erhalten zusätzlich einen Namenssnapshot, damit eine spätere
Umbenennung die gespeicherte Load-Anzeige nicht rückwirkend ändert. Bei
Load-Abschluss wird der aufgelöste Sonderpreis als Snapshot gespeichert.
Rechnungspositionen behalten ihre bereits vorhandenen Betrags- und
Beschreibungssnapshots; die Beschreibung nennt künftig den Sonderstatus und
den normalen Personenstatus.

### Auswirkung auf Preisermittlung

* Sonderstatus gesetzt: Sonderstatuspreis aus `Load.pricing_model_id` und
  `LoadEntry.height_m`.
* Kein Sonderstatus: unverändert der bisherige Preis aus normalem Statuscode,
  Höhe und Preisperiode.
* Sonderstatus ändert weder `status_code` noch Statusdefinition, Blockbildung,
  Farben oder Regeln.
* Die MwSt und KU-Eignung bleiben die des normalen Status. Das ist die
  fachliche Abgrenzung des ausschließlich monetären Preis-Overrides.
* Das Kopieren einer Preisperiode kopiert auch deren Sonderstatuspreise.

### Historische Sicherheit, Risiken und Migration

Die Migration ist additiv: zwei neue Tabellen und nullable LoadEntry-Spalten.
Bestehende Loads, Load-Einträge, Preiszeilen und Rechnungen werden nicht
aktualisiert. Alle bisherigen Load-Einträge haben damit keinen Sonderstatus
und folgen weiterhin dem alten Preis-Lookup.

Sonderstatuspreise werden gegen Änderungen gesperrt, sobald ein abgeschlossener
Load oder eine nicht stornierte Rechnung die Preis-/Perioden-Kombination
verwendet. Abschließen friert den Sonderpreis im Load-Eintrag ein.
Inaktivieren setzt `is_active = false`; der Datensatz und seine Preise bleiben
erhalten und können wieder aktiviert werden. Inaktive Status werden weder als
Dropdown-Option noch in der Standard-Preismatrix angezeigt. Ein Sonderstatus
ohne Load-, Rechnungs- oder Snapshotverwendung kann mitsamt Preiszeilen
gelöscht werden.
Verwendete Sonderstatus können nicht gelöscht, aber deaktiviert werden. Die
Load-Auswahl liefert nur aktive Sonderstatus; bereits gespeicherte inaktive
Zuordnungen bleiben im Load-Datensatz erhalten.

Im aktuellen Alembic-Verzeichnis existieren zwei Heads:
`20261126_add_payment_reminders` und
`20260504_add_fuel_required_to_load`. Die additive Feature-Migration muss beide
Heads zusammenführen, statt nur an einem Ast anzusetzen. Downgrade würde neu
erfasste Sonderstatusdaten entfernen und ist daher ausschließlich als
bewusster Rollback geeignet.

Phase 1 hat keine UI, Migration oder Datenbankänderung vorgenommen.

## Phase 2 — Datenbank und Aktivstatus

`pricing_special_status` speichert Namen, Beschreibung und `is_active`.
`pricing_special_status_price` speichert `period_id`,
`special_status_id`, `height_m` und `price_eur` mit einem Unique-Key auf
Periode/Sonderstatus/Höhe. `load_entry` erhält nullable FK, Namen-Snapshot und
den beim Load-Abschluss eingefrorenen Preis-Snapshot. Die Fremdschlüssel
verwenden `RESTRICT`; Löschungen werden auf nachweislich unbenutzte
Sonderstatus beschränkt, verwendete Sonderstatus werden deaktiviert.

Die neue Alembic-Revision hängt an beiden aktuellen Heads. `upgrade` erzeugt
nur Tabellen, Indizes und nullable Spalten. `downgrade` entfernt ausschließlich
diese neuen Objekte; Nutzdaten, die nach dem Upgrade eingetragen wurden, gehen
bei einem Downgrade verloren.

Umgesetzt:

* `app/models/pricing_special_status.py` enthält die getrennten Status- und
  periodischen Preisentitäten; `is_active` ist der einzige Statusschalter.
* `LoadEntry` enthält nullable FK und die beiden vorgesehenen Snapshots.
* `create_app()` importiert die neuen Modelle für `db.create_all()`.
* `20261201_pricing_special_status.py` führt beide bisherigen Alembic-Heads
  zusammen und ergänzt nur neue Tabellen/Spalten.
* Der Deaktivierungstest bestätigt, dass Referenzen, Sonderpreis und bestehende
  Rechnungspositionen unverändert bleiben.

Verifikation: Python-Kompilierung erfolgreich, Deaktivierungstest bestanden und
die Migration isoliert auf einem vorhandenen SQLite-`LoadEntry` ausgeführt;
dessen `status_code` blieb erhalten und neue Spalten blieben `NULL`.
Ein vollständiges `flask db upgrade` auf einer leeren Datenbank scheiterte
bereits in der vorhandenen Migration `9c3a1b2d4e5f`, weil dort `invoice_item`
fehlt. Dieser Altfehler liegt vor der neuen Migration; deren isolierter
Upgrade-Test bestand. Es wurde keine produktive Datenbank migriert.

## Phase 3 — Preismatrix und Aktivstatus-Verwaltung

Vor der UI-Umsetzung wird festgelegt: Der Bereich „Sonderstatus“ erscheint
direkt nach den normalen Statuszeilen. Neue und bestehende Sonderstatus werden
in der ausgewählten Preisperiode mit denselben Sprunghöhen gepflegt. Name,
Beschreibung und Aktiv-Flag werden getrennt von Standard-Statuscodes
gespeichert. Inaktive Status sind standardmäßig ausgeblendet und können
optional eingeblendet oder reaktiviert werden.

Das Speichern muss unveränderte Standardpreise, MwSt, KU-Basis, Orga und
Schirmmiete weiterhin unverändert behandeln. Sonderstatuspreise werden bei
Periodenkopie mitkopiert. Bereits durch abgeschlossene Loads oder Rechnungen
verwendete Sonderstatus-/Höhenpreise werden gesperrt. Der PDF-Preislistenexport
zeigt Sonderstatus ebenfalls an. Risiken sind bestehende Sonderpreisverwendung
bei Periodenlöschung und Namensänderungen; Loads und Rechnungen verwenden
separate Namenssnapshots.

Umgesetzt:

* Die Preismatrix zeigt standardmäßig aktive Sonderstatus; eine Checkbox blendet
  inaktive zur Reaktivierung ein. Anlegen, Beschreiben, Aktivieren und
  Deaktivieren erfolgt dort getrennt von offiziellen Statuscodes.
* Unbenutzte Sonderstatus können gelöscht werden; verwendete Status sind gegen
  Löschen geschützt und können deaktiviert werden.
* Preise werden je vorhandener Sprunghöhe und Preisperiode gespeichert.
  Inaktive Sonderstatus behalten ihre Preise für eine mögliche Reaktivierung.
* Bereits von abgeschlossenen Loads oder nicht stornierten Rechnungen
  verwendete Sonderstatus-/Höhenpreise sind beim Speichern gesperrt.
* Das Kopieren einer Preisperiode übernimmt auch deren Sonderstatuspreise.
  Das Löschen einer Periode mit Load-Einträgen, die einen Sonderstatus
  referenzieren, wird verhindert.
* Der Preislisten-PDF-Export weist Sonderstatuspreise getrennt als
  Bruttopreis-Overrides aus und erklärt, dass die MwSt weiterhin vom normalen
  Status abhängt.

Geänderte Dateien in Phase 3: `app/routes/pricing.py`,
`app/templates/billing/index.html`,
`app/templates/billing/pricing_list_pdf.html` und
`tests/test_pricing_save_field_level_lock.py`.

Verifikation: neun gezielte Pricing-Tests bestanden. Sie prüfen unveränderte
Sonderpreise bei abgeschlossenen Loads, Anlage und Preisperiodenkopie,
Deaktivierung ohne Löschen sowie Preismatrix-Rendering. Python-Kompilierung
und `git diff --check` bestanden. Bestehende Deprecation-Warnungen der
Testumgebung blieben bestehen.

## Implementierungsphasen

Die Architekturentscheidung oben gilt für alle folgenden Phasen. Vor Beginn
jeder Phase werden hier deren konkrete Änderungen, Auswirkungen und Risiken
ergänzt; nach der Phase folgen die tatsächlich geänderten Dateien und Tests.

### Phase 4 — Loadplanung: ein Statusfeld

Die korrigierte UI verwendet die bestehende Statusauswahl sowohl für normale
Personenstatus als auch für aktive Sonderstatus. Es gibt keine zusätzliche
Spalte und kein frei editierbares Sonderstatus-Namensfeld. Sonderstatusoptionen
werden aus `/loads/api/pricing-special-statuses` ergänzt; inaktive Status
werden nicht als neue Auswahl angeboten.

Intern bleibt die Auswahl getrennt: Der ausgewählte Sonderstatus wird über ein
verstecktes `pricing_special_status_id` gespeichert, während der Wert des
Status-Selects den normalen Personenstatuscode beibehält. Damit bleiben
Personenfilter, Fachregeln, Farben, Statusklassifikation und Berechtigungen
unverändert. Bei einem normalen Statuswechsel wird der Preis-Override entfernt.
Die Auswahl wird in Draft und Editor-Clipboard mitgeführt. Bestehende
inaktive Verknüpfungen bleiben intern gespeichert, werden aber nicht als
Dropdown-Option angezeigt.

Die Save-Route prüft weiterhin die Status-ID serverseitig; der angezeigte
Sonderstatusname wird nicht mehr als separates Formularfeld übertragen. Die
Sonderstatusauswahl überschreibt ausschließlich die Preisermittlung.

### Korrektur — Löschen nur bei unbenutzten Sonderstatus

Nutzungsverwendungen werden über LoadEntry-FKs und Preissnapshots sowie
InvoiceItem-FKs und Rechnungssnapshots erkannt. Unbenutzte Status dürfen mit
ihren Preiszeilen gelöscht werden; verwendete Status dürfen nur deaktiviert
werden. Neue Rechnungspositionen speichern Sonderstatus-ID und Namenssnapshot.
Eine additive Migration ergänzt diese Metadaten und übernimmt, wo möglich,
die Sonderstatuszuordnung aus bestehenden LoadEntry-Referenzen. Bereits
gespeicherte Rechnungsbeträge, Steuerwerte und Beschreibungen werden nicht
verändert.

### Phase 5 — Preisermittlung und historische Snapshots

Festgestellter Ist-Zustand: `BillingService.calculate_price_for_entry` löst
den Bruttopreis über Load-Periode, normalen `status_code` und Höhe auf.
`get_entry_vat_rate` und die KU-Eignung/Basis verwenden ebenfalls den normalen
Status. `_add_jump_items` speichert Beträge und Steuerwerte in
`InvoiceItem`; die Rechnungsbeschreibung enthält derzeit Höhe und normalen
Status. Der Load-Abschluss setzt `status = "completed"`, friert aber bislang
keinen Sonderpreis ein.

Geplante Änderung: Nur der zentrale Bruttopreis-Lookup erhält Vorrang für die
optionale Sonderstatus-ID. Eine bereits gespeicherte
`pricing_special_status_price_snapshot_eur`-Wert hat Vorrang vor späteren
Preisänderungen; andernfalls wird der Preis der Load-Periode und Höhe gelesen.
Ein Sonderstatus ohne Preis fällt nicht auf den normalen Personenpreis zurück.
Beim Load-Abschluss wird der ermittelte Sonderpreis eingefroren. Bei finaler
Rechnung bleiben bestehende InvoiceItem-Betrags-/Steuersnapshots bestehen; die
Beschreibung ergänzt den Sonderstatus zum unverändert gespeicherten
Personenstatus. `get_entry_vat_rate`, KU-Auswahl und KU-Basis werden nicht
geändert.

Risiken: Der Override muss auf alle Aufrufer des zentralen Preis-Lookups
wirken, ohne bestehende Einträge ohne Sonderstatus zu verändern. Der Snapshot
beim Abschluss und die Rechnungsbeschreibung dürfen keine alten InvoiceItems
aktualisieren. Tests decken Override, Normalpreis-Fallback, Snapshot-Priorität,
normale Status-/MwSt-Klassifikation sowie neue Rechnungspositionen ab.

Umgesetzt:

* `BillingService.calculate_price_for_entry` verwendet zuerst den
  eingefrorenen Sonderpreis-Snapshot, sonst den Sonderstatuspreis der am Load
  fixierten Periode und Höhe. Fehlt dieser Preis, wird nicht auf den
  Personenstatus zurückgefallen.
* Beim erfolgreichen Load-Abschluss werden der Sonderpreis und bei Bedarf der
  Sonderstatusname eingefroren. Loads ohne Sonderstatus bleiben unberührt.
* Neue Rechnungspositionen verwenden den Override-Betrag und ergänzen den
  Sonderstatus in der Beschreibung. MwSt, KU-Eignung und KU-Basis werden
  weiterhin ausschließlich aus dem normalen Status ermittelt.
* Bereits gespeicherte InvoiceItems werden nicht geändert.

Geänderte Dateien in Phase 5: `app/services/billing_service.py`,
`app/routes/load.py` und `tests/test_pricing_save_field_level_lock.py`.

Verifikation: 15 gezielte Pricing-/Load-/Billing-Tests bestanden. Sie prüfen
Preis-Override, Snapshot-Priorität, Abschluss-Snapshot sowie Rechnungsbetrag,
normalen Status und normale MwSt. Python-Kompilierung und `git diff --check`
bestanden; vorhandene Deprecation-Warnungen bleiben bestehen.

### Phase 6 — Regression und historische Sicherheit

Geplante Verifikation: gezielte Tests für den normalen Preis-Fallback ohne
Sonderstatus, Override mit festem Load-Preismodell, Sonderpreis-Snapshot beim
Abschluss, Preisänderung nach Snapshot, neue InvoiceItem-Beträge und
-beschreibungen, unveränderte MwSt/KU-/Statusklassifikation, Sperre verwendeter
Sonderpreise, Deaktivierung sowie Periodenkopie. Vorhandene Rechnungspositionen
werden vor/nach Preisänderungen verglichen; es findet keine rückwirkende
Migration oder Aktualisierung von Loads/Invoices statt.

Risiko: vorhandene Tests können auf veraltete Testumgebungsabhängigkeiten
stoßen. Fehler sind nach Codefehler, fehlender Abhängigkeit und bestehendem
Testumgebungsfehler zu trennen; Produktionsdatenbanken werden nicht migriert.

Umgesetzt/verifiziert:

* Ohne Sonderstatus bleibt der bestehende TD-Preis unverändert; mit
  Sonderstatus greift der periodengebundene Override. Ohne passenden
  Sonderpreis wird nicht auf den TD-Preis zurückgefallen.
* Ein gespeicherter Snapshot hat Vorrang vor späteren Matrixänderungen.
  Beim Abschluss wird der Override eingefroren.
* Neue InvoiceItems verwenden den Sonderpreis und nennen zusätzlich den
  unveränderten Personenstatus. MwSt und KU-Basis werden weiterhin aus dem
  normalen Personenstatus gelesen. Ein bereits vorhandenes InvoiceItem blieb
  bei Preisänderungen unverändert.
* Geprüft wurden außerdem historische Preissperre, Deaktivierung, Periodenkopie
  und Schutz vor dem Löschen einer verwendeten Preisperiode.

Die kombinierte gezielte Regression lief mit 33 bestandenen Tests über
`test_pricing_save_field_level_lock.py`, `test_billing_manual_invoice_item.py`,
`test_invoice_state_service.py` und `test_invoice_split_output.py`.
Python-Kompilierung und `git diff --check` bestanden. Bestehende
Deprecation-Warnungen der verwendeten Test- und ORM-Umgebung bestehen fort.

Zusätzlicher Testlauf:

* `python -m pytest -q` kann nicht sammeln: Es entdeckt zusätzlich Tests in
  `runtime/python/Lib/site-packages` und `noch_zu_loeschen/`. Dort entstehen
  52 Collection-Fehler, darunter eine Legacy-Datei ohne Request-Context,
  vendorte Tests und fehlendes `psutil`.
* `python -m pytest -q tests` bricht bei vier Lizenz-/Installer-Testmodulen
  wegen der in der Umgebung fehlenden Abhängigkeit `cryptography` ab.
* Nach Ausschluss dieser vier Module liefen 482 Tests; zwei unabhängige
  Altfehler blieben: Der Installer-Integrationstest findet
  `manifest_launcher.exe` nicht im Staging, und der Sourceless-Migrationstest
  scheitert bereits in der bestehenden Revision
  `20260602_add_manual_invoice_support` an einem bereits vorhandenen Index
  `ix_invoice_item_item_source`. Die neue Sonderstatusrevision wird bei
  diesem Fehler nicht ausgeführt.

Diese breiten Testumgebungs-/Altfehler wurden nicht durch Änderungen an
Installer oder bestehenden Migrationen behoben. Die gezielten 33
Pricing-/Load-/Invoice-Regressionen für diese Implementierung bestehen.

### UX-Korrektur — gemeinsame Statusauswahl und Verwendungsschutz

Umgesetzt:

* Die Load-Tabelle enthält nur Person, Status und Höhe. Das bestehende
  Status-Select zeigt normale Status und aktive Sonderstatus; der Sonderstatus
  nutzt native Select-Tastatursuche und bleibt damit im selben Auswahlfeld.
* Die Sonderstatus-ID wird verborgen übertragen; der Select-Wert bleibt der
  normale Personenstatuscode. Für einen neuen Eintrag muss zuerst ein normaler
  Status gewählt werden. Inaktive Bestandszuordnungen bleiben intern erhalten,
  erscheinen aber nicht im Status-Select.
* Ein normaler Statuswechsel oder das Leeren eines Sitzes entfernt den
  Preis-Override. Draft und Editor-Clipboard bewahren die Sonderstatus-ID.
* Die Preismatrix zeigt nur aktive Sonderstatus, sofern inaktive nicht explizit
  eingeblendet wurden. Inaktive Einträge können reaktiviert werden.
* Die Preismatrix erlaubt das Löschen nur, wenn weder Load-Einträge,
  abgeschlossene Loads, Preis-Snapshots noch Rechnungsposten/Snapshots den
  Sonderstatus verwenden. Verwendete Status bleiben erhalten und können
  deaktiviert werden; ihre Preiszeilen und historischen Werte bleiben erhalten.
* Neue InvoiceItems speichern Sonderstatus-ID und Namenssnapshot. Die additive
  Revision `20261202_invoice_special_status_reference.py` ergänzt diese
  Referenz und übernimmt vorhandene Zuordnungen aus LoadEntry, ohne Beträge,
  Steuerwerte oder Beschreibungen zu ändern.

Geänderte Dateien in dieser Korrektur: `app/models/invoice_item.py`,
`app/routes/load.py`, `app/routes/pricing.py`,
`app/services/billing_service.py`, `app/static/load/load_editor.js`,
`app/templates/billing/index.html`,
`app/templates/load/partials/editor_inner.html`,
`migrations/versions/20261202_invoice_special_status_reference.py`,
`tests/load_rule_browser_reference.js`,
`tests/test_load_rule_reference.py` und
`tests/test_pricing_save_field_level_lock.py`.

Verifikation: 57 gezielte Browser-, Load-, Pricing- und Invoice-Tests
bestanden. Die neue Migration wurde isoliert auf SQLite ausgeführt und die
Übernahme des bestehenden InvoiceItem-Preissnapshots geprüft. Python-
Kompilierung und `git diff --check` waren erfolgreich. Vorhandene
Deprecation-Warnungen der Test-/ORM-Umgebung bleiben bestehen.

### Vereinfachung — nur Aktiv/Inaktiv

Der Sonderstatus hat jetzt nur noch den Status `is_active`. Die Preismatrix
zeigt aktive Einträge standardmäßig; über „Inaktive Sonderstatus anzeigen“
lassen sich inaktive Einträge einblenden und wieder aktivieren. Neue Einträge
können direkt aktiv oder inaktiv angelegt werden. Inaktive Einträge bleiben
einschließlich ihrer Preiszeilen in der Datenbank, erscheinen aber nicht in
Load-Dropdown, Autocomplete oder Standardlisten.

Ungenutzte Sonderstatus dürfen gelöscht werden. Bei Load-, Rechnungs- oder
Snapshotverwendung wird das Löschen mit der Meldung „Der Sonderstatus wurde
bereits verwendet und kann nur deaktiviert werden.“ verhindert. Es gibt keine
Archivierungszustände oder Archivierungsaktionen mehr. Die noch nicht
veröffentlichte Feature-Migration definiert nur `is_active`; BillingService,
Preisberechnung, Rechnungssnapshots, Steuer- und KU-Logik wurden für diese
Vereinfachung nicht geändert.

Verifikation dieser Vereinfachung: 57 gezielte Load-, Matrix-, Browser- und
Invoice-Tests bestanden. Der bestehende Test für AFF-Browserfarben war in
einem kombinierten Lauf einmalig flakey und bestand beim gezielten Wiederholen;
der vollständige gezielte Lauf bestand danach. Die Testumgebung meldet
vorhandene Deprecation-Warnungen.

### Fehlerkorrektur — Sonderstatus bleiben verwaltbar

Die Verwaltung in der Preismatrix ist nicht mehr an eine ausgewählte
Preismatrix gebunden. Auch ohne aktive Preisperiode können Sonderstatus gesucht,
bearbeitet, aktiviert, deaktiviert und — sofern unbenutzt — gelöscht werden.
Inaktive Einträge bleiben über „Inaktive Sonderstatus anzeigen“ auffindbar;
die Auswahl wird beim Umschalten sofort angewendet.

Wird beim Anlegen ein bereits vorhandener Name eingegeben, wird kein
Duplikat angelegt und kein Speicherfehler ausgelöst. Inaktive Einträge werden
eingeblendet und mit „Möchten Sie ihn reaktivieren?“ zur Bestätigung angeboten.
`is_active` ist die maßgebliche Zustandsquelle; ein eventuell noch vorhandenes
physisches `is_archived`-Feld aus einer älteren Datenbankstruktur wird von der
Anwendung nicht ausgewertet. Revision
`20261203_special_status_active_only` überführt Altbestände, indem archivierte
Zeilen in `is_active = false` übernommen werden und anschließend sowohl die
Archivierungsspalte, der sie erzwingende Check-Constraint sowie Indizes auf
`is_archived` entfernt werden. Der `is_active`-Index und Referenzen aus Loads
und Rechnungen bleiben bestehen.
