# Installer-UX-Analyse: Vorbereitungsphase

**Stand:** 09.12.2026  
**Analysierter Commit:** `94618ff1a7a9f8ca41cb11995c312cb48afc3861` (`94618ff1`)  
**Umfang:** Analyse und Umsetzungsplanung; keine Implementierung, kein Build  
**Status:** Installationsfunktion gilt laut Auftrag als gelöst; untersucht wird ausschließlich die wahrgenommene Inaktivität vor dem regulären Dateifortschritt.

> **Wichtig:** Die beobachteten 10–25 Sekunden sind ein Nutzerbericht, keine in diesem Auftrag instrumentierte Messung. Der Bericht ordnet die Phase anhand des Codes und der Inno-Setup-Lifecycle-Dokumentation ein. Die Laufzeit einzelner Schritte muss vor einer weitergehenden Optimierung separat gemessen werden.

## 1. Tatsächlicher Installationsablauf

| Phase | Technischer Ablauf und Beleg | Sichtbare Rückmeldung / verfügbare Information |
|---|---|---|
| 1. Setup-EXE starten | Inno Setup initialisiert das Setup-Programm, lädt die Setup-Daten und den Wizard. Die EXE ist ein selbstenthaltender Offline-Installer; ihre Start-/Entpackzeit hängt u.a. von Größe, Datenträger, Sicherheitsprüfung und Cache ab. Für genau diese Startzeit gibt es hier keine Messung. | Inno-Wizard mit Standardseiten und bestehendem MANIFeST-Branding (`WizardStyle=modern`, `WizardImageFile`, `WizardSmallImageFile` in `installer/inno/manifest_offline_setup.iss`, Zeilen 24–28). Der Setup-Iconpfad ist ebenfalls konfiguriert. |
| 2. Wizard-Initialisierung und Eingaben | `InitializeWizard` erstellt Lizenz- und Passwortseiten (`manifest_offline_setup.iss`, Zeilen 194–275). `ShouldSkipPage` überspringt diese Seiten, wenn bereits Secrets bzw. eine alternative Konfiguration vorhanden sind (289–294). Eingaben werden beim Vorwärtsnavigieren geprüft (`NextButtonClick`, 296–372). | Benutzer sieht bereits gebrandete Wizard-Seiten. Es gibt vor Beginn der eigentlichen Installation Eingabefelder und validierende Fehlermeldungen, aber diese sind nicht die problematische lange Phase. |
| 3. Installieren bestätigen / Vorbereitungsseite | Nach der Ready-Seite führt Inno Setup seine Vorbereitung für die Installation aus. Der Script-Hook `PrepareToInstall` ist implementiert (Zeile 383). Die Inno-Dokumentation führt `wpPreparing` und `wpInstalling` als getrennte Seiten auf. Der Hook ist der bestehende, synchron ausgeführte Vorbereitungs-/Validierungspfad vor der eigentlichen Dateiinstallation. | Es existiert eine Inno-Vorbereitungsseite. Die konkrete Wahrnehmung des großen weißen Bereichs ist nicht allein aus der `.iss`-Datei ableitbar; sie hängt von Inno-Standardlayout, Darstellung des Kopf-/Seitenbildes, Wizard-Seite und davon ab, ob Statuslabels rechtzeitig neu gezeichnet werden. |
| 4. Vorhandene Secrets-/Pfadprüfung | `PrepareToInstall` setzt zunächst „Installation wird eingeleitet ...“ und ruft `StatusLabel.Update` sowie `WizardForm.Update` auf (391–394). Bei fehlender Standardkonfiguration prüft es alternative Pfade und erforderliche Eingaben (395–439). Abweichende Konfigurationspfade führen bewusst zum Schutzabbruch mit verständlichem Text (397–402). | Bereits verfügbare Informationen: Erstinstallation vs. vorhandene Konfiguration, alternativer Secrets-/Runtime-Pfad, Vorhandensein und Übereinstimmung erforderlicher Eingaben. Secret-Werte selbst sind nicht für die Anzeige geeignet. Dieser Prüfungsschritt kann schnell sein; Dauer nicht gemessen. |
| 5. Temporäre Extraktion für Runtime-Prüfung | Status „Installationsdateien werden vorbereitet ...“ wird gesetzt und aktualisiert (441–443). Danach ruft Setup synchron dreimal `ExtractTemporaryFiles` auf: Runtime-Python, App-Dateien und Lizenzwerkzeuge (445–447). Fehler werden abgefangen und als `PrepareToInstall`-Fehler zurückgegeben (449–450). | Währenddessen kennt Inno die Dateien und Muster, aber diese Funktion liefert erst nach Rückkehr die Anzahl extrahierter Dateien. Die dokumentierte API stellt für diesen Aufruf keinen Callback mit Live-Prozentwert bereit. Bei Solid Compression kann eine späte Datei im Archiv das vorherige Dekomprimieren des Archivinhalts erfordern; die offizielle Dokumentation empfiehlt temporär benötigte Dateien nahe dem Anfang von `[Files]`. Ob dies die beobachtete Dauer verursacht, muss gemessen werden. |
| 6. Runtime-/Lizenzprüfung vorbereiten | Status „Laufzeitumgebung wird geprüft ...“ wird gesetzt (453–455). Inno berechnet danach `{tmp}`-Pfade, liest die alten Python-Umgebungsvariablen und richtet Provisionierungsargumente zusammen (457–481). | Status kann diesen groben Schritt benennen. Die konkreten internen Operationen sind aus Pfaden/Quellcode bekannt, liefern aber nicht automatisch eine Fortschrittsgröße. |
| 7. Provisionierungsprozess | Vor dem Aufruf meldet der Installer „Lizenz und Konfiguration werden vorbereitet ...“ und aktualisiert das Fenster (482–484). `Exec(pythonExe, ..., SW_HIDE, ewWaitUntilTerminated, resultCode)` startet `provision_runtime_secrets.py` verborgen und wartet synchron (486). Die Umgebungsvariablen mit Lizenz-/Passwortdaten werden in `finally` bereinigt und Python-Variablen restauriert (487–490). Das Skript validiert Lizenz und Maschinenbindung, prüft bestehende Konfiguration, erstellt oder ergänzt Secrets, sichert bestehende Datei und ersetzt sie transaktionsorientiert (`installer/inno/provision_runtime_secrets.py`, insbesondere 83–112, 209–265). | Ein Phasenlabel ist vorhanden. Der Prozess liefert seinen Exitcode und im Fehlerfall eine Fehlerdatei; es gibt aktuell keinen definierten Live-Fortschritt oder sicheren Statuskanal aus diesem Prozess. Secrets dürfen weder als Fortschrittstext noch in Logs offengelegt werden. Die Länge dieses Schrittes ist nicht instrumentiert. |
| 8. Vorbereitungsentscheidung | Ein nichtleerer Rückgabestring von `PrepareToInstall` kennzeichnet einen Fehler, der die Installation nicht fortsetzen lässt; der aktuelle Code nutzt dies für Abbruch und Fehlerdetails. Bei erfolgreicher Konfiguration und vorhandenem Secrets-Pfad kehrt die Funktion leer zurück (493–510). | Für Fehler stehen konkrete Sachverhalte zur Verfügung: Start fehlgeschlagen, Exitcode, fehlende Runtime-Konfiguration oder konkrete Provisionierungsfehlermeldung. Fehlertexte sind kein Fortschrittsersatz, sondern werden nur im Fehlerpfad ausgegeben. |
| 9. Eigentliche Installation | Nach erfolgreicher Vorbereitung beginnt der eigentliche Installationsschritt; `CurStepChanged(ssInstall)` liegt laut offizieller Inno-Dokumentation unmittelbar vor Beginn des eigentlichen Installierens. Das reguläre `[Files]`-Element kopiert den Stage-Inhalt rekursiv in `{app}` (Zeile 38). | Inno zeigt nun die eigentliche Seite mit Fortschrittsbalken und Dateinamen. `CurInstallProgressChanged` berichtet regulären Fortschritt beim Extrahieren/Kopieren von Setup-Dateien und beim Anlegen von Shortcuts/INI-/Registry-Einträgen. Diese Anzeige erklärt, weshalb der Benutzer erst später Dateiname und Prozent-/Fortschrittsbewegung sieht. |
| 10. Nachinstallation / Abschluss | `CurStepChanged(ssPostInstall)` läuft nach Abschluss der eigentlichen Installation. Beim Nuitka-Build generiert `tools/build_inno_offline_setup.ps1` an dieser Stelle Datei-Hash-Prüfungen und löscht veraltete Bytecode-Dateien (339–347). Anschließend folgen optionales Taskleisten-Pinning und die `[Run]`-Aktion zum App-Start (92–102). | Native-Dateiprüfung bzw. Postinstall-Schritte haben eigene Statusmeldungen, aber liegen nicht in der beschriebenen frühen Leerlaufphase. Die App wird über `shellexec nowait` gestartet, damit sie nicht durch das Ende von Setup beendet wird. |

