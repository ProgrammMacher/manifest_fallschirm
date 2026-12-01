# Load-Regeln: Referenzstand

## Umfang und Ausführung

Diese Tests charakterisieren den Stand der Projektquellen, nicht eine neue
Soll-Regel. Sie ändern weder Anwendungscode noch Produktionsdaten.

```powershell
$env:PYTHONDONTWRITEBYTECODE = '1'
$env:PYTEST_DISABLE_PLUGIN_AUTOLOAD = '1'
python -B -m pytest -p no:cacheprovider tests\test_load_rule_reference.py -q --disable-warnings
```

Die Servertests verwenden eine neue temporäre SQLite-Datenbank und die echten
Flask-Endpunkte für Speichern und Abschluss. Der Browserteil startet Chrome im
Headless-Modus mit einem temporären Profil. Er führt die tatsächlichen
Editorfunktionen auf einem isolierten Test-DOM aus. Dazu werden die sonst
privaten Funktionen nur in einer temporären Kopie des Skripts exportiert;
`alert` wird im Test unterdrückt. Das ist kein vollständiger End-to-End-Test
der Oberfläche. Ohne Chrome am im Test angegebenen Ort werden Browserfälle
übersprungen.

Die native D+-Phase-2-Installation beziehungsweise deren Staging konnte in
dieser Sitzung nicht zusätzlich geprüft werden, da der Zugriff auf die
Installer-Staging-Umgebung nicht freigegeben wurde. Die Testergebnisse belegen
deshalb **nicht**, dass die aktuell installierten nativen Artefakte getestet
wurden. Ein zusätzlicher lesender Vergleich mit der geteilten Browserseite war
nicht möglich, weil deren lokale Verbindung abgewiesen wurde.

Letzter gemeinsamer Lauf der neuen Referenztests und der vorhandenen Load-,
Status- und Tandemtests: **48 bestanden**; 404 Warnungen wurden vom Testrunner
zusammengefasst.

## Stand der geplanten Änderung

Die ergänzten Sollregeln gelten nur für neue Loads; bestehende Loads behalten
ihren bisherigen Regelstand. Ein Auffüller auf einem Extrasitz ist zulässig,
wenn alle regulären Sitze mit zulässigen Einträgen belegt sind. Einzelne
Schüler und Mitflieger sind zulässig, unabhängige Vereins- und Gastspringer
nicht.

Für eine zuverlässige Unterscheidung fehlt bisher ein nachgewiesener,
dauerhafter installations- und datenbankbezogener Aktivierungsstichtag. Das
Load-Modell enthält zwar `created_at`, aber keinen eigenen Regelversionsstand.
Die Untersuchung einer möglichen Konfigurationslösung wurde nicht freigegeben.
Die laufende Preismatrix verlangt eine Admin-Anmeldung und konnte daher nicht
eingesehen werden. Es wurden keine Produktionsregeln geändert.

## Beobachtungen

Ein erfolgreicher HTTP-Redirect allein belegt kein erfolgreiches Speichern.
Die Tests prüfen zusätzlich gespeicherte Einträge, Flash-Meldungen und den
Load-Status. Bei fehlgeschlagenem Save wird im Test anschließend der
unveränderte Load abgeschlossen; für relevante Altbestandsfälle wird der
Abschluss zusätzlich mit unabhängig angelegten Einträgen geprüft.

