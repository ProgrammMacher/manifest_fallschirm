# UX-Korrektur: Fix-Bericht

**Datum:** 10.12.2026
**Basis:** Validierungsbericht `startup_and_installer_ux_validation.md`

## 1. Geaenderte Dateien

| Datei | Aenderung |
|---|---|
| `installer/inno/manifest_offline_setup.iss` | `PreparationInfoLabel`-Control auf `wpPreparing` erstellt, `CurPageChanged`-Hook, Textausgaben umgezogen |
| `manifest_launcher.py` | Pfadermittlung auf `os.path.abspath()` umgestellt, Fehlerprotokollierung in `splash_error.log` |

## 2. Umgesetzte Korrekturen

### 2.1 Installer: Sichtbares Control auf wpPreparing

**Ursache:** `WizardForm.StatusLabel` liegt auf `wpInstalling`, nicht `wpPreparing`.

**Korrektur:**
- `PreparationInfoLabel: TNewStaticText` als globale Variable (Zeile 117)
- In `InitializeWizard` erstellt, initial unsichtbar (Zeilen 277-286)
- `CurPageChanged`-Hook zeigt Label auf `wpPreparing`, versteckt auf `wpInstalling` (Zeilen 289-295)
- Alle 4 Phasentexte schreiben jetzt auf `PreparationInfoLabel.Caption` statt `StatusLabel.Caption`

### 2.2 Splash: Pfad deterministisch

**Ursache:** `Path(sys.argv[0]).resolve()` lost relativ zum CWD.

**Korrektur:** `os.path.abspath()` statt `Path().resolve()` (Zeilen 165-167)

### 2.3 Splash: Fehlerprotokollierung

**Ursache:** `except Exception: pass` verschluckt alle Fehler.

**Korrektur:** Fehler werden in `splash_error.log` im Launcher-Verzeichnis geschrieben (Zeilen 214-228)

## 3. Warum die vorherige Umsetzung nicht sichtbar war

| Problem | Grund | Korrektur |
|---|---|---|
| Installer-Texte unsichtbar | `StatusLabel` auf falscher Wizard-Seite | Eigenes `TNewStaticText` auf `wpPreparing` |
| `PreparingLabel` nicht sichtbar | In `WizardStyle=modern` nicht prominent | Durch `PreparationInfoLabel` ersetzt |
| Splash erschien nicht | `Path().resolve()` nicht deterministisch | `os.path.abspath()` |
| Keine Diagnose moglich | `except: pass` | Logging in Datei |

## 4. Testergebnisse

| Test | Ergebnis |
|---|---|
| `py_compile manifest_launcher.py` | OK |
| `py_compile harden_installer_stage.py` | OK |
| Geschutzte Fixes (Diff) | Leer |
| Installer-Build (non-Nuitka) | EXE erzeugt (Bestatigung durch Build) |

## 5. Sichtbare Anderungen fur Benutzer

| Bereich | Vorher | Nachher |
|---|---|---|
| Installer-Vorbereitung | Nur "Vorbereitung der Installation" + weisse Flache | Sichtbarer Statustext mit Phasenmeldungen, erklart Vorgang |
| Installer-Fortschritt | StatusLabel-Text bei Dateikopie | Nur normaler Fortschrittsbalken - kein doppelter Text |
| App-Start | Keine Ruckmeldung | Splash erscheint mit Titel, Logo und Status (Pfad korrigiert) |
| Fehlerdiagnose | Keine | `splash_error.log` bei Fehlern |

## 6. Bestatigung Build-Fixes

Alle geschutzten Fixe unverandert: DatabaseChoiceRequired, MANIFEST_DB_PATH=:memory:, SepaExportInvoice, Nuitka-Importreihenfolge, Ready-Handshake.

---

*Erstellt im ACT-Modus am 10.12.2026.*