### 1.1 Zeitlicher Ablauf als Kurzform

`Setup-EXE → Inno-Initialisierung/Wizard → Benutzerbestätigung → wpPreparing / PrepareToInstall → Pfad- und Konfigurationsprüfung → temporäre Extraktion → Runtime-/Lizenz-Provisionierung (verborgener synchroner Child-Prozess) → Rückkehr aus PrepareToInstall → ssInstall / wpInstalling → reguläre Dateiextraktion/-kopie mit Fortschritt → ssPostInstall-Prüfung → Abschluss.`

Die Quellen belegen die Reihenfolge der relevanten Scriptoperationen, nicht die Verteilung der beobachteten Wartezeit auf diese Schritte. Es gibt keine instrumentierten Zeitstempel für EXE-Start, die drei Extraktionen, den Python-Prozess oder den Übergang zur Dateiinstallation. Vor einer Ursachenbehauptung müssen diese Phasen zeitlich protokolliert werden.

## 2. Analyse der Vorbereitungsphase

### 2.1 Was ist Inno-Standard und was ist MANIFeST-spezifisch?

- **Standardverhalten:** Inno Setup unterscheidet eine vorbereitende Wizard-Seite (`wpPreparing`) vom eigentlichen Installationsfortschritt (`wpInstalling`). Der echte Installationsfortschritt beginnt nicht schon mit dem ersten Klick auf „Installieren“, sondern nachdem Setup seine Vorbereitung erfolgreich abgeschlossen hat.
- **Eigener MANIFeST-Code:** `PrepareToInstall` verlängert die Vorbereitungsphase um Credential-/Pfadvalidierung, drei temporäre Extraktionen und einen synchronen, verborgenen Prozess zur sicheren Lizenz-/Runtime-Konfiguration.
- **Eigene Rückmeldungen:** Die aktuelle Fassung zeigt bereits vier Statusphasen in `PrepareToInstall`. Diese wurden mit Commit `b14dd86d` hinzugefügt. Sie sind also vorhanden; die Hypothese „es gibt überhaupt keinen Status“ trifft auf den aktuellen Code nicht zu.
- **Eigenes Branding:** `WizardImageFile=manifest_wizard.bmp` und `WizardSmallImageFile=manifest_wizard_small.png` sind vorhanden. Laut bestehendem Installer-Handbuch wird das große Bild auf Willkommens-/Abschlussseiten und das kleine Bild im Kopfbereich weiterer Wizard-Seiten verwendet. Der lange weiße Bereich ist nicht automatisch ein Beleg, dass das Logo fehlt; die konkrete Seite und tatsächliche Darstellung sind auf der Zielversion zu prüfen.
- **Build-spezifische Unterschiede:** Der funktionale `PrepareToInstall`-Pfad liegt in der gemeinsamen `.iss`-Vorlage. Der Nuitka-Build fügt für `ssPostInstall` Dateiverifikation hinzu. Im analysierten Ablauf gibt es keinen Hinweis, dass diese Build-Komponente die 10–25 Sekunden vor der Dateikopie verursacht. Der Unterschied zwischen Python- und Nuitka-Installer ist für diese UX-Frage zunächst eine Testdimension, nicht eine nachgewiesene Ursache.

### 2.2 Warum wirkt die Fläche leer bzw. eingefroren?

1. Die Inno-Vorbereitungsseite ist nicht dieselbe UI wie die Seite der eigentlichen Dateikopie; der spätere Fortschrittsbalken/Dateiname ist deshalb in der beschriebenen Phase noch nicht der Hauptindikator.
2. Der relevante Vorbereitungsjob läuft in einem synchronen Scriptpfad. `ExtractTemporaryFiles` und `Exec(..., ewWaitUntilTerminated, ...)` geben erst nach Ende der jeweiligen Arbeit zurück. Ein vorher gesetzter Text kann den Schritt benennen, aber innerhalb des Aufrufs weder Teilfortschritt noch wiederholte Statusänderungen melden.
3. Der Installer startet den Runtime-Prozess mit `SW_HIDE`, damit kein zweites Konsolen-/Prozessfenster erscheint. Das ist funktional und sicherheitsbezogen gewollt, bedeutet aber, dass dessen interne Aktivität nicht unmittelbar sichtbar ist.
4. `WizardForm.Update` wird vor den längeren Schritten aufgerufen. Das ist ein sinnvolles Neuzeichnen an der Phasengrenze, aber kein kontinuierlicher Heartbeat während des synchronen Aufrufs.
5. Die drei temporären Extraktionsmuster überdecken große Bereiche (`runtime/python/*`, `app/*`, `tools/license/*`). Bei `SolidCompression=yes` kann die Position der Dateien im `[Files]`-Archiv zur Wartezeit beitragen. Der Inno-Hinweis zu Solid Compression gilt ausdrücklich für `ExtractTemporaryFiles`; ohne Messung/Archivinspektion ist nicht belegt, dass er hier der dominante Grund ist.
6. Die Provisionierung enthält kryptografische Lizenz-/Hardwareprüfung, Hash-/Dateiprüfung, gegebenenfalls Erzeugung von Passwort-Hashes, Backup und sichere Dateiersetzung. Diese Arbeit ist real, jedoch gibt es keine gemessene Dauer für die aktuelle Zielhardware.

