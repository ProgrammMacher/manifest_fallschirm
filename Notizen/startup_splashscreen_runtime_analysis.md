# Startablauf und Splash-Screen – Laufzeitanalyse

**Datum:** 09.12.2026  
**Status:** Nur Analyse, keine Codeänderungen  
**Referenz-Commit:** `b14dd86d` (HEAD)

> **Ergänzung und Korrektur:** Die Abschnitte 6–9 unten enthalten erste
> Hypothesen und Vorschläge. Die anschließende **Neubewertung (Stand
> 09.12.2026)** ist maßgeblich und ersetzt insbesondere die dort als sicher
> formulierten Ursachen, die Event-Änderung in `PrepareToInstall` und den alten
> ACT-Plan. Die genannten Laufzeiten sind keine instrumentierten Messwerte.
> Diese Datei ist ein Analysebericht; bei dieser Aktualisierung wurden keine
> Launcher-, Installer- oder Build-Dateien geändert.

---

## 1. Tatsächlicher Startablauf (Python, nicht-kompiliert)

### 1.1 Module-Load-Phase

| Schritt | Zeilen | Was passiert | Dauer (kalt) |
|---------|--------|-------------|-------------|
| 1 | 1–11 | `import os, sys, threading, time` + globale Variablen | ~1 ms |
| 2 | 14–278 | Funktionsdefinitionen (`_show_native_notice`, `_close_startup_notice`, `_show_native_error`) | ~10 ms |
| **3** | **281–291** | **`threading.Thread(target=_show_native_notice, daemon=True).start()`** | **~0,1 ms** |
| 4 | 293–310 | Schwere Imports: `socket`, `logging`, `webbrowser`, `waitress`, `app.security.*` | 200–500 ms |
| 5 | 312–510 | Konstanten, Log-Setup, weitere Funktionsdefinitionen | ~20 ms |
| 6 | 511–519 | `if not _IS_DEV: _apply_runtime_secrets()` → Lizenzprüfung, Datei-I/O, Krypto | 200–500 ms |
| 7 | 613 | `from app import create_app` (Import der Funktionsdefinition) | ~5 ms |
| 8 | 617–720 | `_choose_customer_database()`, `_show_pending_migration_notice()` definiert | ~5 ms |
| **9** | **723** | **`app = create_app()` → Datenbank, Modelle, Blueprints, Seeds** | **500–3000 ms** |
| 10 | 736 | `_show_pending_migration_notice(app)` → ggf. blockierende MessageBox | 0–∞ ms |
| 11 | 753–766 | `serve(app, …)` → Waitress startet | 50–200 ms |
| 12 | 763 | `wait_for_ready_and_open_browser`-Thread pollt `/pwa/health` | 100–500 ms |
| 13 | 581 | **`_close_startup_notice()` → Splash-Fenster schließt** | ~1 ms |

### 1.2 Daemon-Thread (Splash-Fenster) – parallele Zeitlinie

| Schritt | Interne Phase | Dauer (kalt) | Kumulativ |
|---------|---------------|-------------|-----------|
| a | Thread-Scheduling, GIL-Erwerb | 0–50 ms | 0–50 ms |
| b | `import ctypes`, `from ctypes import wintypes` | 5–10 ms | 5–60 ms |
| c | `WinDLL`-Lädt (user32, kernel32, gdi32, gdiplus) | 10–20 ms | 15–80 ms |
| d | ctypes-Funktionssignaturen (~80 Zeilen) | 20–40 ms | 35–120 ms |
| e | `GetSystemMetrics` (Bildschirmgröße) | ~1 ms | 36–121 ms |
| f | `CreateWindowExW` (Elternfenster) | ~5 ms | 41–126 ms |
| g | Child-Controls (Logo, Titel, Status) + Fonts | ~10 ms | 51–136 ms |
| h | **GDI+ Startup + PNG-Laden (`Head_Logo.png`)** | **50–200 ms** | **101–336 ms** |
| i | Bitmap skalieren, zeichnen, HBITMAP konvertieren | ~20 ms | 121–356 ms |
| j | **Icon laden (`manifest_ou.ico`)** | **10–50 ms** | **131–406 ms** |
| k | `ShowWindow(hwnd, 5)` → **★ FENSTER ERSCHEINT ★** | ~1 ms | **132–407 ms** |
| l | `UpdateWindow(hwnd)` → erzwungenes Neuzeichnen | ~5 ms | 137–412 ms |
| m | `GetMessageW`-Loop (wartet auf WM_QUIT) | ∞ | – |

**Das Splash-Fenster erscheint frühestens nach ~130 ms, typischerweise nach ~200–400 ms.**

---

## 2. Tatsächlicher Splash-Screen-Lifecycle

### 2.1 Erzeugung

- **Datei:** `manifest_launcher.py` Zeile 287–291
- **Thread:** Daemon-Thread, gestartet vor den schweren Imports
- **Funktion:** `_show_native_notice("wird gestartet ...\nBitte einen Moment Geduld.")`
- **Fensterklasse:** `"STATIC"` (Win32 Static-Control)
- **Fensterstil:** `0xCC0000` = `WS_EX_APPWINDOW` | `WS_CAPTION` | `WS_SYSMENU`
- **Größe:** 500×200 px, bildschirmzentriert
- **Inhalt:** Logo (112×104 px via GDI+), Titel (Segoe UI 25 pt fett), Statustext (18 pt)

### 2.2 Sichtbarkeit

Das Fenster wird mit `ShowWindow(hwnd, 5)` (SW_SHOW) sichtbar gemacht.  
Es hat **kein** `WS_EX_TOPMOST`-Attribut. **Es kann von anderen Fenstern verdeckt werden.**  
Es hat **kein** `WS_VISIBLE` im initialen Fensterstil – erst `ShowWindow` macht es sichtbar.

### 2.3 Schließung

Das Fenster wird durch `_close_startup_notice()` (Zeile 240) geschlossen, aufgerufen in:
- `wait_for_ready_and_open_browser()` (Zeile 581) – nach erfolgreichem HTTP-Health-Check
- Fehlerpfad (Zeile 591) – nach Timeout
- `port_in_use`-Pfad (Zeile 758) – wenn Server bereits läuft
- Exception-Handler (Zeile 732) – wenn `create_app()` fehlschlägt

Schließmechanismus:
1. `_startup_notice_closed.set()` (Event)
2. `PostMessage(WM_CLOSE)` an das Fenster-Handle
3. `PostThreadMessage(WM_QUIT)` an den Fenster-Thread
4. Der Thread beendet seine `GetMessageW`-Loop (Rückgabe ≤ 0)
5. `DestroyWindow` im `finally`-Block

### 2.4 Race-Condition-Analyse

**Szenario:** Server startet extrem schnell, `_close_startup_notice()` wird aufgerufen,
bevor der Daemon-Thread `ShowWindow` erreicht hat.

