"""B3.1: Physischen FK load.pricing_model_id -> billing_price_period.id ergänzen.

Die Revision verändert ausschließlich die Tabelle ``load``.  Ein Legacy-Umbau
ist nur über :func:`run_dedicated_upgrade` zulässig.  Diese Funktion bereitet
eine eigene SQLAlchemy-Verbindung vor, deaktiviert FKs dort vor ``BEGIN
IMMEDIATE`` und reaktiviert sie nach Commit/Rollback mit Pflichtprüfung.
Ein normaler Startup-/Alembic-Lauf bricht beim Legacy-Umbau ohne diese
Markierung ab; ein bereits korrekt migriertes Schema bleibt ein No-op.

Die Tabellenkopie verwendet ausschließlich die unten aufgeführten Spalten.
Alle übrigen Schemaobjekte und die geschützten Fachdaten werden vor dem
Commit gegen ihren Ausgangsstand geprüft.  Ein Downgrade ist bewusst nicht
automatisiert, da auch er einen gesondert zu prüfenden Tabellenumbau wäre.
"""
from __future__ import annotations

import os
import re
import sqlite3
from typing import Any

from alembic import op
import sqlalchemy as sa

revision = "20261223_b3_load_pricing_fk"
down_revision = "20261223_a2_4_4_label_cleanup"
branch_labels = None
depends_on = None

PREVIOUS = down_revision
TEMP_TABLE = "_b3_load_pricing_fk_new"
MARKER = "b3_load_pricing_fk_dedicated"

# cid, name, type, notnull, default, pk, hidden (PRAGMA table_xinfo)
LOAD_COLUMNS = (
    (0, "id", "INTEGER", 1, None, 1, 0),
    (1, "airfield_id", "INTEGER", 1, None, 0, 0),
    (2, "aircraft_id", "INTEGER", 1, None, 0, 0),
    (3, "load_number", "INTEGER", 1, None, 0, 0),
    (4, "height_m", "INTEGER", 1, None, 0, 0),
    (5, "scheduled_time", "DATETIME", 0, None, 0, 0),
    (6, "actual_time", "DATETIME", 0, None, 0, 0),
    (7, "status", "VARCHAR(30)", 1, "'open'", 0, 0),
    (8, "max_payload_kg", "FLOAT", 0, None, 0, 0),
    (9, "created_at", "DATETIME", 1, "CURRENT_TIMESTAMP", 0, 0),
    (10, "pricing_model_id", "INTEGER", 0, None, 0, 0),
    (11, "fuel_required", "INTEGER", 1, "0", 0, 0),
)
LOAD_NAMES = tuple(column[1] for column in LOAD_COLUMNS)
LOAD_DECLARATIONS = (
    "id INTEGER NOT NULL",
    "airfield_id INTEGER NOT NULL",
    "aircraft_id INTEGER NOT NULL",
    "load_number INTEGER NOT NULL",
    "height_m INTEGER NOT NULL",
    "scheduled_time DATETIME",
    "actual_time DATETIME",
    "status VARCHAR(30) DEFAULT 'open' NOT NULL",
    "max_payload_kg FLOAT",
    "created_at DATETIME DEFAULT CURRENT_TIMESTAMP NOT NULL",
    "pricing_model_id INTEGER",
    "fuel_required INTEGER NOT NULL DEFAULT 0",
)

