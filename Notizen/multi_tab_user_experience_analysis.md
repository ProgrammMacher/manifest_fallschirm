# Analyse: Nutzererlebnis bei mehreren Browser-Tabs und Single-Instance-Verhalten

**Datum:** 13.12.2026  
**Auftrag:** Bewertung des aktuellen Verhaltens aus Nutzersicht; keine Implementierung, keine Codeänderung, kein Commit, kein Push.  
**Nicht Gegenstand:** erneute Suche nach mehreren Waitress-Instanzen. Die bisherigen Messungen zeigen: Es läuft genau eine Serverinstanz; mehrere Tabs sind keine mehreren Server.

---

## 0. Kurzfazit

Das Öffnen weiterer Tabs ist für MANIFeST OU **fachlich sinnvoll** und sollte
beibehalten werden. Das aktuelle Verhalten ist aber **zu wenig erklärt** und
teilweise **irreführend**:

- Jeder Klick auf das Desktop-Icon startet einen neuen Launcher, zeigt erneut
  die Startmeldung (mindestens 4 s) und öffnet über den Handoff einen weiteren
  Tab.
- Der Nutzer erhält keinen Hinweis „MANIFeST läuft bereits; es wird nur ein
  zusätzlicher Tab geöffnet“.
- Der Button „Beenden“ beendet global den Server – in der Sidebar ohne
  Rückfrage, auf der PWA-Startseite mit Rückfrage.
- Andere Tabs erfahren vom Serverende erst verzögert über fehlgeschlagene
  Heartbeats (bis zu ca. 60 s), nicht sofort.
- Die aktive Datenbank ist nur im Admin-Bereich `/admin/database/` sichtbar;
  ein normaler Nutzer sieht sie nicht.
- Es gibt keine Anzeige für Serverlaufzeit, Instanz, PID oder Tab-Anzahl.

**Empfohlene Zielstrategie: Variante B** – mehrere Tabs zulassen, aber
transparent machen. Ergänzt um ausgewählte Elemente aus A (Multi-Tab bewusst
unterstützen), ohne Tabs zu blockieren (C).

---

## 1. Beschreibung des aktuellen Verhaltens

### 1.1 Erststart

Ablauf gemäß `start_manifest_prod.vbs`, `manifest_launcher.py` und `splash.hta`:

1. Das Desktop-Icon startet `start_manifest_prod.vbs`.
2. Die VBS startet die Startmeldung (`splash.hta` über `mshta.exe`).
3. Die VBS startet `manifest_launcher.py` bzw. die native EXE.
4. Der Launcher erwirbt den Named Mutex („Single-Instance-Schutz“).
5. Port 5000 ist frei; es folgen Secrets, `create_app()`, Datenbankauswahl,
   Migrationen/Backup und Waitress.
6. Ein Readiness-Thread prüft `/pwa/health`; sobald `{"ok": true}` kommt,
   wird das Schließen der Startmeldung signalisiert und der Browser auf
   `http://localhost:5000/pwa` geöffnet (`manifest_launcher.py:426-440`).
7. Die Startmeldung bleibt mindestens **4 Sekunden** sichtbar
   (`splash.hta:145`, `:271-275`); sie schließt sich erst nach dieser
   Mindestdauer, auch wenn der Server früher bereit ist.

Ergebnis: ein Server, ein Browser-Tab/Fenster, sichtbare Startmeldung.

### 1.2 Zweitstart

1. Erneuter Klick auf das Desktop-Icon.
2. Die VBS startet **erneut** die Startmeldung und einen neuen Launcher-Prozess.
3. Der Mutex existiert bereits; der Launcher erkennt die bestehende Instanz
   (`manifest_launcher.py:189-195`).
4. Der Launcher schreibt das Splash-Schließsignal und führt den Handoff aus.
5. Der Handoff prüft `/pwa/health`; bei `{"ok": true}` öffnet er die URL über
   `os.startfile(url)` bzw. `cmd /c start` (`app/helpers/single_instance.py`,
   `_open_url`).
6. Der neue Launcher beendet sich; es wird **kein** neuer Waitress-Server und
   **kein** neues DB-Backup erzeugt (der Guard liegt vor Secrets/`create_app`).
7. Die Startmeldung bleibt trotzdem mindestens 4 s sichtbar und ruft in den
   ersten 5 s regelmäßig `window.focus()` auf (`splash.hta:290-292`). Dadurch
   kann sie den neu geöffneten Tab überdecken oder den Fokus zurückholen.

