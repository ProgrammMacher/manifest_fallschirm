# Betriebsnotiz: Vereinheitlichung der Rechnungs-PDF-Dateinamen

Datum: 2026-12-12
Umfang: ausschließlich die Logik zur Erzeugung **neuer** PDF-Dateinamen.
Nicht geändert: Rechnungsnummern, Rechnungsinhalte, PDF-Layouts, Datenbankfelder,
bestehende Dateien (keine Migration).

## 1. Gefundene Fundstellen

| # | Fundstelle | Zweck |
|---|------------|-------|
| 1 | `app/routes/billing.py::_invoice_pdf_filename` (entfernt) | war der bisher einzige Generator, Format `Beitragsrechnung_2026_2027_Nr_204.pdf` / `Rechnung_Spruenge_2026_Nr_24_Vorname_Nachname.pdf` |
| 2 | `app/routes/billing.py::_send_invoice_email_async` | automatischer/asynchroner E-Mail-Versand (Hintergrund-Thread von `/billing/invoice/<id>/send_email`) |
| 3 | `app/routes/billing.py::_send_editable_invoice_email` | manueller/bearbeitbarer Versand, Zahlungserinnerung, Mitglieder-Sammelversand |
| 4 | `app/routes/billing.py::invoice_email_preview` | Anlagenname im bearbeitbaren E-Mail-Dialog (`attachment_filename`) |
| 5 | `app/routes/billing.py::invoice_payment_reminder_preview` | Anlagenname im Zahlungserinnerungs-Dialog (`attachment_filename`) |
| 6 | `app/templates/billing/invoice_detail.html` (`<title>`) | **Browser-Download**: Chrome/Edge leiten den Dateinamen beim „Als PDF speichern“ aus `document.title` ab |
| 7 | `app/templates/billing/_editable_invoice_email_dialog.html` | reiner Anzeige-Fallback `'Rechnung.pdf'` (keine Namenserzeugung) |

Bewusst **nicht** geändert (keine Einzelrechnungs-PDFs):

* `app/routes/billing.py::_invoice_export_filename` (Sammel-PDF/CSV/XLSX der Rechnungsübersicht)
* SEPA-XML-Export (`export.file_name`)
* Preislisten-PDF (`app/routes/pricing.py`)
* Load-/Archiv-PDF/CSV/XLSX (`app/routes/load.py`)
* Statistikbericht-PDF
* Datenbank-Backup-Download (`app/routes/admin_database.py`)

Hintergrundjobs: es existiert kein Scheduler. Der einzige Hintergrundpfad für
Rechnungs-PDFs ist der Thread `_send_invoice_email_async` (plus SMTP-Sub-Thread
und Progress-Heartbeat). Dieser nutzt jetzt ebenfalls die zentrale Funktion.

## 2. Neue zentrale Funktion

Datei: `app/services/invoice_filename_service.py`

* `build_invoice_pdf_filename(invoice, *, number=None) -> str`
  * Format: `Rechnung <Rechnungsjahr>-<Rechnungsart> #<Rechnungsnummer>-<Person>.pdf`
  * Sichtbare Rechnungsnummer aus `format_invoice_label(...)`
    (`2026-Sprünge #24`, `2026-manuell #224`, `2026-Beitragsrechnung 2027 #204`).
  * `number` nur für Entwurfs-Vorschauen; sonst gilt `seq_number`.
  * Negative Gesamtbeträge heißen weiterhin `Gutschrift ...` (fachliche
    Bezeichnung der Rechnungsansicht bleibt unverändert).
* `invoice_document_label(invoice)` – `Rechnung`/`Gutschrift`
  (aus `billing.py` hierher zentralisiert; `BillingService.render_invoice_pdf`
  nutzt sie ebenfalls).
* `invoice_filename_person_part(invoice)` – Personenanteil aus `person.full_name`,
  Fallback `first_name last_name`, sonst leer.
* `sanitize_filename_part(value)` – Windows-Bereinigung.

Zeichenpolitik (bewertet für Windows, Outlook, SMTP, PDF-Download, Archivierung):

| Zeichen | Verbleibt? | Begründung |
|---------|-----------|------------|
| Leerzeichen | ja | menschenlesbar; NTFS, Outlook/Exchange, RFC-2231-Anhänge und Browser erlauben sie |
| Umlaute ä ö ü Ä Ö Ü ß | ja | NTFS ist Unicode; Python `EmailMessage` kodiert Dateinamen als UTF-8 (RFC 2231); Outlook stellt sie korrekt dar. Zusätzlich NFC-Normalisierung für stabile Archivierung |
| Bindestrich | ja | Trenner zwischen Nummer und Person; in NTFS/Outlook/SMTP unkritisch |
| `#` | ja | in NTFS erlaubt; der Dateiname landet nie in einer URL, nur in `Content-Disposition`/MIME-Parametern (dort korrekt gequotet) |
| `< > : " / \ | ? *`, Steuerzeichen | nein | echte Windows-Verbotszeichen, werden durch Leerzeichen ersetzt |
| Punkte/Leerzeichen am Ende | nein | Windows ignoriert sie sonst bzw. verweigert das Anlegen |
| Überlänge | nein | Dateiname ohne Endung auf 150 Zeichen begrenzt (NTFS: 255; Umlaute = 2 Byte in UTF-8) |

