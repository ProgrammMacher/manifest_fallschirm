# Verifikation: Single-Instance-Risiko (Waitress) – Belegprüfung

Datum: 2026-12-12
Status: **reine Verifikation** – keine Implementierung, keine Codeänderung, kein Commit, kein Push.
Geprüft wird ausschließlich die kritischste Aussage des Berichts
`Notizen/waitress_single_instance_analysis.md`.

Methode: Codepfad-Analyse (statisch), Log-Forensik (read-only), Bibliotheks-Quellcode,
Herstellerdokumentation sowie ein isoliertes Socket-Experiment auf unbenutzten
Loopback-Ports (5087–5099, sofort geschlossen; Port 5000 wurde nicht angetastet).

---

## 1. Codepfade (vollständig, in Ausführungsreihenfolge)

### 1.1 Startpunkt der installierten Anwendung

| Nr. | Ebene | Datei | Funktion/Zeile | Wirkung |
|---|---|---|---|---|
| 1 | Startmenü/Desktop | `…\Start Menu\Programs\MANIFeST OU\MANIFeST OU.lnk` | Shortcut → `C:\Program Files\MANIFeST OU\start_manifest_prod.vbs` | Start |
| 2 | VBS | `C:\Program Files\MANIFeST OU\start_manifest_prod.vbs` | Z. 63 `LaunchSplash`, Z. 65–69 EXE-Prüfung, Z. 70–76 Env, **Z. 77 `shell.Run … entry, 0, False`** | startet `manifest_launcher.exe` unsichtbar, wscript endet |
| 3 | Splash | `splash.hta` via `mshta.exe` | VBS Z. 88–108 | nur Startmeldung (`singleinstance="yes"`) |
| 4 | EXE | `C:\Program Files\MANIFeST OU\manifest_launcher.exe` | Nuitka-accelerated, bootstrapped `runtime\python` | ein Prozess = Launcher + später Waitress |

Repo-Variante (Desktop-Verknüpfung auf `C:\manifest_fallschirm`): VBS Z. 44 prüft
`runtime\python\pythonw.exe`, **Z. 72** startet `pythonw.exe manifest_launcher.py[c]`.
Der Launcher-Code ist identisch; die installierte Variante ist nur gehärtet
(Lizenzzweig zwingend, Dev-Zweige entfernt).

### 1.2 Launcher-Einstieg und Reihenfolge (`manifest_launcher.py`)

| Nr. | Zeile | Funktion | Wirkung |
|---|---|---|---|
| 5 | 53 | Modul-Import | `from waitress import serve` |
| 6 | 102–254 | `_load_runtime_secrets`, `_runtime_state_signature`, `_persist_runtime_secrets`, `_apply_runtime_secrets` | Definitionen |
| 7 | 257 | Modul-Ebene | `_IS_DEV = …` |
| 8 | **259–260** | Modul-Ebene | **Lizenz-/Secret-Prüfung wird ausgeführt** (`_apply_runtime_secrets()`); darin: Lizenzvalidierung (212), Clock-Tamper (227–237), **Secret-Update + Persist (239–246)**, Persist schreibt Datei (172–186, `open(cfg_path, "w")` Z. 175) |
| 9 | 271–276 | Modul-Ebene | `logging.basicConfig` → `manifest_launcher.log` |
| 10 | 281–284 | `port_in_use` | Definition (TCP-Connect-Test) |
| 11 | 289–305 | `open_browser` | Definition |
| 12 | 315–343 | `wait_for_ready_and_open_browser` | Definition (Health-Check, Browser) |
| 13 | 359 | Modul-Import | `from app import create_app` |
| 14 | **467–475** | Modul-Ebene | **`create_app()` wird ausgeführt** (inkl. DB-Init, siehe 1.3) |
| 15 | 482 | Modul-Ebene | `_show_pending_migration_notice(app)` (MessageBox möglich) |
| 16 | 485–494 | `watchdog_loop` | Definition |
| 17 | 499 | `if __name__ == "__main__":` | ab hier Startlogik |
| 18 | 500 | — | Log „Produktivstart“ |
| 19 | **502–506** | `__main__` | **Portprüfung**: `if port_in_use(PORT): … sys.exit(0)` |
| 20 | 508–509 | `__main__` | Start der Threads `watchdog_loop` und `wait_for_ready…` |
| 21 | 511 | — | Log „Starte Waitress auf 0.0.0.0:5000“ |
| 22 | **512** | `__main__` | **`serve(app, host="0.0.0.0", port=5000, threads=6)`** |

