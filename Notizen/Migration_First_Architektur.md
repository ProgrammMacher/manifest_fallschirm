# Migration-First-Datenbankarchitektur

Stand: 02.12.2026. Diese Bestandsaufnahme beschreibt den vorliegenden
Arbeitsbaum, einschließlich noch nicht eingecheckter Änderungen. Sie ist
ein Vorschlag; sie schaltet keine Funktionen um und verändert keine Datenbank.
Laut Auftrag existieren noch keine breit ausgelieferten Kundendatenbanken.

## Mitgliedsbeiträge: Schritt 1 – Datenmodell und Migration

Die Revision `20261206_membership_data` ergänzt Mitgliedstyp und Eintrittsdatum
bei Personen, zwei optionale Beitragspreise je Preisperiode sowie Belegart,
Beitragsjahr und Beitrags-Snapshots bei Rechnungen. Nur bei bestehenden
Mitgliedern werden leere Felder mit `normal` und `2027-01-01` vorbelegt;
vorhandene Werte bleiben erhalten. Beitragspreise werden nicht automatisch
gesetzt. Beim Downgrade bleiben die neuen Spalten und ihre Daten erhalten.

Die gezielte Prüfung ergab 14 bestandene Tests mit gesperrtem Netzwerk und
SMTP: Upgrades dreier synthetischer Bestands-Schemata, Werterhalt, normale
Rechnungserstellung, Sicherung und Rollback bei erzwungenem Migrationsfehler,
Neuanlage sowie kompilierte Migrationen. Die reale Entwicklungsdatenbank wurde
nicht migriert. Die Neuanlage nutzt den bestehenden `create_all()`- und
Head-Stempel-Pfad; sie beweist kein reines Alembic-Upgrade einer leeren
Datenbank. Die bekannten historischen Einschränkungen bleiben bestehen.

Die Prüfung auf höchstens einen aktiven Beitragsbeleg pro Person und Jahr
ist noch nicht implementiert und gehört zu Schritt 5.

### Schritt 2 – Personenmaske

Bei Mitgliedern zeigt das Formular Beitragstyp und Eintrittsdatum an und
validiert beide serverseitig. Neue Mitglieder müssen das Datum eingeben;
bestehende Werte können geändert werden und bleiben beim Wechsel zu
Nichtmitglied erhalten. Der Schülerstatus beeinflusst die Auswahl nicht.
Vier gezielte Formular- und Regressionstests bestanden bei gesperrtem
Netzwerk und SMTP. Die Beitragsabrechnung ist noch nicht implementiert.

### Schritt 3 – Preismatrix

Jahresbeiträge können je Preisperiode gepflegt und beim Kopieren übernommen
werden. Ungültige, einseitig fehlende oder nichtpositive Beträge werden
abgelehnt; leere Felder verändern vorhandene Werte nicht und erzeugen einen
Hinweis. Die Beispielbeträge sind Platzhalter und werden nicht ungefragt
gespeichert. Acht gezielte Tests bestanden bei gesperrtem Netzwerk und SMTP.
Kostenlose Beiträge bleiben fachlich offen und sind derzeit nicht einstellbar.

### Schritt 4 – Beitragsberechnung

Die Berechnung verwendet ausschließlich den Beitragstyp, den Tarif der am
1. Januar gültigen Preisperiode und das Eintrittsdatum. Der Eintrittsmonat
zählt voll; der Endbetrag wird einmal auf Cent gerundet. Bei Eintritt nach
dem Beitragsjahr ergeben sich null Monate. 13 gezielte Tests bestanden bei
gesperrtem Netzwerk und SMTP. Die Ermittlung einer eindeutig passenden
Preisperiode und die Rechnungserstellung folgen in Schritt 5.
Die Regeln und der technische Ablauf sind in der
[Berechnungsdokumentation](./DOKUMENTATION_MITGLIEDSBEITRAG_BERECHNUNG.md)
ausführlich beschrieben.

### Schritt 5 – Mitgliedsabrechnung

Die Abrechnungsübersicht bietet Jahresauswahl, Vorschau, Einzel- und
Mehrfachauswahl. Vor Erstellung muss der fachlich geprüfte Steuersatz
eingegeben werden; eine steuerliche Einordnung wird nicht vorgegeben.
Die bestehende manuelle Rechnungsfunktion und Nummernvergabe werden genutzt.
Fremde Entwürfe bleiben erhalten; Beitragsentwürfe sind vor der
DEV-Neuberechnung geschützt. Die Erstellung prüft unter SQLite-Schreibsperre
erneut auf einen aktiven Beleg. Drei Integrationstests einschließlich
gleichzeitiger Anfragen, Storno und DEV-Hard-Delete bestanden ohne Netzwerk
oder SMTP. Eine datenbankweite Eindeutigkeitsgarantie außerhalb dieses
Erstellungspfads besteht nicht; der vorgezogene Index wurde nicht genehmigt.

### Schritt 6 – PDF

Die bestehende Rechnungsvorlage unterscheidet Beitragsbelege bei Empfänger,
Rechnungsnummer und Zahlungsbedingungen. Ein tatsächliches PDF wurde erzeugt
und die gerenderten Inhalte sowie die unveränderte Beschriftung normaler
Rechnungen geprüft: ein Test bestanden, Netzwerk und SMTP gesperrt. Der
Zahlungszweck des QR-Codes wurde anschließend in Schritt 7 angepasst.

### Schritt 7 – QR-Code

Der bestehende Zahlungsdaten-Service erzeugt den Beitragsverwendungszweck
aus Rechnungsjahr, Beitragsjahr, Nummer und Mitglied. Steuerzeichen werden
für die EPC-Zeile entfernt; bei mehr als 140 Zeichen wird die Erstellung
mit Hinweis abgebrochen. Zwei Tests für EPC-Inhalt, PNG-Erzeugung und
Überlänge bestanden ohne Netzwerk, SMTP oder Zahlung.

### Schritt 8 – E-Mail

Beitragsbelege verwenden die bestehende PDF- und Rechnungs-Mailpipeline mit
eigenem Betreff, Text und Dateinamen. Die Beitragsübersicht ermöglicht den
ausgewählten Einzel- und Sammelversand mit Status je Beleg; bereits
versendete oder laufende Belege werden im Sammelpfad nicht erneut versendet.
Zwei Tests mit simuliertem Mailer prüften Einzelversand, Sammelversand,
PDF-Anhänge, Fehler und Wiederholung; Netzwerk und SMTP waren gesperrt.
Bei einem unklaren SMTP-Abbruch kann die tatsächliche Zustellung vor einer
Wiederholung nicht garantiert werden.

### Schritt 9 – Endprüfung

79 gezielte Mitglieds-, Migrations-, Schema-, Preis- und Rechnungs-
Regressionstests bestanden gemeinsam. Netzwerk, DNS und SMTP waren dabei
gesperrt; Datenbanksuchen waren auf temporäre Testverzeichnisse begrenzt.
Pylance meldete für die geprüften neuen und geänderten Python-Dateien keine
Syntaxfehler. Beitragsentwürfe sind nun auch vor der manuellen
Entwurfsbereinigung und manuellen Positionsbearbeitung geschützt.

Die echte Entwicklungsdatenbank wurde nicht verändert; ihre Migration und ein
Installer-Upgrade wurden in dieser Endprüfung nicht mit ihr durchgeführt.
Vor dem Einsatz müssen beide Beitragstarife und der zutreffende Steuersatz
fachlich gepflegt beziehungsweise geprüft werden. Der Zahlungs-QR setzt
gültige Zahlungsdaten voraus; die bestehende Rechnungslogik kann bei fehlender
IBAN oder einem QR-Fehler ein Dokument ohne QR erzeugen.

Die Eindeutigkeit aktiver Beitragsbelege wird nur beim vorgesehenen
SQLite-Erstellungspfad durch Sperre und Prüfung geschützt, nicht durch einen
datenbankweiten Index. Der Sammelversand verhindert parallele Wiederholung
in diesem Pfad; bestehende Einzelversandpfade koordinieren sich damit nicht
vollständig. Ein unterbrochener Versand kann außerdem im Status „läuft“
verbleiben oder hinsichtlich tatsächlicher Zustellung unklar sein.
Diese Grenzen müssen vor produktivem Einsatz berücksichtigt werden.

### Prüfung vor Übernahme – Entwicklungsdatenbank und Dublettenschutz

Stand der Prüfung: 03.12.2026. Die Entwicklungsdatenbank
`data\manifest.db` wurde lesend geprüft. Ihre Alembic-Revision war
`20261205_legacy_archive_payload`. Eine ausschließlich im Arbeitsspeicher
erstellte Kopie wurde mit Alembic erfolgreich auf
`20261206_membership_data` migriert; `quick_check` war vor und nach der
Migration erfolgreich. Die Originaldatenbank wurde nicht migriert oder
verändert. Ein vollständiger Installer-Upgrade-Test wurde nicht durchgeführt.