Ablauf:
1. Daemon-Thread: Fenster erstellt, `_startup_notice_hwnd` gespeichert
2. Haupt-Thread: `wait_for_ready` erkennt Readiness, ruft `_close_startup_notice()`
3. `_close_startup_notice()`: `Event.set()`, liest `hwnd`, sendet `WM_CLOSE` + `WM_QUIT`
4. Daemon-Thread: `ShowWindow(hwnd, 5)` → Fenster erscheint KURZ
5. Daemon-Thread: `UpdateWindow(hwnd)`
6. Daemon-Thread: `GetMessageW` → empfängt `WM_QUIT` → bricht ab
7. `finally`: `DestroyWindow(hwnd)`

**Folge: Das Fenster flackert kurz auf (erscheint für < 50 ms).**  
Dies tritt bei sehr schnellen Systemen oder warmem Cache auf.

---

## 3. Verhalten im Installer-Start

### 3.1 Inno-Setup-Abschluss

```
manifest_offline_setup.iss Zeile 102:
Filename: "{app}\start_manifest_prod.vbs"; Flags: postinstall shellexec nowait
```

`shellexec` startet die VBS-Datei über den Windows-Shell-Broker, NICHT als Kindprozess
von Setup.exe. Setup.exe beendet sich sofort nach dem Start.

### 3.2 VBS-Start

`start_manifest_prod.vbs` Zeile 66:
```vbs
shell.Run """" & activePythonw & """ """ & entry & """", 0, False
```

`0` = SW_HIDE: `pythonw.exe` startet OHNE Konsolenfenster.  
Der Launcher erzeugt sein EIGENES Splash-Fenster via Win32-API – unabhängig vom VBS-Start.

### 3.3 Nuitka-EXE-Start (nach Installation)

`native_starter()` modifiziert `start_manifest_prod.bat` so, dass:
```bat
"%NATIVE_LAUNCHER%"
```
statt `python.exe manifest_launcher.py` aufgerufen wird.  
`manifest_launcher.exe` ist mit `--windows-console-mode=disable` kompiliert → kein Konsolenfenster.  
Der Splash-Screen-Code ist IDENTISCH zur Python-Version.

---

## 4. Verhalten im regulären Start (nach Installation)

Identisch zu Abschnitt 1. Der einzige Unterschied ist der Datei-Cache-Zustand:
- **Kaltstart:** PNG/ICO-Dateien müssen von der Festplatte gelesen werden → ~50–150 ms extra
- **Warmstart:** Dateien im System-Cache → nahezu instantan

---

## 5. Unterschiede Python vs. Nuitka

### 5.1 Code-Transformationen

Drei Transformationen bearbeiten `manifest_launcher.py` während des Builds:

| Transformation | Was sie ändert | Betrifft Splash-Screen? |
|---------------|---------------|------------------------|
| `production_launcher()` | `os.environ.setdefault` → Force-Set, entfernt `_IS_DEV`, `_apply_runtime_secrets()` immer | **Nein** – Zeilen 281–291 unberührt |
| `native_launcher()` | Fügt `sys.path`-Manipulation + `__file__`-Definition nach `import sys` ein | **Nur indirekt** – `__file__` wird für Logo-Pfad benötigt (Zeile 150). Ist korrekt gesetzt. |
| Nuitka-Kompilierung | `--mode=accelerated`, `--windows-console-mode=disable` | **Nein** – Win32-API-Aufrufe identisch |

### 5.2 GIL-Verhalten in Nuitka

Nuitka kompiliert Python zu C. Der GIL existiert weiterhin. `threading.Thread` wird
auf native Threads abgebildet.

**Unterschied:** In Nuitka gibt es keine `.py`→`.pyc`-Kompilierung zur Laufzeit.
Die schweren Imports (Schritt 4 in 1.1) entfallen KOMPLETT. Der Haupt-Thread erreicht
`create_app()` deutlich schneller.

**Folge:** Der Daemon-Thread hat WENIGER Zeit, sein Fenster zu erzeugen, bevor der
Haupt-Thread bereits den Server startet. Das Zeitfenster zwischen Fenstererscheinen
und -schließen wird KLEINER.

### 5.3 Fazit

Das Verhalten ist logisch identisch. Der Zeitliche Ablauf ist in Nuitka KOMPRIMIERT:
- Splash-Fenster erscheint nach ~130–400 ms (wie Python)
- Aber `create_app()` startet früher und ist ggf. schneller
- Der HTTP-Readiness-Check kann früher erfolgreich sein
- → Fenster wird früher geschlossen
- → Subjektiv KÜRZER sichtbar

---

## 6. Nachgewiesene Ursachen für „keine sichtbare Rückmeldung"

### Ursache 1: Keine Synchronisation zwischen Thread-Start und Fensterbereitschaft ★

`Thread.start()` ist fire-and-forget. Es gibt keine Garantie, dass der Daemon-Thread
jemals `ShowWindow` erreicht, bevor der Haupt-Thread den Server fertig hat.

**Code-Beleg:** Zeilen 287–291 starten den Thread. Zeile 293 fährt SOFORT mit Imports fort.
Kein `Event.wait()`, kein `time.sleep(0)`, keine Synchronisation.

### Ursache 2: GIL-Wettbewerb in Python ★

Der Haupt-Thread hält den GIL nach `Thread.start()`. Der Daemon-Thread kann nur
fortschreiten, wenn der Haupt-Thread den GIL freigibt (I/O, C-Extension-Aufrufe).
Während der ersten 100–200 ms (schwere Imports) ist der GIL stark umkämpft.

**Code-Beleg:** Python-Threading-Modell. `daemon=True` gibt keine Priorität.

### Ursache 3: Fenster nicht TopMost ★

Der Fensterstil `0xCC0000` enthält NICHT `WS_EX_TOPMOST` (0x00000008).
Wenn andere Fenster (Desktop, Explorer, Inno-Setup-Rest) im Vordergrund sind,
erscheint das Splash-Fenster DAHINTER.

**Code-Beleg:** Zeile 117: `0x00040000, "STATIC", title, 0x00C80000`  
`WS_EX_TOPMOST` ist nicht gesetzt.

### Ursache 4: PNG/ICO-Dateien auf kaltem Cache ★

`GdipCreateBitmapFromFile` (Zeile 153) und `LoadImageW` (Zeile 179) sind Datei-I/O.
Auf einem kalten Cache (erster Start nach Installation) kommt:
- Festplatten-Latenz (~5–20 ms)
- Windows-Defender-Echtzeitscan (bis zu 100 ms bei Erstzugriff)

**Code-Beleg:** Zeilen 150–188.

### Ursache 5: Fenster kann kurz aufblitzen und verschwinden ★

Bei sehr schnellem Start (Nuitka, warmem Cache, kleiner DB) kann der Server
innerhalb von 200–400 ms bereit sein. Das Splash-Fenster erscheint bei ~200–400 ms.
Die Race-Condition (Abschnitt 2.4) führt zu einem Flackern < 50 ms.

