# UX-Verbesserung: Mitgliedsbeitragsworkflow

## Zusammenfassung der Änderungen

### Problem 1: Verwirrende Navigation nach Speicherung
**Beobachtung**: Nach dem Speichern einer Mitgliedsbeitragsrechnung sprang die Anwendung zu einer anderen Rechnung.

**Ursache**: Die `invoice_save` Route leitete immer zu `invoice_detail` zurück und verwendete virtuelle Rechnungsnummern für Entwürfe, die nach dem Speichern neu berechnet wurden.

**Lösung**: Mitgliedsbeitragsrechnungen kehren nach dem Speichern zur Jahresübersicht zurück.

**Änderung in `app/routes/billing.py`, Zeile 3687-3692**:
```python
# Bei Mitgliedsbeitragsrechnungen zurück zur Jahresübersicht
if invoice.document_type == "membership" and invoice.membership_year:
    return redirect(url_for("billing.membership_overview", year=invoice.membership_year))
```

### Problem 2: Checkboxen für finale Rechnungen nicht deaktiviert
**Beobachtung**: Bereits gespeicherte Beitragsrechnungen blieben in der Mitgliederauswahl auswählbar.

**Ursache**: Die Logik in `membership_overview` prüfte nur, ob Rechnungen versendet wurden, nicht ob sie bereits gespeichert/finalisiert wurden.

**Lösung**: Finale Rechnungen (stage="final") werden automatisch deaktiviert, unabhängig vom Versandstatus.

**Änderung in `app/routes/billing.py`, Zeile 1834-1854**:
```python
# Neue Logik für Checkbox-Auswahl:
# 1. Keine Rechnung vorhanden: aktiv, wenn keine Fehler
# 2. Rechnung vorhanden:
#    - Wenn Entwurf: aktiv (kann gespeichert/versendet werden)
#    - Wenn final: inaktiv (bereits gespeichert)
#    - Wenn versendet oder Versand läuft: inaktiv
if invoice is None:
    selection_disabled_reason = error
elif invoice.stage == "final":
    # Finale Rechnung: bereits gespeichert, keine Bearbeitung mehr möglich
    selection_disabled_reason = "Rechnung bereits gespeichert."
elif email_status in {"sent_confirmed", "sent_unconfirmed"}:
    selection_disabled_reason = "Diese Beitragsrechnung wurde bereits versendet."
elif email_status == "pending":
    selection_disabled_reason = "Der E-Mail-Versand läuft bereits."
else:
    # Nur Entwürfe ohne aktiven Versand: "Speichern & versenden" ist möglich.
    selection_disabled_reason = None
```

## Vorteile der Änderungen

### 1. Klarere Workflow-Trennung
- **Stichproben-Workflow**: Entwurf erstellen → PDF prüfen → verwerfen
- **Jahresabrechnung-Workflow**: Auswählen → speichern/versenden → erledigt

### 2. Bessere Benutzerführung
- Nach Speicherung: Zurück zum Jahresüberblick, nicht zu anderer Rechnung
- Klare visuelle Unterscheidung: Entwürfe vs. finale Rechnungen
- Keine Verwirrung durch springende Navigation

### 3. Konsistente Datenintegrität
- Finale Rechnungen können nicht erneut bearbeitet werden
- Dublettenschutz bereits in bestehender Logik enthalten
- Keine Änderungen an Berechnung, PDF-Generierung oder Versandlogik

## Betroffene Dateien

1. **`app/routes/billing.py`**:
   - `invoice_save()`: Rücksprung-Logik für Mitgliedsbeiträge
   - `membership_overview()`: Checkbox-Logik für finale Rechnungen

2. **`app/templates/billing/membership.html`**:
   - Rendering der Checkboxen basierend auf `selection_disabled_reason`

## Tests

### Bestehende Tests, die weiterhin bestehen:
1. `test_saved_membership_invoice_uses_normal_invoice_list`
2. `test_save_and_send_never_creates_duplicates_for_already_sent`
3. Alle anderen Membership-Tests

### Neue Test-Szenarien (implementiert in `test_membership_ux_improvements.py`):
1. **Rücksprung zur Jahresübersicht**: Speichern einer Beitragsrechnung → `/billing/membership?year=...`
2. **Checkbox deaktiviert**: Finale Rechnung → keine Auswahl möglich
3. **Checkbox aktiv**: Entwurf → Auswahl möglich
4. **Sammelversand funktioniert**: Unveränderte Funktionalität

## Rückwärtskompatibilität

- **Keine Änderungen** an Datenmodell, Berechnung, PDF oder Versand
- **Nur UI/UX-Verbesserungen**: Bessere Navigation und klarere Statusanzeige
- **Existierende Daten**: Alle bestehenden Rechnungen bleiben unverändert
- **API-Kompatibilität**: Keine Änderungen an Schnittstellen

## Benutzererfahrung nach den Änderungen

### Vorher:
```
1. Mitglied auswählen → Entwurf erstellen
2. Entwurf speichern → springt zu anderer Rechnung
3. Manuell zurück zu Jahresübersicht
4. Checkbox noch aktiv (verwirrend)
```

### Nachher:
```
1. Mitglied auswählen → Entwurf erstellen  
2. Entwurf speichern → zurück zu Jahresübersicht
3. Checkbox deaktiviert (klar: erledigt)
4. Übersicht bleibt erhalten
```

## Datum der Implementierung
04.12.2026