Die folgenden Felder fehlten zum Prüfzeitpunkt und wurden in der
Arbeitsspeicherkopie ergänzt:

| Tabelle | Neue Felder | Ergebnis für den geprüften Datenbestand |
|---|---|---|
| `person` | `membership_type`, `membership_since` | 25 Mitglieder: `normal` und `2027-01-01`; 110 Nichtmitglieder: beide Felder leer. |
| `billing_price_period` | `membership_fee_normal`, `membership_fee_reduced` | Drei Preisperioden: beide Felder leer; Tarife müssen eingerichtet werden. |
| `invoice` | `document_type`, `membership_year`, `membership_type_snapshot`, `membership_months` | 198 Rechnungen: `document_type = invoice`; die übrigen Felder bleiben leer. |

Die Anzahlen sind eine Momentaufnahme. Die Migration belegt Mitgliedstyp
und Eintrittsdatum nur bei Mitgliedern und nur, wenn das jeweilige Feld
leer ist; vorhandene Werte werden nicht überschrieben.

#### Migrationsgraph

```text
20261126_add_payment_reminders ─┐
                               ├─ 20261201_pricing_special
20260504_add_fuel_required_to_load ┘
    → 20261202_invoice_special
    → 20261203_special_status_active_only
    → 20261204_aircraft_payload
    → 20261205_legacy_archive_payload   ← geprüfte Entwicklungsdatenbank
    → 20261206_membership_data         ← neuer Head
```

Die [Mitgliedsrevision](../migrations/versions/20261206_membership_data.py)
hat die [Archiv-/Payload-Revision](../migrations/versions/20261205_legacy_archive_payload_fields.py)
als unmittelbaren Vorgänger. Beide Dateien waren bei der Prüfung noch nicht
versioniert und müssen vor einer Freigabe übernommen und ausgeliefert werden.
Auch bei einer bereits auf `20261205` stehenden Datenbank benötigt Alembic
die Vorgängerrevision zur Auflösung des Graphen.

#### Bewertung des Dublettenschutzes

Der vorgesehene Erstellungspfad prüft unter SQLite-Schreibsperre, ob bereits
ein aktiver Beitragsbeleg für dieselbe Person und dasselbe Beitragsjahr
existiert. Wiederholte und parallele Anfragen über diesen Pfad wurden getestet;
nach Storno ist eine Neuerstellung möglich.

Es gibt keinen datenbankweiten eindeutigen Index für Person und Beitragsjahr.
Direkte Datenbankschreibzugriffe oder andere zukünftige Erstellungspfade
können daher Dubletten erzeugen. Früher anders erfasste Beitragsrechnungen
werden nicht automatisch als solche erkannt und müssen vor einer erneuten
Abrechnung fachlich geprüft werden.

## Abschluss und verbindliche Entwicklungsrichtlinie

Die vorhandene Entwicklungsdatenbank gilt als funktionsfähig und wurde
gesichert; die untersuchten Sicherungen sind konsistent. Nach aktuellem
Kenntnisstand existieren keine ausgelieferten Kundendatenbanken. Historische
Migrationsprobleme bleiben in diesem Dokument festgehalten, blockieren aber
die weitere Entwicklung derzeit nicht. Die Analyse von Thema 1 ist
abgeschlossen. Vor einer breiten Kundenauslieferung sind Upgrade-Strategie,
unterstützte Ausgangsstände und offene Risiken erneut zu überprüfen.

Die folgenden Vorgaben beschreiben das **Ziel**, nicht durchgehend bereits
implementiertes Verhalten. Sie haben Vorrang vor älteren Roadmap-Vorschlägen
dieses Dokuments.

### Bestehende Datenbanken bei Änderungen schützen

Bei jeder zukünftigen Änderung mit Datenbankauswirkung ist zu beantworten:
**Was passiert mit einer bestehenden Datenbank?** Zulässig ist, dass sie
unverändert weiter funktioniert oder automatisch und sicher migriert wird.
Das Upgrade-Verhalten und erforderliche Migrationen sind zusammen mit der
Änderung zu dokumentieren und zu testen.

Vor Änderungen an Sonderstatus, Preisregeln, Payload, Archivierung,
Abrechnung, Personen, Flugzeugen, Flugplätzen und Rechnungen ist ausdrücklich
zu prüfen, ob eine Datenbankmigration benötigt wird. Falls ja, ist sie
einzuplanen; bestehende Kundenwerte dürfen nicht durch Beispiel- oder
Standardwerte ersetzt werden.

Nicht zulässig sind das Übersehen oder Ersetzen einer verwendbaren Datenbank,
die automatische Neuerstellung, obwohl eine bestehende Datenbank vorhanden
sein könnte, sowie ein Weiterarbeiten nach fehlgeschlagener Migration.

### Zielbild für zukünftige Starts

| Zustand | Gewünschtes Verhalten |
|---|---|
| Datenbank gefunden, Änderung erforderlich | Prüfen, vor der ersten Änderung eine konsistente Sicherung erstellen und prüfen, migrieren, anschließend starten. |
| Datenbank aktuell und kompatibel | Prüfen und starten; keine Migration ist erforderlich. |
| Migration fehlgeschlagen | Sicherung erhalten, verständlichen Fehler anzeigen und die normale Anwendung nicht starten. Scheitert bereits die Sicherung, darf die Migration nicht beginnen; es darf keine vorhandene Sicherung behauptet werden. |
| Keine Datenbank gefunden | Der Benutzer entscheidet ausdrücklich zwischen „Vorhandene Datenbank laden“, „Neue Datenbank erstellen“ und Abbruch. Eine leere Suche beweist keine Neuinstallation. |

Der derzeitige Startpfad legt bei fehlendem Fund noch automatisch eine
Datenbank an und sichert bestehende Datenbanken auch bei aktuellem Head.
Das Zielbild ist deshalb noch keine Beschreibung des vollständig erreichten
Ist-Zustands. Fehler vor und nach einem Commit sind sichtbar zu unterscheiden.

### Offene Architekturentscheidung

Die zukünftige Umsetzung eines Upgrade- und Einrichtungsmodus bleibt offen.
Datenbankauswahl, Datenbankimport, Neuinstallation und Upgrade-Assistent werden
vor einer breiteren Kundenauslieferung erneut bewertet; dieser Abschluss
implementiert keine dieser Funktionen.

## Prioritätsanalyse: Alembic-Basis

### Thema 1: Graphänderung und Kompatibilitätsbefund

`9c3a1b2d4e5f` erklärt nun `0f44ab004d0d` als `depends_on`, ohne
`down_revision` oder die Merge-Revision zu ändern. Auf einer leeren
SQLite-Datenbank wird dadurch zuerst `invoice_item` erstellt; danach läuft
die VAT-Revision. Der Lauf erreicht die nächste bekannte Fehlerstelle
`71bde9ba21f0` (`KeyError: 'is_active'`). Der Head wird nicht erreicht.
Tests mit Quell- und kompilierten Migrationen prüfen außerdem den Downgrade
von `9c3a1b2d4e5f` nach `201e783c2508` und das erneute Upgrade.

Die Änderung ist für einen möglichen historischen Zwischenstand nicht
kompatibel. Eine isolierte Datenbank, die mit dem alten
Graphen erst `0f44ab004d0d` und dann `9c3a1b2d4e5f` ausführte, enthält beide
Revisionsnummern in `alembic_version`. Unter dem neuen Graphen lehnt Alembic
das Upgrade mit `Requested revision ... overlaps with other requested
revisions ...` ab, bevor es eine Revision ausführt. Bei früheren getrennten
Heads `0fbbe3921349` beziehungsweise `cf1a139bc1c4` zusammen mit
`9c3a1b2d4e5f` erreichte der isolierte Test dagegen den späteren
`is_active`-Fehler. Diese synthetischen Fälle beweisen keine Kompatibilität
aller Entwicklungsdatenbanken; reale Datenbankdateien wurden nicht geöffnet.

Auch die Downgrade-Semantik hat sich verändert: Ein direktes Downgrade von
`9c3a1b2d4e5f` auf `0f44ab004d0d` wird von Alembic als ungültiges Ziel
abgelehnt. Nach `201e783c2508` werden beide Revisionen zurückgenommen; dabei
entfernt die historische Revision `0f44ab004d0d` Rechnungstabellen samt
Inhalt. Das ist kein datenerhaltendes Downgrade.