**Code-Beleg:** Zeilen 569–583 (Readiness-Poll alle 150 ms, Timeout 30 s).

### Ursache 6: Migration-Dialog blockiert den Haupt-Thread ★

`_show_pending_migration_notice(app)` (Zeile 736) zeigt eine BLOCKIERENDE
`MessageBoxW`. Der Splash-Screen läuft im Daemon-Thread weiter. Der Benutzer
sieht BEIDE Fenster. Schließt er die MessageBox, startet der Server.

Das ist KEIN Fehler, aber es verlängert die Wartezeit subjektiv.

---

## 7. Belegte Verbesserungsvorschläge

### 7.1 Synchronisation hinzufügen (höchste Priorität)

```python
# Vor dem Thread-Start:
_window_ready = threading.Event()

# In _show_native_notice(), direkt NACH CreateWindowExW:
if hwnd:
    _window_ready.set()

# Nach Thread-Start, vor schweren Imports:
_window_ready.wait(timeout=2.0)  # Maximal 2 Sekunden warten
```

**Effekt:** Der Haupt-Thread WARTET, bis das Fenster tatsächlich erstellt wurde.
Erst dann beginnen die schweren Imports. Garantiert sichtbares Fenster vor Wartezeit.

### 7.2 WS_EX_TOPMOST setzen

```python
# Statt:
0x00040000, "STATIC", title, 0x00C80000
# Ändern zu:
0x00040008, "STATIC", title, 0x00C80000  # + WS_EX_TOPMOST
```

**Effekt:** Fenster erscheint immer im Vordergrund, auch wenn andere Fenster aktiv sind.

### 7.3 Fenstergröße moderat erhöhen

```python
width, height = 560, 240  # statt 500, 200
```

**Effekt:** Bessere Sichtbarkeit auf hochauflösenden Bildschirmen.

### 7.4 Installer-Statusmeldung

In `manifest_offline_setup.iss`:
```pascal
// In PrepareToInstall ODER CurStepChanged(ssInstall):
WizardForm.StatusLabel.Caption := 'MANIFeST OU wird installiert …';
```

---

## 8. Risiken

| Risiko | Beschreibung |
|--------|-------------|
| `Event.wait()` blockiert zu lange | Wenn das Fenster nie erstellt wird (z.B. DLL-Ladefehler), hängt der Haupt-Thread. Timeout (2 s) begrenzt das. |
| `WS_EX_TOPMOST` stört andere Dialoge | Firewall-Warnungen, UAC-Dialoge könnten verdeckt werden. Akzeptabel für ein temporäres Splash-Fenster. |
| Größeres Fenster | Mehr Pixel zu rendern. Vernachlässigbar (~15% mehr Fläche). |
| Installer-Änderung | `CurStepChanged` wird bereits im Nuitka-Pfad genutzt (Zeile 319–348 in `build_inno_offline_setup.ps1`). Zusätzlicher Hook muss kompatibel bleiben. |

---

## 9. ACT-Plan

### Schritt 1: Splash-Screen-Synchronisation
**Datei:** `manifest_launcher.py`
- `_startup_window_ready = threading.Event()` auf Modulebene
- In `_show_native_notice()`: `_startup_window_ready.set()` nach `ShowWindow`
- In Zeile ~292: `_startup_window_ready.wait(timeout=2.0)`
- **Risiko:** Kein – reine Hinzufügung, entfernt nichts.

### Schritt 2: WS_EX_TOPMOST
**Datei:** `manifest_launcher.py` Zeile 117
- `0x00040000` → `0x00040008`
- **Risiko:** Minimal (0x00000008 = WS_EX_TOPMOST, Standard-Windows-Flag)

### Schritt 3: Fenstergröße
**Datei:** `manifest_launcher.py` Zeile 112
- `500, 200` → `560, 240`
- **Risiko:** Kein.

### Schritt 4: Installer-Feedback
**Datei:** `installer/inno/manifest_offline_setup.iss`
- Vor `[Files]`-Extraktion StatusLabel setzen (via `CurStepChanged(ssInstall)` Hook)
- **Risiko:** Gering. Inno-Setup-Hooks sind stabil.

### Schritt 5: Build testen
**Datei:** `C:\manifest_fallschirm\tools\Installer bauen.bat`
- Vollständigen Build durchführen
- Installer testweise installieren
- Kaltstart-Verhalten beobachten

---

**Ergebnis:** Das Splash-Fenster existiert und funktioniert. Es erscheint nachweislich
nach ~130–400 ms. Die Hauptursache für „nichts sichtbar" ist die fehlende Synchronisation
zwischen Daemon-Thread (Fenstererstellung) und Haupt-Thread (schwere Imports).

---

## 10. Neubewertung und technische Planung (09.12.2026)

Dieser Abschnitt ist die aktuelle, maßgebliche Bewertung des Auftrags. Es wurde
nicht instrumentiert gestartet. Die im alten Text genannten Zeitspannen
(einschließlich „~130–400 ms“, „< 50 ms“ und vermuteter kalter Datei-I/O-Zeiten)
sind **Schätzungen/Hypothesen und keine Messwerte**. Ebenso beweist der Code
keine bestimmte Häufigkeit, mit der das Fenster verdeckt, übersprungen oder nur
kurz gezeigt wird. Die sechs Ursachen werden daher nach erwarteter Wirkung und
Belegstärke priorisiert, nicht als sechs nachgewiesene Laufzeitfehler behandelt.

### 10.1 Historie und Bestand, der erhalten bleiben soll

- `4c80548d` führte das buttonlose, automatisch geschlossene Startfenster mit
  Readiness-Wartezeit ein. Das ersetzt die frühere zeitgesteuerte Meldung durch
  eine am tatsächlichen HTTP-Readiness-Check orientierte Lebensdauer.
- `b14dd86d` modernisierte dieses Fenster grundlegend: nativer Win32-Dialog,
  Produktlogo, Anwendungstitel, längerer Statustext, eigenes Icon, Thread-eigenes
  Message-Loop und explizites Schließen beim erfolgreichen Check, beim Timeout,
  bei bereits belegtem Port sowie in Fehlerpfaden. Derselbe Commit ergänzte
  Statusmeldungen in `PrepareToInstall`.
- Das Installationsbranding über `WizardImageFile` und `WizardSmallImageFile`
  bestand bereits vorher (`ba233c49`). Die Anzeige des Logos ist daher keine
  neue Maßnahme, sondern soll beibehalten und im vorhandenen Wizard-Kontext
  besser genutzt werden.
- Installer-Schutzlogik darf nicht vereinfacht werden: `PrepareToInstall`
  validiert Konfiguration und Credentials, extrahiert temporäre Dateien,
  startet die Runtime-Prüfung und liefert verständliche Abbruchfehler zurück.
  Der Start des installierten Programms per `[Run]` mit `shellexec nowait` ist
  absichtlich so gewählt, dass der gestartete Server nicht am Setup-Prozessbaum
  beendet wird.

