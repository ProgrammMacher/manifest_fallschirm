# Phase B+C – Bericht: URL `JJJJ-N` und Nummernkreis je Rechnungsjahr

Stand: 06.12.2026 · Geltungsbereich: ausschließlich `C:\manifest_fallschirm`, Datenbank `data\manifest.db`.
Nach diesem Bericht wurde gestoppt. Phase D (Sortierung, CSV/XLSX, Label, SEPA, Exporte) ist **nicht** umgesetzt.

## 1. Ergebnis

- Kanonische Detail-URL: `/billing/invoice/<invoice_year>-<seq_number>`, zum Beispiel `/billing/invoice/2026-193` (id 196).
- Alte ID-URL `/billing/invoice/196` leitet per **302** auf `/billing/invoice/2026-193` weiter. Die Query (`return_url`) bleibt erhalten.
- Entwürfe haben keine Nummer und bleiben bei der ID-URL (200, keine Weiterleitung).
- Neue Nummernvergabe: Rechnungsjahr = Finalisierungsjahr (Ortszeit), Nummer = höchste Nummer des Jahres + 1, jedes Jahr beginnt bei 1.
- Bestand unverändert: 223 Rechnungen, alle `invoice_year = 2026`, Nummern 1–223.

## 2. Geänderte und neue Dateien

| Datei | Änderung |
|---|---|
| `app/routes/billing.py` | Entfernt: `_next_free_invoice_seq`, `_draft_virtual_display_numbers` (Lückenfüllung), `_invoice_route_number`. Neu: `_next_invoice_number_for_year`, `_assign_invoice_number` (atomare Vergabe in einem UPDATE), `_invoice_url_key`. Geändert: `_finalize_invoice_for_billing`, `_invoice_display_number_for_detail` (Entwurf zeigt die nächste freie Nummer des laufenden Jahres als Vorschau), `_invoice_detail_url` (liefert `JJJJ-N`), `_get_invoice_for_detail` (löst `JJJJ-N` oder reine ID auf), `invoice_detail` (Routenparameter jetzt `string`, 302-Weiterleitung), Template-Helfer `invoice_url_key`. |
| `app/models/invoice.py` | `seq_number` nicht mehr global eindeutig (nur noch Index). Eindeutigkeit liegt in `ux_invoice_year_seq` (`invoice_year`, `seq_number`). |
| `migrations/versions/20261208_invoice_number_per_year.py` | neu, siehe Abschnitt 3 |
| `app/templates/billing/invoice_list.html` | Detail-Link und „Aktion“-Link mit `invoice_url_key(inv)`. JS-Regex erkennt jetzt `\d+` und `\d{4}-\d+`, sonst ginge `return_url` aus der Liste verloren. |
| `app/templates/billing/invoice_list_cancelled.html`, `membership.html` | Links mit `invoice_url_key(...)` (4 Stellen) |
| `tests/fixtures/upgrade_schemas/20261207_invoice_year.sql` | neu, eingefrorener Vorgänger-Schemastand (vom Migrationsgerüst verlangt) |
| `tests/migration_cases/test_20261208_invoice_number_per_year.py` | neu, 4 kleine Tests |
| `tests/migration_cases/test_20261206_membership_data.py`, `tests/test_migrations_sourceless.py` | erwartete Head-Revision `20261208_…` |
| `tests/test_membership_billing.py` | ein Detail-GET per ID mit `follow_redirects=True` statt per Nummer |

Nicht geändert: die 25 Aktionsrouten (bleiben bei der ID), Zahlungs-, PDF-, Delete-Logik (Hard Delete bleibt unverändert).

## 3. Datenbankänderungen

Revision `20261208_invoice_number_per_year` (Vorgänger `20261207_invoice_year`):
- Der globale **Unique**-Index `ix_invoice_seq_number` wird durch einen normalen Index gleichen Namens ersetzt.
- Der Unique-Index `ux_invoice_year_seq` (`invoice_year`, `seq_number`) wird vorher sichergestellt.
- Nummerierte Rechnungen ohne Jahr würden das Jahr aus `created_at` erhalten. Hier trifft das auf keine Zeile zu.

