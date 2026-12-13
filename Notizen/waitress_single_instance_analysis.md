# Analyse: Single-Instance-Sicherheit der Produktionsumgebung (Waitress)

Datum: 2026-12-12
Status: **reine Analyse** – keine Codeänderung, keine Implementierung, kein Git-Commit, kein Push.

Auftrag: Untersuchen, ob versehentlich mehrere Waitress-Instanzen gleichzeitig laufen können,
und einen Umsetzungsplan für eine spätere ACT-Phase beschreiben.

Randbedingungen (unverändert): Entwicklungsumgebung (Flask/`run.py`) bleibt unberührt,
Produktion nutzt Waitress, DB `C:\manifest_fallschirm\data\manifest.db` (bzw. produktiv
`%ProgramData%\ManifestFallschirm\data\manifest.db`) ist unantastbar, Installer und Launcher
werden in dieser Analyse nicht geändert.

---

## 1. Aktueller Startablauf

### 1.1 Installierte Produktionsumgebung (Ist-Zustand auf diesem Rechner)

| Ebene | Artefakt | Beleg |
|---|---|---|
| Installer | Inno Setup `installer/inno/manifest_offline_setup.iss`, Ziel `{autopf}\MANIFeST OU`, `PrivilegesRequired=admin` | Datei |
| Startmenü | `%ProgramData%\Microsoft\Windows\Start Menu\Programs\MANIFeST OU\MANIFeST OU.lnk` → `C:\Program Files\MANIFeST OU\start_manifest_prod.vbs` | Shortcut-Auslesung |
| Desktop | optionaler Task `desktopicon` → gleiche VBS | `manifest_offline_setup.iss` Z. 84/89 |
| Post-Install-Start | `[Run] Filename: {app}\start_manifest_prod.vbs; Flags: postinstall shellexec nowait skipifsilent` | `.iss` Z. 102 |
| VBS | installierte `start_manifest_prod.vbs` startet **`manifest_launcher.exe`** mit Fenster-Modus `0` (unsichtbar) | installierte VBS Z. 65–77 |
| EXE | `C:\Program Files\MANIFeST OU\manifest_launcher.exe` (878 080 Byte, Nuitka-accelerated) | Verzeichnislisting |
| Launcher | EXE bootstrapped die mitgelieferte Runtime (`runtime\python`), setzt `__file__`/`sys.executable` und führt die Launcher-Logik aus | `tools/harden_installer_stage.py::native_launcher()` |
| Waitress | `serve(app, host="0.0.0.0", port=5000, threads=6)` **im selben Prozess** | `manifest_launcher.py` Z. 61–64, 512 |

Startpfad (produktiv, Nuitka-Variante):

```
Startmenü/Desktop-Verknüpfung
  └─ wscript.exe  start_manifest_prod.vbs          (Fenster 0 = unsichtbar)
       ├─ mshta.exe  splash.hta                     (Startmeldung, singleinstance="yes")
       └─ manifest_launcher.exe  (Fenster 0)        <-- EIN Prozess
            ├─ Lizenz-/Secrets-Prüfung  (vor __main__)
            ├─ create_app()             (vor __main__; DB-Backup + Migrationen)
            ├─ Thread: watchdog_loop
            ├─ Thread: wait_for_ready_and_open_browser
            │     └─ cmd /c start "" http://localhost:5000/pwa
            └─ waitress.serve(app, 0.0.0.0:5000, threads=6)   (blockiert im Hauptthread)
```

Ohne Nuitka (Stage ohne `-Nuitka`): identische Logik, nur startet die VBS dann
`runtime\python\pythonw.exe manifest_launcher.py[c]`. Prozessname ist dann `pythonw.exe`.

### 1.2 Prozesse / PID von Waitress

| Prozess | Lebensdauer | Rolle / PID |
|---|---|---|
| `wscript.exe` (VBS) | transient (< 1 s) | startet Splash + Launcher, beendet sich dann |
| `mshta.exe` (`splash.hta`) | transient (4–40 s) | Startmeldung, `singleinstance="yes"` |
| `manifest_launcher.exe` | **langlebig** | Launcher **und** Waitress in einem Prozess → **diese PID hält Port 5000** |
| Browser (`chrome.exe`/`msedge.exe`/…) | nutzergeführt | wird per `cmd /c start` geöffnet, unabhängig vom Server |
| `cmd.exe` (Browserstart) | transient | Shortcut-Helfer für `start ""` |

* Es gibt **keinen separaten Waitress-Prozess**. Waitress läuft im Launcher-Prozess.
  → Die PID von Waitress ist **die PID von `manifest_launcher.exe`** (bzw. `pythonw.exe`).
