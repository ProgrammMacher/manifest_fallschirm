Betriebsnotiz Kopierschutz 2026-11-29
Ziel
Verbesserung des Schutzes gegen einfaches Kopieren und Analyse.

Umsetzung
Kompilierte Komponenten:

manifest_launcher.exe
license.cp314-win_amd64.pyd
hardware_fingerprint.cp314-win_amd64.pyd
Die App-Logik unter app/ bleibt unverändert.

Testergebnis
Build erfolgreich
Installer erfolgreich
Upgrade erfolgreich
Neuinstallation erfolgreich
Lizenzsystem erfolgreich
PDF-Erzeugung erfolgreich
Ergebnis
Der Schutzblock wird nicht mehr als Python-Bytecode ausgeliefert.

Die Geschäftslogik bleibt weiterhin überwiegend als .pyc vorhanden.

Der Schutzgrad wurde erhöht, ohne die Entwicklungsumgebung zu verändern.