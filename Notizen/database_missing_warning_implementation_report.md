# Umsetzungsbericht: Warnung vor stiller Neuanlage einer leeren Datenbank

**Datum:** 14.12.2026  
**Grundlage:** `Notizen/database_startup_message_analysis.md`  
**Umfang:** Nur die Schutzlücke „bestehende Installation + fehlende DB + automatische leere Neuanlage“ wurde geschlossen. Keine Änderungen an Rechnungen, Mitgliedern, Import/Export, Schema, Migrationen oder weiteren UX-Bereichen.

---

## 1. Ziel und Ergebnis

Bisher wurde eine fehlende Datenbank immer wie eine Erstinstallation behandelt:
Es wurde still eine neue leere DB erzeugt. Bei einer bestehenden Installation
konnte das wie ein Datenverlust wirken.

Neu:

- Existieren Hinweise auf eine bereits verwendete Installation und fehlt die
  erwartete DB, erscheint ein verständlicher Ja/Nein-Dialog.
- **Ja** → neue leere Datenbank wird angelegt.
- **Nein** oder Schließen des Fensters (X) → Anwendung wird beendet, ohne eine
  DB anzulegen.
- Ohne diese Hinweise (echte Erstinstallation) bleibt der Start unverändert
  still und automatisch.
- Ist die DB vorhanden, ändert sich nichts.

---

## 2. Erkennungslogik für bestehende Installation

Neue Datei `app/helpers/database_creation_guard.py`.

Die Prüfung erfolgt nur, wenn der ermittelte Datenbankpfad **nicht existiert**
und es kein Entwicklungs-/In-Memory-Start ist.

Als Hinweise auf eine bestehende Installation werden ausschließlich bereits
vorhandene Marker im Datenverzeichnis der erwarteten DB verwendet:

| Marker | Bedeutung |
|---|---|
| `data\backup\` (Verzeichnis) | bei vorhandener DB wird bei jedem Start eine Sicherung angelegt |
| `data\upgrade_report.txt` | Upgrade-/Prüfbericht einer bestehenden DB |
| `data\migration_notice.json` | Status eines früheren Migrationshinweises |

Es wurde **kein neuer Installationsmarker** eingeführt. Die Marker werden
relativ zum Verzeichnis der erwarteten `manifest.db` geprüft.

Sind keine Marker vorhanden, wird von einer Erstinstallation ausgegangen und
wie bisher automatisch eine neue DB erzeugt.

---

## 3. Dialog

Vor `db.create_all()` im Zweig `database_was_missing` wird bei vorhandenen
Markern ein nativer Windows-Dialog angezeigt:

```
Die erwartete Datenbank wurde nicht gefunden.

Erwarteter Speicherort:
<vollständiger Pfad>

Es würde eine neue leere Datenbank erstellt werden.
Vorhandene Sicherungen bleiben unverändert.

