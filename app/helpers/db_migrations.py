# C:\manifest_fallschirm\app\helpers\db_migrations.py
from __future__ import annotations

from contextlib import closing
from datetime import datetime
from pathlib import Path
import sqlite3
import tempfile

from flask import current_app
from alembic.migration import MigrationContext
from sqlalchemy import inspect, text
from sqlalchemy.exc import OperationalError
from app import db
from app.helpers.database_paths import backup_dir, resolve_data_dir, upgrade_report_path


_B3_REVISION = "20261223_b3_load_pricing_fk"
_B3_PREDECESSOR = "20261223_a2_4_4_label_cleanup"


def _get_b3_upgrade_module(scripts, source_versions):
    """Liefert das B3-Modul nur fuer einen eindeutigen ausstehenden Upgrade-Pfad."""
    heads = set(scripts.get_heads())
    if _B3_REVISION not in heads:
        return None
    if len(source_versions) != 1:
        raise RuntimeError("B3-Upgrade erfordert genau einen Alembic-Ausgangsstand.")

    source = source_versions[0]
    pending = [
        revision.revision
        for revision in scripts.iterate_revisions(
            (_B3_REVISION,), (source,)
        )
    ]
    if not pending:
        if source == _B3_REVISION and heads == {_B3_REVISION}:
            return None
        raise RuntimeError("B3-Revisionsgraph ist fuer den Ausgangsstand nicht eindeutig.")
    if heads != {_B3_REVISION}:
        raise RuntimeError("B3-Upgrade mit weiteren Heads wird kontrolliert abgelehnt.")
    if source == _B3_PREDECESSOR:
        if pending != [_B3_REVISION]:
            raise RuntimeError("Unerwarteter Upgrade-Pfad zum B3-Vorgänger.")
    elif len(pending) < 2 or pending[1] != _B3_PREDECESSOR:
        raise RuntimeError("B3-Vorgänger fehlt im ausstehenden Upgrade-Pfad.")

    module = scripts.get_revision(_B3_REVISION).module
    if module.down_revision != _B3_PREDECESSOR:
        raise RuntimeError("B3-Vorgänger entspricht nicht dem freigegebenen Revisionsgraph.")
    if not callable(getattr(module, "is_known_legacy_startup", None)) or not callable(
        getattr(module, "run_dedicated_upgrade", None)
    ):
        raise RuntimeError("B3-Validierung oder dedizierter Runner fehlt.")
    return module


