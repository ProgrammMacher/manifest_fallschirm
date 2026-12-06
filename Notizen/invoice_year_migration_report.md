# Phase A – Bericht: Einführung von `invoice_year`

Stand: 06.12.2026 · Plan: `invoice_year_migration_plan.md`
Geltungsbereich: ausschließlich `C:\manifest_fallschirm`, Datenbank `data\manifest.db`.
Phasen B, C und D wurden **nicht** umgesetzt. Es wartet nur diese Freigabe.

## 1. Ergebnis

- `invoice.invoice_year` existiert und ist bei **allen 223 Rechnungen auf 2026** gesetzt.
- `id`, `seq_number` und alle Fachdaten sind unverändert.
- Alembic-Stand: `20261207_invoice_year`. `quick_check`, `integrity_check` und `foreign_key_check` sind in Ordnung.
- Rechnung Nr. 193 (`id=196`) hat `invoice_year = 2026`.

## 2. Geänderte und neue Dateien

| Datei | Art | Änderung |
|---|---|---|
| `migrations/versions/20261207_invoice_year.py` | neu | Spalte `invoice_year` (nullable), Befüllung, Unique-Index (`invoice_year`, `seq_number`), Selbstprüfung. Der Downgrade entfernt nur den Index, die Spalte bleibt. |
| `app/models/invoice.py` | geändert | Feld `invoice_year` und Index `ux_invoice_year_seq` im Modell, damit Modell und Schema übereinstimmen. Keine Logik. |
| `tests/fixtures/upgrade_schemas/20261206_membership_data.sql` | neu | eingefrorener Vorgänger-Schemastand, vom Migrationsgerüst verlangt |
| `tests/migration_cases/test_20261207_invoice_year.py` | neu | 3 kleine Tests (Jahr aus `created_at`, Idempotenz und Downgrade, doppeltes Paar abgelehnt) |
| `tests/migration_cases/test_20261206_membership_data.py` | geändert | Erwartung „Head“ von `20261206` auf `20261207` (`HEAD_REVISION`), 3 Stellen |
| `tests/test_migrations_sourceless.py` | geändert | erwartete Head-Revision, 1 Stelle |
| `Notizen/invoice_year_migration_plan.md` | neu | Plan vor der Umsetzung |

Nicht geändert: Routen, Templates, Nummernvergabe, Zahlungs-, PDF- und Delete-Logik, der Index auf `seq_number`.
Die Änderungen aus Phase 1 (URL-Schlüssel `invoice.id`) sind weiterhin nicht committet.

## 3. Durchgeführte Migration

