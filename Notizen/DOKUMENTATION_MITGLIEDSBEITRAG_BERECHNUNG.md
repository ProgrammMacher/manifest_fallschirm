# Mitgliedsbeiträge: Beitragsberechnung und Beitragsrechnungen

Stand: 04.12.2026. Beschrieben ist der implementierte Stand im Arbeitsbaum. Eine
Migration der Entwicklungsdatenbank (`data/manifest.db`) wurde dafür nicht
durchgeführt; Tests liefen ausschließlich auf temporären Datenbanken oder
Kopien, mit gesperrtem Netzwerk, DNS und SMTP und ohne echten Mailversand.

## 1. Fachlicher Hintergrund

Mitgliedsbeiträge sind **wiederkehrende manuelle Rechnungen**. Sie besitzen ein
eigenes Arbeitsfenster (`/billing/membership`), weil sie jährlich gesammelt
erzeugt werden, nutzen aber die bestehende Rechnungsinfrastruktur:

- keine eigene PDF-Logik (gemeinsamer Renderer, Detailansicht `invoice_detail`)
- keine eigene QR-Code-Logik
- keine eigene E-Mail-Logik (gemeinsamer Versandweg, Mailtext mit Beitragsjahr)
- keine eigene Nummernvergabe (gemeinsame Rechnungsnummern)
- keine eigene Lösch- oder Stornologik (`invoice_discard`, Soft-Delete)

## 2. Datenmodell

**Person** ([person.py](../app/models/person.py))

| Feld | Bedeutung |
|---|---|
| `is_member` | Person ist Mitglied |
| `membership_type` | `normal` oder `reduced` |
| `membership_since` | Eintrittsdatum (Eintrittsmonat zählt voll) |

**Preisperiode** ([billing_config.py](../app/models/billing_config.py))

| Feld | Bedeutung |
|---|---|
| `membership_fee_normal` | Jahresbeitrag normal (`Numeric(10,2)`, nullable) |
| `membership_fee_reduced` | Jahresbeitrag ermäßigt (`Numeric(10,2)`, nullable) |

Die Beiträge werden in der Preismatrix (`/pricing/`) je Preisperiode gepflegt.
Angezeigte Werte wie `150,00` / `60,00` in leeren Feldern sind nur Platzhalter;
ein leeres Feld speichert NULL.

**Rechnung** ([invoice.py](../app/models/invoice.py))

| Feld | Bedeutung |
|---|---|
| `document_type = 'membership'` | Kennzeichnung als Beitragsrechnung (sonst `invoice`) |
| `membership_year` | Beitragsjahr |
| `membership_type_snapshot` | Beitragstyp zum Erstellungszeitpunkt |
| `membership_months` | abgerechnete Monate (n von 12) |

Der Jahresbeitrag wird zusätzlich als `price_source_eur` an der Rechnungsposition
gesichert.

## 3. Fachliche Regeln

### Mitgliedschaft

Berücksichtigt werden nur Personen, deren Mitgliedschaft im Beitragsjahr
besteht, also `membership_since <= 31.12.<Beitragsjahr>`. Beispiel: Mitglied
seit 01.01.2027, Beitragsjahr 2026 → nicht auswählbar, nicht abrechenbar. Die
Übersicht lädt Personen mit `membership_since` NULL zusätzlich, damit der
Datenfehler mit Sperrgrund sichtbar wird.

### Beitragstyp

`normal` oder `reduced` (ermäßigt). Der Schülerstatus (`is_student`) spielt
keine Rolle.

### Monatsberechnung

| Eintritt | Beitragsjahr | Monate |
|---|---|---:|
| vor dem Beitragsjahr | | 12 |
| im Beitragsjahr | | `13 - Eintrittsmonat` |
| nach dem Beitragsjahr | | 0 (abgelehnt) |

Beispiele (Beitragsjahr 2027, Tarif normal 150 €, ermäßigt 60 €):

