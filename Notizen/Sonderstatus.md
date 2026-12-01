# Sonderstatus

Stand: 1. Dezember 2026

## 1. Zweck

Ein Sonderstatus ist ein eigener, auswählbarer Status für einen Load-Eintrag,
für den ein eigener Sprungpreis gepflegt werden kann. Beispiele sind Ju-52,
DC-3, Antonov und Flugplatzfest.

## 2. Fachliches Modell

Aktive Sonderstatus erscheinen im selben Status-Dropdown wie die normalen
Status. Dort stehen beispielsweise Verein, Gast, Lehrer, Schüler, Ju-52 und
DC-3 zur Auswahl. Sonderstatus werden nicht anhand der Person oder ihres
normalen Status gefiltert.

Der Browser übermittelt intern zusätzlich die ID des Sonderstatus. Das ist
eine Referenz für Preisermittlung und Snapshot-Zuordnung, kein weiterer
Personenstatus. Beim Speichern wird `LoadEntry.status_code` auf den Namen des
gewählten Sonderstatus gesetzt. Eine bestehende normale Statuszuordnung wird
bei dieser Auswahl entfernt.

## 3. Wirkung

Wird zum Beispiel Ju-52 gewählt, gilt für den Eintrag:

- `status_code = "Ju-52"`
- der Ju-52-Preis wird verwendet
- normale Schüler-, Lehrer-, AFF- und Tandemregeln werden für diesen Eintrag
  nicht angewendet

Validator und Blockbildung erhalten den Statusnamen und eine Kennzeichnung,
dass der Eintrag ein Sonderstatus ist. Dadurch bleibt der Statuswert
nachvollziehbar, wird aber auch dann nicht als normale Rolle klassifiziert,
wenn ein Sonderstatusname mit einem normalen Statusnamen übereinstimmt.

## 4. Speicherung

| Datensatz | Gespeicherte Daten |
|---|---|
| `LoadEntry` | `status_code` enthält den Namen des gewählten Status. `pricing_special_status_id` verweist auf den Sonderstatus. `pricing_special_status_name_snapshot` hält den Namen fest; nach Abschluss speichert `pricing_special_status_price_snapshot_eur` den verwendeten Preis. |
| `InvoiceItem` | Enthält Rechnungsbetrag und Steueraufteilung sowie eine Referenz auf den Sonderstatus und `pricing_special_status_name_snapshot`. Die Rechnungsbeschreibung zeigt den Status aus `LoadEntry.status_code`, ohne zusätzlichen Sonderstatus-Zusatz. |
| Snapshots | Der Preis wird beim Abschluss des Loads festgeschrieben. Rechnungspositionen bewahren Sonderstatus-ID und Namen zusätzlich als Referenz/Snapshot. |

Die Migration `20261202_invoice_special_status_reference.py` ergänzt die
Referenz- und Snapshot-Spalten für Rechnungspositionen und füllt sie für
bereits verknüpfte Einträge nach. Rechnungsbeträge und vorhandene
Rechnungsbeschreibungen werden dadurch nicht neu berechnet oder geändert.

## 5. Preise

Sonderstatuspreise werden je Sonderstatus, Preisperiode und Absprunghöhe in
`pricing_special_status_price` gespeichert. Der Load verwendet die am Load
gebundene Preisperiode; falls keine gebunden ist, greift der bestehende
zeitbasierte Fallback.

Bei einem Sonderstatus verwendet die Preisermittlung zuerst den am Load
gespeicherten Preissnapshot. Fehlt dieser, wird der Preis anhand von
Sonderstatus-ID, Preisperiode und Höhe gesucht. Ohne Sonderstatusreferenz
bleibt die normale Preisermittlung über den normalen Statuscode und die
Preismatrix unverändert.

## 6. Aktiv / Inaktiv

**Aktiv**

- wird in der Sonderstatusverwaltung und im Status-Dropdown angezeigt
- kann neu ausgewählt und gespeichert werden

**Inaktiv**

- wird im Status-Dropdown nicht angeboten
- kann in der Sonderstatusverwaltung über „Inaktive Sonderstatus anzeigen“
  eingeblendet und wieder aktiviert werden
- kann bei einer bestehenden, unveränderten Zuordnung weiterbestehen; eine
  neue Zuordnung zu einem inaktiven Status wird abgelehnt

Der aktuelle Datenzustand verwendet `is_active`; eine Archivspalte
`is_archived` ist nicht mehr Teil des Modells.

## 7. Löschen

Das Löschen wird blockiert, wenn mindestens eine fachlich relevante Verwendung
gefunden wird:

- Rechnungsposition oder Rechnungssnapshot verweist auf ID oder
  Namenssnapshot des Sonderstatus
- ein abgeschlossenes Load verweist auf den Sonderstatus
- ein Preise-Snapshot für den Sonderstatus existiert

Eine Referenz aus einem ausschließlich offenen Load blockiert das Löschen
nicht. Beim Löschen wird die Sonderstatus-ID an Load-Einträgen gelöst und
werden die zugehörigen Periodenpreise entfernt. Der gespeicherte `status_code`
und ein etwaiger Namenssnapshot werden dabei nicht gelöscht.

## 8. Betroffene Dateien

