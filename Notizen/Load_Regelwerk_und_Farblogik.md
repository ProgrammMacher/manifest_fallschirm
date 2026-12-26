# Load-Regelwerk und Farblogik

## 1. Architekturübersicht

Die zentrale Load-Belegungsprüfung liegt in `app/services/load_rules.py`.
Offizielle Statuscodes, Anzeigenamen, Legacy-Normalisierung und
Statusklassifikation liegen in `app/helpers/status_code.py`. Die Palette für
Blockdarstellung und Exporte ist in `app/services/block_color_palette.py`
definiert.

```text
Load-Einträge
    → RuleSeat-Snapshot
    → validate_complete_load(...)
    → VALID / INVALID und Violation-Codes
    → Meldungsübersetzung in app/routes/load.py
    → Save oder Complete
```

Save und Complete rufen den zentralen Validator auf. Fehlermeldungen bleiben
in der Route, damit die vorhandenen deutschen Meldungstexte erhalten bleiben.
Die Statusklassifikation unterstützt die Fachregeln, ersetzt aber nicht die
kontextspezifische Prüfung, ob eine Person einen Status in einem bestimmten
Eingabefeld verwenden darf.

### Load-Nummern und Betriebstag

Die Nummerierung gilt je Flugplatz und lokalem Betriebstag. Maßgeblich ist
`actual_time` als lokale Zeit, andernfalls wird das UTC-Zeitfeld `created_at`
in die lokale Systemzeitzone umgerechnet. Neue Loads erhalten die höchste
vorhandene Nummer des Tages plus eins; die vorgeschlagene Startzeit liegt
weiterhin 20 Minuten in der Zukunft und kann deshalb am nächsten Tag liegen.

Nach einer Löschung, einem Betriebstagswechsel oder einem Flugplatzwechsel
eines offenen Loads werden veränderbare Loads der betroffenen Flugplätze und
Tage in einer Transaktion neu nummeriert. Beim Flugplatzwechsel wird zunächst
die nächste Nummer des Zielflugplatzes vergeben; anschließend werden die alte
und die neue Folge resequenziert.

Nummern abgeschlossener Loads sowie von Loads mit bezahlten, abgerechneten
oder mit Rechnungen verknüpften Einträgen bleiben beim Resequencing
unverändert und werden reserviert; dadurch können Lücken bestehen bleiben.
Abgeschlossene Loads dürfen ihren Flugplatz weder im Editor noch serverseitig
ändern – auch nicht als Voll-Admin. Andere Admin-Korrekturen bleiben möglich.

Das Löschen abgeschlossener Loads bleibt im Dev-Modus nach den bisherigen
Berechtigungs- und Löschregeln möglich, sofern keine Abrechnung oder andere
Löschsperre entgegensteht. Bezahlte, abgerechnete und anderweitig geschützte
Loads bleiben nach den bisherigen Regeln geschützt. Außerhalb der genannten
Vorgänge werden bestehende Nummern nicht automatisch geändert.

Die manuelle Browserprüfung am 26.12.2026 bestätigte nach Beendigung alter
paralleler Serverinstanzen fortlaufende Nummern pro Flugplatz und Betriebstag
sowie korrektes Resequencing bei Flugplatzwechseln.

## 2. Statussystem

Für alle offiziellen Codes gilt: **Code = offizielle Anzeige**. Die offizielle
Liste und die dazugehörigen `DISPLAY_LABELS` sind in `status_code.py` definiert.
`classify_status_code(...)` normalisiert zuerst den Code und liefert dann
Gruppen aus `_STATUS_GROUPS`.

