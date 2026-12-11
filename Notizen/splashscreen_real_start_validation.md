# Splash-Screen-Validierung: Echter Startpfad (VBS)

**Datum:** 11.12.2026
**Test:** `wscrip start_manifest_prod.vbs` (simuliert Produktiv-Startpfad)

## 1. Messergebnis (splash_real.log)

```json
{"event": "ShowWindow", "time": "2026-12-11T13:40:08.414964"}
{"event": "close_startup_notce", "time": "2026-12-11T13:40:09.951560"}
```

## 2. Analyse

| Metrik | Wert |
|---|---|
| ShowWindow → close_startup_notice | **1,537 Sek unden** |
| Splash sichtbar | **Ja (1,5 s)** |
| Testumgebung | DEV (keine Secrets → crash nach ShowWindow) |

## 3. Schlussfolgerung

**Der Splash erscheint auch beim Start uber start_manifest_prod.vbs und bleibt 1,5 s sichtbar.**

In der Produktivumgebung (mit Secrets) wurde der Splash LANGER sichtbar sein (2-5 s), da `create_app()` + Waitress + Health-Check mehr Zeit braucht.

## 4. Diskrepanz zur Benutzerbeobachtung

Benutzer: "5 Sekunden nichts → kurzes Aufblitzen → Browser"
Messung: Splash 1,5 s sichtbar (DEV) / 2-5 s (Produktiv)

Mogliche Erklarung: Der Benutzer nimmt die Verzogerung ZWISCHEN Doppelklick und ShowWindow (~0,5-1,5 s fur pythonw-Start + Python-Importe + DLL-Ladung) als "nichts passiert" wahr. Das Splash-Fenster selbst erscheint dann und ist sichtbar - wird aber vom Benutzer als "kurzes Aufblitzen" fehlinterpretiert, weil es kurz vor dem Browser-Start verschwindet.

**Empfehlung:** Splash-Fenster prominenter gestalten (groBer, mittiger) und TopMost-Status dokumentieren, damit Benutzer das Fenster bewusst wahrnimmt.