* Die PID wird nirgends gespeichert oder geloggt. `manifest_launcher.log` enthält keine PID.
* `C:\manifest_fallschirm\server_pid.txt` (Inhalt `24680`) ist ein **totes Artefakt**:
  keine Code-Referenz im Projekt (Suche nach `server_pid` → 0 Treffer in `app/`, `tools/`, Root-Python).
* Live-Ermittlung ist nur indirekt möglich, z. B.:
  `Get-NetTCPConnection -LocalPort 5000 | Select OwningProcess` oder
  `netstat -ano | findstr :5000`.
* Aktueller Messwert in dieser Umgebung: Port 5000 lauscht auf **PID 18720**
  (`C:\Users\...\Programs\Python\Python314\python.exe`, Start 15:33 Uhr) – also ein
  Entwicklungs-/Fremdprozess, **nicht** die installierte Produktion.


### 1.3 Weitere Startwege (nur Entwicklung, bleiben unverändert)

* `start_manifest_prod.bat` → `runtime\python\python.exe manifest_launcher.py` (sichtbare Konsole).
* `start_manifest_waitress_dev.bat/.vbs` → `start_manifest_prod.bat --dev` (`MANIFEST_ENV=dev`).
* `run.py` → `create_app(project_development=True)` + `app.run(..., debug=True, use_reloader=False)`, Port 5000.
* `setup_start_manifest.bat` → Vorprüfungen + `manifest_launcher.py[c]`.

Der Produktions-Launcher wird beim Build gehärtet (`tools/harden_installer_stage.py`):
Dev-Zweige/`--dev` werden entfernt, Lizenzprüfung ist zwingend. Die Port-Prüfung bleibt erhalten.

---

## 2. Vorhandene Absicherungen

### 2.1 Port-Prüfung im Launcher (einziger echter Mehrfachstart-Schutz)

```python
HOST = "0.0.0.0"; PORT = 5000; THREADS = 6
def port_in_use(port):
    with closing(socket.socket(...)) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0

if __name__ == "__main__":
    if port_in_use(PORT):
        log.info("Server läuft bereits - öffne Browser")
        _signal_splash_close(); open_browser(); sys.exit(0)
    thread(watchdog_loop); thread(wait_for_ready_and_open_browser)
    serve(app, host=HOST, port=PORT, threads=THREADS)
```

Eigenschaften:
* Prüft nur **TCP-Erreichbarkeit** von `127.0.0.1:5000` (kein Bind-Test, kein MANIFeST-Marker).
* Läuft **erst nach** Lizenzprüfung, `create_app()` und Migrationshinweis.
* Zwischen Prüfung und `serve()` liegt ein Zeitfenster (TOCTOU).
* Bei belegtem Port wird **stillschweigend** der Browser auf `http://localhost:5000/pwa`
  geöffnet und der Prozess beendet.

### 2.2 Weitere vorhandene Mechanismen (keine Single-Instance-Sperre)

| Mechanismus | Ort | Wirkung |
|---|---|---|
| Readiness-Check + Fehlerdialog | `wait_for_ready_and_open_browser()` | wartet 30 s auf `/pwa/health` mit `{"ok": true}`, sonst MessageBox + Log |
| Watchdog-Shutdown | `watchdog_loop()` + `app/helpers/runtime_control.py` | beendet den **eigenen** Prozess per `os._exit(0)` bei Shutdown-Request, Inaktivität (Default 0 = aus) oder Browser-Disconnect nach 45 s Grace |
| Shutdown-Endpoint | `POST /pwa/runtime/shutdown` (`app/routes/pwa.py` Z. 340 ff.) | nur lokal (Loopback) erlaubt, setzt Shutdown-Flag im **angesprochenen** Prozess |
| Deinstaller-Stilllegung | `[UninstallRun]` in `.iss` | POST shutdown + bis zu 5 s Warten, bis Port 5000 frei ist |
| Splash-Sperre | `splash.hta` Zeile 9 `singleinstance="yes"` | verhindert nur **mehrere Splash-Fenster**, nicht mehrere Server |
| Stale PID-Datei | `server_pid.txt` | unbenutzt, keine Wirkung |

### 2.3 Was fehlt vollständig

* Kein Windows-Named-Mutex, kein Lockfile, kein Prozess-Check (`tasklist`/`psutil`/Win32).
* Keine PID-Erfassung/Prüfung von Waitress.
* Keine Verifikation, dass der Prozess auf Port 5000 tatsächlich MANIFeST ist
  (`/pwa/health` wird nur im Start-Thread geprüft, nicht im „läuft bereits“-Zweig).