## 3. Geänderte Dateien

* **neu** `app/services/invoice_filename_service.py` – zentrale Funktion
* `app/routes/billing.py`
  * Import der zentralen Funktion
  * `_invoice_pdf_filename` entfernt
  * `_invoice_document_label` entfernt (Logik zentral)
  * 4 Aufrufstellen auf `build_invoice_pdf_filename(...)` umgestellt
  * `invoice_detail` übergibt `invoice_pdf_filename` an das Template
* `app/services/billing_service.py` – nutzt `invoice_document_label` aus dem Service
* `app/templates/billing/invoice_detail.html`
  * kanonischer Dateiname als `invoicePdfFilename` im Druck-Skript
  * `document.title` wird **nur während des Drucks** auf den Dateinamen (ohne
    `.pdf`) gesetzt und danach zurückgesetzt → Browser schlägt den korrekten
    Dateinamen vor, der Tab-Titel bleibt unverändert
* `tests/test_invoice_phase_d1.py`, `tests/test_payment_reminders.py`,
  `tests/test_membership_billing.py` – Erwartungen auf das neue Format
* **neu** `tests/test_invoice_filename_service.py` – 13 Tests der zentralen Logik
  (Browser-Dateiname zusätzlich in `test_invoice_phase_d1.py`)

## 4. Beispiele der erzeugten Dateinamen

| Fall | Dateiname |
|------|-----------|
| Beitragsrechnung | `Rechnung 2026-Beitragsrechnung 2027 #204-Sergey Zinov.pdf` |
| manuelle Rechnung | `Rechnung 2026-manuell #224-Marko Boudier.pdf` |
| Sprungrechnung | `Rechnung 2026-Sprünge #24-Cornelia Guntowski.pdf` |
| Gutschrift | `Gutschrift 2026-Sprünge #24-Cornelia Guntowski.pdf` |
| ohne Person | `Rechnung 2026-Sprünge #24.pdf` |
| Entwurf mit Vorschau-Nummer | `Rechnung 2026-Sprünge #225-Cornelia Guntowski.pdf` |

Alle Kanäle (Browser-Druck, E-Mail-Dialog, Zahlungserinnerung,
automatischer/manueller SMTP-Versand) liefern identische Namen.

## 5. Durchgeführte Tests

* `tests/test_invoice_filename_service.py` – 13 passed
* `tests/test_invoice_phase_d1.py` – 28 passed (inkl. Browser-Dateiname)
* `tests/test_payment_reminders.py` – 10 passed
* `tests/test_membership_billing.py -k send` – 5 passed (echtes PDF-Rendering)
* `tests/test_invoice_pdf_render_context.py`, `tests/test_invoice_list_payment_reminder_ui.py`,
  `tests/test_invoice_split_output.py`, `tests/test_invoice_phase_d2_d3.py` – 47 passed
* `tests/test_billing_manual_invoice_item.py`, `tests/test_manual_invoice_person_search.py`,
  `tests/test_invoice_payment_method_clear.py`, `tests/test_invoice_sepa_returned_quick_actions.py`,
  `tests/test_invoice_list_status_filter.py`, `tests/test_invoice_list_sepa_filters.py` – 22 passed
* `py_compile` aller geänderten Python-Dateien erfolgreich

## 6. Nicht getestete Bereiche

* Echter Outlook-/Exchange-Empfang und echter SMTP-Versand (nur Mock/Datenaufbau).
* Browser-UI-Interaktion (Druckdialog von Chrome/Edge/Firefox) – der Dateiname
  wurde per HTML-/JSON-Assertion geprüft, nicht in einem echten Browser.
* Nuitka-/Installer-Build (keine Änderung an Packaging/Deployment vorgenommen).
* Nicht ausgeführt: `tests/test_invoice_return_url.py`,
  `tests/test_membership_ux_improvements.py` – beide scheitern bereits vor der
  Änderung an einer Test-Fixture (`person.phone` NOT NULL), unabhängig von dieser
  Umstellung.
* Bestehende Altdateien im Dateisystem (bewusst keine Migration/Umbenennung).

