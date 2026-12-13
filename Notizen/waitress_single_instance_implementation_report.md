# Implementierungsbericht: Single-Instance-Schutz (Produktion)

Datum: 2026-12-12
Grundlage: `Notizen/waitress_single_instance_analysis.md` und
`Notizen/waitress_single_instance_verification.md`
Umfang: ausschließlich Produktions-Startlogik; keine Änderungen an Installer, VBS/BAT,
Splash, Verknüpfungen, `run.py`, Rechnungslogik oder Datenbankschema.

---

## 1. Geänderte Dateien

| Datei | Änderung |
|---|---|
| **neu** `app/helpers/single_instance.py` | Named-Mutex-Guard, Health-Check/handoff, MessageBox-/Browser-Helfer |
| `manifest_launcher.py` | Logging vor den Guard gezogen; Guard **vor** `_apply_runtime_secrets()`/`create_app()`; Port-Prüfung auf Handoff umgestellt; `serve()` mit `try/except OSError`; `release()` in Watchdog/`finally`; Mutex-Name scoped über Runtime-Home; kurzer Retry bei stale Mutex |
| `tests/test_installer_hardening.py` | Fake-Modul `app.helpers.single_instance` für die bestehenden Launcher-Subprozess-Tests; `SystemExit` des Port-Zweigs tolerieren |
| `tests/test_neutral_offline_install.py` | Splash-Test an neuen Guard-/Handoff-Pfad angepasst |
| **neu** `tests/test_single_instance_guard.py` | 13 Unit-Tests (Mutex, Scope, Health-Check, Handoff, Hard-Kill-Freigabe) |
| **neu** `tests/test_launcher_single_instance.py` | 5 Integrations-/Struktur-Tests (Reihenfolge, Logmeldungen, Zweitstart ohne DB/Secret/Waitress, Burst, Neustart) |

Nicht geändert: `installer/inno/*.iss`, `start_manifest_prod.vbs`, `start_manifest_prod.bat`,
`splash.hta`, Shortcuts, `run.py`, Flask-Dev-Skripte, Datenbank, Rechnungen.

---

## 2. Umgesetzte Schutzmechanismen

### 2.1 Windows-Named-Mutex (autoritativ)

* Name: `Global\MANIFeST-OU-Server-5000-<sha256(runtime_home)[:12]>`
  * Bindung an das **Runtime-Home** (= Installation/Datenbasis). Alle Starts derselben
    Installation (produktiv `%ProgramData%\ManifestFallschirm`) nutzen denselben Mutex.
  * Vorteil: Dev-/Test-Instanzen mit anderem Runtime-Home blockieren die Produktion nicht
    und umgekehrt; Tests bleiben isoliert.
* `CreateMutexW(None, False, name)` + `ERROR_ALREADY_EXISTS` (183) ⇒ „läuft bereits“.
* Kein Lockfile, keine PID-Datei, keine Registry: Windows gibt das Objekt beim Prozessende
  automatisch frei (auch nach Absturz/Kill) – keine Stale-Locks.
* `ERROR_ACCESS_DENIED` (5, z. B. anderer Benutzer/Namespace) wird fail-safe behandelt:
  `OpenMutexW` prüft Existenz; ist das Objekt nachweisbar, gilt „läuft bereits“. Ist nur der
  `Global\`-Namespace gesperrt, Fallback auf `Local\…` mit demselben Suffix.

### 2.2 Health-Check + Handoff

* Zweitstart prüft `GET http://127.0.0.1:5000/pwa/health` (Timeout 1 s) auf
  `status == 200` und `{"ok": true}`.
* Erfolg ⇒ Browser auf `http://localhost:5000/pwa` öffnen, Log „Handoff durchgeführt“, Exit 0.
* Kein Health ⇒ MessageBox: „MANIFeST OU läuft bereits, antwortet aber nicht …“,
  Exit 2. Kein stilles Browser-Öffnen auf eine Fremdanwendung mehr.
* Port-Prüfung bleibt als **sekundäre** Validierung erhalten: belegter Port ohne
  MANIFeST-Health ⇒ Meldung „Port 5000 ist bereits durch ein anderes Programm belegt“,
  Exit 2; mit Health ⇒ Handoff.

### 2.3 Stale-Mutex-Retry nach hartem Prozessende

Ist der Mutex belegt, aber keine MANIFeST-Antwort vorhanden, wartet der Starter bis zu 2 s
und versucht die Akquisition erneut (250-ms-Schritte). Damit funktioniert der Neustart
unmittelbar nach einem harten Kill; im Normalfall (laufende Instanz antwortet) entsteht
keine Verzögerung.