Ergebnis: ein zusätzlicher Browser-Tab, aber **kein** zusätzlicher Server.
Der Nutzer sieht jedoch erneut eine Startmeldung – das wirkt wie ein Neustart.

### 1.3 Drittstart und weitere Starts

Der Ablauf ist identisch zum Zweitstart. Es gibt:

- keine Begrenzung der Anzahl,
- keine Erkennung „dieser Tab ist bereits offen“,
- keine Wiederverwendung oder Fokussierung eines bestehenden Tabs,
- keine Entprellung bei Doppelklick (zwei schnelle Klicks können zwei
  Handoffs und damit zwei zusätzliche Tabs auslösen),
- keinen Zähler oder Hinweis „3 Tabs geöffnet“.

Jeder Start erzeugt einen eigenen Handoff-Log-Eintrag und öffnet die URL
erneut auf der PWA-Startseite `/pwa` – nicht auf der zuletzt genutzten Seite.

### 1.4 Was der Handoff konkret macht

- Health-Check: nur `GET /pwa/health` mit `{"ok": true}`
  (`app/routes/pwa.py:61-67`). Es werden keine PID, Startzeit, Datenbank oder
  Instanzinformationen übertragen.
- Browseröffnung: `os.startfile(url)` mit Fallback `cmd /c start`.
  Das ist ein Auftrag an das Betriebssystem/den Standardbrowser.
- Kein Fokus auf ein vorhandenes Fenster, kein Tab-Handle, keine Prüfung,
  ob die App bereits in einem Tab offen ist.
- Bei fehlendem Health-Erfolg erscheint eine native Fehlermeldung; es wird
  kein Tab geöffnet.



### 1.5 Warum entsteht ein neuer Tab?

Weil der Handoff **bei jedem Zweit-/Drittstart erneut dieselbe URL öffnet**.
Ob daraus ein neuer Tab oder ein neues Fenster wird, entscheidet der
Standardbrowser:

- Ist der Browser bereits geöffnet, ist ein neuer Tab wahrscheinlich.
- Ist der Browser geschlossen, entsteht ein neues Fenster.
- Ist ein anderer Browser als Standard eingestellt, öffnet sich möglicherweise
  ein anderer Browser – mit eigener Session und ggf. ohne Login.
- Bei einer installierten PWA kann statt des PWA-Fensters ein normaler
  Browser-Tab geöffnet werden.

Die Anwendung kann einen vorhandenen Tab nicht zuverlässig fokussieren oder
wiederverwenden. Deshalb ist „neuer Tab“ die naheliegende, aber nicht die
einzige mögliche Browserreaktion.

### 1.6 „Beenden“ aktuell

Es gibt zwei Einstiegspunkte mit unterschiedlichem Verhalten:

| Ort | Beschriftung | Rückfrage | Wirkung |
|---|---|---|---|
| Sidebar (`base.html:347-349`) | „Beenden“ | **keine** | sofort globaler Server-Shutdown |
| PWA-Startseite (`pwa/home.html:170-179, 208-236`) | „Beenden“ | „Anwendung inkl. Waitress jetzt beenden?“ | globaler Server-Shutdown |

Der Endpoint `POST /pwa/runtime/shutdown` (`app/routes/pwa.py:340-351`) ist
nur für lokale Requests zugelassen, aber **nicht admin-pflichtig**. Jeder
lokale Nutzer mit Zugriff auf die Oberfläche kann den Server beenden.

Ablauf:

1. Der Tab sendet den Shutdown-Request.
2. `request_shutdown()` setzt ein globales Flag (`runtime_control.py:35-39`).
3. Der Watchdog prüft jede Sekunde und beendet den Prozess
   (`manifest_launcher.py:602-611`).
4. Der auslösende Tab zeigt sofort „Anwendung beendet“.
5. Alle anderen Tabs verlieren die Verbindung. Sie zeigen aber nicht sofort
   einen Shutdown-Bildschirm, sondern erst nach drei fehlgeschlagenen
   Heartbeats (Heartbeat alle 20 s, `base.html:562-583`) den Banner
   „Server nicht erreichbar. Bitte Anwendung neu starten.“ Das kann bis zu
   ca. 60 s dauern; im Hintergrund können Browser-Timer noch stärker
   gedrosselt sein.

### 1.7 Tab-Schließen und Heartbeat