| Eintritt | Monate | Beitrag |
|---|---:|---:|
| 01.01.2027 | 12/12 | 150,00 € |
| 01.04.2027 | 9/12 | 112,50 € (ermäßigt 45,00 €) |
| 31.12.2027 | 1/12 | 12,50 € |
| 01.12.2027 (Tarif 10,00 €) | 1/12 | 0,83 € |

Gerechnet wird mit `Decimal`; gerundet wird erst nach der anteiligen
Berechnung (`ROUND_HALF_UP`, zwei Nachkommastellen):
`Beitrag = Jahresbeitrag × Monate / 12`.

## 4. Preisermittlung

### Verworfene Regel

Früher wurde die Preisperiode benutzt, die am **01.01. des Beitragsjahres**
gilt, und es musste genau eine solche Periode geben. Diese Regel wurde
verworfen.

Beleg aus der Analyse an der Entwicklungsdatenbank: Für `year=2026` löste sie
Periode ID 2 („Dessau Saison 2026“, gültig ab 01.01.2026) auf. Deren
Beitragsfelder waren NULL. Die vom Benutzer eingegebenen Beträge (150 / 60)
standen in Periode ID 7 (gültig ab 01.08.2026). Preismodul und Beitragsberechnung
lasen so unterschiedliche Datensätze, und die Berechnung meldete „Der
Mitgliedsbeitrag ist für diese Preisperiode nicht eingerichtet“ (Prüfung
`raw_fee is None` in `calculate_membership_contribution`). Der Speicherweg
(HTML → `POST /pricing/save` → `pricing.py` → SQLAlchemy → `billing_price_period`)
arbeitete korrekt.

### Tatsächliche Fachregel

Für die Erstellung einer Beitragsrechnung gilt die **zum Zeitpunkt der
Rechnungserstellung ausdrücklich bestätigte zentrale Arbeitsmatrix**. Technisch:
`_membership_period()` in [billing.py](../app/routes/billing.py) ruft den
bestehenden `BillingService.get_active_price_period(day=heute)` auf. Maßgeblich
ist allein diese Matrix, sofern sie heute gilt und Preise besitzt; eine
automatische Auswahl nach jüngstem `valid_from` oder aus der Session findet
nicht statt.

Mitgliedsbeiträge werden regelmäßig bereits im Vorjahr für das Folgejahr
erzeugt. Beispiel:

```text
Dezember 2026
→ Erstellung der Beitragsrechnungen 2027
→ Verwendung der zu diesem Zeitpunkt aktiven Preisperiode
```

Deshalb gilt ausdrücklich **nicht** „Preisperiode am 01.01. des
Beitragsjahres“, sondern: **die Preisperiode, die zum Zeitpunkt der
Rechnungserstellung aktiv ist.** Dies ist eine bewusste Fachentscheidung, kein
Provisorium. Es gibt keine Sonderlogik für einzelne Jahre und keine neue
Preisverwaltung.

Gibt es keine aktuell gültige Preisperiode mit Preismatrix, zeigt die Seite
„Keine geeignete Preisperiode für <Jahr> vorhanden“ mit der Ursache. Ist der
Beitrag der Periode nicht gesetzt, bleibt die Zeile gesperrt mit dem Grund
„Der Mitgliedsbeitrag ist für diese Preisperiode nicht eingerichtet.“

### Snapshot-Prinzip

Der bei der Erstellung verwendete Beitragssatz wird in der Rechnung
gespeichert (Einzelpreis der Position, `price_source_eur` als Jahresbeitrag,
`membership_months`, `membership_type_snapshot`). Bereits erzeugte
Beitragsrechnungen werden durch spätere Änderungen von Preisperioden nicht
verändert.

Begründung: Historische Rechnungen müssen unverändert bleiben.

## 5. Arbeitsablauf

```text
Beitragsjahr wählen
↓
Mitglieder anzeigen (Beitragstyp, Eintritt, Monate n/12, Betrag, Status)
↓
Person(en) auswählen
↓
Beitragsentwurf erzeugen
↓
Prüfen (Detailansicht)
↓
PDF anzeigen
↓
Speichern oder verwerfen
↓
Versenden
```

Die Seite zeigt das gewählte Beitragsjahr, die Zahl der gefundenen Mitglieder
und die aktuelle Preisperiode.

