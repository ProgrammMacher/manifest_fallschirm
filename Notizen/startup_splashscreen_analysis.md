# Startanzeige und Installer-Feedback – Analysebericht

**Datum:** 09.12.2026
**Status:** Nur Analyse, keine Codeänderungen

---

## 1. Aktuelle Startarchitektur

### 1.1 Startkette

```
Benutzer-Doppelklick auf Desktop-Verknüpfung
  → start_manifest_prod.vbs
    → pythonw.exe manifest_launcher.py (kein Konsolenfenster)
      → Thread: _show_native_notice („wird gestartet …“)
      → Haupt-Thread: Flask/SQLAlchemy-Imports
      → Lizenzprüfung (_apply_runtime_secrets)
      → create_app() (Datenbank + Blueprints)
      → wait_for_ready_and_open_browser (HTTP-Health-Polling)
        → _close_startup_notice()
        → open_browser()
      → Waitress-Server startet
```

### 1.2 Bereits vorhandene Komponenten

**manifest_launcher.py (Zeile 1–291):**
- `_show_native_notice()` – natives Win32-Fenster (500×200 px, zentriert)
  - Logo: `app/static/img/Head_Logo.png` (via GDI+, 112×104 px)
  - Titel: "MANIFeST OU" (Segoe UI, 25 pt, fett)
  - Status: "wird gestartet …\nBitte einen Moment Geduld." (18 pt)
  - Fenster-Icon: `manifest_ou.ico` (16×16 + 32×32)
  - Automatisches Schließen via HTTP-Readiness-Check (/pwa/health)
- `_close_startup_notice()` – Thread-sicheres Schließen ohne Benutzereingriff
- `_show_native_error()` – MessageBox für Fehlerfälle
- Startdialog für Datenbank-Mehrdeutigkeit (`_choose_customer_database`)
- Migrationshinweis-Dialog (`_show_pending_migration_notice`)

**start_manifest_prod.bat:**
- ASCII-Art-Banner + Textstatusmeldungen im CMD-Fenster

**Inno Setup (manifest_offline_setup.iss):**
- WizardStyle=modern mit Branding (manifest_wizard.bmp, manifest_wizard_small.png)
- PrepareToInstall: StatusLabel-Updates (4 Schritte)
- Nach der Installation: Auto-Start via shellexec

---

## 2. Festgestellte Wartezeiten

### 2.1 Installationsphase

Inno Setup zeigt während des Datei-Extrahierens (`[Files]`-Sektion) nur den
Standard-Text des Fortschrittsdialogs. Die benutzerdefinierten Statusmeldungen
in `PrepareToInstall` laufen VOR dem Extrahieren. Die längste sichtbare
Wartezeit entsteht beim Kopieren von ~110 MB (Python-Runtime, GTK, App).

### 2.2 Programmstart

Beim allerersten Kaltstart (nach Installation, vor Datei-Cache-Aufwärmung)
können die Python-Imports (Flask, SQLAlchemy, cryptography, weasyprint)
mehrere Sekunden blockieren. Der Launcher startet das Statusfenster zwar
VOR diesen Imports als Daemon-Thread, aber:

- GDI+-Initialisierung und Fenstererzeugung im selben Thread brauchen
  selbst ~100–300 ms.
- Das Fenster erscheint erst NACH `CreateWindowExW` + `ShowWindow`,
  was innerhalb der Thread-Funktion nach den ctypes-Deklarationen und
  der GDI+-Initialisierung geschieht.
- Während dieser Initialisierungszeit läuft der Haupt-Thread bereits
  mit den schweren Imports – es entsteht eine subjektiv spürbare Lücke.

---

## 3. Bereits vorhandene oder frühere Lösungen

### 3.1 Historie der Startanzeige

| Commit | Datum | Änderung |
|---|---|---|
| `0a56812a` | (vor Okt 2026) | Ursprüngliches Startfenster (vermutlich einfaches MessageBox-basiert) |
| `4c80548d` | 23.10.2026 | "Kontodaten schützen und Startfenster verbessern" – 60 Zeilen hinzugefügt |
| `b14dd86d` | 08.12.2026 | "Improve installer UX and startup experience" – KOMPLETTE NEUIMPLEMENTIERUNG: 406 Zeilen geändert. MessageBox-basiertes Fenster → natives Win32-GDI+-Fenster mit Logo |

### 3.2 Was genau wurde in `b14dd86d` geändert?

**Vorher (MessageBoxTimeoutW-basiert):**
- Einfache `MessageBoxTimeoutW` mit Timeout (40 s)
- Text: "MANIFeST OU wird gestartet ..."
- Kein Logo, kein Branding
- Schließen über EnumThreadWindows-basierte Fenstersuche

