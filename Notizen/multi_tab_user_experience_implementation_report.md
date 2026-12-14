# Umsetzungsbericht: UX für laufende Instanz, Mehrfach-Tabs und Server-Transparenz

**Datum:** 14.12.2026  
**Grundlage:** `Notizen/multi_tab_user_experience_analysis.md`  
**Auftrag:** Transparenz und Verständlichkeit verbessern, ohne Mutex, Handoff-Grundprinzip, VBS, Installer oder Fachfunktionen zu ändern.  
**Status:** Umgesetzt und getestet. Kein Commit, kein Push.

---

## 1. Kurzfassung

Umgesetzt wurden vier UX-Verbesserungen:

1. **Sichtbarer Server-/Datenbankstatus** in der Sidebar auf allen Seiten:
   - Serverstatus „● Verbunden“ (bei Verbindungsverlust „Verbindung verloren“)
   - Server läuft seit (Startzeit)
   - vollständiger Pfad der aktiven Datenbank
   - Datenbanktyp (Standarddatenbank/benutzerdefiniert/Entwicklung)
   - Hinweis „Alle Tabs verwenden dieselbe Serverinstanz.“
2. **Handoff-Rückmeldung statt Neustart-Eindruck**:
   - Beim Zweit-/Drittstart zeigt die Startmeldung „MANIFeST OU läuft bereits“ und
     „Es wird ein weiterer Browser-Tab geöffnet.“
   - Sie schließt nach ca. 1,5 s statt nach 4 s und drängt sich nicht mehr in den
     Vordergrund.
3. **Eindeutiger Beenden-Dialog**:
   - Button heißt jetzt „Server beenden“ (Sidebar und PWA-Startseite).
   - Beide Wege zeigen vor dem Beenden eine Bestätigung mit dem Hinweis, dass
     **alle geöffneten Tabs** die Verbindung verlieren.
4. **Schnellere Information anderer Tabs**:
   - Der auslösende Tab setzt einen lokalen Shutdown-Marker; andere Tabs
     desselben Browsers zeigen daraufhin sofort „Server beendet“.
   - Zusätzlich wurde der Heartbeat von 20 s auf 5 s verkürzt und die
     Fehlerschwelle von 3 auf 2 gesenkt (Erkennung ca. 10 s).
   - Ein „Erneut verbinden“-Button ermöglicht das Neuladen nach einem Neustart.

Die bestehende Datenbankanzeige im Adminbereich `/admin/database/` bleibt
unverändert erhalten. Es wurde keine Tab-Verwaltung, kein Tab-Zähler und keine
Tab-Synchronisation eingeführt.

---

## 2. Geänderte Dateien

| Datei | Änderung |
|---|---|
| `app/helpers/database_status.py` | **Neu:** gemeinsame Ermittlung von aktivem DB-Pfad, Standardpfad und Typ |
| `app/routes/admin_database.py` | nutzt die gemeinsame Statuslogik; Adminanzeige und Export/Import-Verhalten bleiben erhalten |
| `app/__init__.py` | `SERVER_STARTED_AT`; Context-Processor für `database_status` und Startzeit |
| `app/templates/base.html` | Statusblock in der Sidebar; „Server beenden“; Bestätigung; Shutdown-Marker; Heartbeat 5 s; Statusanzeige dynamisch |
| `app/templates/pwa/home.html` | Kachel „Server beenden“; gleicher Bestätigungstext; nutzt zentrale Shutdown-Anzeige |
| `splash.hta` | Handoff-Erkennung über `.handoff`-Signal; passende Meldung; Schließen nach ca. 1,5 s; kein Fokusdrängen |
| `manifest_launcher.py` | neues `_signal_splash_handoff()`; Guard-Handoff nutzt es; keine Änderung an Mutex oder Handoff-Prinzip |
| `tests/test_neutral_offline_install.py` | angepasste Guard-Erwartung; Tests für Ready-/Handoff-Signaldateien |
| `tests/test_runtime_status_ux.py` | **Neu:** Statusanzeige, Beenden-Texte, Handoff-Meldung, Heartbeat/Storage |

**Nicht geändert:** `start_manifest_prod.vbs`, Installer (`installer/inno/*`),
Mutex-Mechanismus, Datenbankstruktur, Migrationen, Import/Export, Rechnungen,
Loads, Mitgliederverwaltung. Es wurden keine echten Daten migriert oder gelöscht.