* Keine Absicherung gegen Belegung desselben Ports durch ein Fremdprogramm.

### 2.4 Empirische Befunde (Launcher-Log, `logs/manifest_launcher.log`)

| Kennzahl | Wert |
|---|---|
| „Produktivstart“ | 27 |
| „Starte Waitress“ / „Serving on http://0.0.0.0:5000“ | 25 |
| „Server läuft bereits – öffne Browser“ (True Positive) | 2 (2026-05-11 14:47, 2026-05-07 01:25) |
| „Watchdog beendet Waitress“ | 22 |

Auffällig und risikorelevant:

```
2026-06-03 17:04:15  Produktivstart
2026-06-03 17:04:15  Starte Waitress auf 0.0.0.0:5000
2026-06-03 17:04:15  Serving on http://0.0.0.0:5000
2026-06-03 17:04:17  Browser geöffnet
2026-06-03 17:08:02  Produktivstart
2026-06-03 17:08:02  Starte Waitress auf 0.0.0.0:5000     <-- Port-Prüfung ergab "frei"
2026-06-03 17:08:02  Serving on http://0.0.0.0:5000       <-- zweiter Bind erfolgreich!
2026-06-03 17:09:44  Watchdog beendet Waitress: manual shutdown via pwa UI   <-- nur EIN Prozess
```

Zwischen 17:04 und 17:08 liegt **kein** „Server läuft bereits“ und **kein** „Watchdog beendet“.
Das belegt entweder zwei **gleichzeitig gebundene** Waitress-Server oder einen still
beendeten Vorgängerprozess ohne Shutdown-Log. Beides zeigt: die Port-Prüfung ist keine
verlässliche Sperre.

Warum ein zweiter Bind auf Windows überhaupt gelingen kann: Waitress ruft beim Anlegen des
Listening-Sockets `set_reuse_addr()` auf (`waitress/wasyncore.py` Z. 339 ff. → `SO_REUSEADDR`).
Windows interpretiert `SO_REUSEADDR` permissiv; anders als unter Linux kann ein zweiter
Prozess denselben Port binden. Ein „Address already in use“ ist damit nicht garantiert.

Hinweis zur Quelle: Die Log-Evidenz stammt aus der Repo-Installation (`C:\manifest_fallschirm`),
die denselben Launcher-Code ausführt wie die installierte EXE (gehärtete Variante unterscheidet
sich nur in Lizenz-/Dev-Zweigen). Sie ist damit repräsentativ für das Startverhalten.


---

## 3. Erkannte Risiken

### 3.1 Direkte Antworten auf die Prüffragen

| Frage | Antwort heute | Begründung |
|---|---|---|
| Können zwei Waitress-Prozesse gleichzeitig laufen? | **Ja, nicht ausgeschlossen** | TOCTOU + `SO_REUSEADDR`-Doppel-Bind; Log-Beleg 2026-06-03 |
| Zwei Python-Prozesse gleichzeitig? | **Ja** (kurzzeitig immer beim Zweitstart; dauerhaft im Doppel-Bind-Fall) | Lizenz/Secrets/`create_app()` laufen vor der Portprüfung |
| Zwei EXE-Prozesse gleichzeitig? | **Ja, kurzzeitig**; im Doppel-Bind-Fall dauerhaft | jeder Doppelklick startet eine neue EXE |
| Zweiter Start auf anderem Port? | **Nein** | Port 5000 ist im Launcher hart codiert, kein Env-/CLI-Override |
| Zombie-Prozesse? | **Nein** im klassischen Sinn | keine Kindprozesse, die niemand erntet; EXE/`pythonw` beenden sich selbst |
| Verwaiste Serverinstanzen? | **Ja, möglich** | Browser-Hart-Abbruch ohne Disconnect-Beacon lässt den Server weiterlaufen (Watchdog-Inaktivität = 0) |

### 3.2 Risikotabelle