| Offizieller Statuscode | Bedeutung | Klassifikationsgruppen |
|---|---|---|
| `Verein` | Vereinsstatus | keine |
| `Partner-Verein` | Partnervereinsstatus | keine |
| `Gast` | Gaststatus | keine |
| `Lehrer` | regulärer Lehrer | `teacher` |
| `Aff-Lehrer` | AFF-Lehrer | `teacher`, `aff_teacher` |
| `Schüler` | regulärer Schüler | `student`, `instruction_student`, `cost_eligible`, `gear_rental_forbidden` |
| `Schüler Ek 1` | Schüler-EK-1 | `student`, `instruction_student`, `cost_eligible`, `gear_rental_forbidden` |
| `Schüler Ek 2` | Schüler-EK-2 | `student`, `instruction_student`, `cost_eligible`, `gear_rental_forbidden` |
| `Schüler GK 6` | Schüler-GK-6 | `student`, `instruction_student`, `cost_eligible`, `gear_rental_forbidden` |
| `Schueler-Aff-1` | AFF-Schüler mit Lehrerbedarf 1 | `student`, `aff_student`, `aff_student_1`, `cost_eligible`, `gear_rental_forbidden` |
| `Schueler-Aff-2` | AFF-Schüler mit Lehrerbedarf 2 | `student`, `aff_student`, `aff_student_2`, `cost_eligible`, `gear_rental_forbidden` |
| `G-TD` | Tandemgast | `tandem_guest`, `cost_eligible`, `gear_rental_forbidden` |
| `G-TD-Video` | Tandemgast mit Video | `tandem_guest`, `cost_eligible`, `gear_rental_forbidden` |
| `TD` | Tandempilot | `tandem_pilot` |
| `TD-Vereins-Schirm` | Tandempilot mit Vereinsschirm | `tandem_pilot` |
| `Video` | Videospringer | `video` |
| `Mitflieger` | Mitflieger | `tandem_guest`, `cost_eligible`, `gear_rental_forbidden` |
| `Auffüller Verein` | Vereins-Auffüller | `filler` |
| `Auffüller Gast` | Gast-Auffüller | `filler` |
| `Auffüller Partner-Verein` | Partnervereins-Auffüller | `filler` |

### Legacy-Aliase

`normalize_status_code(...)` nimmt die folgenden historischen Schreibweisen an
und bildet sie auf den jeweiligen offiziellen Code ab. Sie sind
**Eingabe-/Lesekompatibilität, keine Schreibform für neue Daten**. Neue
Statusauswahl verwendet die offizielle Liste. Groß-/Kleinschreibung und
Trennzeichen werden zusätzlich normalisiert.

| Zielcode | Legacy-Schreibweisen (nur lesen/normalisieren; nicht neu schreiben) |
|---|---|
| `Verein` | `VEREINSMITGLIED` |
| `Partner-Verein` | `PARTNER VEREIN`, `PARTNERVEREIN`, `PARTNER_VEREIN` |
| `Schüler` | `SCHUELER` (Umschrift ohne `Ü`) |
| `Schüler Ek 1` | `SCHUELER EK1`, `SCHUELER EK 1` |
| `Schüler Ek 2` | `SCHUELER EK2`, `SCHUELER EK 2` |
| `Schüler GK 6` | `SCHUELER GK6`, `SCHUELER GK 6` |
| `Aff-Lehrer` | `AFF LEHRER`, `AFF-LEHRER`, `AFF_LEHRER` |
| `Schueler-Aff-1` | `SCHUELER AFF 1`, `SCHUELER_AFF_1`, `SCHÜLER AFF 1` |
| `Schueler-Aff-2` | `SCHUELER AFF 2`, `SCHUELER_AFF_2`, `SCHÜLER AFF 2` |
| `TD` | `TANDEMMASTER` |
| `TD-Vereins-Schirm` | `TD_VEREIN_SCHIRM`, `TD VEREIN SCHIRM`, `TD VEREINS SCHIRM`, `TD-VEREINS SCHIRM`, `TD-VEREINS-SCHIRMS`, `TD-VEREINSSCHIRM`, `TD VERREINS SCHIRM`, `TD VERREINS-SCHIRM`, `TD VEREINS-SCHIRM`, `TD VEREINS SCHIRMS`, `TD VEREINS-SCHIRMS`, `TD_VEREINS_SCHIRM`, `TD_VEREINS_SCHIRMS`, `TD_VEREINSCHIRM`, `TD_VERREINS_SCHIRM`, `TD VERREIN SCHIRM`, `TD VERREIN-SCHIRM`, `TD VERREIN S SCHIRM`, `TD-VEREIN-SCHIRM`, `TD-VEREIN SCHIRM`, `TD-VEREINSCHIRM` |
| `G-TD` | `G TD`, `G_TD` |
| `G-TD-Video` | `G TD VIDEO`, `G_TD_VIDEO` |
| `Video` | `VIDEOMANN` |
| `Auffüller Verein` | `AUFFUELLER VEREIN`, `AUFFUELLER_VEREIN`, `AUFFÜLLER VEREIN` |
| `Auffüller Gast` | `AUFFUELLER GAST`, `AUFFUELLER_GAST`, `AUFFÜLLER GAST` |
| `Auffüller Partner-Verein` | `AUFFUELLER PARTNER VEREIN`, `AUFFUELLER_PARTNER_VEREIN`, `AUFFÜLLER PARTNER VEREIN`, `AUFFÜLLER PARTNER-VEREIN` |