### 1.3 Datenbankinitialisierung (`create_app`, `app/__init__.py` + `db_migrations.py`)

| Nr. | Datei | Zeile | Wirkung |
|---|---|---|---|
| 14a | `app/__init__.py` | 120 | `def create_app(...)` |
| 14b | `app/__init__.py` | 158, 195–287 | Runtime-Home, DB-Pfadwahl (`select_database_path`, ggf. `DatabaseChoiceRequired`), Engine-Optionen (227/260) |
| 14c | `app/__init__.py` | 391–399 | Flask-Migrate nur bei `MANIFEST_ENABLE_MIGRATIONS=1` (Default 0) |
| 14d | `app/__init__.py` | **431–441** | bei vorhandener DB: **`run_safe_startup_migrations(...)`** (unconditional; `MANIFEST_AUTO_DB_UPGRADE` Default 1) |
| 14e | `db_migrations.py` | **29** | **`BEGIN IMMEDIATE`** (SQLite-Schreibsperre) |
| 14f | `db_migrations.py` | 51–67 | Voll-Backup der DB nach `data/backup/<db>_<ts>.db` |
| 14g | `db_migrations.py` | 74 | `command.upgrade(config, "heads")` |
| 14h | `db_migrations.py` | 76–78 | `run_startup_migrations()` + `db.metadata.create_all()` |
| 14i | `app/__init__.py` | 443–455 | nur bei fehlender DB: `db.create_all()`, Stamp, Seed |
| 14j | `app/__init__.py` | 462–473 | Migrationshinweis laden/speichern |

### 1.4 Waitress-Bind-Reihenfolge (entscheidend für „Serving on“)

| Nr. | Datei | Zeile | Wirkung |
|---|---|---|---|
| 22a | `waitress/__init__.py` | 6–19 | `serve()`: **Z. 13 `server = create_server(app, **kw)`**, **Z. 15 `server.print_listen("Serving on …")`**, Z. 19 `server.run()` |
| 22b | `waitress/server.py` | 31–132 | `create_server` baut `TcpWSGIServer` |
| 22c | `waitress/server.py` | **240** | `self.set_reuse_addr()` |
| 22d | `waitress/server.py` | **243 / 362–364** | `bind_server_socket()` → `self.bind(sockaddr)` |
| 22e | `waitress/server.py` | **249 / 257–259** | `accept_connections()` → `self.socket.listen(backlog)` |
| 22f | `waitress/wasyncore.py` | **339–348** | `set_reuse_addr()` setzt `SO_REUSEADDR` per `setsockopt` |

**Reihenfolge in Worten:**
Start → VBS → EXE → *Lizenz/Secrets (8)* → *Logging (9)* → **`create_app()` inkl.
DB-Backup/Migrationen (14)** → Migrationshinweis (15) → **Portprüfung (19)** →
Threads (20) → **`serve()` (22)** → `set_reuse_addr` → `bind` → `listen` → „Serving on“.

Damit ist die Aussage „Portprüfung erst nach DB-Arbeit“ **code-belegt** (14 vor 19).

---

## 2. TOCTOU – Beleg am tatsächlichen Code

### 2.1 Prüfung zuerst

```python
# manifest_launcher.py Z. 281–284
def port_in_use(port: int) -> bool:
    with closing(socket.socket(socket.AF_INET, socket.SOCK_STREAM)) as s:
        s.settimeout(0.3)
        return s.connect_ex(("127.0.0.1", port)) == 0
```

```python
# manifest_launcher.py Z. 502–512
if port_in_use(PORT):                     # <-- PRÜFUNG
    log.info("Server läuft bereits – öffne Browser")
    _signal_splash_close(); open_browser(); sys.exit(0)
threading.Thread(target=watchdog_loop, daemon=True).start()
threading.Thread(target=wait_for_ready_and_open_browser, daemon=True).start()
log.info("Starte Waitress auf %s:%s", HOST, PORT)
serve(app, host=HOST, port=PORT, threads=THREADS)   # <-- AKTION (bind)
```

### 2.2 Aktion danach / Ort des Zeitfensters