| # | Risiko | Ursache | Schwere |
|---|---|---|---|
| R1 | **Zwei Waitress-Server gleichzeitig auf Port 5000** | Port-Prüfung ist TOCTOU + `SO_REUSEADDR` erlaubt Doppel-Bind unter Windows; im Log 2026-06-03 praktisch sichtbar | hoch |
| R2 | **Zweiter Prozess bearbeitet die Live-Datenbank, bevor er beendet wird** | `create_app()` (DB-Backup, `BEGIN IMMEDIATE`, Alembic-Upgrade, `create_all`, Seed) läuft **vor** dem Port-Check | hoch (Integrität/Performance) |
| R3 | **Secrets-Datei wird bei jedem Start neu geschrieben** | `_apply_runtime_secrets()` schreibt `last_validated_utc` + Signatur per `open(...,"w")` (nicht atomar) vor dem Port-Check | mittel |
| R4 | **Falsch-Positiv bei fremdem Programm auf Port 5000** | `port_in_use()` prüft nur Erreichbarkeit; „läuft bereits“-Zweig ruft keinen `/pwa/health`-Marker ab | mittel (Produktion startet nicht, Nutzer sieht Fremdanwendung) |
| R5 | **Falsch-Negativ bei hängendem/eingefrorenem Server** | `connect_ex` mit 0,3 s Timeout; ein nicht-annehmender Listener kann als „frei“ gelten | mittel |
| R6 | **Startfehler von `serve()` bleibt unsichtbar** | kein `try/except` um `serve()`; EXE läuft ohne Konsole, Traceback geht ins Leere; Splash meldet nur generisch | mittel |
| R7 | **Datenbankauswahl-Dialog kann beim zweiten Start erscheinen** | `select_database_path()` wirft `DatabaseChoiceRequired`, wenn mehrere `manifest.db` gefunden werden; Launcher zeigt MessageBox | niedrig–mittel |
| R8 | **Verwaiste Serverinstanz nach Browser-Absturz** | Watchdog beendet nur bei Inaktivitäts-Timeout (Default 0) oder nach Disconnect-Beacon + 45 s; harter Browser-`kill` sendet keinen Beacon | mittel (Ressourcen, aber kein Doppelstart) |
| R9 | **Keine Diagnosefähigkeit** | keine PID im Log, kein Instance-Marker, `server_pid.txt` veraltet | niedrig–mittel |
| R10 | **Dev/Prod-Kollision auf Port 5000** | beide nutzen fest 5000; laufendes Dev-Flask führt im Prod-Start zu Falsch-Positiv (heute live: PID 18720 hält 5000) | niedrig (nur Admin-Rechner) |

Detail zu R2 (wichtigster Datenrisikopunkt):
Jeder Start – auch ein sofort danach verworfener Doppelstart – führt in `create_app()`
`run_safe_startup_migrations()` aus, sobald die DB existiert:
`BEGIN IMMEDIATE` → Voll-Backup nach `data/backup/<db>_<timestamp>.db` → `command.upgrade(heads)`
→ `run_startup_migrations()` → `db.metadata.create_all()`. Ein zweiter Start während des
laufenden Betriebs kann dadurch
* die DB kurz exklusiv sperren (`database is locked` in laufenden Requests),
* eine weitere Backup-Datei anlegen (Plattenwachstum),
* bei paralleler Ausführung mit dem laufenden Server in SQLite-Konflikte geraten.

Detail zu R1: Selbst wenn der zweite `serve()` scheitert, ist der Prozess nach dem
`sys.exit(0)`-Zweig nicht mehr erreichbar; schlimmer ist der erfolgreiche Doppel-Bind:
Windows verteilt eingehende Verbindungen dann undefiniert auf beide Server. Zwei Prozesse
teilen sich damit DB-Sessions (Filesystem-Sessions), Watchdog-Zustände und Hintergrund-Threads
(E-Mail-Versand, PDF-Render). Das ist die gefährlichste Folge für den Betrieb.

---

## 4. Bewertung der Mehrfachstart-Szenarien

| Szenario | Heutiges Verhalten | Bewertung |
|---|---|---|
| **Doppelklick mehrfach hintereinander** | Jeder Klick startet VBS → EXE. Prozess 1 gewinnt den Port, Prozess 2..n laufen durch Lizenz/Secrets/`create_app` (Backup+Migration), sehen dann den Port und beenden sich. Bei sehr schnellem Doppelklick können beide die Prüfung passieren (R1/R2). | **kritisch** (R2 immer, R1 möglich) |
| **Zwei Startmenü-Aufrufe kurz nacheinander** | identisch zum Doppelklick; zusätzlich zwei Splash-HTAs (durch `singleinstance` meist eine) | **kritisch** |
| **Start während Waitress bereits läuft** | Regelfall: „Server läuft bereits“ → Browser öffnen, Exit 0. Aber erst **nach** DB-/Secrets-Arbeit; bei Fremd-App Falsch-Positiv | **mittel** |
| **Start während Browser bereits geöffnet ist** | unkritisch: Browser wird nur ein weiteres Tab/Fenster öffnen | niedrig |
| **Start nach Absturz des Browsers (harter Kill)** | Server bleibt (kein Beacon) bis manueller Shutdown/Neustart; nächster Start erkennt ihn i. d. R. und öffnet Browser; verwaister Prozess bleibt | **mittel** (R8) |
| **Start nach Absturz des Launchers** | Port wird vom OS freigegeben; Neustart funktioniert. Falls Absturz **nach** `create_app`, bleibt ggf. ein Backup und ein halbfertiger Migrationsstand (SQLite-Transaktion rollt zurück) | niedrig–mittel |
| **Start nach Windows-Neustart** | keine Sperrdateien, kein Mutex → sauberer Start; `server_pid.txt` ist wirkungslos | niedrig |