### Zusammenfassung oberhalb der Liste

Oberhalb der Mitgliederliste zeigt eine Zusammenfassungskarte
(`membershipSummary`):

- Mitglieder gesamt
- Auswählbar
- Gesperrt
- Gesamtsumme der Mitgliedsbeiträge (aller auswählbaren Zeilen)
- Ausgewählte Personen (aktuelle Auswahl)
- Gesamtbetrag der Auswahl (aktuelle Auswahl)

Die Summen verwenden dieselben Werte wie die Einzelzeilen
(`row.contribution.amount`); es gibt keine zusätzliche, eigenständige
Berechnungslogik für die Zusammenfassung.

### Laufende Nummerierung

Die Tabelle besitzt eine Spalte „Nr.“ mit der laufenden Nummer entsprechend
der tatsächlichen Zeilenreihenfolge. Zweck: Die Anzahl der Mitglieder ist
beim Durchblättern der Liste sofort sichtbar, ohne zählen zu müssen.

### Sammelauswahl

Für beide Aktionen des gemeinsamen Formulars gibt es:

- „Alle auswählbaren markieren“
- „Alle auswählen aufheben“

Beide Schaltflächen wirken ausschließlich auf nicht gesperrte (auswählbare)
Zeilen; gesperrte Zeilen bleiben unberührt. Angezeigt werden fortlaufend die
Anzahl und der Gesamtbetrag der aktuellen Auswahl.

### MwSt-Satz

Der MwSt-Satz ist mit `0` % vorbelegt, bleibt aber sichtbar, änderbar und
Pflichtfeld. Der zuletzt erfolgreich verwendete Wert wird sitzungsbezogen
gespeichert (Session-Schlüssel `membership_vat_rate`) und beim nächsten
Aufruf der Seite vorgeschlagen.

**Bekannter offener Punkt:** Der gespeicherte MwSt-Wert muss in der Praxis
nochmals geprüft werden. Ein manueller Test zeigte noch Auffälligkeiten.

Weitere Hinweise zur Bedienung:

- Vorhandene Rechnungen haben eine Aktionsspalte: „Entwurf ansehen“
  (hervorgehoben) beziehungsweise „Rechnung ansehen“.
- Gesperrte Zeilen nennen den Grund (zum Beispiel bereits versendet, Versand
  läuft, Beitrag nicht eingerichtet, Daten unvollständig, Eintritt nach dem
  Beitragsjahr). Zeilen mit unversendetem Beleg (Entwurf oder finale Rechnung)
  bleiben auswählbar.

Es gibt ein **gemeinsames Formular** mit einer einzigen Checkbox-Liste je
Mitglied: „Ausgewählte Beitragsrechnungen erstellen (Entwurf)“ legt nur
Entwürfe an (Stichprobe, Abschnitt 6); „Ausgewählte Rechnungen speichern und
versenden“ erzeugt fehlende Beitragsrechnungen direkt, finalisiert vorhandene
Entwürfe und versendet alles in einem Arbeitsgang (Abschnitt 7). Details zum
Sammelversand: Abschnitt 12.

## 6. Stichproben-Workflow für Beitragsentwürfe

Für die Kontrolle vor dem eigentlichen Jahreslauf steht ein separater,
bewusst kleinteiliger Ablauf zur Verfügung:

```text
Beitragsjahr wählen
↓
1 oder wenige Personen auswählen
↓
Beitragsrechnungen erstellen
↓
Entwurf ansehen
↓
PDF prüfen
↓
Entwurf verwerfen
```

Zweck: Kontrolle der Berechnung und PDF-Ausgabe vor dem eigentlichen
Jahreslauf. Berechnung (Beitragstyp, Monate, Betrag) und PDF-Ausgabe lassen
sich so an einzelnen Beispielen prüfen, bevor die Beitragsrechnungen für den
gesamten Jahrgang erzeugt werden. Der Entwurf wird über die vorhandene
Verwerfen-Funktion (`invoice_discard`) wieder entfernt, sodass die Person
anschließend erneut für einen Entwurf oder den Jahreslauf zur Verfügung
steht.

