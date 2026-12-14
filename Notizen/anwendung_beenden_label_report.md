# Ergebnisbericht: Label-Änderung „Anwendung beenden“

**Datum:** 14.12.2026  
**Umfang:** Ausschließlich sichtbare Beschriftung des Beenden-Buttons. Keine Funktions-, Shutdown-, Server-, Mutex- oder Handoff-Änderung.

## Geänderte Dateien

| Datei | Änderung |
|---|---|
| `app/templates/base.html` | Sidebar-Button: „Server beenden“ → „Anwendung beenden“ |
| `app/templates/pwa/home.html` | PWA-Kachel: „Server beenden“ → „Anwendung beenden“ |
| `tests/test_runtime_status_ux.py` | Test-Erwartung auf die neue Beschriftung angepasst |
| `Notizen/anwendung_beenden_label_report.md` | Dieser Bericht |

## Aktualisierte Texte

- Sidebar: **„Anwendung beenden“**
- PWA-Startseite: **„Anwendung beenden“**

Es gibt keine weiteren sichtbaren Stellen mit der Beschriftung „Server beenden“ in der Anwendung.

## Unverändert geblieben

- Bestätigungsdialog (weiterhin mit Hinweis, dass alle geöffneten Tabs die Verbindung verlieren)
- Shutdown-Logik und Shutdown-Endpoint
- Server-, Mutex- und Handoff-Mechanismen
- Tooltip-/Hilfetexte
- Alle übrigen UX- und Fachfunktionen

## Test

```
tests/test_runtime_status_ux.py: 4 passed
```

**Bestätigung:** Es wurde ausschließlich die Beschriftung geändert; das Verhalten
des Buttons ist unverändert.
