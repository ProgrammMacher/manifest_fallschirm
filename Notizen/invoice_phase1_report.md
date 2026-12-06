# Phase 1 – Bericht: `invoice.id` als einziger URL-Schlüssel

Stand: 06.12.2026 · Branch `nuitka-installer-hardening` (Änderungen nicht committet)

## 1. Ergebnis

`/billing/invoice/<n>` wird nur noch als `invoice.id` aufgelöst. Alle Redirects und
Links auf `billing.invoice_detail` verwenden `invoice.id`. Eine vorhandene, geprüfte
`return_url` bleibt bei den Redirects der Statusaktionen erhalten.

Nicht verändert: `seq_number`, Rechnungsnummern, Nummernvergabe, Entwurfslogik,
Hard Delete, Soft Delete, Rechnungs-/Zahlungs-/PDF-Daten, Datenbankinhalt, Migrationen.
Keine Trigger, kein Ledger, keine `app_meta`.

## 2. Geänderte Dateien

| Datei | Änderung |
|---|---|
| `app/routes/billing.py` | (a) `_get_invoice_by_display_number` entfernt, ersetzt durch `_get_invoice_for_detail(invoice_id)`: reine ID-Abfrage, kein `seq_number`-, Entwurfs- oder `max+1`-Fallback. (b) Neu: `_invoice_detail_url(invoice_id)` baut `/billing/invoice/<id>` und hängt eine mit `validate_return_url` geprüfte `return_url` (Formular oder Query) an. (c) `_invoice_route_number` liefert `invoice.id`. (d) 68 Aufrufe von `url_for("billing.invoice_detail", invoice_id=…)` in Redirects auf `_invoice_detail_url(<id>)` umgestellt (geprüfte Trefferzahlen 16 + 10 + 2 + 38 + 2). |
| `app/templates/billing/invoice_list.html` | Detail-Link mit `inv.id` statt `inv_no`. |
| `app/templates/billing/invoice_list_cancelled.html` | Link mit `inv.id`. |
| `app/templates/billing/membership.html` | 3 Links mit `invoice.id`. |
| `app/templates/billing/invoice_detail.html` | `{{ return_url_hidden(return_url) }}` in 10 Formularen ergänzt: save, KU-Umschaltung, E-Mail-Versand, Zustellbestätigung, manuelle Positionen (add/delete), SEPA returned/pending/open, unpay. |
| `tests/test_ku_tandemmaster_regressions.py` | Aufrufe der Detailseite von `case['seq']` auf `case['invoice_id']` (15 Aufrufstellen plus Parametername der Hilfsfunktion). Sonst unverändert. |
| `tests/test_payment_reminders.py` | `"/billing/invoice/7"` wird zu `f"/billing/invoice/{invoice_id}"` (1 Stelle). |

Die beiden Testdateien riefen die Detailseite mit `seq_number` auf. Das ist genau die
Semantik, die die Vorgabe abschafft. Die Anpassung ist rein mechanisch.

Nicht geändert: Die Aktionsrouten (`/invoice/<id>/pay/…`, `/unpay`, `/set_payment_state` …)
arbeiteten bereits mit der DB-ID. Die Logik von `invoice_discard`, `invoice_soft_delete` und

## 3. Verhalten nach der Änderung

- `/billing/invoice/<n>` zeigt die Rechnung mit `id = n`, sonst 404. Kein Fallback.
- Redirect nach Statusänderung führt auf `/billing/invoice/<id der bearbeiteten Rechnung>`,
  mit `?return_url=…`, wenn eine gültige mitgeschickt wurde.
- `pay`, `mark_paid` und `set_payment_state` leiten mit gesetzter `return_url` weiterhin
  dorthin zurück (bestehendes Verhalten, unverändert).
- Die sichtbare Nummer (`#N`) erscheint weiterhin in Titel, PDF, Verwendungszweck und Listen.

## 4. Durchgeführte Verifikation

**a) Minimale Szenario-Prüfung** in einer temporären Datenbank unter
`C:\manifest_fallschirm\build\phase1_verify` (danach gelöscht, `MANIFEST_DB_PATH` explizit gesetzt).
Zwei Rechnungen mit absichtlich vertauschten Namensräumen: `id=1 / seq=2` und `id=2 / seq=1`.

| Prüfung | Ergebnis |
|---|---|
| `GET /invoice/1` zeigt id=1, `GET /invoice/2` zeigt id=2 (früher: Auflösung per `seq`) | ok |
| `GET /invoice/99` | 404 |
| bezahlt → unbezahlt (`unpay`) mit `return_url`: Redirect `/billing/invoice/1?return_url=…` | ok |
| Redirect-Ziel liefert wieder id=1 | ok |
| unbezahlt → bezahlt (`pay/cash`) ohne `return_url`: `/billing/invoice/1` | ok |
| `unpay` ohne `return_url`: `/billing/invoice/1` | ok |
| `pay/cash` mit `return_url`: Redirect auf `return_url` (bestehendes Verhalten) | ok |
| Anzahl, `id` und `seq_number` vor und nach den Statuswechseln identisch, id=2 unberührt | ok |

15 von 15 Prüfungen bestanden.

**b) Vorhandene Tests** (8 Dateien mit Rechnungsbezug, 93 Tests): `test_invoice_payment_method_clear`,
`test_invoice_sepa_returned_quick_actions`, `test_billing_manual_invoice_item`, `test_membership_billing`,
`test_payment_reminders`, `test_invoice_pdf_render_context`, `test_invoice_split_output`,
`test_ku_tandemmaster_regressions`.

- Ausgangsstand (`HEAD`, ohne meine Änderungen): 93 bestanden.
- Mit Phase 1, vor der Testanpassung: 14 Fehler, alle `404` wegen der `seq`-Aufrufe.
- Mit Phase 1 und angepassten Tests: **93 bestanden**.

