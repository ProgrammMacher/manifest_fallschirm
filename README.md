# manifest_fallschirm
Erstellen einer EXE

## Nutzlast im Load-Editor

Administratoren können beim Flugzeug eine optionale zulässige Nutzlast in kg hinterlegen.
Bestehende Flugzeuge erhalten durch die Datenbankmigration zunächst keine Grenze.
Der Editor summiert je belegtem Sitz das aktuelle Personengewicht und pauschal 15 kg
Ausrüstung. Die Anzeige ist grün unter 90 %, gelb ab 90 % und rot oberhalb der
Flugzeuggrenze. Ohne Grenze oder bei nicht verfügbarem Gewicht ist keine Bewertung
möglich. Gewichtsänderungen werden im sichtbaren Editor etwa alle zwei Sekunden
vom Server aktualisiert; bei Verbindungsfehlern wird das Gewicht als nicht
verfügbar angezeigt. Andere Lasten wie Treibstoff oder Fracht sind nicht enthalten.
Die Anzeige ist ein unverbindlicher Hinweis und verhindert weder Speichern noch
Abschließen. Für aktive Loads gilt die aktuelle Flugzeuggrenze; beim Abschließen
wird sie als historischer Load-Snapshot gespeichert. Bereits archivierte Loads
ohne Snapshot behalten eine unbekannte Grenze. Bei archivierten Loads werden
gespeicherte Einzel-Nutzlastwerte verwendet, andernfalls die aktuellen
Personengewichte. Änderungen an der Flugzeuggrenze in einem anderen Tab werden
im geöffneten Editor nach dem Neuladen sichtbar.
