# Änderungsdokumentation: Splash-Screen und Installer-UX

**Stand:** 10.12.2026  
**Basis-Commit:** `94618ff1`

## Geänderte Dateien

| Datei | Änderungen |
|---|---|
| `manifest_launcher.py` | 5 Änderungen (Splash) |
| `installer/inno/manifest_offline_setup.iss` | 3 Änderungen (Installer) |

## manifest_launcher.py – Splash-Screen

### Änderung 1: Ready-Event (Zeile 12)

```python
_startup_window_ready = threading.Event()
```

Neu. Dient als Synchronisations-Handshake zwischen Splash-Thread und Haupt-Thread.

### Änderung 2: WS_EX_TOPMOST (Zeile 119)

```
Vorher:  0x00040000  # WS_EX_APPWINDOW | WS_CAPTION | WS_SYSMENU
Nachher: 0x00040008  # + WS_EX_TOPMOST
```

Fenster erscheint garantiert im Vordergrund.

### Änderung 3: ShowWindow vor Logo (Zeilen 140-150)

`ShowWindow`/`UpdateWindow`/`_startup_window_ready.set()` wurden VOR Logo-/GDI+-Laden
verschoben. Fenster erscheint sofort mit Titel und Text; Logo lädt danach.

### Änderung 4: Pfad-Fix + Logo-Wechsel (Zeilen 165-169)

```python
# Vorher:
launcher_dir = Path(globals().get("__file__", sys.argv[0])).resolve().parent
logo_path = image_dir / "Head_Logo.png"

# Nachher:
launcher_dir = Path(os.path.dirname(os.path.abspath(
    globals().get("__file__") or sys.argv[0]
)))
logo_path = image_dir / "HU_Bleistift.png"
```

`os.path.abspath()` statt `Path().resolve()` für deterministischen Pfad.
`HU_Bleistift.png` ist die Icon-Quelle → Wiedererkennung.

### Änderung 5: Fehlerprotokollierung (Zeilen 215-228)

```python
# Vorher:
except Exception:
    pass

# Nachher:
except Exception:
    try:
        import traceback
        ...schreibt nach splash_error.log...
    except Exception:
        pass
```

Fehler werden nicht mehr lautlos verschluckt.

### Änderung 6: Statustext (Zeile 310)

```
Vorher:  "wird gestartet ...\nBitte einen Moment Geduld."
Nachher: "MANIFeST OU wird gestartet\nBitte warten. Die Anwendung wird geladen."
```

## installer/inno/manifest_offline_setup.iss – Installer

### Änderung 1: PreparationInfoLabel (Zeile 117)

Neue globale Variable `PreparationInfoLabel: TNewStaticText`.

### Änderung 2: Label-Erstellung + CurPageChanged (Zeilen 277-295)

In `InitializeWizard`: Label auf WizardForm erstellt, WordWrap, Bold, initial unsichtbar.
Neue Funktion `CurPageChanged`: sichtbar auf `wpPreparing`, versteckt auf `wpInstalling`.

### Änderung 3: Status-Texte in PrepareToInstall (Zeilen 411-414, 463, 474, 502)

Alle Statusmeldungen schreiben auf `PreparationInfoLabel.Caption` (sichtbar auf
Vorbereitungsseite) statt auf `StatusLabel` (installierende Seite).

### Neue Status-Texte

| Phase | Text |
|---|---|
| Einstieg | MANIFeST OU wird fuer die Installation vorbereitet. Die Installation prueft Lizenz und Laufzeitkonfiguration. Dieser Vorgang kann einen Moment dauern - bitte warten Sie. |
| Vor Extraktion | Erforderliche Pruefdateien werden bereitgestellt – bitte warten … |
| Nach Extraktion | Lizenz und Laufzeitkonfiguration werden geprueft … |
| Vor Exec | Installationsdaten werden geprueft und gespeichert … |

## Unveränderte Bereiche (geschützte Fixes)

- DatabaseChoiceRequired
- MANIFEST_DB_PATH=:memory:
- SepaExportInvoice
- Nuitka-Importreihenfolge
- secrets/license-Sicherheitslogik
- Ready-Handshake-Implementierung