# referred table, local column, referred column, on_update, on_delete, match
LEGACY_FKS = frozenset({
    ("flugplatz", "airfield_id", "id", "NO ACTION", "NO ACTION", "NONE"),
    ("aircraft", "aircraft_id", "id", "NO ACTION", "NO ACTION", "NONE"),
})
TARGET_FK = ("billing_price_period", "pricing_model_id", "id", "NO ACTION", "NO ACTION", "NONE")
TARGET_FKS = LEGACY_FKS | {TARGET_FK}
EXPECTED_INCOMING = frozenset({
    ("load_entry", "load", "load_id", "id", "NO ACTION", "NO ACTION", "NONE"),
})
EXPECTED_INDEXES = {
    "ix_load_airfield_id": ("airfield_id",),
    "ix_load_aircraft_id": ("aircraft_id",),
    "ix_load_load_number": ("load_number",),
    "ix_load_pricing_model_id": ("pricing_model_id",),
}
PROTECTED_TABLES = (
    "load_entry",
    "invoice",
    "invoice_item",
    "billing_price_period",
    "billing_price",
    "billing_orga_rule",
    "billing_orga_config",
    "course_price",
    "pricing_special_status_price",
)
CORE_TABLES = frozenset({
    "load", "load_entry", "flugplatz", "aircraft", "billing_price_period", "alembic_version",
})


def _fail(message: str) -> None:
    raise RuntimeError(f"B3.1 abgebrochen: {message}")


