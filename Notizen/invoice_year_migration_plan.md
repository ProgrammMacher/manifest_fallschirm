# Phase A – Plan: Einführung von `invoice_year`

Stand: 06.12.2026 · Geltungsbereich: ausschließlich `C:\manifest_fallschirm`
Datenbank: ausschließlich `C:\manifest_fallschirm\data\manifest.db`

## Ziel

Neue Spalte `invoice.invoice_year`. Alle bestehenden finalen Rechnungen erhalten `invoice_year = 2026`.
Keine Änderung an `id`, `seq_number` oder Fachdaten. Danach Stopp (Phasen B, C, D nicht Teil dieses Schritts).

## Geplante Änderungen

| Datei | Änderung |
|---|---|
| `migrations/versions/20261207_invoice_year.py` (neu) | Revision nach `20261206_membership_data`: Spalte anlegen, füllen, Unique-Index (`invoice_year`, `seq_number`) anlegen |
| `app/models/invoice.py` | Feld `invoice_year` (nullable Integer) und Index `ux_invoice_year_seq` im Modell, damit Modell und Schema übereinstimmen |
| `tests/fixtures/upgrade_schemas/20261206_membership_data.sql` (neu) | eingefrorener Vorgänger-Schemastand, vom vorhandenen Migrationsgerüst verlangt |
| `tests/migration_cases/test_20261207_invoice_year.py` (neu) | kleiner Migrationstest, vom Gerüst verlangt |
| `tests/test_migrations_sourceless.py` | erwartete Head-Revision von `20261206_…` auf `20261207_invoice_year` |

Keine Änderung an Routen, Templates, Nummernvergabe, Zahlungs-, Delete- oder PDF-Code.

## Verhalten der Migration

1. Spalte `invoice_year INTEGER NULL` (nur wenn noch nicht vorhanden).
2. Befüllung nur für Zeilen mit `seq_number IS NOT NULL` und `invoice_year IS NULL`:
   Jahr aus `created_at`. Das ist dasselbe Jahr, das schon heute auf PDF, Label und Verwendungszweck steht.
   In dieser Datenbank liegen alle 223 Rechnungen in 2026, das Ergebnis ist also überall `2026`.
   Entwürfe behalten `NULL`.
3. Unique-Index (`invoice_year`, `seq_number`). Der bestehende globale Index `ix_invoice_seq_number` bleibt unverändert.
4. Selbstprüfung mit Abbruch: jede nummerierte Rechnung hat ein Jahr, kein Jahr ist `NULL` bei vorhandener Nummer.
5. Downgrade: entfernt nur den neuen Index. Die Spalte bleibt (wie bei früheren Revisionen), damit kein Datenverlust entsteht.

Abweichung von der wörtlichen Vorgabe „`= 2026`“: Die Migration berechnet das Jahr aus `created_at`, statt eine feste 2026 zu setzen.
Hier ist das Ergebnis identisch. Bei fremden Datenbanken mit Rechnungen aus 2025 wäre ein fester Wert falsch.

## Vorgehen (Reihenfolge)

1. Code, Snapshot und Test anlegen.
2. Migration zuerst auf einer **Kopie** von `data/manifest.db` unter `build\phase_a\` ausführen und prüfen.
3. Erst nach bestandener Prüfung auf `data/manifest.db`, mit vorheriger Sicherung als **neue** Datei in `data\backup`.
4. Zeilenvergleich vor/nach: alle bisherigen Spalten, alle anderen Tabellen unverändert.
5. Bericht `invoice_year_migration_report.md`, dann Stopp.

## Auswirkungen

- Für Benutzer: keine sichtbare Änderung. Nichts liest `invoice_year` in Phase A.
- Der Start der App würde die Migration auf jeder Datenbank automatisch ausführen (vorhandenes Verhalten des Migrationsgerüsts, mit Sicherung und Rollback).

## Risiken

| Risiko | Einschätzung / Maßnahme |
|---|---|
| Fachdaten verändert | gering: Es wird nur die neue Spalte geschrieben. Zeilenvergleich vor/nach. |
| Schema/Modell weichen ab (Tests schlagen an) | Index im Modell mit identischem Namen. Der Schema-Vergleichstest prüft das. |
| Rechnungen, die nach Phase A finalisiert werden, bekommen `invoice_year = NULL`, weil die Nummernvergabe unverändert bleibt | **bewusst offen.** Wird in Phase B/C behandelt (Auffüllung und Vergabe). Phase B muss `NULL` tolerieren. Vorschlag: Setzen des Jahres bei der Finalisierung als erster Schritt von Phase B. |
| Randfälle am Jahreswechsel durch UTC-Zeitstempel | In dieser DB: 0 Rechnungen am 31.12./01.01. |
| Rollback nach Migration | Sicherungsdatei vorhanden. Der Downgrade entfernt den Index, die Spalte bleibt. |
| Geschützte Sicherung `…_echte_Nummern_unsortiert.db` | wird nicht geöffnet, nur Dateimetadaten werden verglichen |
