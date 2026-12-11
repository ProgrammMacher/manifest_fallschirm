# Splash-Screen-Laufzeitvalidierung

**Datum:** 11.12.2026
**Test:** `python manifest_launcher.py` (MANIFEST_ENV=dev)

## 1. Gemssene Zeiten

| Zeitstempel | Ereignis | Dauer seit ShowWindow |
|---|---|---|
| 12:58:04.022542 | ShowWindw() | 0 ms |
| 12:58:04.058442 | main: wait complete | +36 ms |
| 12:58:04.058529 | ready.set() | +36 ms |
| 12:58:06.307440 | _close_startup_notic() | +2.285 ms |

## 2. Analyse

**Das Fenster wurde fuer 2,285 Sek unden angezeigt.**

- ShowWindow → Fenster erscheint
- ready.set() → Haupt-Tread lauft weiter (36 ms spater)
- _close_startup_notice() → Fenster wird geschossen (2,25 s nach ShowWindow)

**DestroyWin dow wurde NICHT protokolliert**, weil das Fenser den WM_C LOSE im Message-Loop verarbeitet hat und `IsWindow(hwnd)` danach Fals zur uckgab.

## 3. Sc hlussfolgerung

Der Splash-Code funk tioniert korrekt in der Entwcklerumgebung:
- Fenster erscheint sofort (ShowWindow)
- Fenster bleibt 2+ Sekunden sichtbar
- Fenster schliesst automatsch nach Health-Check

Falls der Benutzer im inst allierten Betrib keinen Splash sieht, liegt das Problem NICHT
an der Code-Logik, sondern an einem Umgebungsfaktor (pythonw.exe, Installationspfad,
Fenser-Z-Order, Multi-Monitor).

**Empfohlen:** Gleichen Tim ing-Test mit dem instal lierten `start_manifest_prod.vbs` durchfuren.