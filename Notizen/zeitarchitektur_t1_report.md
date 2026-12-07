# Zeitarchitektur T1 – Bericht

Stand: 07.12.2026. Basis: Phase D2 abgeschlossen. Keine Migration, keine Datenkorrektur.

## 1. Umgesetzte Änderungen

**Model-Defaults (9 Modelle):** Person, Aircraft, LoadEntry, MobilePersonIntakeDraft, PriceAuditLog, EmailSendLog, SepaExport, StatusDefinition, SepaConfig. Alle von `datetime.utcnow` + `server_default=db.func.now()` auf `lambda: now_local().replace(tzinfo=None)` ohne `server_default`.

**Archive/Delete:** Person.archive(), Aircraft.archive(), Flugplatz.archive(), billing.py Person-Platzhalter (Zeile 2082). Jeweils `datetime.utcnow()` → `now_local().replace(tzinfo=None)`.

**LoadEntry:** `mark_billed()` und `mark_paid()` von UTC auf lokal.

**mobile_person_intake_service.py:** 5 UTC-Aufrufe durch lokalen Helfer `_now_local_naive()` ersetzt.

**billing_service.py:** 3 UTC-Fallbacks (Preisperiode) durch `_local_now_naive()` ersetzt.

**person.py (Route):** `expires_at` für Lizenz-Token von UTC auf lokal.

**neutral_install_seed.py:** 1 UTC-Ersetzung auf lokal.

**app_settings.py:** `_utc_now_iso_seconds` → `_now_iso_seconds` (lokal), alle `_utc`-Suffixe aus JSON-Schlüsseln entfernt. Template `admin/database.html` auf `datetimeformat_display` umgestellt.

## 2. Nicht geänderte Bereiche

| Bereich | Grund |
|---|---|
| Load.created_at | UTC bleibt (Betriebstag-Logik) |
| load_service.py | Betriebstag unverändert |
| security/license.py | UTC fachlich korrekt |
| Historische Daten | Keine Migration |

## 3. Geänderte Dateien (18)

| Datei | Änderung |
|---|---|
| `app/models/person.py` | Default, `archive()` |
| `app/models/aircraft.py` | Default, `archive()` |
| `app/models/flugplatz.py` | `archive()` |
| `app/models/load_entry.py` | Default, `mark_billed()`, `mark_paid()` |
| `app/models/mobile_person_intake_draft.py` | Default |
| `app/models/price_audit_log.py` | Default |
| `app/models/email_send_log.py` | Default |
| `app/models/sepa_export.py` | Default |
| `app/models/sepa_config.py` | Beide Defaults |
| `app/models/status_definition.py` | Default |
| `app/services/mobile_person_intake_service.py` | 5 UTC → lokal |
| `app/services/billing_service.py` | 3 Fallbacks UTC → lokal |
| `app/services/neutral_install_seed.py` | 1 UTC → lokal |
| `app/routes/billing.py` | `person.deleted_at` |
| `app/routes/person.py` | `expires_at` |
| `app/helpers/app_settings.py` | Funktion, Schlüssel |
| `app/templates/admin/database.html` | Filter, Feldnamen |
| `tests/test_zeitarchitektur_t1.py` | Neu, 18 Tests |

**Verbleibende UTC-Stellen nach T1:** `models/load.py:54` (Load.created_at, Betriebstag) und `security/license.py` (Lizenz).

## 4. Testergebnisse

- **T1-Tests:** 18 bestanden
- **Bestehende Tests:** 109 weiterhin bestanden

## 5. Risiken

- Mischdaten (alte UTC, neue lokal) – bewusst akzeptiert, keine Korrektur
- `db.func.now()` entfernt – keine automatische SQLite-Zeit mehr, Python-Default greift
- app_settings JSON-Schlüssel umbenannt – alte Metadaten verfallen (unkritisch)


T2 bewusst verworfen.

Begründung:
Kein betrieblicher Nutzen.
Nur architektonischer Schönheitsgewinn.