def _q(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def _query(bind: Any, statement: str, params: dict | None = None):
    """Gemeinsame Lese-Schnittstelle für SQLAlchemy und sqlite3."""
    if hasattr(bind, "exec_driver_sql"):
        return bind.execute(sa.text(statement), params or {})
    return bind.execute(statement, params or ())


def _execute(bind: Any, statement: str):
    if hasattr(bind, "exec_driver_sql"):
        return bind.exec_driver_sql(statement)
    return bind.execute(statement)


def _rows(bind: Any, statement: str, params: dict | None = None) -> list[tuple]:
    return [tuple(row) for row in _query(bind, statement, params).fetchall()]


def _one(bind: Any, statement: str, params: dict | None = None):
    rows = _rows(bind, statement, params)
    return rows[0] if rows else None


def _create_load_sql(table: str, *, target: bool) -> str:
    definitions = list(LOAD_DECLARATIONS)
    definitions.extend((
        "PRIMARY KEY (id)",
        "FOREIGN KEY(airfield_id) REFERENCES flugplatz (id)",
        "FOREIGN KEY(aircraft_id) REFERENCES aircraft (id)",
    ))
    if target:
        definitions.append(
            "FOREIGN KEY(pricing_model_id) REFERENCES billing_price_period (id)"
        )
    return f"CREATE TABLE {_q(table)} (\n  " + ",\n  ".join(definitions) + "\n)"


LEGACY_LOAD_DDL = _create_load_sql("load", target=False)
TARGET_LOAD_DDL = _create_load_sql("load", target=True)


def _canonical_sql(sql: str | None) -> str:
    if not sql:
        return ""
    return re.sub(r"\s+", "", sql.rstrip().rstrip(";")).replace('"', "").upper()


def _table_names(bind: Any) -> list[str]:
    return [row[0] for row in _rows(
        bind,
        "SELECT name FROM sqlite_master "
        "WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name",
    )]


def _schema_objects(bind: Any) -> list[tuple]:
    return _rows(
        bind,
        "SELECT type,name,tbl_name,sql FROM sqlite_master "
        "WHERE name NOT LIKE 'sqlite_%' ORDER BY type,name",
    )


def _foreign_keys(bind: Any, table: str) -> frozenset[tuple]:
    rows = _rows(bind, f"PRAGMA foreign_key_list({_q(table)})")
    normalized = [(row[2], row[3], row[4], row[5], row[6], row[7]) for row in rows]
    if len(normalized) != len(set(normalized)):
        _fail(f"doppelte Fremdschluesseldefinitionen an {table}.")
    return frozenset(normalized)


def _incoming_load_fks(bind: Any) -> frozenset[tuple]:
    incoming = set()
    for table in _table_names(bind):
        for fk in _foreign_keys(bind, table):
            if fk[0] == "load":
                incoming.add((table,) + fk)
    return frozenset(incoming)


def _index_definitions(bind: Any) -> dict[str, str]:
    actual = {}
    for row in _rows(bind, "PRAGMA index_list(\"load\")"):
        name = row[1]
        columns = tuple(item[2] for item in _rows(
            bind, f"PRAGMA index_info({_q(name)})"
        ))
        xinfo = _rows(bind, f"PRAGMA index_xinfo({_q(name)})")
        key_columns = tuple((item[3], item[4]) for item in xinfo if item[5])
        actual[name] = (row[2], row[3], row[4], columns, key_columns)
    expected = {
        name: (0, "c", 0, columns, ((0, "BINARY"),))
        for name, columns in EXPECTED_INDEXES.items()
    }
    if actual != expected:
        _fail(f"unerwartete load-Indizes: {actual!r}")
    # Dict-Einfügereihenfolge entspricht PRAGMA index_list.  So wird auch die
    # ursprüngliche Reihenfolge beim Wiederanlegen der Indizes erhalten.
    result = {}
    for name in actual:
        columns = EXPECTED_INDEXES[name]
        row = _one(
            bind,
            "SELECT sql FROM sqlite_master "
            "WHERE type='index' AND name=:name AND tbl_name='load'",
            {"name": name},
        )
        expected_sql = f"CREATE INDEX {name} ON load ({columns[0]})"
        if not row or _canonical_sql(row[0]) != _canonical_sql(expected_sql):
            _fail(f"unerwartete Index-DDL fuer {name}.")
        result[name] = row[0]
    return result


def _check_load_table_sql(bind: Any, state: str) -> None:
    row = _one(bind, "SELECT sql FROM sqlite_master WHERE type='table' AND name='load'")
    expected = LEGACY_LOAD_DDL if state == "legacy" else TARGET_LOAD_DDL
    if not row or _canonical_sql(row[0]) != _canonical_sql(expected):
        _fail("load-DDL entspricht nicht dem freigegebenen Legacy-/Zielschema.")


def _check_dependent_objects(bind: Any, objects: list[tuple]) -> None:
    for kind, name, table, sql in objects:
        if kind == "trigger" and table == "load":
            _fail(f"unerwarteter Trigger auf load: {name}.")
        if kind in {"trigger", "view"} and re.search(
            r"\bload\b", sql or "", flags=re.IGNORECASE
        ):
            _fail(f"unerwartete load-Abhaengigkeit in {kind} {name}.")


def _row_token(row: tuple) -> str:
    return repr(tuple((type(value).__name__, value) for value in row))


def _table_fingerprint(bind: Any, table: str) -> tuple[int, str]:
    """Deterministischer Fingerabdruck mit expliziter Spaltenliste."""
    import hashlib

    info = _rows(bind, f"PRAGMA table_xinfo({_q(table)})")
    if not info:
        _fail(f"geschuetzte Tabelle fehlt: {table}.")
    names = tuple(row[1] for row in info)
    columns = ", ".join(_q(name) for name in names)
    rows = _rows(bind, f"SELECT {columns} FROM {_q(table)}")
    tokens = sorted(_row_token(row) for row in rows)
    digest = hashlib.sha256()
    digest.update(repr((table, names)).encode("utf-8"))
    for token in tokens:
        encoded = token.encode("utf-8")
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
    return len(rows), digest.hexdigest()


def _data_fingerprints(bind: Any) -> dict[str, tuple[int, str]]:
    tables = set(_table_names(bind))
    missing = set(PROTECTED_TABLES) - tables
    if missing:
        _fail(f"geschuetzte Tabellen fehlen: {sorted(missing)}")
    # Alle Fach tabellen ausser load und der versionsTabelle werden verglichen.
    # So werden auch nicht einzeln aufgezaehlte Nebeneffekte erkannt.
    excluded = {"load", "alembic_version", TEMP_TABLE}
    return {
        table: _table_fingerprint(bind, table)
        for table in sorted(tables - excluded)
    }


def _load_rows(bind: Any, table: str = "load") -> list[tuple]:
    columns = ", ".join(_q(name) for name in LOAD_NAMES)
    return _rows(bind, f"SELECT {columns} FROM {_q(table)} ORDER BY id")


def _check_references(bind: Any) -> None:
    invalid = _rows(
        bind,
        "SELECT l.id,l.pricing_model_id FROM load l "
        "LEFT JOIN billing_price_period p ON p.id=l.pricing_model_id "
        "WHERE l.pricing_model_id IS NOT NULL AND p.id IS NULL ORDER BY l.id",
    )
    if invalid:
        _fail(f"ungueltige pricing_model_id-Referenzen: {invalid!r}")
    violations = _rows(bind, "PRAGMA foreign_key_check")
    if violations:
        _fail(f"bestehende FK-Verletzungen: {violations[:10]!r}")
    integrity = _rows(bind, "PRAGMA integrity_check")
    if integrity != [("ok",)]:
        _fail(f"integrity_check: {integrity!r}")


def _version(bind: Any) -> str:
    rows = _rows(bind, "SELECT version_num FROM alembic_version")
    if len(rows) != 1:
        _fail(f"eindeutiger Alembic-Versionsstand fehlt: {rows!r}")
    return rows[0][0]


def _inspect_schema(bind: Any) -> dict[str, Any]:
    tables = set(_table_names(bind))
    if TEMP_TABLE in tables:
        _fail(f"Temporaere Resttabelle vorhanden: {TEMP_TABLE}.")
    required = CORE_TABLES | set(PROTECTED_TABLES)
    missing = required - tables
    if missing:
        _fail(f"erforderliche Tabellen fehlen: {sorted(missing)}")
    columns = _rows(bind, "PRAGMA table_xinfo(\"load\")")
    if columns != list(LOAD_COLUMNS):
        _fail(f"unerwartete load-Spalten/PK/Defaults: {columns!r}")
    fks = _foreign_keys(bind, "load")
    if fks == LEGACY_FKS:
        state = "legacy"
    elif fks == TARGET_FKS:
        state = "target"
    else:
        _fail(f"unerwartete load-Fremdschluessel: {sorted(fks)!r}")
    version = _version(bind)
    if version not in {PREVIOUS, revision}:
        _fail(f"unerwarteter Alembic-Stand: {version}.")
    if state == "legacy" and version != PREVIOUS:
        _fail("Legacy-Schema mit bereits neuer Alembic-Revision.")
    _check_load_table_sql(bind, state)
    indexes = _index_definitions(bind)
    objects = _schema_objects(bind)
    _check_dependent_objects(bind, objects)
    incoming = _incoming_load_fks(bind)
    if incoming != EXPECTED_INCOMING:
        _fail(f"unerwartete eingehende load-Referenzen: {sorted(incoming)!r}")
    parent_pk = [row for row in _rows(
        bind, "PRAGMA table_info(\"billing_price_period\")"
    ) if row[5]]
    if len(parent_pk) != 1 or parent_pk[0][1] != "id":
        _fail("billing_price_period.id ist nicht der eindeutige Primaerschluessel.")
    _check_references(bind)
    return {
        "state": state,
        "version": version,
        "indexes": indexes,
        "objects": objects,
        "data": _data_fingerprints(bind),
        "load_rows": _load_rows(bind),
    }


def is_known_legacy_startup(bind: Any) -> bool:
    """Read-only B3.1a-Startupprüfung; führt niemals eine Migration aus.

    Unerwartete Schemata und Referenzfehler lösen denselben kontrollierten
    B3-Fehler wie die Migrationsvorprüfung aus. Nur das exakte Legacy-Schema
    auf der Vorgängerrevision liefert True.
    """
    inspected = _inspect_schema(bind)
    return inspected["state"] == "legacy" and inspected["version"] == PREVIOUS


def _without_load_table(objects: list[tuple]) -> list[tuple]:
    return [
        row for row in objects
        if not (row[0] == "table" and row[1] == "load")
    ]


def _assert_same_snapshot(
    before: dict[str, Any], after: dict[str, Any], *, allow_load_ddl: bool,
    allow_version_change: bool = False,
) -> None:
    if before["load_rows"] != after["load_rows"]:
        _fail("Load-IDs oder Load-Werte wurden veraendert.")
    if before["data"] != after["data"]:
        changed = [
            table for table in set(before["data"]) | set(after["data"])
            if before["data"].get(table) != after["data"].get(table)
        ]
        _fail(f"Fachdaten ausser load wurden veraendert: {sorted(changed)}")
    before_objects = _without_load_table(before["objects"]) if allow_load_ddl else before["objects"]
    after_objects = _without_load_table(after["objects"]) if allow_load_ddl else after["objects"]
    if before_objects != after_objects:
        _fail("Unerwartete Aenderung an Indexen, Triggern, Views oder anderen Tabellen.")
    if list(before["indexes"].items()) != list(after["indexes"].items()):
        _fail("Die load-Indexdefinitionen oder ihre Reihenfolge wurden veraendert.")
    if not allow_version_change and before["version"] != after["version"]:
        _fail("Unerwarteter Versionswechsel innerhalb der Migration.")


def _pragma(bind: Any, name: str) -> int:
    row = _one(bind, f"PRAGMA {name}")
    if row is None:
        _fail(f"PRAGMA {name} konnte nicht gelesen werden.")
    return int(row[0])


def _in_transaction(bind: Any) -> bool:
    value = bind.in_transaction
    return bool(value() if callable(value) else value)


def _database_path(bind: Any) -> str:
    rows = _rows(bind, "PRAGMA database_list")
    main = [row for row in rows if row[1] == "main"]
    if len(main) != 1 or not main[0][2]:
        _fail("Der physische SQLite-Datenbankpfad ist nicht eindeutig.")
    return os.path.normcase(os.path.realpath(main[0][2]))


def _require_dedicated(bind: Any) -> tuple[Any, dict[str, Any]]:
    marker = bind.info.get(MARKER)
    if not isinstance(marker, dict):
        _fail("Legacy-Umbau nur ueber run_dedicated_upgrade mit dedizierter Verbindung.")
    raw = bind.connection.driver_connection
    if marker.get("raw") is not raw or marker.get("connection") is not bind:
        _fail("Die Migrationsverbindung entspricht nicht der dedizierten Verbindung.")
    if marker.get("path") != _database_path(raw):
        _fail("Datenbankpfad wurde zwischen Vorbereitung und Migration gewechselt.")
    if not _in_transaction(bind) or not _in_transaction(raw):
        _fail("Es fehlt die ausdrueckliche IMMEDIATE-Transaktion.")
    if marker.get("transaction") != "IMMEDIATE":
        _fail("Die Transaktion wurde nicht als IMMEDIATE markiert.")
    if _pragma(raw, "foreign_keys") != marker.get("foreign_keys"):
        _fail("Unerwarteter PRAGMA-foreign_keys-Zustand vor dem Umbau.")
    if _pragma(raw, "defer_foreign_keys") != 0:
        _fail("defer_foreign_keys ist fuer diesen Umbau nicht zulaessig.")
    return raw, marker


def _ddl(bind: Any, statement: str) -> None:
    # Vor jedem Schemaeingriff wird der verbindungsbezogene Zustand erneut gelesen.
    if not _in_transaction(bind):
        _fail("DDL ausserhalb der dedizierten Transaktion verweigert.")
    if _pragma(bind, "foreign_keys") != 0 or _pragma(bind, "defer_foreign_keys") != 0:
        _fail("Unerwarteter FK-Zustand unmittelbar vor DDL.")
    _execute(bind, statement)


def _rebuild_load(bind: Any, before: dict[str, Any]) -> None:
    columns = ", ".join(_q(name) for name in LOAD_NAMES)
    _ddl(bind, _create_load_sql(TEMP_TABLE, target=True))
    _ddl(
        bind,
        f"INSERT INTO {_q(TEMP_TABLE)} ({columns}) "
        f"SELECT {columns} FROM {_q('load')}",
    )
    if _load_rows(bind, TEMP_TABLE) != before["load_rows"]:
        _fail("Datenkopie in die Temporaertabelle ist nicht identisch.")
    if _incoming_load_fks(bind) != EXPECTED_INCOMING:
        _fail("Eingehende Referenzen vor dem Tabellenwechsel veraendert.")
    _ddl(bind, "DROP TABLE \"load\"")
    _ddl(bind, f"ALTER TABLE {_q(TEMP_TABLE)} RENAME TO {_q('load')}")
    # PRAGMA index_list liefert die Indizes in umgekehrter Erstellungsreihenfolge.
    # Beim Wiederanlegen muss diese Liste deshalb umgekehrt durchlaufen werden,
    # damit sowohl sqlite_master als auch PRAGMA index_list unverändert bleiben.
    for name, index_sql in reversed(list(before["indexes"].items())):
        _ddl(bind, index_sql)
    after = _inspect_schema(bind)
    if after["state"] != "target":
        _fail("Zielschema nach dem Tabellenumbau nicht erreicht.")
    _assert_same_snapshot(before, after, allow_load_ddl=True)


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name != "sqlite":
        _fail("Diese Revision ist ausschliesslich fuer SQLite vorgesehen.")
    marker = bind.info.get(MARKER)
    if marker is None:
        # Auch der normale No-op-Pfad prüft das komplette Schema.  Nur ein
        # nachweislich erwartetes Zielschema darf ohne dedizierten Runner
        # durchgehen; jeder Legacy-Umbau bleibt ausdrücklich gesperrt.
        raw = bind.connection.driver_connection
        before = _inspect_schema(raw)
        if before["state"] == "target":
            return
        _fail("Legacy-Umbau nur ueber run_dedicated_upgrade mit dedizierter Verbindung.")
    raw, marker = _require_dedicated(bind)
    before = _inspect_schema(raw)
    _assert_same_snapshot(marker["preflight"], before, allow_load_ddl=False)
    if before["state"] == "target":
        return
    if marker.get("foreign_keys") != 0:
        _fail("Legacy-Umbau erfordert FK=0 auf der dedizierten Verbindung.")
    _rebuild_load(raw, before)


def downgrade() -> None:
    raise RuntimeError(
        "B3.1 downgrade ist bewusst gesperrt; eine FK-Entfernung erfordert "
        "einen gesondert freigegebenen und geprueften Tabellenumbau."
    )


def _canonical_path(path: str | os.PathLike[str]) -> str:
    return os.path.normcase(os.path.realpath(os.fspath(path)))


def _restore_fk_and_verify(raw: sqlite3.Connection, *, disabled: bool) -> int:
    """Reaktivierung erst nach Transaktionsende; niemals global."""
    if _in_transaction(raw):
        _fail("FK-Reaktivierung vor Transaktionsende verweigert.")
    if disabled:
        raw.execute("PRAGMA foreign_keys=ON")
    state = _pragma(raw, "foreign_keys")
    if state != 1:
        _fail("FK-Reaktivierung auf der Migrationsverbindung fehlgeschlagen.")
    if _pragma(raw, "defer_foreign_keys") != 0:
        _fail("defer_foreign_keys blieb nach der Migration aktiv.")
    _check_references(raw)
    return state


def run_dedicated_upgrade(config: Any, connection: Any, expected_path: str) -> dict[str, Any]:
    """Fuehrt genau diese Revision auf einer geprueften Datei aus.

    ``connection`` muss eine frische SQLAlchemy-SQLite-Verbindung sein.  B2
    hat dort beim Connect bereits FK=ON gesetzt.  Nur fuer einen nachgewiesenen
    Legacy-Umbau wird FK auf genau dieser Verbindung vor BEGIN IMMEDIATE
    deaktiviert.  Alembic erkannte die externe Transaktion und committet nicht
    selbst; Version und Schema werden daher gemeinsam vom Runner abgeschlossen.
    """
    from alembic import command

    if connection.dialect.name != "sqlite":
        _fail("Der dedizierte Runner akzeptiert nur SQLite.")
    if _in_transaction(connection):
        _fail("Die dedizierte Verbindung darf keine aktive Transaktion haben.")
    raw = connection.connection.driver_connection
    if not isinstance(raw, sqlite3.Connection) or _in_transaction(raw):
        _fail("Unerwarteter DBAPI-/Transaktionszustand.")
    expected = _canonical_path(expected_path)
    if _database_path(raw) != expected:
        _fail(
            f"Zielpfad widerspricht der Freigabe: {_database_path(raw)!r} != {expected!r}"
        )
    if _pragma(raw, "foreign_keys") != 1:
        _fail("B2-FK-Aktivierung fehlt bereits vor der Migrationsvorbereitung.")
    if _pragma(raw, "defer_foreign_keys") != 0:
        _fail("Unerwarteter defer_foreign_keys-Zustand vor der Migration.")

    # Lesen vor der Transaktion startet bei sqlite3 keine Schreibtransaktion.
    preflight = _inspect_schema(raw)
    if _in_transaction(raw):
        _fail("Preflight hat unerwartet eine Transaktion geoeffnet.")
    disabled = preflight["state"] == "legacy"
    marker = {
        "raw": raw,
        "connection": connection,
        "path": expected,
        "preflight": preflight,
        "foreign_keys": 0 if disabled else 1,
        "transaction": "IMMEDIATE",
    }
    missing = object()
    old_supplied = config.attributes.get("connection", missing)
    committed = False
    after = None
    version_after = None
    fk_after = None
    try:
        if disabled:
            raw.execute("PRAGMA foreign_keys=OFF")
            if _pragma(raw, "foreign_keys") != 0 or _in_transaction(raw):
                _fail("FK=0 konnte vor BEGIN IMMEDIATE nicht nachgewiesen werden.")
        connection.info[MARKER] = marker
        connection.exec_driver_sql("BEGIN IMMEDIATE")
        if not _in_transaction(connection) or not _in_transaction(raw):
            _fail("BEGIN IMMEDIATE wurde nicht nachweisbar geoeffnet.")
        if _pragma(raw, "foreign_keys") != marker["foreign_keys"]:
            _fail("FK-Zustand nach BEGIN IMMEDIATE ist unerwartet.")
        config.attributes["connection"] = connection
        command.upgrade(config, revision)
        version_after = _version(raw)
        if version_after != revision:
            _fail("Alembic-Version wurde nicht auf die B3.1-Revision gesetzt.")
        after = _inspect_schema(raw)
        if after["state"] != "target":
            _fail("Nach Alembic-Upgrade fehlt das Zielschema.")
        _assert_same_snapshot(
            preflight, after, allow_load_ddl=disabled, allow_version_change=True
        )
        connection.commit()
        committed = True
    except Exception:
        if _in_transaction(connection) or _in_transaction(raw):
            connection.rollback()
        raise
    finally:
        try:
            if _in_transaction(connection) or _in_transaction(raw):
                connection.rollback()
            fk_after = _restore_fk_and_verify(raw, disabled=disabled)
        except Exception as restore_error:
            if committed:
                raise RuntimeError(
                    "B3.1 nach Commit: FK-Reaktivierung/Endpruefung fehlgeschlagen; "
                    "Wiederherstellung aus der geprueften Sicherung erforderlich."
                ) from restore_error
            raise
        finally:
            connection.info.pop(MARKER, None)
            if old_supplied is missing:
                config.attributes.pop("connection", None)
            else:
                config.attributes["connection"] = old_supplied
    if not committed or after is None or version_after is None or fk_after is None:
        _fail("Migration wurde nicht vollständig committed und nachgeprüft.")
    return {
        "path": expected,
        "rebuild": disabled,
        "committed": committed,
        "version": version_after,
        "foreign_keys": fk_after,
        "preflight": preflight,
        "after": after,
    }