- Zuerst auf einer **Kopie** der Datenbank unter `build\` geprüft, danach auf `data\manifest.db`.
- Vor der Live-Migration entstand die Sicherung `data\backup\manifest_2026-12-06_vor_phase_A_invoice_year.db`
  (SQLite-Backup-API, `quick_check` ok, 223 Rechnungen). Ihr Datei-Hash weicht von der Live-Datenbank ab
  (`B8E37ADD…` gegen `90C759B3…`), weil die Backup-API die Datei neu schreibt. Den Inhalt habe ich nur über
  `quick_check` und die Rechnungsanzahl geprüft, nicht Zeile für Zeile.
- Befüllung: `invoice_year = Jahr(created_at)` für nummerierte Rechnungen. Das Ergebnis ist hier überall 2026.
  Das ist keine fest gesetzte 2026, sondern abgeleitet. Das weicht von Ihrer wörtlichen Vorgabe ab. Bei dieser Datenbank
  ist das Ergebnis identisch, bei Datenbanken mit Rechnungen aus 2025 wäre ein fester Wert falsch.
- Indizes danach: `ix_invoice_seq_number` (global, unverändert) und neu `ux_invoice_year_seq` (`invoice_year`, `seq_number`).

## 4. Nachweis, dass nichts verändert wurde


## 5. Tests

- Migrations- und Schematests (`tests/migration_cases`, `test_upgrade_schema_contract`, `test_migrations_sourceless`): **30 bestanden**.
  Darunter der Vergleich Modell gegen Schema und alle eingefrorenen Snapshots.
- Zusätzlich 8 Rechnungs-Testdateien plus Membership-Workflow: kombiniert **131 bestanden, 1 Fehler**.
- Der eine Fehler ist `test_migrations_sourceless.py::test_missing_legacy_archive_and_payload_columns_are_added`.
  Er tritt **auch im unveränderten Ausgangsstand** auf, wenn die Tests in dieser Reihenfolge laufen (Ausgangsstand: 1 Fehler, 118 bestanden),
  und besteht bei einem Einzellauf der Datei (15 bestanden). Es ist also ein Reihenfolge-Effekt, keine Folge dieser Änderung.
- Nicht ausgeführt: die gesamte Testsuite und `test_admin_guard_ux` (die Datenbankauswahl hängt dort von der Umgebung ab).

## 6. Auswirkungen und Risiken

- **Für Benutzer:** keine sichtbare Änderung. Nichts liest `invoice_year`.
- **Neue Rechnungen nach Phase A:** `_finalize_invoice_for_billing` ist unverändert. Eine jetzt neu finalisierte Rechnung
  bekommt `invoice_year = NULL`. Phase B muss `NULL` tolerieren und das Jahr bei der Finalisierung setzen.
  **Bis dahin sollten keine neuen Rechnungen finalisiert werden**, sonst muss das Jahr nachgetragen werden.
- **Nummer und Jahr:** Der neue Index erlaubt dieselbe Nummer in verschiedenen Jahren. Der globale Index auf `seq_number`
  verhindert das noch bewusst. Er entfällt erst in Phase C.
- **Rollback:** Datenbank aus `manifest_2026-12-06_vor_phase_A_invoice_year.db` zurückspielen (verliert Änderungen seit der Sicherung),
  oder `alembic downgrade 20261206_membership_data` (entfernt nur den Index, die Spalte bleibt).
- **Automatische Migration:** Das Migrationsgerüst führt die Revision beim App-Start auf jeder Datenbank aus (mit Sicherung und Rollback).
  Das gilt für jede Installation, die diesen Code erhält.

## 7. Vorgehen bei der Prüfung

- Die Tests liefen mit temporären Datenbanken. Die Vergleichsläufe auf dem Ausgangsstand liefen mit umgelenkten Verzeichnissen
  (`PROGRAMDATA`, `PROGRAMFILES`), damit kein Zugriff außerhalb von `C:\manifest_fallschirm` stattfindet.
- Die Hilfsordner `build\baseline` und `build\phase_a` sind gelöscht. Neu in `data\backup` liegt nur die genannte Sicherung.

## 8. Nächster Schritt

Phase B (URL `2026-193`) beginnt erst nach Ihrer Freigabe.

Zeilenvergleich (Hash über alle bisherigen Spalten, Tabelle für Tabelle, Spalte `invoice_year` ausgenommen) vor und nach der Live-Migration:

| Prüfung | Ergebnis |
|---|---|
| Tabellen | 25 |
| Tabellen mit veränderten Zeilen oder Spalten | nur `alembic_version` (Versionsnummer) |
| Rechnungen / Positionen / Mahnungen | 223 / 603 / 2, unverändert |
| `invoice_year` | 223 × 2026, 0 Rechnungen mit Nummer ohne Jahr |
| Entwürfe / stornierte Rechnungen | 0 / 0 |
| Geschützte Sicherung `…_echte_Nummern_unsortiert.db` | nur Größe und Änderungsdatum verglichen, **nicht geöffnet**, unverändert |
| Hash der Live-DB vor der Migration | `90C759B3…D824174` (identisch mit dem Stand beim Anlegen Ihrer Sicherung) |