`Orga` ist ein zusätzlicher normalisierter Organisations-/Kostenmarker, aber
kein offizieller Load-Status. Klassifikationsgruppen enthalten außerdem
Kompatibilitätswerte wie `Miete`, `Schirmmiete`, `Lehrer Ek 1/2/GK 6` und
`Auffüller Lehrer`; diese erweitern nicht die offizielle Statusliste.

## 3. Fachregeln

Die Regeln werden von `validate_complete_load(...)` in
`app/services/load_rules.py` ausgewertet. `legacy=True` erhält die
Bestands-/Legacy-Semantik; Strict-Prüfungen laufen mit `legacy=False`.
Personenmatching wird durch die bestehenden Zuordnungsalgorithmen ausgeführt
und von der Fassade orchestriert.

| Gruppe | Regel/Zweck | Violation-Code(s) |
|---|---|---|
| Lehrer | Lehrer benötigen mindestens einen regulären Schüler | `teacher_without_student` |
| Lehrer (Strict) | Höchstens zwei reguläre Lehrer je regulärem Schüler | `teacher_student_ratio_exceeded` |
| Lehrer (Legacy) | Jeder reguläre Lehrer benötigt einen Schüler innerhalb von drei Sitzen | `teacher_student_distance_exceeded` |
| Kapazität | Keine belegten Sitze über der effektiven Kapazität | `capacity_exceeded` |
| Kapazität | Effektive Kapazität berücksichtigt Basissitze, maximal vier Extrasitze, höchste belegte Sitznummer und optional `capacity_override` | `capacity_exceeded` |
| Tandem | TD/TD-Vereins-Schirm und G-TD/G-TD-Video müssen zahlenmäßig zusammenpassen; TD ohne Gast ist unzulässig | `tandem_pilot_without_guest`, `tandem_count_mismatch` |
| Tandem/Video | Video erfordert Tandemgast mit Video und Tandempilot; Videos müssen den G-TD-Video-Einträgen entsprechen | `tandem_video_count_mismatch`, `video_without_video_guest`, `video_without_tandem_pilot` |
| Tandem (Strict) | Rollen eines Tandemblocks müssen verschiedene Personen zugeordnet bekommen | `tandem_people_not_distinct` |
| AFF | AFF-Lehrer benötigen AFF-Schüler; AFF-1 benötigt einen und AFF-2 zwei Lehrer | `aff_teacher_without_aff_student`, `aff2_missing_teachers`, `aff_teachers_insufficient` |
| AFF | Überzählige AFF-Lehrer werden abgewiesen; AFF-1 verlangt genau einen AFF-Lehrer | `aff1_extra_teacher`, `aff_teachers_excess` |
| AFF (Strict) | AFF-Lehrer müssen vollständig, eindeutig und mit verschiedenen Personen passend zugeordnet werden | `aff_assignment_invalid` |
| Auffüller | Nur die drei offiziellen Auffüllerstatus sind erlaubt; maximal ein Auffüller pro Load | `invalid_filler_status`, `filler_count_exceeded` |
| Auffüller (Legacy) | Auffüller darf keinen Extrasitz belegen; es muss ein Tandem- und/oder Instruktionsblock bestehen; die regulären Sitze müssen belegt sein; weitere Status müssen kompatibel sein | `filler_on_extra_seat`, `filler_requires_block`, `filler_not_full_legacy`, `filler_incompatible_legacy` |
| Auffüller (Strict) | Reguläre Sitze müssen belegt sein, andere Status müssen kompatibel sein; Lehrer ohne regulären Schüler erzeugt die Auffüllermeldung | `filler_not_full_strict`, `filler_incompatible_strict`, `filler_teacher_without_student` |