Zentrale Erkenntnis: Die einzige Schutzmaßnahme (Port-Check) greift **zu spät** und ist
**nicht atomar**. Für die Datenbank ist deshalb heute jeder zusätzliche Start ein Risiko,
selbst wenn er sich Sekunden später beendet.

---

## 5. Lösungsvarianten im Vergleich

Bewertungskriterien: Robustheit, Wartbarkeit, Benutzerfreundlichkeit, Fehlalarm-Risiko, Eignung.

### Variante A – Port-Prüfung vor Start (Status quo, ggf. verfeinert)

* **Robustheit:** gering. TOCTOU zwischen Prüfung und `serve()`; unter Windows erlaubt
  `SO_REUSEADDR` (Waitress setzt es) einen zweiten Bind; Log-Beleg vom 2026-06-03.
  Zusätzlich Falsch-Positiv bei Fremd-App (keine MANIFeST-Verifikation).
* **Wartbarkeit:** sehr einfach (bereits vorhanden).
* **Benutzerfreundlichkeit:** gut im Normalfall (Browser öffnet), schlecht im Fehlerfall
  (stillschweigender Nicht-Start).
* **Fehlalarme:** hoch (jedes Programm auf 5000 blockiert MANIFeST).
* **Eignung:** **nicht ausreichend** als alleinige Sperre; als Zusatzprüfung brauchbar.

### Variante B – Windows-Named-Mutex (Single-Instance-Lock)

* **Robustheit:** hoch. `CreateMutexW` + `ERROR_ALREADY_EXISTS` ist atomar auf Kernel-Ebene,
  unabhängig von Port, Timing und Prozessnamen. Kein Stale-Lock: stirbt der Prozess (auch per
  Task-Manager/Absturz), schließt Windows das Handle und zerstört das Objekt automatisch.
* **Wartbarkeit:** gut. Kleines, isoliertes Helper-Modul (~60–80 Zeilen), keine DB, keine
  Abhängigkeiten (nur `ctypes`), gut testbar.
* **Benutzerfreundlichkeit:** sehr gut, **wenn** der Zweitstart erkennbar reagiert
  (Log + Browser oder klare Meldung). Ohne Zusatzlogik merkt der Nutzer nichts.
* **Fehlalarme:** praktisch null (objektbasierte Sperre, keine Namens-/Prozessheuristik).
* **Eignung:** **sehr gut** – Kern der empfohlenen Lösung. Wichtig: **früh** im Launcher
  akquirieren (vor Lizenz/Secrets/`create_app()`), sonst bleibt R2 bestehen.

### Variante C – Prüfung vorhandener MANIFeST-Prozesse

* **Robustheit:** mittel bis gering. Prozessname ist je nach Build `manifest_launcher.exe`
  oder `pythonw.exe`; weitere Python-Anwendungen erzeugen Falsch-Positive; Pfad-/Session-
  Erkennung ist fehleranfällig; zwischen Prüfung und Start entsteht wieder eine Race.
  Zusätzlich teuer (`tasklist`/WMI ~100–500 ms) und teils rechteabhängig.
* **Wartbarkeit:** schlecht (Build-Varianten, Prozessnamen, Pfadvergleiche).
* **Benutzerfreundlichkeit:** mittel (kein sauberer „öffne bestehende Instanz“-Pfad).
* **Fehlalarme:** hoch.
* **Eignung:** **nicht als primäre Sperre**. Höchstens als Diagnose-/Aufräumfunktion
  (z. B. verwaiste Instanzen im Admin-Tool anzeigen).

### Variante D – Kombination (empfohlen)

**Mutex (autoritativ) + MANIFeST-Health-Marker + klare Fehlermeldung + optionale PID-Diagnose.**

* **Robustheit:** hoch: Mutex verhindert Doppelstart atomar; Health-Check stellt sicher, dass
  die „bereits laufende“ Instanz wirklich MANIFeST ist; ein belegter Port ohne gültigen
  Health-Marker führt zu einer **expliziten** Meldung statt zu einem stillen Fehlstart.