def run_safe_startup_migrations(db_path: str, migrations_dir: str, *,
                                auto_upgrade: bool, auto_create: bool) -> None:
    """Run startup changes; a pending B3 upgrade uses two atomic phases."""
    from alembic import command
    from alembic.script import ScriptDirectory
    from flask_migrate import Migrate
    from app.helpers.migration_notice import queue_migration_notice
    from app.version import APP_VERSION

    backup_path = None
    committed = False
    phase_a_committed = False
    b3_committed = False
    b3_module = None
    try:
        db.session.execute(text("BEGIN IMMEDIATE"))
        connection = db.session.connection()
        source_versions = MigrationContext.configure(connection).get_current_heads()
        applied = []
        driver_connection = connection.connection.driver_connection
        data_changes_before = connection.exec_driver_sql(
            "SELECT total_changes()"
        ).scalar_one()
        schema_before = tuple(connection.exec_driver_sql(
            "SELECT type, name, tbl_name, sql FROM sqlite_master "
            "WHERE type IN ('table', 'index', 'trigger', 'view') ORDER BY type, name"
        ).all())
        if "migrate" not in current_app.extensions:
            Migrate(current_app, db)
        config = current_app.extensions["migrate"].migrate.get_config(migrations_dir)
        scripts = ScriptDirectory.from_config(config)
        required_versions = set(scripts.get_heads())
        if auto_upgrade:
            b3_module = _get_b3_upgrade_module(scripts, source_versions)
        if not auto_upgrade and set(source_versions) != required_versions:
            raise RuntimeError(
                "Datenbankversion entspricht nicht der Anwendung; "
                "das automatische Upgrade ist deaktiviert."
            )

        data_dir = resolve_data_dir(db_path, current_app.config.get("DATA_DIR"))
        startup_backup_dir = backup_dir(data_dir)
        startup_backup_dir.mkdir(parents=True, exist_ok=True)
        name = f"{Path(db_path).stem}_{datetime.now():%Y%m%d_%H%M%S_%f}.db"
        candidate = startup_backup_dir / name
        with candidate.open("xb"):
            pass
        backup_path = candidate
        try:
            with closing(sqlite3.connect(db_path)) as source, closing(sqlite3.connect(str(backup_path))) as target:
                source.backup(target)
                result = target.execute("PRAGMA quick_check").fetchone()
                if result != ("ok",):
                    raise RuntimeError(f"Sicherungsprüfung fehlgeschlagen: {result}")
        except Exception:
            backup_path.unlink(missing_ok=True)
            backup_path = None
            raise

        def record_migration(ctx, step, heads, run_args):
            applied.extend(revision.revision for revision in step.up_revisions)

        def run_schema_startup(*, b3_deferred=False):
            run_startup_migrations(b3_deferred=b3_deferred)
            if auto_create:
                db.metadata.create_all(bind=connection)
            if auto_upgrade:
                inspector = inspect(connection)
                table_names = set(inspector.get_table_names())
                missing = []
                for table in db.metadata.sorted_tables:
                    if table.name not in table_names:
                        missing.append(table.name)
                        continue
                    columns = {column["name"] for column in inspector.get_columns(table.name)}
                    missing.extend(
                        f"{table.name}.{column.name}"
                        for column in table.columns
                        if column.name not in columns
                    )
                if missing:
                    raise RuntimeError("Unvollständiges Datenbankschema: " + ", ".join(missing))

        if b3_module is not None:
            # Phase A: alle normalen Revisionen bis unmittelbar vor B3. Diese
            # Transaktion wird vor der dedizierten B3-Verbindung abgeschlossen.
            config.attributes["connection"] = connection
            config.attributes["on_version_apply"] = record_migration
            if set(source_versions) != {_B3_PREDECESSOR}:
                command.upgrade(config, _B3_PREDECESSOR)
            phase_a_versions = MigrationContext.configure(connection).get_current_heads()
            if set(phase_a_versions) != {_B3_PREDECESSOR}:
                raise RuntimeError(
                    f"B3-Phase A bei {phase_a_versions} statt {_B3_PREDECESSOR}."
                )
            if not b3_module.is_known_legacy_startup(driver_connection):
                raise RuntimeError("B3-Phase A: freigegebenes Legacy-Schema nicht bestätigt.")
            run_schema_startup(b3_deferred=True)
            db.session.commit()
            phase_a_committed = True
            db.session.remove()
            db.engine.dispose()

            # Phase B: ausschließlich der vorhandene Runner auf einer frischen
            # Verbindung. Er besitzt eigenen IMMEDIATE-/Rollback-/FK-Schutz.
            config.attributes.pop("connection", None)
            dedicated_connection = db.engine.connect()
            try:
                b3_module.run_dedicated_upgrade(
                    config, dedicated_connection, db_path
                )
                if _B3_REVISION not in applied:
                    applied.append(_B3_REVISION)
                b3_committed = True
            finally:
                dedicated_connection.close()
            connection = db.session.connection()
            driver_connection = connection.connection.driver_connection
        else:
            if auto_upgrade:
                config.attributes["connection"] = connection
                config.attributes["on_version_apply"] = record_migration
                command.upgrade(config, "heads")
            run_schema_startup()

        target_versions = MigrationContext.configure(connection).get_current_heads()
        if b3_module is not None:
            # total_changes() ist verbindungsbezogen und nach dem bewussten
            # Verbindungswechsel nicht mit dem Ausgangswert vergleichbar.
            data_changed = bool(applied)
        else:
            data_changed = connection.exec_driver_sql(
                "SELECT total_changes()"
            ).scalar_one() > data_changes_before
        schema_after = tuple(connection.exec_driver_sql(
            "SELECT type, name, tbl_name, sql FROM sqlite_master "
            "WHERE type IN ('table', 'index', 'trigger', 'view') ORDER BY type, name"
        ).all())
        schema_changed = schema_after != schema_before
        if set(target_versions) != required_versions:
            raise RuntimeError(
                f"Unerwartete Datenbankversion nach dem Upgrade: {target_versions}; "
                f"erwartet: {sorted(required_versions)}"
            )
        from app.helpers.upgrade_review import review_database

        classification, warnings, statuses, prices = review_database(
            connection.connection.driver_connection
        )
        if not auto_upgrade:
            classification = "Manuelle Prüfung erforderlich"
            warnings.insert(0, "Automatisches Alembic-Upgrade ist deaktiviert")
        report = [
            "MANIFeST OU - Upgrade-Protokoll",
            f"Zeitpunkt: {datetime.now():%Y-%m-%d %H:%M:%S}",
            f"Datenbank: {Path(db_path).resolve()}",
            f"Ursprungsversion: {', '.join(source_versions) or 'unversioniert'}",
            f"Zielversion: {', '.join(target_versions) or 'unversioniert'}",
            f"Sicherung: {backup_path}",
            f"Freigabeklassifikation: {classification}",
            "Die Plausibilitätsprüfung ist nicht vollständig und ersetzt keine fachliche Prüfung.",
        ]
        if b3_module is not None:
            report.append(
                "Transaktionsphasen: Phase A (Alembic bis B3-Vorgänger) und "
                "Phase B (dedizierter B3-Runner) wurden getrennt committed; "
                "keine gemeinsame Gesamttransaktion."
            )
        for heading, items in (
            ("Ausgeführte Migrationen", applied),
            ("Warnungen", warnings),
            ("Erkannte Sonderstatus", statuses),
            ("Erkannte Sonderpreisregeln", prices),
        ):
            report.append(f"\n{heading}:")
            if items:
                report.extend(f"- {item}" for item in items)
            else:
                report.append("- keine")
        report.append("\nStartup-SQL-Prüfungen wurden ausgeführt.")
        report_path = upgrade_report_path(data_dir)
        migration_event = None
        queued_migration_event_id = None
        if applied or data_changed or schema_changed:
            try:
                migration_event = queue_migration_notice(
                    current_app.config["RUNTIME_HOME_ROOT"],
                    db_path,
                    source_versions=source_versions,
                    target_versions=target_versions,
                    applied_revisions=applied,
                    app_version=APP_VERSION,
                    report_path=str(report_path),
                )
                queued_migration_event_id = migration_event["event_id"]
            except (OSError, ValueError) as exc:
                current_app.logger.exception(
                    "Migration wurde übernommen, aber der einmalige Hinweisstatus konnte nicht gespeichert werden"
                )
                raise RuntimeError(
                    "Die Migration wurde übernommen, aber der Migrationshinweis konnte nicht "
                    f"zuverlässig gespeichert werden: {exc}"
                ) from exc
        try:
            db.session.commit()
            committed = True
        except Exception:
            db.session.rollback()
            if queued_migration_event_id:
                from app.helpers.migration_notice import remove_pending_migration_notice

                remove_pending_migration_notice(
                    current_app.config["RUNTIME_HOME_ROOT"], db_path, queued_migration_event_id
                )
            raise
        temporary_path = None
        try:
            previous = report_path.read_text(encoding="utf-8") if report_path.exists() else ""
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=report_path.parent,
                prefix=".upgrade_report_", suffix=".tmp", delete=False,
            ) as output:
                temporary_path = Path(output.name)
                if previous:
                    output.write(previous.rstrip() + "\n\n---\n\n")
                output.write("\n".join(report) + "\n")
            temporary_path.replace(report_path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
        current_app.config["DATABASE_UPGRADE_CLASSIFICATION"] = classification
        current_app.config["DATABASE_UPGRADE_WARNINGS"] = warnings
        current_app.config["DATABASE_UPGRADE_REPORT"] = str(report_path)
        current_app.config["DATABASE_MIGRATION_EVENT"] = migration_event
        if warnings:
            current_app.logger.warning("Datenbankprüfung: %s Hinweise; Bericht: %s", len(warnings), report_path)
        current_app.logger.info("Datenbankmigration abgeschlossen; Sicherung: %s", backup_path)
    except Exception as exc:
        if not committed:
            db.session.rollback()
        if b3_module is not None and phase_a_committed and not b3_committed:
            outcome = (
                "Upgrade-Phase A ist committed (Zwischenstand "
                f"{_B3_PREDECESSOR}); Phase B wurde nicht erfolgreich abgeschlossen. "
                "Der nächste Start prüft den Bestand und setzt gegebenenfalls fort."
            )
        elif committed or b3_committed:
            outcome = (
                "Die Migration wurde bereits übernommen; der Upgrade-Abschluss "
                "oder -Bericht konnte nicht erstellt werden."
            )
        else:
            outcome = (
                "Datenbankmigration fehlgeschlagen; die aktive Phase wurde "
                "zurückgerollt und der Start abgebrochen."
            )
        raise RuntimeError(
            f"{outcome} Sicherung: {backup_path or 'nicht erstellt'}. Ursache: {exc}"
        ) from exc


def _table_exists(table_name: str) -> bool:
    """
    SQLite: Prüft, ob eine Tabelle existiert.
    """
    result = db.session.execute(
        text(
            """
            SELECT name
            FROM sqlite_master
            WHERE type='table' AND name=:table_name
            """
        ),
        {"table_name": table_name},
    ).fetchone()

    return result is not None


def _column_exists(table_name: str, column_name: str) -> bool:
    """
    SQLite: Prüft über PRAGMA table_info, ob eine Spalte existiert.
    """
    rows = db.session.execute(
        text(f"PRAGMA table_info({table_name})")
    ).fetchall()

    for r in rows:
        # PRAGMA table_info liefert: cid, name, type, notnull, dflt_value, pk
        if len(r) >= 2 and str(r[1]).lower() == column_name.lower():
            return True
    return False


def _has_load_pricing_model_fk() -> bool:
    """Prüft den physischen FK, nicht nur die Modelldeklaration."""
    rows = db.session.execute(text("PRAGMA foreign_key_list(load)")).fetchall()
    return any(
        len(row) >= 5
        and str(row[2]).lower() == "billing_price_period"
        and str(row[3]).lower() == "pricing_model_id"
        and str(row[4]).lower() == "id"
        for row in rows
    )


def ensure_load_pricing_model_id_column() -> None:
    """Ergänzt die Matrixspalte nur mit nachweisbar korrektem FK.

    SQLite kann beim Hinzufügen einer nullable Spalte einen FK inline
    anlegen. Für eine bereits vorhandene Spalte ohne FK ist dagegen ein
    Tabellenneuaufbau erforderlich. Dieser gehört ausschließlich zu B3;
    der Altbestand wird hier nicht still als repariert ausgegeben.
    """
    if not _table_exists("load"):
        return

    if not _column_exists("load", "pricing_model_id"):
        if not _table_exists("billing_price_period"):
            raise RuntimeError(
                "load.pricing_model_id kann nicht mit FK ergänzt werden: "
                "billing_price_period fehlt. B3-Migration erforderlich."
            )
        db.session.execute(
            text(
                "ALTER TABLE load ADD COLUMN pricing_model_id INTEGER "
                "REFERENCES billing_price_period(id)"
            )
        )
        db.session.flush()

    if not _has_load_pricing_model_fk():
        raise RuntimeError(
            "load.pricing_model_id besitzt keinen FK auf "
            "billing_price_period.id. Der Altbestand wurde nicht verändert. "
            "B3 erfordert eine gesicherte Tabellenmigration mit "
            "Tabellenneuaufbau unter Erhalt aller IDs und Referenzen; "
            "ein alleiniger ALTER-TABLE-Aufruf ist dafür nicht zulässig."
        )

    db.session.execute(
        text(
            "CREATE INDEX IF NOT EXISTS "
            "ix_load_pricing_model_id ON load (pricing_model_id)"
        )
    )
    db.session.flush()


def ensure_person_partner_verein_column() -> None:
    """
    Fügt person.is_partner_verein hinzu (idempotent), falls nicht vorhanden.
    """
    if not _table_exists("person"):
        return

    if not _column_exists("person", "is_partner_verein"):
        db.session.execute(
            text("ALTER TABLE person ADD COLUMN is_partner_verein INTEGER NOT NULL DEFAULT 0")
        )
        db.session.flush()


def ensure_person_original_name_column() -> None:
    """
    Fügt person.original_name hinzu (idempotent), falls nicht vorhanden.
    """
    if not _table_exists("person"):
        return

    if not _column_exists("person", "original_name"):
        db.session.execute(
            text("ALTER TABLE person ADD COLUMN original_name VARCHAR(120)")
        )
        db.session.flush()


def ensure_person_tandemmaster_column() -> None:
    """
    Fuegt person.is_tandemmaster hinzu (idempotent), falls nicht vorhanden.
    """
    if not _table_exists("person"):
        return

    if not _column_exists("person", "is_tandemmaster"):
        db.session.execute(
            text("ALTER TABLE person ADD COLUMN is_tandemmaster INTEGER NOT NULL DEFAULT 0")
        )
        db.session.flush()


def ensure_person_tandem_kleinunternehmer_column() -> None:
    """
    Fuegt person.is_tandem_kleinunternehmer hinzu (idempotent), falls nicht vorhanden.
    """
    if not _table_exists("person"):
        return

    if not _column_exists("person", "is_tandem_kleinunternehmer"):
        db.session.execute(
            text("ALTER TABLE person ADD COLUMN is_tandem_kleinunternehmer INTEGER NOT NULL DEFAULT 0")
        )
        db.session.flush()


def ensure_person_video_kleinunternehmer_column() -> None:
    """
    Fuegt person.is_video_kleinunternehmer hinzu (idempotent), falls nicht vorhanden.
    """
    if not _table_exists("person"):
        return

    if not _column_exists("person", "is_video_kleinunternehmer"):
        db.session.execute(
            text("ALTER TABLE person ADD COLUMN is_video_kleinunternehmer INTEGER NOT NULL DEFAULT 0")
        )
        db.session.flush()


def ensure_person_aff_teacher_kleinunternehmer_column() -> None:
    """
    Fuegt person.is_aff_teacher_kleinunternehmer hinzu (idempotent), falls nicht vorhanden.
    """
    if not _table_exists("person"):
        return

    if not _column_exists("person", "is_aff_teacher_kleinunternehmer"):
        db.session.execute(
            text("ALTER TABLE person ADD COLUMN is_aff_teacher_kleinunternehmer INTEGER NOT NULL DEFAULT 0")
        )
        db.session.flush()


def ensure_person_student_column() -> None:
    """
    Fuegt person.is_student hinzu (idempotent), falls nicht vorhanden.
    """
    if not _table_exists("person"):
        return

    if not _column_exists("person", "is_student"):
        db.session.execute(
            text("ALTER TABLE person ADD COLUMN is_student INTEGER NOT NULL DEFAULT 0")
        )
        db.session.flush()


def ensure_partner_verein_status_and_prices() -> None:
    """
    Ergänzt Partner-Verein-Status und kopiert initial Preise/Orga-Regeln
    aus den Verein-Varianten (idempotent).
    """
    if not _table_exists("status_definitions"):
        return

    if not _column_exists("status_definitions", "vat_rate"):
        return

    # Aktive Statusdefinitionen ergänzen/angleichen
    db.session.execute(
        text(
            """
            INSERT INTO status_definitions (code, label, beschreibung, sort_order, vat_rate, valid_from, is_active)
            SELECT 'Partner-Verein',
                   'Partner-Verein',
                   'Partnerverein mit eigenem Status (Preis wie Verein, separat editierbar)',
                   15,
                   COALESCE(
                     (SELECT vat_rate FROM status_definitions WHERE code='Verein' AND is_active=1 ORDER BY valid_from DESC LIMIT 1),
                     0
                   ),
                   CURRENT_TIMESTAMP,
                   1
            WHERE NOT EXISTS (
                SELECT 1 FROM status_definitions WHERE code='Partner-Verein' AND is_active=1
            )
            """
        )
    )
    db.session.execute(
        text(
            """
            UPDATE status_definitions
               SET label = 'Partner-Verein',
                   sort_order = 15
             WHERE code = 'Partner-Verein'
               AND is_active = 1
               AND (label IS NOT 'Partner-Verein' OR sort_order IS NOT 15)
            """
        )
    )

    db.session.execute(
        text(
            """
            INSERT INTO status_definitions (code, label, beschreibung, sort_order, vat_rate, valid_from, is_active)
            SELECT 'Auffüller Partner-Verein',
                   'Auffüller eines Tandemloads - Partner Verein',
                   'Auffüllerstatus für Partnerverein (separat auswertbar)',
                   31,
                   COALESCE(
                     (SELECT vat_rate FROM status_definitions WHERE code='Auffüller Verein' AND is_active=1 ORDER BY valid_from DESC LIMIT 1),
                     (SELECT vat_rate FROM status_definitions WHERE code='Verein' AND is_active=1 ORDER BY valid_from DESC LIMIT 1),
                     0
                   ),
                   CURRENT_TIMESTAMP,
                   1
            WHERE NOT EXISTS (
                SELECT 1 FROM status_definitions WHERE code='Auffüller Partner-Verein' AND is_active=1
            )
            """
        )
    )
    db.session.execute(
        text(
            """
            UPDATE status_definitions
               SET label = 'Auffüller eines Tandemloads - Partner Verein',
                   sort_order = 31
             WHERE code = 'Auffüller Partner-Verein'
               AND is_active = 1
               AND (label IS NOT 'Auffüller eines Tandemloads - Partner Verein' OR sort_order IS NOT 31)
            """
        )
    )

    if _table_exists("billing_price"):
        if _column_exists("billing_price", "flugplatz_id"):
            db.session.execute(
                text(
                    """
                    INSERT INTO billing_price (flugplatz_id, period_id, status_code, height_m, price_eur)
                    SELECT b.flugplatz_id, b.period_id, 'Partner-Verein', b.height_m, b.price_eur
                      FROM billing_price b
                     WHERE b.status_code = 'Verein'
                       AND NOT EXISTS (
                           SELECT 1
                             FROM billing_price x
                            WHERE x.flugplatz_id = b.flugplatz_id
                              AND x.period_id = b.period_id
                              AND x.height_m = b.height_m
                              AND x.status_code = 'Partner-Verein'
                       )
                    """
                )
            )
            db.session.execute(
                text(
                    """
                    INSERT INTO billing_price (flugplatz_id, period_id, status_code, height_m, price_eur)
                    SELECT b.flugplatz_id, b.period_id, 'Auffüller Partner-Verein', b.height_m, b.price_eur
                      FROM billing_price b
                     WHERE b.status_code = 'Auffüller Verein'
                       AND NOT EXISTS (
                           SELECT 1
                             FROM billing_price x
                            WHERE x.flugplatz_id = b.flugplatz_id
                              AND x.period_id = b.period_id
                              AND x.height_m = b.height_m
                              AND x.status_code = 'Auffüller Partner-Verein'
                       )
                    """
                )
            )
        else:
            db.session.execute(
                text(
                    """
                    INSERT INTO billing_price (period_id, status_code, height_m, price_eur)
                    SELECT b.period_id, 'Partner-Verein', b.height_m, b.price_eur
                      FROM billing_price b
                     WHERE b.status_code = 'Verein'
                       AND NOT EXISTS (
                           SELECT 1
                             FROM billing_price x
                            WHERE x.period_id = b.period_id
                              AND x.height_m = b.height_m
                              AND x.status_code = 'Partner-Verein'
                       )
                    """
                )
            )
            db.session.execute(
                text(
                    """
                    INSERT INTO billing_price (period_id, status_code, height_m, price_eur)
                    SELECT b.period_id, 'Auffüller Partner-Verein', b.height_m, b.price_eur
                      FROM billing_price b
                     WHERE b.status_code = 'Auffüller Verein'
                       AND NOT EXISTS (
                           SELECT 1
                             FROM billing_price x
                            WHERE x.period_id = b.period_id
                              AND x.height_m = b.height_m
                              AND x.status_code = 'Auffüller Partner-Verein'
                       )
                    """
                )
            )

    if _table_exists("billing_orga_rule"):
        if _column_exists("billing_orga_rule", "flugplatz_id"):
            db.session.execute(
                text(
                    """
                    INSERT INTO billing_orga_rule (flugplatz_id, period_id, status_code, apply_orga)
                    SELECT r.flugplatz_id, r.period_id, 'Partner-Verein', r.apply_orga
                      FROM billing_orga_rule r
                     WHERE r.status_code = 'Verein'
                       AND NOT EXISTS (
                           SELECT 1
                             FROM billing_orga_rule x
                            WHERE x.flugplatz_id = r.flugplatz_id
                              AND x.period_id = r.period_id
                              AND x.status_code = 'Partner-Verein'
                       )
                    """
                )
            )
            db.session.execute(
                text(
                    """
                    INSERT INTO billing_orga_rule (flugplatz_id, period_id, status_code, apply_orga)
                    SELECT r.flugplatz_id, r.period_id, 'Auffüller Partner-Verein', r.apply_orga
                      FROM billing_orga_rule r
                     WHERE r.status_code = 'Auffüller Verein'
                       AND NOT EXISTS (
                           SELECT 1
                             FROM billing_orga_rule x
                            WHERE x.flugplatz_id = r.flugplatz_id
                              AND x.period_id = r.period_id
                              AND x.status_code = 'Auffüller Partner-Verein'
                       )
                    """
                )
            )
        else:
            db.session.execute(
                text(
                    """
                    INSERT INTO billing_orga_rule (period_id, status_code, apply_orga)
                    SELECT r.period_id, 'Partner-Verein', r.apply_orga
                      FROM billing_orga_rule r
                     WHERE r.status_code = 'Verein'
                       AND NOT EXISTS (
                           SELECT 1
                             FROM billing_orga_rule x
                            WHERE x.period_id = r.period_id
                              AND x.status_code = 'Partner-Verein'
                       )
                    """
                )
            )
            db.session.execute(
                text(
                    """
                    INSERT INTO billing_orga_rule (period_id, status_code, apply_orga)
                    SELECT r.period_id, 'Auffüller Partner-Verein', r.apply_orga
                      FROM billing_orga_rule r
                     WHERE r.status_code = 'Auffüller Verein'
                       AND NOT EXISTS (
                           SELECT 1
                             FROM billing_orga_rule x
                            WHERE x.period_id = r.period_id
                              AND x.status_code = 'Auffüller Partner-Verein'
                       )
                    """
                )
            )

    db.session.flush()


def ensure_billing_config_partner_canopy_rent_columns() -> None:
    """
    Fügt eigene Partner-Verein-Schirmmiete-Felder in billing_config hinzu
    und initialisiert sie aus den Vereinswerten (idempotent).
    """
    if not _table_exists("billing_config"):
        return

    changed = False

    if not _column_exists("billing_config", "canopy_rent_partner_member_eur"):
        db.session.execute(
            text(
                "ALTER TABLE billing_config "
                "ADD COLUMN canopy_rent_partner_member_eur NUMERIC(10,2) NOT NULL DEFAULT 15"
            )
        )
        changed = True

    if not _column_exists("billing_config", "canopy_rent_partner_member_max_count"):
        db.session.execute(
            text(
                "ALTER TABLE billing_config "
                "ADD COLUMN canopy_rent_partner_member_max_count INTEGER NOT NULL DEFAULT 3"
            )
        )
        changed = True

    if not _column_exists("billing_config", "canopy_rent_partner_member_vat_rate"):
        db.session.execute(
            text(
                "ALTER TABLE billing_config "
                "ADD COLUMN canopy_rent_partner_member_vat_rate NUMERIC(5,2) NOT NULL DEFAULT 7"
            )
        )
        changed = True

    if changed:
        if (
            _column_exists("billing_config", "canopy_rent_member_eur")
            and _column_exists("billing_config", "canopy_rent_member_max_count")
            and _column_exists("billing_config", "canopy_rent_member_vat_rate")
        ):
            db.session.execute(
                text(
                    """
                    UPDATE billing_config
                       SET canopy_rent_partner_member_eur = COALESCE(canopy_rent_member_eur, canopy_rent_partner_member_eur),
                           canopy_rent_partner_member_max_count = COALESCE(canopy_rent_member_max_count, canopy_rent_partner_member_max_count),
                           canopy_rent_partner_member_vat_rate = COALESCE(canopy_rent_member_vat_rate, canopy_rent_partner_member_vat_rate)
                     WHERE (canopy_rent_member_eur IS NOT NULL
                            AND canopy_rent_partner_member_eur IS NOT canopy_rent_member_eur)
                        OR (canopy_rent_member_max_count IS NOT NULL
                            AND canopy_rent_partner_member_max_count IS NOT canopy_rent_member_max_count)
                        OR (canopy_rent_member_vat_rate IS NOT NULL
                            AND canopy_rent_partner_member_vat_rate IS NOT canopy_rent_member_vat_rate)
                    """
                )
            )
        else:
            db.session.execute(
                text(
                    """
                    UPDATE billing_config
                       SET canopy_rent_partner_member_eur = COALESCE(canopy_rent_partner_member_eur, 15),
                           canopy_rent_partner_member_max_count = COALESCE(canopy_rent_partner_member_max_count, 3),
                           canopy_rent_partner_member_vat_rate = COALESCE(canopy_rent_partner_member_vat_rate, 7)
                     WHERE canopy_rent_partner_member_eur IS NULL
                        OR canopy_rent_partner_member_max_count IS NULL
                        OR canopy_rent_partner_member_vat_rate IS NULL
                    """
                )
            )
        db.session.flush()


def ensure_billing_config_waiver_text_columns() -> None:
    """
    Fuegt fehlende Waiver-Text-Spalten in billing_config hinzu (idempotent).
    """
    if not _table_exists("billing_config"):
        return

    changed = False

    if not _column_exists("billing_config", "waiver_text_skydiver"):
        db.session.execute(
            text("ALTER TABLE billing_config ADD COLUMN waiver_text_skydiver TEXT")
        )
        changed = True

    if not _column_exists("billing_config", "waiver_text_tandem"):
        db.session.execute(
            text("ALTER TABLE billing_config ADD COLUMN waiver_text_tandem TEXT")
        )
        changed = True

    if changed:
        db.session.flush()


def ensure_billing_config_manual_invoice_mail_text_column() -> None:
    """
    Fuegt den E-Mail-Text fuer manuelle Rechnungen in billing_config hinzu (idempotent).
    """
    if not _table_exists("billing_config"):
        return

    changed = False

    if not _column_exists("billing_config", "mail_body_template_manual"):
        db.session.execute(
            text("ALTER TABLE billing_config ADD COLUMN mail_body_template_manual TEXT")
        )
        changed = True

    db.session.execute(
        text(
            "UPDATE billing_config "
            "   SET mail_body_template_manual = COALESCE(NULLIF(TRIM(mail_body_template_manual), ''), :default_text) "
            " WHERE (mail_body_template_manual IS NULL OR TRIM(mail_body_template_manual) = '') "
            "AND mail_body_template_manual IS NOT :default_text"
        ),
        {
            "default_text": (
                "Liebe/r {first_name} {last_name},\n\n"
                "in der Anlage erhältst Du Deine Rechnung für {manual_title}.\n"
                "Sollte die Rechnung noch nicht bezahlt sein, bitten wir um Begleichung bis zwei Tage nach Erhalt der Rechnung.\n\n"
                "Bitte antworte nicht auf diese E-Mail, da sie automatisiert generiert wurde. Ggf. Kontakt siehe unten.\n\n"
                "Viele Grüße aus Dessau"
            )
        },
    )

    if changed:
        db.session.flush()


def ensure_billing_config_sepa_fields_columns() -> None:
    """
    Fügt fehlende SEPA-Felder in billing_config hinzu (idempotent).
    """
    if not _table_exists("billing_config"):
        return

    changed = False

    if not _column_exists("billing_config", "creditor_id"):
        db.session.execute(
            text("ALTER TABLE billing_config ADD COLUMN creditor_id VARCHAR(35) NOT NULL DEFAULT ''")
        )
        changed = True

    if not _column_exists("billing_config", "pain_version"):
        db.session.execute(
            text("ALTER TABLE billing_config ADD COLUMN pain_version VARCHAR(30) NOT NULL DEFAULT 'pain.008.001.02'")
        )
        changed = True

    if changed:
        db.session.flush()


def ensure_invoice_email_audit_columns() -> None:
    """
    Fuegt fehlende E-Mail-Audit-Spalten in invoice hinzu (idempotent).
    """
    if not _table_exists("invoice"):
        return

    changed = False

    if not _column_exists("invoice", "email_last_attempt_at"):
        try:
            db.session.execute(
                text("ALTER TABLE invoice ADD COLUMN email_last_attempt_at DATETIME")
            )
            changed = True
        except OperationalError as exc:
            if "duplicate column name" not in str(exc).lower():
                raise

    if not _column_exists("invoice", "email_last_error"):
        try:
            db.session.execute(
                text("ALTER TABLE invoice ADD COLUMN email_last_error VARCHAR(500)")
            )
            changed = True
        except OperationalError as exc:
            if "duplicate column name" not in str(exc).lower():
                raise

    if not _column_exists("invoice", "email_last_recipient"):
        try:
            db.session.execute(
                text("ALTER TABLE invoice ADD COLUMN email_last_recipient VARCHAR(255)")
            )
            changed = True
        except OperationalError as exc:
            if "duplicate column name" not in str(exc).lower():
                raise

    if not _column_exists("invoice", "email_last_message_id"):
        try:
            db.session.execute(
                text("ALTER TABLE invoice ADD COLUMN email_last_message_id VARCHAR(255)")
            )
            changed = True
        except OperationalError as exc:
            if "duplicate column name" not in str(exc).lower():
                raise

    if not _column_exists("invoice", "email_delivery_confirmed_at"):
        try:
            db.session.execute(
                text("ALTER TABLE invoice ADD COLUMN email_delivery_confirmed_at DATETIME")
            )
            changed = True
        except OperationalError as exc:
            if "duplicate column name" not in str(exc).lower():
                raise

    if not _column_exists("invoice", "email_delivery_confirmed_by"):
        try:
            db.session.execute(
                text("ALTER TABLE invoice ADD COLUMN email_delivery_confirmed_by VARCHAR(100)")
            )
            changed = True
        except OperationalError as exc:
            if "duplicate column name" not in str(exc).lower():
                raise

    if changed:
        db.session.flush()


def ensure_payment_reminder_schema() -> None:
    """Legt Konfigurationsfelder und Zahlungserinnerungs-Historie idempotent an."""
    if _table_exists("billing_config"):
        changed = False
        if not _column_exists("billing_config", "payment_reminder_subject_template"):
            db.session.execute(
                text(
                    "ALTER TABLE billing_config ADD COLUMN payment_reminder_subject_template "
                    "VARCHAR(255) NOT NULL DEFAULT 'Zahlungserinnerung fürs Fallschirmspringen vom Dessauer Fallschirmsportverein'"
                )
            )
            changed = True
        if not _column_exists("billing_config", "payment_reminder_body_template"):
            db.session.execute(
                text(
                    "ALTER TABLE billing_config ADD COLUMN payment_reminder_body_template "
                    "TEXT NOT NULL DEFAULT ''"
                )
            )
            changed = True
        if changed:
            db.session.flush()

        db.session.execute(
            text(
            "UPDATE billing_config SET payment_reminder_body_template = :body "
            "WHERE (payment_reminder_body_template IS NULL OR TRIM(payment_reminder_body_template) = '') "
            "AND payment_reminder_body_template IS NOT :body"
            ),
            {
                "body": (
                    "Liebe/r {first_name} {last_name},\n\n"
                    "am {invoice_sent_date} hast Du die Rechnung für die Sprünge {invoice_date} "
                    "auf dem Flugplatz {airfield_name} erhalten.\n\n"
                    "Vermutlich hast Du die Zahlung lediglich vergessen. Daher senden wir Dir die Rechnung nochmals als PDF-Anlage.\n\n"
                    "Bitte begleiche die Rechnung möglichst zeitnah. Fallschirmspringer bezahlen ihre Sprünge doch immer pünktlich.\n\n"
                    "(Bitte antworte nicht auf diese E-Mail, da sie automatisiert generiert wurde. Ggf. Kontakt siehe unten.)\n\n"
                    "Viele Grüße aus Dessau"
                )
            },
        )
        db.session.flush()

    if not _table_exists("invoice"):
        return

    if not _column_exists("invoice", "email_first_sent_at"):
        db.session.execute(text(
            "ALTER TABLE invoice ADD COLUMN email_first_sent_at DATETIME"
        ))
    db.session.execute(text(
        "UPDATE invoice SET email_first_sent_at = email_sent_at "
        "WHERE email_first_sent_at IS NULL AND email_sent_at IS NOT NULL "
        "AND email_first_sent_at IS NOT email_sent_at"
    ))
    db.session.flush()

    db.session.execute(text("""
        CREATE TABLE IF NOT EXISTS invoice_payment_reminder (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            invoice_id INTEGER NOT NULL,
            sent_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            recipient VARCHAR(255) NOT NULL,
            cc_recipients TEXT,
            subject VARCHAR(255) NOT NULL,
            message_id VARCHAR(255),
            sent_by VARCHAR(100),
            FOREIGN KEY(invoice_id) REFERENCES invoice(id) ON DELETE CASCADE
        )
    """))
    db.session.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_invoice_payment_reminder_invoice_id "
        "ON invoice_payment_reminder (invoice_id)"
    ))
    db.session.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_invoice_payment_reminder_sent_at "
        "ON invoice_payment_reminder (sent_at)"
    ))
    db.session.flush()


