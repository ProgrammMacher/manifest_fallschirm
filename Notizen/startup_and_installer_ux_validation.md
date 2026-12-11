# UX-Validierung: Diskrepanz zwischen Implementierung und Benutzerwahrnehmung

**Datum:** 10.12.2026
**Anlass:** Realer manueller Test des erzeugten Installers `manifest_ou_1_3.exe`
**Status:** Die umgesetzten UX-Anderungen werden vom Benutzer NICHT wahrgenommen.
**Auftrag:** Diskrepanz aufklaren, KEINE neuen Anderungen implementieren.

## 1. Erwartetes Verhalten laut Implementierung

| Bereich | Was der Code tun soll |
|---|---|
| Installer-Vorbereitung | 4 wechselnde Statusmeldungen auf `WizardForm.StatusLabel` + statischer Erlauterungstext auf `WizardForm.PreparingLabel` |
| Start nach Installation | Splash-Fenster mit Titel, Status und HU_Bleistift-Logo erscheint sofort, Haupt-Thread wartet per Ready-Event, Fenster schliesst nach Readiness-Check automatisch |
| Normaler App-Start | Identisches Splash-Verhalten wie oben |

## 2. Tatsachlich sichtbares Verhalten (Benutzerbericht)

| Bereich | Was der Benutzer sieht |
|---|---|
| Installer-Vorbereitung | "Vorbereitung der Installation" / "Das Setup bereitet die Installation von MANIFeST OU auf diesem Computer vor." - danach grosse weisse Flache, kein benutzerdefinierter Text sichtbar |
| Start nach Installation | Klick auf Fertigstellen -> keine sichtbare Ruckmeldung -> Wartezeit -> Anwendung erscheint irgendwann |
| Normaler App-Start | Doppelklick auf Verknupfung -> mehrsekundige Wartezeit ohne sichtbare Ruckmeldung -> Anwendung erscheint |

## 3. Welche Anderungen tatsachlich sichtbar werden

**Keine der umgesetzten UX-Anderungen wird im realen Ablauf sichtbar.**

- Die Statusmeldungen im Installer sind nicht auf der sichtbaren Vorbereitungsseite zu sehen.
- Der PreparingLabel-Text ist nicht erkennbar (entweder nicht sichtbar oder von Inno-Standardtexten uberlagert).
- Der Splash-Screen erscheint entweder nicht, zu kurz, oder hinter anderen Fenstern.


## 4. Welche Anderungen NICHT sichtbar werden (mit Ursachen)

### 4.1 Installer-Statusmeldungen - URSACHE: Falsches Wizard-Control

**Befund:** `WizardForm.StatusLabel` gehort zur **Installationsseite** (`wpInstalling`), nicht zur **Vorbereitungsseite** (`wpPreparing`). Die `PrepareToInstall`-Funktion lauft wahrend die Vorbereitungsseite angezeigt wird. Das Setzen von `StatusLabel.Caption` in dieser Phase hat KEINEN sichtbaren Effekt.

### 4.2 Installer-PreparingLabel - URSACHE: Unklare Sichtbarkeit in WizardStyle=modern

**Befund:** Der mehrzeilige `PreparingLabel.Caption`-Text wird zwar gesetzt, ist aber im `WizardStyle=modern` entweder nicht sichtbar, zu unauffallig positioniert, oder wird von Inno mit dem Standardtext uberschrieben. Der Benutzerbericht nennt nur die beiden Standardzeilen.

### 4.3 Splash-Screen - URSACHE: Silently failing + Pfadproblem

**Befund:** Der Splash-Thread lauft als Daemon mit `except Exception: pass`. Jeder Fehler fuhrt zum lautlosen Abbruch. Der Haupt-Thread wartet 2 Sekunden auf das Ready-Event, lauft dann weiter - der Benutzer sieht NICHTS.

Mogliche Fehlerquellen im installierten Kontext:
- `sys.argv[0]` enthalt nur Dateinamen, nicht absoluten Pfad
- `Path(sys.argv[0]).resolve().parent` lost relativ zum CWD auf
- PNG/ICO werden nicht gefunden, GDI+ schlagt fehl
- Zusatzlich: kein `WS_EX_TOPMOST`, Fenster kann verdeckt werden

## 5. Ursachen der Abweichung - Zusammenfassung

| Problem | Grund | Schwere |
|---|---|---|
| Installer-Statusmeldungen unsichtbar | `StatusLabel` ist auf `wpInstalling`, nicht `wpPreparing` | Kritisch |
| PreparingLabel nicht wahrnehmbar | In `WizardStyle=modern` nicht prominent sichtbar | Kritisch |
| Splash erscheint nicht | Pfadproblem + `except: pass` verschluckt Fehler | Kritisch |
| Splash nicht im Vordergrund | Kein `WS_EX_TOPMOST` | Mittel |

## 6. Konkrete Korrekturmassnahmen

### 6.1 Installer: Sichtbares Control auf wpPreparing

Die vier `StatusLabel.Caption`-Zuweisungen aus `PrepareToInstall` ENTFERNEN (sie zeigen auf das falsche Control). STATTDESSEN ein eigenes, grosses `TNewStaticText`-Label auf der `wpPreparing`-Seite erstellen (in `InitializeWizard`) und dessen Caption bei jedem Schritt andern.

### 6.2 Splash: Pfad deterministisch korrigieren

Statt `Path(sys.argv[0]).resolve().parent`:
```python
import os
_launcher_file = globals().get("__file__") or sys.argv[0]
launcher_dir = Path(os.path.dirname(os.path.abspath(_launcher_file)))
```

### 6.3 Splash: Fehlerprotokollierung

`except Exception: pass` durch Logging in eine Datei ersetzen.

### 6.4 Splash: WS_EX_TOPMOST (optional)

`0x00040000` auf `0x00040008` in Zeile 119 andern - nur falls Fenster nach Fix 6.2 erscheint aber verdeckt wird.

## 7. Prioritaten

| Rang | Massnahme | Begrundung |
|---|---|---|
| 1 | Installer: Sichtbares Control auf wpPreparing | Zentrale Anderung aktuell wirkungslos |
| 2 | Splash: Pfad deterministisch korrigieren | Splash erscheint sonst nie |
| 3 | Splash: Fehlerprotokollierung | Ermoglicht Diagnose |
| 4 | Splash: WS_EX_TOPMOST | Nur bei nachgewiesener Verdeckung |

## 8. Fazit

Die Anderungen wurden korrekt implementiert, wirken aber auf die **falschen** Wizard-Controls (`StatusLabel` statt eines sichtbaren Elements auf `wpPreparing`) bzw. scheitern an einem **nicht-deterministischen Pfad** im Splash-Thread.

Beide Probleme sind mit uberschaubarem Aufwand behebbar. Dieser Bericht dient als Grundlage fur einen nachfolgenden Korrektur-Auftrag.

---

*Erstellt im ACT-Modus am 10.12.2026. Keine Code-Anderungen.*