* **Wartbarkeit:** gut: ein Helper-Modul, wenige Zeilen im Launcher, keine Installer-Änderung.
* **Benutzerfreundlichkeit:** sehr gut: Zweitstart öffnet sofort die vorhandene Instanz;
  echte Konflikte werden verständlich gemeldet.
* **Fehlalarme:** sehr gering.
* **Eignung:** **optimal für MANIFeST OU**.

Zusatzentscheidung: **Kein Ausweichport.** Ein zweiter Server auf einem anderen Port würde
dieselbe DB und dieselben Runtime-Dateien parallel bearbeiten und das Problem verschlimmern.
Ein belegter Port führt zu einer Meldung, nicht zu einem Port-Fallback.

---

## 6. Konkrete Programmieranweisung für eine spätere ACT-Phase

> **Rahmenbedingungs-Hinweis:** Eine wirksame Sperre muss **vor** `_apply_runtime_secrets()`
> und `create_app()` greifen. Das ist nur im Launcher möglich. Die Vorgabe „keine Änderung am
> Launcher“ ist mit einer echten Single-Instance-Garantie daher **nicht vereinbar**.
> Der Installer (`installer/inno/*.iss`), die VBS-/BAT-Dateien und `run.py` müssen **nicht**
> geändert werden – es genügt `manifest_launcher.py` + neues Helper-Modul; die EXE wird über
> die bestehende Build-Pipeline (`tools/build_nuitka_protected.py`) neu erzeugt.
> In der ACT-Phase ist diese Launcher-Änderung ausdrücklich freizugeben.

### 6.1 Neue Datei `app/helpers/single_instance.py`

Öffentliche API (klein halten, **vollständig self-contained**, damit sie vor allen
später definierten Launcher-Funktionen aufgerufen werden kann):

```python
class InstanceGuard:
    @property
    def acquired(self) -> bool: ...  # True, wenn diese Instanz den Guard hält
    def acquire(self) -> bool: ...    # True = diese Instanz darf starten
    def describe_existing(self) -> str: ...  # Mutex-Name/Kontext für Log
    def release(self) -> None: ...    # idempotent, für Watchdog/Shutdown

def acquire_instance_guard(name_suffix: str = "") -> InstanceGuard: ...

def handoff_to_existing_instance(
    open_url: str,
    health_url: str,
    *,
    timeout: float = 1.0,
) -> int:
    """Prüft /pwa/health, öffnet ggf. den Browser und liefert den Exit-Code (0/2)."""
```

Implementierungsvorgaben:

1. **Nur Windows aktiv** (`os.name == "nt"`); auf anderen Systemen No-Op (`acquire()` → True).
2. `ctypes.windll.kernel32.CreateMutexW(None, False, name)` mit
   * `name = r"Global\MANIFeST-OU-Server-5000"` (+ optionaler Suffix),
   * `bInitialOwner=False` (kein Thread-Owner nötig; Objekt existiert, solange ein Handle offen ist),
   * Handle in einem Modul-Global halten (sonst wird das Objekt sofort zerstört).
3. `GetLastError() == 183` (`ERROR_ALREADY_EXISTS`) ⇒ **bereits laufend**; dann Handle sofort
   schließen und `False` zurückgeben.
4. `ERROR_ACCESS_DENIED` (5) beim `Global\`-Namespace ⇒ Fallback auf
   `Local\MANIFeST-OU-Server-5000` und erneut versuchen; Ergebnis im Objekt vermerken.
5. `CloseHandle` in `release()` und zusätzlich per `atexit` registrieren.
   `ReleaseMutex` ist **nicht** nötig (kein Owner); Windows räumt das Objekt beim
   Prozessende automatisch ab (kein Stale-Lock nach Absturz).
6. Keine Lockdatei, kein `server_pid.txt`, keine Registry – Mutex ist selbstheilend.
7. PID/Diagnose **nur lesend**: `os.getpid()`, `sys.executable`, `sys.argv[0]`, Mutex-Name,
   Ergebnis. Optional `runtime/server_instance.json` (atomar via `tempfile` + `os.replace`,
   wie `app/helpers/app_settings.py`) mit PID/Startzeit für den Support – rein informativ,
   niemals als Sperre.
8. `handoff_to_existing_instance()` muss ohne Launcher-Funktionen auskommen:
   * `urllib.request.urlopen(health_url, timeout=timeout)` → `status == 200` und `json["ok"] is True`;
   * bei Erfolg Browser öffnen via `os.startfile(open_url)` (Fallback:
     `subprocess.Popen(["cmd", "/c", "start", "", open_url], ...)`);
   * bei Fehlschlag `ctypes.windll.user32.MessageBoxW(...)` mit verständlichem Text;
   * Rückgabe `0` (weitergeleitet) bzw. `2` (Port belegt/nicht erreichbar).

### 6.2 Änderungen in `manifest_launcher.py` (minimal, 3 Stellen)

**Stelle 1 – Guard früh akquirieren (vor Secrets, Lizenz und DB):**

* Anker: direkt **vor** dem Lizenz-Block
  (`if not _IS_DEV:` bzw. im gehärteten Build vor `_apply_runtime_secrets()`).
* Da dort Logging und `open_browser()` noch **nicht** definiert sind, wird ausschließlich die
  self-contained Helper-API verwendet:

```python
from app.helpers.single_instance import acquire_instance_guard, handoff_to_existing_instance