Möchten Sie fortfahren?
```

Schaltflächen:

- **Ja** → `db.create_all()`, Alembic-Stamp und neutrale Stammdaten wie bisher.
- **Nein** → `DatabaseCreationCancelled`; der Launcher beendet die Anwendung
  ohne Fehlerdialog und ohne DB-Neuanlage.
- **X / Abbrechen** → `MessageBoxW` liefert `IDCANCEL` (2); wird wie **Nein**
  behandelt.

Titel: `MANIFeST OU - Datenbank fehlt`.

---

## 4. Geänderte Dateien

| Datei | Änderung |
|---|---|
| `app/helpers/database_creation_guard.py` | **Neu:** Markererkennung, Ja/Nein-Dialog, `DatabaseCreationCancelled` |
| `app/__init__.py` | Prüfung vor `db.create_all()` bei fehlender DB; Entwicklungs-/In-Memory-Start ausgenommen |
| `manifest_launcher.py` | `DatabaseCreationCancelled` wird ohne zusätzlichen Fehlerdialog behandelt (sauberer Abbruch) |
| `tests/test_database_creation_guard.py` | **Neu:** Marker, Ja/Nein/X, Integration mit `create_app` |
| `Notizen/database_missing_warning_implementation_report.md` | Dieser Bericht |

Nicht geändert: `installer/`, `start_manifest_prod.vbs`, Schema,
Migrationen, Import/Export, Rechnungen, Mitglieder, übrige UX.

---

## 5. Testergebnisse

### 5.1 Neue Tests

`tests/test_database_creation_guard.py` – **8 Tests**:

- Markererkennung für Backup-Verzeichnis, Upgrade-Report und Migration-Notice
- Erstinstallation ohne Marker: kein Dialog
- bestehende Installation ohne DB: Nein → `DatabaseCreationCancelled`, keine DB
- bestehende Installation ohne DB: Ja → DB wird angelegt
- Dialog-Mapping: 6 (Ja) = Zustimmung; 7 (Nein) und 2 (X) = Ablehnung
- `create_app` mit frischer DB: kein Dialog
- `create_app` mit vorhandener DB: kein Dialog
- `create_app` mit fehlender DB und Markern: Ja/Nein-Pfad

### 5.2 Gesamte fokussierte Suite

```
115 passed
```

Enthalten u. a.:

- neue Guard-Tests
- `test_runtime_status_ux.py`
- Admin-Datenbanktests
- Launcher-/Single-Instance-Tests
- Neutral-Offline-/Installer-Hardening-Tests
- Upgrade-Review- und Rechnungs-Dateinamen-Tests

Zusätzlich:

```
tools/test_nuitka_packaging.py: 7 passed, 54 subtests passed
```

`py_compile` für Guard, `app/__init__.py` und Launcher: OK.

### 5.3 Automatisierte Integrationstests

- Erstinstallation ohne DB und ohne Marker: DB wird automatisch angelegt;
  keine zusätzliche Meldung.
- Bestehende Installation mit DB: kein Dialog; regulärer Start.
- Bestehende Installation ohne DB, Marker vorhanden, **Nein/X**: Start wird
  abgebrochen; keine neue DB.
- Bestehende Installation ohne DB, Marker vorhanden, **Ja**: neue DB wird
  angelegt.
- Vorhandene, aber beschädigte/nicht lesbare DB: unveränderter bestehender
  Fehlerpfad; keine neue Logik.

Der native Windows-Dialog wurde in den Tests über die Ergebniswerte
6 (Ja), 7 (Nein), 2 (X) simuliert; ein manueller Klicktest des Dialogs ist
nicht Teil dieses automatisierten Laufs.

---

## 6. Bestätigte unveränderte Normalfälle

- **Erstinstallation ohne DB:** unverändert; automatische Neuanlage.
- **Regulärer Start mit vorhandener DB:** unverändert; keine zusätzliche
  Meldung.
- **Erfolgreiche Migration / normales Upgrade:** unverändert; keine neue
  Meldung durch diesen Auftrag.
- **Datenbankauswahl:** unverändert.
- **Fehler bei beschädigter/nicht lesbarer DB:** unveränderte bestehende
  Fehlerbehandlung.
- **Schema, Migrationen, Import/Export, Rechnungen, Mitglieder:** nicht
  verändert.
- **Installer/VBS:** nicht verändert.

---

## 7. Restrisiken und Hinweise

1. **Marker können fehlen:** Wurden Backup-Ordner, Upgrade-Report und
   Migrationshinweis manuell gelöscht, kann eine bestehende Installation nicht
   mehr erkannt werden; dann wird wie bisher automatisch eine neue DB
   angelegt. Ein künftiger Installationsmarker könnte das robuster machen,
   wurde hier bewusst nicht eingeführt.
2. **Keine automatische Wiederherstellung:** Der Dialog bietet nur „Ja =
   leer neu anlegen“ oder „Nein = abbrechen“. Eine Wiederherstellung aus einer
   Sicherung ist nicht Teil dieses Auftrags.
3. **Nativer Dialog:** Die Entscheidung ist nur auf Windows interaktiv. Auf
   Nicht-Windows-Systemen wird bei vorhandenen Markern sicher abgebrochen
   (keine stille Neuanlage).
4. **Installierte EXE:** Die Änderung ist im Quellstand umgesetzt; für die
   installierte Anwendung ist – wie bei den vorherigen Änderungen – ein
   Neubau/Neuinstallation über die bestehende Pipeline erforderlich.
5. **Kein Commit/Push:** Die Änderungen sind nur lokal vorhanden.