- Jeder Tab sendet alle 20 s einen Heartbeat (`base.html:562-583`).
- Beim Schließen eines Tabs wird `beforeunload`/`sendBeacon` an
  `/pwa/runtime/disconnect` gesendet (`base.html:585-594`).
- Ein Heartbeat eines **anderen** Tabs setzt die Disconnect-Markierung zurück
  (`runtime_control.py:15-26`). Das Schließen eines von mehreren Tabs beendet
  den Server daher nicht.
- Werden **alle** Tabs geschlossen, beendet der Watchdog den Server nach
  45 Sekunden ohne weitere Anfrage (`DISCONNECT_GRACE_SECONDS = 45`,
  `manifest_launcher.py:95`, `runtime_control.py:56-62`).
- Wird der Server über „Beenden“ gestoppt, bleiben die anderen Tabs als
  statische, veraltete Seiten stehen, bis der Nutzer navigiert oder der
  Offline-Banner erscheint.

---

## 2. Nutzen mehrerer Tabs

### 2.1 Konkrete Arbeitsabläufe, die profitieren

Mehrere Tabs sind für die beschriebenen MANIFeST-Aufgaben sinnvoll:

- **Tab 1: Loads bearbeiten** – Liste/Detail eines laufenden Betriebstags.
- **Tab 2: Rechnungserstellung kontrollieren** – Rechnungsliste/Detail
  parallel offenhalten, ohne die Load-Erfassung zu verlassen.
- **Tab 3: Mitgliederverwaltung** – Stammdaten/Personendaten nachschlagen,
  während im Load-Tab gearbeitet wird.
- **Tab 4: Datenbankverwaltung** – Backup/Export/Import oder Jahresarchiv
  vorbereiten, während andere Ansichten offen bleiben.
- **Vergleichsansichten** – zwei Zeiträume, zwei Personen oder zwei
  Rechnungen nebeneinander.
- **Mobile/PWA parallel zum Desktop** – derselbe Server, unterschiedliche
  Geräte; das ist eher ein Mehrgeräte- als ein Multi-Tab-Fall, profitiert
  aber von derselben Single-Server-Logik.
- **Lange Formulare** – ein Formular bleibt offen, während in einem zweiten
  Tab etwas nachgeschlagen wird; kein Verlust des eingegebenen Kontexts.
- **Wiederkehrende Kontrollblicke** – Loads-Liste, offene Rechnungen und
  Geburtstage parallel beobachten.

### 2.2 Technische und organisatorische Vorteile

- Nur **eine** Datenbank und **ein** Server: konsistente Datenbasis.
- Kein zusätzlicher Speicher-/CPU-Verbrauch durch weitere Serverprozesse.
- Kein Risiko paralleler DB-Backups/Migrationen durch versehentliche
  Zweitstarts (durch den Guard bereits verhindert).
- Der Nutzer kann seinen Browser-Arbeitsstil beibehalten (Tabs, Fenster,
  mehrere Monitore).
- Geringe Einstiegshürde: Das Desktop-Icon wirkt wie „App noch einmal
  öffnen“ – ein verbreitetes Nutzermuster.
- Support und Schulung können ein einfaches Modell vermitteln:
  „Ein Server, viele Ansichten.“


---

## 3. Risiken mehrerer Tabs

### 3.1 Wahrnehmung und Verständnis

- **„Mehrere Instanzen“-Eindruck:** Jeder Klick zeigt erneut die Startmeldung
  und öffnet einen Tab. Ohne Erklärung wirkt das wie ein Neustart oder eine
  zweite Anwendung.
- **Splash mit Fokus:** Die Startmeldung bleibt mindestens 4 s und holt in den
  ersten 5 s den Fokus. Der neue Tab kann dahinter liegen; der Nutzer sieht
  zuerst die Startmeldung, nicht die App.
- **Unklarer Handoff:** Es gibt keinen Hinweis „läuft bereits“. Der Nutzer
  erwartet möglicherweise eine Fehlermeldung oder ein Fokussieren des
  bestehenden Fensters.
- **Unterschiedliche Browser:** Der Handoff öffnet den Standardbrowser. Wird
  die App in einem anderen Browser/PWA-Fenster genutzt, entsteht dort
  möglicherweise ein zweiter Browserkontext ohne gemeinsame Session.
- **Neue Tabs starten auf `/pwa`:** Nicht auf der zuletzt bearbeiteten Seite;
  der Nutzer muss erneut navigieren.