_guard = acquire_instance_guard()
if not _guard.acquire():
    sys.exit(handoff_to_existing_instance(
        "http://localhost:5000/pwa",
        "http://127.0.0.1:5000/pwa/health",
    ))
# sonst: normal weiter (Secrets, create_app, ...)
```

* Der Import kann am Dateikopf erfolgen (die `app`-Packages werden ohnehin bereits für
  `app.security.*` importiert); der **Aufruf** steht vor `_apply_runtime_secrets()`.
* Damit erreicht ein Zweitstart weder Secrets-Schreibzugriff noch `create_app()`.

**Stelle 2 – Logging des Guard-Ergebnisses (nach dem Logging-Setup):**

```python
log.info("Single-Instance-Guard: %s (PID %s, EXE %s)",
         "akquiriert" if _guard.acquired else "bereits vorhanden",
         os.getpid(), sys.argv[0])
```

*(Anzeige/Log erst nach `logging.basicConfig(...)`; die Entscheidung ist zu diesem Zeitpunkt
längst gefallen.)*

**Stelle 3 – Bind-Fehler sichtbar machen (R6):**

```python
try:
    serve(app, host=HOST, port=PORT, threads=THREADS)
except OSError as exc:
    log.exception("Waitress konnte Port %s nicht binden", PORT)
    _show_native_error(
        f"MANIFeST OU konnte Port {PORT} nicht belegen.\n\n{exc}\n\nLogdatei: {LOG_FILE}"
    )
    sys.exit(3)
finally:
    _guard.release()