| Fall | Browser | Speichern | Abschluss |
|---|---|---|---|
| Tandem mit Video: Gast A, TD B, Video B | Dreierblock wird markiert; Warnung wegen doppelter Tandemrolle | Drei Einträge werden gespeichert | Wird abgeschlossen; der serverseitige Blockservice bildet keinen Dreierblock |
| Unterbrochene Tandem- und Ausbildungsblöcke | Je zwei Tandem- und Ausbildungsblöcke werden erkannt und erhalten unterschiedliche Farbklassen; ein einzelner Schüler erhält ebenfalls eine Farbklasse | Nicht Gegenstand dieses Darstellungstests | Der Blockservice erkennt dieselben vier konstruierten Blöcke |
| Lehrerzuordnung: Schüler 1/10, Lehrer 2/3/4/9 | Lehrer 4 erhält Schüler 10 als zweite Zuordnung | Sechs Einträge werden gespeichert | Wird abgeschlossen; der Blockservice bildet keinen Block für Lehrer 4 |
| Person gleichzeitig Lehrer und Schüler | Der lokale Filter erlaubt `Schüler` | Direkter Save mit `Schüler` wird wegen Personenstatus abgelehnt | Der nach dem abgelehnten Save leere Load wird abgeschlossen. Ein separat gespeicherter Altbestand mit diesem Status wird ebenfalls abgeschlossen |
| Abgelaufene Lehrerlizenz | `Lehrer` wird im lokalen Statusfilter nicht angeboten | Lehrer und benachbarter Schüler werden direkt gespeichert | Wird abgeschlossen |
| Fehlendes Lizenzfeld | Dropdownfilter behält `Lehrer`; Paste-Personenprüfung verlangt ausdrücklich `true` | Nicht separat getestet; die reguläre API liefert ein boolesches Feld | Nicht separat getestet |
| Fehlende Enthaftung | Der Paste-/Personenfilter lehnt einen aktiven Gast ohne Enthaftung ab | Direkter Save des aktiven Gasts wird akzeptiert | Wird abgeschlossen |
| Gelöschte Person | Lokaler Filter lehnt die Person ab; Einzel-API gibt 404, Suche enthält sie nicht | Direkter Save einer existierenden gelöschten Person wird akzeptiert | Wird abgeschlossen |
| Auffüller mit einzelnem Lehrer | Im Zwischenzustand ist die Auffüllerauswahl möglich | Wird abgelehnt | Der nach dem abgelehnten Save leere Load wird abgeschlossen; ein separat angelegter Load mit Lehrer und Auffüller bleibt beim Abschluss offen |
| Sitzhöhe 4000 m, Load-Höhe 3000 m | Editor begrenzt die Sitzhöhe auf 3000 m | Direkter Save speichert 4000 m am Sitz | Wird abgeschlossen |
| Unbekannter Altstatus | Bereits ausgewählter `Alter-Status` bleibt im Dropdown | Wird gespeichert | Wird abgeschlossen |
| Historischer TD-Vereins-Schirm | Bereits ausgewählter Status bleibt erhalten, obwohl er nicht neu angeboten wird | Tandemgast und TD-Vereins-Schirm werden gespeichert | Wird abgeschlossen |
| AFF-Schreibweise | `SCHUELER-AFF-1` wird erkannt; `Schueler_AFF_1` nicht | Variante mit Unterstrichen wird akzeptiert und zu `Schueler-Aff-1` normalisiert | Wird abgeschlossen |
| Kapazität | `(2 Sitze)` ergibt 2; Extrasitze werden auf 4 begrenzt. Ohne passenden Optionstext ergeben sechs gerenderte Sitzzeilen den Fallback 4 | Bei zwei Grundsitzen wird Sitz 6 gespeichert; Feld für Sitz 7 wird ignoriert | Sitz 6 wird abgeschlossen; nach ignoriertem Sitz 7 wird der leere Load abgeschlossen |
| Doppelte Person auf normalen Sitzen | Warnung zur Mehrfacheintragung | Zwei `Gast`-Einträge derselben Person werden gespeichert | Wird abgeschlossen |
| Nutzlast 95 kg bei Limit 50 kg | Warnung `Max. Nutzlast überschritten!` | Eintrag wird gespeichert | Wird abgeschlossen |
| Bezahlter Sitz im Admin-Editor | Personenfeld erscheint editierbar | Ein Austausch wird beim Schreiben nicht übernommen | Bestehender Eintrag wird abgeschlossen |
| Bezahlter Sitz: angeforderter Lehrer ohne Schüler | Personenfeld erscheint im Admin-Editor editierbar | Der angeforderte Zustand wird validiert und abgelehnt; der bezahlte ursprüngliche Eintrag bleibt erhalten | Der ursprüngliche gültige Zustand wird abgeschlossen |

## Einordnung

**Bestätigte Unterschiede:** Tandemblock- und Lehrerblockdarstellung, doppelte
Lehrer-/Schülerrolle, Lizenz- und Enthaftungsfilter, gelöschte Personen,
Auffüller-Zwischenzustand, Höhenrelation, AFF-Schreibweise, Kapazitätsfallback
und bezahlte Sitze unterscheiden sich in den oben getesteten Pfaden.

**Möglicherweise beabsichtigt:** Warnungen statt Sperren bei Mehrfachbelegung
und Nutzlast, Altstatus-Kompatibilität, Zwischenschritte bei der Auffüllerwahl
und der Schutz bezahlter Daten beim Schreiben. Die Absicht ist ohne fachliche
Entscheidung nicht bewiesen.

**Potenzielle Fehler oder technische Schuld:** Eine editierbare Admin-Anzeige
für unveränderliche bezahlte Sitze, die Validierung des angeforderten statt des
tatsächlich verbleibenden bezahlten Zustands, unterschiedliche Blockalgorithmen,
die kapazitätsabhängige Auswertung sichtbaren Optionstexts sowie
Browser-/Serverabweichungen bei Person, Lizenz und Höhe verdienen fachliche
Klärung. Aus diesem Referenzstand folgt ausdrücklich **keine** neue Sperre.

Die Browserdaten und Sitzbeispiele sind gezielt konstruierte Testfälle. Sie
belegen das Verhalten dieser Pfade, aber keine Gleichheit aller möglichen
Eingaben oder die Wirkung anderer nicht untersuchter Integrationspfade.
