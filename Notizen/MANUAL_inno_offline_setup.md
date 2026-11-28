# Manual: Offline-Installationsdatei manifest_ou_1_2.exe

Dieses Handbuch beschreibt den kompletten Ablauf fuer eine echte Offline-Installationsdatei mit:

1. Setup-Datei `manifest_ou_1_2.exe`
2. Zielordner-Auswahl
3. Startmenue- und Desktop-Icon
4. Lizenzschluessel-Eingabe mit Laufzeit
5. Maschinenbindung der Lizenz (Hardware-Fingerprint + Ablaufdatum)
6. Admin-/DB-Admin-Passwort-Setup
7. Uninstall mit optionalem ProgramData-Cleanup

## Relevante Dateien im Projekt

1. [tools/build_inno_offline_setup.ps1](tools/build_inno_offline_setup.ps1)
2. [tools/Installer bauen.bat](tools/Installer%20bauen.bat)
3. [installer/inno/manifest_offline_setup.iss](installer/inno/manifest_offline_setup.iss)
4. [tools/license/install_runtime_secrets.py](tools/license/install_runtime_secrets.py)
5. [app/security/license_public_key.pem](app/security/license_public_key.pem) (öffentlicher MFS2-Prüfschlüssel)
6. [tools/lizenzgenerator/README.txt](../tools/lizenzgenerator/README.txt) (Entwickler-only; nicht im Kunden-Installer)
7. [tools/fingerprint/README.txt](../tools/fingerprint/README.txt) (Endanwender-EXE `MANIFeST_Rechnerkennung.exe`, separat per Download-Link weitergebbar; `Fingerprint ermitteln.bat/.ps1` bleiben interne Entwickler-Rückfallebene)
8. [tools/build_manifest_icon.py](tools/build_manifest_icon.py)
9. [app/static/img/HU_Bleistift.png](app/static/img/HU_Bleistift.png)
10. [app/static/img/manifest_ou.ico](app/static/img/manifest_ou.ico)

## Was die Loesung heute leistet

1. Setup-Dateiname: `manifest_ou_1_2.exe`
2. Setup-Icon und Shortcut-Icon auf Basis des Bleistift-Logos mit Schriftzug `MANIFeST OU`
3. Lizenzpruefung bei Installation und bei jedem App-Start
4. Lizenzablauf (`exp`) wird erzwungen
5. Maschinenbindung (`hwfp`) wird durch MFS2/Ed25519 erzwungen
6. Admin- und DB-Admin-Passwort werden als Hash gespeichert, nicht als Klartext
7. Uninstall fragt, ob ProgramData-Daten behalten oder geloescht werden sollen

### Installer-Darstellung und Datenordner

Der moderne Assistent zeigt `manifest_wizard.bmp` auf der Willkommens- und
Abschlussseite. Auf den uebrigen Assistentenseiten erscheint oben rechts die
quadratische, unverzerrt aus dieser Grafik abgeleitete Datei
`manifest_wizard_small.png`; grosse Seitenbilder sind dort nicht vorgesehen.
Beide Bilddateien muessen beim Build neben der `.iss`-Datei vorhanden sein.

Der Datenordner bleibt `%ProgramData%\ManifestFallschirm`. Die Produktionsstarter
verwenden diesen festen Pfad fuer Laufzeitdaten und Secrets. Eine blosse
Umbenennung in `MANIFeST OU` koennte bestehende Daten und Lizenzen beim Upgrade
unauffindbar machen; dafuer waere eine gesondert getestete Migration samt
Anpassung der Starter und Rueckfallstrategie erforderlich.

Die Bezeichnung `MANIFeST OU` fuer Programm und Daten waere langfristig am
einheitlichsten, erfordert aber eine Migration von Konfiguration, Datenbank,
Uploads und weiteren Laufzeitdaten einschliesslich Sicherung und Konfliktpruefung.
Alternativ wuerde `ManifestFallschirm` fuer beide Ordner den Datenpfad erhalten;
bei bestehenden Installationen verwendet Inno standardmaessig weiterhin das
bisherige Programmverzeichnis, statt es automatisch zu verschieben. Auch dort
muessen alte und benutzerdefinierte Pfade und Verknuepfungen beruecksichtigt
werden. Der Hardware-Fingerprint selbst enthaelt keinen dieser Ordnerpfade;
die Lizenzdatei muss trotzdem gefunden und unveraendert erhalten werden.
Bis zu einer separat getesteten Migration bleiben beide bisherigen Pfade bestehen.