### 3.2 Datenkonsistenz und paralleles Arbeiten

- **Gemeinsame Datenbank:** Alle Tabs schreiben in dieselbe SQLite-DB.
  Gleichzeitige Änderungen an derselben Person/Rechnung können sich
  überschreiben (Last-Write-Wins); es gibt keine sichtbare Versions- oder
  Konflikterkennung.
- **Veraltete Formulare:** Tab A hält einen Datensatz offen, Tab B ändert ihn;
  Tab A speichert anschließend veraltete Werte.
- **Doppelte Aktionen:** Eine Rechnung kann in zwei Tabs parallel erzeugt oder
  versendet werden; Warnungen/Prüfungen greifen nur im jeweiligen Tab.
- **DB-Verwaltung:** Import/Jahresarchiv (und ggf. „Neue Arbeitsdatenbank“)
  verändern die Datenbasis, die andere Tabs weiterhin anzeigen; ein Backup
  liest nur. Ohne Refresh oder Hinweis entstehen leicht Fehlinterpretationen.
- **Session ist geteilt:** Admin-Login/-Logout in einem Tab wirkt auf alle
  Tabs desselben Browsers. Ein Logout in Tab 1 kann Tab 2 überraschen.
- **Kein Tab-spezifischer Zustand:** Filter, Formulareingaben und
  Navigationsverlauf sind zwar tab-lokal, die Session und DB sind es nicht.

### 3.3 Shutdown-Risiko

- **Globaler Stop aus jedem Tab:** Ein Klick auf „Beenden“ beendet den Server
  für alle Tabs. In der Sidebar ohne Rückfrage; auf der Startseite mit
  Rückfrage.
- **Datenverlust:** Andere Tabs mit ungespeicherten Formularen erhalten keine
  Warnung und können nicht mehr speichern.
- **Verzögerte Rückmeldung:** Andere Tabs zeigen den Offline-Banner erst nach
  bis zu drei fehlgeschlagenen Heartbeats; solange wirken sie bedienbar.
- **Fehlende Berechtigungstrennung:** Jeder lokale Nutzer kann den Server
  beenden; es gibt keine Admin-Beschränkung.
- **Doppelklick/Mehrfachstart:** Zwei schnelle Icon-Klicks können zwei Tabs
  öffnen; der zweite Handoff ist technisch unnötig.

### 3.4 Support und Administration

- **Schwer zu erklären:** „Ein Server, mehrere Tabs“ ist korrekt, aber ohne
  sichtbare Statusinformationen für Anwender nicht nachvollziehbar.
- **Fernwartung:** Ohne PID/Startzeit/Instanz-ID muss der Support im
  Task-Manager oder Log suchen.
- **Tab-Anzahl unbekannt:** Der Support weiß nicht, wie viele Tabs/Anwender
  gerade verbunden sind.
- **Reproduzierbarkeit:** „Bei mir sind drei Fenster“ ist ohne gemeinsame
  Statusanzeige schwer zu diagnostizieren.


---

## 4. Bewertung des Buttons „Anwendung beenden“

### 4.1 Ist das fachlich korrekt?

**Technisch ja, kommunikativ nur teilweise.**

Für eine lokale Server-Anwendung ist es sinnvoll, dass ein expliziter Befehl
den **Server** beendet – sonst bliebe Waitress als Hintergrundprozess zurück.
Es ist auch korrekt, dass danach **alle** Tabs die Verbindung verlieren: Sie
teilen sich denselben Server.

Nicht korrekt bzw. verbesserungswürdig ist die **Vermittlung**:

- Die Beschriftung „Beenden“ ist mehrdeutig: Tab schließen? Abmelden?
  Anwendung schließen? Server beenden?
- Die Sidebar-Variante beendet ohne Rückfrage; die Startseiten-Variante fragt
  nach. Das ist inkonsistent.
- Der auslösende Tab zeigt „Anwendung beendet“, die anderen Tabs erst
  verzögert einen Offline-Banner.
- Es gibt keine Warnung bei ungespeicherten Änderungen in anderen Tabs.
- Jeder lokale Nutzer darf beenden; keine Admin-Rolle nötig.

### 4.2 Denkbare Alternativen

