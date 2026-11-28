Offene Punkte Installer

Priorität: Hoch

- Upgrade von 1.2 auf 1.3 nicht vollständig validiert
- auth_config.json wird überschrieben
- Secrets können verloren gehen
- Backup vor Migration nicht garantiert
- Upgrade funktioniert grundsätzlich

Aufgabe vor erstem Produktivbetrieb:

1. Installer 1.2 installieren
2. Echtdaten anlegen
3. auth_config.json anpassen
4. Datenbank füllen
5. Installer 1.3 überinstallieren
6. Datenbestand prüfen
7. Login prüfen
8. Billing prüfen
9. Mobile Funktionen prüfen


Erledigt
Upgrade erkennt bestehende Lizenz
Lizenz wird bei Upgrade nicht erneut abgefragt
auth_config.json wird geschützt behandelt
Passwortdialog verbessert
Installer-Branding integriert
Deinstallation bereinigt Installationsreste zuverlässig
Offen
Historische Upgrade-Pfade testen
Nuitka-Prototyp evaluieren
Schutz gegen Reverse Engineering weiter verbessern