Das kleine Kopfbild belegt bereits die volle Hoehe des Inno-Kopfbereichs.
Eine deutliche Vergroesserung erfordert eine Anpassung des gesamten
Seitenlayouts; sie wird daher nicht ohne gesonderte Layout- und DPI-Tests
vorgenommen.

## Voraussetzungen (ohne Internet beim Build)

1. Vollständiger Projektordner einschließlich `app`, `migrations`, `runtime/python`,
   `runtime/gtk`, `packages` und `requirements.txt`.
2. Vollständiger Inno-Compiler lokal installiert oder unter `tools/inno`
   vorhanden (einschließlich DLLs und Sprachdateien). Es erfolgt keine
   automatische Synchronisierung der Compilerdateien.
3. Die gebündelte Python-Runtime samt pip und den Offline-Wheels in `packages`.
   Eine virtuelle Umgebung ist für den Installer-Build nicht erforderlich.
4. Schreibrechte und ausreichend freier Speicher im Projekt und unter `build`.
   Das Build-Skript erzeugt das Installer-Icon im temporären Staging.

## A) Hardware-Fingerprint vom Zielrechner ermitteln

Maschinenbindung braucht den Fingerprint des Zielrechners.

Empfohlener Weg (Endanwender-EXE, siehe [tools/fingerprint/README.txt](../tools/fingerprint/README.txt)):

1. Auf dem Entwicklerrechner `tools\fingerprint\Fingerprint EXE bauen.bat` ausfuehren
   (baut `build\fingerprint\dist\MANIFeST_Rechnerkennung.exe`, nur 64-Bit-Python,
   eigene Build-Umgebung unter `build\fingerprint\venv`).
2. EXE nur per HTTPS-Download-Link an den Kunden senden, nie als Mail-Anhang
   (.exe und ZIPs mit .exe werden von Mailservern blockiert).
3. Kunde oeffnet den Link, laedt die Datei herunter und startet sie per Doppelklick
   (ggf. SmartScreen: "Weitere Informationen" -> "Trotzdem ausfuehren").
4. Die EXE ermittelt die Kennung automatisch ueber `app\security\hardware_fingerprint.py`,
   kopiert sie in die Zwischenablage und zeigt sie an mit dem Hinweis, auf die
   Entwickler-E-Mail zu antworten und die Kennung mit Strg+V einzufuegen.
5. Der Kunde antwortet auf die E-Mail des Entwicklers - fertig.

Vor der Weitergabe manuell pruefen: Angezeigte Kennung der EXE muss identisch sein mit
`python -c "from app.security.hardware_fingerprint import get_machine_fingerprint; print(get_machine_fingerprint())"`
auf demselben Rechner.

Rueckfallebene (intern, Entwickler-only):

1. [tools/fingerprint/Fingerprint ermitteln.bat](../tools/fingerprint/Fingerprint%20ermitteln.bat)
2. Ausgabe kopieren (Hex-String)
3. Fingerprint an den Entwickler senden

Hinweis: Der Fingerprint ist ein SHA256-Hash aus stabilen Maschinenmerkmalen.
Das Fingerprint-Werkzeug enthält weder Signierfunktion noch privaten Schlüssel.
Die Fingerprint-EXE muss nur neu erstellt werden, wenn sich `app\security\hardware_fingerprint.py` ändert.
Änderungen an MANIFeST OU selbst (Billing, Personen, Flugzeuge, Preise usw.) erfordern keinen Neubau der Fingerprint-EXE.

## B) Lizenzschluessel mit Laufzeit und Maschinenbindung erzeugen