def ensure_invoice_tandem_kleinunternehmer_column() -> None:
    """
    Fuegt invoice.is_tandem_kleinunternehmer hinzu (idempotent), falls nicht vorhanden.
    """
    if not _table_exists("invoice"):
        return

    changed = False
    if not _column_exists("invoice", "is_tandem_kleinunternehmer"):
        db.session.execute(
            text("ALTER TABLE invoice ADD COLUMN is_tandem_kleinunternehmer INTEGER NOT NULL DEFAULT 0")
        )
        changed = True

    db.session.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_invoice_is_tandem_kleinunternehmer "
            "ON invoice (is_tandem_kleinunternehmer)"
        )
    )

    if changed:
        db.session.flush()


def ensure_invoice_video_kleinunternehmer_column() -> None:
    """
    Fuegt invoice.is_video_kleinunternehmer hinzu (idempotent), falls nicht vorhanden.
    """
    if not _table_exists("invoice"):
        return

    changed = False
    if not _column_exists("invoice", "is_video_kleinunternehmer"):
        db.session.execute(
            text("ALTER TABLE invoice ADD COLUMN is_video_kleinunternehmer INTEGER NOT NULL DEFAULT 0")
        )
        changed = True

    db.session.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_invoice_is_video_kleinunternehmer "
            "ON invoice (is_video_kleinunternehmer)"
        )
    )

    if changed:
        db.session.flush()