Die Zuordnungsalgorithmen `assign_tandem_blocks(...)` und
`assign_aff_blocks(...)` bleiben eigenständige Helfer in `load_rules.py`.
Der Blockdarstellungsservice verwendet zusätzlich
`assign_instruction_blocks(...)`; dessen Darstellung ist nicht die
Strict-2:1-Validierungsregel.

## 4. Validatorarchitektur

- **`validate_complete_load(...)`:** zentrale Quelle für Load-Belegungsregeln.
  Liefert `VALID` oder `INVALID` sowie `LoadRuleViolation`-Objekte.
- **`_format_load_rule_violations(...)` in `app/routes/load.py`:** übersetzt
  Violation-Codes in die bestehenden deutschen Meldungen.
- **`validate_load_business_rules(...)` in `app/routes/load.py`:** enthält
  keine eigene Belegungsfachregel mehr. Der verbleibende Code ist ein
  Kompatibilitätsadapter: Legacy-Tupel werden zu `RuleSeat` konvertiert,
  Strict-Eingaben benötigen Personen-/Sitzdaten, danach delegiert der Adapter
  an die zentrale Fassade und den Meldungsübersetzer.

Der Adapter wird im produktiven Save-/Complete-Pfad nicht mehr aufgerufen.
Verbleibende Referenzen:

1. `tests/test_load_rules_business.py` testet Adapterergebnisse und
   Meldungstexte.
2. `tools/verify_nuitka_load_regressions.py` vergleicht den Adapter in
   Referenz-Bytecode und nativer Route.

Der Regressionstest muss vor einem vollständigen Adapterabbau angepasst
werden. Es handelt sich nicht um eine verbliebene Fachregelkopie.

## 5. Farbsystem

`app/services/block_color_palette.py` ist die kanonische Datenquelle für
Tandem- und Instruction-Farben, Exportfarben, Fallbacks und Indexgrenzen.
HTML-Farben und historische Exportfarben unterscheiden sich teilweise; beide
Werte sind deshalb als eigene Felder in derselben Palette hinterlegt.

| Index | Tandem-Darstellung (Hintergrund / Rand) | Tandem-Export | Instruction-Darstellung (Hintergrund / Rand) | Instruction-Export |
|---:|---|---|---|---|
| 1 | `#e8f1ff` / `#6aa8ff` | `#e8f1ff` / `#6aa8ff` | `#fff7e0` / `#e6c463` | `#fff7e0` / `#e6c463` |
| 2 | `#e7fbff` / `#6fd3e6` | `#e9f9e9` / `#7acb7a` | `#fff2df` / `#e99b44` | `#fff2c7` / `#e0b84e` |
| 3 | `#e7edff` / `#3466af` | `#fff7e0` / `#e6c463` | `#fff8cc` / `#b99518` | `#fffbe8` / `#d6c86a` |
| 4 | `#f3e8ff` / `#b79ce6` | `#ffece5` / `#e6a48c` | `#ffe9e9` / `#d65a5a` | `#fff3d9` / `#d9a84e` |
| 5 | `#e9f9e9` / `#7acb7a` | `#f3e8ff` / `#b79ce6` | `#fff2df` / `#e99b44` | `#fff8cc` / `#d1b100` |
| 6 | `#e8f1ff` / `#6aa8ff` | `#e7fbff` / `#6fd3e6` | `#fff7e0` / `#e6c463` | `#f0f6ff` / `#6aa8ff` |
| 7 | `#e7fbff` / `#6fd3e6` | `#f0ffe8` / `#9ad36f` | `#fff2df` / `#e99b44` | `#eef9f0` / `#6fbf8a` |
| 8 | `#e7edff` / `#3466af` | `#fff0f7` / `#e6a1c4` | `#fff8cc` / `#b99518` | `#fdf1f7` / `#e6a1c4` |
| 9 | `#f3e8ff` / `#b79ce6` | `#f7f7ff` / `#9aa8ff` | `#ffe9e9` / `#d65a5a` | `#f6f6f6` / `#9aa0a6` |
| 10 | `#e9f9e9` / `#7acb7a` | `#fff6e8` / `#e6b26f` | `#fff2df` / `#e99b44` | `#fef6e8` / `#e6b26f` |