**Ursachenurteil:** Das Bild entsteht wahrscheinlich aus der Kombination von Inno-Standard-Lifecycle (Vorbereitungsseite vor echter Dateifortschrittsanzeige) und MANIFeST-eigener, synchroner Vorarbeit ohne Live-Fortschritts-Callback. Die konkreten 10–25 Sekunden können aus temporärer Dekompression, Provisionierung, Setup-EXE-Initialisierung/Sicherheitsprüfung oder mehreren Anteilen kommen. Keine dieser Einzelursachen ist bisher zeitlich als Hauptursache nachgewiesen.

## 3. Bereits verfügbare Statusinformationen

Der Installer kennt bzw. berechnet bereits folgende sichere, benutzergeeignete Zustände:

- Installation/Upgrade wird vorbereitet.
- Vorhandene Standardkonfiguration oder alternative Pfadkonfiguration wurde erkannt.
- Credentials fehlen/entsprechen einander nicht (diese Sachverhalte werden bislang vor allem als Validierungsfehler genutzt).
- Runtime-/App-/Lizenzdateien werden für die Prüfung temporär extrahiert.
- Runtime-/Lizenzprüfung läuft.
- Lizenz- und Konfigurationsprovisionierung läuft.
- Provisionierung erfolgreich, fehlgeschlagen oder konnte nicht gestartet werden.
- Vorhandene Konfiguration wurde geprüft/erhalten oder eine neue angelegt (das Python-Programm schreibt Diagnoseausgabe; der aktuelle Inno-Hook zeigt sie nicht als Statusverlauf).
- Nach der Vorbereitung beginnt die normale Dateikopie, für die Inno Dateinamen und regulären Installationsfortschritt besitzt.

**Nicht verfügbar ohne Änderung der Architektur:** aktueller Prozentsatz der temporären Extraktionen; Restzeit; aktueller Teilfortschritt des Provisionierungsprozesses; verlässlich messbarer Fortschritt innerhalb von Hash-/Lizenzprüfung. Keine dieser Größen darf als exakter Fortschritt vorgetäuscht werden.

## 4. Inno-Setup-Möglichkeiten

### 4.1 Ohne Plugin / mit bereits verwendeten Inno-Komponenten

- **Vorhandenes `WizardForm.StatusLabel`:** Statuscaptions für einzelne Phasen. Der Code aktualisiert Caption und Wizard vor den langen Operationen. Minimalster Ansatz; liefert keine Aktivitätsanimation innerhalb eines blockierenden Aufrufs.
- **Vorhandene Wizard-Grafiken:** bestehendes großes Wizard-Bild und kleines Kopf-/Brandingbild nutzen. Keine neue Bildkomponente erforderlich. Die Layoutgrenzen sind zu beachten; Bildgröße und DPI-Verhalten zuerst in der realen `wpPreparing`-Seite beurteilen.
- **`PreparingLabel` / Wizard-Steuerelemente:** Inno stellt Wizard-Controls für seine Seiten bereit. Die dokumentierte Support-Class-Referenz führt `PreparingLabel` und Progress-/Wizard-Controls auf; konkrete Verfügbarkeit/Position muss zur eingesetzten Inno-Version passen. Dies ist geeigneter als ein separates Fenster, wenn die Standardseite lediglich verständlich gestaltet werden soll.
- **`CurInstallProgressChanged`:** gut für die reguläre Inno-Dateiextraktion und damit den späteren Fortschritt. Es ist kein Callback der bereits in `PrepareToInstall` ausgeführten temporären Extraktion oder des externen Prozesses.
- **`CurStepChanged`:** `ssInstall` direkt vor dem eigentlichen Installieren, `ssPostInstall` danach. Ein Caption-Wechsel dort kann Phasenübergänge markieren, macht aber aus der Vorbereitungsphase keinen echten Fortschrittsreporter.
- **Silent-Install:** muss weiter funktionieren. Texte und UI-Anpassungen dürfen keine zwingenden Dialoge oder manuellen Klicks hinzufügen.

### 4.2 Aktivitätsindikator / Marquee

Inno Pascal Script bietet `CreateOutputMarqueeProgressPage(ACaption, ADescription)`. Laut offizieller Funktionsreferenz erzeugt es eine Wizard-Seite mit Text und animiertem Marquee-Fortschrittsbalken; Animation erfolgt über deren `Animate`-Methode, nicht über `SetProgress`. Das ist ein Aktivitätsindikator ohne Prozentbehauptung.

Grenze: Die Funktion erzeugt eine zusätzliche Wizard-Seite. Sie ist nicht automatisch ein freischwebender Indikator für den bestehenden `PrepareToInstall`-Aufruf. Ob ein gezeigter Marquee während synchroner Pascal-/`Exec`-Arbeit weiter animiert, kann aus der knappen API-Beschreibung nicht zugesichert werden. Die aktuelle Implementierung wartet synchron auf das Ende des Child-Prozesses. Für zuverlässig fortlaufende Animation und Statusnachrichten braucht es einen gezielten Prototyp oder asynchrone Ausführung mit kontrolliertem Polling/Message-Pumping. Diese Lösung ist deutlich komplexer und muss Abbruch-, Fehler- und Silent-Verhalten vollständig abdecken.

### 4.3 Andere sinnvolle Technik

