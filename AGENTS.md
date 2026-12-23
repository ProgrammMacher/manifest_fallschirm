# AGENTS.md – Hinweise für KI-Agenten

## ⚠️ Verbindliche Datenbank-Schutzregel (zuerst lesen)

Die folgenden Dateien sind **Echtdatenbanken mit realen Vereinsdaten** und
standardmäßig **READ ONLY**:

- `C:\manifest_fallschirm\data\manifest.db` (bisherige Entwicklung)
- `C:\manifest_fallschirm\data\database\manifest.db` (neue Entwicklung)
- `C:\ProgramData\ManifestFallschirm\data\manifest.db` (bisherige Produktion)
- `C:\ProgramData\ManifestFallschirm\data\database\manifest.db` (neue Produktion)

- Erlaubt ohne Freigabe: SELECT, Analysen, Diagnosen, Validierungen.
- Verboten ohne ausdrückliche Freigabe: Personen/Loads/Rechnungen/Mitgliedsbeiträge
  anlegen, ändern, archivieren oder löschen; Migrationen, Seeds, Aufräumskripte.
- Tests ausschließlich gegen In-Memory-/Temp-/Fixture-Datenbanken; niemals gegen
  eine der genannten Echtdatenbanken. Jeder Test mit `create_app()` muss
  `MANIFEST_DB_PATH` oder `MANIFEST_RUNTIME_HOME` auf ein temporäres Verzeichnis setzen.
- Vor jeder Datenänderung: Analyse → Auswirkungen → Änderungsplan → Freigabe → Umsetzung.
- Bei unklarem DB-Pfad: **STOPP**, Pfad/Umgebung dokumentieren, Freigabe einholen.

Die vollständige, verbindliche Fassung steht in **[`.clinerules`](./.clinerules)**.

## Projekt-Kurzinfo

- Flask-App (SQLite) für Fallschirmsport-Vereinsverwaltung (Loads, Abrechnung,
  Personen, Preismatrix).
- Tests: `python -m pytest tests -q` (verwenden isolierte Temp-Datenbanken).
- Migrations: Alembic unter `migrations/`; nicht ungefragt gegen Echtdaten ausführen.