Das Zeitfenster liegt zwischen dem Rückkehrzeitpunkt von `connect_ex` (Z. 284) und dem
erfolgreichen `bind()` in Waitress (`server.py` Z. 243/364). Dazwischen liegen nur:
zwei `Thread.start()` (Z. 508–509), ein Log-Eintrag (Z. 511), `serve()`-Einstieg,
`Adjustments`, Dispatcher, `create_socket`, `set_reuse_addr`.

Messung auf dieser Maschine (isolierte Ports 5089–5096, sofort geschlossen):

| Messreihe | Dauer „check→bind“-Pfad |
|---|---|
| nur `socket()+setsockopt+bind+listen` | 0,10 / 0,12 / 0,76 ms |
| zzgl. 2 Threads + File-Log + Socket | **0,40 / 0,44 / 0,47 / 0,58 / 1,64 ms** |

Das reale Fenster ist also **≈ 0,5–2 ms** (konservativ: wenige Millisekunden).
Der `settimeout(0.3)` der Prüfung verlängert das Fenster nicht; er begrenzt nur die Prüfdauer.

### 2.3 Bedingungen für zwei gleichzeitige Treffer

Beide Prozesse müssen ihre Prüfung ausführen, **bevor** einer von beiden gebunden hat.
Das erfordert, dass die zeitliche Differenz ihrer Prüfzeitpunkte kleiner als das Fenster
(≈ 1–2 ms) ist. Da jeder Start vorher Sekunden in Lizenzprüfung/Secrets/`create_app()` verbringt,
ist die Differenz normalerweise so groß wie der Startversatz (Doppelklick: 100–300 ms) und
damit **zu groß**. Kollisionen werden begünstigt durch:

* skriptgesteuerte/nahezu gleichzeitige Starts (z. B. Installer-Postinstall + Nutzerklick,
  zwei Verknüpfungen, geplante Tasks, RDP-Sitzung + lokale Sitzung),
* stark schwankende Vorlaufzeiten (DB-Backup/Migration/Netzlatenz), die den Versatz
  zufällig auf ~0 verschieben,
* viele gleichzeitige Startversuche (je mehr, desto höher die Trefferchance).

### 2.4 Ergebnis

**Ein echtes TOCTOU-Zeitfenster existiert.** Es ist klein (Millisekunden), aber es gibt
keinerlei Atomarität, Mutex oder „create-exclusive“-Semantik. Wenn zwei Starts hineinfallen,
passieren beide die Prüfung; ob danach zwei Server laufen, entscheidet allein das
Bind-Verhalten von Windows (siehe Abschnitt 4). **Ein Nachweis, dass dieses Fenster in der
Produktion jemals getroffen wurde, existiert nicht** (siehe Abschnitt 3).

---

## 3. Logaussagen – Forensik

### 3.1 Logdatei

* Datei: **`C:\manifest_fallschirm\logs\manifest_launcher.log`**
  (227 940 Byte, letzte Änderung 12.12.2026 01:32:43)
* Die produktive Logdatei `C:\ProgramData\ManifestFallschirm\logs\manifest_launcher.log`
  enthält **keine** `Produktivstart`/`Serving on`-Zeilen (nur Alembic-Zeilen). Die Evidenz
  stammt daher aus der Repo-Installation (`pythonw.exe`), die denselben Launcher-Code ausführt.
* Das Log enthält **keine PID**. Eine Zuordnung zu Prozessen ist nur über die Reihenfolge möglich.

### 3.2 Die fraglichen Stellen (Zeilen 2865–2882)

Zitiert werden Zeitstempel und Meldung; das Log-Level (`[INFO]`) ist zur besseren Lesbarkeit
weggelassen. Die Zeilennummern entsprechen der Datei `manifest_launcher.log`.

