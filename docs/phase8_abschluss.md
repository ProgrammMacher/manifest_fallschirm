# Phase 8 – Abschlussnotiz

**Stand:** 20.12.2026 · **Branch:** `nuitka-installer-hardening`

## Abgeschlossener Funktionsumfang

- **Ausbildungskurse und AFF:** Kurs- und Anzahlungslogik, Sprungkontingente sowie klassische und AFF-bezogene Statusvorauswahl.
- **Load-Editor:** kontextbezogene Personen-, Status- und Höhenfilter, Kontingenthinweise sowie Schutz von manuellen Auswahl und Cache-/Submit-Zuständen.
- **Rechnungsübersicht:** Filter für Load-, manuelle, Kurs- und Beitragsrechnungen sowie ein eigener Anzahlungsfilter; mehrdeutige Fälle werden nicht automatisch umklassifiziert.
- **Nummerierung und Exporte:** laufende Nummern in der Übersicht sowie konsistente PDF-, CSV- und Excel-Exporte mit denselben Filtern und demselben Datenkontext.
- **Ausbildungsstatistik:** getrennte Bereiche für tatsächlich durchgeführte Sprünge und zugehörige Rechnungen. Im Ausbildungsmodus zählen nur abgeschlossene LoadEntries; manuelle Finanzpositionen werden nicht als Sprünge gezählt. Mehrdeutige Rechnungszuordnungen werden gesondert ausgewiesen.
- **Historische Kursdaten:** historische Kurs- und Anzahlungsfälle wurden fachlich aufgearbeitet und in der Kurslogik berücksichtigt. Personenbezogene Zuordnungstabellen und lokale Datenbestände sind nicht Bestandteil von Git. Bestehende Rechnungen wurden nicht neu berechnet.
- **Orga-Korrektur Dessau:** die fehlende Regel für `Schüler Ergänz 4` wurde in der betroffenen Preisperiode ergänzt. Die dynamisch berechnete Orga für den 07.06.2026 beträgt damit 0 € statt 150 €. Bestehende Rechnungen, Positionen und Zahlungsdaten blieben unverändert; es wurde keine Rechnungsneuberechnung ausgeführt.

## Tests und Abnahmen

- Gezielte Kurs-, AFF-, Rechnungsfilter-, Statistik-, Export-, Load- und Isolationstests liefen erfolgreich in strikter Temp-DB-Isolation.
- Chrome-Browserprüfungen und Chrome-Negativtests waren erfolgreich, einschließlich temporärer Profile sowie Netzwerk-, Prozess- und Loopback-Schutz.
- Ein optionaler visueller PDF-Rastercheck wurde wegen fehlender In-Process-Bibliothek übersprungen; es wurden keine externen Prozesse dafür freigegeben.
- Die manuelle fachliche Abnahme wurde **vom Anwender am 20.12.2026 bestätigt**.

## Trennung von Code und Entwicklungsdaten

Git versioniert Programmcode, Templates, Tests und diese Dokumentation. Die Entwicklungsdatenbank und ihre Sicherungen sind separate, gesondert geschützte Datenbestände und **nicht Bestandteil des Git-Commits oder Pushes**. Diese Notiz enthält keine personenbezogenen historischen Daten, Zugangsdaten oder lokalen Datenbank- und Backup-Pfade.

## Git-Abschluss der Funktionsarbeiten

Die Funktionsarbeiten wurden mit Commit `f04794e9c9adeb23ad5ddeff6839d0ad37d1a77c` (`Phase 8: Ausbildungskurse, Load-Editor, Rechnungen und Statistik abschließen`) abgeschlossen und auf `origin/nuitka-installer-hardening` gepusht. Diese Abschlussnotiz wird in einem separaten Dokumentations-Commit nachgeführt.
