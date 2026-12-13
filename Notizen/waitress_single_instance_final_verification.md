# Abschlussverifikation: Single-Instance-Schutz (Produktion)

Datum: 2026-12-12
Gegenstand: bereits implementierter Single-Instance-Schutz; **keine Änderungen** vorgenommen.
Grundlage: aktueller Arbeitsstand von `manifest_launcher.py`, `app/helpers/single_instance.py`,
`app/__init__.py`, `app/helpers/db_migrations.py`, Waitress-Bibliothek, Installer-/Build-Skripte.

Zeilenangaben beziehen sich auf den geprüften Arbeitsstand (können sich nach künftigen
Änderungen verschieben). Keine Implementierung, kein Commit, kein Push.

---

## 1. Tatsächliche Reihenfolge (nachgewiesen am Code)

| # | Schritt | Datei | Funktion / Stelle | Zeile |
|---|---|---|---|---|
| 1 | **Launcher-Start** | installierte `start_manifest_prod.vbs` | `shell.Run … manifest_launcher.exe, 0, False` | 77 |
| 1a | Launcher-Modul / `__main__` | `manifest_launcher.py` | `if __name__ == "__main__":` / `log.info("MANIFeST OU – Produktivstart")` | 564 / 565 |
| 2 | **Logging-Initialisierung** | `manifest_launcher.py` | `logging.basicConfig(..., FileHandler(LOG_FILE))` | 106–111 |
| 3 | **Single-Instance-Guard / Mutex-Acquire** | `manifest_launcher.py` → `app/helpers/single_instance.py` | `_instance_guard = acquire_instance_guard(get_runtime_home_dir())`, `_instance_guard.acquire()`; `CreateMutexW` in `_try_create_mutex` | **120–121**; helper 132 ff., `CreateMutexW` 88 |
| 4 | **Health-Check / Handoff** | `manifest_launcher.py` → helper | `is_manifest_health_ok(HEALTH_URL, timeout=0.5)`; `handoff_to_existing_instance(OPEN_URL, HEALTH_URL)`; helper `is_manifest_health_ok` / `handoff_to_existing_instance` | **125 / 143**; helper 206 / 251 |
| 4a | Port-Zweig (sekundär) | `manifest_launcher.py` | `if port_in_use(PORT):` … `handoff_to_existing_instance(...)` | 567 / 571 |
| 5 | **`_apply_runtime_secrets()`** | `manifest_launcher.py` | Aufruf im Modul | **335** (Definition 263) |
| 5a | Secret-Datei schreiben | `manifest_launcher.py` | `_persist_runtime_secrets(...)` → `open(cfg_path, "w")` | 311 / 321 (Def. 247, Write 250) |
| 6 | **`create_app()`** | `manifest_launcher.py` → `app/__init__.py` | `app = create_app()` (bzw. 539 mit Auswahl); Def. `create_app` | **533 / 539**; app 120 |
| 7 | **Datenbankbackup** | `app/__init__.py` → `app/helpers/db_migrations.py` | `run_safe_startup_migrations(...)`; Backup-Anlage | app **435**; migrations 17 ff., Backup **51–67** |
| 8 | **Datenbankmigration** | `app/helpers/db_migrations.py` | `BEGIN IMMEDIATE`; `command.upgrade(config, "heads")`; `run_startup_migrations()`; `create_all` | **29 / 74 / 76 / 78** |
| 9 | **Portprüfung** | `manifest_launcher.py` | `if port_in_use(PORT):` (Def. 345) | **567** |
| 10 | **`waitress.serve()`** | `manifest_launcher.py` | `serve(app, host=HOST, port=PORT, threads=THREADS)` | **598** |

**Reihenfolgebeleg (Quelltext):** Guard 120/121 → Secrets 335 → `create_app` 533 →
Portprüfung 567 → `serve` 598. DB-Backup/Migrationen liegen innerhalb von `create_app`
(app 435 → migrations 51–78), also nach dem Guard.