```
2865  2026-06-03 17:00:55,290  MANIFeST OU – Produktivstart
2866  2026-06-03 17:00:55,593  Starte Waitress auf 0.0.0.0:5000
2867  2026-06-03 17:00:55,597  Serving on http://0.0.0.0:5000
2868  2026-06-03 17:00:57,132  Browser geöffnet: http://localhost:5000/pwa
2869  2026-06-03 17:01:47,614  Watchdog beendet Waitress: manual shutdown via pwa UI
2870  2026-06-03 17:04:15,433  MANIFeST OU – Produktivstart
2871  2026-06-03 17:04:15,750  Starte Waitress auf 0.0.0.0:5000
2872  2026-06-03 17:04:15,752  Serving on http://0.0.0.0:5000
2873  2026-06-03 17:04:17,277  Browser geöffnet: http://localhost:5000/pwa
2874  2026-06-03 17:08:02,501  MANIFeST OU – Produktivstart
2875  2026-06-03 17:08:02,802  Starte Waitress auf 0.0.0.0:5000
2876  2026-06-03 17:08:02,805  Serving on http://0.0.0.0:5000
2877  2026-06-03 17:08:04,346  Browser geöffnet: http://localhost:5000/pwa
2878  2026-06-03 17:09:44,845  Watchdog beendet Waitress: manual shutdown via pwa UI
2879  2026-06-06 11:07:21,846  MANIFeST OU – Produktivstart
2880  2026-06-06 11:07:22,140  Starte Waitress auf 0.0.0.0:5000
2881  2026-06-06 11:07:22,143  Serving on http://0.0.0.0:5000
2882  2026-06-06 11:07:23,682  Browser geöffnet: http://localhost:5000/pwa
```

Zwischen 2873 und 2874 existiert **keine** Zeile: kein „Server läuft bereits“, kein
„Watchdog beendet“, kein Fehler.

### 3.3 Antworten A–D

**A) Gab es zwei tatsächliche Startversuche?**
**Ja.** Zwei `Produktivstart`-Einträge (17:04:15 und 17:08:02) mit vollständiger Startsequenz.

**B) Gab es zwei erfolgreiche Bindings?**
**Ja, im Sinne von zwei erfolgreichen `bind+listen`-Vorgängen.**
Begründung aus dem Bibliothekscode: `waitress.serve()` gibt „Serving on“ **erst nach**
`create_server()` aus (`waitress/__init__.py` Z. 13 → Z. 15). `create_server` konstruiert
`TcpWSGIServer`, dessen `__init__` `set_reuse_addr()` (240), `bind_server_socket()` (243 →
`bind`, 362–364) und `accept_connections()` (249 → `listen`, 257–259) ausführt. Ein
`bind`-Fehler würde als Exception propagieren; die Zeile „Serving on“ würde nie erscheinen.
Zwei „Serving on“-Zeilen belegen also zwei erfolgreiche Bind-Vorgänge.

**C) Oder zwei normale Programmstarts zu unterschiedlichen Zeitpunkten?**
**Ja – das ist die durch die Daten gestützte Erklärung.** Die Starts liegen 3 min 47 s
auseinander. Entscheidend: beim zweiten Start wurde **`Starte Waitress` protokolliert**,
also lieferte `port_in_use(5000)` **False**. Ein laufender Waitress-Listener ist über
`127.0.0.1:5000` erreichbar (heute verifiziert: `connect_ex(...) = 0` gegen einen laufenden
Listener; Waitress-Backlog = 1024, `connection_limit` = 100, d. h. der Kernel nimmt die
Verbindung auch bei beschäftigter Anwendung an). Wäre die 17:04-Instanz um 17:08:02 noch
aktiv/listening gewesen, hätte die Prüfung True ergeben müssen. Sie ergab False ⇒ die erste
Instanz war zu diesem Zeitpunkt **nicht mehr erreichbar** (beendet oder Socket geschlossen).
Damit waren die beiden Bindings **nicht gleichzeitig**.

**D) Lässt sich daraus eine zweite aktive Waitress-Instanz ableiten?**
**Nein.** Das Log belegt zwei getrennte, erfolgreiche Serverstarts, aber **keine
Überlappung**. Es belegt außerdem, dass die 17:04-Instanz **ohne Watchdog-Log** endete –
das ist ein separates Anomalie-Muster (siehe 3.4), aber kein Nachweis paralleler Server.

### 3.4 Zusatzbefund: stille Prozessenden (nicht Watchdog)

Statistik der Datei: **27** Starts, **25** „Serving on“, **2** „läuft bereits“, **22**
„Watchdog beendet“. Genau **drei** Serving-Starts haben keinen Stop-Eintrag:

| Start | ohne Stop |
|---|---|
| 2026-05-22 17:08:48 | ja (nächster Start 19:45:07 meldet „Starte Waitress“, also Port frei) |
| 2026-06-03 17:04:15 | ja (nächster Start 17:08:02 meldet „Starte Waitress“) |
| 2026-06-06 11:07:21 | ja (kein weiterer Launcher-Start im Log) |

