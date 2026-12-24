# B4 – Abschluss: Automatisches Datenbank-Upgrade und Installer-Design

**Projekt:** MANIFeST OU 1.4
**Abschlussdatum:** 25.12.2026
**Status:** Erfolgreich abgeschlossen
**Branch:** nuitka-installer-hardening

## 1. Ziel

Bestehende MANIFeST-Installationen sollen ihre
unterstützten Datenbanken beim Upgrade automatisch
und sicher aktualisieren können.

Zusätzlich sollte der Installer optisch an das
Corporate Design der Anwendung angepasst werden.

Installation, Datenbanksicherheit und Benutzerführung
mussten erhalten bleiben.

## 2. B4.1 – Automatisches Datenbank-Upgrade

Der bisherige Upgrade-Fehler wurde behoben.

Die Migration erfolgt in zwei Phasen:

Phase A:
Normale Alembic-Migrationen bis
20261223_a2_4_4_label_cleanup.

Phase B:
Dedizierte B3-Migration bis
20261223_b3_load_pricing_fk.

Sicherheitsmaßnahmen:

- Automatische Datenbanksicherung vor Änderungen.
- Verifizierte Sicherung.
- Transaktionsschutz innerhalb jeder Phase.
- Kontrollierter Rollback bei Fehlern.
- Sicherer Wiederanlauf nach Unterbrechungen.
- Kein erneuter B3-Umbau bei bereits migrierter DB.
- Erhaltung bestehender fachlicher Daten entsprechend
  den vorgesehenen Migrationen.

Die beiden Phasen bilden ausdrücklich keine
gemeinsame Gesamttransaktion.

Bestehende A2-Migrationen bereinigen weiterhin
historische Status- und Aliaspreisdefinitionen.

Das Upgrade wurde mit einer vorhandenen
installierten Datenbank erfolgreich praktisch geprüft.

Die Anwendung startete anschließend erfolgreich.

## 3. Nuitka-Buildkorrektur

Der Build wurde zuvor durch einen Regressionstest
mit unterschiedlich erzeugten Test-Load-IDs blockiert.

Die Testkorrektur normalisiert ausschließlich
die dynamische ID des eigenen Test-Loads.

Alle übrigen fachlichen Vergleiche bleiben streng.

Der gezielte Regressionstest bestand.
Anschließend wurde die EXE erfolgreich erstellt.

## 4. B4.2/B4.3 – Installer-Corporate-Design

Der Inno-Setup-Installer wurde an die
MANIFeST-OU-Startseite angepasst.

Umgesetzt wurden:

- Schwarze Seitenleiste links.
- Hellgrauer Inhaltsbereich rechts.
- Dezente rote Akzente.
- Sichtbare Installationsphasen:
  Vorbereitung, Installation und Abschluss.
- Optische Hervorhebung der aktiven Phase.
- Größere und deutlich lesbare Statusmeldungen.
- Unverändertes Logo rechts oben.
- Unverändertes großes Abschlussbild.

Die vorherige Textüberlagerung wurde beseitigt.

Sämtliche dynamischen Statusmeldungen bleiben erhalten.

Insbesondere:

"Installationsdaten werden geprüft und gespeichert ..."

Die bestehende Installations-, Upgrade-,
Lizenz- und Fortschrittslogik blieb unverändert.

## 5. Abschlussprüfung

- Acht fokussierte B4.1-Tests bestanden.
- Isolierte Inno-Setup-Kompilierung erfolgreich.
- Vollständiger EXE-Build erfolgreich.
- Upgrade einer bestehenden Installation erfolgreich.
- Anwendung anschließend funktionsfähig.
- Installer-Layout vom Benutzer visuell abgenommen.
- Dynamische Statusanzeigen korrekt sichtbar.
- Keine sichtbaren Textüberlagerungen.

Die visuelle Abnahme gilt für die tatsächlich
verwendete Bildschirmkonfiguration.

Eine vollständige DPI-Prüfung bei 100 %, 150 %
und 200 % wurde nicht nachgewiesen.

## 6. Git-Abschluss

Commit:

287b74645c3c9e4db7d7a33f369a7e5682f638f1

Commit-Nachricht:

Automatisches Datenbank-Upgrade und Installer-Design verbessert

Geänderte Dateien:

1. app/helpers/db_migrations.py
2. installer/inno/manifest_offline_setup.iss
3. tests/test_b31a_startup.py
4. tests/test_migrations_sourceless.py
5. tools/verify_nuitka_load_regressions.py

Push auf origin/nuitka-installer-hardening erfolgreich.

Lokaler und Remote-Branch synchron.
Git-Worktree sauber.

## 7. Fazit

B4 wurde erfolgreich abgeschlossen.

MANIFeST OU 1.4 besitzt jetzt einen praktisch
erprobten automatischen Upgrade-Pfad für die
untersuchte Bestandsdatenbank.

Der Installer verfügt über ein einheitliches
Corporate Design mit deutlich sichtbaren
Installationsphasen und dynamischen Statusmeldungen.

Weitere Änderungen sind für den Abschluss
dieses Entwicklungsabschnitts nicht erforderlich.