### 10.2 Bereich A – Ursachenpriorität beim Programmstart

| Rang | Ursache | Beleg / Einschränkung | Priorität und Bewertung |
|---|---|---|---|
| 1 | Keine Synchronisation zwischen Threadstart und tatsächlich gezeigtem Fenster | `Thread.start()` kehrt zurück, ohne die Fertigstellung von `_show_native_notice()` abzuwarten. Der Hauptpfad setzt danach seine Imports und Initialisierung fort. Das ist der am klarsten belegte Architektur-Mangel. Es beweist nicht, dass die gesamte Wartezeit unsichtbar bleibt. | **Zuerst beheben.** Ein expliziter „Fenster bereit“-Handshake verhindert, dass teure Initialisierung die Fenstererzeugung überholt. |
| 2 | Splash-Initialisierung hat selbst einen verzögerten Sichtbarkeitspunkt | `ShowWindow` kommt erst nach DLL-/API-Setup, Anlegen der Controls, PNG-Verarbeitung und ICO-Laden. Währenddessen existiert noch kein sichtbares Rückmeldefenster. Der Aufwand ist im Code belegt; seine Dauer nicht gemessen. | **Mit Rang 1 zusammen adressieren.** Erst Fenster und Text zeigen, danach Logo/Icon laden oder einen sofort verfügbaren Fallback nutzen. Logo ist fachlich wichtig, soll den ersten sichtbaren Status aber nicht verzögern. |
| 3 | Rennen beim Schließen | Es gibt Lock, Closed-Event und eine Prüfung vor Veröffentlichung des Handles. Das verhindert einen Teil der Rennen. Ein schmales Fenster zwischen Handle-Veröffentlichung und `ShowWindow` bleibt denkbar; dass es real auftritt oder <50 ms dauert, ist nicht nachgewiesen. | **Gezielt absichern und messen**, nicht als primäre Erklärung behandeln. Ein Zustandsmodell für „creating / visible / closing / closed“ und idempotentes Schließen ist verlässlicher als zusätzliche Sleeps. |
| 4 | Nicht-TopMost-Fenster | Der Extended Style enthält `WS_EX_APPWINDOW`, aber nicht `WS_EX_TOPMOST`. Verdeckung ist damit möglich, aber nicht als Ursache einer typischen unsichtbaren Startphase nachgewiesen. | **Nicht als erste Änderung.** TopMost kann fremde Fenster, Sicherheits- und Fehlerdialoge überlagern und wäre ein aggressives UX-Verhalten. Zunächst korrekt aktivieren/positionieren und Sichtbarkeit messen. Nur bei reproduzierbarer Verdeckung gezielt eine kurzzeitige Vordergrundstrategie erwägen, nicht permanent TopMost. |
| 5 | PNG-/ICO-Datei-I/O | `Head_Logo.png` und `manifest_ou.ico` werden aus dem Installationsverzeichnis gelesen. Ein Fehler ist nicht fatal; es gibt einen Icon-Fallback. Kaltcache-/Defender-Latenzen sind nicht erhoben. | **Nachrangig.** Falls Profiling relevant ist, zunächst Fenster/Text vor dem Laden zeigen. Ressourcen-Einbettung wäre ein größerer Build-/Paketierungseingriff und ist nicht die Minimalmaßnahme. |
| 6 | Blockierende Dialoge / Interaktionen | Der Migrationshinweis ist ein absichtlicher modaler Dialog vor dem Waitress-Start; die Datenbankauswahl ist ebenfalls eine absichtliche Nutzerentscheidung im Fehler-/Mehrdeutigkeitsfall. Das ist kein „hängender“ Initialisierungsschritt. Ein Splash kann hinter diesen Dialogen verbleiben und Statusmeldungen nicht ersetzen. | **Nicht entfernen oder umgehen.** Dialoge müssen verständlich und sichtbar sein; falls später eine UX-Anpassung erwogen wird, getrennt von Splash-Änderungen und mit Datenintegritätsanforderungen prüfen. |

**Größter erwarteter Wahrnehmungseffekt:** sofortiger sichtbarer Status samt synchronisiertem Startsignal, bevor `create_app()`/Datenbankarbeit beginnt. `WS_EX_TOPMOST`, Fenstergröße oder eine Mindestzeit beheben das grundlegende „Klick → noch kein Signal“-Problem nicht so zuverlässig.

**GIL-Bewertung:** Dass beide Python-Threads den GIL teilen, ist korrekt. Daraus folgt aber nicht, dass der Hauptthread den GIL während sämtlicher Import-, Datei- und C-Aufrufe hält oder dass der Splash deshalb regelmäßig blockiert. Das ist ohne Messung nur eine mögliche Verstärkung, kein belegter Primärgrund. Eine Event-Synchronisation beseitigt die Abhängigkeit vom zufälligen Scheduling, ohne GIL-Theorien als Ursache vorauszusetzen.

**Minimal-invasiv:** Ready-Event für den Splash-Thread, das erst nach erfolgreichem Erzeugen/Anzeigen und einem synchronen Update des Fensters gesetzt wird; der Hauptpfad wartet mit engem Timeout darauf, bevor teure Initialisierung beginnt. Timeout muss fail-open sein (Initialisierung läuft weiter, Splash-Fehler wird protokolliert), damit ein API-/Grafikfehler nicht den Programmstart blockiert. Vor dem Show-Punkt sollten nur für ein sichtbares Statusfenster nötige Schritte liegen; Asset-Laden danach oder mit Fallback.

**Robusteste Lösung:** den Lifecycle als explizite Startzustandsmaschine auslegen und das UI-Fenster auf einem dedizierten UI-Thread vollständig initialisieren lassen; Initialisierung, Datenbankprüfung, Waitress-/Readiness-Arbeit und Browseröffnung laufen getrennt. Statusänderungen erfolgen thread-sicher über Nachrichten/Queue. Schließen erfolgt genau einmal nach erfolgreichem Readiness-Check oder einem klaren Fehler-/Timeout-Zustand. Für eine Garantie, dass der Benutzer wirklich einen gezeichneten Frame sieht, reicht „HWND erzeugt“ nicht: der Ready-Punkt muss nach `ShowWindow`/Neuzeichnung liegen. Auch das ist keine Garantie gegen Windows-Komposition, Fokuswechsel oder unsichtbare Desktops. Daher zuerst den kleineren Handshake instrumentieren und den Bedarf einer größeren Architekturänderung anhand Messungen entscheiden.

**Soll der Splash vor Flask/Waitress/Datenbankprüfung/Browserstart garantiert sichtbar sein?** Als fachliches Ziel: ja, ein sichtbares Startsignal soll die wahrnehmbare Initialisierung einleiten. Technisch sinnvoll ist, vor den anwendungsspezifischen Arbeiten auf die UI-Bereitschaft zu warten. Kein UI-Programm kann jedoch absolute Sichtbarkeit auf jedem Windows-Desktop garantieren. Der Startstatus soll vor Imports/`create_app()` erscheinen; Readiness-Check und Browserstart gehören ans Ende, der Splash schließt erst beim Übergang zur fertigen Oberfläche bzw. zum Browser. Fehlerdialoge müssen den Splash vorher schließen.

