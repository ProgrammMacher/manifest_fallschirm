# Versionen

## Version 1.2

- Loadplanung und Live-Loadanzeigen für Desktop und Mobilgeräte.
- Personenverwaltung und mobile Personenerfassung mit Prüfung im Manifest.
- Rechnungsstellung, Rechnungsversand, Zahlungserinnerungen und SEPA-Abrechnung.
- Offline-Installer mit Lizenzprüfung sowie Admin- und DB-Admin-Zugang.

## Release-Regel

Die Anwendungsversion steht ausschließlich in `app/version.py`. Sie wird nur
für einen neuen Installer-Release manuell erhöht, nicht für normale Commits.
Den Installer anschließend mit `tools/Installer bauen.bat` bauen; Anzeige,
Installer-Metadaten und Installer-Dateiname übernehmen die zentrale Version.
Ein erneuter Build desselben Releases erhöht die Version nicht automatisch.
Vor einem erneuten Build gleichnamige Testinstaller bei Bedarf separat sichern.
Für veröffentlichte Installer Git-Commit und SHA-256-Prüfsumme dokumentieren.


Version 1.2
Status: Release-Kandidat

Git Commit: ba233c49

Wichtige Änderungen:

Zentrale Versionsverwaltung über app/version.py
Installer-Branding mit MANIFeST-Logo
Verbesserte Passwortdialoge
Upgrade erkennt bestehende Lizenzkonfiguration
auth_config.json wird bei Updates geschützt behandelt
Upgrade und Neuinstallation unterscheiden sich korrekt
Installer-Härtung
Produktionsmodus in Auslieferung abgesichert
Build-Prüfungen erweitert
Mobiler Personenerfassungsprozess verbessert
Connectivity-Seite verbessert
QR-Code-Einstieg optimiert
Getestet:

Neuinstallation
Upgrade
Lizenzaktivierung
Branding
Deinstallation
Installer-Härtung
Offene Punkte:

Echter Upgrade-Test mit historischer Kundeninstallation
Evaluierung eines Nuitka-Prototyps