- **Phasenmeldungen an den echten Arbeitsgrenzen:** Die bestehenden Texte so ordnen und formulieren, dass der Benutzer weiß, was geprüft wird, warum es vor der Dateikopie geschieht und dass der Fortschrittsbalken danach folgt.
- **Zeitmessung/Logging für Entwicklung:** monotone Zeitstempel je Schritt in eine Diagnose-/Build-Testausgabe aufnehmen. Das ist keine Benutzeranimation, liefert aber die Grundlage für sinnvolle Optimierung.
- **Solid-Compression-Position prüfen:** Da Inno explizit vor Verzögerungen bei `ExtractTemporaryFiles` aus einem Solid-Archiv warnt, im späteren Engineering die Reihenfolge und tatsächlichen Stage-Dateien prüfen. Eine Änderung an `[Files]`-Reihenfolge nur nach Verifikation des resultierenden Setups und ohne Änderung der Dateiintegrität/Secrets durchführen.
- **Keine künstliche Prozentanzeige:** Weder ein Timer, der Prozent hochzählt, noch ein fest berechneter Countdown ist ohne bekannte Arbeitseinheiten glaubwürdig.

## 5. Professionelles Zielbild aus Anwendersicht

Unmittelbar nach Bestätigung der Installation sieht der Benutzer in der bestehenden gebrandeten Inno-Seite:

1. **Klaren Einstieg:** „MANIFeST OU wird für die Installation vorbereitet.“
2. **Erklärung:** „Lizenz und lokale Runtime-Konfiguration werden geprüft, bevor Programmdateien installiert werden.“
3. **Konkrete Phasenmeldung:** beispielsweise „Benötigte Prüfdaten werden vorbereitet“, „Lizenz und Konfiguration werden geprüft“, anschließend „Programmdateien werden installiert“.
4. **Ehrliche Aktivität:** entweder nur Statusänderungen, wenn die Schritte kurz genug sind, oder ein echter Indeterminate/Marquee-Indikator, wenn er im ausgewählten Inno-Lifecycle nachweislich animiert.
5. **Bestehendes Logo:** Nutzung der vorhandenen `WizardImageFile`-/`WizardSmallImageFile`-Grafik ohne neues Fenster oder unnötige Layoutduplikation.
6. **Nahtloser Übergang:** Sobald die Vorprüfung erfolgreich ist, erscheint die Inno-eigene Dateiliste/Fortschrittsanzeige. Keine zusätzliche Bestätigung, kein künstlicher Prozentwert, keine falsche Restzeit.

Möglicher erläuternder Text (später zu prüfen, nicht implementiert):

> **Installation wird vorbereitet**  
> MANIFeST OU prüft Lizenz und lokale Laufzeitkonfiguration. Dieser Schritt kann auf manchen Rechnern einen Moment dauern. Der Installationsfortschritt mit Dateianzeige beginnt direkt danach.

## 6. Lösungsvarianten im Vergleich

| Variante | Beschreibung | Aufwand | Risiko | Benutzerwirkung | Wartbarkeit |
|---|---|---:|---:|---|---|
| **A – Nur klarere Statusmeldungen** | Bestehende `PrepareToInstall`-Captions und Beschreibungen präzisieren; Update vor jedem synchronen Schritt beibehalten. Keine neue Seite, kein neuer Hook, keine neue Fortschrittslogik. | Niedrig | Niedrig. Der Benutzer sieht weiter keine Bewegung, falls ein einzelner Schritt lange dauert; Inno muss den Text während des Übergangs sichtbar neu zeichnen. | Spürbare Verbesserung der Erklärung und Erwartung. Zeigt, dass Setup einen konkreten Schritt ausführt, garantiert aber keinen fortlaufenden Aktivitätseindruck. | Hoch: wenige Änderungen an bestehendem Codepfad, keine zusätzliche Architektur. |
| **B – Statusmeldungen + Aktivitätsanzeige** | Verständliche Phasenmeldungen plus unbestimmter Marquee-Indikator für die Dauer der Vorprüfung. Keine Prozente. | Mittel bis hoch, je nachdem, ob vorhandene Inno-Seite oder zusätzliche Output-Marquee-Seite genutzt wird. | Mittel: Marquee kann während synchroner Arbeit stehen bleiben; zusätzliche Seite/Navigation kann sich mit `PrepareToInstall`, Silent-Install und Fehler-Rückkehr beißen. Erfordert Machbarkeitsprototyp und Abbruchtests. | Höchste kurzfristige UX-Wirkung, falls die Animation tatsächlich weiterläuft. Der Indikator sagt ehrlich „aktiv“, aber nicht wie viel übrig ist. | Mittel: Inno-APIs standardisiert, aber Zusammenspiel mit synchronem Hook, mehreren Installationsmodi und Build-Wrapper muss dauerhaft getestet werden. |
| **C – Eigenes Vorbereitungsfenster** | Separates MANIFeST-Fenster mit Logo, Text und eigener Aktivität parallel zu Inno. | Hoch | Hoch: Fokus/Z-Order, DPI, Fenster-Schließen, Admin-/Setup-Prozess, Fehler-/Cancel-Pfade und Silent-Mode; doppeltes Branding und abweichendes Erscheinungsbild. Synchroner Hook kann auch dieses Fenster einfrieren, wenn kein separater UI-/Arbeitsprozess genutzt wird. | Potenziell auffällig, aber wirkt neben Inno leicht wie ein zweites Setup oder Fremdfenster. Nicht erforderlich, da Inno bereits eine Wizard-Seite und Bilder hat. | Niedrig bis mittel: zusätzlicher UI-Lifecycle und Prozess-/Threadkommunikation müssen gewartet werden. |
| **D – Vorbereitung technisch neu strukturieren** | Längere Prüfungen separat instrumentieren und – nur wenn nötig – Runtime-Prüfung asynchron starten; Status über Polling/IPC und echten Marquee aktualisieren. Optional temporäre Extraktion/Archivposition untersuchen und optimieren. | Hoch | Hoch, insbesondere Prozessabbruch, Lebensdauer, Umgebungsvariablen/Secrets-Cleanup, Fehlerdatei, Rechte, Wiederholung, Silent-Install und Inno-Event-Lifecycle. | Beste tatsächliche Aktivitätsrückmeldung und mögliche Ursachenoptimierung. Bei echter Laufzeitverkürzung auch objektive Verbesserung. | Mittel: saubere Zustandsmaschine ist robust, aber deutlich mehr Komponenten/Tests. Nur bei gemessener Notwendigkeit sinnvoll. |

## 7. Risiken und Build-Kompatibilität

### 7.1 Gesicherte Fixes

Die vom Auftrag genannten Bereiche sind als harte Schutzgrenzen für die spätere Umsetzung dokumentiert:

| Gesicherter Bereich | Beziehung zur Installer-UX | Was die spätere UX-Änderung vermeiden muss |
|---|---|---|
| `DatabaseChoiceRequired`-Fix | App-/Datenbankinitialisierung nach dem Installerstart, keine Abhängigkeit von der Vorbereitungsseiten-UX. | Keine Änderungen an Datenbankauswahl, Kandidatenerkennung, Upgrade-Review oder App-Initialisierung. |
| `MANIFEST_DB_PATH=:memory:` | Test-/Regression-Isolation, keine Abhängigkeit von Statusmeldungen des Installers. | Nicht verändern; keine Datenbankpfade oder Testfixtures im Rahmen eines Installer-UX-Fixes anpassen. |
| `SepaExportInvoice`-Fix | SQLAlchemy-Modell-/Nuitka-Importreihenfolge. | Keine App-Modellimporte, keine Nuitka-Modullisten und keine ORM-Beziehungen ändern. |
| Nuitka-Importreihenfolge | Runtime-/App-Packaging. | Build-Hardening und Modulreihenfolge aus dem UI-Diff heraushalten. |
| Erfolgreicher Installer-Build bei `94618ff1` | Basiszustand, der nicht regressieren darf. | Jede spätere Inno-Änderung im normalen und Nuitka-Installerpfad verifizieren; keine heutigen Änderungen zurücksetzen oder „bereinigen“. |

**Garantiert nicht betroffen nach Scope:** Variante A, wenn sie ausschließlich bestehende Statusstrings und deren UI-Update in `PrepareToInstall` ändert, berührt die Datenbank-, SEPA- und Nuitka-App-Importfixes nicht. Auch ein reines Layout-/Textupdate in derselben Inno-Datei berührt diese Anwendungsfixes konzeptionell nicht; Build-Kompatibilität ist trotzdem erneut zu prüfen.

**Nicht ohne weitere Absicherung:** Varianten B–D führen neue Inno-Seiten, Event-Hooks, asynchrone Prozesse oder Staging-/Archivänderungen ein. Sie berühren die genannten Python-Fixes nicht zwingend, können aber den erfolgreichen Installer-Build oder Runtime-Provisionierung/Secrets-Flow gefährden. Für sie ist keine pauschale Garantie möglich; sie brauchen gezielte Inno- und Ende-zu-Ende-Regressionen.

### 7.2 Inno-/Buildspezifische Schutzpunkte

- `tools/build_inno_offline_setup.ps1` erzeugt im Nuitka-Pfad eine temporäre `.iss`-Datei und injiziert `CurStepChanged(ssPostInstall)` für Hashprüfung und Entfernung alten Bytecodes. Das Skript bricht ab, wenn bereits eine `CurStepChanged`-Funktion existiert (Zeilen 299–302). Deshalb ist ein neuer eigener Hook keine harmlose Minimaländerung. Falls ein künftiger Bedarf für diesen Hook besteht, muss die Injektion bewusst in eine gemeinsame Implementierung überführt werden; für den aktuellen UX-Auftrag ist das nicht empfohlen.
- `tools/harden_installer_stage.py` verifiziert im Installerpfad, dass `installer/inno/provision_runtime_secrets.py` byteidentisch im Stage liegt (370–373). Die Runtime-Provisionierung ist eine Sicherheits-/Upgradefunktion und darf nicht für UX vereinfacht oder umgangen werden.
- Credentials werden über Prozessumgebungsvariablen übergeben und im `finally`-Block bereinigt; Lizenz-/Passwortwerte dürfen nicht in Statuslabels, Kommandozeilen, Logs oder benutzerdefinierte IPC-Nachrichten gelangen.
- Ein asynchroner Prozess muss bei Installationsabbruch beendet bzw. sicher abgeschlossen werden; ein übrig gebliebener Provisionierer könnte sonst Secrets schreiben, während Setup bereits zurückgerollt/abgebrochen wurde.
- Vorübergehende Extraktion und Dateireihenfolge sind sicherheits-/paketierungsrelevant. Keine Datei in `[Files]` ausschließen oder umordnen, ohne Inno-Archivverhalten, Stage-Verifikation und beide Build-Modi zu testen.

## 8. Git-Historie, vorhandene Komponenten und verworfene/zu vermeidende Ideen

- `ba233c49` („Erweitere Installer um eigenes Wizard-Branding“) führte das große Wizard-Bild ein. Später wurde ein kleines Kopfbereichsbild ergänzt. Das Branding ist bereits vorhanden; ein separates Splash-/Vorbereitungsfenster würde den Bestand duplizieren.
- `7005f5d6` („Härte Installer, verbessere Upgrade-Schutz und Branding“) ergänzte die robustere Runtime-/Secrets-Provisionierung, Upgrade-Schutz, neues kleines Wizard-Bild, Stage-Verifikation und Buildintegration. Diese Arbeiten sind funktional wichtig und dürfen für eine UX-Änderung nicht vereinfacht werden.
- `b14dd86d` („Improve installer UX and startup experience“) fügte der vorhandenen `PrepareToInstall`-Funktion vier Caption-/Update-Phasen hinzu: Einleitung, temporäre Installationsdateien, Runtimeprüfung, Lizenz-/Konfigurationsvorbereitung. Die Meldungen sind aktuell im HEAD vorhanden. Die neue Aufgabe ist daher nicht „Statusmeldungen erstmals einführen“, sondern Verständlichkeit/Übergang und fehlende Aktivität untersuchen.
- `94618ff1` enthält den gesicherten Build-/Nuitka-Fix. Der Commit selbst ändert laut Git-Änderungsliste nicht die Inno-Vorbereitungslogik, sondern App-/Upgrade-Review-, Regression- und Hardeningdateien sowie den Build-Fix-Bericht. Inno-Vorlage und Buildwrapper sind im Arbeitsbaum gegenüber diesem Commit unverändert.
- Die Betriebsnotizen bestätigen Neuinstallations-/Upgradepfade und Passwortseiten-/Brandingarbeit. Sie enthalten keine bereits implementierte animierte Vorbereitungsseite oder gemessene Laufzeit dieser Phase.
- In den geprüften aktiven Inno-Dateien ist kein aktuelles eigenes Vorbereitungsfenster, Plugin oder Marquee-Statusprozess belegt. Eine Marquee-API existiert im Inno-Pascal-Scripting, ist aber noch nicht Teil der MANIFeST-Vorbereitung.
- Zu vermeiden sind ein künstlicher Prozentzähler, ein erfundener Countdown, eine MessageBox „Bitte warten“, ein zweites Fenster ohne technische Notwendigkeit und eine neue `CurStepChanged`-Definition, die den Nuitka-Installer-Build kollidieren lässt.

## 9. Empfehlung

### Empfohlene Reihenfolge