def ensure_invoice_aff_teacher_kleinunternehmer_column() -> None:
    """
    Fuegt invoice.is_aff_teacher_kleinunternehmer hinzu (idempotent), falls nicht vorhanden.
    """
    if not _table_exists("invoice"):
        return

    changed = False
    if not _column_exists("invoice", "is_aff_teacher_kleinunternehmer"):
        db.session.execute(
            text("ALTER TABLE invoice ADD COLUMN is_aff_teacher_kleinunternehmer INTEGER NOT NULL DEFAULT 0")
        )
        changed = True

    db.session.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_invoice_is_aff_teacher_kleinunternehmer "
            "ON invoice (is_aff_teacher_kleinunternehmer)"
        )
    )

    if changed:
        db.session.flush()


def ensure_person_newsletter_columns() -> None:
    """Fügt newsletter_opt_out + newsletter_unsubscribe_token zu person hinzu."""
    if not _table_exists("person"):
        return
    if not _column_exists("person", "newsletter_opt_out"):
        db.session.execute(
            text("ALTER TABLE person ADD COLUMN newsletter_opt_out BOOLEAN NOT NULL DEFAULT 0")
        )
    if not _column_exists("person", "newsletter_unsubscribe_token"):
        db.session.execute(
            text("ALTER TABLE person ADD COLUMN newsletter_unsubscribe_token VARCHAR(64)")
        )
        db.session.execute(
            text(
                "CREATE INDEX IF NOT EXISTS "
                "ix_person_newsletter_unsubscribe_token "
                "ON person (newsletter_unsubscribe_token)"
            )
        )
    db.session.flush()