| Variante | Verhalten | Vorteile | Nachteile |
|---|---|---|---|
| **1. Globaler Stop (aktuell, verbessert)** | Ein Befehl beendet Waitress für alle Tabs | einfach, ressourcensicher, ein klarer Serverzustand | alle Tabs verlieren Zugriff; versehentlicher Stop; Datenverlust möglich |
| **2. Nur Tab schließen** | „Beenden“ schließt nur den aktuellen Tab; Server läuft weiter | intuitiv, kein globaler Datenverlust | Server bleibt (bis Last-Tab-Watchdog) laufen; Nutzer erwartet evtl. vollständiges Ende; Ressourcen |
| **3. Zwei getrennte Aktionen** | „Diesen Tab schließen“ und „Server beenden“ | eindeutig; beide Bedürfnisse erfüllt | mehr UI, mehr Erklärung; „Tab schließen“ ist per Browser oft blockiert |
| **4. Abmelden/Verbindung trennen vs. Server beenden** | Session beenden getrennt vom Prozess | klare Semantik für Mehrbenutzer | zusätzliche Begriffe; für Einzelplatz übertrieben |
| **5. Nur letzter Tab beendet Server** | Server endet automatisch nach Schließen aller Tabs; expliziter Stop nur Admin/Notfall | kein versehentlicher Stop während der Arbeit | Server läuft weiter, wenn Tabs offen bleiben; 45-s-Verzögerung; unerwartetes Ende |

### 4.3 Bewertung

Für MANIFeST OU ist ein **globaler Server-Stop** weiterhin sinnvoll, weil die
Anwendung lokal auf einem Rechner läuft und der Server nicht verwaist bleiben
soll. Er muss aber:

- eindeutig „Server beenden“ heißen,
- den Geltungsbereich nennen („beendet die Anwendung für alle Tabs“),
- immer eine Bestätigung verlangen,
- möglichst nur für Admin/Server-Verantwortliche verfügbar sein,
- andere Tabs sofort und deutlich informieren,
- vor ungespeicherten Änderungen warnen (soweit technisch möglich).

„Nur diesen Tab schließen“ sollte separat als Browser-/Tab-Aktion erklärt
werden (z. B. Strg+W), nicht mit dem Server-Stop vermischt.


---

## 5. Fehlende Transparenz für den Nutzer

### 5.1 Was der Nutzer heute nicht erkennt

- **Wie viele Server laufen:** Es gibt keine sichtbare Anzeige „ein Server“.
  Der Nutzer schließt von mehreren Tabs auf mehrere Instanzen.
- **Wie viele Tabs offen sind:** Keine Anzeige, kein Hinweis beim Handoff.
- **Ob ein neuer Server gestartet wurde:** Der Splash erscheint bei jedem
  Klick, obwohl beim Zweitstart nur ein Tab geöffnet wird.
- **Welche Datenbank aktiv ist:** Der Pfad steht nur auf `/admin/database/`
  und ist für normale Nutzer durch den Admin-Guard nicht erreichbar.
- **Seit wann der Server läuft:** Keine Startzeit, keine Laufzeit.
- **Welche Instanz/PID:** Nur im Log, nicht in der Oberfläche.
- **Ob die anderen Tabs noch aktuell sind:** Kein Refresh-Hinweis nach
  Datenbankänderungen in einem anderen Tab.
- **Ob „Beenden“ den Server oder nur den Tab meint:** Keine eindeutige
  Beschriftung; unterschiedliche Rückfragen.

### 5.2 Sinnhaftigkeit einzelner Statusinformationen

| Information | Nutzen für Anwender | Technische Machbarkeit | Bewertung |
|---|---|---|---|
| **Aktive Datenbank (Pfad)** | hoch – beantwortet „welche Daten sehe ich?“ | vorhanden in `DATABASE_PATH`; bereits auf Admin-Seite | **Aufnehmen**, für alle sichtbar, ggf. Pfad aufklappbar |
| **Datenbanktyp** (Standard/benutzerdefiniert/Dev) | hoch – verständlicher als ein langer Pfad | vorhanden (`_active_db_info`) | **Immer sichtbar** als kurzes Label |
| **Server läuft/beendet** | sehr hoch – zentrale Frage | Health/Heartbeat vorhanden, kein Status-Push | **Immer sichtbar** (grüner/roter Status) |
| **Startzeit der Instanz** | mittel – Vertrauen, „läuft seit …“ | beim App-Start leicht ermittelbar | **Anzeigen**, kurz und lesbar |
| **PID** | niedrig für Anwender, hoch für Support | Prozess-PID vorhanden | **Nur Diagnose/Admin**, nicht im Hauptbildschirm |
| **Instanz-ID** | niedrig für Anwender, mittel für Support | Hash/ID aus Launcher ableitbar | **Nur Diagnose**, kurz (z. B. 6 Zeichen) |
| **Aktuelle URL** | niedrig – Adresszeile zeigt sie | `request.url` verfügbar | **Nicht nötig**; höchstens in Verbindungsinfo |
| **Anzahl Tabs** | mittel – erklärt Handoff, aber nicht autoritativ | derzeit **nicht** vorhanden; nur clientseitig approximierbar | **Optional**, als „ca./in diesem Browser“; nicht für Entscheidungen |

