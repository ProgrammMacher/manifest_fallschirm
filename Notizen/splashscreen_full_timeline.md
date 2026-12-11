# Laufzeitvalidierung: Installierter Startpfad und Splash

**Datum:** 11.12.2026
**Startpfad:** `C:\Program Files\MANIFeST OU\start_manifest_prod.vbs`
**Umgebung:** Installierte Nuitka-EXE

## Ergebnis in Kuerze

Der VBS-Aufruf und der Start von `manifest_launcher.exe` wurden nachgewiesen. Firefox erschien rund vier Sekunden nach dem Skriptstart. Die externe Fensterbeobachtung erfasste in beiden Laeufen kein sichtbares MANIFeST-Splash-Fenster.

Die internen Zeitpunkte (`Thread.start`, `CreateWindowExW`, `ShowWindow`, `ready.set`, `_close_startup_notice`, `DestroyWindow`) konnten fuer den installierten EXE-Build **nicht** direkt gemessen werden: Die installierte EXE besitzt kein Timing-Logging. Es wurde kein Build erzeugt und keine Instrumentierung in die installierte Datei eingebaut.

## 1. Externe Zeitlinie

### Lauf 1 – Server vorab nicht erreichbar

- VBS/WScript gestartet: **13:45:08.223 +01:00**
- `manifest_launcher.exe` Prozessstart: **13:45:08**
- Firefox-Prozesse erschienen: **13:45:12–13:45:14**
- Firefox-Hauptfenster: `Manifest – Startseite — Mozilla Firefox`, HWND `2953676`
- Externe Fensterenumeration: kein sichtbares MANIFeST-Splash-Fenster erfasst
- Health-Endpunkt war vor dem Start nicht erreichbar

### Lauf 2 – Server bereits vom ersten Lauf gestartet

- VBS/WScript gestartet: **13:46:10.873 +01:00**
- Firefox-Prozess erschien: **13:46:15**
- Externe Enumeration: kein sichtbares Splash-Fenster erfasst


## 2. Installierter Build und Messgrenzen

| Objekt | Befund |
|---|---|
| Installierter Launcher | `C:\Program Files\MANIFeST OU\manifest_launcher.exe`, 1,030,144 Bytes, LastWriteTime 10.12.2026 16:46:32 |
| Installierter VBS | `start_manifest_prod.vbs`, LastWriteTime 10.12.2026 16:45:24 |
| Arbeitsbaum-Python-Launcher | `C:\manifest_fallschirm\manifest_launcher.py`, LastWriteTime 11.12.2026 13:40:30 |
| `splash_timing.log` | nicht im Installationsverzeichnis oder ProgramData-Logverzeichnis gefunden |

Der installierte EXE-Build ist aelter als die aktuelle Python-Quelle. Externe Prozessbeobachtung kann VBS-/EXE-Start und Browserfenster erkennen, aber nicht die internen Python-/Nuitka-Aufrufe `Thread.start`, `ShowWindow`, `ready.set`, `_close_startup_notice` und `DestroyWindow` zeitlich beweisen.

`MainWindowHandle=0` fuer `manifest_launcher.exe` ist kein Beweis, dass der Thread kein eigenes Win32-Fenster erstellt hat. Es ist lediglich die Windows-Prozessangabe fuer das Hauptfenster.

## 3. Angeforderte Zeitpunkte

| Ereignis | Messstatus |
|---|---|
| Start von `start_manifest_prod.vbs` | extern gemessen: 13:45:08.223 und 13:46:10.873 |
| Start von `pythonw.exe` / `manifest_launcher.py` | fand in diesen installierten Laeufen nicht statt: der VBS startete `manifest_launcher.exe` |
| Start von `manifest_launcher.exe` | extern beobachtet: 13:45:08 bzw. 13:46:58 |
| Eintritt in `__main__` | ohne interne EXE-Instrumentierung nicht messbar |
| `Thread.start()` | nicht messbar |
| `CreateWindowExW()` | nicht messbar |
| `ShowWindow()` | nicht intern protokolliert; extern kein Splash-HWND-Titel erfasst |
| Browserstart | Firefox-Hauptfenster um ca. 13:45:12; zweiter Lauf Prozessstart um 13:46:15 |
| `_close_startup_notice()` | nicht messbar |
| `DestroyWindow()` | nicht messbar |

Daher lassen sich `Doppelklick → ShowWindow`, `ShowWindow → Browser`, `ShowWindow → DestroyWindow` und die Splash-Sichtbarkeitsdauer fuer den installierten EXE-Build nicht belastbar berechnen. Der extern messbare Intervall `VBS → Firefox-Fenster` liegt in beiden Beobachtungen bei rund vier Sekunden.

## 4. Schlussfolgerung

Der Test bestaetigt den vom Benutzer berichteten Ablauf in wesentlichen Teilen: Der installierte EXE-Prozess startet direkt nach VBS, der Browser erscheint etwa vier Sekunden spaeter; eine sichtbare Splash-Oberflaeche wurde in der externen Fensterenumeration nicht erfasst. Die fruehere Messung von ca. 2,3 Sekunden bezog sich auf einen Python-Entwicklungsstart und ist **kein** Messwert fuer die installierte Nuitka-EXE.

Die genaue Ursache bleibt mit diesen Daten offen: kein `ShowWindow`, ein sehr kurzes Fenster unterhalb der Erfassungsrate oder ein nicht erfasstes/verdecktes Fenster sind anhand der vorhandenen EXE nicht unterscheidbar. Um die gefragten internen Zeitpunkte zu belegen, muesste derselbe installierte EXE-Build instrumentiert oder ein gleichwertiges natives Window-Event-Tracing verwendet werden. Dies wurde im Rahmen dieses Auftrags nicht getan.

## 5. Umfang

Keine Quell-, Installer- oder Build-Dateien geaendert. Kein Build gestartet. Der Beobachtungstest startete den installierten Launcher und Firefox; der vom Test gestartete Launcher-Prozess wurde anschliessend beendet.

Der im Test gestartete `manifest_launcher.exe`-Prozess wurde nach der Beobachtung beendet.