```

**Watchdog:** vor `os._exit(0)` zusätzlich `_guard.release()` aufrufen (rein kosmetisch;
Windows gibt das Mutex-Objekt ohnehin frei).

**Port-Prüfung:** nach erfolgreicher Mutex-Akquisition als **sekundäre** Validierung behalten,
aber Verhalten ändern: belegter Port ⇒ Health-Check; kein gültiger MANIFeST-Health ⇒
Fehlermeldung statt Browser. Alternativ die alte `if port_in_use(PORT)`-Logik durch
`handoff_to_existing_instance()` ersetzen, damit es nur **einen** Codepfad gibt.

### 6.3 Entwicklungsumgebung bleibt unverändert

* `run.py`, `Flask_start_*.bat`, `restart.bat`, `setup_start_manifest.bat`: **keine Änderung**.
* Wird der Dev-Start über den Launcher genutzt (`start_manifest_prod.bat --dev` /
  `start_manifest_waitress_dev.bat`), greift derselbe Mutex-Name. Das ist beabsichtigt:
  Dev und Prod dürfen nicht parallel auf dieselbe DB/Port laufen.
* Der direkte `run.py`-Weg bleibt bewusst ungeschützt (Dev-Werkzeug, keine Produktion).
  Restrisiko: Ein parallel laufender Dev-Server belegt Port 5000; der Prod-Start meldet das
  künftig klar (Health-Check schlägt fehl bzw. Bind-Fehler) statt still zu scheitern.

### 6.4 Kein Installer-Eingriff – aber Neubau der EXE

* `installer/inno/manifest_offline_setup.iss`, `start_manifest_prod.vbs`,
  `start_manifest_prod.bat`, `splash.hta`, Shortcuts: **unverändert**.
* Da `manifest_launcher.py` Bestandteil der Nuitka-EXE ist, muss `manifest_launcher.exe` über
  die bestehende Pipeline neu gebaut werden (`tools/build_nuitka_protected.py` /
  `tools/build_offline_compiled_installer_zip.ps1 -Nuitka`). Der Installer selbst bleibt
  identisch; nur der Stage-Inhalt (EXE) ändert sich.
* `harden_installer_stage.py` bleibt kompatibel, solange die vorhandenen Anker
  (`os.environ.setdefault("MANIFEST_ENV","production")`, `_IS_DEV`, `if not _IS_DEV:`) erhalten
  bleiben – der Guard wird zusätzlich eingefügt, nicht an deren Stelle.

### 6.5 Testplan für die ACT-Phase

| Test | Vorgehen | Erwartung |
|---|---|---|
| Unit: Mutex-Erkennung | Helper zweimal im selben Prozess akquirieren | 1× `True`, 1× `False`; `describe_existing()` plausibel |
| Unit: No-Op auf Nicht-Windows | `os.name`-Mock | `acquire()` → `True`, keine Fehler |
| Unit: `ERROR_ACCESS_DENIED`-Fallback | kernel32-Mock liefert 5, dann Erfolg | Fallback auf `Local\`, Log-Eintrag |
| Integration: Zweitstart | Instanz 1 starten, EXE ein zweites Mal starten | Prozess 2 endet < 3 s, **kein** neues DB-Backup, Port/PID von Instanz 1 unverändert |
| Integration: Doppelklick-Serie | 5× VBS in 10 s starten | genau 1 `manifest_launcher.exe` übrig, ein Browser-Tab, Log ohne zweites „Serving on“ |
| Integration: Fremd-Port | beliebigen Listener auf 5000 starten, dann MANIFeST starten | klare Fehlermeldung, kein stiller Browser-Start, Prozess endet mit Code 2/3 |
| Crash-Test | Instanz 1 per Task-Manager beenden, dann neu starten | Neustart sofort erfolgreich (Mutex automatisch freigegeben) |
| DB-Schutz | Zeitstempel/Anzahl in `data/backup` vor/nach Zweitstart vergleichen | unverändert beim Zweitstart |
| Regression | bestehende Testsuite (billing/membership/launcher-hardening) | unverändert grün |

### 6.6 Akzeptanzkriterien

1. Ein zweiter Start kann **niemals** `_apply_runtime_secrets()` oder `create_app()` erreichen.
2. Ein zweiter Start erzeugt **kein** DB-Backup und keine Migration.
3. Bei laufender Instanz öffnet der Zweitstart die vorhandene Oberfläche (Health-Check ok).
4. Bei belegtem Port ohne MANIFeST-Health erscheint eine verständliche Meldung.
5. Ein `serve()`-Fehler ist sichtbar (MessageBox + Log), nicht stumm.
6. Nach hartem Prozessende ist sofort ein Neustart möglich (kein Stale-Lock).
7. Installer, VBS, BAT, `run.py` bleiben unverändert; nur `manifest_launcher.exe` wird neu gebaut.
8. PID der laufenden Instanz ist im Log nachvollziehbar (`os.getpid()`).

### 6.7 Restrisiken nach Umsetzung

* Zwei **verschiedene Installationen** (z. B. `C:\manifest_fallschirm` und
  `Program Files\MANIFeST OU`) nutzen denselben Mutex-Namen (bewusst, da gemeinsame DB/Port).
* Multi-User-/RDP-Betrieb: `Global\` blockiert sitzungsübergreifend – gewünscht, da
  `%ProgramData%`-Datenbank und Port maschinenweit sind.
* Ein bereits laufender, aber **hängender** MANIFeST-Prozess: Health-Check schlägt fehl,
  Nutzer erhält Meldung, muss den Prozess manuell beenden (bewusst kein Auto-Kill).
* `run.py`-Dev-Server bleibt ungeschützt (außerhalb des Produktionsscopes).

### 6.8 Ausdrücklich nicht Teil der ACT-Phase

* Keine Änderung an Rechnungs-/Fachlogik, DB-Schema, Migrationen oder Layouts.
* Keine Änderung an Installer, VBS, BAT, Splash oder `run.py`.
* Keine Migration/Umbenennung bestehender Dateien.
* Kein Auto-Kill fremder Prozesse und kein Port-Fallback.

---

## Kurzfazit

Die Produktion startet über VBS → `manifest_launcher.exe` (unsichtbar), Waitress läuft im
selben Prozess (PID = Launcher-PID). Als einziger Schutz existiert eine TCP-Portprüfung, die
**zu spät** (nach Lizenz/Secrets/DB-Arbeit) und **nicht atomar** greift und unter Windows durch
`SO_REUSEADDR` sogar einen Doppel-Bind zulassen kann – ein solcher Fall ist im Launcher-Log
dokumentiert. Empfohlen ist ein **Windows-Named-Mutex, früh im Launcher akquiriert**, kombiniert
mit Health-Check-basierter Weiterleitung an die bestehende Instanz und einer klaren Meldung bei
Portkonflikten. Installer und Startskripte bleiben dabei unverändert; nur der Launcher und ein
neues Helper-Modul werden angepasst und die EXE neu gebaut.