### 2.4 Logging (neu ergänzt)

Vor dem Guard konfiguriert, damit auch der Abbruchpfad protokolliert wird. Neue/erweiterte
Meldungen:

* `Single-Instance-Mutex erhalten (<Name>) – Start freigegeben (PID <pid>, EXE <pfad>)`
* `Bestehende MANIFeST-Instanz erkannt (<Mutex>, PID <pid>) – kein Start`
* `Handoff durchgeführt: Browser auf bestehende Instanz geöffnet`
* `Handoff fehlgeschlagen: bestehende Instanz antwortet nicht (Exit 2)`
* `Mutex belegt, aber keine MANIFeST-Antwort – prüfe auf gerade beendeten Vorgänger`
* `Port 5000 ist belegt – prüfe bestehende MANIFeST-Instanz`
* `Port 5000 ist belegt, aber keine MANIFeST-Instanz antwortet – Start abgebrochen`
* `Waitress konnte Port 5000 nicht binden` (+ `log.exception`) und sichtbare MessageBox
* `Single-Instance-Guard konnte nicht initialisiert werden` (+ Exit 4)

---

## 3. Tatsächliche Startreihenfolge nach der Änderung

```
VBS / EXE (unverändert, unsichtbar)
  └─ manifest_launcher.py
       1. Imports (inkl. neuer app.helpers.single_instance)
       2. Runtime-Home/Logpfade, Logging aktivieren
       3. **Single-Instance-Guard akquirieren** (Named Mutex, Runtime-Home-scoped)
            ├─ belegt + Health ok   → Handoff (Browser), Exit 0
            ├─ belegt + Health fail → 2-s-Retry (stale Mutex) → sonst Meldung, Exit 2
            └─ frei                 → Log „Start freigegeben“
       4. Lizenz-/Secret-Prüfung inkl. Secret-Datei-Schreiben (_apply_runtime_secrets)
       5. create_app() inkl. DB-Backup, Alembic-Upgrade, Startup-Migrationen, create_all
       6. Migrationshinweis (MessageBox nur bei Bedarf)
       7. __main__: sekundäre Port-Prüfung (Handoff/Fehlermeldung)
       8. Watchdog-/Readiness-Thread
       9. waitress.serve(0.0.0.0:5000, threads=6)
      10. finally: Mutex freigeben; Watchdog/Shutdown ebenfalls Release
```

Damit liegt die Entscheidung **vor** Secrets, DB-Backup, Migrationen und Waitress.
Ein Zweitstart berührt weder Secret-Datei noch Datenbank und startet keinen zweiten Server.

---

## 4. Testergebnisse

### 4.1 Automatisierte Tests (alle ausgeführt, Windows, Python 3.14)

| Testdatei | Ergebnis | Inhalt |
|---|---|---|
| `tests/test_single_instance_guard.py` | **13 passed** | Acquisition/Release, Prozess-übergreifende Sperre, Scope-Namen, Hard-Kill-Freigabe, Health-Check ok/500/`ok:false`/kein Listener, Handoff ok/unerreichbar/Browser-Fehler, Nicht-Windows-No-op |
| `tests/test_launcher_single_instance.py` | **5 passed** | AST-Reihenfolge Guard < Secrets < `create_app` < `serve`; Logmeldungen; Integration: Erststart + 3 sequenzielle + 3 parallele Zweitstarts ohne DB-/Backup-/Secret-/Waitress-Änderung; Produktionsmodus: Zweitstart verändert Secrets-Datei nicht; Neustart nach hartem Kill |
| `tests/test_installer_hardening.py` | **24 passed** | Launcher-Hardening/Produktions-Bytecode, Lizenzprüfung, Startskript-/VBS-Verifikation (mit Fake-Guard für die Subprozess-Tests) |
| `tests/test_neutral_offline_install.py` | **28 passed** | Installer-/Staging-/Splash-Logik (angepasster Splash-Test) |
| `tests/test_installer_build_integration.py` | passed | Build-Skript-Integration |
| `tests/test_hta_splash.py` | passed | Splash-HTA |
| `tests/test_invoice_filename_service.py` | **13 passed** | Regression: Rechnungs-Dateinamen unverändert |
| `tools/test_nuitka_packaging.py` | **7 passed, 54 subtests** | Nuitka-Stage-/Native-Transformationsprüfungen (ohne echten Compilerlauf) |

Zusammenfassung der fokussierten Suite:
`test_single_instance_guard + test_launcher_single_instance` → **18 passed**;
erweiterte Installer-/Staging-Suite → **93 passed**.

