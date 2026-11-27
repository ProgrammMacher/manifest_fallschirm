Versionsverwaltung Manifest OU
Zweck
Diese Anleitung beschreibt die Versionsverwaltung der Anwendung Manifest OU.

Ziel ist eine einfache und nachvollziehbare Versionierung, die sich an den tatsächlich veröffentlichten Installern orientiert und nicht an einzelnen Commits oder Testständen.

Grundprinzip
Die Versionsnummer wird ausschließlich für veröffentlichte Installationsstände verwendet.

Normale Entwicklungstätigkeiten verändern die Versionsnummer nicht.

Dazu gehören insbesondere:

tägliche Entwicklung
Git-Commits
Bugfixes
lokale Tests
Flugplatztests
Testinstaller
Eine neue Versionsnummer wird erst dann vergeben, wenn ein neuer offizieller Installer veröffentlicht werden soll.

Zentrale Versionsquelle
Die Versionsnummer wird zentral gepflegt in:

C:\manifest_fallschirm\app\version.py
Inhalt:

APP_VERSION = "1.2"

if __name__ == "__main__":
    print(APP_VERSION)
Diese Datei ist die einzige Quelle für die Anwendungsversion.

Alle anderen Bereiche beziehen ihre Versionsnummer aus dieser Datei.

Dazu gehören:

Hauptanwendung
Mobile Ansicht
Displayansicht
PWA
Installer
Installer-Dateiname
CI/CD-Prozess
Es dürfen keine Versionsnummern direkt in HTML-Dateien eingetragen werden.

Aktuelle Version
Version 1.2
Status:

Interner Testbetrieb
Entwicklung zwischen Releases
Während der Entwicklung bleibt die Versionsnummer unverändert.

Beispiel:

Version 1.2

Commit A
Commit B
Commit C
Commit D
Commit E
Die Anwendung bleibt trotzdem:

Version 1.2
Auch wenn zwischenzeitlich mehrere Installer erzeugt werden.

Testinstaller
Testinstaller dienen ausschließlich der Funktionskontrolle.

Beispiele:

Installation testen
Update testen
Vereinsrechner testen
Flugplatz-PC testen
Dabei wird keine neue Versionsnummer vergeben.

Beispiel:

APP_VERSION = "1.2"
Es dürfen beliebig viele Testinstaller mit derselben Versionsnummer erstellt werden.

Offizielle Releases
Eine neue Versionsnummer wird nur dann vergeben, wenn ein neuer offizieller Installationsstand veröffentlicht werden soll.

Beispiel:

Vorher:

APP_VERSION = "1.2"
Nachher:

APP_VERSION = "1.3"
Danach wird der Installer erstellt.

Nummerierung
Verwendet werden einfache Hauptversionen:

1.2
1.3
1.4
1.5
1.6
...
Patch-Versionen werden normalerweise nicht benötigt.

Beispiel:

Nicht verwenden:

1.2.1
1.2.2
1.2.3
Sondern:

1.3
wenn ein neuer offizieller Installationsstand entsteht.

Ablauf bei einem neuen Release
Schritt 1
Versionsnummer erhöhen.

Datei:

app/version.py
Beispiel:

APP_VERSION = "1.3"
Die enthaltenen Änderungen in `Notizen\VERSIONEN.md` ergänzen.
Schritt 2
Änderung committen.

git add app/version.py Notizen/VERSIONEN.md
git commit -m "Version 1.3 vorbereiten"
git push
Schritt 3
Installer erzeugen.

C:\manifest_fallschirm\tools\Installer bauen.bat
Schritt 4
Installer testen.

Prüfen:

Installation
Start der Anwendung
Datenbankzugriff
Rechnungswesen
Manifestbetrieb
Mobile Funktionen
Bei wiederholten Builds derselben Version wird der gleichnamige Installer
ersetzt. Testinstaller bei Bedarf vorab separat sichern.
Schritt 5
Veröffentlichung dokumentieren.

Datei:

Notizen\VERSIONEN.md
Git-Commit und SHA-256-Prüfsumme im Release-Protokoll festhalten. Wird diese
Dokumentation anschließend geändert und erneut committet, bezeichnet der
notierte Commit weiterhin den tatsächlich für den Installer gebauten Stand.
Zuordnung von Version und Git
Jede veröffentlichte Version sollte einem Git-Commit zugeordnet werden.

Beispiel:

Version 1.2

Git-Commit:
c46867ca
Dadurch kann jederzeit nachvollzogen werden:

welcher Quellcode verwendet wurde
welche Funktionen enthalten waren
welcher Installer dazu gehört
Zusätzlich die SHA-256-Prüfsumme der veröffentlichten Installerdatei festhalten,
um gleichnamige Test- und Release-Builds unterscheiden zu können.
Empfohlenes Versionsprotokoll
Datei:

Notizen\VERSIONEN.md
Beispiel:

Version 1.2
Veröffentlichung:

26.11.2026

Status:

Interner Testbetrieb

Wichtige Funktionen:

Rechnungsverwaltung
Flugzeugtyp auf Rechnungen
Zahlungserinnerungen
Versandhistorie
CC-Unterstützung
Bearbeitbarer Rechnungsversand
Mobile Personenerfassung
Connectivity-Seite
QR-Code-Zugriff
Loadanzeigen
Git-Commit:

c46867ca

Version 1.3
Veröffentlichung:

TT.MM.JJJJ

Status:

Produktivbetrieb

Git-Commit:

offen

Wichtige Regeln
Regel 1
Commit ≠ neue Version
Regel 2
Testinstaller ≠ neue Version
Regel 3
Neuer offizieller Installer = neue Version
Regel 4
Die Versionsnummer wird ausschließlich in

app/version.py

geändert.

Keine weiteren Dateien dürfen eigenständig Versionsnummern enthalten.

Zusammenfassung
Die Anwendung verwendet eine zentrale Versionsverwaltung über:

app/version.py
Die Versionsnummer wird manuell gepflegt.

Sie wird ausschließlich vor einem neuen offiziellen Installer-Release erhöht.

Dadurch bleiben:

Git-Historie
Installer
Anwendung
Dokumentation
dauerhaft nachvollziehbar und konsistent.