| Datei | Zweck |
|---|---|
| `app/models/pricing_special_status.py` | Sonderstatus, Aktiv-Flag und periodengebundene Preise je Höhe |
| `app/models/load_entry.py` | Statuscode, Sonderstatusreferenz sowie Namens- und Preissnapshot am Load-Eintrag |
| `app/models/invoice_item.py` | Sonderstatusreferenz und Namenssnapshot an Rechnungspositionen |
| `app/routes/pricing.py` | Verwaltung, Aktivierung/Deaktivierung, periodische Preise und Löschschutz |
| `app/routes/load.py` | Aktive Statusauswahl, Speichern, Regelvalidierung und Preis-Snapshot beim Load-Abschluss |
| `app/services/load_rules.py` | Fachregeln; markierte Sonderstatus werden nicht als normale Rollen behandelt |
| `app/services/tandem_block_service.py` | Übergabe des echten Statuswertes und Sonderstatus-Merkmals an die Blockbildung |
| `app/services/billing_service.py` | Sonderstatuspreis, Rechnungsbetrag und Statusbeschreibung der Rechnungsposition |
| `app/static/load/load_editor.js` | Gemeinsames Status-Dropdown und Auswahl aktiver Sonderstatus |
| `app/static/load/load_block_algorithms.js` | Browser-Blockalgorithmen ohne Klassifizierung von Sonderstatus |
| `app/static/load/load_blocks_view.js` | Liest Statuswert und Sonderstatus-Merkmal für die Anzeige |
| `app/templates/load/partials/editor_inner.html` | Ein sichtbares Status-Dropdown und verborgenes Feld für die interne ID |
| `app/templates/load/detail.html` | Status- und Blockdaten in der Load-Detailansicht |
| `app/templates/load/list_inner.html` | Status- und Blockdaten in der Load-Liste |
| `app/templates/billing/index.html` | Pflege von Sonderstatus und periodischen Preisen |
| `migrations/versions/20261201_pricing_special_status.py` | Tabellen und LoadEntry-Spalten für Sonderstatus und Preise |
| `migrations/versions/20261202_invoice_special_status_reference.py` | Sonderstatusreferenz und Snapshot in Rechnungspositionen |
| `migrations/versions/20261203_special_status_active_only.py` | Übernahme des früheren Archivzustands nach `is_active`; Entfernung von `is_archived` und zugehörigen Constraints/Indizes |

## 9. Datenfluss

```mermaid
flowchart LR
    P["Preismatrix<br/>Periode + Höhe"] --> SP["Sonderstatuspreis<br/>Sonderstatus-ID + Preis"]
    S["Aktiver Sonderstatus"] --> UI["Status-Dropdown"]
    UI --> L["LoadEntry<br/>status_code = Name<br/>Sonderstatus-ID"]
    SP --> L
    L --> LS["Load-Abschluss<br/>Preis- und Namenssnapshot"]
    LS --> I["Rechnungsposition<br/>Statusbeschreibung + Betrag"]
    LS --> IS["Rechnungssnapshot<br/>Sonderstatus-ID und Name"]
```

## 10. Bekannte Randbedingungen

- Sonderstatus werden im normalen Status-Dropdown angeboten; für die
  Preiszuordnung bleibt intern eine Sonderstatus-ID erforderlich.
- Sonderstatuspreise sind separat je Preisperiode und Höhe gepflegt.
- Sonderstatus können aktiviert oder deaktiviert werden; nur aktive Status
  sind neu auswählbar.
- Bestehende Rechnungspositionen werden durch spätere Statusänderungen nicht
  neu berechnet oder umgeschrieben.
- Die Sonderstatusverwaltung erlaubt Namen bis 100 Zeichen, während
  `LoadEntry.status_code` auf 50 Zeichen ausgelegt ist. Für verlässliche
  Speicherung sollten Namen höchstens 50 Zeichen lang sein.
- Der MwSt-Satz wird über `StatusDefinition` anhand des Statuscodes bestimmt.
  Für einen Sonderstatus ohne passende Definition greift der vorhandene
  Fallback von 0 %; das Sonderstatus-Preismodell enthält selbst keinen
  MwSt-Satz.
- Einige Abrechnungs-Hilfsfunktionen klassifizieren Tandem-, Video- und
  AFF-Rollen anhand des normalisierten Statuscodes. Namen, die exakt mit
  solchen normalen Codes kollidieren, können dort weiterhin wie diese Rollen
  behandelt werden; Validator und Blockbildung schließen sie dagegen über
  das Sonderstatus-Merkmal aus.
- Der erläuternde Text im Preis-Matrix-Template beschreibt Sonderstatus
  teilweise noch als Preis-Override, dessen Regeln und Personenstatus
  unverändert blieben. Das ist veralteter UI-Text und beschreibt nicht das
  hier dokumentierte Load-/Validator-/Blockmodell.
- Das Löschen bei ausschließlicher Verwendung in offenen Loads löst die
  Sonderstatus-ID, lässt aber den gespeicherten Statusnamen am Load-Eintrag
  stehen. Ohne Sonderstatusreferenz kann dessen Sonderstatuspreis nicht mehr
  aus der Sonderstatuspreistabelle ermittelt werden.

## Testergebnisse

Zuletzt ausgeführte relevante Tests:

```text
pytest tests\test_load_rule_reference.py tests\test_pricing_save_field_level_lock.py -q
53 passed

pytest tests\test_load_rules_business.py tests\test_ku_tandemmaster_regressions.py tests\test_billing_manual_invoice_item.py tests\test_invoice_pdf_render_context.py -q
79 passed
```

## Aktuelle Implementierung

Die sichtbare Auswahl und der gespeicherte `LoadEntry.status_code` verwenden
den Namen des gewählten Sonderstatus. Validator und Blockbildung behandeln
den markierten Eintrag als eigenen Status und wenden keine normalen
Personenrollenregeln darauf an. Die Preiszuordnung und Snapshot-Verknüpfung
verwenden weiterhin die technische Sonderstatus-ID. Historische
Rechnungspositionen bleiben unverändert.