### 4.2 Explizit geprüfte Kriterien

| Kriterium | Nachweis |
|---|---|
| kein zweites DB-Backup | Integrationstest: Backup-Liste vor/nach Zweitstart identisch (3 sequenzielle + 3 parallele Starts) |
| keine zweite Migration | DB-Datei (`mtime_ns`, Größe) nach Zweitstart unverändert; Guard liegt vor `create_app` (AST-Test) |
| keine zweite Secret-Datei-Schreibung | Produktionsmodus-Test: Bytes und `mtime_ns` der `auth_config.json` unverändert |
| keine zweite Waitress-Instanz | Fake-`serve`-Marker: Anzahl nach Zweitstart unverändert, auch im 3-fachen Burst |
| Startreihenfolge | AST-Test: `acquire_instance_guard` < `_apply_runtime_secrets` < `create_app` < `serve` |
| Neustart nach regulärem Ende | Integrationstest: Stop-Flag → Prozess 0 → Neustart startet Waitress erneut |
| Neustart nach hartem Prozessende | Unit-Test (Mutex-Freigabe) + Integrationstest (`kill()` → Neustart erreicht `serve`) |
| reale Datenbank unberührt | Repo-DB `C:\manifest_fallschirm\data\manifest.db` vor/nach Tests unverändert (991 232 Byte, 15:35:27); ProgramData-DB unverändert (11.12.2026 14:51:35); alle Tests nutzten `MANIFEST_DB_PATH` im Temp-Verzeichnis |

### 4.3 Build-/Toolchain-Prüfung

* `harden_installer_stage.production_launcher/production_app` weiterhin erfolgreich
  (AST-Anker `MANIFEST_ENV`, `_IS_DEV`, `if not _IS_DEV:` unverändert) – 24 Tests.
* Neues Modul wird durch die bestehende Pipeline erfasst: `build_offline_compiled_installer_zip.ps1`
  kompiliert `app/**` per `compileall -b`; `verify_stage` erlaubt `app/**.pyc`.
* **Nicht ausgeführt:** vollständiger Inno-Setup-Lauf und Nuitka-Compilerlauf
  (kein Nuitka-Toolchain in dieser Umgebung; vollständiger Installer-Build benötigt
  `build_offline_compiled_installer_zip.ps1` und mehrere Minuten Laufzeit).
  Die installierte `manifest_launcher.exe` (12.12.2026 01:48) wurde **nicht** neu gebaut.

---

## 5. Explizit geprüfte Szenarien

| Szenario | Vorgehen | Ergebnis |
|---|---|---|
| **Erster Start** | Integrationslauf (Kopie des Launchers, Temp-DB/-Runtime, Fake-Waitress): Warmup + Erststart mit gehaltenem `serve` | Start erreicht Waitress; DB/Migrationen/Backup laufen normal |
| **Zweiter Start bei laufender Instanz** | 3 sequenzielle Zweitstarts, gleicher Runtime-Home | Exit 0 (Handoff), keine DB-/Backup-/Secret-/Waitress-Änderung |
| **Mehrfacher Doppelklick** | 3 parallele Zweitstarts (Burst) | alle Exit 0, keine DB-/Backup-/Secret-/Waitress-Änderung |
| **Produktionsmodus + Secrets** | `MANIFEST_ENV=production`, gültige (gepatchte) Lizenz, Temp-Secrets; Erststart schreibt Secrets, Zweitstart bei laufender Instanz | Secret-Datei (Bytes + mtime) unverändert, DB unverändert, kein zweiter `serve` |
| **Neustart nach regulärem Beenden** | Stop-Flag → Prozess endet 0 → neuer Start | Neustart erreicht Waitress erneut |
| **Neustart nach hartem Prozessende** | `Popen.kill()` der ersten Instanz → sofortiger Neustart | Mutex wird vom OS freigegeben; Retry-Pfad greift; Neustart erreicht Waitress |
| **Health-Check real** | `is_manifest_health_ok("http://127.0.0.1:5000/pwa/health")` gegen den aktuell laufenden Dev-Server (read-only) | `True` – Handoff-Zielerkennung funktioniert gegen echte MANIFeST-Instanz |
| **Reale Daten unberührt** | Vor/Nach-Vergleich der DB-Dateien (Repo + ProgramData) und Portinhaber | unverändert (siehe 4.2) |

---

## 6. Nicht getestete Szenarien