#### Einordnung nach Prüfung der Entwicklungsstände

Laut Auftrag wurden keine Kundendatenbanken ausgeliefert. Der Doppel-Head ist
mit der alten Kette technisch reproduzierbar, wurde jedoch in den folgenden
bekannten lokalen Dateien nicht gefunden:

| Entwicklungsdatei | Gelesener Alembic-Stand | Ergebnis |
|---|---|---|
| `data/manifest.db` | `20261205_legacy_archive_payload` | Ein Head; `quick_check` erfolgreich. |
| `data/backup/manifest_20261202_204833_300120.db` | `20261204_aircraft_payload` | Ein Head; `quick_check` erfolgreich. |
| `data/split_verify_temp.db` | `201e783c2508` | Ein Head; `quick_check` erfolgreich; Zweck und Datenbestand nicht bewertet. |

Die aktuelle Entwicklungsdatenbank wurde mit der SQLite-Backup-API nach
`data/backup/manifest_pre_alembic_20261202_221618_842308.db` gesichert;
`quick_check` war erfolgreich. Auf temporären Kopien erreichte eine
Alembic-Prüfung der aktuellen Sicherung unverändert den Head und aktualisierte
die ältere Sicherung von `20261204_aircraft_payload` auf den Head. Die
Zeilenzahlen aller 24 vorhandenen Anwendungstabellen blieben jeweils
unverändert, `quick_check` war erfolgreich. Dies ist kein vollständiger
Inhalts- oder Anwendungstest. Andere Speicherorte und nicht gefundene Backups
wurden damit nicht ausgeschlossen.

Der lokale Git-Tag `v1.2.0` enthält beide historischen Migrationszweige und
den Merge; daraus folgt weder, dass ein Doppel-Head ausgeliefert wurde, noch
dass es ausgelieferte Kundendatenbanken gab. Gemäß der ausdrücklichen
Projektvorgabe werden nicht nachgewiesene, nie ausgelieferte
Zwischenstände wie der Doppel-Head nicht als unterstütztes Upgradeziel
behandelt. Keine Versionsdaten wurden dafür umgestempelt oder gelöscht.
Sollte später doch ein solcher Stand bekannt werden, muss er vor einem Upgrade
gesondert geprüft werden.

Thema 1 ist gemäß der Projektentscheidung abgeschlossen. Das frühere Ziel
eines vollständigen Leer-zu-Head-Upgrades ist weiterhin nicht erfüllt:
Die Kette scheitert noch bei `71bde9ba21f0` und weitere Fehlerstellen sind
oben dokumentiert. Die zielgerichteten Graph-Tests prüfen derzeit ausdrücklich
auch diesen nächsten Fehler; sie müssen bei dessen späterer Reparatur geändert
werden. Keine Installerfreigabe aufgrund dieser Teilprüfung.

### Geladener Revisionsgraph

Die Auswertung von `ScriptDirectory` aus `migrations/versions` ergibt eine
Base und einen Head. Die Pfeile bezeichnen `down_revision`, nicht zwingend
eine Ausführungsreihenfolge zwischen Geschwistern. Der folgende Graph zeigt
die unveränderten `down_revision`-Kanten; zusätzlich hängt `9c3a1b2d4e5f`
inzwischen von `0f44ab004d0d` ab.

```text
base
  -> dd1561c497a7
  -> ea2f629c8597
  -> 03b172b144dd
  -> 201e783c2508
     -> 9c3a1b2d4e5f -----------------------------------+
     -> 0f44ab004d0d -> 0fbbe3921349 -> cf1a139bc1c4   |
        -> 71bde9ba21f0 ---------------------------------+-> ad0eea18cea1
  -> 20260411_add_pdf_bytes_to_invoice
  -> 20260416_add_partner_verein_to_person
  -> 20260417_add_waiver_texts_to_billing_config
  -> 20260503_add_aff_status_to_person_and_pricing
  -> 20260504_add_seq_number_to_invoice
     -> 20260504_add_fuel_required_to_load ------------------------------+
     -> 20260511_add_video_status_to_person                              |
        -> 20260513_add_invoice_billing_address_fields                   |
        -> 20260525_add_invoice_prepaid_voucher_amount                   |
        -> 20260602_add_manual_invoice_support                           |
        -> 20260602_add_manual_unit_to_invoice_item                      |
        -> 20260602_add_manual_title_to_invoice                          |
        -> 20260709_add_tandem_kleinunternehmer_fields                    |
        -> 20260718_add_sepa_fields_and_invoice_payment_state            |
        -> 20260718_add_sepa_export_infrastructure                       |
        -> 20260802_add_ku_credit_payout_fields                           |
        -> 20260803_add_aff_teacher_kleinunternehmer_fields              |
        -> 20260903_add_mobile_person_intake_draft                        |
        -> 20261126_add_payment_reminders -------------------------------+
  -> 20261201_pricing_special
  -> 20261202_invoice_special
  -> 20261203_special_status_active_only
  -> 20261204_aircraft_payload
  -> 20261205_legacy_archive_payload (head)
```

Die Merge-Punkte sind `ad0eea18cea1` und `20261201_pricing_special`.
Nicht unter `migrations/versions` geladene Skripte gehören nicht zum
ausgewerteten Graphen.

### Isolierte Leer-zu-Head-Probe und Fehler

Mit `alembic.command.upgrade(..., "heads")`, `migrations/env.py`, minimalem
Flask-Migrate-Kontext und leerer SQLite-In-Memory-Datenbank, ohne `create_all`
oder Startup-Hilfen, scheitert die unveränderte Kette zuerst bei
`9c3a1b2d4e5f`: `no such table: invoice_item`. Die Tabelle wird erst von
`0f44ab004d0d` im Geschwisterzweig erzeugt. Der spätere Merge erzwingt nicht
die erforderliche Reihenfolge. Eine Abhängigkeit auf diese Revision ist ein
Kandidat; ihre Auswirkungen auf bereits gestempelte Einzelzweige und
Downgrades müssen geprüft werden.

Weitere Fehler wurden **nur nacheinander in einer temporären Kopie der
Migrationsdateien** sichtbar gemacht. Die jeweils vorhergehenden Hindernisse
wurden dort experimentell überbrückt; weder diese Hypothesen noch das Erreichen
des Heads beweisen, dass die Änderungen für existierende Datenbanken sicher
oder dass alle Modelltabellen und -spalten vorhanden sind.

Die Ausgangsprobe ist aus dem Projektverzeichnis ohne Dateidatenbank
reproduzierbar (Python-Umgebung mit Flask, SQLAlchemy und Alembic):

```powershell
@'
from pathlib import Path
from types import SimpleNamespace
from flask import Flask
from sqlalchemy import MetaData, create_engine
from alembic import command
from alembic.config import Config

directory = Path("migrations").resolve()
config = Config(str(directory / "alembic.ini"))
config.set_main_option("script_location", str(directory))
engine = create_engine("sqlite:///:memory:")
app = Flask("alembic_empty_probe")
app.extensions["migrate"] = SimpleNamespace(
    db=SimpleNamespace(engine=engine, metadata=MetaData()), configure_args={}
)
try:
    with app.app_context(), engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "heads")
finally:
    engine.dispose()
'@ | python -
```

Vor der Änderung endete dieser Aufruf mit dem genannten `invoice_item`-Fehler.
Im derzeitigen Arbeitsbaum erreicht er stattdessen den unten beschriebenen
`is_active`-Fehler; er ist weiterhin keine erfolgreiche Head-Abnahme.

| Revision | Beobachtetes Problem | Risiko | Zu prüfende Lösung |
|---|---|---|---|
| `9c3a1b2d4e5f` | `invoice_item` existiert vor `0f44ab004d0d` nicht. | Leere DB scheitert; Graphänderung kann vorhandene Versionsstände beeinflussen. | Echte Querabhängigkeit modellieren und beide alten Zweige inklusive Downgrade testen. |
| `71bde9ba21f0` | Entfernt `flugplatz.is_active`, das die initiale Kette nie angelegt hat; `KeyError`. | Historisch unterschiedliche Schemata; vorhandene Spalte kann Daten enthalten. | Bedingt entfernen; Datenverlust und Bedeutung für vorhandene Daten ausdrücklich prüfen. Der Schutz vor Löschen befüllter `pricing` muss erhalten bleiben. |
| `20260504_add_fuel_required_to_load` | SQLite unterstützt `ALTER COLUMN ... DROP DEFAULT` nicht. | Migration bricht ab; Batch-Rekonstruktion kann Constraints beeinflussen. | SQLite-kompatible Batch-Änderung und Erhalt von Daten, Indizes und Fremdschlüsseln testen. |
| `20260718_add_sepa_fields_and_invoice_payment_state` | `invoice.payment_method` wird gelesen, aber zuvor nicht durch die Kette angelegt. | Fehlende Struktur; eine vermeintliche Ersatzinterpretation kann Zahlungszustände verfälschen. | Fehlende Schema-Revision vor der Nutzung ergänzen; vorhandene Werte und historische Zustände testen. |
| `20261126_add_payment_reminders` | `invoice.email_sent_at` wird gelesen, aber zuvor nicht durch die Kette angelegt. | Fehlende Struktur; abgeleitete Versandzeiten dürfen nicht erfunden werden. | Fehlende Schema-Revision vor der Nutzung ergänzen; vorhandene Versanddaten erhalten und testen. |