Ein normaler Watchdog-Beendigungspfad schreibt zuerst „Watchdog beendet …“ und ruft dann
`os._exit(0)`; der FileHandler flusht pro Record. Fehlt die Zeile, wurde der Prozess
**nicht über den Watchdog** beendet. Plausible Ursachen (alle ohne Logzeile):

* Task-Manager / „Prozess beenden“
* **`Flask_start_manifest.bat` Z. 45–49**: ermittelt per `netstat` die PID auf `0.0.0.0:5000`
  und führt `taskkill /PID … /F` aus (Entwickler-Skript, killt auch die Produktion!)
* **`restart.bat` Z. 45**: `taskkill /IM python.exe /F` (trifft Launcher, die über
  `python.exe`/BAT gestartet wurden)
* Abmeldung/Herunterfahren der Windows-Sitzung
* harter Prozessabbruch (Access Violation)

### 3.5 Grenzen der Log-Evidenz

* Keine PIDs → keine sichere Prozesszuordnung.
* Windows-Application-Log reicht nur bis **2026-11-27** zurück; für den 03.06. existieren
  keine Ereignisse (weder Crash noch Kill).
* CrashDumps vorhanden nur für `python.exe` am 08.12.2026 (nicht Juni, nicht Launcher).
* `http_requests.log` enthält **keine Datumsangabe** (nur `HH:MM:SS`) und beginnt heute
  um 02:02:39 → für den 03.06. nicht auswertbar.
* Die ProgramData-Logdatei enthält keine Launcher-Startzeilen.

---

## 4. SO_REUSEADDR – Belegprüfung

### 4.1 Wird SO_REUSEADDR gesetzt? Von wem?

**Ja, durch Waitress selbst.** In der tatsächlich verwendeten Bibliothek
(`waitress==3.0.2`, sowohl im `venv` als auch in der installierten
`runtime\python\Lib\site-packages\waitress`) gilt:

| Datei | Zeile | Code |
|---|---|---|
| `waitress/server.py` | 240 | `self.set_reuse_addr()` (vor `bind_server_socket()`, Z. 243) |
| `waitress/server.py` | 257–259 | `accept_connections()` → `self.socket.listen(backlog)` |
| `waitress/wasyncore.py` | 339–348 | `setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, getsockopt(...) | 1)` |

Der Launcher übergibt keinen abweichenden `socket_options`-Parameter
(`serve(app, host=…, port=…, threads=6)`), daher bleibt der Waitress-Default aktiv.

### 4.2 Effekt unter Windows (Herstellerquelle)

Microsoft Learn, „Using SO_REUSEADDR and SO_EXCLUSIVEADDRUSE“:

> „The SO_REUSEADDR socket option allows a socket to forcibly bind to a port in use by
> another socket. […] Once the second socket has successfully bound, the behavior for all
> sockets bound to that port is indeterminate.”

und weiter:

> „As long as SO_REUSEADDR socket option can be used to potentially hijack a port in a
> server application, the application must be considered to be not secure.”

Die Doku erläutert zudem, dass der Default (ohne Optionen) einen zweiten Bind mit Fehler
ablehnt, `SO_REUSEADDR` aber genau die Hijacking-Semantik freischaltet. (Nuance: bei
**unterschiedlichen Benutzerkonten** gelten zusätzliche Einschränkungen, wenn der erste
Socket keine Option setzt; Waitress setzt sie jedoch selbst.)

### 4.3 Empirischer Test auf dieser Maschine (Windows, Python 3.14)

Isolierte Loopback-Ports, sofort geschlossen, Port 5000 unberührt:

| Test | Ergebnis |
|---|---|
| Erst-Socket **ohne** `SO_REUSEADDR` + zweiter Socket **ohne** → zweiter `bind` | **WinError 10048** („nur einmal verwendbar“) |
| Erst-Socket **mit** `SO_REUSEADDR` + zweiter Socket **mit** → zweiter `bind` | **OK** (beide gebunden, Erst-Socket im `listen`) |
| Zwei **verschiedene Prozesse**, beide mit `SO_REUSEADDR` → zweiter `bind` | **OK** |
| Dauer des Bind-Pfads | 0,10–0,76 ms (nackt), 0,40–1,64 ms inkl. Threads/Log |

### 4.4 Schlussfolgerung zu SO_REUSEADDR

