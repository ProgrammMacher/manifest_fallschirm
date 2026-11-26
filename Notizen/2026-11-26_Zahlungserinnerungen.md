# Entwicklung 26.11.2026

## Git Commit

50e63dab

Zahlungserinnerungen mit CC-Unterstützung, Versandhistorie und Verbesserungen der Rechnungsübersicht

## Umgesetzte Funktionen

### Rechnungen

- Flugzeugtyp und Kennzeichen in Rechnungen ergänzt
- Flugzeugspalte zwischen Flugplatz und Sprungart eingefügt
- PDF-Layout für A4 optimiert

### Zahlungserinnerungen

- Manuelle Zahlungserinnerungen eingeführt
- Versand erst nach explizitem Klick auf "Senden"
- Rechnungs-PDF wird erneut angehängt
- Eigener Erinnerungstext in Billing-Konfiguration

### CC-Funktion

- Freie Eingabe von CC-Adressen
- Auswahl aus Personenverzeichnis
- Dublettenentfernung
- Hauptempfänger wird automatisch ausgeschlossen

### Auditierung

- Tabelle invoice_payment_reminder eingeführt
- Speicherung von:
  - Empfänger
  - CC
  - Betreff
  - Versandzeitpunkt
  - Message-ID
  - Auslösendem Benutzer

### Rechnungsübersicht

- Verbesserte Sortierung
- Sortierung nach:
  - Rechnungsnummer
  - Rechnungsdatum
  - Vorname
  - Nachname
- Kommunikationshistorie erweitert

### Modal Zahlungserinnerung

- Scrollbarer Inhalt
- Sichtbare PDF-Anlage
- Fester Header und Footer

## Testergebnis

258 Tests erfolgreich

## Offene Ideen

- ...
- ...