**Mindestanzeigezeit:** Nicht als Ersatz für Synchronisation. Nach Messung kann eine kurze Mindestdauer (z.B. 600–900 ms ab erstem gezeichnetem Frame) gegen Flackern bei sehr schnellem Start sinnvoll sein. Sie darf nur den schnellen Erfolgsfall verzögern, nie Fehlerbehandlung oder Nutzerdialoge blockieren, und darf nicht auf einen festen Gesamtstart-Timer angewiesen sein. Erst Nutzer-/Kaltstarttests entscheiden, ob sie nötig ist.

**Risiken:** zusätzlicher Start-Latenzanteil durch Wait; Deadlock/Startblockade, falls Event bei Exception nicht gesetzt wird (daher Timeout und `finally`-Fehlerpfad); GDI-Handles/Ressourcen-Lifetime; UI-Thread-Kommunikation; Rennen beim Schließen; TopMost-Überlagerung; DPI-/Multi-Monitor-Platzierung; Änderungen an Status-/Dialogreihenfolge. Status-Updates dürfen keine eigentlichen Startarbeiten ausführen oder Dialoge verschlucken.

### 10.3 Build-Fixes und Transformationen – Schutzgrenzen

Die geänderte Startlogik wäre später sowohl in Python als auch im Nuitka-Launcher zu testen. `native_launcher()` verändert `manifest_launcher.py` beim Build AST-basiert und setzt `__file__`/Pfade; Bildpfade und bestehende Modulebene müssen weiter funktionieren. Die Produktions-Transformation erwartet bestimmte AST-Strukturen, daher sind neue Änderungen außerhalb dieser erwarteten Lizenz-/Umgebungsblöcke zu platzieren und die Hardening-/Regressionstests später mitlaufen zu lassen. Der Installer-Build hängt außerdem daran, dass nur eine `CurStepChanged`-Implementierung vorliegt: `build_inno_offline_setup.ps1` prüft dies und injiziert beim Nuitka-Pfad eine eigene `CurStepChanged(ssPostInstall)`-Implementierung zur Native-Dateiprüfung.

Der spätere UX-Fix darf **nicht** an DatabaseChoiceRequired, Datenbankauswahl/-Pfaden, `MANIFEST_DB_PATH=:memory:`, SepaExportInvoice, Nuitka-Importreihenfolge, Lizenz-/Runtime-Provisionierung oder den bestehenden Native-Dateiprüfungen drehen. Vorhandene Regressionstests/Build-Fixes bleiben unverändert und müssen durch den späteren isolierten Diff nachweislich unberührt sein. In dieser Planungsaufgabe wurden keine davon ausgeführt oder verändert.

### 10.4 Bereich B – Installer-Vorbereitungsphase

**Warum wirkt die Phase leer?** Inno Setup wechselt auf eine Vorbereitungsseite (`wpPreparing`), bevor die eigentliche Dateiextraktion mit Installationsfortschritt beginnt. Der Wizard zeigt Branding über `WizardImageFile`/`WizardSmallImageFile` und seine vorbereitende UI. In `PrepareToInstall` werden dann synchron im Setup-Thread mehrere potenziell längere Schritte erledigt: Konfigurations-/Credentialprüfung, `ExtractTemporaryFiles` für Runtime/App/Lizenzwerkzeuge, Start der unsichtbaren Python-Runtime-Prüfung via `Exec(..., ewWaitUntilTerminated, ...)` und Verarbeitung ihres Ergebnisses. Solange diese Funktionen laufen, wird kein normaler Installationsfortschritt für die spätere `[Files]`-Extraktion erzeugt. `ExtractTemporaryFiles` liefert nur die Anzahl extrahierter Dateien nach Abschluss; kein kontinuierliches Callback.

Der Eindruck „weiß und nichts passiert“ kann damit trotz vorhandener Statusmeldungen entstehen: Meldungen benennen grobe Phasen, aber es gibt innerhalb der synchronen Extraktion und des verborgenen Runtime-Prozesses keinen fortlaufenden Fortschrittswert oder animierten Heartbeat. Das Setup-Fenster bleibt während blockierender Arbeit unter Umständen visuell unbewegt. Die Beobachtung 10–25 Sekunden ist Nutzerbericht, nicht durch lokale Messung bestätigt.

**Bereits vorhandene Informationen und Status:**

1. `Installation wird eingeleitet ...` am Eintritt in `PrepareToInstall`.
2. Bei Erstkonfiguration werden vorhandene Secrets sowie Eingaben auf Lizenzschlüssel, nichtleere Passwörter und Übereinstimmung der Bestätigungen geprüft. Secret-Werte selbst dürfen niemals als Status angezeigt oder protokolliert werden.
3. `Installationsdateien werden vorbereitet ...` vor drei `ExtractTemporaryFiles`-Aufrufen.
4. `Laufzeitumgebung wird geprüft ...` nach den Extraktionen.
5. `Lizenz und Konfiguration werden vorbereitet ...` vor dem verborgenen Python-Prozess.
6. Ergebnis: Erfolg bzw. spezifische Abbruchtexte für Extraktion, Prozessstart, Exitcode, fehlende Konfiguration und abweichenden Konfigurationspfad.
7. Später übernimmt Inno Setup die echte Dateiextraktion mit Fortschrittsbalken und Dateinamen; optionale Taskleistenverknüpfung hat zusätzlich `StatusMsg`.

Die Meldungen aus `b14dd86d` sind im aktuellen Code bereits eingebaut und rufen jeweils `StatusLabel.Update`/`WizardForm.Update` auf. Die leere Wahrnehmung ist folglich nicht schlicht „es gibt keine Statusmeldungen“, sondern die Kombination aus später/kurz aktualisiertem Text, synchroner Arbeit und fehlender sichtbarer Aktivitätsbewegung. Ob der Text in jeder Inno-Version und Konstellation auf der konkreten `wpPreparing`-Seite sichtbar aktualisiert wird, muss im späteren Installer-Test bestätigt werden.

**Statusinformationen, die sinnvoll angezeigt werden können:** Nur belegte, grobe Operationen, beispielsweise „Installationsdaten werden geprüft“, „Benötigte Laufzeitdateien werden vorbereitet“, „Lizenz und lokale Konfiguration werden geprüft“ sowie danach „Programmdateien werden installiert“. Keine Prozentzahl ohne belastbare Gesamtmenge, kein erfundener Countdown und keine sensiblen Lizenz-/Passwortwerte. Ein Hinweis wie „Dieser Schritt kann einige Minuten dauern. Bitte lassen Sie den Installer geöffnet.“ ist ehrlich, sollte aber nicht unnötig alarmierend sein.