Auf dem Entwicklerrechner den Generator mit
`tools/lizenzgenerator/Lizenzgenerator starten.bat` starten und dort
Kundenname, Fingerprint und Lizenzstufe eingeben. Die lokale Signierfunktion
benötigt den DPAPI-geschützten privaten Schlüssel unter
`%LOCALAPPDATA%\ManifestFallschirm\developer-signing\`. Dieser Schlüssel
und die Generatorwerkzeuge werden nicht in den Kunden-Installer aufgenommen.

## C) Setup-Datei bauen (manifest_ou_1_2.exe)

Die Anwendungsversion wird in `app/version.py` gepflegt und beim Build für
Installer-Metadaten und Dateinamen übernommen. Für einen neuen Installer-Release
die Version dort vor dem Build erhöhen; normale Commits und erneute Builds
erhöhen sie nicht automatisch. Siehe [VERSIONEN.md](VERSIONEN.md).
Testinstaller können beliebig oft mit derselben Version gebaut werden. Ein
erfolgreicher erneuter Build ersetzt die gleichnamige Datei; bei einem Fehler
vor dem Ersetzen bleibt der vorherige Installer erhalten. Für die spätere Zuordnung Teststände
vorher separat sichern und Git-Commit sowie Prüfsumme notieren.

Variante 1:

1. [tools/Installer bauen.bat](tools/Installer%20bauen.bat) doppelklicken

Variante 2:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "tools\build_inno_offline_setup.ps1"
```

Ergebnisdatei:

1. [build/installer/manifest_ou_1_2.exe](build/installer/manifest_ou_1_2.exe)

Dies ist der Dateiname für Version 1.2; bei anderen Versionen ändern sich
die Zahlen entsprechend. Das Skript meldet Version und vollständigen Pfad.
Bei Fehlern den Starter in einer geöffneten Eingabeaufforderung ausführen,
damit die Meldung sichtbar bleibt. Der Build hinterlässt ZIP- und
Staging-Dateien unter `build`; ältere Dateien nicht unbesehen löschen.

## D) Installation auf Zielrechner

1. `manifest_ou_1_2.exe` per USB/Cloud auf Zielrechner kopieren
2. Doppelklick auf `manifest_ou_1_2.exe`
3. Zielordner waehlen
4. Lizenzschluessel eingeben
5. Admin-Passwort eingeben
6. DB-Admin-Passwort eingeben
7. Installation abschliessen
8. Optional sofort starten

Der Installer schreibt Secrets nach:

1. `C:\ProgramData\ManifestFallschirm\secrets\auth_config.json`

Inhalt:

1. Lizenzschluessel
2. Lizenzablauf
3. Lizenz-HW-Fingerprint
4. Lokal berechneter Maschinen-Fingerprint
5. Passwort-Hashes (Admin, DB-Admin)
6. Zufaelliger Flask Secret Key

### Upgrade und Wiederherstellung der Runtime-Konfiguration

Vor einem Upgrade die Anwendung beenden und ein vollständiges externes Backup
von Datenbank, Uploads, Einstellungen und Secrets erstellen. Das Setup erkennt
eine bestehende Datei unter dem oben genannten ProgramData-Pfad; es fragt dann
keine Lizenz und keine Passwörter erneut ab. Die Lizenzsignatur, Laufzeit,
Maschinenbindung, Passwort-Hash-Formate und ein vorhandener Runtime-State-HMAC
werden vor dem Kopieren der Programmdateien geprüft.

Eine vollständige Konfiguration bleibt bytegenau unverändert. Fehlen lediglich
die aus der gültigen Lizenz ableitbaren Metadaten `license_exp` oder
`license_tier`, werden nur diese ergänzt. Vor einer Änderung entsteht eine
bytegenaue Sicherung `auth_config.json.bak`; existiert diese bereits, wird
stattdessen `.bak.1`, `.bak.2` usw. verwendet. Unbekannte Felder bleiben
erhalten. Weitere Altformate werden nicht spekulativ verändert.

Fehlende oder ungültige Lizenz-, Maschinenbindungs-, Passwort- oder Schlüsselwerte,
beschädigtes JSON, ein falscher vorhandener HMAC, Dateisperren und Schreibfehler
stoppen das Setup vor dem Kopieren der Programmdateien. Es werden keine neuen
Lizenz- oder Passwortdaten für eine vorhandene Datei erzeugt. Eine abgelaufene
Lizenz verhindert ebenfalls das Upgrade. Eine fehlerhafte Konfiguration kann
nicht automatisch sicher repariert werden: Passwort-Hashes und Schlüssel lassen
sich nicht rekonstruieren, und der bestehende HMAC schützt nicht alle Felder.
Eine gesonderte interaktive Reparatur mit ausdrücklicher Bestätigung wäre
denkbar, wird hier aber nicht angeboten.