**Beleg für die gehärtete Produktions-/EXE-Variante:** `production_launcher()` und
`native_launcher()` wurden auf den aktuellen Quelltext angewendet und anschließend per AST
ausgewertet:

```
production_launcher: guard 120 < secrets 334 < create_app 528 < serve 593  → ordered True
native_launcher:     guard 125 < secrets 339 < create_app 533 < serve 598  → ordered True
```

Die Transformation entfernt nur Dev-/Lizenzzweige; der Guard bleibt **vor** Secrets,
`create_app` und `serve` erhalten.

---

## 2. Nachweis der Vor-DB-Sperre

**Code-Reihenfolge:** `create_app()` (533/539) und damit `run_safe_startup_migrations()`
(app 435 → migrations 29–78) liegen **hinter** dem Guard (120/121). Ein Zweitstart, der den
Mutex nicht erhält, erreicht `sys.exit(...)` bei Zeile 151, **bevor** Zeile 335 (Secrets) und
Zeile 533 (DB) ausgeführt werden.

**Laufzeitnachweis (Tests):**
* Integrationstest mit realer Mutex-Sperre: drei sequenzielle und drei parallele Zweitstarts
  bei laufender erster Instanz → **kein** neues Backup, DB-Datei (`mtime_ns`, Größe)
  unverändert, kein zusätzlicher `serve`-Aufruf.
* Produktionsmodus-Test: Zweitstart bei laufender Instanz → DB unverändert.
* AST-Test: `acquire_instance_guard` < `_apply_runtime_secrets` < `create_app` < `serve`.
* Reale Datenbanken blieben unberührt; alle Tests verwendeten `MANIFEST_DB_PATH` in Temp.

**Ergebnis:** Die Sperre greift **vor** DB-Backup und Migrationen.

---

## 3. Nachweis der Vor-Secret-Sperre

**Code-Reihenfolge:** Guard 120/121 liegt vor `_apply_runtime_secrets()` (335).
Die Secret-Schreibvorgänge (`_persist_runtime_secrets`, Aufrufe 311/321, Datei-Write 250)
liegen innerhalb von `_apply_runtime_secrets` und damit **hinter** dem Guard.

**Laufzeitnachweis:** Produktionsmodus-Integrationstest (`MANIFEST_ENV=production`, gültige
gepatchte Lizenz, Temp-Secrets): Erste Instanz schreibt/aktualisiert die Secrets-Datei;
ein Zweitstart bei laufender Instanz lässt **Bytes und `mtime_ns` unverändert** und erreicht
`_apply_runtime_secrets` nicht.

**Ergebnis:** Die Sperre greift **vor** jedem Secret-Lesen/-Schreiben.

---

## 4. Umgehungspfade (projektweit geprüft)

### 4.1 Produktive Startpfade (installiert) – alle über den Guard

| Pfad | Beleg | Guard? |
|---|---|---|
| Startmenü/Desktop-Verknüpfung → `start_manifest_prod.vbs` → `manifest_launcher.exe` | Shortcut-Auslesung; installierte VBS Z. 65–77 | **ja** |
| Installer-Postinstall → `start_manifest_prod.vbs` | `.iss` Z. 102 | **ja** |
| `start_manifest_prod.bat` → `manifest_launcher.exe` | installierte BAT Z. 18–34 (Env), Startbefehl `manifest_launcher.exe` | **ja** |
| Direktaufruf `manifest_launcher.pyc` (non-native) | gleicher Code | **ja** |
| Taskbar-Pin | `pin_taskbar.ps1` → VBS | **ja** |
| Deinstallation | `POST /pwa/runtime/shutdown` + Warten auf Portfreigabe | nur Stop |

**Nachweis „keine alternativen Startartefakte installiert“:**

* Installiertes Wurzelverzeichnis enthält nur:
  `manifest_launcher.exe`, `start_manifest_prod.bat`, `start_manifest_prod.vbs`,
  `splash.hta`, `requirements.txt`, `error_response.html`, `native-build-manifest.json`,
  Uninstaller. **Kein** `run.py`, keine `Flask_start_*.bat`, kein `setup_start_manifest.bat`,
  kein `start_manifest_waitress_dev.*`, keine Entwicklertools.