**Nachgewiesen:** Waitress setzt `SO_REUSEADDR`; unter Windows erlaubt das einem zweiten
Prozess das Binden desselben Ports, auch wenn der erste bereits lauscht. Wenn also zwei
Starts das TOCTOU-Fenster treffen, können **beide** Server erfolgreich binden und parallel
laufen. Die Behauptung „SO_REUSEADDR ermöglicht Doppel-Bind unter Windows“ ist damit
**Fakt, nicht Vermutung**.

**Nicht nachgewiesen:** dass dieser Fall in der Produktion eingetreten ist. Laut Abschnitt 3
spricht die Portprüfung des zweiten Starts dagegen (erste Instanz nicht erreichbar).

---

## 5. Tatsachen vs. Vermutungen

### 5.1 Nachgewiesene Fakten

| Nr. | Fakt | Beleg |
|---|---|---|
| F1 | Lizenz-/Secret-Prüfung und Secret-Datei-Schreiben laufen **vor** der Portprüfung | `manifest_launcher.py` 259–260 vs. 502 |
| F2 | `create_app()` inkl. DB-Backup + Migrationen läuft **vor** der Portprüfung | 467–475 vs. 502; `app/__init__.py` 431–441; `db_migrations.py` 29–78 |
| F3 | Portprüfung ist ein einmaliger TCP-`connect_ex`, danach folgt `serve()` ohne Sperre | 281–284, 502–512 |
| F4 | Ein TOCTOU-Fenster existiert; gemessene Breite ≈ 0,5–1,6 ms | Codepfad + Messung (2.2) |
| F5 | Waitress setzt `SO_REUSEADDR` vor `bind` | `waitress/server.py` 240; `wasyncore.py` 339–348 |
| F6 | Windows erlaubt mit `SO_REUSEADDR` einen zweiten Bind auf denselben, bereits lauschenden Port | MS-Learn-Doku + Experiment (4.2/4.3), auch prozessübergreifend |
| F7 | Im Log existieren zwei Startversuche und zwei erfolgreiche Bindings (17:04:15, 17:08:02) | `manifest_launcher.log` 2870–2876 |
| F8 | Der zweite Start passierte die Portprüfung („Starte Waitress“), d. h. die erste Instanz war um 17:08:02 über `127.0.0.1:5000` **nicht erreichbar** | Log 2875 + verifiziertes `connect_ex`-Verhalten |
| F9 | Drei Serving-Starts enden ohne Watchdog-Log (22.05., 03.06., 06.06.) | Abschnitt 3.4 |
| F10 | Es existieren Entwickler-Skripte, die den Prozess auf Port 5000 bzw. alle `python.exe` hart beenden | `Flask_start_manifest.bat` 45–49; `restart.bat` 45 |
| F11 | Keine Hinweise auf DB-Sperrfehler in den vorhandenen Logs | Suche `database is locked`/`OperationalError` → 0 Treffer |

### 5.2 Vermutungen (nicht belegt)

| Nr. | Vermutung | Status |
|---|---|---|
| V1 | Zwei Waitress-Instanzen liefen **jemals gleichzeitig** in der Produktion | **nicht belegt**; Log spricht dagegen |
| V2 | Die stillen Prozessenden (F9) wurden durch Task-Manager/Skripte/Sitzungsende verursacht | plausibel, nicht belegbar (keine Event-Log-/PID-Daten) |
| V3 | Parallele `create_app()`-Läufe hätten bereits zu Störungen geführt | keine Spur in Logs; theoretisch möglich (SQLite-Locking), praktisch nicht nachgewiesen |
| V4 | Ein Doppelklick eines Menschen kann das ms-Fenster treffen | möglich, aber unwahrscheinlich; begünstigt bei skriptgesteuerten/nahezu simultanen Starts |

### 5.3 Korrektur zum Vorgängerbericht

Die Formulierung im Bericht `waitress_single_instance_analysis.md`,
die Logzeilen seien ein „praktischer“ Beleg für zwei gleichzeitig gebundene Server, ist
**nicht haltbar**. Zutreffend ist:

* Zwei erfolgreiche **Bindings** sind belegt (F7).
* Eine **Überlappung** ist nicht belegt und durch F8 sogar unwahrscheinlich.
* Die eigentlich belegte Anomalie ist das **stille Ende** der ersten Instanz (F9) –
  verursacht wahrscheinlich durch externe Kills (F10), nicht durch einen Doppelstart.