---

## 3. Screens und betroffene Bereiche

### 3.1 Sidebar (alle Seiten)

Neuer kompakter Statusbereich unter der Lizenzanzeige:

```
Serverstatus
● Verbunden
Server läuft seit
14.12.2026 01:54
Aktive Datenbank
C:\ProgramData\ManifestFallschirm\data\manifest.db
Typ: Standarddatenbank (ProgramData)
Alle Tabs verwenden dieselbe Serverinstanz.
```

- Der Pfad ist vollständig sichtbar und umbrechbar.
- Bei benutzerdefinierter oder Entwicklungsdatenbank erscheint ein
  Warnhinweis „Nicht die Standarddatenbank“.
- Bei Heartbeat-Verlust wird der Punkt rot und der Text „Verbindung verloren“.
- Der Status ist auch für normale Nutzer sichtbar (nicht nur Admins).

### 3.2 PWA-Startseite

Die Kachel heißt jetzt **„Server beenden“** statt „Beenden“ und trägt einen
Tooltip. Der Bestätigungstext ist identisch zur Sidebar.

### 3.3 Startmeldung / Handoff

Beim Zweit-/Drittstart zeigt die HTA-Meldung:

> **MANIFeST OU läuft bereits**  
> Es wird ein weiterer Browser-Tab geöffnet.

Sie schließt nach ca. 1,5 s (statt mindestens 4 s) und ruft kein
`window.focus()` mehr auf, nachdem der Handoff erkannt wurde.

### 3.4 Admin-Datenbankseite

`/admin/database/` bleibt bestehen und zeigt weiterhin Pfad, Typ und
Warnhinweise. Die neue Sidebar nutzt dieselbe Klassifikationslogik.

---

## 4. Neue Nutzerinformationen

| Information | Anzeige | Zweck |
|---|---|---|
| Serverstatus | „● Verbunden“ / „Verbindung verloren“ | beantwortet „läuft der Server?“ |
| Server läuft seit | Datum/Uhrzeit des App-Starts | Vertrauen und Support |
| Aktive Datenbank | vollständiger Pfad | beantwortet „welche Daten sehe ich?“ |
| Datenbanktyp | Badge „Standarddatenbank (ProgramData)“ / „Benutzerdefinierte Datenbank“ / „Entwicklungsdatenbank“ | verständlicher als ein Pfad |
| Gleiche Instanz | „Alle Tabs verwenden dieselbe Serverinstanz.“ | verhindert Mehrfachinstanz-Fehlschluss |
| Nicht-Standard-Warnung | „Nicht die Standarddatenbank“ | verhindert versehentliche Arbeit auf falscher DB |
| Handoff-Meldung | „MANIFeST OU läuft bereits. Es wird ein weiterer Browser-Tab geöffnet.“ | erklärt den neuen Tab |
| Beenden-Geltungsbereich | „Alle geöffneten Browser-Tabs verlieren die Verbindung.“ | verhindert versehentlichen globalen Stop |
| Shutdown-Anzeige | „Server beendet“ + „Erneut verbinden“ | erklärt das Ende und ermöglicht Neustart |

Die Anzeige ist bewusst kompakt in der Sidebar; die vollständige
Datenbankverwaltung bleibt im Adminbereich.

---

## 5. Verhalten beim Zweitstart

Ablauf unverändert im Grundprinzip:

1. Desktop-Icon startet die VBS und die Startmeldung.
2. Der Launcher erkennt den bestehenden Named Mutex.
3. Er schreibt nun zusätzlich `<signal>.handoff`.
4. Die HTA erkennt das Handoff-Signal, zeigt die neue Meldung und schließt
   nach ca. 1,5 s; Fokusdrängen wird beendet.
5. Der Handoff öffnet die bestehende URL in einem weiteren Tab.
6. Es wird **kein** neuer Waitress-Prozess, **kein** neues DB-Backup und
   **keine** neue Datenbank erzeugt.

Messung mit der korrigierten Quelle:

- Zweitstart um `01:53:29`: Handoff im Log; ein `mshta`-Prozess war bei
  1,5 s noch vorhanden, bei 1,9 s nicht mehr.
- Drittstart um `01:53:41`: identisch; weiterhin nur PID 7592 als Listener.
- Nach vier Starts (Erststart, Zweitstart, Drittstart, Neustart) zeigte
  Firefox per UI Automation **4 Tabs** „Manifest – Startseite“, aber es gab
  weiterhin **genau einen** Server-Listener.