* Installer-Allowlist (`tools/harden_installer_stage.py` Z. 380–413):
  Root-Dateien nur Launcher/BAT/VBS/Splash/requirements/error_response/native manifest;
  Tools nur `install_runtime_secrets.py`, `provision_runtime_secrets.py`, `pin_taskbar.ps1`;
  `runtime/python/scripts/**` **verboten**; `app/**` mit `.py/.bat/.vbs/.ps1/.exe` verboten.
* Build-Auswahl (`tools/build_offline_compiled_installer_zip.ps1` Z. 92–107): nur `app`,
  `runtime/python`, `runtime/gtk`, `packages`, `migrations` sowie sechs Einzeldateien.
* `runtime\python\Scripts` wird beim Build entfernt (Z. 213–216); zusätzlich löscht der
  Installer `waitress-serve.exe`, `flask.exe` usw. (`.iss` Z. 59–73).
* `tools`-Allowlist schließt z. B. `tools/lizenzgenerator/generator_app.py` (Flask-App auf
  Port 5555) aus.
* Repo-Artefakte (`launcher.patch`, `manifest_launcher.py.broken_backup`,
  `manifest_launcher_broken.patch`, `run.py`, `live_check.py`, `smoketest.py`,
  `simulation_betrieb.py`, `noch_zu_loeschen/**`) sind **nicht** Teil des Installers.

**Einziger Waitress-Start im Produktcode:** `manifest_launcher.py` Z. 598
(`from waitress import serve` Z. 53). Kein weiterer `serve(app…)`-Aufruf in `app/`, `tools/`
oder Startskripten.

### 4.2 Gefundene, aber nicht-produktive Sonderpfade (dokumentiert, kein Shortcut)

| Pfad | Befund | Einordnung |
|---|---|---|
| **Direktaufruf `manifest_launcher.exe`** (Doppelklick in `{app}`, ohne VBS-Env) | Läuft durch denselben Guard, aber `get_runtime_home_dir()` fällt auf das Installationsverzeichnis zurück (`app/security/credentials.py` 36–44). Mutex-Scope = `{app}`, während der VBS-Start `%ProgramData%\ManifestFallschirm` nutzt. Im Standard-Install existiert `{app}\secrets\auth_config.json` nicht (Installer legt Secrets nur in ProgramData an) ⇒ Abbruch in `_load_runtime_secrets` (Z. 185–190) über `_apply_runtime_secrets` (Z. 335) **vor** `create_app`. Kein DB-Zugriff, kein Waitress. Nur bei manuell/global gesetztem `MANIFEST_SECRETS_PATH` ohne `MANIFEST_RUNTIME_HOME` (nicht Installer-Standard) könnte der Lizenzpfad passieren und `create_app` vor der Portprüfung laufen. | **Kein normaler Startpfad**; Restfall für Sonderumgebung. Kein Shortcut, keine Anwenderdokumentation. |
| **Manueller CLI-Start** `runtime\python\python.exe -m waitress …` bzw. `-m flask …` | Umgeht den Launcher vollständig, damit auch den Guard. `waitress-serve.exe`/`flask.exe` sind entfernt, `python -m` bleibt technisch möglich. | **Admin-/Entwickleraktion**, kein Produktpfad. Generische Python-Fähigkeit; durch die Anwendung nicht unterbindbar. |
| **Alte EXE vor Neubau** | Die installierte EXE (12.12.2026 01:48) enthält den Guard noch **nicht**. | Deployment-Voraussetzung: EXE neu bauen und installieren. Kein Code-Commit-Problem. |
| **`run.py` / Dev-Skripte im Repo** | Nicht installiert (siehe 4.1). | Nur Entwicklungsumgebung, unverändert. |

**Ergebnis:** Innerhalb der installierten Produkt-Startpfade wurde **kein Umgehungspfad**
gefunden. Die dokumentierten Sonderpfade setzen bewusste Admin-Eingriffe oder eine
nicht-standardmäßige Umgebung voraus.