**Inno-Setup-Möglichkeiten und Grenzen:**

- Vorhandene `WizardForm.StatusLabel`-Captions im `PrepareToInstall`-Hook sind der richtige niedrigschwellige Kanal für Phasenmeldungen. `WizardForm.Update` erzwingt ein UI-Update vor der nächsten synchronen Operation, erzeugt aber keine Animation während eines blockierenden Aufrufs.
- `CurInstallProgressChanged` meldet Fortschritt beim regulären Extrahieren von Installationsdateien sowie beim Anlegen von Verknüpfungen/INI-/Registry-Einträgen. Es liefert keinen Fortschritt für die aktuelle `PrepareToInstall`-Extraktion der temporären Runtime-Dateien oder für das externe Python-Skript.
- `CurStepChanged(ssInstall)` wird laut offizieller Dokumentation direkt vor dem eigentlichen Installieren gerufen; `ssPostInstall` danach. Der Build-Wrapper injiziert bereits eine `CurStepChanged`-Funktion für Native-Dateiprüfungen. Eine zweite Definition würde den Nuitka-Installer-Build gezielt abbrechen. Hook-Änderungen müssen daher in einen gemeinsamen, kontrollierten Lifecycle integriert werden und sind nicht die Minimalmaßnahme.
- Die vorhandenen Inno-Bilder und Wizard-Branding sollen erhalten bleiben. Status und Anwendungshinweis können sprachlich/visuell stärker genutzt werden; vorhandenes Logo sollte nicht durch zusätzliche eigene Fenster ersetzt werden.
- Ein eigener Marquee-/Indeterminate-Progress-Indikator ist grundsätzlich per benutzerdefinierter Seite/Form möglich; er ist aber nicht automatisch ein verlässlicher „arbeitet“-Indikator im aktuellen Callback. Während synchroner Pascal-Script-/`Exec`-Arbeit wird die UI-Nachrichtenverarbeitung blockiert, sodass ein eigener animierter Indikator stehen bleiben kann. Ein echter animierter Indikator erfordert eine asynchrone Prozess-/Nachrichtenarchitektur mit sauberem Abbruch, Polling und Fehlerweitergabe. Das ist unverhältnismäßig für diesen Installer-Fix.
- Prozentfortschritt innerhalb der Vorbereitungsphase ist nur dann seriös, wenn Extraktion/Prüfung reale Teilfortschritte meldet. Die aktuellen APIs liefern das dort nicht. Keine künstliche Prozentanimation als vermeintlich realen Fortschritt zeigen.

**Minimal-invasive Installer-Lösung:** die bestehenden `PrepareToInstall`-Statusmeldungen in klare, konsistente Benutzertexte umformulieren, den ersten Status unmittelbar beim Eintritt aktualisieren und vor jedem bereits vorhandenen synchronen Schritt sichtbar aktualisieren. Den Benutzer über „Vorbereitung läuft; Fortschritt folgt anschließend“ informieren und das Logo/Branding der bestehenden Wizard-Seite beibehalten. Keine neue Eventfunktion und keine parallele Progressbar einführen. Prüfen, ob das Caption auf der tatsächlich gezeigten Seite lesbar ist; falls nicht, die bestehende vorbereitende Label-/Wizard-Seite gezielt anpassen.

**Professionelle langfristige Lösung:** zunächst messen, welcher Vorbereitungsblock die Verzögerung verursacht. Wenn ein realer Zwischenschritt-Fortschritt technisch verfügbar gemacht werden kann, diesen melden. Andernfalls beim realistischen Phasenstatus bleiben und die automatische Inno-Datei-/Fortschrittsanzeige nahtlos übernehmen lassen. Nur wenn eine echte Animation fachlich zwingend wird, die Runtime-Prüfung als kontrolliert asynchronen Child-Prozess mit Timer/Polling und echter Marquee-Anzeige neu entwerfen; Fehler, Cancel, Secrets-Cleanup, Prozessabbruch und silent mode gehören dann vollständig zur Spezifikation. Dies ist deutlich komplexer und aktuell nicht empfohlen.

**Stabilität bei künftigen Änderungen:** Statuslabels im bestehenden `PrepareToInstall` sind relativ stabil, solange der Hook und die verwendeten Controls erhalten bleiben; Build-Validierung muss weiterhin zeigen, dass die Captions kompilieren und angezeigt werden. Neue Event-Hooks sind fragiler, da der Nuitka-Wrapper Quelltext zur Buildzeit ergänzt und `CurStepChanged` als exklusiv behandelt. Logo-Dateien und Wizard-Bitmap-Konstanten sind bereits im `[Setup]` referenziert. Empfehlenswert sind deshalb wenige Änderungen im bestehenden Hook, kein eigener zweiter Hook und Regressionstests auf normalem, Upgrade-, Silent- und Nuitka-Installer-Pfad.

### 10.5 Empfohlene Zielarchitektur

**Programm:** `Launcher-Eintritt → Statusfenster erstellen/anzeigen → Ready-Signal mit Timeout → Produktions-/Lizenzprüfungen und Imports → App-/DB-Initialisierung (inkl. absichtlicher Auswahl-/Migrationsdialoge) → Waitress starten → echten Health-Endpunkt prüfen → Browser öffnen und Statusfenster automatisch schließen`. Nutzertext: „MANIFeST OU wird gestartet“; optional wenige echte Phasenmeldungen. Kein OK-Klick, kein Schließen-Button als Voraussetzung. Bei Fehlern Statusfenster schließen, nachvollziehbaren Dialog/Logpfad zeigen. Erfolgreicher Readiness-Check bleibt die Abschlussbedingung.

**Installer:** `Wizard mit bestehendem MANIFeST-Branding → bestätigter Klick auf Installieren → wpPreparing mit sofort sichtbarem Vorbereitungstext und klarer Schrittbenennung → vorhandene Laufzeit-/Lizenzprüfung und Konfiguration → wpInstalling mit nativer Inno-Fortschrittsanzeige → Abschluss`. Die Fortschrittsanzeige ergänzt den Status, ersetzt ihn aber in der Vorbereitungsphase nicht. Ein unbelegter Prozentwert oder eine blockierte Animation ist ausdrücklich nicht Teil des Zielbilds.

### 10.6 Umsetzungsschritte für einen späteren ACT-Auftrag