Zur Wiederherstellung die Anwendung beenden und eine passende, verifizierte
Sicherung inklusive zugehöriger Lizenz und Maschinenbindung auf den genannten
Pfad zurückkopieren. Danach das Setup erneut starten. Sicherungen enthalten
Secrets und sind entsprechend geschützt aufzubewahren. Auch ältere
Konfigurationen ohne Runtime-State-HMAC werden wie beim bisherigen Start
akzeptiert; ihre Authentizität kann dadurch nicht nachgewiesen werden.
Eine erkannte ältere Konfiguration im Installationsordner oder in einem über
Umgebungsvariablen angegebenen abweichenden Datenpfad wird nicht automatisch
nach ProgramData verschoben: Das Setup bricht ab, damit nicht versehentlich
eine neue, leere Datenbank ausgewählt wird. Die vollständige Datenmigration
muss dann separat geplant und abgesichert werden.
Die Suche umfasst den gewählten Installationsordner und die angegebenen
Umgebungsvariablen, nicht beliebige andere frühere Installationsordner.

Die Prüfung entpackt vorübergehend die mitgelieferte Python-Runtime und
App-Dateien in das Setup-Temp-Verzeichnis; hierfür wird zusätzlicher freier
Speicher benötigt. Das schützt die Secrets beim Upgrade, ersetzt aber weder
ein externes Datenbank-Backup noch einen getesteten Wiederherstellungsplan.
Der unveränderte Produktionsstarter schreibt beim späteren Anwendungsstart
seine Laufzeitmetadaten und den HMAC weiterhin selbst in die Datei; diese
Schreibvorgänge werden durch die Installer-Sicherung nicht transaktional.

## E) Startmenue/Desktop/Icon

1. Startmenue-Eintrag: `MANIFeST OU`
2. Desktop-Icon: `MANIFeST OU`
3. Icon-Datei im Installationsordner: `app\static\img\manifest_ou.ico`

## F) Uninstall-Verhalten und Cleanup-Regeln

Beim Deinstallieren fragt der Uninstaller:

1. ProgramData-Dateien behalten
2. ProgramData-Dateien loeschen

Wenn `Ja` gewaehlt wird, wird geloescht:

1. `C:\ProgramData\ManifestFallschirm`

Wenn `Nein` gewaehlt wird, bleiben erhalten:

1. Lizenz/Secrets
2. ggf. Betriebsdaten fuer spaetere Neuinstallation

## G) Validierung nach Build

Pruefen, ob Setup vorhanden ist:

```powershell
Test-Path "C:\manifest_fallschirm\build\installer\manifest_ou_1_2.exe"
```

Pruefen, ob maschinengebundene Lizenz erzeugt wurde:

1. Payload enthaelt `hwfp`
2. Payload enthaelt `exp`

## H) Fehlersuche

1. Fehler `Could not load ISCmplr.dll`: Inno-Compilerinstallation oder -ordner auf Vollständigkeit prüfen.
2. Fehler `Mismatched or misplaced quotes`: [installer/inno/manifest_offline_setup.iss](installer/inno/manifest_offline_setup.iss) in `[Run]` pruefen.
3. Lizenzfehler bei Start: Fingerprint/exp pruefen, neuen Schluessel fuer die konkrete Maschine erzeugen.
4. Passwortfehler: Setup erneut starten oder Secrets-Datei in ProgramData gezielt erneuern.

## I) Sicherheitshinweis

Die MFS2-Lizenz verwendet Ed25519: Der private Signierschlüssel bleibt beim
Entwickler, der Installer enthält nur den öffentlichen Prüfschlüssel.


Installationspfade
Programm:

C:\Program Files\MANIFeST OU

Daten:

C:\ProgramData\ManifestFallschirm

Diese Pfade wurden bewusst beibehalten.

Eine Umbenennung würde Migrationsaufwand und Risiken für bestehende Installationen verursachen.

Upgradeverhalten
Bei einem Upgrade:

Lizenz bleibt erhalten
Maschinenbindung bleibt erhalten
Benutzer muss Lizenz nicht erneut eingeben
Bei einer Neuinstallation:

Lizenzschlüssel wird abgefragt
neue Konfiguration wird erzeugt