Nach den fünf experimentellen Überbrückungen erreichte die temporäre Kopie
`20261205_legacy_archive_payload` und enthielt 20 SQLite-Tabellen einschließlich
`alembic_version`. Dies ist keine Reparatur des Arbeitsbaums und kein
Schemakonformitätsnachweis. Leere und befüllte historische Stände, Constraints,
Indizes und der `.pyc`-Installerpfad bleiben getrennt zu prüfen. SQLite meldet
in der isolierten Alembic-Standardkonfiguration nichttransaktionales DDL; die
Probe ist deshalb kein Nachweis des Rollback-Verhaltens des Startpfads.

### Reparaturvarianten

| Variante | Vorteile | Nachteile und Risiken | Entwicklungsdatenbanken |
|---|---|---|---|
| A: Historische Kette reparieren | Erhält Revisionsidentitäten und prinzipiell Upgrades alter Stände; Leer-zu-Head direkt testbar. | Änderungen an historischen Revisionen/Abhängigkeiten wirken für bereits gestempelte Stände unterschiedlich; fehlende Revisionen müssen an den richtigen Stellen ergänzt und Konflikte sowie Downgrades getestet werden. | Keine Datenbank überschreiben; gesicherte Kopien verschiedener Revisionen und unstimmige Stempel separat prüfen. |
| B: Neue Baseline | Einfacher, einheitlicher Ausgangspunkt für künftige Neuinstallationen. | Historische Upgrades gehen ohne explizite Brücke verloren; ein Stamp beweist keine Schemagleichheit. | Bestands-DBs benötigen eine überprüfte Brücke; niemals blind neu stempeln oder ersetzen. |
| C: Übergangsstrategie | Reparierte bzw. erhaltene Altkette plus geprüfte Baseline für neue Stände; Bestandsdaten können geschützt werden. | Zwei Pfade und Baseline-Parität erhöhen Test- und Wartungsaufwand; die Übernahme muss versioniert und atomar sein. | Altdaten auf Kopien migrieren und vergleichen; unklare Stände mit Backup und Abbruch behandeln. |

Empfehlung: Vor einer breiten Auslieferung Variante A untersuchen, ohne
Revisionsidentitäten leichtfertig umzuschreiben; falls historische Zustände
nicht zuverlässig abdeckbar sind, Variante C mit expliziter Brücke erwägen.
Variante B allein ist für vorhandene Entwicklungsdaten keine Upgrade-Strategie.
Vor Freigabe erforderlich sind automatisierte echte Leer-zu-Head-Tests für
Quell- und kompilierte Revisionen, Vergleich mit Modellmetadaten einschließlich
Indizes/Constraints, sowie Upgrade- und Rollbacktests für beide Zweige und
repräsentative befüllte historische Stände. Das Akzeptanzkriterium ist im
derzeitigen Arbeitsbaum **nicht erfüllt**.

## 1. Zusammenfassung

**Ist:** Alembic, ein transaktionaler Upgrade-Pfad mit SQLite-Backup,
Startup-SQL-Hilfen und `create_all()` existieren nebeneinander. Neue
Datenbanken erhalten das Modellschema und werden auf Alembic-`heads` gestempelt;
das ist kein Nachweis, dass Alembic das Schema von leer erzeugen kann.

**Ziel:** Eine versionierte, unveränderliche Alembic-Kette erzeugt ein leeres
Schema und aktualisiert jeden unterstützten veröffentlichten Stand. Der
Programmstart wählt die Datenbank, sichert sie vor dem Upgrade, führt die
fehlenden Revisionen aus und bricht bei Fehlern ab. Er repariert das Schema
nicht außerhalb dieser Revisionen. Fachliche Initialdaten sind gesondert und
ausdrücklich zu behandeln.

**Wichtigster Befund:** Die historische Kette hat ungeklärte Abhängigkeiten
und wurde bisher nicht erfolgreich von leer bis zum aktuellen Head belegt.
Vor einer Umstellung sind ein belastbarer Ausgangspunkt und ein getesteter
Übergang für erhaltene Entwicklungsstände notwendig. Der aktuelle Stand ist
noch kein Migration-First-Betrieb.

## 2. Ist-Zustand und Ablauf

### Bestehende Datenbank