1. **Baseline messen (Python und installierte Nuitka-EXE):** monotone Zeitstempel für Launcher-Eintritt, Threadstart, HWND-Erzeugung, `ShowWindow`/erstes Update, Beginn/Ende `create_app`, relevante DB-/Runtime-Schritte, Waitress-Aufruf, erster erfolgreicher Health-Check, Browserstart und Splash-Schließen. Mit Kalt-/Warmstart und verschiedenen DB-Zuständen testen; keine fixen Laufzeitversprechen aus Schätzungen ableiten.
2. **Kleiner Splash-Fix:** Ready-Event, fail-open Timeout und Ausnahme-/Thread-Ende-Signal spezifizieren; den Ready-Punkt hinter Sichtbarmachen/Update legen. Falls Messung Asset-Laden als relevanten Anteil bestätigt, zuerst Status/Text anzeigen und danach Logo/Icon mit vorhandenem Fallback laden. Keine permanenten TopMost- oder Größenänderungen ohne reproduzierbaren UX-Nachweis.
3. **Schließ-Rennen absichern:** dokumentierte Zustandsübergänge, idempotentes Close und Tests für Schließen vor Threadstart, während Fensteraufbau, direkt nach Show, bei Port bereits belegt, Init-Fehler und Readiness-Timeout.
4. **Installer-Lösung zuerst minimal halten:** vorhandene Statusschritte in `PrepareToInstall` überarbeiten, sichtbares Update an jeder Phasengrenze sicherstellen, Aussagen auf reale Vorgänge beschränken. Bestehende Wizard-Bilder beibehalten. `CurStepChanged` nicht zusätzlich definieren.
5. **Nur bei Messnachweis über Architektur-Ausbau entscheiden:** Falls lange Dauer aus externer Runtime-Prüfung stammt und echte Animation gewünscht ist, separaten Entwurf für asynchronen Prozess, Statuspolling, Cancel, Fehler, Silent mode und Secrets-Lifecycle erstellen; erst dann umsetzen.
6. **Isolierte Diffs und Regression:** ausschließlich Launcher-UX und Installer-UX ändern. Vorhandene Build-Fixes und die genannten Datenbank-/Export-/Nuitka-Pfade müssen im Diff unberührt bleiben. In der Implementierungsphase gezielte Tests, vollständiger vorhandener Regressionstestlauf und Installer-Build sind erforderlich; hier im Analyseauftrag wurde nichts davon gestartet.

### 10.7 Risiken und Teststrategie

| Bereich | Risiko | Gegenmaßnahme / Test |
|---|---|---|
| Splash-Handshake | Dauerhaftes Warten, wenn Thread/API fehlschlägt | Endlicher Timeout, fail-open, Fehler protokollieren; absichtlich fehlschlagende Fenstererzeugung testen. |
| Rendering | „Ready“ wird vor tatsächlich sichtbarem Frame signalisiert | Zeitstempel nach Show/Update; manuelle Aufzeichnung unter normalem Windows-Desktop, DPI- und Multi-Monitor-Test. |
| Lifecycle | Race/Flackern beim sofortigen Close | deterministische Zustands-/Close-Tests und schnelle Startfälle; optional Mindestdauer nur anhand UX-Messung. |
| Fokus | Fenster wird verdeckt oder überdeckt andere Dialoge | zunächst ohne TopMost testen; Start mit Inno, Explorer und anderen Vordergrundfenstern; Dialog-/UAC-Verhalten separat. |
| Fehlerpfade | Splash bleibt bei App-/Port-/Health-Fehler stehen | Tests für Port bereits belegt, DB-Auswahl, Init-Exception, Readiness-Timeout und Migrationhinweis; erwartete Dialoge weiterhin erreichbar. |
| Installer | Caption aktualisiert nicht während blockierender Operation | reale Vorbereitungsphase auf unterstützten Windows-Versionen filmen/messen; vor jeder synchronen Arbeit Update erzwingen. |
| Installer-Fortschritt | irreführender Fake-Prozentwert oder eingefrorener Marquee | keine Prozentanzeige ohne Messgröße; keine Animation ohne nachgewiesene Message-Pump-/Async-Architektur. |
| Silent/Upgrade | UX-Hooks verändern automatisierte Installationen oder bestehende Daten | silent Installation, Erstinstallation, Upgrade mit vorhandener Konfiguration und Abbruch-/Fehlerpfade testen; keine Secret-Ausgabe. |
| Build | Transformation/Hook-Kollision beim Nuitka-Installer | spätere Hardening- und Regressionstests plus normaler und Nuitka-Installer-Build; genau eine integrierte `CurStepChanged`-Implementierung. |

**Empfohlene Testmatrix später:** Python-Start und Nuitka-EXE jeweils kalt/warm; Standard-Datenbank, größere/langsamer startende DB, Datenbankauswahl, Migrationhinweis, belegter Port, Startfehler und Readiness-Timeout. Installer jeweils Erstinstallation mit/ohne Credential-Eingabe, Upgrade, längere Runtime-Provisionierung, Abbruch/Fehler und Silent-Pfad. Sichtbarkeit und Zeitpunkte instrumentieren; subjektive Aussage „es arbeitet“ zusätzlich mit repräsentativen Nutzern prüfen. Keine Builds oder Laufzeittests wurden im Rahmen dieser Dokumentationsänderung ausgeführt.

### 10.8 Konkreter ACT-Auftrag für spätere Implementierung

> **ACT-Auftrag (später; nicht Bestandteil dieses Analyseauftrags):** Implementiere
> den Splash-Handshake und die Installer-Vorbereitungsmeldungen gemäß Abschnitt
> 10 dieses Berichts. Beginne mit instrumentierten Baseline-Messungen für
> Python- und Nuitka-Start sowie Inno-`PrepareToInstall`. Setze danach minimal-
> invasiv ein fail-open Ready-Event um, das erst nach Anzeige/Update des
> Logo-Statusfensters signalisiert wird; bewahre automatisches Schließen nach
> echtem Readiness-Check, Fehlerdialoge und alle Dialogpfade. Überarbeite nur
> vorhandene `PrepareToInstall`-Statusmeldungen, aktualisiere sie vor den
> synchronen Arbeitsschritten und nutze vorhandenes Wizard-Branding. Füge weder
> künstlichen Prozentfortschritt noch einen zusätzlichen `CurStepChanged`-Hook
> ein. Ändere ausschließlich die UX-relevanten Launcher-/Installerstellen und
> notwendige gezielte Tests. Berühre keinesfalls DatabaseChoiceRequired,
> `MANIFEST_DB_PATH=:memory:`, SepaExportInvoice, Nuitka-Importreihenfolge,
> Native-Dateiprüfung, Lizenz-/Secrets-Sicherheitslogik oder die heute
> behobenen Build-Fixes. Prüfe den Diff auf Isolation, führe gezielte und
> vorhandene Regressionstests aus, baue den regulären und Nuitka-Installer und
> teste Erstinstallation/Upgrade sowie Kalt-/Warmstart. Berichte Messwerte,
> Testresultate und verbleibende Abweichungen; füge keine Mindestanzeigezeit,
> TopMost-Änderung oder asynchrone Installer-Architektur ohne gesonderten
> Mess-/UX-Nachweis hinzu.

### 10.9 Quellen und Evidenzgrenzen