def ensure_person_sepa_columns() -> None:
    """Fuegt SEPA-Stammdatenfelder in person hinzu (idempotent)."""
    if not _table_exists("person"):
        return

    changed = False

    if not _column_exists("person", "sepa_enabled"):
        db.session.execute(
            text("ALTER TABLE person ADD COLUMN sepa_enabled BOOLEAN NOT NULL DEFAULT 0")
        )
        changed = True

    if not _column_exists("person", "sepa_mandate_reference"):
        db.session.execute(
            text("ALTER TABLE person ADD COLUMN sepa_mandate_reference VARCHAR(32)")
        )
        changed = True

    if not _column_exists("person", "sepa_mandate_date"):
        db.session.execute(
            text("ALTER TABLE person ADD COLUMN sepa_mandate_date DATE")
        )
        changed = True

    if not _column_exists("person", "sepa_first_collection_done"):
        db.session.execute(
            text("ALTER TABLE person ADD COLUMN sepa_first_collection_done BOOLEAN NOT NULL DEFAULT 0")
        )
        changed = True

    db.session.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_person_sepa_mandate_reference "
            "ON person (sepa_mandate_reference)"
        )
    )

    if changed:
        db.session.flush()


def ensure_invoice_payment_state_column() -> None:
    """Fuegt invoice.payment_state hinzu und migriert Legacy-Zustand (idempotent)."""
    if not _table_exists("invoice"):
        return

    changed = False

    if not _column_exists("invoice", "payment_state"):
        db.session.execute(
            text("ALTER TABLE invoice ADD COLUMN payment_state VARCHAR(20) NOT NULL DEFAULT 'open'")
        )
        changed = True

    db.session.execute(
        text(
            "CREATE INDEX IF NOT EXISTS ix_invoice_payment_state "
            "ON invoice (payment_state)"
        )
    )

    # Legacy-Daten kompatibel hochziehen.
    db.session.execute(
        text(
            """
            UPDATE invoice
               SET payment_state = CASE
                   WHEN COALESCE(is_paid, 0) = 1 THEN 'paid'
                   WHEN lower(COALESCE(payment_method, '')) = 'sepa' THEN 'sepa_pending'
                   ELSE 'open'
               END
             WHERE payment_state IS NOT CASE
                   WHEN COALESCE(is_paid, 0) = 1 THEN 'paid'
                   WHEN lower(COALESCE(payment_method, '')) = 'sepa' THEN 'sepa_pending'
                   ELSE 'open'
                 END
            """
        )
    )

    if changed:
        db.session.flush()