1. **Erst messen:** Für einen rein lokalen diagnostischen Test monotone Zeitstempel für Setup-Eintritt, Eintritt/Austritt `PrepareToInstall`, Beginn/Ende jedes `ExtractTemporaryFiles`, Start/Ende von `Exec`, Rückkehr aus `PrepareToInstall`, `ssInstall`, erster regulärer Datei-Callback und `ssPostInstall` erfassen. Keine Lizenz- oder Passwortwerte loggen. Normale und Nuitka-EXE, Erstinstallation/Upgrade, kalter/warm gestarteter Cache vergleichen.
2. **Variante A als erster UX-Schritt:** vorhandene Meldungen mit verständlicher Erklärung ergänzen/ordnen. Die Texte sollen sagen, warum diese Prüfung vor dem Kopieren stattfindet und dass die Dateiliste gleich danach beginnt. Vor jedem langen synchronen Schritt einmal sichtbar aktualisieren. Keine Prozent- oder Zeitschätzung.
3. **Marquee nur nach Prototyp empfehlen:** Wenn Messung bestätigt, dass ein einzelner Schritt regelmäßig lang ist, Variante B mit Inno-`CreateOutputMarqueeProgressPage` bzw. einem passenden Inno-eigenen Indikator in einer kleinen Testkonfiguration prototypisieren. Nachweisen, dass Animation während der tatsächlichen Arbeit weiterläuft und Fehler/Cancel/Silent korrekt bleiben. Falls nicht, nicht als Aktivitätsanzeige einsetzen.
4. **Bei dominanter Archivextraktion:** Solid-Compression-/Dateireihenfolge anhand des Builds untersuchen und nur mit Stage-/Installer-Regression optimieren. Zuerst temporär erforderliche Dateien und ihre Lage im `[Files]`-Archiv verifizieren; keine funktionalen Secrets-/License-Prüfungen entfernen.
5. **Variante C nicht empfehlen.** Variante D nur bei konkretem Messnachweis, dass die Provisionierung der dominante Schritt ist und Status währenddessen ein fachlicher Bedarf bleibt.

### Gesamtentscheidung

**Fachlich sinnvoll:** Variante A als sichere Basis, ergänzt um Messung. Ein echter, unbestimmter Aktivitätsindikator wäre im Zielbild professioneller, aber nur wenn er im synchronen `PrepareToInstall`-Lifecycle wirklich animiert. Wenn dazu Prozess-/Hook-Architektur umgebaut werdenn muss, zunächst Aufwand und Sicherheitsfolgen von Variante D gegen den Nutzen abwägen. Die vorhandenen vier Statusmeldungen und die Wizard-Grafiken beibehalten.

## 10. Test- und Abnahmeplan für die spätere Umsetzung

### Mess-/Testmatrix

- Installer aus lokaler Datei starten: kalter und warmer Dateisystem-/Defender-Cache.
- Reguläre Erstinstallation mit den benötigten Credentials.
- Upgrade mit vorhandenen Standard-Secrets, bei dem Lizenz-/Passwortseiten übersprungen werden.
- Upgrade mit alternativer Runtime-/Secrets-Konfiguration, bei dem Schutzabbruch erwartet ist.
- Erfolgreiche und absichtlich fehlschlagende Runtime-/Lizenzprüfung; Fehlerdarstellung und keine Secrets in Diagnoseausgabe.
- Python- und Nuitka-Installer; beim Nuitka-Pfad Nachweis der unveränderten `ssPostInstall`-Native-Verifikation.
- Silent-Installation, soweit für diesen Installationsmodus vorgesehen, einschließlich korrektem Verhalten ohne UI/Animation.
- Abbruch während Vorbereitungsphase; bei einer späteren asynchronen Variante nachweisen, dass kein Child-Prozess zurückbleibt und Secret-Cleanup gewährleistet ist.
- Sichtbarkeit der Wizard-Bilder, Captions, Marquee-Bewegung, DPI/Skalierung und Übergang zur regulären Dateiliste auf unterstützten Windows-Versionen prüfen.

### Abnahmekriterien

- Der Benutzer erhält unmittelbar eine verständliche Erklärung dessen, was vor dem Dateikopieren geprüft wird.
- Die Meldung „Fortschritt mit Dateianzeige beginnt danach“ stimmt in allen getesteten erfolgreichen Pfaden.
- Kein künstlicher Prozentwert und keine falsche Restzeit.
- Falls Aktivitätsanzeige vorgesehen ist: sie bewegt sich während echter Wartezeit nachweislich und bleibt nicht als eingefrorener Balken stehen.
- Funktionsfehler werden weiterhin als verständliche Fehler mit echtem Grund gemeldet; kein zusätzlicher Dialog im Erfolgsfall.
- Regressionen für Installation, Upgrade, Secrets-/Lizenzschutz, normalen Build und Nuitka-Build bleiben erfolgreich.
- Diff enthält nur die für die UX freigegebenen Stellen; DatabaseChoiceRequired, `MANIFEST_DB_PATH=:memory:`, SepaExportInvoice und Nuitka-Importreihenfolge bleiben unverändert.

## 11. Konkreter ACT-Auftrag für die spätere Umsetzung

> **Späterer ACT-Auftrag – Installer-Vorbereitungs-UX:** Verwende diesen Bericht
> und beginne mit einer instrumentierten Baseline am Commit `94618ff1`. Miss die
> Dauer von Inno-Setup-Start, `PrepareToInstall`, jeder einzelnen temporären
> Extraktion, `provision_runtime_secrets.py`, Rückkehr zur Installationsphase,
> erster regulärer Dateifortschrittsmeldung und `ssPostInstall`. Schreibe keine
> Lizenzschlüssel, Passwortwerte oder sonstige Secrets in Logs. Ändere zunächst
> nur die vorhandenen Statusmeldungen in `PrepareToInstall`, damit die Prüfung
> und der anschließende Beginn der Dateikopie verständlich werden; erhalte
> Validierungen, Fehlerpfade, Secrets-Cleanup, bestehenden Inno-Branding- und
> Provisionierungsablauf. Füge weder Prozentwerte/Countdowns noch ein eigenes
> Fenster hinzu. Prototypisiere eine Inno-Marquee-Seite nur, wenn Messungen eine
> relevante lange Phase bestätigen; beweise Animation während des wirklichen
> synchronen/asynchronen Vorgangs sowie korrektes Cancel-, Fehler-, Silent-,
> Erstinstallations- und Upgradeverhalten, bevor sie übernommen wird. Keine
> zweite `CurStepChanged`-Definition hinzufügen; beachte die Nuitka-Build-
> Injektion in `tools/build_inno_offline_setup.ps1`. Berühre nicht
> DatabaseChoiceRequired, `MANIFEST_DB_PATH=:memory:`, SepaExportInvoice,
> Nuitka-Importreihenfolge, Secrets-/Lizenzsicherheit oder sonstige in
> `94618ff1` gesicherte Fixes. Führe in diesem späteren Implementierungsauftrag
> gezielte Tests, vollständige Regression, normalen und Nuitka-Installer-Build
> sowie die beschriebene Abnahme aus und dokumentiere gemessene Zeiten und
> Ergebnisse. Dieser Auftrag enthält ausdrücklich keine Freigabe für Änderungen
> im aktuellen Analyseauftrag.