## 4. Testergebnisse

**Szenario-Prüfung in temporärer Datenbank** (`MANIFEST_DB_PATH` auf eine Datei unter `build\`, danach gelöscht), 29 von 29 Prüfungen bestanden:

| Bereich | Geprüft |
|---|---|
| URL | `GET /invoice/2026-193` → 200, `id=196`. `GET /invoice/196?return_url=…` → 302 auf `/billing/invoice/2026-193?return_url=…`. Weiterleitungsziel → 200. |
| ID bleibt ID | `GET /invoice/193` löst als **ID** auf (Rechnung 2026 #190), nicht als Nummer 193. |
| Entwurf | bleibt bei der ID-URL (200, keine Weiterleitung) |
| Ungültig | `2026_193`, `2026-0193`, `2026-`, `-193`, `20260-1`, `2026-193x`, `abc`, `2026-999999999999`, `2027-1` (nicht vorhanden) → 404 |
| Statuswechsel | `unpay` und `pay` leiten auf `/billing/invoice/2026-193` zurück, `return_url` bleibt erhalten, `id`, `invoice_year`, `seq_number` bleiben gleich |
| Nummernvergabe | 2026: nach 193 folgt 194 (keine Lückenfüllung). 2027 beginnt bei 1, dann 2. 2028 beginnt bei 1. 2026 läuft mit 195 weiter. |
| Bestehende Rechnung | erneute Finalisierung ändert Jahr und Nummer nicht |
| Beitragsjahr | Mitgliedsrechnung `membership_year=2027` erhält Rechnungsjahr 2026, das Beitragsjahr bleibt 2027 |
| DEV | höchste Rechnung (2027 #3) per Hard Delete gelöscht, die nächste finalisierte Rechnung erhält wieder 2027 #3 |

**Vorhandene Tests** (Rechnungs-, Membership-, Migrations- und Schematests): **136 bestanden, 1 Fehler.**
- Der eine Fehler ist `test_migrations_sourceless.py::test_missing_legacy_archive_and_payload_columns_are_added`.
  Er trat bereits im unveränderten Ausgangsstand und nach Phase A in dieser Reihenfolge auf und besteht bei einem Einzellauf der Datei.
- Neu rot war nach der Umstellung nur `test_membership_qr_uses_same_single_line_purpose` (302 statt 200 beim Aufruf per Nummer). Der Aufruf geht jetzt per ID mit `follow_redirects=True`.
- Nicht ausgeführt: die gesamte Testsuite sowie `test_admin_guard_ux` und `test_membership_ux_improvements`, die schon vor meinen Änderungen aus Umgebungs- beziehungsweise Setup-Gründen auffällig waren.
- Ein automatischer Test für den Hard-Delete-Wiederverwendungsfall und für die 302-Weiterleitung existiert nur als Szenario-Skript, nicht als dauerhafter Test in `tests\`. Das habe ich bewusst so gehalten (keine neuen umfangreichen Testsuiten).

## 5. Risiken und offene Punkte

- **Alte Links `/billing/invoice/<Zahl>`** sind und bleiben ID-Links. Wer vor Phase 1 die Rechnungsnummer in der URL hatte, landet auf der Rechnung mit dieser **ID**. Das ist keine neue Folge, aber sie bleibt.
- **Phase D steht aus.** Bis dahin gilt:
  - Sortierung der Liste, CSV/XLSX-Export und Statistik-Labels nutzen weiter nur die Nummer (ohne Jahr). Solange nur 2026 existiert, ist das unauffällig. Ab der ersten Rechnung 2027 mischen sich dort „2027 #1“ und „2026 #1“.
  - `routes/load.py` zeigt als „Rechnungsnummer“ weiter die **DB-ID** (vorbestehender Fehler).
  - SEPA: `invoice_number_snapshot` und `InstrId` bestehen nur aus der Nummer und wären ab 2027 nicht mehr eindeutig. `EndToEndId` nutzt die ID und ist unkritisch. Bisher gibt es keine SEPA-Exporte.
  - Verwendungszweck und Dateiname nutzen weiter das Jahr aus `created_at`. Bei einem Entwurf vom Vorjahr, der im neuen Jahr finalisiert wird, kann das Jahr im Verwendungszweck vom Rechnungsjahr abweichen.
- **Entwurfsanzeige:** Entwürfe zeigen als Vorschau die nächste freie Nummer des laufenden Jahres. Sie ist nicht reserviert und bei mehreren Entwürfen identisch.
- **Jahreswechsel:** Eine im Dezember angelegte und im Januar finalisierte Rechnung erhält das Jahr 2027, das Datum auf dem Beleg bleibt das Erstelldatum (`created_at`). Das war so festgelegt, ist aber ungewohnt.
- **Gleichzeitige Finalisierung:** Die Nummer wird in einem einzigen UPDATE vergeben, der Unique-Index fängt Doppelungen ab. Einen Test mit echten parallelen Zugriffen gibt es nicht.
- **DEV:** Löscht man in DEV eine **mittlere** Rechnung, bleibt die Lücke bestehen, weil es keine Lückenfüllung mehr gibt. Nur die höchste Nummer eines Jahres wird wieder frei. Eine Absicherung, dass nur die neueste Rechnung gelöscht werden kann, gibt es nicht und war nicht Teil des Auftrags (Hard Delete unverändert).
- **PROD:** Die Soft-Delete-Logik ist unverändert. Eine stornierte höchste Rechnung behält ihre Nummer, sie wird nicht neu vergeben.
- **Rollback:**
  - Datenbank aus `manifest_2026-12-06_vor_phase_BC_nummernkreis.db` zurückspielen, solange noch keine Rechnung im Jahr 2027 existiert.
  - Alternativ `alembic downgrade 20261207_invoice_year`. Das ist nur möglich, solange keine Nummer in mehreren Jahren vorkommt, sonst bricht es mit einer Meldung ab.
  - Nach der ersten Rechnung 2027 ist ein Rückbau ohne Datenverlust nicht mehr möglich.
- **Automatische Migration:** Das Migrationsgerüst führt die Revision beim Start auf jeder Installation aus, die diesen Code erhält (mit Sicherung und Rollback).
- **Commit-Stand:** Phase 1 und A sind committet (`43e95493`, Tag `invoice-phase1-phaseA`). Die Änderungen aus B+C sind **nicht** committet.

## 6. Prüfumgebung

- Die Prüfungen liefen mit temporären Datenbanken beziehungsweise auf einer Kopie. Die Vergleichsläufe verwendeten umgelenkte Verzeichnisse (`PROGRAMDATA`, `PROGRAMFILES`), damit kein Zugriff außerhalb von `C:\manifest_fallschirm` stattfand.
- Die Hilfsordner unter `build\` sind gelöscht. Neu in `data\backup` liegt nur die Sicherung `manifest_2026-12-06_vor_phase_BC_nummernkreis.db`.

- **Keine Zeile einer Fachtabelle wird verändert.** `id`, `seq_number`, `invoice_year`, Personen, Beträge, Positionen, Zahlungen, Mahnungen, PDFs und E-Mail-Daten bleiben unberührt.
- Der Downgrade bricht mit einer Meldung ab, wenn Nummern in mehreren Jahren mehrfach vorkommen, und stellt sonst den globalen Unique-Index wieder her.

Ausführung auf `data\manifest.db`:
1. Zuerst auf einer Kopie unter `build\` (danach gelöscht): Zeilenvergleich vor/nach über alle 25 Tabellen, verändert war nur `alembic_version`.
2. Sicherung als neue Datei: `data\backup\manifest_2026-12-06_vor_phase_BC_nummernkreis.db` (`quick_check` ok, 223 Rechnungen).
3. Migration auf der Live-Datenbank, gleiches Ergebnis: nur `alembic_version` geändert.
4. Danach: `quick_check`, `integrity_check` ok, `foreign_key_check` leer. 223 Rechnungen, 603 Positionen, 2 Mahnungen unverändert. Nr. 193 = `id` 196 = Jahr 2026.
5. Die geschützte Sicherung `…_echte_Nummern_unsortiert.db` wurde nicht geöffnet. Größe und Änderungsdatum sind unverändert.