---

## 5. Mutex-Freigabe und Stale-Mutex

| Fall | Codepfad | Freigabe |
|---|---|---|
| Reguläres Ende von `serve` | `finally` Z. 605–606 | `_instance_guard.release()` + `atexit` (helper 154) |
| `serve` wirft `OSError` | Z. 599–604: Log + MessageBox + `sys.exit(3)` → `finally` | ja (vor Exit) |
| `serve` wirft andere Ausnahme | `finally` Z. 605–606, danach Traceback/Exit | ja |
| `create_app` schlägt fehl | Z. 544 `raise SystemExit(1)` (kein lokaler `finally`) | `atexit` (helper 154) beim Interpreter-Exit |
| Lizenz-/Secret-Fehler | `_apply_runtime_secrets` (Z. 335) wirft, Modul-Exit | `atexit` |
| Watchdog-Shutdown | Z. 556–558: Log, `release()`, `os._exit(0)` | ja (explizit, da `os._exit` atexit umgeht) |
| Port belegt (Zweitpfad) | Z. 590 `release()` vor `sys.exit` | ja |
| Handoff / Guard verweigert | `_try_create_mutex` schließt das Handle sofort (helper 88–95); Guard hält keines | nicht nötig |
| Guard-Initialisierung schlägt fehl | Exception vor Handle-Übernahme (helper 132–169) | nicht nötig |
| Harter Prozess-Kill/Absturz | Windows schließt alle Handles beim Prozessende | ja (OS); verifiziert durch Hard-Kill-Tests |

**Handle-Vererbung:** Der Launcher startet nur den Browser via `subprocess.Popen`; unter
Windows ist `close_fds` standardmäßig `True`, es werden keine Handles vererbt.
`mshta`/`wscript` werden vor der Mutex-Erzeugung separat gestartet. Damit verlängert kein
Kindprozess die Mutex-Lebensdauer.

**Stale-Mutex?** **Nein, kein dauerhafter Stale-Mutex.**
Nach einem harten Ende kann das Objekt für wenige Millisekunden bis zur Kernel-Bereinigung
existieren; der Launcher wartet in diesem Fall bis zu 2 s und versucht die Akquisition erneut
(Z. 125–135). Danach wird bewusst nicht gestartet, sondern eine Meldung gezeigt.

---

## 6. Bewertung der Testabdeckung

### 6.1 Direkte Guard-Tests (`tests/test_single_instance_guard.py`, 13 Tests)

* Acquire/Release-Zyklus, Idempotenz von `release()`.
* Prozess-übergreifende Sperre (Kindprozess hält Mutex, Elternteil erhält `False`).
* **Hard-Kill:** Kindprozess wird getötet, danach ist die Akquisition wieder möglich.
* Scope-Namen: gleicher Runtime-Home ⇒ gleicher Name, anderer ⇒ anderer Name.
* Nicht-Windows-No-op.
* Health-Check: `{"ok":true}`/200, 500, `{"ok":false}`, kein Listener.
* Handoff: erfolgreich (Browser geöffnet), Instanz nicht erreichbar, Browser-Fehler.

### 6.2 Indirekte Launcher-Tests (`tests/test_launcher_single_instance.py`, 5 Tests)

* **Quelltext-Reihenfolge per AST:** Guard < Secrets < `create_app` < `serve`.
* Logmeldungen vorhanden.
* **Integration mit realem Mutex** (Launcher-Kopie, Temp-DB/-Runtime, Fake-Waitress):
  Erststart, drei sequenzielle Zweitstarts, drei parallele Starts (Burst) → kein
  DB-/Backup-/Secret-/Waitress-Effekt; Handoff-Log; Neustart nach regulärem Ende.
* **Produktionsmodus:** Lizenzpfad gepatcht, Secrets-Datei real geschrieben; Zweitstart
  verändert Bytes/mtime nicht und erreicht `serve` nicht.
* **Neustart nach `kill()`** mit Health-Fail/Restart-Retry.

### 6.3 Installer-/Build-Abdeckung