1. [`create_app`](../app/__init__.py#L171) wählt einen Pfad; bestehende und
   neue Dateien werden unterschieden. Mehrere gefundene Datenbanken erfordern
   im [Launcher](../manifest_launcher.py#L410) eine Auswahl.
2. [`run_safe_startup_migrations`](../app/helpers/db_migrations.py#L17) beginnt
   eine SQLite-Schreibtransaktion, liest die Alembic-Heads und ermittelt die
   erwarteten Heads. Bei deaktiviertem Auto-Upgrade und abweichender Revision
   wird abgebrochen.
3. Ein konsistentes SQLite-Backup wird neben der Datenbank unter `backup/`
   angelegt und per `PRAGMA quick_check` geprüft. Es wird derzeit bei jedem
   Start einer bestehenden Datenbank erzeugt, auch wenn keine neue Revision
   auszuführen ist.
4. Bei aktiviertem Upgrade werden Alembic-Revisionen bis `heads` auf derselben
   Verbindung ausgeführt. Danach folgen **unabhängig von neuen Revisionen**
   `run_startup_migrations()` und, wenn `MANIFEST_AUTO_CREATE_DB` nicht
   deaktiviert ist, `db.metadata.create_all(bind=connection)`.
5. Bei aktivem Alembic-Upgrade werden Modelltabellen und -spalten auf
   Vollständigkeit geprüft, nicht jedoch sämtliche Typen, Indizes oder
   Constraints. Die Zielrevision und eine lesende fachliche Plausibilitätsprüfung
   folgen. Vor dem Commit führen Fehler zum Rollback und Startabbruch.
6. Der Upgrade-Bericht wird **nach** dem Commit geschrieben. Ein Berichtfehler
   bricht den Start ab, kann die bereits bestätigte Migration aber nicht
   zurückrollen. Der Windows-Launcher zeigt Startfehler und Warnungen an.

`MANIFEST_AUTO_DB_UPGRADE=0` erlaubt bei bereits passendem Head weiterhin
Startup-Hilfen und optionales `create_all()`. Die optionale Aktivierung von
Flask-Migrate in [`create_app`](../app/__init__.py#L375) besitzt außerdem einen
Warnungs-Fallback; der eigentliche gesicherte Upgrade-Pfad initialisiert
Flask-Migrate bei Bedarf erneut.

### Neue Datenbank

In [`create_app`](../app/__init__.py#L408) ruft der Zweig für eine fehlende
Datenbank oder `:memory:` `db.create_all()` auf, stempelt anschließend
`heads` und führt `seed_neutral_installation()` aus. Trotz des Namens der
Option verhindert `MANIFEST_AUTO_CREATE_DB=0` diesen Zweig nicht: Die
else-Bedingung enthält auch `database_was_missing`. Startdaten sind von
Schemaänderungen zu unterscheiden; der bestehende Seed enthält unter anderem
Starterpreise und -regeln und bleibt von diesem Dokument unangetastet.

## 3. Vollständiges Inventar der Startup-Hilfen

Alle folgenden 23 Funktionen werden aus
[`run_startup_migrations`](../app/helpers/db_migrations.py#L1162) aufgerufen.
Fehlende Tabellen bewirken bei den spaltenbezogenen Hilfen meist einen Skip;
Indizes werden teils bei jedem Start mit `IF NOT EXISTS` sichergestellt.
Die Angaben beschreiben Ist-Verhalten, nicht die fachliche Freigabe.

| Datei | Funktion | Zweck und automatisch ergänzte Struktur/Daten |
|---|---|---|
| `app/helpers/db_migrations.py` | `ensure_load_pricing_model_id_column` | `load.pricing_model_id`; Index `ix_load_pricing_model_id`. |
| derselbe | `ensure_person_partner_verein_column` | `person.is_partner_verein`, Standard `0`. |
| derselbe | `ensure_person_tandemmaster_column` | `person.is_tandemmaster`, Standard `0`. |
| derselbe | `ensure_person_tandem_kleinunternehmer_column` | `person.is_tandem_kleinunternehmer`, Standard `0`. |
| derselbe | `ensure_person_video_kleinunternehmer_column` | `person.is_video_kleinunternehmer`, Standard `0`. |
| derselbe | `ensure_person_aff_teacher_kleinunternehmer_column` | `person.is_aff_teacher_kleinunternehmer`, Standard `0`. |
| derselbe | `ensure_person_student_column` | `person.is_student`, Standard `0`. |
| derselbe | `ensure_person_original_name_column` | `person.original_name`. |
| derselbe | `ensure_billing_config_waiver_text_columns` | `billing_config.waiver_text_skydiver`, `waiver_text_tandem`. |
| derselbe | `ensure_billing_config_manual_invoice_mail_text_column` | `billing_config.mail_body_template_manual`; leere Werte werden mit einem Text vorbelegt. |
| derselbe | `ensure_billing_config_sepa_fields_columns` | `billing_config.creditor_id`, `pain_version` mit Standards. |
| derselbe | `ensure_invoice_email_audit_columns` | `invoice.email_last_attempt_at`, `email_last_error`, `email_last_recipient`, `email_last_message_id`, `email_delivery_confirmed_at`, `email_delivery_confirmed_by`; Duplicate-Column-Fehler werden gezielt toleriert. |
| derselbe | `ensure_payment_reminder_schema` | `billing_config.payment_reminder_subject_template`, `payment_reminder_body_template`; `invoice.email_first_sent_at`; Tabelle `invoice_payment_reminder` mit zwei Indizes. Leere Mahnungstexte werden gesetzt und `email_first_sent_at` aus `email_sent_at` übernommen. |
| derselbe | `ensure_invoice_tandem_kleinunternehmer_column` | `invoice.is_tandem_kleinunternehmer` und Index, Standard `0`. |
| derselbe | `ensure_invoice_video_kleinunternehmer_column` | `invoice.is_video_kleinunternehmer` und Index, Standard `0`. |
| derselbe | `ensure_invoice_aff_teacher_kleinunternehmer_column` | `invoice.is_aff_teacher_kleinunternehmer` und Index, Standard `0`. |
| derselbe | `ensure_person_sepa_columns` | `person.sepa_enabled`, `sepa_mandate_reference`, `sepa_mandate_date`, `sepa_first_collection_done`; Index auf Mandatsreferenz. |
| derselbe | `ensure_invoice_payment_state_column` | `invoice.payment_state`, Index; leere und `open`-Zustände werden bei jedem Start aus `is_paid`/`payment_method` abgeleitet. |
| derselbe | `ensure_billing_config_partner_canopy_rent_columns` | `billing_config.canopy_rent_partner_member_eur`, `canopy_rent_partner_member_max_count`, `canopy_rent_partner_member_vat_rate`; Standards und gegebenenfalls Übernahme von Vereinswerten. |
| derselbe | `ensure_person_newsletter_columns` | `person.newsletter_opt_out`, `newsletter_unsubscribe_token`; der Token-Index wird beim Ergänzen der Token-Spalte erstellt. |
| derselbe | `ensure_email_config_table` | Erstellt `email_config`, falls die Tabelle fehlt. |
| derselbe | `ensure_email_send_log_table` | Erstellt `email_send_log`, falls die Tabelle fehlt. |
| derselbe | `ensure_sepa_export_tables` | Erstellt `sepa_export`, `sepa_export_invoice` und je zwei Indizes; ergänzt in bestehenden Tabellen die unten genannten pain.008-Felder. |

Die erzeugten Tabellen enthalten folgende Spalten:

- `invoice_payment_reminder`: `id`, `invoice_id`, `sent_at`, `recipient`,
  `cc_recipients`, `subject`, `message_id`, `sent_by`.
- `email_config`: `id`, `company_name`, `logo_filename`, `street`, `zip_code`,
  `city`, `website`, `email`, `tax_number`, `instagram_url`, `facebook_url`,
  `mail_sender_address`, `mail_sender_name`, `mail_subject_template`,
  `mail_body_template`, `smtp_server`, `smtp_fallback_host`, `smtp_port`,
  `smtp_use_tls`, `smtp_use_ssl`, `smtp_username`, `smtp_password`,
  `qr_instagram_filename`, `qr_facebook_filename`, `qr_website_filename`.
- `email_send_log`: `id`, `sent_at`, `subject`, `body_preview`,
  `recipient_count`, `recipient_list`, `mail_type`, `status`, `error_detail`.
- `sepa_export`: `id`, `export_code`, `created_at`, `created_by`,
  `invoice_count`, `total_amount`, `file_name`, `file_path`, `status`,
  `xml_version`, `selection_scope`, `message_id`, `payment_information_id`,
  `collection_date`, `control_sum`, `transaction_count`, `submitted_at`,
  `submitted_by`, `executed_at`, `executed_by`, `file_deleted_at`,
  `file_deleted_by`. Bei bestehender Tabelle werden nur `message_id`,
  `payment_information_id`, `collection_date`, `control_sum` und
  `transaction_count` ergänzt.
- `sepa_export_invoice`: `id`, `export_id`, `invoice_id`,
  `invoice_number_snapshot`, `invoice_total_snapshot`,
  `person_name_snapshot`, `iban_snapshot`, `mandate_reference_snapshot`,
  `payment_method_snapshot`, `payment_state_snapshot`,
  `end_to_end_id_snapshot`, `sequence_type_snapshot`,
  `remittance_information_snapshot`, `load_date_from`, `load_date_to`,
  `load_dates_text`. Bei bestehender Tabelle werden nur
  `end_to_end_id_snapshot`, `sequence_type_snapshot` und
  `remittance_information_snapshot` ergänzt.

Die vorhandene Funktion
[`ensure_partner_verein_status_and_prices`](../app/helpers/db_migrations.py#L315)
kann Status, Preise und Orga-Regeln ergänzen beziehungsweise ändern. Sie wird
aber vom aktuellen `run_startup_migrations()` **nicht** aufgerufen und ist
daher keine gegenwärtige automatische Startup-Reparatur. `_table_exists` und
`_column_exists` sind lesende Hilfsfunktionen.

## 4. `create_all()`-Pfade

| Datei und Funktion | Szenario | Risiko |
|---|---|---|
| [`app/__init__.py`: `create_app`](../app/__init__.py#L408) | Fehlende Datenbank oder `:memory:`; Modelltabellen erzeugen, `heads` stempeln, Seed ausführen. | Neue Installation kann funktionieren, obwohl die historische Kette nicht von leer funktioniert. Revision bestätigt kein tatsächlich durch Migrationen erzeugtes Schema. |
| [`app/helpers/db_migrations.py`: `run_safe_startup_migrations`](../app/helpers/db_migrations.py#L66) | Bestehende Datenbank nach Alembic und Startup-Hilfen, falls `auto_create` aktiv. | Fehlende Tabellen können ohne eigene Revision entstehen und Migrationslücken verdecken; bestehende Tabellen werden durch `create_all` nicht vollständig angeglichen. |
| [`app/helpers/db_operations.py`: `create_new_working_database`](../app/helpers/db_operations.py#L57) | Über die DB-Admin-Route wird eine neue Arbeitsdatenbank temporär erzeugt und anschließend als aktive Datei eingesetzt. | Schema entsteht aus aktuellen Modellen, nicht aus einer Alembic-Kette; der gezeigte Pfad stempelt keine Revision. Übernahme, Datenkopie und Wiederanlauf benötigen gesonderte Integrationsprüfung. |
| [`app/helpers/db_operations.py`: `merge_loads_from_databases`](../app/helpers/db_operations.py#L116) | Temporäre Analyse-Datenbank für einen Multi-DB-Merge. | Auch dieses Schema ist modellgetrieben und nicht versioniert; im gesichteten Anwendungscode ist kein Aufrufer dieser Funktion belegt. |
| `tests/test_*.py` | Verschiedene isolierte Test-Fixtures; unter anderem [`test_migrations_sourceless.py`](../tests/test_migrations_sourceless.py#L100). | Nützlich für Modell-/Funktionstests, belegt aber keine Migration von leer. |

Das ist nicht mit [`create_database_backup`](../app/helpers/db_operations.py#L43)
oder `create_year_archive` zu verwechseln: Diese separaten Funktionen kopieren
Dateien mit `shutil.copy2`; das transaktionale Startup-Backup verwendet dagegen
die SQLite-Backup-API.

## 5. Bewertung der Alembic-Basis

- Die tatsächlich geladene Alembic-Konfiguration hat Basis `dd1561c497a7`
  und den Head `20261205_legacy_archive_payload`; `sourceless=true`
  berücksichtigt kompilierte Revisionsdateien.
- [`9c3a1b2d4e5f`](../migrations/versions/9c3a1b2d4e5f_add_vat_fields_to_invoice_item_and_status_definitions.py)
  verändert `invoice_item`, hängt aber nur von `201e783c2508` ab. Die Tabelle
  wird im Geschwisterzweig `0f44ab004d0d` angelegt; erst danach folgt ein
  Merge. Der Graph garantiert die erforderliche Reihenfolge somit nicht.
  Ein fehlendes `invoice_item` führt bei der betreffenden Änderung zum Fehler.
- [`71bde9ba21f0`](../migrations/versions/71bde9ba21f0_add_default_height_to_aircraft.py)
  bricht bei befülltem altem `pricing` absichtlich ab, bevor es diese Tabelle
  löscht. Weitere Operationen setzen bestimmte Tabellen, Indizes und Spalten
  voraus. Dies schützt vorhandene Daten, ist aber kein automatischer
  fachlicher Preisübernahme-Pfad.
- [`20261205_legacy_archive_payload`](../migrations/versions/20261205_legacy_archive_payload_fields.py)
  ergänzt Felder nur für bereits vorhandene Tabellen; `downgrade()` ist
  absichtlich leer. Daraus allein entsteht keine vollständige Anfangsdatenbank.
- Skripte unmittelbar unter `migrations/` sind nicht automatisch Teil des
  geladenen `versions`-Graphen. Insbesondere liegt das separate Skript für
  E-Mail-Audit-Felder dort; die ähnlich benannte `fuel_required`-Revision im
  `versions`-Verzeichnis ist ein eigener Graph-Bestandteil. Nicht automatisch
  verwechseln oder ausführen.

**Ergebnis:** Eine isolierte Probe mit einer leeren SQLite-`:memory:`-Datenbank,
`ScriptDirectory` und Alembic-`Operations` scheiterte tatsächlich bei
`9c3a1b2d4e5f` mit `no such table: invoice_item`. Die ermittelte Reihenfolge
beginnt mit `dd1561c497a7 → ea2f629c8597 → 03b172b144dd → 201e783c2508 →
9c3a1b2d4e5f`; der tabellenerzeugende Geschwisterzweig war zu diesem Zeitpunkt
noch nicht ausgeführt. Die Probe führte Revisionsoperationen direkt aus, nicht
den vollständigen Flask-/Installer-Start. Sie stoppte am ersten Fehler und
belegt daher nicht das Verhalten späterer Revisionen. Weitere Voraussetzungen
müssen nach Behebung dieses Problems separat isoliert geprüft werden. Keine
bestehende Datenbank hierfür verwenden.

## 6. Upgrade-Tests und Qualitätsregel

| Vorhandene Prüfung | Beleg und Grenze |
|---|---|
| Revisions- und Schema-Contract | [`test_upgrade_schema_contract.py`](../tests/test_upgrade_schema_contract.py): ein Head, dedizierte Testdatei je neuer Revision nach Baseline, gefrorene Vorgänger-Schemata, Alembic-Upgrade ohne Startup-Hilfen und Modellvergleich. Vergleich erfasst u. a. Tabellen, Spalten, Indizes, Typen und Server-Defaults; nicht sämtliche CHECK-Constraints, Trigger oder fachliche Daten. Die Dateiprüfung beweist nicht die Qualität eines Tests. |
| N−1/N−2 als **Revisionen** | SQL-Snapshots für `20261204_aircraft_payload` und `20261203_special_status_active_only`, zusätzlich Head `20261205_legacy_archive_payload`. Sie wurden synthetisch aus dem aktuellen Modell erzeugt und heruntergestuft; sie sind keine originalen veröffentlichten Datenbanken. Eine Migration hat ein leeres Downgrade. N−1/N−2 **Produktversionen** und echte Release-Sprungpfade sind damit nicht belegt. |
| Backup, Rollback, WAL, sourceless | [`test_migrations_sourceless.py`](../tests/test_migrations_sourceless.py) prüft unter anderem injizierte Fehler bei Alembic und Legacy-Hilfen, Sicherungsinhalt, WAL und `.pyc`-Migrationen. Seine als frisch bezeichnete App nutzt aber bereits `create_all()`/Stamp; sie ist kein Leer-zu-Head-Beweis. |
| Fachliche Migration | [`test_pricing_special_status_migration.py`](../tests/test_pricing_special_status_migration.py) testet gezielt Archiv-/Aktivstatus auf synthetischen Tabellen. [`test_upgrade_review.py`](../tests/test_upgrade_review.py) prüft unter anderem Bericht, Kunden-Sonderstatus und Warnungen. |
| Installer | [`test_installer_build_integration.py`](../tests/test_installer_build_integration.py) testet Build-Szenarien mit Voraussetzungen und überspringt andernfalls; ein durchgängiger Test echter Installation, Erststart und mehrerer alter Release-Datenbanken ist damit nicht belegt. |

Der Workflow [`Database upgrade checks`](../.github/workflows/database-upgrades.yml)
startet bei Push und Pull Request die Contract-, Revisionsfall- und
Sourceless-Tests. Ob er als **erforderlicher** Branch-Schutz konfiguriert ist,
ist aus der Workflow-Datei nicht ersichtlich. Die Regel „jede DB-wirksame
Modelländerung mit Migration“ braucht zusätzlich:

1. CI als erforderlichen Statuscheck und Review-Pflicht für Schema- und
   fachliche Datenänderungen.
2. Upgrade eingefrorener, tatsächlich veröffentlichter N−1-/N−2-Schemata
   ausschließlich über Alembic, dann Modellvergleich einschließlich
   aussagekräftiger Constraints/Indizes; separate Prüfung von Triggern,
   SQLite-Besonderheiten und Datenmigrationen.
3. Je Revision ausführbare Tests mit Vorher-/Nachher-Daten und Fehlerszenarien;
   Dateinamen oder ein Schema-Diff allein beweisen fachliche Korrektheit nicht.
4. Einen CI-Test **leere SQLite-Datenbank → alle erforderlichen Alembic-
   Revisionen → Head**, ohne `create_all()`, Stamp auf Head oder
   Startup-Reparaturen.
5. Einen separaten Installer-/Erststarttest mit Release-Artefakt, Backup,
   Wiederanlauf und Fehler-/Rollbackfall in vollständig isolierter Umgebung.

## 7. Roadmap ohne sofortige Umstellung

| Phase | Vorgehen | Abschlusskriterium |
|---|---|---|
| 1: Dokumentieren und absichern | Dieses Inventar pflegen; CI-Schutz konfigurieren; isolierte Leer-DB-Probe und echte synthetische Release-Fixtures vorbereiten; Backup-/Rollback- und Installergrenzen dokumentieren. | Risiken und unterstützte Ausgangsstände sind belegt; keine bestehenden Datenbanken für Experimente. |
| 2: Neue Änderungen über Alembic | Neue Schema- und relevante Datenänderungen nur als Revision mit gezieltem Test; keine neuen Startup-Reparaturen. Für Sonderstatus, Payload, Preise und Archivdaten explizite Erhaltungstests. | Review und erforderliche CI verhindern unbelegte neue Änderungen. |
| 3: Startup-Hilfen reduzieren | Für jede der 23 Hilfen Voraussetzungen, DDL, Datenupdates und vorhandene Revisionen zuordnen. Fehlende Änderungen in neue, versionierte Revisionen überführen; fachliche Updates separat bewerten. Erst nach Vergleich und Tests jede Hilfe einzeln außer Betrieb nehmen. | Relevante Altstände erreichen denselben fachlich geprüften Zustand ohne den betreffenden Helper; Fehler führen zum Rollback. |
| 4: `create_all()` ersetzen | Historische Kette reparieren **oder** vor dem ersten Release eine unveränderliche neue Baseline beschließen. Für bewahrte Entwicklungsdaten einen explizit geprüften, gesicherten Übergang entwerfen; niemals allein wegen ähnlicher Tabellen blind stempeln. Neuinstallation sowie Arbeits- und Analyse-DB-Pfade einzeln auf Alembic umstellen. | Leer → Head und alle unterstützten Ausgangsstände bestehen ohne `create_all()` und ohne künstliches Head-Stamping; Daten und Revision sind korrekt. |
| 5: Migration First | Runtime-Selbstheilung erst nach Nachweis entfernen; Versionsprüfung, konsistentes Backup, transaktionales Upgrade und klare Fehlerausgabe beibehalten; Release-Artefakt und Sprung-Upgrades prüfen. | Reproduzierbare Release-Tests einschließlich N−1/N−2, mehrerer übersprungener Versionen, Restore und Installer-Erststart sind grün. |

**Entscheidung vor Phase 4:** Ob historische Revisionen repariert oder durch
eine neue Ausgangsrevision ersetzt werden, ist noch offen. Das hängt davon ab,
welche Entwicklungsstände tatsächlich erhalten werden müssen. Änderungen an
veröffentlichten Revisionen wären nach einer Auslieferung besonders riskant;
ein neuer Übergang muss vorhandene Daten und Revisionsstände ausdrücklich
prüfen, statt ihre Herkunft zu unterstellen.

## 8. Benutzerfreundliche Upgrade-Strategie

### 8.1 Ist-Zustand

| Bereich | Bereits vorhanden | Abweichung vom Zielbild |
|---|---|---|
| Erkennung | [`database_candidates`](../app/helpers/upgrade_review.py#L24) sucht bekannte Projekt-, Runtime-, ProgramData- und Standard-Installationspfade sowie einen ausdrücklich konfigurierten Pfad. | Unbekannte frühere Installationsorte und andere Dateinamen werden nicht vollständig gefunden. Ein Such- oder Zugriffsfehler darf nicht als „keine Datenbank“ ausgegeben werden. |
| Ein Fund | Ohne abweichenden konfigurierten Zielpfad wählt die Anwendung einen einzelnen Fund automatisch. | Ist ein expliziter Zielpfad gesetzt, aber nicht vorhanden, verlangt der aktuelle Code selbst bei einem gefundenen anderen Kandidaten eine Auswahl. |
| Mehrere Funde | [`manifest_launcher.py`](../manifest_launcher.py#L410) zeigt unter Windows native Meldungsdialoge mit Pfaden und Klassifikation; die Auswahl verlangt keine Konsoleneingabe. | Die Ja/Nein/Abbrechen-Folge ist keine gemeinsame Liste mit direkter Auswahl. Der Dialog erscheint vor dem Webstart; bei nicht verfügbarem Windows-Dialog wird abgebrochen. Direkte `create_app()`-Aufrufer erhalten die Ausnahme. |
| Kein Fund | Ein Zielpfad wird zurückgegeben; `create_app()` legt derzeit automatisch Schema und Seed an. Der Seed enthält auch Beispiele für Flugzeuge und Flugplätze. | Es erscheint kein Dialog zum Laden einer anderen Datenbank oder zur bewussten Neuerstellung; ein unentdeckter Altbestand kann dadurch übersehen werden. |
| Backup und Migration | Für bestehende Datenbanken erstellt der gesicherte Startpfad ein SQLite-Backup und führt Änderungen vor dem Commit transaktional aus. | Der Bericht wird erst nach dem Commit geschrieben. Ein Berichtfehler kann daher einen Startfehler verursachen, obwohl die Migration bereits übernommen ist; dies muss die Oberfläche korrekt unterscheiden. |
| Fehler und Hinweise | Der Launcher protokolliert Fehler und zeigt bei Startfehlern bzw. Plausibilitätswarnungen native Windows-Meldungen. | Fehler vor dem allgemeinen App-Start-`try`, fehlende Dialogfähigkeit oder Dialogfehler sind nicht durchgängig sichtbar. Der bestehende Dialog ist nicht die gewünschte Anwendungsoberfläche. |
| Vorhandene Web-Komponenten | [`admin/database.html`](../app/templates/admin/database.html) enthält Backup- und Datei-Upload-Formulare. | Die DB-Admin-Seite gehört zur normalen App und setzt deren erfolgreichen Start voraus. Der bestehende Import ersetzt die aktive Datei unmittelbar; er ist kein datenbankunabhängiger, transaktionaler Upgrade-Assistent. |

Der normale [Waitress-Start](../manifest_launcher.py#L495) erfolgt erst
**nach** `create_app()`. Eine Fehlermeldung ausschließlich als Flask-Seite kann
deshalb heute nicht erscheinen, wenn Datenbankwahl oder Migration davor
scheitern. Die vorhandenen Meldungen sind bereits teilweise GUI-Meldungen,
nicht ausschließlich Konsolenausgaben.

### 8.2 Empfohlener Ablauf: lokaler Einrichtungsmodus vor der normalen App

Ein kleiner, eigenständiger Bootstrap-Webmodus startet ohne Kundendatenbank
und ohne die datenbankabhängigen Blueprints oder eine vollständige
`create_app()`-Initialisierung. Er stellt nur Einrichtung, Status und Fehler
bereit. Nach erfolgreicher Prüfung und Migration wird die reguläre Anwendung
initialisiert; erst dann werden deren Routen und Daten freigegeben.

1. **Installation einordnen und Pfade prüfen.** Bekannte Orte lesen, Funde
   eindeutig identifizieren und weder eine Datei neu anlegen noch verändern.
   Suchfehler und fehlende Berechtigung als Fehler zeigen, nicht als leere
   Trefferliste interpretieren.
2. **Genau ein Fund:** Datei erneut validieren, konsistentes Backup neben der
   gewählten Datenbank anlegen und prüfen, in einer geschützten Transaktion
   migrieren. Nach erfolgreichem Abschluss normal starten; kein Dialog zur
   Auswahl. Ein Status „Datenbank wird aktualisiert …“ kann ohne Eingabe
   angezeigt werden.
3. **Mehrere Funde:** Bootstrap-Seite mit allen gefundenen Pfaden und, soweit
   sicher lesbar, Revision und Prüfhinweisen anzeigen. Auswahl oder Abbruch
   anbieten, keine automatische Bevorzugung. Die gewählte Datei vor Verwendung
   erneut prüfen; eine ersetzte, verschwundene oder nicht lesbare Datei führt
   zu einer verständlichen Fehlermeldung statt einer stillen Ersatzwahl.
4. **Kein Fund bei bestehender oder nicht sicher einzuordnender Installation:**
   „Keine vorhandene Datenbank gefunden“ mit **Vorhandene Datenbank laden**
   und **Neue Datenbank erstellen** anzeigen. Nichts automatisch anlegen oder
   überschreiben. Neuerstellung nur nach ausdrücklicher Bestätigung.
5. **Nach Auswahl oder Import:** gewählte Datei beziehungsweise sichere
   Arbeitskopie prüfen, vor der ersten Änderung sichern, migrieren und erst
   danach die normale Anwendung starten. Bestehende Dateien und Sicherungen
   nicht ungefragt ersetzen oder löschen. Bei fachlichen Warnungen Details
   innerhalb der Anwendung zugänglich machen.

**Neuinstallation versus „Datenbank nicht gefunden“:** Beide Fälle ergeben
technisch zunächst null Treffer. Automatische Anlage mit den bisherigen
Flugzeug-/Flugplatz-Beispielen ist nur bei einer **verlässlich als Neuinstallation
erkannten** Installation sinnvoll. Dafür ist ein dauerhaftes, außerhalb der
Datenbank gespeichertes Installations-/Einrichtungsmerkmal denkbar, das bei
Upgrades nicht zurückgesetzt wird. Es ist erst dann ein belastbarer Nachweis,
wenn Erstellung, Erhalt bei Updates und Fehlerfälle getestet sind. Fehlt es,
ist es beschädigt oder ist die Herkunft unklar, gilt sicherheitshalber
Schritt 4. Allein „Datei nicht gefunden“ oder eine neue Installationskopie
beweist keine Neuinstallation. Wenn kein solcher Nachweis verfügbar ist,
erfordert die sichere Neuerstellung eine Bestätigung; beides zugleich lässt
sich aus einer leeren Trefferliste nicht automatisch garantieren.

Bei verlässlich bestätigter Neuinstallation können Schema und bisherige
Startdaten ohne Rückfrage angelegt und die normale Ersteinrichtung geöffnet
werden. Der bestehende Seed und seine fachlichen Inhalte sind gesondert zu
prüfen; dieser Architekturvorschlag verändert sie nicht.

### 8.3 Vorhandene Datenbank auswählen

Eine Browser-Dateiauswahl über `<input type="file">` übermittelt eine
**Dateikopie**, nicht den echten lokalen Pfad an den Server. Sie kann daher
nicht ohne Weiteres „diese Originaldatei am bisherigen Ort weiterverwenden“
umsetzen. Eine bloße `.db`-Auswahl kann zudem bei einer noch laufenden
SQLite-Datenbank die Daten aus einer separaten WAL-Datei nicht zuverlässig
mitnehmen. Die Oberfläche muss den Unterschied erklären und eine konsistente,
vollständige Quelle verlangen.

Empfehlung für die lokale Windows-Installation: Aus der Einrichtungsseite
heraus einen nativen Dateidialog des lokalen Anwendungsteils öffnen; der
Benutzer wählt die Originaldatei ohne Pfadeingabe. Bei diesem Verfahren wird
die Auswahl lokal und kontrolliert an den Bootstrap übergeben. Ein
Browser-Upload kann ergänzend als **Import einer Kopie** angeboten werden:
zunächst in ein begrenztes temporäres Staging schreiben, SQLite-Integrität und
Revision prüfen, Herkunft und Ziel anzeigen, Datenbanksicherung erstellen und
erst nach erfolgreichem Upgrade eine konfliktfreie Zieldatei übernehmen.
Originaldatei und bereits vorhandene Zieldateien niemals still überschreiben.
Ein Upload der einzelnen Datei kann eine aktive WAL nicht zuverlässig
erkennen. Deshalb nur einen ausdrücklich als konsistente SQLite-Sicherung
erstellten Export annehmen; Integritätsprüfung allein beweist nicht, dass
keine jüngeren WAL-Daten fehlen. Bei bekannter aktiver WAL oder unklarer
Konsistenz den Vorgang abbrechen und zu einem vollständigen Export anleiten.

Ein nativer Dialog öffnet sich auf dem **Serverrechner**, nicht auf einem
entfernten Browsergerät. Daher nur für die lokale Bedienung anbieten; bei
Fernzugriff höchstens den gesicherten Import einer Kopie mit klarer
Kennzeichnung ermöglichen. Ein beliebiger vom Browser eingereichter Pfad darf
nicht als vertrauenswürdige Dateiauswahl dienen.

### 8.4 Sicherheit, Fehler und Wiederanlauf

- Bootstrap zunächst nur an `127.0.0.1` binden; der reguläre Server lauscht
  heute auf `0.0.0.0`. Ein kurzlebiger lokaler Zugangsnachweis und
  Host-/Origin-/CSRF-Schutz sind zusätzlich nötig, da Loopback allein keine
  ausreichende Autorisierung garantiert. Auswahl, Import und Neuerstellung
  müssen gegen fremde Webseiten und unberechtigte Clients geschützt sein.
  Vorhandene Zugriffs- und Lizenzregeln dürfen nicht umgangen werden.
- Für Kandidaten nur kurzlebige, serverseitig zugeordnete Auswahlkennungen
  annehmen, keine frei übermittelten Serverpfade. Pfad, Dateidentität und
  Berechtigungen unmittelbar vor der Migration erneut validieren. Die
  Uploadgröße begrenzen, temporäre Dateien geschützt speichern und Fehler
  sichtbar melden.
- Pro Datenbank bzw. Installationslauf einen exklusiven Upgrade-Ablauf
  sicherstellen; parallele Starts, offene Verbindungen und SQLite-Sperren
  berücksichtigen. Backup per SQLite-Backup-API einschließlich WAL, Prüfung
  der Sicherung, gemeinsame Transaktion und Rollback beibehalten. Bei
  fehlgeschlagenem Backup keine Migration beginnen.
- Fehlermeldungen nach tatsächlichem Zustand formulieren: „Sicherung erstellt“
  nur nach erfolgreicher Sicherung; bei Backupfehler ausdrücklich „keine
  Sicherung erstellt“. Vor Commit: Start verhindern und Rollback melden.
  Nach Commit, etwa bei Berichtfehler: nicht fälschlich behaupten, die
  Datenbank sei unverändert. Technische Details und Protokollpfad für Support
  anzeigen, keine Befehle verlangen.
- Auswahl und Neuinstallation müssen unterbrochen und nach einem Neustart
  sicher fortgesetzt werden können. Eine gespeicherte Auswahl darf neue
  Mehrfachfunde nicht unbesehen übergehen. Keine regulären Datenbankrouten
  freischalten, solange Auswahl oder Migration nicht erfolgreich beendet sind.
- Der Übergang vom Bootstrap zum regulären Waitress-Server benötigt einen
  sauberen Lebenszyklus und eine eindeutige Readiness-Prüfung. Das vorhandene
  bloße Prüfen, ob Port 5000 belegt ist, beweist nicht, dass die eigene App
  bereit ist. Portkonflikte und nicht erreichbarer Browser müssen sichtbar
  behandelt werden. Kann der Bootstrap selbst nicht starten, ist ein
  verständlicher nativer Anwendungsfehler als Fallback nötig; eine Webseite
  kann sich in diesem Fall nicht selbst anzeigen.

### 8.5 Alternativen und Auswirkungen

| Ansatz | Vorteile | Nachteile |
|---|---|---|
| **Empfohlen: lokale Bootstrap-Webseite** | Einheitliche Oberfläche für Auswahl, Fortschritt, Fehler und Hinweise; keine Konsole und kein regulärer DB-Start nötig. | Erfordert getrennten Startzustand, sicheren lokalen Zugriff, geregelten Übergang und gegebenenfalls nativen Dateidialog. |
| Nur native Windows-Dialoge | Vor dem Webserver nutzbar; kleinerer erster Schritt und etablierte Windows-Dateiauswahl. | Erfüllt den Wunsch nach einer Oberfläche innerhalb der Anwendung nur eingeschränkt; auf Windows-Desktop-Sitzung angewiesen und bei Fernzugriff schwierig. |
| Nur bisherige DB-Admin-Seite | Bereits vorhandenes Design und Upload-Feld. | Nicht nutzbar, wenn die App wegen fehlender oder fehlerhafter DB noch gar nicht startet; aktueller Import ersetzt Dateien unmittelbar. Als Bootstrap unverändert ungeeignet. |

**Installer:** Der Build verändert keine Kundendatenbank. Ein künftiger
Installer kann das Installationsmerkmal zuverlässig verwalten, darf es beim
Upgrade aber nicht als Neuinstallation zurücksetzen. Paketierung muss
Bootstrap-Dateien, Ressourcen und gegebenenfalls den Dateidialog enthalten.
Der aktuelle [`start_manifest_prod.vbs`](../start_manifest_prod.vbs) startet
normalerweise unsichtbar, kann bei fehlender Einrichtung aber auf ein
sichtbares Batch-/Konsolenfenster zurückfallen; für das Zielbild muss auch
dieser Einrichtungs- und Fehlerpfad bewertet werden. Der
[`Installer bauen.bat`](<../tools/Installer bauen.bat>) ist dagegen ein
Entwickler-Buildwerkzeug, kein Kundendialog.

**Waitress und Entwicklung:** Die normale App bleibt bis zur erfolgreichen
Migration gesperrt; Bootstrap und regulärer Server müssen Port, Neustart und
Bereitschaft eindeutig koordinieren. [`run.py`](../run.py) nutzt derzeit
ausdrücklich die Projektdatenbank. Der separate Launcher-Entwicklungsstart und
der gehärtete Produktionsstart müssen beim späteren Umbau getrennt getestet
werden; eine Entwicklungsausnahme darf die produktive Mehrfachauswahl nicht
abschwächen.

### 8.6 Umsetzung in späteren Schritten

1. Installationszustände und das Verhalten bei fehlendem/defektem Merkmal
   festlegen; vorhandene Startpfade und Autorisierung vollständig erfassen.
2. Datenbankunabhängigen Bootstrap und Auswahlzustände isoliert hinzufügen;
   zuerst ohne Änderung an der Migration. Keine bestehende Datenbank anfassen,
   bevor ein Fund beziehungsweise eine explizite Auswahl feststeht.
3. Bestehenden gesicherten Migrationspfad über eine klar definierte
   Schnittstelle anschließen, Fehlerzustände und Ergebnis **vor/nach Commit**
   unterscheiden; Dateiauswahl und optionalen Import gesondert absichern.
4. Normale App erst nach Erfolg starten, Benutzerhinweise innerhalb der App
   verfügbar machen und Installer-/Launcher-Paketierung ergänzen.
5. Isoliert testen: bestätigte Neuinstallation, unbekannter Zustand ohne DB,
   ein Fund, mehrere Funde, explizite abweichende Konfiguration, Auswahl und
   Abbruch, unlesbare/verschobene Dateien, Upload und WAL, fehlgeschlagenes
   Backup, Fehler vor und nach Commit, parallele Starts, Portkonflikt,
   Zugriffsschutz und Neustart. Zusätzlich ein echter Installer-Upgrade- und
   Erststarttest mit synthetischen Datenbanken und ohne Konsole.

Die aktuelle Architektur hat weiterhin die in Abschnitt 5 beschriebenen
Alembic-Basislücken. Eine benutzerfreundliche Oberfläche allein macht deren
Migration nicht zuverlässig; beide Themen sind getrennt zu validieren.