### 5.3 Anzahl geöffneter Tabs – technische Einordnung

Der aktuelle Heartbeat ist **global**: `touch_activity()` speichert nur eine
Zeit, keine Tab-/Fenster-ID (`runtime_control.py:8-26`). Aus
`/pwa/runtime/heartbeat` lässt sich daher **nicht** ableiten, wie viele Tabs
offen sind.

Eine Anzeige wäre nur näherungsweise möglich:

- **Clientseitig (gleicher Browser):** pro Tab eine zufällige ID in
  `sessionStorage`, Heartbeat per `BroadcastChannel`/`localStorage`
  koordinieren. Das zählt Tabs desselben Browserprofils, nicht andere
  Browser/Geräte.
- **Serverseitig:** Heartbeat mit Tab-ID + TTL-Registry. Das zählt auch
  mehrere Geräte, ist aber aufwendiger und durch Hintergrund-Drosselung,
  Abstürze, Privatmodus und doppelte Tabs ungenau.
- **Grenzen:** Ein eingefrorener Tab sendet keine Heartbeats; ein Crash
  hinterlässt eine Leiche; ein neuer Tab kann eine alte ID wiederverwenden.
  Die Anzeige müsste „ca.“ oder „mindestens“ heißen.

**Empfehlung:** Tab-Anzahl höchstens als optionale Diagnose-/Komfortanzeige
(„In diesem Browser: 2 Tabs“) einführen. Sie darf nicht Grundlage für
Server-Shutdown oder Datenkonsistenz-Entscheidungen sein.


---

## 6. Empfohlene Zielstrategie A/B/C

### 6.1 Bewertung der Varianten

| Kriterium | **A: Tabs ausdrücklich unterstützen** | **B: Tabs zulassen, aber transparenter machen** | **C: Weitere Tabs verhindern** |
|---|---|---|---|
| **Benutzerfreundlichkeit** | hoch für Power-User; erfordert aktives Tab-Management | hoch; natürlicher Browser-Workflow bleibt | niedrig bis mittel; blockiert legitime Parallelarbeit |
| **Verständlichkeit** | mittel ohne Erklärung; hoch mit Status/Tab-UI | hoch mit kurzen Hinweisen/Status | vordergründig hoch, aber „warum geht das nicht?“ |
| **Administrationsaufwand** | mittel–hoch: Tab-Registry, Sync, Doku | niedrig–mittel: Status, Texte, ggf. Handoff-Hinweis | hoch: bestehenden Tab zuverlässig fokussieren ist browserabhängig; PWA-/Fensterlogik |
| **Risiko von Fehlinterpretationen** | mittel | niedrig–mittel | mittel (Nutzer öffnen URL manuell oder nutzen anderen Browser) |
| **Eignung für MANIFeST OU** | gut für erfahrene Nutzer; für einen Vereinsalltag eher überdimensioniert | **sehr gut** | gering; erschwert bewährte Arbeitsweise |

### 6.2 Empfehlung: Variante B, mit ausgewählten A-Elementen

**Variante B ist die beste Zielstrategie.**

Begründung:

- Das Mehr-Tab-Arbeitsmodell ist für Loads, Rechnungen, Mitglieder und
  Datenbank sinnvoll und soll nicht blockiert werden.
- Der technische Aufwand für echte Tab-Verwaltung (A) ist für den Nutzen
  eines lokalen Vereinswerkzeugs zu hoch.
- C ist technisch unsicher (bestehenden Tab fokussieren) und für den Nutzer
  frustrierend.
- Die größten Probleme sind **nicht die Tabs selbst**, sondern die fehlende
  Erklärung und die unklare Beenden-Semantik. Diese lassen sich mit B
  wirksam lösen.

**B+ (empfohlene Ausprägung):**