---

## 6. Bewertung A / B / C

**Gesamtbewertung: Kategorie B – plausibles Risiko, aber kein Nachweis.**

Begründung:

1. **Mechanismus ist real (F4–F6):** TOCTOU-Fenster existiert, Windows erlaubt mit
   `SO_REUSEADDR` den Doppel-Bind. Wenn zwei Starts das Fenster treffen, ist die
   Parallelausführung technisch möglich.
2. **Eintritt ist nicht nachgewiesen (F7–F10):** Die einzigen konkreten Logstellen zeigen
   zwei getrennte Starts, deren zweiter die Portprüfung als „frei“ erkannte. Das ist mit
   einem stillen Ende der ersten Instanz erklärbar und spricht gegen Gleichzeitigkeit.
3. **Teilbefund mit Kategorie A:** Dass ein zweiter Start **vor** der Portprüfung Secrets
   schreibt und `create_app()` mit DB-Backup/Migrationen ausführt, ist code-belegt (F1/F2).
   Das ist aber kein Beweis für zwei Waitress-Server, sondern ein eigener, realer Risikopfad.
4. **Die frühere Log-Interpretation allein wäre Kategorie C** (Überschätzung): aus zwei
   „Serving on“-Zeilen im Abstand von 3:47 min lässt sich keine zweite aktive Instanz ableiten.

Kurz: **Nicht „praktisch nachgewiesen“ (A), aber auch nicht zu vernachlässigen (C) → B.**

---

## 7. Empfehlung zur ACT-Umsetzung

**Ja, eine ACT-Umsetzung ist gerechtfertigt – aber mit anderer Begründung und Priorität
als im Vorgängerbericht.**

Begründung:

* **Primär (bewiesen):** Jeder Zweitstart schreibt Secrets und führt DB-Backup/Migrationen
  vor der Portprüfung aus (F1/F2). Das ist unabhängig vom TOCTOU-Fall real und trifft die
  produktive Datenbank. Zusätzlich ist ein `serve()`-Fehler unsichtbar (kein `try/except`)
  und es gibt keine PID-Diagnose.
* **Sekundär (defensiv):** Der Mutex schließt das ms-Fenster (F4–F6) vollständig und kostet
  wenig. Er ist die einzige Maßnahme, die auch bei SO_REUSEADDR-Doppel-Bind sicher sperrt.
* **Nicht als Begründung verwenden:** „Das Log beweist zwei parallele Server“. Diese Aussage
  ist nach der Verifikation nicht tragfähig.

Empfohlene Reihenfolge für die ACT-Phase (Details siehe Vorgängerbericht, Abschnitt 6):

1. **Guard vor Secrets/`create_app`** (Named Mutex, `Global\…`, Fallback `Local\…`) –
   verhindert die bewiesenen DB-/Secret-Nebeneffekte.
2. **Zweitstart-Handoff** mit `/pwa/health`-Prüfung; bei belegtem Port ohne MANIFeST-Marker
   klare Meldung statt stillem Browserstart.
3. **`serve()`-Fehler sichtbar machen** und PID/Mutex-Status loggen.
4. **Außerhalb des Launchers:** blinde `taskkill`-Aufrufe in Entwickler-Skripten
   (`Flask_start_manifest.bat`, `restart.bat`) entschärfen bzw. auf Dev-Prozesse begrenzen –
   sie sind eine belegte Ursache stiller Produktionsabschaltungen (F10).
5. Test/Akzeptanz: Zweitstart darf **kein** neues DB-Backup erzeugen, erster Prozess behält
   PID/Port, Health-Handoff funktioniert, Kill-Test erlaubt sofortigen Neustart.

Offene Punkte, die auch nach der ACT-Phase nur empirisch geklärt werden können:

* Ob auf Kundensystemen tatsächlich Doppel-Binds auftreten (dann wäre die Bewertung A).
* Ob die stillen Prozessenden ausschließlich durch Skripte/Sitzungsende entstehen.

---

## 8. Durchführungshinweis

Für diese Verifikation wurden **keine Dateien außer diesem Bericht** angelegt oder geändert.
Das Socket-Experiment nutzte ausschließlich unbenutzte Loopback-Ports (5087–5099), die
sofort geschlossen wurden; Port 5000 und die laufende Anwendung blieben unberührt.