## 7. Zielworkflow für den Jahreslauf (umgesetzt)

Für den vollständigen Jahrgang ist folgender Ablauf umgesetzt:

```text
Alle auswählbaren markieren
↓
Ausgewählte Rechnungen speichern und versenden
↓
Rechnungsnummern vergeben
↓
Rechnungen speichern
↓
PDF erzeugen
↓
E-Mail versenden
↓
Anzeige unter /billing/invoices
↓
Anzeige in der Historie unter /billing/membership
```

Dieser Ablauf wird in einem einzigen Request aus der Mitglieder-Auswahl
ausgeführt (gemeinsames Formular, siehe Abschnitt 5). Verbleibende technische
Einschränkungen des Sammelversands (z. B. keine Fortschrittsanzeige während
des Laufs): Abschnitt 12.

## 8. Entwurfslogik

- `membership_create` legt je Person über die bestehende manuelle
  Rechnungserstellung (`BillingService.create_manual_invoice`) einen **Entwurf**
  an; unter SQLite-Schreibsperre wird ein vorhandener aktiver Beitragsbeleg
  desselben Jahres erneut geprüft. Der MwSt-Satz muss ausdrücklich angegeben
  werden.
- Anschließend werden `document_type`, `membership_year`,
  `membership_type_snapshot`, `membership_months` gesetzt und der
  Verwendungszweck erzeugt.
- Ansicht, PDF, Speichern und Verwerfen laufen über die gemeinsamen Routen
  `invoice_detail`, `invoice_save`, `invoice_discard`.
- Verwerfen eines Beitragsentwurfs führt zurück zu `/billing/membership?year=<Jahr>`.
- Manuelle Positionen von Beitragsrechnungen sind in der Detailansicht nicht
  editierbar.
- Fehlerhafte Rechnungen werden mit der bestehenden Soft-Delete-/Stornofunktion
  korrigiert; danach kann die Beitragsrechnung neu erzeugt werden (der
  Dublettenschutz ignoriert gelöschte Rechnungen).
- Sammelversand der Beitragsjahrgänge (`membership_send_email`) arbeitet auf
  der **Mitglieder-Auswahl** (`person_id[]`): Fehlende Belege werden erzeugt,
  vorhandene aktive Belege (Entwurf oder finale, noch nicht versendete Rechnung)
  werden wiederverwendet – nie doppelt erzeugt (Dublettenprüfung unter
  `BEGIN IMMEDIATE` in `_membership_get_or_create_invoice`). Anschließend läuft
  je Beleg der bestehende Pfad `_membership_save_and_send_one` (finalisieren
  über `_finalize_invoice_for_billing`, PDF, E-Mail, Kommunikationsstatus).
  Details und verbleibende Einschränkungen: Abschnitt 12.

## 9. Rechnungsübersicht

Beitragsrechnungen erscheinen unter `/billing/invoices` als normale Rechnungen
mit Rechnungsnummer, Zahlungs- und Kommunikationsstatus sowie Details/PDF.
Zusätzliche Kennzeichnung: `<Jahr>-Beitragsrechnung <Beitragsjahr> #<Nr>` und
Badge „Beitragsjahr <Jahr>“ statt „Manuelle Rechnung“. Der PDF-Dateiname lautet
`Beitragsrechnung_<Jahr>_<Beitragsjahr>_Nr_<Nr>.pdf`.

Zur Darstellung der Beitragsrechnung in Detailansicht und PDF (Titelblock
„MITGLIEDSBEITRAGSBERECHNUNG“, vereinfachte Positionstabelle, QR-Hinweistext)
siehe Abschnitt 11.

Die Karte „Mitgliedsbeiträge“ steht am Ende von `/billing/overview`.

## 10. Historie

`/billing/membership` enthält die Karte „Historie bestehender
Beitragsrechnungen“, gruppiert nach Beitragsjahr (neuestes zuerst) in einem
Bootstrap-Accordion/Collapse. Sie nutzt die vorhandenen Rechnungsdaten und
verlinkt auf die gemeinsame Detailansicht.