* `test_installer_hardening` (24 Tests): Produktions-Transformation/Bytecode, Lizenzprüfung,
  Startskript-/VBS-Verifikation. In den Launcher-Subprozess-Tests ist der Guard bewusst
  durch ein Fake-Modul ersetzt (kein Browser/MessageBox/Mutex im Test).
* `test_neutral_offline_install` (28), `test_installer_build_integration`,
  `test_hta_splash`: Build-/Staging-/Splash-Logik; Allowlist/Startpfade.
* `tools/test_nuitka_packaging` (7 Tests/54 Subtests): native Transformations- und
  Stage-Prüfungen.

### 6.4 Nicht abgedeckt

| Szenario | Anmerkung |
|---|---|
| Start der **installierten** EXE | EXE noch alter Build; Nuitka-/Inno-Vollbuild nicht ausgeführt |
| Direktaufruf `manifest_launcher.exe` ohne VBS-Env | nicht automatisiert; analytisch vor DB abgebrochen (fehlende Secrets) |
| Manueller `python -m waitress`/`-m flask` | außerhalb des Produktpfads, nicht als Guard-Fall testbar |
| Echter Browser (Fokus/Tab), Browser-geschlossen-Szenario | Test-Umgebung patcht Browser/Health |
| Mehrbenutzer/RDP (`ACCESS_DENIED`/`Local\`-Fallback) | Einzelbenutzerumgebung |
| Watchdog-Disconnect live | erfordert laufende Produktionsinstanz + Browser |
| Upgrade mit noch laufender Alt-EXE | Inno schließt Anwendungen üblicherweise; nicht verifiziert |

---

## 7. Einstufung und Commit-Empfehlung

### Einstufung: **A**

**Begründung:**

1. Die Ausführungsreihenfolge ist am Quelltext **und** an den gehärteten Produktions-/
   Nuitka-Varianten belegt: Guard 120/121 < Secrets 335 < `create_app` 533 < Port 567 <
   `serve` 598; DB-Backup/Migrationen liegen innerhalb von `create_app`.
2. Ein Zweitstart über den **produktiven Startpfad** (Verknüpfung/VBS/BAT/Postinstall)
   erreicht weder Secrets noch `create_app`, erzeugt kein Backup, keine Migration und keinen
   zweiten Waitress – nachgewiesen durch Integrationstests inkl. Produktionsmodus und Burst.
3. Kein dauerhafter Stale-Mutex: `finally`, `atexit`, Watchdog-Release, explizite Freigabe im
   Port-Zweig; harte Prozessenden werden vom OS bereinigt (getestet).
4. Innerhalb der installierten Produktpfade wurde **kein Umgehungspfad** gefunden; die
   Allowlists von Build und Installer schließen Dev-Skripte und `runtime/python/Scripts` aus.
5. Verbleibende Sonderpfade (direkter EXE-Doppelklick ohne Launcher-Env, manueller
   Python/Waitress-Start, Alt-EXE vor Neubau) sind keine produktiven Startpfade und hier
   explizit dokumentiert. Im Standard-Install führt der direkte EXE-Start vor jeder
   DB-Aktivität zum Abbruch (fehlende Secrets).

### Commit-Empfehlung

**Commit: JA** (Quellcode + Tests + Berichte).

**Zwingende Auflage für die Auslieferung (kein Code-Rework):**

1. `manifest_launcher.exe` über die bestehende Pipeline **neu bauen** und installieren –
   die aktuell installierte EXE (12.12.2026 01:48) enthält den Guard noch nicht.
2. Nach der Installation Smoke-Test: erster Start, zweiter Doppelklick (Browser zeigt
   bestehende Instanz), Logzeilen „Single-Instance-Mutex erhalten“ / „Bestehende
   MANIFeST-Instanz erkannt“, kein zusätzliches DB-Backup, unveränderte `auth_config.json`,
   Neustart nach Task-Manager-Kill.

**Nicht erforderlich:** weitere Architekturänderungen, Installer-/VBS-/HTA-Anpassungen oder
Änderungen an `run.py`.