**Nachher (Natives Win32-Fenster):**
- Echtes Fenster via `CreateWindowExW` mit `WS_EX_APPWINDOW`
- `Head_Logo.png` via GDI+ geladen und skaliert
- Zwei STATIC-Controls für Titel und Statustext
- Fonts: Segoe UI 25 pt (fett) + 18 pt
- Fenster-Icon aus `manifest_ou.ico`
- Thread-sicheres Schließen via `PostMessage(WM_CLOSE)` + `PostThreadMessage(WM_QUIT)`
- `_startup_notice_lock` für Race-Condition-Vermeidung
- `_close_startup_notice()` ruft jetzt Window-Handle-spezifisches Schließen auf

### 3.3 Die Funktion ist NICHT verloren gegangen

Die Startanzeige wurde in `b14dd86d` massiv VERBESSERT, nicht entfernt.
Sie existiert weiterhin vollständig in `manifest_launcher.py` (Zeilen 1–291).

---

## 4. Relevante Git-Commits

| Commit-Hash | Beschreibung |
|---|---|
| `d2f3d0c6` | HEAD – Improve invoice QR layout (aktuell) |
| `b14dd86d` | **Improve installer UX and startup experience** – Splashscreen-Neuimplementierung |
| `2f4323f1` | Move project documentation into Notizen folder |
| `4c80548d` | Kontodaten schützen und Startfenster verbessern |

---

## 5. Betroffene Dateien

| Datei | Relevanz |
|---|---|
| `manifest_launcher.py` | Enthält die Startanzeige (Zeilen 1–291), Startlogik (281–291), HTTP-Readiness-Check (569–597) |
| `start_manifest_prod.bat` | ASCII-Banner, keine grafische Startanzeige |
| `start_manifest_prod.vbs` | Startet pythonw.exe (keine eigene UI) |
| `installer/inno/manifest_offline_setup.iss` | Installer-Dialoge, StatusLabel-Updates in PrepareToInstall |
| `app/static/img/Head_Logo.png` | Logo für Startfenster (via GDI+) |
| `app/static/img/manifest_ou.ico` | Fenster-Icon |

---

## 6. Ursache, warum die Funktion heute als fehlend wahrgenommen wird

**Die Funktion fehlt NICHT.** Sie wurde am 08.12.2026 in Commit `b14dd86d`
komplett neu implementiert und erheblich verbessert. Mögliche Gründe für
den Eindruck, sie sei nicht vorhanden:

1. **Fenstergröße:** Das Fenster ist 500×200 px – auf hochauflösenden
   Bildschirmen möglicherweise leicht zu übersehen.

2. **Fenster-Stil:** Der Fensterstil ist `WS_EX_APPWINDOW | WS_CAPTION |
   WS_SYSMENU` – das Fenster hat eine Titelleiste, aber KEINEN dicken
   Rahmen und keinen Minimieren-/Maximieren-Button. Es wirkt schlank.

3. **Fensterpositionierung:** Zentriert auf dem primären Monitor.
   Bei Multi-Monitor-Setups könnte es auf einem nicht beachteten
   Bildschirm erscheinen.

4. **Nuitka-Kompilierung:** Im Nuitka-Build wird `manifest_launcher.py`
   zu einer `.exe` kompiliert. Die GDI+- und Win32-API-Aufrufe sind
   identisch und sollten funktionieren. Bei der im Staging getesteten
   Version wurde der Splashscreen NICHT explizit getestet (nur
   Regressionstests).

5. **Startgeschwindigkeit:** Auf schnellen Systemen mit warmem
   Datei-Cache kann der Server so schnell starten, dass das Fenster
   nur für den Bruchteil einer Sekunde sichtbar ist.

6. **Vorherige Version im Gedächtnis:** Der Nutzer erinnert sich
   möglicherweise an eine VOR `b14dd86d` liegende Version mit
   anderem Fensterdesign und vergleicht unbewusst.

---

## 7. Empfohlene Umsetzung

### 7.1 Startanzeige (manifest_launcher.py)

Die vorhandene Startanzeige ist bereits professionell. Empfohlene
Optimierungen (minimal-invasiv):

**A) Fenstergröße leicht erhöhen**
- Aktuell: 500×200 → empfohlen: 560×240
- Bessere Sichtbarkeit ohne aufdringlich zu wirken

**B) Fenster-Stil anpassen**
- `WS_EX_TOPMOST` hinzufügen, damit das Fenster immer im Vordergrund
  erscheint (insbesondere wichtig, wenn andere Fenster offen sind)