def ensure_email_config_table() -> None:
    """Erstellt email_config Tabelle, falls nicht vorhanden."""
    if _table_exists("email_config"):
        return
    db.session.execute(text("""
        CREATE TABLE email_config (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            company_name VARCHAR(255),
            logo_filename VARCHAR(200),
            street VARCHAR(255),
            zip_code VARCHAR(10),
            city VARCHAR(50),
            website VARCHAR(255),
            email VARCHAR(100),
            tax_number VARCHAR(50),
            instagram_url VARCHAR(255),
            facebook_url VARCHAR(255),
            mail_sender_address VARCHAR(255),
            mail_sender_name VARCHAR(255),
            mail_subject_template VARCHAR(500),
            mail_body_template TEXT,
            smtp_server VARCHAR(255),
            smtp_fallback_host VARCHAR(255),
            smtp_port INTEGER,
            smtp_use_tls BOOLEAN NOT NULL DEFAULT 1,
            smtp_use_ssl BOOLEAN NOT NULL DEFAULT 0,
            smtp_username VARCHAR(255),
            smtp_password VARCHAR(255),
            qr_instagram_filename VARCHAR(200),
            qr_facebook_filename VARCHAR(200),
            qr_website_filename VARCHAR(200)
        )
    """))
    db.session.flush()