Das Öffnen weiterer Tabs bleibt ausdrücklich erlaubt. Es gibt weiterhin
keinen Tab-Zähler und keine Tab-Verwaltung.

---

## 6. Verhalten beim Beenden

### 6.1 Bestätigung

Beide Einstiegspunkte zeigen jetzt denselben Dialog:

> Der lokale MANIFeST-Server wird beendet.  
> Alle geöffneten Browser-Tabs verlieren die Verbindung.  
> Fortfahren?

- Sidebar: „Server beenden“ mit Bestätigung.
- PWA-Startseite: „Server beenden“ mit Bestätigung.
- Es wurde **keine** Rechteverwaltung eingeführt; der lokale Nutzer kann
  weiterhin beenden, sieht aber den Geltungsbereich.

### 6.2 Andere Tabs

- Der auslösende Tab setzt nach erfolgreichem Shutdown-Request den
  `localStorage`-Marker `manifest-server-shutdown`.
- Andere Tabs desselben Browsers erhalten das `storage`-Event und zeigen
  **sofort** den Shutdown-Bildschirm „Server beendet“ mit „Erneut verbinden“.
- Tabs in anderen Browsern/Profilen oder Geräten erhalten kein
  `localStorage`-Event; dort greift der Heartbeat:
  - Intervall jetzt 5 s statt 20 s,
  - Banner nach 2 statt 3 Fehlschlägen (ca. 10 s).
- Bei Hintergrund-Drosselung/Standby kann die Heartbeat-Erkennung länger
  dauern; der lokale Storage-Weg ist der schnelle Standardfall.

### 6.3 Shutdown-Screen

Der auslösende und alle informierten Tabs zeigen:

> **Server beendet**  
> Der MANIFeST-Server wurde beendet. Alle Browser-Tabs sind nicht mehr
> verbunden. Du kannst den Browser schließen oder die Anwendung über das
> Desktop-Symbol neu starten.  
> [Erneut verbinden]

„Erneut verbinden“ lädt die Seite neu; nach einem Server-Neustart ist die
Anwendung wieder erreichbar.

### 6.4 Live-Messung

- Shutdown des ersten Testservers: `01:54:08`, Watchdog-Log
  „manual shutdown via pwa UI“, Prozess und Port frei.
- Neustart: `01:54:21`, neuer PID 22772, Listener 22772, Statusseite erneut
  mit ProgramData-Pfad.
- Backups blieben beim Shutdown unverändert (17); die ProgramData-DB wurde
  durch den Start nicht verändert (keine Migration nötig).
- Abschließender Shutdown des Testservers: `02:00:47`, Port frei.


---

## 7. Testergebnisse

### 7.1 Automatisierte Tests

Fokussierte Suite:

```
107 passed
```

Enthalten:

- `tests/test_runtime_status_ux.py` (neu)
- `tests/test_admin_database_active_path.py`
- `tests/test_admin_database_datetime_metadata.py`
- `tests/test_launcher_single_instance.py`
- `tests/test_neutral_offline_install.py`
- `tests/test_installer_hardening.py`
- `tests/test_single_instance_guard.py`
- `tests/test_upgrade_review.py`
- `tests/test_invoice_filename_service.py`

Zusätzlich:

```
tools/test_nuitka_packaging.py: 7 passed, 54 subtests passed
```

Nach der letzten Anpassung (Heartbeat-Wiederaufnahme bei fehlgeschlagenem
Shutdown) wurden die betroffenen Tests erneut ausgeführt: **31 passed**.

Die neuen Tests prüfen u. a.:

- Standard-/Custom-Datenbank in der Sidebar,
- Pfad und Typ,
- „Server beenden“ und den vollständigen Bestätigungstext,
- `localStorage`-Shutdown-Marker und `storage`-Listener,
- 5-Sekunden-Heartbeat und 2-Fehler-Schwelle,
- Handoff-Meldung und `.handoff`-Signal,
- dass `_signal_splash_handoff` beide Signaldateien schreibt.

### 7.2 Live-Tests

