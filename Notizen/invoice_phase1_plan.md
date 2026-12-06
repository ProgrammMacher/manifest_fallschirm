# Phase 1 – Plan: `invoice.id` als einziger URL-Schlüssel

Stand: 06.12.2026 · Branch `nuitka-installer-hardening`
Geltungsbereich: ausschließlich Dateien in `C:\manifest_fallschirm`.

## Ziel

`/billing/invoice/<n>` wird **nur noch als `invoice.id`** aufgelöst. Alle Links und
Redirects auf `billing.invoice_detail` verwenden `invoice.id`. `return_url` bleibt
bei Statusaktionen erhalten. Eine Rechnung bleibt nach jeder Statusänderung dieselbe Rechnung.

## Nicht Bestandteil (bleibt unverändert)

`seq_number`, Rechnungsnummern, Nummernvergabe (`_finalize_invoice_for_billing`,
`_invoice_display_number*`, `_draft_virtual_display_numbers`), Entwurfslogik,
Hard Delete, Soft Delete, Rechnungs-, Zahlungs- und PDF-Daten, Datenbankinhalt,
Migrationen, Trigger, Ledger, `app_meta`.

Die Anzeigenummer (`#N`) bleibt in Texten, Titeln, PDF, Verwendungszweck und Listen
sichtbar. Sie wird nur nicht mehr als URL-Schlüssel benutzt.

## Betroffene Dateien

| Datei | Eingriff |
|---|---|
| `app/routes/billing.py` | (1) `invoice_detail` löst per `db.session`/`Invoice.query` mit `invoice_id` als DB-ID auf. `_get_invoice_by_display_number` entfällt. (2) Neuer kleiner Helfer `_invoice_detail_url(invoice_id)`: baut die Detail-URL mit `invoice.id` und hängt eine gültige `return_url` (Formular oder Query, geprüft mit `validate_return_url`) an. (3) Alle `url_for("billing.invoice_detail", invoice_id=<Anzeigenummer>)` in Redirects → `_invoice_detail_url(<id>)`. (4) `_invoice_route_number` liefert `invoice.id`. Delete- und Nummernlogik bleiben unangetastet. |
| `app/templates/billing/invoice_list.html` | Detail-Link (`detail_link`) mit `inv.id` statt `inv_no`. |
| `app/templates/billing/invoice_list_cancelled.html` | Link mit `inv.id`. |
| `app/templates/billing/membership.html` | Drei Links mit `invoice.id`. |
| `app/templates/billing/invoice_detail.html` | Hidden-Feld `return_url` (Makro `return_url_hidden`) in Formularen ergänzen, die auf die Detailseite zurückleiten und es noch nicht haben. Keine Änderung an Delete-Formularen. |

Die Routen `/invoice/<id>/…` (Aktionen) verwenden bereits die DB-ID und bleiben unverändert.

## Geplante Schritte

1. Plan schreiben (diese Datei).
2. `billing.py`: Helfer ergänzen, Auflösung umstellen, Redirects per Skript mit Trefferzählung ersetzen.
3. Templates umstellen, Hidden-Felder ergänzen.
4. Kontrolle per Suche: kein `invoice_detail` mehr mit Anzeigenummer.
5. Minimale Verifikation in einer temporären Datenbank (Rechnung mit `id ≠ seq_number`),
   danach vorhandene Tests mit Bezug zur Detailseite.
6. Bericht `invoice_phase1_report.md`.

## Risiken

| Risiko | Bewertung / Umgang |
|---|---|
| **Alte Lesezeichen/Links** `/billing/invoice/<seq_number>` zeigen künftig auf `id = <seq_number>`. Bei `id ≠ seq` ist das eine andere Rechnung oder 404. | Gewollte Folge der Vorgabe („einziger Schlüssel“). Es gibt **keinen** Fallback, weil er die Mehrdeutigkeit zurückbringen würde. Im Bericht dokumentiert. |
| Bestehende Tests rufen die Detailseite mit `seq_number` bzw. Anzeigenummer auf (`test_ku_tandemmaster_regressions.py`, `test_membership_billing.py`). Bei `id = seq` funktionieren sie weiter. | Vor und nach der Änderung laufen lassen. Brüche nur dann minimal auf `id` anpassen, wenn die Ursache nachweislich die Semantik ist. Bei Unklarheit stoppen und dokumentieren. |
| Entwurf: Die URL enthielt bisher teils die virtuelle Entwurfsnummer. Künftig immer die DB-ID. | Entwurfslogik und Anzeige bleiben unverändert. |
| `return_url` aus Formularfeld wird in eine Redirect-URL übernommen (Open-Redirect). | Nur nach `validate_return_url` (bestehender Helfer) und nur als Query-Parameter an eine feste interne URL. |
| `return_url` wird von `invoice_pay`, `invoice_mark_paid`, `invoice_set_payment_state` bereits als Redirect-Ziel genutzt (zurück zur Liste). | Dieses Verhalten bleibt unverändert. Nur der Fallback ohne `return_url` ändert sich nicht (schon `invoice.id`). |
| Mehr Hidden-Felder in Formularen. | Rein additiv. Fehlt die `return_url`, ändert sich nichts. |
| Mehrfaches Ersetzen per Skript. | Trefferzahl wird vorher festgelegt und geprüft. Es gibt keine Änderung an Delete-Routen. |

## Stopp-Kriterien

Ich stoppe und dokumentiere, statt zu entscheiden, wenn
- ein Test nur durch eine Architekturentscheidung (z. B. Fallback `seq → id`) grün würde,
- ein Redirect nicht eindeutig einer Rechnung zugeordnet werden kann,
- ein Eingriff Nummernvergabe, Delete-Logik oder Daten berühren müsste.

## Dokumentierte Zielvorgabe (nicht Teil von Phase 1)

Späterer Nummernkreis je Jahr: `2026 #1 … #n`, `2027 #1 … #n`, `2028 #1 … #n`.
Wird in Phase 1 **nicht** umgesetzt. Die Nummernvergabe bleibt unverändert.
