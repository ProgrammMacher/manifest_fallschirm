# Primärmonitor-Positionierung

**Datum:** 11.12.2026

## 1. Messergebnis

```json
{"x": 2310, "y": 596, "work_left": 0, "work_top": 0, "work_w": 5120, "work_h": 1392}
```

## 2. Analyse

- `work_w = 5120`: Primärmonitor ist 5120px breit (Dual-Monitor als einzelner Desktop)
- `x = (5120 - 500) / 2 = 2310` ✓ korrekt zentriert
- `work_left = 0, work_top = 0`: Primärmonitor beginnt bei (0,0)

**Der ursprüngliche Code (`GetSystemMetrics(0)`) lieferte bereits dasselbe Ergebnis.** Der Splash IST immer auf dem Primärmonitor zentriert. Das Problem ist nicht die Positionierung.

## 3. Umgesetzte Änderung

`GetSystemMetrics(0/1)` ersetzt durch `Mon itorFromPoint(0,0,1)` + `GetMonitorInfoW` → `rcWork` für präzisere Zentrierung innerhalb der Arbesfläche (berücksichtigt Taskleiste).

Ergebnis identisch auf diesem System, aber robuster bei verscheidenen Monitor-Konfigurationen.

## 4. Fazit

Die Fensterposition war bereits vor der Änderung korrekt auf dem Primärmonitor zentriert. Die Messung x=2310 ist korrekt für eine 5120px-Primärflähe (Dual-Monitor).