1. Multi-Tab als normalen, dokumentierten Arbeitsstil beibehalten.
2. Beim Handoff klar sagen: „MANIFeST läuft bereits – es wird ein weiterer
   Tab geöffnet. Es läuft nur ein Server.“
3. Einen kleinen, immer sichtbaren Statusbereich anbieten
   (Server läuft, Datenbanktyp, Startzeit; Details aufklappbar).
4. „Beenden“ eindeutig als „Server beenden“ kennzeichnen, mit Bestätigung
   und Geltungsbereich für alle Tabs.
5. Andere Tabs beim Shutdown sofort und deutlich informieren.
6. Optional: eine unaufdringliche Tab-Anzeige („In diesem Browser: 2 Tabs“)
   als Komfort, nicht als Steuerungsgrundlage.


---

## 7. Konkrete Empfehlungen für eine spätere ACT-Phase

> **Hinweis:** Dies ist eine Empfehlungsliste, keine Umsetzung. In dieser
> Analyse wurden keine Dateien außer diesem Bericht geändert.

### 7.1 Priorität 1 – Verständlichkeit und Sicherheit

1. **Beenden-Semantik klären**
   - Sidebar und Startseite einheitlich „Server beenden“ nennen.
   - Immer eine Bestätigung verlangen, auch in der Sidebar.
   - Text: „Beendet MANIFeST für **alle geöffneten Tabs**. Nicht gespeicherte
     Eingaben in anderen Tabs gehen verloren.“
   - Prüfen, ob der Button nur für Admin/Server-Verantwortliche sichtbar sein
     soll; mindestens aber die Bestätigung erzwingen.

2. **Handoff verständlich machen**
   - Beim Zweitstart nicht erneut eine 4-Sekunden-Startmeldung zeigen.
   - Stattdessen kurze, klare Rückmeldung: „MANIFeST läuft bereits. Ein
     zusätzlicher Tab wird geöffnet. Es läuft nur ein Server.“
   - Den Fokus nicht durch die Startmeldung zurückholen, nachdem der neue Tab
     geöffnet wurde.
   - Doppelklick-Entprellung prüfen, damit zwei schnelle Klicks nicht zwei
     Tabs öffnen.

3. **Sofortige Shutdown-Information für alle Tabs**
   - Der auslösende Tab zeigt bereits einen Shutdown-Bildschirm.
   - Andere Tabs sollten unmittelbar einen klaren, blockierenden Zustand
     „Server wurde beendet“ erhalten, nicht erst nach bis zu 60 s.
   - Bis dahin dürfen sie nicht so wirken, als könnten sie noch speichern.

4. **Datenbankstatus für alle sichtbar machen**
   - Kurzes Label im Kopf/Statusbereich: „Standarddatenbank (ProgramData)“
     oder „Benutzerdefinierte Datenbank“.
   - Vollständigen Pfad in einem aufklappbaren Detail oder auf einer
     Statusseite; nicht nur hinter dem Admin-Login.
   - Bei Entwicklungsdatenbank einen deutlichen, aber nicht alarmierenden
     Hinweis zeigen.

### 7.2 Priorität 2 – Komfort und Transparenz

5. **Kompakter Serverstatus**
   - „Server läuft“ / „Server beendet“.
   - „Läuft seit 22:42“ (Startzeit).
   - Optional kurze Instanz-ID und PID nur in einem Diagnosebereich.
   - Die bestehende Lizenzanzeige in der Sidebar ist ein geeigneter Ort für
     eine ergänzende Statuszeile.

6. **Tab-Anzahl optional und ehrlich**
   - Nur wenn zuverlässig genug: „In diesem Browser: 2 Tabs“.
   - Immer als Näherung kennzeichnen; keine harten Entscheidungen daran
     knüpfen.
   - Keine Anzeige von Tab-Anzahl erzwingen, wenn sie technisch nicht stabil
     ist.

7. **Unaufdringlicher Hinweis auf neue Tabs**
   - Einmaliger Banner/Toast beim Handoff: „Dies ist ein zusätzlicher Tab.
     Deine Arbeit in anderen Tabs bleibt erhalten.“
   - Kein wiederholtes Einblenden bei jeder Navigation.

### 7.3 Priorität 3 – Datenkonsistenz und Tests

8. **Schutz vor veralteten/parallelen Änderungen**
   - Bei DB-verändernden Aktionen (Import, Jahresarchiv, neue
     Arbeitsdatenbank) einen Hinweis auf andere Tabs erwägen; ein Backup
     liest nur.
   - Bei kritischen Formularen (Rechnungen, Mitglieder) auf doppelte
     Übermittlung achten; ggf. später eine Versions-/Konfliktprüfung prüfen.
   - Vor einem globalen Shutdown ungespeicherte Änderungen erkennen und
     warnen, soweit machbar.

