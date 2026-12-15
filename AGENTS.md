# AGENTS.md – Hinweise für KI-Agenten

## ⚠️ Verbindliche Datenbank-Schutzregel (zuerst lesen)

`C:\manifest_fallschirm\data\manifest.db` ist eine **Echtdatenbank mit realen
Vereinsdaten**. Sie ist standardmäßig **READ ONLY**.

- Erlaubt ohne Freigabe: SELECT, Analysen, Diagnosen, Validierungen.
- Verboten ohne ausdrückliche Freigabe: Personen/Loads/Rechnungen/Mitgliedsbeiträge
  anlegen, ändern, archivieren oder löschen; Migrationen, Seeds, Aufräumskripte.
- Tests ausschließlich gegen In-Memory-/Temp-/Fixture-Datenbanken; niemals gegen
  `data/manifest.db`. Jeder Test mit `create_app()` muss `MANIFEST_DB_PATH` oder
  `MANIFEST_RUNTIME_HOME` auf ein temporäres Verzeichnis setzen.
- Vor jeder Datenänderung: Analyse → Auswirkungen → Änderungsplan → Freigabe → Umsetzung.
- Bei unklarem DB-Pfad: **STOPP**, Pfad/Umgebung dokumentieren, Freigabe einholen.

Die vollständige, verbindliche Fassung steht in **[`.clinerules`](./.clinerules)**.

## Projekt-Kurzinfo

- Flask-App (SQLite) für Fallschirmsport-Vereinsverwaltung (Loads, Abrechnung,
  Personen, Preismatrix).
- Tests: `python -m pytest tests -q` (verwenden isolierte Temp-Datenbanken).
- Migrations: Alembic unter `migrations/`; nicht ungefragt gegen Echtdaten ausführen.