def ensure_email_send_log_table() -> None:
    """Erstellt email_send_log Tabelle, falls nicht vorhanden."""
    if _table_exists("email_send_log"):
        return
    db.session.execute(text("""
        CREATE TABLE email_send_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sent_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
            subject VARCHAR(500),
            body_preview TEXT,
            recipient_count INTEGER DEFAULT 0,
            recipient_list TEXT,
            mail_type VARCHAR(20) DEFAULT 'email',
            status VARCHAR(20) DEFAULT 'ok',
            error_detail TEXT
        )
    """))
    db.session.flush()


def ensure_sepa_export_tables() -> None:
    """Erstellt SEPA-Exporthistorie-Tabellen inkl. Indizes, falls nicht vorhanden."""
    if not _table_exists("sepa_export"):
        db.session.execute(text("""
            CREATE TABLE sepa_export (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                export_code VARCHAR(20) NOT NULL UNIQUE,
                created_at DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP,
                created_by VARCHAR(100) NOT NULL,
                invoice_count INTEGER NOT NULL DEFAULT 0,
                total_amount NUMERIC(10,2) NOT NULL DEFAULT 0,
                file_name VARCHAR(255) NOT NULL,
                file_path VARCHAR(1024) NOT NULL,
                status VARCHAR(30) NOT NULL DEFAULT 'created',
                xml_version VARCHAR(30) NOT NULL DEFAULT 'pain.008.001.02',
                selection_scope VARCHAR(30) NOT NULL DEFAULT 'manual',
                message_id VARCHAR(100),
                payment_information_id VARCHAR(100),
                collection_date DATE,
                control_sum NUMERIC(10,2),
                transaction_count INTEGER,
                submitted_at DATETIME,
                submitted_by VARCHAR(100),
                executed_at DATETIME,
                executed_by VARCHAR(100),
                file_deleted_at DATETIME,
                file_deleted_by VARCHAR(100)
            )
        """))
    else:
        # Alt-Datenbanken auf pain.008-Metadaten erweitern.
        if not _column_exists("sepa_export", "message_id"):
            db.session.execute(text("ALTER TABLE sepa_export ADD COLUMN message_id VARCHAR(100)"))
        if not _column_exists("sepa_export", "payment_information_id"):
            db.session.execute(text("ALTER TABLE sepa_export ADD COLUMN payment_information_id VARCHAR(100)"))
        if not _column_exists("sepa_export", "collection_date"):
            db.session.execute(text("ALTER TABLE sepa_export ADD COLUMN collection_date DATE"))
        if not _column_exists("sepa_export", "control_sum"):
            db.session.execute(text("ALTER TABLE sepa_export ADD COLUMN control_sum NUMERIC(10,2)"))
        if not _column_exists("sepa_export", "transaction_count"):
            db.session.execute(text("ALTER TABLE sepa_export ADD COLUMN transaction_count INTEGER"))

    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_sepa_export_created_at ON sepa_export (created_at)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_sepa_export_status ON sepa_export (status)"))

    if not _table_exists("sepa_export_invoice"):
        db.session.execute(text("""
            CREATE TABLE sepa_export_invoice (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                export_id INTEGER NOT NULL,
                invoice_id INTEGER NOT NULL,
                invoice_number_snapshot VARCHAR(50) NOT NULL,
                invoice_total_snapshot NUMERIC(10,2) NOT NULL DEFAULT 0,
                person_name_snapshot VARCHAR(200) NOT NULL,
                iban_snapshot VARCHAR(34),
                mandate_reference_snapshot VARCHAR(32),
                payment_method_snapshot VARCHAR(20),
                payment_state_snapshot VARCHAR(20) NOT NULL,
                end_to_end_id_snapshot VARCHAR(100),
                sequence_type_snapshot VARCHAR(10),
                remittance_information_snapshot VARCHAR(500),
                load_date_from DATE,
                load_date_to DATE,
                load_dates_text VARCHAR(500),
                UNIQUE(export_id, invoice_id),
                FOREIGN KEY(export_id) REFERENCES sepa_export(id) ON DELETE CASCADE,
                FOREIGN KEY(invoice_id) REFERENCES invoice(id) ON DELETE RESTRICT
            )
        """))
    else:
        # Alt-Datenbanken auf pain.008-Snapshotfelder erweitern.
        if not _column_exists("sepa_export_invoice", "end_to_end_id_snapshot"):
            db.session.execute(text("ALTER TABLE sepa_export_invoice ADD COLUMN end_to_end_id_snapshot VARCHAR(100)"))
        if not _column_exists("sepa_export_invoice", "sequence_type_snapshot"):
            db.session.execute(text("ALTER TABLE sepa_export_invoice ADD COLUMN sequence_type_snapshot VARCHAR(10)"))
        if not _column_exists("sepa_export_invoice", "remittance_information_snapshot"):
            db.session.execute(text("ALTER TABLE sepa_export_invoice ADD COLUMN remittance_information_snapshot VARCHAR(500)"))

    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_sepa_export_invoice_export_id ON sepa_export_invoice (export_id)"))
    db.session.execute(text("CREATE INDEX IF NOT EXISTS ix_sepa_export_invoice_invoice_id ON sepa_export_invoice (invoice_id)"))

    db.session.flush()