| Test | Ergebnis |
|---|---|
| Erststart | PID 7592, Listener 7592, Statusseite 200, ProgramData-Pfad |
| Zweitstart | Handoff, HTA bei 1,5 s vorhanden/1,9 s geschlossen, kein neuer Listener |
| Dritter Start | Handoff erneut, weiterhin nur PID 7592 |
| Mehrere Tabs | Firefox per UI Automation: 4 Tabs, alle „Manifest – Startseite“; ein Listener |
| Server beenden | Watchdog beendet Prozess, Port frei, Logeintrag vorhanden |
| Neustart nach Ende | neuer PID 22772, Listener, Statusseite mit ProgramData-Pfad |
| Datenbanktyp | Live „Standarddatenbank (ProgramData)“ |
| Statusseite | „Serverstatus“, „Verbunden“, „Server läuft seit“, aktiver Pfad, „Alle Tabs …“ gefunden |
| Doppelte Serverinstanz | nicht beobachtet; jeweils genau ein Listener |

**Einschränkung:** Die Browser-UI (Bestätigungsdialog, sichtbarer Wechsel
zwischen Tabs) wurde nicht per Vollautomatisierung durchgeklickt. Die
Firefox-Tab-Anzahl wurde per UI Automation ermittelt; die Shutdown-/
Storage-Logik ist durch Template-/JS-Tests und den Live-Shutdown abgesichert.
Ein echter Mehrbrowser-Test (z. B. Firefox + Edge) wurde nicht durchgeführt.

---

## 8. Restrisiken

1. **Installierte EXE ist noch der alte Build.**
   Die Änderungen an `manifest_launcher.py`, `splash.hta`, Templates und App
   wirken erst nach Neubau und Neuinstallation über die bestehende
   Nuitka/Inno-Pipeline. Die aktuell installierte EXE enthält den früheren
   Stand; bis zum Rebuild ist die neue UX dort nicht sichtbar.
2. **Splash-Handoff hängt von der HTA ab.** Ist `splash.hta` nicht vorhanden
   oder wird `mshta.exe` blockiert, öffnet der Handoff weiterhin den Tab, aber
   ohne die neue Meldung.
3. **Sofortige Tab-Information gilt nur für denselben Browser/dasselbe
   Profil.** Andere Browser/Geräte nutzen den Heartbeat (ca. 10 s); bei
   Hintergrund-Drosselung/Standby kann es länger dauern.
4. **`localStorage` kann blockiert sein** (Datenschutzmodus/Policy). Dann
   greift ebenfalls nur der Heartbeat.
5. **Kein Tab-Zähler/keine Tab-Verwaltung** – bewusst, wie im Auftrag
   festgelegt. Die Anzeige sagt nur „Alle Tabs verwenden dieselbe Instanz“.
6. **„Server beenden“ bleibt für lokale Nutzer möglich.** Es wurde keine
   Rechteverwaltung eingeführt (auftragsgemäß). Der Dialog erklärt den
   Geltungsbereich, verhindert aber keinen Missbrauch durch lokale Nutzer.
7. **„Server läuft seit“ ist die App-Erstellungszeit**, nicht exakt die
   Betriebssystem-Prozessstartzeit. Für die Nutzeranzeige ist die Abweichung
   unkritisch.
8. **Langer Datenbankpfad** in der 240-px-Sidebar kann umbrechen und die
   Sidebar verlängern. Der Typ-Badge bleibt die kompakte Hauptinformation.
9. **Browserspezifisches Verhalten** (neuer Tab vs. Fenster, PWA, Fokus)
   bleibt vom Standardbrowser abhängig; die Anwendung kann es nicht erzwingen.
10. **Testumgebung**: Die Live-Tests liefen mit der korrigierten Quelle, nicht
    mit einer neu gebauten installierten EXE. Der Rebuild ist der wichtigste
    offene Schritt.

---

## 9. Fazit

Die Single-Instance-Technik, der Mutex und das Handoff-Grundprinzip wurden
nicht verändert. Mehrere Tabs bleiben möglich. Der Nutzer erhält jetzt an
zentraler Stelle eine verständliche Antwort auf:

- läuft der Server? (Status + Startzeit)
- welche Datenbank ist aktiv? (Pfad + Typ)
- nutzen alle Tabs dieselbe Instanz? (expliziter Hinweis)
- was bedeutet „Beenden“? („Server beenden“ + Bestätigung + Geltungsbereich)
- was passiert beim Zweitstart? („läuft bereits“, neuer Tab, kein Neustart)

Damit ist die im Analysebericht empfohlene **Variante B+** umgesetzt:
Mehrfach-Tabs zulassen, aber transparent und eindeutig kommunizieren.