`tandem_block_service.py` rotiert Tandem-Indizes über 1–10 und
Instruction-Indizes über 1–5. Die Palette enthält zehn Instruction-CSS- und
Exportvarianten; der aktuelle Darstellungsservice verwendet davon die ersten
fünf für seine Farbfolge.

Verbraucher der Palette:

- `app/__init__.py` stellt sie Jinja-Templates als `BLOCK_COLOR_PALETTES`
  bereit.
- `app/templates/load/partials/block_colors.css` rendert die Indexklassen.
- `editor_styles.html`, `detail.html` und `list_inner.html` verwenden die
  zentralen Fallbackwerte; `display.html` bindet die Blockklassen ein.
- `app/routes/load.py` leitet die Exportpaletten aus denselben Daten ab.
- `app/services/tandem_block_service.py` bezieht die Farbzykluslängen aus
  der Palette.

## 6. Wichtige Dateien

| Datei | Zweck |
|---|---|
| `app/services/load_rules.py` | Zentrale Load-Validierung, Violations und Tandem-/AFF-/Instruction-Zuordnungsalgorithmen |
| `app/helpers/status_code.py` | Offizielle Statuscodes/Anzeigen, Normalisierung, Legacy-Mapping und Statusgruppen |
| `app/services/block_color_palette.py` | Kanonische HTML-, Export- und Fallbackpalette sowie Indexgrenzen |
| `app/routes/load.py` | Save-/Complete-Workflow, Eingabeprüfung und Meldungsübersetzung; enthält den Legacy-Adapter |
| `app/services/tandem_block_service.py` | Erzeugt Tandem-, AFF- und Instruction-Blöcke für die Darstellung |
| `app/static/load/load_editor.js` | Load-Editor, offizielle Statusauswahl und Browserintegration |
| `app/static/load/load_block_algorithms.js` | Gemeinsame Browser-Blockalgorithmen |
| `app/templates/load/partials/block_colors.css` | Rendert die zentrale Palette zu CSS-Klassen |
| `tests/test_load_rules_business.py` | Validator-, Adapter-, Farb- und Regeltests |
| `tests/test_load_rule_reference.py` | Save-/Complete- und Browserreferenztests |
| `tools/verify_nuitka_load_regressions.py` | Vergleichstest für Referenz-Bytecode und native Load-Route |

## 7. Bekannte Restpunkte

- `validate_load_business_rules(...)` ist nur noch ein Kompatibilitätsadapter.
  Produktiv wird die Fassade direkt aufgerufen. Tests und
  `verify_nuitka_load_regressions.py` referenzieren den Adapter weiterhin.
- Der vollständige Testlauf ist derzeit durch die Testumgebung/Discovery
  blockiert, nicht durch einen bekannten Fehler der zentralisierten
  Load-Regeln:
  - `python -m pytest tests -q` kann vier Testmodule wegen fehlendem
    `cryptography` nicht sammeln. Das Paket ist in `requirements.txt`
    festgelegt, fehlt aber in der aktuell verwendeten Python-Umgebung.
  - `python -m pytest -q` sammelt zusätzlich das Altmodul
    `noch_zu_loeschen/test_billing_final.py` ohne Request-Kontext sowie
    Tests aus `runtime/python/Lib` (Vendor-/CPython-Tests). Diese erzeugen
    Importkonflikte, inkompatible Paket-Test-Fixtures, fehlendes `psutil`
    und nicht unterstützte CPython-Test-Collection.