## 11. Darstellung der Beitragsrechnung (Detailansicht und PDF)

Die Beitragsrechnung nutzt dasselbe Template wie normale Rechnungen
(`billing/invoice_detail.html`); Browser-Detailansicht und PDF (WeasyPrint über
`BillingService.render_invoice_pdf`) laufen über denselben Render-Pfad. Alle
Layout-Anpassungen sind über `is_membership_invoice`
(`invoice.document_type == 'membership'`) abgegrenzt – normale Rechnungen
bleiben vollständig unverändert (eigenes `{% else %}` je Block).

Für Mitgliedsbeiträge wird zusätzlich dargestellt:

- Prominenter Titelblock **„MITGLIEDSBEITRAGSBERECHNUNG“** mit „Beitragsjahr
  {Jahr}“, Beitragstyp (Normal/Ermäßigt) und „n/12 Monate“ – direkt aus den
  vorhandenen Snapshot-Feldern (`membership_year`, `membership_type_snapshot`,
  `membership_months`), ohne neue Berechnung.
- Vereinfachte Positionstabelle (`membership-items-table`) ohne die rein
  technischen Spalten „Menge“, „Einheit“ und „Netto“: Beschreibung,
  Beitragstyp, Zeitraum, Jahresbeitrag (`price_source_eur`), MwSt, Betrag.
  Fußzeile: **„Mitgliedsbeitrag gesamt“** statt „Summe manuelle Positionen“.
  Die Gesamtsumme wird weiterhin unabhängig aus den Rechnungspositionen
  berechnet (Summenblock im Template), die Tabellendarstellung hat darauf
  keinen Einfluss.
- QR-Bereich mit neutralem Text („Mitgliedsbeitrag per QR überweisen“ bzw.
  „Scan mit Banking-App · Verwendungszweck wird automatisch übernommen“ statt
  „…Rechnungsnr. + Springer“). EPC-Payload und QR-Bild sind unverändert.
- Verwendungszweck im Summenblock zweizeilig (Beleg/Nr., dann Name) – derselbe
  String wie im EPC-QR (`build_invoice_payment_purpose`), nur anders umgebrochen.
- Bereits vorhandene Mitglieds-Zweige: „Mitgliedsbeitragszahler“ als
  Empfängerbezeichnung, Rechnungsnummer „{Jahr}-Beitragsrechnung {Beitragsjahr}
  #…“, kein Leistungsdatum, eigene Zahlungs- und Fristtexte.

Berechnung, Preisermittlung, Nummernvergabe, PDF-Engine, QR-Inhalt und
Zahlungsdaten sind unverändert. Getestet über
`test_membership_invoice_detail_uses_membership_specific_layout` und
`test_membership_pdf_uses_existing_renderer_and_specific_labels` (inkl.
Gegenprobe, dass normale Rechnungen das Standard-Layout behalten).

## 12. Aktueller Stand des Sammelversands

Der Jahreslauf (Abschnitt 7) ist umgesetzt: Ein Request an
`POST /billing/membership/send` mit der Mitglieder-Auswahl (`person_id[]`,
`year`, `vat_rate`) arbeitet die ausgewählten Mitglieder sequenziell ab. Pro
Mitglied wird über `_membership_get_or_create_invoice()` geprüft, ob bereits ein
aktiver Beitragsbeleg für das Jahr existiert (dann Wiederverwendung, nie
Doppelterzeugung – die Prüfung läuft unter `BEGIN IMMEDIATE`), andernfalls wird
der Beleg jetzt erzeugt. Danach läuft je Beleg der unveränderte bestehende Pfad
`_membership_save_and_send_one()`: Entwurf finalisieren
(`_finalize_invoice_for_billing`, bestehende Nummernlogik), PDF rendern
(`BillingService.render_invoice_pdf`), E-Mail versenden
(`MailerService.send_invoice_email`) und Kommunikationsstatus pflegen.

### Bedienung (umgesetzt)

