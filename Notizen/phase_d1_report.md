# Phase D1 – Einheitliche Rechnungsnummer in den Ausgabeschichten

Stand: 06.12.2026. Basis: Tag `invoice-phaseBC-yearly-numbering`. Gearbeitet wurde nur in `C:\manifest_fallschirm`.
Es gab keine Migration und keine Änderung an Rechnungsdaten. Die Tests laufen auf temporären Datenbanken im `tmp_path`.

## 1. Festlegungen (umgesetzt)

- Rechnungsjahr = `invoice_year` (Finalisierungsjahr). Rechnungsdatum = `created_at`, unverändert.
- Sichtbare Nummer überall gleich:
  - Sprünge: `2026-Sprünge #193`
  - Beitrag: `2026-Beitragsrechnung 2027 #223`
  - Manuell: `2026-manuell #62`
- URL (`2026-193`), Nummernvergabe, DEV-Verhalten, Soft Delete und Hard Delete sind nicht angefasst.
- SEPA: EndToEndId bleibt `ETO-{invoice.id}`.
- CSV und XLSX: getrennte Spalten Rechnungsjahr und Rechnungsnummer, nie `2027-1` in einer Zelle.

## 2. Geänderte Dateien

| Datei | Änderung |
|---|---|
| `app/services/payment_data_service.py` | Neue Helfer: `invoice_year_of`, `invoice_is_manual_only`, `compose_invoice_label`, `format_invoice_label`, `format_invoice_number_key`, `invoice_sort_value`. `build_invoice_payment_purpose` nimmt das Jahr aus `invoice_year` statt `created_at`. Das Format des Zwecks ist unverändert. |
| `app/routes/billing.py` | Neu `_invoice_number_label` und `_invoice_list_sort_value`. Neue Template-Helfer `invoice_label_for` und `invoice_sort_value_for`. Serverseitige Sortierung `inv_asc` und `inv_desc` nach (Jahr, Nummer). PDF-Dateiname mit `invoice_year_of` (fest verdrahtetes `"2026"` entfällt). SEPA: `invoice_number_snapshot` und InstrId als `JJJJ-N`. CSV und XLSX der Rechnungsliste mit zwei neuen Spalten. Detailseite übergibt `invoice_number_label`. |
| `app/services/billing_service.py` | `render_invoice_pdf` übergibt `invoice_number_label`. Orga-Hinweis nutzt die fachliche Nummer statt `inv.id`. Text jetzt „bereits in Rechnung 2026-Sprünge #193 enthalten". |
| `app/routes/load.py` | `_invoice_number_label` baut aus `invoice_year` und `seq_number` (nie aus `Invoice.id`). Beide Abfragen laden zusätzlich `invoice_year`, `seq_number`, `document_type`, `membership_year`. `_manual_invoice_number_label` nutzt dieselbe Funktion. |
| `app/templates/billing/invoice_detail.html` | Titel, Rechnungsnummer auf dem Beleg und Zweck-Fallbacks über `invoice_number_text`. |
| `app/templates/billing/invoice_list.html` | Label über `invoice_label_for`. Neues `data-inv-sort`. JS-Sortierung nutzt `data-inv-sort` (Jahr·10⁹ + Nummer). |
| `app/templates/billing/invoice_list_cancelled.html`, `invoice_list_pdf.html` | Label über `invoice_label_for`. |
| `app/templates/billing/person_billing.html` | Orga-Hinweis ohne „#" davor, da die Nummer das Label enthält. |
| `tests/test_invoice_phase_d1.py` | Neu, 27 Tests. |
| `tests/test_ku_tandemmaster_regressions.py` | XLSX-Test liest Spalten über die Kopfzeile statt über feste Indizes (siehe Abschnitt 4). |

## 3. Durchgeführte Änderungen je Punkt

1. Verwendungszweck: Jahr aus `invoice_year`, Format gleich. Wirkt auf Anzeige, EPC-QR, SEPA-Remittance und Mahnung.
2. Beleg: Rechnungsnummer, Titel und Zweck-Fallback in den drei Fachformaten.
3. PDF-Dateiname: `invoice_year`, kein fest verdrahtetes Jahr mehr.

## 4. Testergebnisse

- Neue Tests `tests/test_invoice_phase_d1.py`: **27 bestanden**. Sie decken ab:
  - Jahreswechsel 2026→2027, 2027→2028, 2028→2029 und weitere Jahre (Labels und Verwendungszweck, auch wenn `created_at` im Vorjahr liegt)
  - Sortierung (Server und `data-inv-sort`)
  - SEPA-Snapshot, InstrId und unveränderte EndToEndId
  - alte Snapshots bleiben unverändert
  - Orga-Hinweis
  - Statistik-Labels und Statistik-CSV
  - CSV und XLSX mit getrennten Spalten
  - PDF-Dateiname
  - Rechnungsdatum bleibt unverändert
