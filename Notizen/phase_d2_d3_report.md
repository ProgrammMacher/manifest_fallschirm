# Phase D2 + D3 – Bericht

Stand: 07.12.2026. Basis: Tag `invoice-phaseD1-complete`. Gearbeitet wurde nur in `C:\manifest_fallschirm`.
Keine Migration, keine Datenkorrektur, keine Änderung bestehender Rechnungen. Die Tests laufen auf temporären Datenbanken im `tmp_path`.

## 1. Umgesetzt

### D2

| # | Punkt | Ergebnis |
|---|---|---|
| 1 | Rechnungsanlage auf lokale Zeit | Beide Erzeugungspfade (`create_invoice_for_person`, `create_manual_invoice`) setzen `created_at` über `_local_now_naive()` (lokale Rechnerzeit via `now_local()`), nicht mehr über `datetime.utcnow()`. Nur neue Rechnungen. Bestehende Rechnungen sind unverändert. |
| 2 | Volltextsuche | Neue Funktion `_invoice_text_matches` (serverseitig) und `rowMatchesText` (Browser) mit identischen Regeln: `2026-193` (exakt Jahr und Nummer), `2027-1`, `193` und `#193` (exakt die Nummer, kein Teilstring mehr), `manuell`, `Beitragsrechnung`, volles Anzeige-Label (`2026-Sprünge #193`), Personenname, Zahlart. Das Jahr kommt aus `invoice_year`. Die beiden regulären Ausdrücke sind in Python und JavaScript geprüft identisch. |
| 3 | Filter `invoice_year` | Neuer Parameter, SQL-Filter in `_build_invoice_list_context`. Wirkt damit auf Liste, PDF, CSV und XLSX. Dropdown „Rechnungsjahr" in der Liste (Jahre aus der Datenbank), Parameter in allen 11 Links und 2 Formularen, im Export-Link-Skript und beim Zurücksetzen. Ungültige Werte werden ignoriert (Anzeige „Alle"). Aktive Filter erscheinen im PDF („Rechnungsjahr: 2027"). |
| 4 | Toter Code | Siehe Abschnitt 3. |
| 5 | Beitragsrechnungsanzeige | `membership.html` (Historie und Mitgliederzeile) zeigt `2026-Beitragsrechnung 2027 #223` über den gemeinsamen Helfer `invoice_label_for`. |
| 6 | Statistik | Neue Spalten Rechnungsjahr und Rechnungsnummer (CSV, XLSX), Anzeige-Spalte heißt jetzt „Rechnung (Anzeige)". In XLSX sind Jahr und Nummer Ganzzahlen. In der Statistikseite sortiert die Spalte „Rechnungsnummer" numerisch nach (Jahr, Nummer). |
| 7 | Versandmeldungen | Meldung beim Speichern/Versenden von Beitragsrechnungen und die Entwurfsmeldung nutzen `_invoice_number_label`, also dasselbe Label wie die übrigen Bereiche. |

### D3 (nur freigegebene Punkte)

| Punkt | Ergebnis |
|---|---|
| XLSX-Komfort | Rechnungsliste: Kopfzeile fixiert, Autofilter über Kopfzeile und Rechnungszeilen (ohne die Zusammenfassung darunter). Bei null Rechnungen kein Autofilter. Die Statistik-XLSX hatte beides bereits. |
| Exportdateinamen | Gemeinsamer Helfer `_invoice_export_filename`: `<Präfix>_<Zeitraum>[_RJ<Jahr>]_<JJJJ_MM_TT_HH_MM>.<ext>` für PDF, CSV und XLSX der Rechnungsliste (Zeitraum jetzt auch bei CSV/XLSX; vorher nur `period`). Statistik-Exporte tragen einen lokalen Zeitstempel (`statistik_loads_completed_<Zeit>.csv/.xlsx`). |

## 2. Geänderte Dateien

| Datei | Änderung |
|---|---|
| `app/services/billing_service.py` | `_local_now_naive()`, beide `created_at` der Rechnungsanlage. |
| `app/services/payment_data_service.py` | `invoice_sort_value_from` (Sortierwert aus Jahr und Nummer). |
| `app/services/pricing_service.py` | `generate_invoice_purpose` entfernt. |
| `app/routes/billing.py` | Suche, Jahresfilter (Parser, SQL, Jahresliste, Filter-Label), Dateinamen-Helfer, XLSX-Komfort, Versandmeldungen, 4 Hilfsfunktionen entfernt. |
| `app/routes/load.py` | Statistik: Jahr, Nummer und Sortierwert je Zeile, neue Spalten in CSV und XLSX, Dateinamen mit Zeitstempel. |
| `app/templates/billing/invoice_list.html` | Dropdown Rechnungsjahr, Parameter in Links und Formularen, JS: Suche, Export-Links, Zurücksetzen, neue `data-`Attribute. |
| `app/templates/billing/membership.html` | Einheitliches Label. |
| `app/templates/statistics/index.html` | Numerische Sortierung der Rechnungsnummer. |
| `tests/test_invoice_phase_d2_d3.py` | Neu, 32 Tests. |
| `tests/test_membership_billing.py` | Zwei Assertions auf das neue Label umgestellt (`Beitragsrechnung #` gibt es nicht mehr als Anzeige). |

## 3. Entfernte Funktionen (jeweils ohne Aufrufer geprüft)

## 4. Testergebnisse

- **Neu:** `tests/test_invoice_phase_d2_d3.py`, **32 bestanden**. Abgedeckt sind:
  - **Lokale Zeit:** die Rechnungsanlage nutzt die gesetzte lokale Zeit (00:30 am 1.1. bleibt 2027, nicht 31.12.), bestehende Rechnungen bleiben unverändert, der Helfer liefert eine naive lokale Zeit, in beiden Erzeugungspfaden steht kein `utcnow` mehr.
  - **Volltextsuche:** `2026-193`, `2027-1` (findet nicht `2026-1`), `193` und `#193` (exakt, nicht `1930`), `manuell`, `Beitragsrechnung`, volles Label, Personenname. Dazu Suche über die Liste (`?text=…`).
  - **Jahresfilter:** Liste, PDF, CSV, XLSX, Export-Links, ungültige und leere Werte, Parser, Filter-Label im PDF.
  - **Export-Komfort:** fixierte Kopfzeile, Autofilter-Bereich `A1:M3`, kein Autofilter bei leerer Liste, Dateinamen.
  - **Labels:** Mitgliederhistorie, Versandmeldung.
  - **Statistik:** CSV und XLSX mit Rechnungsjahr und Rechnungsnummer, numerischer Sortierwert, Sortierung der Spalte.
- **Bestehende betroffene Tests** (Rechnung, SEPA, PDF, KU/Tandem, Zahlungserinnerung, D1): 89 bestanden (vor den neuen Tests).
- **Gesamtsuite** (ohne `test_installer_hardening.py` und ohne die 7 Dateien aus dem nächsten Punkt): **665 bestanden, 8 fehlgeschlagen**. Die 8 Fehler bestanden schon vor D2/D3 und sind unabhängig davon:
  - `test_membership_ux_improvements.py` (4), `test_upgrade_review.py` (3), `test_migrations_sourceless.py` (1).
- **Zwei Assertions in `test_membership_billing.py` angepasst**, weil sie den alten Anzeigetext `Beitragsrechnung #…` erwarteten. Sie prüfen jetzt `\d{4}-Beitragsrechnung \d{4} #\d+` (Zeile 369) bzw. mindestens 24 Treffer von `\d{4}-Beitragsrechnung 2027 #\d+` (Zeile 1091). Danach lief die ganze Datei: **32 bestanden**.

### Nicht aussagekräftig: 83 Errors in 7 Testdateien
`test_admin_guard_ux`, `test_stammdaten_view_only`, `test_person_admin_server_guard`, `test_admin_logout_session_race`, `test_fresh_install_routes`, `test_load_status_list_display`, `test_pricing_admin_guard`.

Ursache: `create_app()` meldet `DatabaseChoiceRequired`, weil neben `C:\manifest_fallschirm\data\manifest.db` jetzt auch `C:\ProgramData\ManifestFallschirm\data\manifest.db` existiert und die Tests keine Datenbank vorgeben. Das ist ein Umgebungsproblem. Beim D1-Lauf tauchten diese Dateien nicht im Fehlerbild auf; warum sie heute scheitern, habe ich nicht geklärt. Mit meinen D2/D3-Änderungen im Stash (also auf dem Stand von D1) erzeugen dieselben 7 Dateien ebenfalls 83 Errors. Die Errors kommen also **nicht** von D2/D3. Ich habe die ProgramData-Datenbank nicht angefasst und nicht verwendet.

## 5. Risiken

- **Mischzeit in `created_at`:** Alte Rechnungen stehen (zum Teil) in UTC, neue in lokaler Zeit. Wie festgelegt wird nichts korrigiert. Wer Rechnungen nach Datum filtert oder sortiert, sieht um den Wechsel herum eine Verschiebung von 1 bis 2 Stunden (14 historische Rechnungen mit abweichendem Kalendertag).
- **Übrige UTC-Stellen** bleiben wie festgelegt: `Load.created_at`, `LoadEntry`, Betriebstag-Logik, Personen- und Modell-Zeitstempel und drei Preisperioden-Fallbacks in `billing_service.py` (Zeilen 498, 565, 633, greifen nur ohne Load-Zeit) sowie `person.deleted_at` in `billing.py`. Die Umstellung wäre D3 mit eigener Planung.
- **Suche:** Eine reine Zahl ist jetzt eine exakte Rechnungsnummer. Wer bisher mit `19` alle Nummern mit 19 fand, erhält nur noch Nummer 19. Text wie `Max` oder `manuell` sucht weiter als Teilstring.
- **Jahresfilter lädt die Seite neu** (er filtert in SQL, nicht im Browser). Andere Filter im Browser bleiben erhalten, weil sie über die Adresszeile mitgeführt werden.
- **Spaltenänderung Statistik-Export:** Zwei Spalten (Rechnungsjahr, Rechnungsnummer) sind neu, die bisherige Spalte „Rechnungsnummer" heißt jetzt „Rechnung (Anzeige)". Wer die Statistik per Spaltenname einliest, muss anpassen.
- **Dateinamen** der CSV/XLSX-Exporte haben jetzt den Zeitraum (z. B. `alle`) statt des Rohwerts von `period`. Der Zeitstempel bleibt am Ende.
- **Browser-Logik** (Suche, Sortierung, Dropdown) habe ich nicht in einem Browser ausgeführt, weil kein JavaScript-Interpreter installiert ist. Geprüft sind der ausgelieferte HTML/JS-Text, die identischen regulären Ausdrücke und die serverseitige Logik. Einmal im Browser testen: Rechnungsliste mit Filter „Rechnungsjahr", Suche `2026-193`, Sortierung nach Rechnungsnr.
- **`data/manifest.db`:** Zeitstempel zeigt 06.12. 23:20, also während eines Testlaufs. Größe unverändert. Danach `integrity_check` ok, 223 Rechnungen (alle 2026), Alembic-Stand `20261208_invoice_number_per_year`, 0 SEPA-Einträge. Auch hier konnte ich nicht klären, welcher Prozess den Zeitstempel setzt.

## 6. Verbleibende offene Punkte

- Die 7 Testdateien mit `DatabaseChoiceRequired` lassen sich erst wieder prüfen, wenn sie mit eigener Datenbank-Umgebung laufen oder die ProgramData-Installation fehlt.
- 8 bestehende Fehler (`test_membership_ux_improvements`, `test_upgrade_review`, `test_migrations_sourceless`) und 2 in `test_installer_hardening` sind unverändert offen.
- Nicht umgesetzt wie festgelegt: Umstellung aller UTC-Stellen, `Load.created_at`, Load-Nummerierung, Betriebstag, Neuberechnung historischer Statistik, EndToEndId, Änderung bestehender Rechnungen, Migration.
- Weiter offen aus D3 (nicht freigegeben): Spalte „Nr." in CSV/XLSX entfernen, `_is_manual_invoice` und `invoice_is_manual_only` vereinheitlichen, „neueste Rechnung je Person" in der Statistik nach (Jahr, Nummer).


Vor dem Löschen per Suche über `app/`, `tests/`, `tools/` und Templates belegt:

| Funktion | Datei | Grund |
|---|---|---|
| `_short_airfield_place` | `routes/billing.py` | Duplikat der Fassung in `payment_data_service.py`. Einziger Aufrufer war die ebenfalls tote Kopie von `_invoice_airfield_and_date_range`. |
| `_invoice_airfield_and_date_range` | `routes/billing.py` | Duplikat. Verwendet wird nur die Fassung im Service. |
| `_format_purpose_date_range` | `routes/billing.py` | Duplikat. Verwendet wird nur die Fassung im Service. |
| `_invoice_display_number` | `routes/billing.py` | Nach der Umstellung der Suche ohne Aufrufer. `_invoice_display_number_for_detail` bleibt. |
| `generate_invoice_purpose` | `services/pricing_service.py` | Nirgends aufgerufen. Hatte noch `created_at.year` und `seq_number or id`. Der gleichnamige Template-Alias zeigt auf `_build_invoice_payment_purpose` und bleibt. |

Nicht entfernt, weil nicht nachweislich tot oder bewusst eigenständig: `_is_manual_invoice` und `invoice_is_manual_only` (leicht unterschiedliche Regeln), `_invoice_number_label` in `load.py` und `billing.py` (verschiedene Eingaben).