- `WS_EX_TOOLWINDOW` erwägen (schlankere Titelleiste, kein Taskbar-Eintrag)

**C) Frühere Fenstererzeugung**
- Die GDI+-Initialisierung könnte VOR den ctypes-Deklarationen in einen
  separaten, noch früher gestarteten Minimalkontext ausgelagert werden
- Oder: Zuerst ein leeres Fenster ohne Logo zeigen, Logo nachladen

**D) Statusmeldungen während des Startvorgangs**
- Statt statischem Text mehrere Update-Schritte anzeigen:
  - "Prüfe Lizenz …"
  - "Bereite Datenbank vor …"
  - "Starte Webserver …"
- Umgesetzt durch `WM_SETTEXT` auf das Status-Label von außerhalb
  des Fenster-Threads (via `PostMessage`)

### 7.2 Installer (manifest_offline_setup.iss)

Die Inno-Setup-eigenen Statusmeldungen während der Dateiextraktion sind
begrenzt. Verbesserungsmöglichkeiten:

**A) `WizardForm.StatusLabel` vor dem Extrahieren setzen**
- In `PrepareToInstall` oder einem zusätzlichen `CurStepChanged`-Hook
  vor `ssInstall` eine aussagekräftigere Meldung setzen, z.B.:
  "MANIFeST OU wird installiert – bitte Geduld …"

**B) `WizardForm.FilenameLabel` sichtbar machen**
- Inno Setup zeigt standardmäßig den aktuell extrahierten Dateinamen.
  Dieser ist oft ausgeblendet. Aktivierung gibt dem Nutzer Feedback.

### 7.3 Startverzögerung minimieren

**A) Import-Optimierung in manifest_launcher.py**
- Die schweren Imports (Flask, SQLAlchemy, weasyprint) könnten auf
  einen noch späteren Zeitpunkt verschoben werden, z.B. erst NACH
  der Lizenzprüfung und dem Start des Statusfensters.
- Aktuell geschieht dies bereits: Thread-Start (Zeile 287) → Imports
  (Zeile 293). Aber: Der GDI+-Initialisierungs-Overhead im Thread
  verzögert das tatsächliche Erscheinen.

---

## 8. Risiken

- **WS_EX_TOPMOST:** Kann andere Dialoge überdecken (z.B.
  Firewall-Warnungen). Sollte nur für das Startfenster gelten,
  nicht für Fehlerdialoge.
- **Fenstergrößenänderung:** Kein Risiko; rein kosmetisch.
- **Status-Updates per WM_SETTEXT:** Müssen Thread-sicher sein;
  `PostMessage` ist dafür geeignet.
- **Inno-Setup-Änderungen:** `CurStepChanged` wird bereits im
  Nuitka-Pfad verwendet (für Native-Datei-Verifikation).
  Zusätzliche Hooks sind unkritisch.

---

## 9. Konkreter ACT-Plan für spätere Umsetzung

### Schritt 1: Startfenster aufwerten
**Datei:** `manifest_launcher.py`
- `width, height = 560, 240` (statt 500, 200)
- `dwExStyle`: `WS_EX_TOPMOST | WS_EX_TOOLWINDOW` erwägen
- Optional: Status-Updates via `_update_startup_notice(message)`
  mit `SendMessage(WM_SETTEXT)` implementieren

### Schritt 2: Installer-Feedback verbessern
**Datei:** `installer/inno/manifest_offline_setup.iss`
- In `InitializeWizard` oder einem neuen `CurStepChanged(ssInstall)`:
  `WizardForm.StatusLabel.Caption := 'MANIFeST OU wird installiert …';`
- `WizardForm.FilenameLabel.Visible := True` (zeigt aktuell extrahierte Datei)
- `WizardForm.ProgressGauge.Style := npbstMarquee` für unbestimmte
  Fortschrittsanzeige während langer Extrahierungsphasen erwägen

### Schritt 3: Testen
- Kaltstart nach Installation simulieren
- Installer-Durchlauf beobachten
- Sicherstellen, dass Nuitka-kompilierte `.exe` die Änderungen
  korrekt übernimmt (Manifest validieren)

### Schritt 4: Build validieren
- `C:\manifest_fallschirm\tools\Installer bauen.bat` ausführen
- Installer testweise installieren
- Startverhalten prüfen

---

**Ergebnis der Analyse:** Die Startanzeige ist vorhanden und wurde
kürzlich (08.12.2026) verbessert. Sie ist nicht verloren gegangen.
Optimierungspotential besteht in Sichtbarkeit (Fenstergröße, Topmost)
und Installer-Feedback (StatusLabel während Dateiextraktion).