- Die fokussierten Load-Regel-, Save-/Complete-, Archiv- und
  Statuslisten-Tests wurden zuletzt gemeinsam mit **62 bestanden** ausgeführt.

Es sind keine offenen Load-Belegungsregeln aus der beschriebenen
Zentralisierung als unmigriert bekannt.

## 8. Visuelle Fehlerlokalisierung

`LoadRuleViolation` liefert die Betroffenheitsdaten zusammen mit dem
Violation-Code:

| Feld | Inhalt |
|---|---|
| `seat_numbers` | Betroffene oder fehlende Sitznummern |
| `person_ids` | IDs der beteiligten Personen |
| `block_ids` | Gruppierungs-IDs für die betroffenen Tandem-, AFF-, Instruction- oder Auffüllerblöcke |
| `severity` | Kategorie; Validatorverletzungen sind standardmäßig `ERROR` |

Der Editor sendet seine aktuelle Belegung an
`POST /loads/api/<load-id>/rule-validation`. Die Route ruft
`validate_complete_load(...)` auf und gibt Verletzungen mitsamt vorhandener
deutscher Meldung und Betroffenheitsdaten zurück. Der Browser wertet keine
Load-Regel selbst aus. Er ordnet lediglich Validator-Personen und -Sitze den
Editorzeilen zu und rendert die gelieferten Kategorien.

| Regelgruppe / Violation-Codes | Markierte Ziele |
|---|---|
| Lehrer: `teacher_without_student`, `teacher_student_ratio_exceeded`, `teacher_student_distance_exceeded` | Betroffene Lehrer; beim Verhältnis zusätzlich beteiligte Schüler |
| Kapazität: `capacity_exceeded` | Sitze außerhalb der effektiven Kapazität |
| Tandem: `tandem_pilot_without_guest`, `tandem_count_mismatch` | TD-/Gastrollen |
| Tandem/Video: `tandem_video_count_mismatch`, `video_without_video_guest`, `video_without_tandem_pilot` | G-TD-Video- und Video-Rollen |
| Tandem-Personenzuordnung: `tandem_people_not_distinct` | betroffene Tandempersonen und -sitze |
| AFF-Mengenregeln | AFF-Schüler bei fehlendem Lehrer; AFF-Lehrer bei Überschuss |
| AFF-Zuordnung: `aff_assignment_invalid` | beteiligte AFF-Schüler und -Lehrer |
| Auffüller | Auffüller und inkompatible Einträge; bei unvollständiger Belegung zusätzlich die freien Sitze |

Darstellung und Priorität:

| Kategorie | Rahmen | linker Balken | Hintergrund | Kennzeichnung |
|---|---|---|---|---|
| ERROR | 3 px, `#B02A37` | 8 px, `#B02A37` | `#FDECEC` | `!` |
| WARNING | 3 px, `#E8A5B8` | 6 px, `#E8A5B8` | `#FDF1F5` | `i` |
| INFO | 2 px, `#5BC0DE` | 5 px, `#5BC0DE` | `#EEF9FD` | `i` |

Auf derselben Zeile gilt `ERROR > WARNING > INFO`. Der Tooltip ordnet Texte
ebenfalls in dieser Reihenfolge. Die bestehenden Hinweise für
Doppel-/Mehrfachmanifestierung bleiben zulässige Warnungen und werden rosa,
nicht rot, dargestellt. Die Blockpalette für Schüler/Lehrer, AFF und Tandem
wird von diesen Feedbackfarben nicht verändert. Ein Klick auf eine betroffene Bannerzeile scrollt zum
ersten betroffenen Sitz und hebt ihn zwei Sekunden hervor. Validatorfarben
überlagern die Blockfarben nur solange die Markierung aktiv ist; die
Tandem-/Instruction-Palette selbst bleibt unverändert.

Implementierung und Tests liegen in `app/services/load_rules.py`,
`app/routes/load.py`, `app/static/load/load_validation_feedback.js`,
`app/static/load/load_editor.js`, `app/templates/load/partials/editor_styles.html`,
`tests/test_load_rules_business.py`, `tests/test_load_rule_reference.py` und
`tests/load_rule_browser_reference.js`.
