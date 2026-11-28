Produktionspaket und Build-Pruefungen
====================================

tools\Installer bauen.bat erstellt das Kundenpaket aus einer frischen
Staging-Kopie. Entwicklungsquellcode und Entwicklungsstarter werden dabei
nicht geaendert. Nur in der Kopie werden Launcher, App-Initialisierung und
BAT-Starter auf Produktionsbetrieb festgelegt und die Load-Diagnoseroute entfernt.

Der Installer enthaelt zusaetzlich zum bisherigen Provisionierer einen
Installer-eigenen Upgrade-Provisionierer. Er prueft bestehende Secrets vor
dem Kopieren der Programmdateien und sichert sie vor erforderlichen
Metadatenergaenzungen. Siehe Notizen\MANUAL_inno_offline_setup.md.

Der Installer enthaelt weder setup_start_manifest.bat, die manuelle
Migrationshilfe noch die Python-Scripts-Werkzeuge. Alembic-Revisionen und die
automatische Datenbankmigration bleiben enthalten. Die Lizenzpruefung und die
Maschinenbindung werden nicht geaendert.

Die Build-Pruefung kontrolliert die erzeugten Launcher-, App- und Routen-Bytecodes
gegen die erwartete Produktionsfassung, die Starter, Paketpfade und bekannte
private Schluesselformate, auch in Wheels. Bei Abweichungen bricht der Build ab.
Wird die Struktur der Entwicklungsstarter geaendert, muss gegebenenfalls die
Build-Haertung bewusst angepasst und erneut getestet werden.

Alte ZIP- und Installer-Dateien unter build werden nicht nachtraeglich
gehaertet. Beim Update entfernt das Setup bekannte alte Entwicklerskripte
gezielt; andere Altdateien und Benutzerdaten werden nicht pauschal geloescht.
Der direkte App-Start ueber Flask oder create_app wird ohne den erfolgreichen
Produktionsstarter verweigert. Dieser Schutz verwendet einen Prozessmarker und
ist kein manipulationssicherer Lizenznachweis: Wer den Interpreter kontrolliert,
kann den Marker oder den Python-Bytecode veraendern. Das Paket bietet daher
keinen zuverlaessigen Schutz gegen gezielte Manipulation auf dem Kundenrechner.