- Ein **gemeinsames Formular** mit einer einzigen Checkbox-Liste je Mitglied
  (`person_id`); „Alle auswählbaren markieren/aufheben“ wirkt nur auf nicht
  gesperrte Zeilen. Gesperrt ist eine Zeile nur noch, wenn keine Aktion mehr
  möglich ist (bereits versendet, Versand läuft, Berechnungsfehler); Zeilen
  mit unversendetem Beleg (Entwurf oder finale Rechnung) bleiben auswählbar.
- Zwei Aktionen auf derselben Auswahl, umgesetzt als zwei Submit-Buttons mit
  `formaction` im selben Formular: „Ausgewählte Beitragsrechnungen erstellen
  (Entwurf)“ (Stichprobe, Abschnitt 6) und „Ausgewählte Rechnungen speichern
  und versenden“ (Jahreslauf, Abschnitt 7).
- Der Versand-Button ist deaktiviert, wenn keine Zeile auswählbar ist; vor dem
  Absenden erscheint eine Bestätigung mit Anzahl und Gesamtbetrag.
- Auswertung pro Mitglied als Flash-Meldung plus Sammelmeldung („n gespeichert
  und versendet, n gespeichert, aber nicht versendet, n Fehler“); ein Fehler
  bei einem Mitglied beeinflusst die übrigen nicht. Simulationsläufe
  (`X-Manifest-Simulation: 1`) versenden nichts.

Verbleibende Einschränkungen – der Versand großer Jahrgänge ist funktional
möglich, aber noch nicht komfortabel überwachbar („in Überarbeitung“ bezieht
sich auf diese Punkte):

- Die Verarbeitung läuft **synchron sequenziell in einem HTTP-Request**; anders
  als beim Einzelversand (`_send_invoice_email_async` mit Hintergrund-Thread und
  Fortschrittsanzeige über `email_progress`, `invoice_detail.html`) gibt es
  während des Laufs **keine Fortschrittsanzeige** im Browser.
- Die Gesamtlaufzeit skaliert mit der Anzahl der ausgewählten Mitglieder
  (jeweils PDF-Rendering + SMTP-Versand). Bei größeren Jahrgängen belegt der
  Request einen der Waitress-Worker-Threads entsprechend lange (produktiv
  `THREADS = 6`, siehe `manifest_launcher.py`).
- Zwischen den einzelnen Mails gibt es **kein Rate-Limiting bzw. Backoff**
  gegenüber dem SMTP-Provider.
- Je Mitglied wird ein eigener Flash-Hinweis erzeugt; die Gesamtauswertung
  („n gespeichert und versendet, n gespeichert, aber nicht versendet, n Fehler“)
  erscheint erst nach Abschluss des Laufs.
- Bereits versendete Belege werden in der Übersicht gesperrt und bei einem
  erneuten Lauf übersprungen; fehlgeschlagene Versuche werden erneut versucht;
  ein Abbruch mitten im Lauf erfordert daher nur das erneute Absenden der noch
  offenen Mitglieder.
- Es existiert keine eigene Batch-Protokollierung; der Versandstatus ist nur pro
  Rechnung über die Felder `email_last_*`, `email_sent_ok`, `email_sent_at`
  nachvollziehbar.
- Ein manueller Praxistest im Browser mit einer größeren Anzahl an
  Beitragsrechnungen steht noch aus. Automatisiert abgedeckt ist dagegen der
  25-Mitglieder-Lauf (Erzeugung, Rechnungsnummern, PDF, gemockter Mailversand,
  Sichtbarkeit unter `/billing/invoices` und in der Historie, keine Duplikate
  beim erneuten Lauf) in `tests/test_membership_billing.py`.

Der Stichproben-Workflow (Abschnitt 6) bleibt als Kontrollweg erhalten. Offene
Einzelthemen rund um den Sammelversand sind in Abschnitt 14 „Offene Punkte“
aufgeführt.

## 13. Bewusste Fachentscheidungen und bekannte Einschränkungen

### Bewusste Fachentscheidungen (keine Einschränkungen)