- Bestehende betroffene Tests vor den neuen Tests: 68 bestanden.
- Gesamtsuite (ohne `test_installer_hardening.py`): 715 bestanden, 9 fehlgeschlagen.
  - 8 davon bestehen **auch ohne meine Änderungen** (gleicher Lauf nach `git stash` der Änderungen unter `app/`):
    - `test_membership_ux_improvements.py` (4)
    - `test_upgrade_review.py` (3)
    - `test_migrations_sourceless.py` (1)
  - 1 kam durch meine Spaltenänderung: `test_ku_tandemmaster_regressions.py::test_case_9…` las XLSX-Spalten über feste Indizes. Ich habe den Test auf Kopfzeilen-Suche umgestellt. Danach: `test_ku_tandemmaster_regressions.py` und `test_invoice_phase_d1.py` zusammen 53 bestanden.
- `test_installer_hardening.py`: 2 Tests schlagen fehl (`ModuleNotFoundError: app.helpers.upgrade_review` im gepackten Launcher). Das war schon ohne meine Änderungen so.
- Nach der Korrektur des KU-Tests habe ich nicht die ganze Suite noch einmal gefahren, sondern nur die beiden Dateien oben.

## 5. Risiken

- **Spaltenreihenfolge in CSV und XLSX:** Zwei Spalten sind neu eingefügt. Wer Exporte mit festen Spaltenpositionen einliest (z. B. Steuerberater, eigene Skripte), muss anpassen. Das gilt auch für Tests mit festen Indizes.
- **Entwurf im Dezember, Finalisierung im Januar:** Das Label zeigt dann das neue Jahr (z. B. `2027-Sprünge #1`), das Rechnungsdatum bleibt `20.12.2026`. Das war so festgelegt. Beleg-Datum und Nummernjahr können also verschieden sein.
- **Entwurfsvorschau:** Ein Entwurf zeigt das laufende Jahr mit der nächsten freien Nummer. Das ist nur eine Vorschau, bis die Rechnung finalisiert wird.
- **Orga-Hinweistext:** Er wird beim Erstellen in `InvoiceItem.description` gespeichert. Alte Zeilen mit `#<id>` würden bleiben. In `data/manifest.db` gibt es 0 solche Zeilen. Andere Datenbanken habe ich nicht geprüft.
- **SEPA-Anzeige:** Die Exportübersicht zeigt `invoice_number_snapshot` direkt. Alte Exporte zeigen weiter `193`, neue `2027-1`. Das ist gewollt, weil Snapshots nicht verändert werden.
- **`data/manifest.db`:** Der Zeitstempel der Datei (22:47) liegt nach meinem Start der Testläufe. Die Größe ist unverändert (991232 Byte). Ich habe nie bewusst darauf geschrieben und sie nur schreibgeschützt gelesen. Danach geprüft: `integrity_check` ok, 223 Rechnungen (alle 2026, Nummern 1–223), Alembic-Stand `20261208_invoice_number_per_year`, 0 SEPA-Einträge. Welcher Prozess den Zeitstempel verändert hat, konnte ich nicht klären. Vermutlich öffnet ein Test oder der App-Import die Standard-Datenbank. Das sollte vor dem produktiven Einsatz einmal geprüft werden.

## 6. Offene Punkte (bewusst nicht umgesetzt)

- Volltextsuche der Rechnungsliste (`_invoice_matches_filters` in `billing.py`) baut ihr Label weiter mit dem `created_at`-Jahr. Eine Suche nach `2027-Sprünge #1` findet bei Entwürfen aus dem Vorjahr deshalb nichts. (D2)
- `membership.html` (Zeilen 51 und 123) und die Meldung in `billing.py` (`Beitragsrechnung #{seq}`) zeigen weiter die Nummer ohne Jahr. (D2)
- `billing_service.py` nutzt noch `datetime.utcnow()` für `created_at` (Randfall 00:00–01:00 am 1.1.). Nicht Teil von D1.
- `pricing_service.generate_invoice_purpose` wird nirgends aufgerufen, nutzt noch `created_at.year` und `seq_number or id`. Toter Code, nicht angefasst.
- EndToEndId `ETO-{id}` bewusst unverändert.
- Statistik-Schönheitskorrekturen (Textsortierung der Nummernspalte) nicht umgesetzt.
- Das Verhalten von Excel beim Öffnen der CSV habe ich nicht mit Excel selbst geprüft. Mit getrennten Spalten tritt das Datumsproblem (`2027-1` als Datum) nicht auf.

4. SEPA: neue Snapshots und InstrId `2027-1`. Bestehende Snapshots sind unverändert (Test belegt das). Der Verwendungszweck bekommt weiter die reine Nummer.
5. `load.py`: `Invoice.id` wird nirgends mehr als Rechnungsnummer angezeigt.
6. Orga-Hinweis: fachliche Nummer statt `invoice.id`.
7. Rechnungslisten (Liste, Storno, PDF): ein gemeinsamer Helfer.
8. Sortierung: serverseitig und clientseitig nach (Jahr, Nummer). `2027-1` steht hinter `2026-224`.
9. CSV: Spalten `Nr.`, `Rechnungsjahr`, `Rechnungsnummer`, `Datum`, … Die bisherige Spalte „Nr." bleibt für bestehende Auswertungen erhalten. Sie enthält denselben Wert wie „Rechnungsnummer", aber ohne `invoice.id`-Fallback.
10. XLSX: gleiche Spalten. Jahr und Nummer sind Ganzzahlen mit Format `0`. Die Betragsformate wurden auf die verschobenen Spalten angepasst.