def ensure_aircraft_offered_height_table() -> None:
    """
    Legt die Zuordnungstabelle aircraft_offered_height an (idempotent).

    Fachlich: reine UI-Auswahlhilfe pro Aircraft. Bestehende Aircraft erhalten
    keine Einträge -> "alle Höhen werden angeboten". Bestehende Loads/Rechnungen
    bleiben unberührt (die Tabelle wird dort nicht referenziert).
    """
    if not _table_exists("aircraft"):
        return

    db.session.execute(text(
        """
        CREATE TABLE IF NOT EXISTS aircraft_offered_height (
            id INTEGER PRIMARY KEY,
            aircraft_id INTEGER NOT NULL,
            height_m INTEGER NOT NULL,
            CONSTRAINT uq_aircraft_offered_height UNIQUE (aircraft_id, height_m),
            FOREIGN KEY (aircraft_id) REFERENCES aircraft (id)
        )
        """
    ))
    db.session.execute(text(
        "CREATE INDEX IF NOT EXISTS ix_aircraft_offered_height_aircraft_id "
        "ON aircraft_offered_height (aircraft_id)"
    ))

    db.session.flush()


def run_startup_migrations(*, b3_deferred: bool = False) -> None:
    """
    Sammelpunkt für alle Startup-Migrationen.
    Der Aufrufer verwaltet die gemeinsame Transaktion.

    ``b3_deferred`` wird ausschließlich nach der engen Legacy-Prüfung in
    ``run_safe_startup_migrations`` gesetzt. Dann entfällt nur der B3-FK-Umbau;
    alle übrigen Startup-Prüfungen und die strikte Direktprüfung bleiben bestehen.
    """
    if not b3_deferred:
        ensure_load_pricing_model_id_column()
    ensure_person_partner_verein_column()
    ensure_person_tandemmaster_column()
    ensure_person_tandem_kleinunternehmer_column()
    ensure_person_video_kleinunternehmer_column()
    ensure_person_aff_teacher_kleinunternehmer_column()
    ensure_person_student_column()
    ensure_person_original_name_column()
    ensure_billing_config_waiver_text_columns()
    ensure_billing_config_manual_invoice_mail_text_column()
    ensure_billing_config_sepa_fields_columns()
    ensure_invoice_email_audit_columns()
    ensure_payment_reminder_schema()
    ensure_invoice_tandem_kleinunternehmer_column()
    ensure_invoice_video_kleinunternehmer_column()
    ensure_invoice_aff_teacher_kleinunternehmer_column()
    ensure_person_sepa_columns()
    ensure_invoice_payment_state_column()
    ensure_billing_config_partner_canopy_rent_columns()
    ensure_person_newsletter_columns()
    ensure_email_config_table()
    ensure_email_send_log_table()
    ensure_sepa_export_tables()
    ensure_aircraft_offered_height_table()