# Load-Editor: Verbesserungen, Schülerlogik und flugzeugspezifische Höhen

- **Stand:** 26.12.2026
- **Branch:** `nuitka-installer-hardening`
- **Fachlicher Ausgangscommit:** `253c1ff401f26ea80cab09e6b0d4496ed085e259`
- **Status:** Entwicklungsabschnitt fachlich abgeschlossen; Git-Commit und Push stehen noch aus.

Diese Notiz dokumentiert den aktuellen Stand der Load-Verwaltung anhand des Codes, des Diffs seit dem genannten Ausgangscommit und der vorhandenen Fachkonzepte. Sie enthält keine realen Personendaten, Zugangsdaten oder lokalen Datenbankpfade. Produktive Datenbestände wurden für diese Dokumentation nicht verändert.

## Inhaltsverzeichnis

1. [Ausgangssituation und Ziele](#1-ausgangssituation-und-ziele)
2. [Verbesserungen am Load-Editor](#2-verbesserungen-am-load-editor)
3. [Direkte Load-Neuanlage](#3-direkte-load-neuanlage)
4. [Browser-Drafts und Datensicherheit](#4-browser-drafts-und-datensicherheit)
5. [Speichern und Load-Abschluss](#5-speichern-und-load-abschluss)
6. [Reparatur der Schülerlogik](#6-reparatur-der-schülerlogik)
7. [Flugzeugwechsel und Standardhöhe](#7-flugzeugwechsel-und-standardhöhe)
8. [Load-Nummerierung](#8-load-nummerierung)
9. [Historische Loads und Preismatrizen](#9-historische-loads-und-preismatrizen)
10. [Tests und manuelle Abnahme](#10-tests-und-manuelle-abnahme)
11. [Bekannte Einschränkungen](#11-bekannte-einschränkungen)
12. [Technische Referenzen](#12-technische-referenzen)
13. [Abschluss](#13-abschluss)

## 1. Ausgangssituation und Ziele

Die Load-Verwaltung war fachlich leistungsfähig, aber an mehreren Stellen nicht zuverlässig genug in der täglichen Bedienung:

- Im Split-Screen waren Listen- und Editorführung, Aktionssymbole und Rücknavigation nicht durchgehend eindeutig.
- Die Neuanlage erforderte einen unnötigen Zwischenschritt. Filter- und Navigationskontext konnte beim Wechsel zwischen Liste, Split-Screen und Vollbild verloren gehen.
- Normale Schülerstatus konnten durch eine vermischte Kosten-/Statusklassifikation fehlerhaft behandelt werden. Kursauswahl, Warnungen und Höhenfilter waren dadurch für die Bedienung schwer nachvollziehbar.
- SQLite kann nach Löschungen Load-IDs wiederverwenden. Ein alter Browser-Draft konnte dadurch einem fachlich neuen Load zugeordnet werden.
- Der Load-Abschluss konnte mit noch ungespeicherten Formularänderungen gestartet werden.
- Beim Flugzeugwechsel wurden load-spezifische und global gültige Höhen vermischt. Dadurch konnte eine neue Standardhöhe herausgefiltert werden, während alte Höhen wieder in die Auswahl gelangten.
- Bei offenen Loads fehlte eine verlässliche Zielnummerierung beim Flugplatzwechsel; abgeschlossene Loads benötigten außerdem eine eindeutige Sperre gegen nachträgliche Flugplatzänderungen.

Ziel des Abschnitts war eine zuverlässige, intuitive Bedienung bei gleichzeitigem Schutz bestehender Sitzdaten, Kurs- und AFF-Angaben, historischer Loads, Preisperioden und Abrechnungssperren. Es wurde keine neue Schüler-, Kurs-, AFF- oder Preisarchitektur eingeführt.

## 2. Verbesserungen am Load-Editor

Der Split-Screen bleibt ein gemeinsamer Arbeitsbereich aus Load-Liste und Editor; seine vorhandenen Funktionen wurden nicht durch eine neue Oberfläche ersetzt.

| Funktion | Aktueller Stand |
|---|---|
| Linke Load-Liste und rechter Editor | Liste und Editor stehen nebeneinander. Der geöffnete Load wird über `edit=<id>` bestimmt. |
| Unabhängiges Scrollen | Listen- und Editorbereich besitzen eigene Overflow-/Scrollcontainer. Eine lange Sitzliste verschiebt nicht automatisch die Load-Liste. |
| Verstellbare Bereichsbreiten | Der Divider wird per Maus verschoben. Mindestbreiten und ein responsiver Fallback bleiben bestehen; die Breite wird lokal im Browser gespeichert. |
| Öffnen durch Zeilenklick | Ein Klick auf `tr[data-load-id]` setzt `edit` und entfernt `new`. Klicks auf Links, Buttons und Formularelemente lösen den Zeilenöffner nicht aus. Die geöffnete Zeile wird kurz hervorgehoben. |
| Auge für Vollbildansicht | Das Auge öffnet den Load im Vollbild-Editor und übergibt den Filterkontext. |
| Redundanter Stift | Der zusätzliche Bearbeitungsstift im Split-Screen wurde entfernt. In der normalen Listenansicht bleiben die dort erforderlichen Bearbeitungs-/Anzeigeaktionen erhalten. |
| Archivierte Loads | Für Nicht-Admins bleibt die Split-Ansicht lesend; das Auge kennzeichnet die Anzeige. Bestehende Admin-Rechte bleiben unverändert. |
| Zurück-Navigation | Der Vollbild-Editor bietet „Zurück zum Split-Screen“. `show`, `period` sowie optionale `from`/`to`-Werte bleiben in Links, versteckten Feldern und Redirects erhalten. |

Die kompaktere Editor-Darstellung in `app/templates/load/split.html` verändert nur Abstände, Grids und responsive Darstellung. `app/static/load/load_split_view.js` mit Zeilenklick, Divider, Breitenpersistenz und Scrollverhalten blieb in diesem Entwicklungsabschnitt unverändert.

## 3. Direkte Load-Neuanlage

Im Split-Screen erzeugt **„+ Neuer Load“** unmittelbar einen Load mit den zulässigen Standardwerten. Ein zusätzliches Neuanlageformular ist für diesen Weg nicht erforderlich.

Der Ablauf ist:

1. Das Formular `direct-new-load-form` sendet per POST Flugplatz, Flugzeug, Standardhöhe und Filterkontext an `new_load()`.
2. Der Server prüft aktive, nicht gelöschte Stammdaten, die angebotene Höhe und die erforderliche bestätigte Preismatrix.
3. Nach erfolgreicher Anlage erfolgt ein Redirect auf den vollständigen Editor des neuen Loads rechts im Split-Screen.
4. Alle freien Stamm-Sitzplätze des gewählten Flugzeugs werden angezeigt und können belegt werden.
5. Beim Absenden wird der Button deaktiviert. Das POST/Redirect/GET-Verfahren verhindert, dass ein bloßes Neuaufrufen der Zielseite einen weiteren Load erzeugt. Es ist kein zusätzliches verteiltes Idempotenzsystem.

Fehlen ein zulässiger Standard-Flugplatz oder ein zulässiges Standard-Flugzeug, bleibt der Button deaktiviert. Der sichtbare Hinweis lautet:

> Bitte zuerst einen Standard-Flugplatz und ein Standard-Flugzeug festlegen.

Ungültige oder inaktive Standardwerte werden auch serverseitig abgelehnt. Ein Fehler bei der Anlage wird mit Rollback und verständlicher Rückmeldung behandelt; es entsteht kein teilweise angelegter Load.

## 4. Browser-Drafts und Datensicherheit

### Behobener Fehler

SQLite kann eine gelöschte Load-ID später wiederverwenden. Bisher reichte die Load-ID als Draft-Schlüssel nicht aus: Ein im Browser liegender Entwurf eines gelöschten Loads konnte dadurch in einen neuen, fachlich anderen Load übernommen werden.

### Identifikation und Restore-Schutz

Die Identität besteht jetzt aus **Load-ID und `created_at`**:

- `editor_inner.html` stellt `data-load-created-at` mit dem ISO-Zeitpunkt des Loads bereit.
- `collectDraftSnapshot()` speichert zusätzlich `loadCreatedAt` im Draft.
- `draftBelongsToCurrentLoad()` prüft die aktuelle ID, die Draft-ID und die Erstellungsidentität.
- Bei vorhandenen `loadCreatedAt`-Werten muss die Identität exakt übereinstimmen.
- Ältere Drafts ohne diese Identität werden nur über eine enge Zeitfensterprüfung akzeptiert: `savedAt` muss nach der Load-Erstellung liegen und darf nicht in der Zukunft liegen.

Dieselbe Prüfung schützt sowohl den automatischen Restore über `loadDraft()`/`maybeAutoRestoreDraft()` als auch den manuellen Restore über `restoreDraft()`.

Submit- und Pending-Marker werden ebenfalls gegen `created_at` validiert. Ein Marker vor Entstehung des aktuellen Loads ist ungültig. Der Save-Pending-Marker liegt tabbezogen im `sessionStorage`; ein fehlgeschlagener oder noch nicht bestätigter Save kann so nicht durch einen alten Marker eines anderen Loads überdeckt werden.

Vorhandene Drafts werden **nicht pauschal gelöscht**. Unpassende Drafts werden ignoriert. Die bisherigen Aufräumwege nach erfolgreicher Serverbestätigung und nach ausdrücklichem Verwerfen durch den Benutzer bleiben erhalten.

## 5. Speichern und Load-Abschluss

**Speichern und Abschließen bleiben getrennte Aktionen.** Der Abschluss soll keine noch nicht gespeicherten Formularänderungen übernehmen.

Der Browserschutz arbeitet in mehreren Stufen:

- `collectSaveStateSnapshot()` vergleicht die vollständigen Formulardaten. Reine Navigationsfelder (`return_to`, `show`, `period`, `from`, `to`) werden ausgenommen.
- Die Vergleichsbasis wird nach Initialisierung und einer möglichen Draft-Wiederherstellung gesetzt.
- Ein tatsächlicher Formular-Submit setzt einen Pending-Marker. Eigene Snapshot-Lesezugriffe lösen diesen Marker nicht aus.
- Der Pending-Marker wird erst nach erkennbarer erfolgreicher Serverbestätigung oder ausdrücklichem Verwerfen gelöscht.
- `guardLoadCompletionOpen()` prüft den Dirty-State bereits beim ersten Klick auf den Abschluss.
- Ein weiterer Capture-Listener prüft vor dem Abschluss-POST erneut auf Änderungen und auf die verpflichtende Checkbox.

Die Meldung bei ungespeicherten Änderungen lautet:

> Bitte zuerst die Änderungen am Load speichern.

Ein Abschluss ist in der Bedienlogik erst möglich, wenn der Formularzustand gespeichert beziehungsweise sauber ist und die Abschluss-Checkbox bestätigt wurde. Die serverseitigen Load-, Rollen-, Kurs-, AFF- und Abrechnungsprüfungen beim Abschluss bleiben davon unberührt und weiterhin verbindlich.

Die Checkbox wurde ausschließlich im Abschlussbereich vergrößert und kontrastreicher gestaltet. Fokus-, Checked- und mobile Darstellung sind gesondert formatiert; andere Formularelemente werden nicht umgestaltet.

## 6. Reparatur der Schülerlogik

Es wurde **keine neue Schüler- oder Ausbildungskurslogik entwickelt**. Repariert wurden die Statusklassifikation, die personenbezogene Warnungsdarstellung und die Verwendung des bereits vorhandenen Höhenkontexts. Kurspriorisierung, Kontingente, AFF-Regeln und serverseitige Validierung bleiben die fachliche Grundlage.

### 6.1 Fehlerhafte Kostenstatus-Erkennung

`COST_STATUSES` wird aus der Registry-Gruppe `cost_eligible` gebildet. Diese Gruppe enthält neben den Markern `Miete`, `Schirmmiete` und `Orga` auch normale Schüler-, AFF- und Tandemstatus. Sie ist daher **nicht identisch** mit der separaten Gruppe `cost_marker`.

Das bisherige `_is_cost_status()` vermischte diese kostenrelevante Berechtigungsgruppe mit technischen Statuscodes. In `_status_allowed_for_person_and_slot()` konnten dadurch auch normale Schülerstatus als Kostenstatus behandelt und aus der Auswahl ausgeschlossen werden.

Die Korrektur in `app/services/load_service.py` wertet Code und Label nun gegen die tatsächlichen Kostenmarker **MIETE**, **SCHIRMMIETE** und **ORGA** aus. Die vorhandene AFF-Ausnahme und die Rollenprüfung bleiben bestehen. Normale Schülerstatus sind damit wieder auswählbar; die Reparatur vergibt keine neue Kurs- oder Preisberechtigung.

### 6.2 Bestehende Kurs- und Statuspriorisierung

`applyTrainingStatusPreselection()` verwendet weiterhin die vorhandenen Personen-, Status-, Kurs- und Load-Regeldaten:

- Ein zulässiger AFF-Kandidat hat Vorrang und wird gegen die Load-Regeln geprüft.
- Bei offenem AFF-Kontingent gibt es keinen automatischen klassischen Rückfall.
- Ohne offenes AFF-Kontingent wird ein einziger eindeutig zulässiger klassischer Kandidat wie bisher vorausgewählt; bei mehreren Möglichkeiten bleibt die manuelle Auswahl erforderlich.
- Gespeicherte oder manuell gewählte Status und veraltete Personen-/Sitzkontexte werden nicht überschrieben.
- Fehlende AFF-Lehrer erzeugen einen sichtbaren Hinweis, aber keinen Fallback auf normalen Schüler. Die harte Save-Validierung bleibt bestehen.

### 6.3 Kontingente, fehlende Kurse und Warnungen

`get_course_quotas()` und die AFF-Quota-Funktionen liefern die vorhandenen Ansprüche und Restkontingente. `validate_course_quota_for_save()` und `validate_aff_quota_for_save()` prüfen die gewünschten Einträge vor dem Schreiben. Eine Browserbestätigung ersetzt diese Serverprüfung nicht; Fehler führen über den vorhandenen Fehlerpfad zum Rollback.

- **Fehlender Ausbildungskurs:** Bei einem neu gewählten normalen Schülerstatus erscheint die vorhandene Warnung und Bestätigungslogik. Die Warnung wird sitzbezogen mit dem angezeigten Personennamen personalisiert. Unveränderte Bestandseinträge müssen nicht erneut bestätigt werden. Dieses Dokument enthält keine echten Personennamen.
- **Verbrauchte klassische Kontingente:** Die bestehende Kursfolge und ihre Warnungen bleiben maßgeblich. Nach dem vorgesehenen Kursabschluss kann der normale Status `Schüler` verfügbar sein. Einzelne spätere Schülersprünge werden nicht rückwirkend auf einen später gebuchten Kurs angerechnet.
- **Verbrauchte AFF-Kontingente:** Solange ein AFF-Kontingent offen ist, bleibt die AFF-Reihenfolge verbindlich. Erst nach den vorgesehenen sieben regulären AFF-Sprüngen wird der normale Schülerstatus verfügbar. Eine als `is_aff_repeat` gekennzeichnete kostenpflichtige Wiederholung verbraucht kein reguläres Kontingent und verwendet die vorhandene Preismatrix.
- **Fehlende API-Daten:** Der Browser meldet, dass die Warnprüfung nicht abgeschlossen werden konnte. Die serverseitige Prüfung bleibt aktiv.

### 6.4 Höhenfilterung anhand der Preismatrix

Die Status- und Kursabfragen verwenden die vorhandene Preismatrix einschließlich `nz`-Logik. Dabei wird die Sitzhöhe nur dann als `height_m` übergeben, wenn die Benutzerin oder der Benutzer sie am Sitz ausdrücklich geändert hat (`data-user-modified`). Ohne ausdrückliche Höhenwahl wird nicht allein wegen der Load-Standardhöhe gefiltert; dadurch werden normale Schülerstatus nicht unbeabsichtigt ausgeblendet.

Die vorhandene `pricing_model_id` wird an Status- und Kurs-Quota-Abfragen weitergereicht. Es gibt keine festen AFF-Höhen im JavaScript und keine automatische Ersatzmatrix bei fehlender ID. Diese matrixbezogene Status-/Höhenprüfung ist von den aktuell am Flugzeug angebotenen Absprunghöhen aus Abschnitt 7 zu unterscheiden.

## 7. Flugzeugwechsel und Standardhöhe

### 7.1 Standardflugzeug und getrennte Höhenquellen

Bei der Neuanlage im Split-Screen hat das Flugzeug des rechts geöffneten Loads Vorrang, sofern es aktiv und nicht gelöscht ist. Andernfalls gilt der bestehende Fallback auf ein aktives Flugzeug. Die Standardhöhe wird aus der aktuellen Konfiguration dieses Flugzeugs abgeleitet.

Die Höhenquellen werden jetzt ausdrücklich getrennt:

- `get_valid_heights()` liefert die global fachlich gültigen Höhen und wird über `data-global-heights` an den Editor übergeben.
- `data-valid-heights` bleibt als Kompatibilitäts-Fallback erhalten, wird aber nicht mehr vor der neuen globalen Quelle ausgewertet.
- `data-aircraft-heights` enthält die aktuell angebotenen Höhen des geöffneten Flugzeugs für die bestehende Status-/Höhen-Rückfilterung.
- `data-height-options` enthält je Flugzeug-ID Standardhöhe und `offered_heights` aus `_height_options_for_aircraft()`.

Der frühere Fehler bestand darin, die Höhen des aktuellen Loads in `data-valid-heights` wie eine globale Liste zu behandeln. Dadurch konnte eine neue Flugzeug-Standardhöhe herausgefiltert und `setLoadHeightValue()` abgebrochen werden, während beim Neuaufbau alte Höhen wieder hinzukamen.

Für einen bestehenden Load ergänzt `_editor_heights_for_load()` die Anzeige weiterhin um bereits gespeicherte Load- und Sitzhöhen. Das ist History-Schutz und keine automatische Übernahme in einen Flugzeugwechsel. Bei einer Neuanlage werden dagegen nur die angebotenen Höhen des Standardflugzeugs verwendet.

### 7.2 Tatsächlicher Benutzerwechsel

`applyAircraftHeightChange()` wird nur bei einem vertrauenswürdigen Browser-Event und einer tatsächlich geänderten Flugzeug-ID ausgeführt (`ev.isTrusted` plus ID-Vergleich). Draft-Restores und programmatische Events lösen diese Standardhöhenübernahme nicht aus.

Bei einem zulässigen Wechsel:

- wird die Standardhöhe des neuen Flugzeugs gesetzt,
- werden Load- und Sitz-Dropdowns aus den aktuell angebotenen Höhen neu aufgebaut,
- wird `data-aircraft-heights` aktualisiert,
- wird `seatHeightListCache` invalidiert,
- erscheint der gelbe Hinweis.

Im manuellen Neuanlageformular in `split.html` werden die Optionen ebenfalls neu aufgebaut. Eine manuell gewählte Höhe bleibt erhalten, wenn das neue Flugzeug sie anbietet. Eine unzulässige manuelle Höhe wird mit sichtbarer Alt→Neu-Meldung auf die neue Standardhöhe gesetzt.

### 7.3 Beispiel Cessna → Pilatus

| Flugzeug | Standardhöhe | Angebotene Höhen |
|---|---:|---|
| Cessna | 3000 m | beispielsweise 1500/3000 m |
| Pilatus | 4000 m | 4000/1500 m |

Beim Wechsel von der Cessna zum Pilatus gilt:

- Load-Höhe: **4000 m**.
- Auswahl ausschließlich: **4000/1500 m**.
- Die alte 3000-m-Option wird nicht wieder eingefügt.
- Sichtbarer Hinweis:

> Achtung! Standardhöhe gewechselt.

Maßgeblich sind stets die aktuellen Flugzeugeinstellungen, nicht eine im JavaScript fest verdrahtete Flugzeugliste.

### 7.4 Sitzkorrekturen, Datenserschutz und Serverprüfung

Vor dem Neuaufbau prüft `applyAircraftHeightChange()` belegte Sitze auf nicht mehr angebotene Höhen. Jede notwendige Korrektur wird mit Sitznummer sowie alter und neuer Höhe gemeldet. `preserveOccupiedHeights` verhindert anschließend eine stille weitere Veränderung belegter Sitze durch die allgemeine Standardhöhenlogik. Die vorhandene sichtbare Klemmung für andere Sitze bleibt bestehen.

Personen, Status, Sonderstatus sowie Kurs- und AFF-Angaben werden durch den Höhenwechsel nicht neu zugeordnet oder gelöscht. Es findet kein globaler Statusfilter-Refresh statt, der Sitzwerte unbemerkt überschreiben könnte.

Die Serverseite ergänzt die Browserlogik verbindlich:

- `new_load()` akzeptiert nur global gültige und vom ausgewählten Flugzeug angebotene Höhen.
- `save_load()` prüft Load-Höhe und gewünschte Sitzhöhen bei einem Flugzeugwechsel sowie bei neuen oder geänderten Höhenwerten gegen das ausgewählte Flugzeug.
- Unveränderte historische Werte dürfen bei sonstigen Bearbeitungen erhalten bleiben, sofern keine Flugzeugänderung oder neue Höhenauswahl vorliegt.
- Ablehnungen laufen über den vorhandenen `fail()`-Pfad mit Rollback; es entstehen keine teilweisen Sitz- oder Loadänderungen.

Die vorhandene Fallback-Logik für fehlende oder nicht auswertbare Flugzeugkonfigurationen bleibt unverändert. Bei einer gepflegten `offered_heights`-Liste ist diese Liste für den Wechsel strikt maßgeblich.

Bestehende Loads werden beim Öffnen oder durch sonstige Bearbeitungen nicht automatisch rückwirkend auf aktuelle Flugzeughöhen umgeschrieben. Historische Sperren für abgeschlossene, bezahlte oder abgerechnete Loads bleiben bestehen.

## 8. Load-Nummerierung

Die verbindlichen Regeln gelten **pro Flugplatz und lokalem Betriebstag**:

- Maßgeblich ist `actual_time`; fehlt sie, wird `created_at` aus UTC in die lokale App-Zeitzone umgerechnet.
- Neue Loads erhalten die höchste vorhandene Nummer ihres Flugplatzes und Betriebstags plus eins.
- Derselbe Betriebstag darf an verschiedenen Flugplätzen gleiche Load-Nummern enthalten. Es gibt keine globale Tagesnummer über alle Flugplätze.
- **Offene Loads:** Bei einem reinen Flugplatzwechsel wird spätestens beim Speichern die nächste Nummer des Zielflugplatzes vergeben. Bestehende Zielnummern werden berücksichtigt; anschließend werden die alte und die neue Folge mit `resequence_load_numbers_for_day()` konsistent gehalten.
- Am bisherigen Flugplatz werden Lücken durch das Resequencing ungeschützter Loads geschlossen. Am Zielflugplatz werden vorhandene Folgen ebenfalls geprüft. Geschützte Nummern bleiben reserviert und unverändert; dadurch können Lücken bestehen bleiben.
- **Abgeschlossene Loads:** Ein Flugplatzwechsel ist im Editor deaktiviert und wird serverseitig abgelehnt – auch für Voll-Admins. Andere Admin-Korrekturen bleiben zulässig.
- Ein reiner Flugzeugwechsel sowie ein Save ohne Flugplatz- oder Tagesänderung lösen keine Neunummerierung aus.
- Die vorhandenen Regeln für Betriebstagswechsel, `time_now` und Löschung bleiben unverändert. Ein gleichzeitiger Tages- und Flugplatzwechsel folgt weiterhin den Tageswechselregeln.
- Abgeschlossene, nicht abgerechnete Loads können im Dev-Modus nach den bisherigen Berechtigungs- und Löschregeln weiterhin gelöscht werden. Es wurde keine zusätzliche Löschsperre eingeführt. Bezahlte, abgerechnete und anderweitig geschützte Loads bleiben geschützt.
- Flugplatz- und Nummernänderungen laufen transaktional. Bei einem Fehler werden Flugplatzänderung und sämtliche Nummernänderungen über den vorhandenen Rollback-Pfad zurückgenommen.

`save_load()` verwendet dafür die vorhandenen Funktionen `next_load_number_for_day()` und `resequence_load_numbers_for_day()`. `editor_inner.html` deaktiviert das Flugplatzfeld bei abgeschlossenen Loads. `delete_load()` wurde nicht verändert.

## 9. Historische Loads und Preismatrizen

Historische Loads bleiben historisch. Die Verbesserungen an Flugzeug- und Höhenauswahl führen zu keiner automatischen Neubewertung oder Umschreibung bestehender Datensätze.

- Beim Öffnen können gespeicherte Load- und Sitzhöhen weiterhin angezeigt werden, auch wenn sie aktuell nicht mehr angeboten werden.
- Unveränderte historische Höhen bleiben bei sonstigen Bearbeitungen unter den in Abschnitt 7 genannten Bedingungen editierbar.
- Eine neue oder geänderte Höhe sowie ein Flugzeugwechsel werden dagegen gegen die aktuelle Flugzeugkonfiguration geprüft.
- Die am Load gespeicherte `pricing_model_id` bleibt für historische Preisabfragen maßgeblich. `get_load_work_period()` verwendet genau diese ID und wählt keine Ersatzmatrix.
- `save_load()` weist dem Load nicht pauschal eine aktuell aktive Preisperiode zu. Die Aktivierung einer neuen Arbeitsmatrix verändert dadurch keine historischen Loads oder Rechnungen.
- Für eine Neuanlage wird weiterhin eine bestätigte, am Load-Datum gültige Arbeitsmatrix mit Preisen benötigt.

| Thema | Maßgebliche Quelle | Zweck |
|---|---|---|
| Global gültige Absprunghöhen | `get_valid_heights()` | Zentrale fachlich zulässige Höhenwerte |
| Aktuell angebotene Flugzeug-Höhen | Aircraft-Konfiguration / `offered_heights` | Auswahl bei Neuanlage und Flugzeugwechsel |
| Historische Status- und Preisprüfung | Gespeicherte `pricing_model_id` und zugehörige Preismatrix | Bestehende Load-, Kurs- und Preislogik |
| Historische Rechnungsdaten | Vorhandene Rechnungs- und Positions-Snapshots | Keine rückwirkende Neuberechnung |

Die aktuelle Flugzeugkonfiguration darf deshalb nicht mit der historischen Preismatrix verwechselt werden. Eine Höhenoption am Flugzeug sagt nichts über einen früheren Preis oder eine frühere Kursberechtigung aus.

## 10. Tests und manuelle Abnahme

Die folgenden Nachweise stammen aus einzelnen automatisierten Läufen und aus der getrennten manuellen Abnahme. Wiederholte Läufe werden **nicht zu einer Gesamtzahl addiert**. Temporäre Harness werden nicht als repository-feste Testdateien dargestellt.

### 10.1 Automatisierte Prüfungen

| Bereich | Nachweis und bestätigter Inhalt |
|---|---|
| Direkte Neuanlage und Navigation | `tests/test_load_archive_readonly.py` prüfte unter anderem einmalige Anlage, freien Editor mit Stamm-Sitzplätzen, ungültige Defaults, Filterkontext, Vollbild-/Split-Navigation und Flugplatzwechsel. Die zuletzt gezielten Fälle wurden erfolgreich ausgeführt. |
| Draft- und Abschluss-Sicherheit | `tests/test_load_editor_draft_safety.py` sowie `tests/phase8_corrections_browser.html`, `tests/phase8_corrections_browser.js` und `tests/test_phase8_corrections_browser.py` deckten Load-ID/`created_at`, automatischen und manuellen Restore, Submit-/Pending-Marker, Dirty-State bei erstem Klick und vor POST sowie die Abschluss-Checkbox ab. Die fokussierten Tests und Chrome-Harness liefen erfolgreich. |
| Schülerstatus und Kurse | `tests/ausbildung/test_status_api_phase1.py` prüfte die Unterscheidung normaler Schülerstatus und Kostenmarker. `tests/ausbildung/test_status_preselection_phase8.py` und der Phase-8-Harness prüften Höhenkontext nur nach Benutzerwahl, Kurspriorisierung, AFF-Vorrang und personenbezogene Warnungen. Die anonymisierten Browserfälle für Einzel- und Mehrpersonwarnung sowie gültigen Kursstatus wurden mit **2 passed** bestätigt. |
| Flugzeug-Höhen und Sitzdaten | Die vorhandenen Fälle in `tests/test_aircraft_offered_heights.py` sowie temporäre isolierte Server- und realistische Chrome-Harness prüften direkte Neuanlage, beide Wechselrichtungen, ausschließlich aktuelle Optionen, Standardhöhe, sichtbare Sitzkorrekturen, Cache-Invalidierung, manuelle Höhen, Draft-/Programm-Events, atomare Ablehnung und History-Schutz. Der realistische Cessna→Pilatus-Lauf bestätigte 4000 m und ausschließlich 4000/1500 m. Die temporären Harness sind nicht Bestandteil des Repositories. |
| Nummerierung | Der abschließende gezielte Lauf mit **12 passed** deckte Neuanlage pro Flugplatz/Tag, Zielnummern bei leeren und belegten Flugplätzen, Resequencing mit geschützten Nummern, Flugzeugwechsel ohne Nummernänderung, die Admin-Sperre für abgeschlossene Loads, weiterhin erlaubtes Löschen im Dev-Modus, finanzielle Sperren, vollständigen Rollback sowie unveränderte Tageswechsel- und Löschregeln ab. |

### 10.2 Manuelle Abnahme

Die folgende Abnahme wurde **vom Anwender im Browser bestätigt** und ist von den automatisierten Läufen zu unterscheiden:

- direkte Load-Neuanlage und Öffnen des vollständigen Editors,
- Navigation, Split-Screen, Vollbild und Erhalt des Filterkontexts,
- Browser-Drafts bei ID-Wiederverwendung,
- Schülerstatus, Kursauswahl und Kurswarnungen,
- Dirty-State und Load-Abschluss,
- Flugplatzwechsel und Standard-Stammdaten,
- Flugzeugübernahme bei der Neuanlage,
- flugzeugspezifische Standard- und angebotene Höhen,
- automatische Höhenübernahme und sichtbare Sitzhöhenkorrekturen,
- serverseitige Höhenvalidierung sowie Speichern nach einem Flugzeugwechsel.

Der letzte manuelle Browsertest einschließlich Ändern und Speichern wurde ebenfalls erfolgreich bestätigt. Am 26.12.2026 wurde nach Beendigung paralleler Serverinstanzen mit unterschiedlichen Codeversionen zusätzlich bestätigt, dass die Nummerierung pro Flugplatz und Betriebstag fortlaufend ist und Flugplatzwechsel korrekt resequenziert werden.

## 11. Bekannte Einschränkungen

- **Matrix-ID-Test-Fixtures:** Einzelne ältere Tests erzeugen Loads ohne `pricing_model_id`, darunter `tests/test_load_rules_business.py::test_extra_seat_filler_is_saved_and_completed` und `tests/test_aircraft_payload.py::test_aircraft_change_persists_without_discarding_occupied_seats`. Die strikte historische Matrixauflösung wählt dafür keine Ersatzperiode. Die Preislogik wurde nicht geändert, um diese Fixtures zu umgehen. Auch der ältere Neuanlagetest in `tests/test_load_numbering.py` benötigt für seinen Route-Pfad eine bestätigte Arbeitsmatrix; der neue gezielte Neuanlagetest verwendet dafür den vorhandenen isolierten Aktivierungs-Helper. Eine globale Grün-Aussage für die gesamte Suite wird daher nicht getroffen.
- **Gleichzeitige Bearbeitung:** Es gibt keine optimistische Versionskontrolle mit Versionsnummer, ETag oder vergleichbarer Konfliktkennung für zwei gleichzeitig geöffnete Editoren desselben Loads. Der Dirty-State schützt den jeweiligen Browser vor ungespeichertem Abschluss, erkennt aber nicht automatisch fremde zwischenzeitliche Serveränderungen. Bei paralleler Bearbeitung desselben Loads bleibt abgestimmtes Vorgehen erforderlich.
- **Git-Abschluss:** Zum Zeitpunkt dieser Dokumentation sind der abschließende Commit und Push noch nicht erfolgt. Die Funktionsänderungen und diese Notiz befinden sich weiterhin im Working Tree.

Die in den Abschnitten 2 bis 9 beschriebenen Fehler werden nicht als offene Punkte geführt. Die genannten Einschränkungen betreffen Test-Fixtures, fehlende Konkurrenzkontrolle und den noch ausstehenden Git-Abschluss.

## 12. Technische Referenzen

### 12.1 Produktivcode und Templates

| Datei | Wichtige Funktionen und Bedeutung |
|---|---|
| `app/routes/load.py` | `split_view()`, `new_load()`, `edit_load()` und `save_load()` für Navigation, direkte Anlage und Speicherung; `_offered_heights_for_aircraft()`, `_height_options_for_aircraft()` und `_aircraft_height_options_map()` für Flugzeug-Höhen; `resequence_load_numbers_for_day()` für die unveränderten Tages-/Löschregeln; Status-Slot- und Matrixprüfungen. |
| `app/static/load/load_editor.js` | `draftBelongsToCurrentLoad()` und Restore-Pfade; `collectSaveStateSnapshot()`, `isLoadEditorDirty()` und `guardLoadCompletionOpen()`; `applyTrainingStatusPreselection()` und `bindAffRepeatConfirm()`; `applyAircraftHeightChange()`, `rebuildHeightSelectOptions()` und `preserveOccupiedHeights`. |
| `app/static/load/load_split_view.js` | Bestehender Zeilenklick, unabhängige Scrollcontainer, Divider, Breitenbegrenzung und lokale Breitenpersistenz; in diesem Abschnitt unverändert. |
| `app/templates/load/list_inner.html` | Split-Layout, `direct-new-load-form`, deaktivierter Standardwerte-Hinweis, Zeilen-`data-load-id`, Vollbild-Auge und filtererhaltende Aktionslinks. |
| `app/templates/load/split.html` | Kompakte Split-Darstellung sowie `data-height-options` und Neuaufbau der manuellen Höhenoptionen. |
| `app/templates/load/partials/editor_inner.html` | `data-global-heights`, `data-load-created-at`, Flugzeug-Höhenkonfiguration, gelber Standardhöhen-Hinweis, Dirty-/Abschlussprüfung und Abschluss-Checkbox. |
| `app/templates/load/editor.html` und `partials/editor_scripts.html` | Vollbild-Einbindung ohne Verlust des `show`-Kontexts sowie versionierte Einbindung des Editor-JavaScript. |
| `app/services/load_service.py` | `_is_cost_status()` mit echten Kostenmarkern; `operation_date_from_times()`, `loads_query_for_operation_day()` und `next_load_number_for_day()` für die flugplatzbezogene Nummerierung. |
| `app/services/jump_balance.py` | `CLASSIC_WARNING_NO_COURSE`, `get_course_quotas()`, `validate_course_quota_for_save()`, `validate_aff_quota_for_save()` und AFF-Warnfunktionen. |
| `app/helpers/status_code.py` | Zentrale Statusregistry mit getrennten Gruppen `cost_marker` und `cost_eligible`. |
| `app/services/pricing_service.py` | Bestätigte Arbeitsmatrix und `get_load_work_period()` ohne automatische Ersatzmatrix; in diesem Abschnitt nicht verändert. |
| `app/models/load.py` | `load_number` als nicht eindeutiges Integer-Feld und `pricing_model_id` als historische Matrixreferenz; keine Schemaänderung. |

### 12.2 Relevante Testdateien

- `tests/test_load_archive_readonly.py` – direkte Neuanlage, Navigation, Archiv-/Admin-Rechte, Flugplatz-/Flugzeugwechsel, Nummern-Snapshots und Sperren.
- `tests/test_load_numbering.py` – lokale Betriebstage, Nummern pro Flugplatz, Tageswechsel, Löschung und geschützte Nummern.
- `tests/test_load_editor_draft_safety.py` – Draft-Identität, Submit-/Pending-Marker, Dirty-State und Abschluss-Template.
- `tests/test_phase8_corrections_browser.py` mit `tests/phase8_corrections_browser.html` und `tests/phase8_corrections_browser.js` – realer Chrome-Harness für Status, Kurse, AFF, Caches, Warnungen und Abschluss.
- `tests/ausbildung/test_status_api_phase1.py` – Kostenmarker gegenüber normalen Schülerstatus.
- `tests/ausbildung/test_status_preselection_phase8.py` – Kursvorauswahl, Höhenkontext, manuelle Auswahl und AFF-Priorität.
- `tests/test_aircraft_offered_heights.py` – Aircraft-Angebote, Editor-Höhen und historische Höhen.
- `tests/test_pricing_save_field_level_lock.py` – feldbezogene Speicher- und Historiessperren.

## 13. Abschluss

Der Entwicklungsabschnitt ist fachlich abgeschlossen. Die Load-Bedienung ist konsistenter, direkte Neuanlage und Navigation sind vereinfacht, Drafts und Abschluss sind stärker geschützt, normale Schülerstatus und Kurswarnungen funktionieren wieder mit der bestehenden Fachlogik, und Flugzeugwechsel verwenden nachvollziehbare aktuelle Höhen bei gleichzeitigem Schutz von Sitz- und Historiendaten.

Für spätere Wartungsarbeiten bleiben besonders vier Trennungspunkte wichtig:

1. **Load-ID plus `created_at`** ist die Browser-Draft-Identität, nicht die Load-ID allein.
2. **Aktuelle Aircraft-`offered_heights`** steuern neue Auswahlwerte; die gespeicherte **`pricing_model_id`** steuert historische Preis- und Statusabfragen.
3. **Kostenmarker** sind nicht mit der Gruppe kostenerlaubter Schüler-/AFF-/Tandemstatus gleichzusetzen.
4. **Die Load-Nummer gilt pro Flugplatz und lokalem Betriebstag.** Offene Loads erhalten bei einem Flugplatzwechsel eine Zielnummer mit Resequencing; abgeschlossene Loads wechseln den Flugplatz nicht. Reine Flugzeugwechsel lösen keine Nummernänderung aus; Tageswechsel und Löschung behalten ihre eigenen Regeln.

Ergänzende Grundlagen bleiben die unveränderten Notizen `Load_Regelwerk_und_Farblogik.md`, `Ausbildungskurse_Fachkonzept.md`, `Ausbildungskurse_Technisches_Konzept.md` und `phase8_abschluss.md`.

Der abschließende Git-Commit und Push sind zum Dokumentationszeitpunkt noch ausstehend.