| Szenario | Grund |
|---|---|
| Start über die **installierte** `manifest_launcher.exe` | EXE ist noch der alte Build; Neubau/Reinstall stand nicht im Umfang |
| Echter Browser: „Browser bereits geöffnet“, „Browser geschlossen, Waitress läuft weiter“ | Port 5000 war durch einen laufenden Dev-Server belegt; echte Browser-Interaktion hätte sichtbare Fenster geöffnet |
| Realer Doppelklick durch einen Menschen (Timing) | nur simuliert (sequenziell + parallel) |
| Vollständiger Inno-Setup-Build | aufwändiger Stage-/ZIP-Build; Build-Transform und Verify separat geprüft |
| Vollständiger Nuitka-Compilerlauf | Nuitka-Toolchain in dieser Umgebung nicht verfügbar |
| Mehrbenutzer-/RDP-Betrieb (`Global\`-Mutex über Sitzungen) | nur Einzelbenutzerumgebung vorhanden |
| `ERROR_ACCESS_DENIED`-/`Local\`-Fallback | Code vorhanden, auf dieser Maschine nicht provozierbar |
| Watchdog-Disconnect nach echtem Browser-Schließen | erfordert laufende Produktionsinstanz + Browser |

---

## 7. Risiken / Restrisiken

| # | Risiko | Bewertung / Gegenmaßnahme |
|---|---|---|
| R1 | **Installierte EXE ist noch alt** – der Schutz ist erst nach Neubau + Reinstall aktiv | Deployment-Hinweis: `manifest_launcher.exe` über die bestehende Pipeline neu bauen und installieren; erst danach greift der Guard im Feld |
| R2 | Mutex ist an das **Runtime-Home** gebunden | Bewusst: gleiche Installation ⇒ gleicher Mutex. Eine zweite Kopie mit anderem Runtime-Home wird nicht am Mutex, aber weiterhin an Port 5000 + Health-Check gestoppt (kein zweiter Server). Unterschiedliche DBs könnten bei freiem Port initialisiert werden – nur wenn die erste Instanz nicht läuft |
| R3 | `Global\`-Mutex über Benutzerkonten/RDP | Fail-safe: bei `ACCESS_DENIED` wird ein nachweisbares Objekt als „läuft bereits“ gewertet; nur bei gesperrtem Namespace erfolgt `Local\`-Fallback. Im Extremfall (zwei Benutzer, kein Global-Zugriff) bleibt der Port-Check als zweite Barriere |
| R4 | Stale-Mutex nach Hard-Kill | 2-s-Retry vor der Fehlermeldung; im Test verifiziert. Danach bewusste Meldung statt Blindstart |
| R5 | Health-Check kann fremde Anwendung mit identischem `{"ok":true}` für MANIFeST halten | Sehr unwahrscheinlich (Pfad `/pwa/health`); im Zweifel wird nur der Browser geöffnet, kein zweiter Server gestartet |
| R6 | MessageBox in session-0/nicht-interaktiver Umgebung sichtbar? | Fallback: Exit-Code 2/3/4 + Logeintrag; Splash wird geschlossen |
| R7 | Logging wurde vor die Lizenzprüfung gezogen | Bei nicht schreibbarem Logpfad scheitert der Start früher als bisher; derselbe Fehlerfall existierte bereits (FileHandler), nur zu einem späteren Zeitpunkt |
| R8 | `run.py`-Dev-Server bleibt ungeschützt | Bewusst unverändert; belegt Port 5000, Prod-Start erkennt ihn per Health und übergibt (bisheriges Verhalten). Kein zweiter Server |
| R9 | Testumgebung: Port 5000 durch Dev-Server belegt | Integrationstest patcht den Port-Check im Test-Wrapper; der reale `connect_ex`-Pfad wurde separat gegen einen laufenden Listener verifiziert |
| R10 | Nuitka-/Installer-Vollbuild nicht ausgeführt | Build-Transformation und Stage-Verify sind getestet; vor Auslieferung ist ein echter Build inkl. Smoke-Test erforderlich |

---

## 8. Deployment-Hinweise

1. Änderungen committen (`manifest_launcher.py`, `app/helpers/single_instance.py`, Tests, dieser Bericht).
2. `manifest_launcher.exe` neu bauen (bestehende Nuitka-/Installer-Pipeline, unveränderte `.iss`).
3. Installer-Paket erzeugen und auf einem Testsystem installieren.
4. Smoke-Test: erster Start → zweiter Doppelklick → Browser zeigt bestehende Instanz; Log enthält
   „Single-Instance-Mutex erhalten“ und „Bestehende MANIFeST-Instanz erkannt“; im DB-Backup-Ordner
   entsteht **kein** zusätzliches Backup; `auth_config.json` behält mtime.
5. Prozess per Task-Manager beenden → sofortiger Neustart muss funktionieren.