- **Preisperiode zum Zeitpunkt der Rechnungserstellung**: Die Beitragssätze
  stammen aus der bei der Erstellung aktiven Preisperiode, nicht aus der
  Periode am 01.01. des Beitragsjahres (siehe Abschnitt 4).
- **Snapshot der Beitragsrechnung**: Erzeugte Rechnungen bleiben bei späteren
  Preisänderungen unverändert.
- Der Schülerstatus beeinflusst den Beitrag nicht.

### Bekannte Einschränkungen

- Die Beitragsfelder werden je Preisperiode gepflegt. Neue Perioden mit
  leeren Feldern sperren die Beitragsabrechnung (Grund wird angezeigt).
- Die Migration `20261206_membership_data` setzt bei Mitgliedern ohne Angaben
  `membership_type = 'normal'` und `membership_since = 2027-01-01`. Diese
  Ersatzwerte sollten fachlich geprüft werden; sie wurden nicht automatisch
  korrigiert.
- Kostenlose Beiträge (0 €) sind nicht einstellbar. Rundet ein positiver Anteil
  auf 0,00 €, wird kein Beleg erstellt.
- Austritte, Wiedereintritte und unterjährige Typwechsel werden nicht
  modelliert.
- Der Dublettenschutz gilt nur im vorgesehenen Erstellungspfad; es gibt keine
  datenbankweite Eindeutigkeit. Früher anders erfasste Beitragsrechnungen
  werden nicht erkannt.
- Die Funktionskette Entwurf → Detail → Verwerfen wurde mit realen Daten auf
  einer Datenbankkopie nachgewiesen. Ein PDF-Abruf mit diesen Realdaten wurde
  nicht durchgeführt; der PDF-Renderer ist durch einen automatisierten Test
  abgedeckt.
- Der Sammelversand großer Jahrgänge ist umgesetzt (Abschnitte 7 und 12), aber
  ohne Fortschrittsanzeige und Rate-Limiting während des Laufs; ein manueller
  Praxistest im Browser steht noch aus. Weitere offene Workflow-Themen:
  Abschnitt 14 „Offene Punkte“.
- Weitere Migrations- und Betriebsrisiken:
  [Migration_First_Architektur.md](./Migration_First_Architektur.md).

## 14. Offene Punkte

### Offene Workflow-Themen

- Versand großer Beitragsjahrgänge
- Bedienung des Sammelversands
- Sichtbarkeit des Versandstatus
- Optimierung der Historie
- Prüfung des MwSt-Merkens
- End-to-End-Test des Sammelversands

## 15. Betroffene Dateien

**Modelle**: [person.py](../app/models/person.py),
[billing_config.py](../app/models/billing_config.py),
[invoice.py](../app/models/invoice.py)

**Routen**: [billing.py](../app/routes/billing.py) (`_membership_period`,
`membership_overview`, `membership_create`, `membership_send_email`,
Verwerfen-Rückleitung, Beitragslabels, PDF-Dateiname, Mailtext),
[pricing.py](../app/routes/pricing.py) (Speichern der Beitragsfelder),
[person.py](../app/routes/person.py)

**Services**: [membership_service.py](../app/services/membership_service.py),
[billing_service.py](../app/services/billing_service.py)
(`get_active_price_period`, manuelle Rechnungserstellung)

**Templates**: [membership.html](../app/templates/billing/membership.html),
[overview.html](../app/templates/billing/overview.html),
[invoice_list.html](../app/templates/billing/invoice_list.html),
[invoice_detail.html](../app/templates/billing/invoice_detail.html),
[index.html](../app/templates/billing/index.html) (Preismatrix),
[form.html](../app/templates/person/form.html)

**Tests**: [test_membership_calculation.py](../tests/test_membership_calculation.py),
[test_membership_billing.py](../tests/test_membership_billing.py),
[test_pricing_membership.py](../tests/test_pricing_membership.py),
[test_person_membership.py](../tests/test_person_membership.py)
(aktueller Lauf der ersten drei: 39 bestanden; Netzwerk, DNS und SMTP gesperrt)

**Migrationen**:
[20261206_membership_data.py](../migrations/versions/20261206_membership_data.py)