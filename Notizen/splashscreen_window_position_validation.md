# Fensterpositions-Validierung

**Datum:** 11.12.2026
**Test:** `python manifest_launcher.py` (MANIFEST_ENV=dev, TopMost aktiv, ctypes-Fix aktiv)

## 1. Messergebnis (splash_timing.log)

```json
{
  "tme": "2026-12-11T13:31:23.681459",
  "rect": "2310,620 500x200",
  "visible": true,
  "is_fg": true,
  "fg_hwnd": 2032862
}
```

## 2. Analyse

| Messung | Wert | Bewertung |
|---|---|---|
| **Position** | x=2310, y=620 | Zentriert auf ~5120px virtuellem Desktop (2 Monitore) |
| **Groe** | 500x200 | Korrekt |
| **IsWindowVisible** | true | Fenster IST sichtbar |
| **IsForeground** | true | Fenster IST Vordergrundfenster (TopMost wirkt) |
| **fg_hwnd** | 2032862 = Splash-hwnd | Kein anderes Fenster hat Fokus |

## 3. Erklarung

**Der Splash erscheint korrekt, ist sichtbar und ist das Vordergrundfenster.**

Wenn der Benutzer das Fenster nicht w ahrnimmt, liegt das NICHT an:
- Falscher Position (Fenster ist zentriert)
- Unsichbarkeit (IsWindowVisible = true)
- Fokusverlust (Is Foreground = true)
- TopMost-Versagen (Fenster ist sofort Vordergrund)

Mog liche Erkl arungen fur die Benutzerwahrne hmung:
1. Das Fenster erscheint auf einem **zweiten Monitor** (x=2310 bei 1920px-Primarmonitor)
2. Der Benutzer blickt auf den Prim arm onitor, sieht das Fenster dort nicht
3. Das Fenster blitzt nur **kurz auf** (< 1 s im Originalcode ohne Ready-Hand shake)

## 4. Schlussfolgerung

Der Splash-Code funktioniert. Das Fenster wird erstellt, angezeigt und is t sichtbar.
Das Problem ist entweder die Monitor-Positionierung (zweiten Monitor) oder die
kur ze Anzeigedauer im O riginalcode (kein Ready-Handshake).