**c) Nicht grün, nicht durch Phase 1 verursacht:**
- `tests/test_membership_ux_improvements.py`: 4 Fehler, mit und ohne meine Änderung identisch
  (`NOT NULL constraint failed: person.phone` im Test-Setup).
- `tests/test_admin_guard_ux.py`: im Hauptprojekt 23 Fehler (`DatabaseChoiceRequired`). Die Fixture
  entfernt `MANIFEST_DB_PATH`, und die Datenbanksuche findet dann mehrere Kandidaten. Die Ursache
  liegt in der Umgebung, nicht im Code. **Diese Tests sind für den geänderten Stand nicht verifiziert.**

Nicht ausgeführt: die gesamte Testsuite.

## 5. Vorfall bei der Verifikation (bitte prüfen)

Für den Vergleich mit dem Ausgangsstand habe ich `HEAD` nach `C:\manifest_fallschirm\build\baseline`
entpackt und dort Tests gestartet, darunter `tests/test_admin_guard_ux.py`. Dessen Fixture setzt
keinen `MANIFEST_DB_PATH`. Im Baseline-Ordner gab es nur eine auffindbare Datenbank. Die dortigen
Läufe bestanden (23 Tests), im Hauptprojekt scheiterten sie an der Mehrdeutigkeit. **Daraus schließe ich, dass
`create_app()` dort die Datenbank unter `C:\ProgramData\ManifestFallschirm\data\manifest.db`
verwendet hat.** Ob die Datei dort neu angelegt oder aktualisiert wurde, habe ich nicht geprüft.
Ich habe den Pfad weisungsgemäß nicht mehr geöffnet. Der Fehler liegt bei mir: Ich hätte die Tests
nicht ohne gesetztes `MANIFEST_DB_PATH` ausführen dürfen.

Bitte selbst prüfen: Änderungsdatum von `manifest.db`, neue Dateien in `data\backup`,
`upgrade_report.txt` und `app_settings.json` unter `C:\ProgramData\ManifestFallschirm\data`.
`create_app()` führt beim Start Migrations- und Sicherungsschritte aus. Ein Backup dort ist
deshalb möglich und dürfte unkritisch sein.

Bestätigt:
- `C:\manifest_fallschirm\data\manifest.db` ist unverändert (991232 Byte, Änderungsdatum
  06.12.2026 04:31:28, 46 Sicherungen wie zuvor).
- Der Baseline-Ordner und die temporäre Prüf-Datenbank sind gelöscht.
- Die Prüfungen in a) und b) liefen mit explizitem `MANIFEST_DB_PATH` auf temporäre Dateien.

## 6. Manuelle Testschritte (Dev-Betrieb, Voll-Admin)

1. Rechnungsliste öffnen, Filter setzen (zum Beispiel Status „offen“).
2. „Details“ bei einer **bezahlten** Rechnung anklicken. Die URL lautet `/billing/invoice/<id>?return_url=…`.
   Im Seitenquelltext zeigen die Formular-Aktionen auf `/billing/invoice/<id>/…` derselben `<id>`.
3. „Zahlung zurücksetzen (unbezahlt)“ bestätigen. Erwartet: Redirect auf **dieselbe** `<id>`,
   `return_url` bleibt in der Adresszeile, „Zurück“ führt zur gefilterten Liste.
4. Zahlungsart wählen und „Als bezahlt markieren“. Erwartet: Rückkehr zur Liste über `return_url`,
   ohne `return_url` auf dieselbe `<id>`.
5. Dasselbe bei einer Rechnung mit `id ≠ Anzeigenummer` wiederholen. In `data\manifest.db` trifft das auf
   161 von 223 Rechnungen zu (zum Beispiel id 226 mit Nummer 204).
6. SEPA-Rücklastschrift und „Zahlungsart ändern“ prüfen. Gleiches Verhalten.
7. Aus Mitgliedsübersicht und „Stornierte Rechnungen“ den Link zur Rechnung öffnen. Es muss dieselbe
   Rechnung erscheinen wie in der Liste.
8. Rechnungsnummer (`#N`) in Titel und PDF prüfen. Sie ist unverändert.

## 7. Risiken und offene Punkte

- **Alte Links** `/billing/invoice/<Anzeigenummer>` (Lesezeichen, Links in E-Mails) zeigen auf die
  Rechnung mit `id = Anzeigenummer`. Bei `id ≠ seq` ist das eine andere Rechnung oder 404. Das folgt aus
  der Vorgabe „einziger Schlüssel“. Ob es solche Links außerhalb der App gibt, habe ich nicht geprüft.
- Listen- und Mitgliedslinks habe ich nur als Vorlage geparst und mittelbar über Tests geprüft.
  `test_membership_billing` prüft den Link mit `… in listing or str(numbers[0]) in listing`, das ist schwach.
  Eine Sichtprüfung im Browser steht aus (Abschnitt 6).
- `test_admin_guard_ux` ist im Hauptprojekt nicht verifiziert (Abschnitt 4c).
- `_draft_virtual_display_numbers`, `_invoice_display_number*` und die Nummernlogik blieben erhalten,
  weil Anzeige und Finalisierung sie weiter benötigen.
- Die Änderungen sind nicht committet.

## 8. Dokumentierte Zielvorgabe (nicht umgesetzt)

Späterer Nummernkreis je Jahr: `2026 #1 … #n`, `2027 #1 … #n`, `2028 #1 … #n`.
In Phase 1 wurde an der Nummernvergabe nichts geändert.

`invoice_hard_delete` ist unverändert; nur deren Redirect-Zeilen laufen über `_invoice_detail_url`.