## 12. Quellen und Grenzen

- Code bei `94618ff1`: `installer/inno/manifest_offline_setup.iss`, insbesondere Setup-/Branding-Konfiguration, `InitializeWizard`, `NextButtonClick` und `PrepareToInstall`.
- Provisionierung: `installer/inno/provision_runtime_secrets.py` sowie `tools/license/install_runtime_secrets.py`.
- Buildintegration: `tools/build_inno_offline_setup.ps1` (Nuitka-Injektion und Inno-Kompilierung), `tools/harden_installer_stage.py` (Prüfung des Provisionierers im Staging).
- Historie: `ba233c49` (Wizard-Branding), `7005f5d6` (Upgrade-/Installer-Härtung und kleines Wizard-Bild), `b14dd86d` (Statuslabels in `PrepareToInstall`), `94618ff1` (gesicherter Fix-/Buildstand).
- Betriebs-/Projektinformationen: `Notizen/MANUAL_inno_offline_setup.md`, `Notizen/BETRIEBSNOTIZ_Installer_Abschluss_2026-11-26.md`, `Notizen/BETRIEBSNOTIZ_Installer_Stabilisierung_2026-05-23.md`, `Notizen/installer_build_fix_report.md`.
- Offizielle Inno-Dokumentation: [Event Functions](https://jrsoftware.org/ishelp/topic_scriptevents.htm), [ExtractTemporaryFiles](https://jrsoftware.org/ishelp/topic_isxfunc_extracttemporaryfiles.htm), [Support Classes Reference](https://jrsoftware.org/ishelp/topic_scriptclasses.htm), [CreateOutputMarqueeProgressPage](https://jrsoftware.org/ishelp/topic_isxfunc_createoutputmarqueeprogresspage.htm).
- Nicht durchgeführt: instrumentierter Setup-Lauf, Messung der 10–25 Sekunden, Inno-Prototyp, Installer-Build oder Änderung bestehender Dateien. Die Ursachenrangfolge bleibt bis zu diesen Messungen eine evidenzbasierte Hypothese.

---

## 13. Minimal-UX-Änderung für die Vorbereitungsphase – Empfehlung (09.12.2026)

Dieser Abschnitt ist das Ergebnis des Auftrags, der die Kommunikation in der Vorbereitungsphase
mit minimalem Eingriff verbessern soll. Er setzt die vorangegangene Analyse voraus und erfindet
weder neue Komponenten noch künstlichen Fortschritt.

### 13.1 Aktuelle Statusmeldungen und Defizite

| Einstieg | Aktueller Text | Defizit / Verbesserung |
|---|---|---|
| 1 (Zeile 391) | `Installation wird eingeleitet ...` | Der Satz allein erklärt nicht, was eingeleitet wird und warum es dauert. |
| 2 (Zeile 441) | `Installationsdateien werden vorbereitet ...` | verständlicher Arbeitstitel; allein kein Unterschied zum ersten Label. |
| 3 (Zeile 453) | `Laufzeitumgebung wird geprüft ...` | technisch korrekt, aber für viele Benutzer schwer einzuordnen; kein Bezug zur laufenden Installation. |
| 4 (Zeile 482) | `Lizenz und Konfiguration werden vorbereitet ...` | trifft zu, sollte aber nicht den Eindruck erwecken, der Vorgang prüfe nur Lizenz. |

Die vier Meldungen wechseln synchron an unterschiedlichen Stellen im `PrepareToInstall`-Hook,
aber es fehlt ein übergeordneter, erklärender Rahmen sowie eine Erläuterung, dass die
aktuelle Wartezeit normal ist.

### 13.2 Empfohlene Texte (Variante A+)

Die folgenden Captions ersetzen die vier bestehenden Statusmeldungen;
die vorhandenen `WizardForm.Update`- und `StatusLabel.Update`- Aufrufe bleiben an ihren
jeweiligen Stellen erhalten. Keine neuen Pascal-Script-Elemente, kein Marquee, kein neuer
Wizard-Page.

| Stelle | Empfohlener Text | Erklärung |
|---|---|---|
| Einstieg | `MANIFeST OU wird für die Installation vorbereitet …` | Ersetzt das erste Label; nennt Produkt, Vorgang und macht klar, dass es sich um den Start der Installation handelt. |
| Vor Extraktion | `Erforderliche Prüfdateien werden bereitgestellt – bitte warten …` | Benennt den nächsten Schritt unmissverständlich und signalisiert legitime Wartezeit. |
| Nach Extraktion / vor Exec | `Lizenz und Laufzeitkonfiguration werden geprüft …` | Ordnet die beiden Prüfvorgänge ein; prägnant, ohne geheimnisvoll zu wirken. |
| Vor dem synchronen `Exec` | `Installationsdaten werden geprüft und gespeichert …` | Beschreibt den letzten langen Schritt, ohne die genauen Secrets-Operationen zu erwähnen. |

Diese Formulierungen pendeln nicht zwischen verschiedenen Abstraktionsebenen, sondern bleiben bei
konkreten, nachvollziehbaren Aussagen. Sie sind kurz genug, um auch bei schmalem
Status-Label gelesen zu werden.

### 13.3 Zusätzlicher statischer Erläuterungstext

Um den Nutzerkontext über die gesamte Vorbereitungsphase hinweg zu erhalten,
wird auf dem Inno-Wizard-Element `PreparingLabel` ein längerer, statischer Text gesetzt.
Die Inno-Klassenreferenz listet `WizardForm.PreparingLabel` als beschreibbares Label der
Vorbereitungsseite; der Text kann in `InitializeWizard` oder zu Beginn von `PrepareToInstall`
genau einmal geschrieben werden und bleibt während der Vorbereitung stehen. Er soll nicht
bei jedem Phasenwechsel ausgetauscht werden.

**Vorgeschlagener Text (mehrspaltig/geeignet für eine Beschreibung):**

> **MANIFeST OU wird installiert**\
> Die Installation prüft Lizenz und lokale Laufzeitkonfiguration, bevor die
> Programmdateien auf den Rechner übertragen werden.
> Dieser Vorgang kann auf manchen Rechnern einen Moment dauern.
> Der Installer arbeitet – bitte warten Sie und brechen Sie die Installation
> nicht ab.

Dieser Hinweis muss nicht in Pascal-Code als mehrzeiliger String gebaut werden; er kann
mit den vorhandenen Inno-Mitteln (z.B. `WizardForm.PreparingLabel.Caption` oder,
falls die Seite kein `PreparingLabel` im eingesetzten Inno-Stil bereitstellt,
ein zusätzliches statisches `TNewStaticText`-Objekt auf der Seite) umgesetzt werden.
In der späteren Umsetzung muss geprüft werden, ob diese Wizard-Steuerelemente auf
der konkret genutzten Inno-Version und `WizardStyle=modern` sichtbar sind.

### 13.4 Logo-Auslastung

Das `WizardSmallImageFile` (`manifest_wizard_small.png`) erscheint auf der Vorbereitungsseite
im oberen rechten Bereich des Wizard-Kopfes. Das große `WizardImageFile` ist auf der
Vorbereitungsseite nicht vorgesehen; ein zweites Logo würde die Inno-Seitenstruktur
überladen. Empfohlen wird, das vorhandene Kopf-Logo weder durch Anpassung seiner
Größe noch durch ein neues Picture zusätzlich zu ersetzen. Wenn die Sichtbarkeit auf
der Zielplattform dennoch unbefriedigend ist, kann die Grafik auf Dateigröße und
Darstellungsqualität geprüft werden – das ist ein bildtechnischer, kein UX-konzeptioneller
Eingriff.

### 13.5 Begründung der Empfehlung

- **Minimale technische Komplexität:** Nur vier vorhandene Strings werden ausgetauscht.
  Ein zusätzlicher statischer Label-Text benutzt vorhandene Inno-Wizard-Controls.
  Keine neue Eventfunktion, keine Seite, keine Hook-kollision mit dem Nuitka-Build.
- **Höchste Reduktion von Benutzerunsicherheit:** Der Nutzer sieht von der ersten
  Setup-Bestätigung an einen erklärenden Rahmen und konkrete Schritte. Der Hinweis
  „Installation arbeitet – bitte nicht abbrechen“ nimmt den Impuls, Setup für
  eingefroren zu halten, direkt auf.
- **Geringster Wartungsaufwand:** Die Textkonstanten können in der `.iss`- Datei
  ohne strukturelle Änderungen gepflegt werden. Bei künftigen Inno-Upgrades oder
  Anpassungen der Prüfschritte sind nur diese Strings zu übersetzen/anzupassen.
- **Bestehende Optik bleibt erhalten:** Es werden weder ProgressBar, Marquee,
  Icon, Fenster noch sonstige visuelle Komponenten hinzugefügt. Lediglich die ohnehin
  beschreibbaren Captions wechseln.

### 13.6 Aufwand und Risiken

| Kriterium | Bewertung |
|---|---|
| Änderungen an `.iss`- Datei | 4 Captions plus 1 statischer Label-Setup- Block |
| Pascal-Script-Kompetenz | grundlegend (String-Zuweisung / `Create` eines optionalen `TNewStaticText`) |
| Abhängigikeiten zu anderen MANIFeST-Komponenten | keine |
| Risiko für gesicherte Fixes (`94618ff1`) | kein – reine Textanpassung und statisches Label im `PrepareToInstall`-/`InitializeWizard`- Hook ohne Berührung von DB-, Lizenz-, Modell- oder Build-Logik |
| Risiko: Label nicht sichtbar / zu klein | In der Zielversion prüfen, ob `PreparingLabel` und/oder `StatusLabel` in `WizardStyle=modern` sichtbar sind und genügend Höhe bieten; andernfalls minimales Layout-Fine-Tuning auf die Anzeigefläche beschränken. |
| Risiko: Upgrade- / Silent-Mode | keine: Texte beeinflussen keine Logik und keine Modalität; kein zusätzlicher Dialog, keine Benutzerinteraktion erzwungen |

### 13.7 Konkreter ACT-Auftrag für die spätere Umsetzung (Textverbesserung)

> **ACT-Auftrag (später; nicht Teil dieses Analyseauftrags):** Setze die in 13.2
> und 13.3 dieses Berichts empfohlenen Texte um. Ersetze die vier `WizardForm.
> StatusLabel.Caption` –Zuweisungen in `PrepareToInstall` durch die neuen
> Formulierungen; erhalte die Aufrufe von `StatusLabel.Update` und `WizardForm.Update`
> an den bestehenden Stellen. Setze den Erläuterungstext als statischen Label-Text
> auf der Vorbereitungsseite, entweder auf einem `WizardForm.PreparingLabel` oder,
> falls dieses auf der eingesetzten Inno-Version / `WizardStyle=modern` nicht
> sichtbar ist, als zusätzliches `TNewStaticText` auf der Seite. Ändere
> keine Logik, keinen Workflow, kein Fehlerhandling und keinen Event- Hook.
> Berühre keines der in `94618ff1` gesicherten Fixbereiche (Datenbankwahl,
> `MANIFEST_DB_PATH=:memory:`, SEPA-Export, Nuitka-Importreihenfolge,
> Secrets-/Lizenzschutz, Nuitka-ssPostInstall- Prüfung). Führe nach der
> Umsetzung gezielte Sichtbarkeitstests auf unterstützten Windows-Versionen,
> einen normalen und Nuitka-Installer-Build sowie Erstinstallation und Upgrade
> durch. Keine instrumentierte Messung, kein Marquee, kein eigenes Fenster.

### 13.8 Zusammenfassung

| Frage | Antwort |
|---|---|
| Welche vorhandenen Statusmeldungen genutzt? | Die vier Captions in `PrepareToInstall` plus das `PreparingLabel` der Vorbereitungsseite. |
| Welche Texte aktuell? | Siehe 13.1. |
| Wo erweiterbar? | Captions präzisiern; einen statischen Erläuterungstext ergänzen. |
| Geringste Komplexität? | Nur Texte ändern – keine neue Inno-Komponente außer einem statischen Label. |
| Stärkste Reduktion von Unsicherheit? | Der erklärende Rahmen (13.3) informiert über die Normalität der Wartezeit und das laufende Setup. |
| Logo besser nutzen? | Vorhandenes Kopf-Logo beibehalten; kein zweites Logo auf der Vorbereitungsseite. |
| Ausreichend ohne neue visuelle Komponenten? | Ja – Text allein verbessert Verständnis und Erwartungshaltung des Benutzers. |
| Geringster Wartungsaufwand? | Die Textkonstanten sind einfach zu pflegen und benötigen keine Architekturänderung. |
| Optik unverändert? | Ja – nur vorhandene Label- Captions und ein statischer Beschreibungstext. |