9. **Testfälle für eine spätere Umsetzung**
   - Erststart, Zweitstart, Drittstart; zwei sehr schnelle Klicks.
   - Shutdown aus Tab 1 bei drei geöffneten Tabs: Reaktion in Tab 2/3 messen.
   - Einen von drei Tabs schließen; alle Tabs schließen (Watchdog 45 s).
   - Server neu starten, während alte Tabs offen bleiben.
   - DB-Import in Tab 1, während Tab 2 ein Formular offen hält.
   - Admin-Logout in einem Tab und Wirkung auf andere Tabs.
   - Hintergrund-Tab (Timer-Drosselung) und Standby.
   - Standardbrowser vs. PWA-Fenster vs. anderer Browser.
   - Startmeldung: Dauer und Fokusverhalten beim Handoff.

10. **Dokumentation/Schulung**
    - Ein Satz für Anwender: „Das Icon öffnet eine weitere Ansicht; es startet
      nicht die Anwendung neu. Es läuft immer nur ein Server.“
    - „Beenden“ beendet den Server für alle Tabs; „Tab schließen“ ist eine
      Browserfunktion (Strg+W).
    - Hinweis, dass mehrere Tabs dieselbe Datenbank teilen und Änderungen
      sofort für andere Tabs gelten.

### 7.4 Was ausdrücklich nicht empfohlen wird

- Weitere Tabs technisch zu verhindern (Variante C).
- PID oder Instanz-ID prominent im normalen Dashboard anzuzeigen.
- Die Tab-Anzahl als harte Steuerungsgröße für Shutdown oder Datenlogik zu
  verwenden.
- Den globalen Server-Stop ohne eindeutige Beschriftung/Bestätigung
  beizubehalten.


---

## 8. Grenzen dieser Bewertung und offene Fragen

- Diese Analyse stützt sich auf den aktuellen Code, die bestehenden
  Live-Beobachtungen und die beschriebenen manuellen Tests. Es wurden in
  diesem Auftrag **keine** Server gestartet, keine Tabs automatisiert und
  keine Codeänderungen vorgenommen.
- Das genaue Browserverhalten (neuer Tab vs. neues Fenster, Fokus, PWA)
  hängt vom Standardbrowser und dessen Einstellungen ab. Die Anwendung kann
  es nicht erzwingen.
- Offen für eine spätere Produktentscheidung:
  - Soll „Server beenden“ nur Admins erlaubt sein?
  - Soll die Tab-Anzahl überhaupt angezeigt werden, oder genügt der Hinweis
    „ein Server, mehrere Tabs“?
  - Soll der Handoff künftig einen bestehenden Tab fokussieren (technisch
    unsicher) oder bewusst immer einen neuen Tab öffnen?
  - Wie sollen andere Tabs über Datenbankänderungen/Imports informiert
    werden?
- Der Bericht ändert keine Launcher-, Handoff- oder Browserlogik und
  enthält keine Implementierungsempfehlung, die in diesem Auftrag umgesetzt
  wurde.

### Quellen (Code-Referenzen)

- `manifest_launcher.py`: Guard/Handoff `:189-205`, Secrets `:390`,
  Browser `:400-410`, Readiness `:426-440`, Watchdog `:602-611`,
  Hauptstart `:632-643`.
- `app/helpers/single_instance.py`: `handoff_to_existing_instance`,
  `_open_url`, Health-Check.
- `start_manifest_prod.vbs`: Startmeldung/Launcher-Start.
- `splash.hta`: Mindestanzeige 4 s (`:145`), Fokus (`:290-292`).
- `app/routes/pwa.py`: Health `:61-67`, Shutdown `:340-351`.
- `app/helpers/runtime_control.py`: globales Shutdown-/Aktivitätsflag.
- `app/templates/base.html`: Sidebar-Beenden `:347-349`, Shutdown-JS
  `:480-517`, Heartbeat/Disconnect `:562-594`.
- `app/templates/pwa/home.html`: Beenden-Kachel mit Rückfrage `:170-236`.
- `app/routes/admin_database.py`, `app/templates/admin/database.html`:
  aktive Datenbank/DB-Typ (nur Admin-Bereich).