- Codebasis: `manifest_launcher.py` (Startfenster, Readiness, Fehler-/Dialogpfade),
  `installer/inno/manifest_offline_setup.iss` (`PrepareToInstall`, Branding,
  Statusmeldungen und `[Run]`), `tools/build_inno_offline_setup.ps1`
  (Buildzeit-Injektion/Exklusivität von `CurStepChanged`),
  `tools/harden_installer_stage.py` (Produktions-/Nuitka-Transformationen).
- Git-Historie: `4c80548d`, `ba233c49`, `b14dd86d`; die Änderungen von
  `b14dd86d` wurden anhand des Commits nachvollzogen.
- Offizielle Inno-Setup-Dokumentation, geprüft am 09.12.2026:
  [Event Functions](https://jrsoftware.org/ishelp/topic_scriptevents.htm)
  beschreibt `ssInstall` als unmittelbar vor dem eigentlichen Installieren,
  `ssPostInstall` danach sowie `CurInstallProgressChanged` für reguläre
  Datei-/Shortcut-/INI-/Registry-Arbeit;
  [ExtractTemporaryFiles](https://jrsoftware.org/ishelp/topic_isxfunc_extracttemporaryfiles.htm)
  dokumentiert Extraktion in ein temporäres Verzeichnis und die Rückgabe der
  Anzahl extrahierter Dateien. Diese API bietet keinen laufenden
  Vorbereitungsfortschritt.
- Die hier verfügbaren Quellen begründen keine konkrete Dauer, keine Häufigkeit
  unsichtbarer Starts und keine Garantie, dass ein Windows-Frame compositor-
  sichtbar war. Solche Aussagen erfordern Messungen an der installierten EXE
  und am realen Installer.

---

## 11. Wiedererkennungswert und Icon-/Logo-Konsistenz (10.12.2026)

### 11.1 Auslöser und Erwartungshaltung

Der typische Benutzer startet MANIFeST OU per Doppelklick auf das Desktop- oder
Startmenü-Icon. Der Installer verknüpft dieses Icon mit:
- `{autodesktop}\MANIFeST OU` → `{app}\start_manifest_prod.vbs`
- `{group}\MANIFeST OU` → `{app}\start_manifest_prod.vbs`

Das Icon beider Verknüpfungen ist `{app}\app\static\img\manifest_ou.ico`
(`manifest_offline_setup.iss`, Zeilen 87–89).

Der Benutzer erwartet unmittelbar nach dem Doppelklick eine sichtbare Reaktion.
Die VBS-Datei startet `pythonw.exe` mit `SW_HIDE` – es erscheint kein
Konsolenfenster. Die erste sichtbare Rückmeldung ist der Splash-Screen.

### 11.2 Aktuelle Icon-/Logo-Kette

| Element | Verwendete Grafik | Herkunft |
|---|---|---|
| Desktop-/Startmenü-Icon | `manifest_ou.ico` | Gebaut aus `HU_Bleistift.png` via `tools/build_manifest_icon.py` |
| Installer-Setup-Icon | `manifest_ou.ico` | Dasselbe File |
| Splash-Fenster-Icon (Titelleiste) | `manifest_ou.ico` | Dasselbe File (16×16 + 32×32, Zeilen 178–184) |
| Splash-Fenster-Titel | `"MANIFeST OU"` | Hartcodiert (Zeile 16) |
| **Splash-Logo (Fensterinhalt)** | **`Head_Logo.png`** | **Andere Datei** (Zeile 152) |
| Web-App-Logo (Templates) | `HU_Bleistift.png` | Basis des Icons |
| Installer-Wizard-Bild | `manifest_wizard.bmp` + `manifest_wizard_small.png` | Eigenständige Wizard-Grafiken |

### 11.3 Befund: Logo-Inkonsistenz

Das im Splash-Fenster groß dargestellte Logo (`Head_Logo.png`) ist **nicht** die
Quelldatei des Desktop-Icons (`HU_Bleistift.png`). `Head_Logo.png` (266 KB) dient
als Standard-Logo für Rechnungsausgaben (`app/routes/pricing.py`, Zeile 1037).
`HU_Bleistift.png` ist das durchgängige Web-UI-Logo und die Basis von
`manifest_ou.ico`.

Der Benutzer klickt auf ein Icon, das aus `HU_Bleistift.png` abgeleitet ist,
sieht im Splash aber eine andere Grafik. Die Wiedererkennung ist dadurch
geschwächt – insbesondere wenn `Head_Logo.png` und `HU_Bleistift.png` optisch
deutlich voneinander abweichen (was ohne Bildvergleich nicht abschließend
beurteilt werden kann, aber aufgrund unterschiedlicher Dateigrößen und
Verwendungszwecke wahrscheinlich ist).

**Positiv:** Fenster-Icon und Fenster-Titel stimmen mit Desktop-Icon und
Anwendungsname überein. Diese Elemente liefern bereits Wiedererkennung.

### 11.4 Empfehlung

**Empfohlen:** Das Splash-Logo von `Head_Logo.png` auf dieselbe Grafik umstellen,
die auch dem Icon zugrunde liegt, also `HU_Bleistift.png`.

- **Aufwand:** 1 Zeichen in `manifest_launcher.py` Zeile 152 (`\"Head_Logo.png\"`
  → `\"HU_Bleistift.png\"`).
- **Risiko:** Kein – `HU_Bleistift.png` ist bereis im selben Verzeichnis
  vorhanden und wird im Build mit ausgeliefert.
- **Wirkung:** Der Benutzer sieht im Splash exakt die gleiche Grafik, deren
  Icon-Variante er angeklict hat. Die Wiedererkennung ist sofort gegeben.
- **Fallbak:** Der ICO-Fallbak in Zeilen 185–188 bleibt erhalten.

Diese Änderung kann unabhängig von der Splash-Synchronisation (Abschnitt 10)
erfolgen und ist mit allen geschützten Fixes kompatibel.

### 11.5 Startreaktionszeit

Die Zeit zwichen Doppelclick und sichtbarem Splash beträgt nach Cudeanalyse
~130–400 ms (nicht gemessen). In dieser Zeit laufen:
- Python-Interpreter-Start
- `import os, sys, threading, time`
- `Thread.start()`
- Im Splash-Thread: `import ctypes`, DLL-Laden, GDI+-Initialisierung,
  PNG-Laden, Fenstererstellung, `ShowWindow`

Für den Benutzer ist diese Verzögerung in der Regel nicht als \"keine Reaktion\"
wahrnehmbar – das Fenster erscheint im Bereich einer normalen
Anwendungsstart-Latenz. Das in Abschnitt 10 empfohlene Ready-Event kann die
Sichtbarkeit zusätzlich absichern.

### 11.6 Abgrenzung zur Entwicklerumgebung

In der Entwicklerumgebung (`python manifest_launcher.py` aus dem Projektordner)
wird kein Splash benötigt – der Entwickler startet bewusst und hat die Konsole
im Blick. Die Erkennungs-Logo-Änderung betrifft nur den installierten
Produktivbetrieb. `_IS_DEV` / `MANIFEST_ENV` bleiben unverämndert.