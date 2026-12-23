"""A2.2: AFF-Kanonisierung und kontrollierte Entfernung historischer Statusdaten.

Revision ID: 20261223_a2_status_cleanup
Revises: 20261219_loadentry_aff_single

Nur Daten-DML. Kein Commit in dieser Migration; der Alembic-Transaktionskontext
macht bei jeder Abweichung einen vollständigen Rollback. Ein Downgrade stellt
bewusst keine abgeschafften Aliasse wieder her.
"""
from __future__ import annotations

from decimal import Decimal

from alembic import op
import sqlalchemy as sa

revision = "20261223_a2_status_cleanup"
down_revision = "20261219_loadentry_aff_single"
branch_labels = None
depends_on = None

AFF_ROWS = (
    ("AFF-LEHRER", "Aff-Lehrer", "AFF-Lehrer"),
    ("SCHUELER-AFF-1", "Schueler-Aff-1", "Schüler-AFF-1"),
    ("SCHUELER-AFF-2", "Schueler-Aff-2", "Schüler-AFF-2"),
)
AFF_RAW_CODES = frozenset(
    code for raw, _code, _label in AFF_ROWS for code in (
        raw, raw.replace("-", "_"),
    )
)
STUDENT_ALIASES = {
    "Schueler_Ek1": "Schüler Ek 1",
    "Schueler_Ek2": "Schüler Ek 2",
    "Schueler_Gk6": "Schüler GK 6",
}
TDV_KEYS = frozenset({
    "TDVEREINSCHIRM",
    "TDVEREINSSCHIRM",
    "TDVEREINSSCHIRMS",
    "TDVERREINSCHIRM",
    "TDVERREINSSCHIRM",
})


def _fail(message: str) -> None:
    raise RuntimeError(f"A2.2 abgebrochen: {message}")


def _rows(bind, statement: str, **params):
    return bind.execute(sa.text(statement), params).mappings().all()


def _compact(value) -> str:
    return "".join(str(value or "").strip().upper().replace("-", " ").replace("_", " ").split())


def _is_tdv(value) -> bool:
    return _compact(value) in TDV_KEYS


def _student_code(value: str) -> str:
    compact = _compact(value)
    for alias, canonical in STUDENT_ALIASES.items():
        if _compact(alias) == compact:
            return canonical
    return value


def _decimal(value) -> Decimal:
    return Decimal(str(value))


def _same_price(left, right) -> bool:
    return (
        left["period_id"] == right["period_id"]
        and int(left["height_m"]) == int(right["height_m"])
        and _decimal(left["price_eur"]) == _decimal(right["price_eur"])
        and left["ku_credit_payout_basis"] == right["ku_credit_payout_basis"]
    )


def _plan_aff(bind):
    plans = []
    for raw, code, label in AFF_ROWS:
        rows = _rows(
            bind,
            "SELECT id, code, label, vat_rate FROM status_definitions "
            "WHERE code IN (:raw, :code) ORDER BY id",
            raw=raw,
            code=code,
        )
        raw_rows = [row for row in rows if row["code"] == raw]
        target_rows = [row for row in rows if row["code"] == code]
        if len(raw_rows) > 1 or len(target_rows) > 1 or (raw_rows and target_rows):
            _fail(f"Zielkonflikt oder Duplikat bei AFF '{code}'.")
        if raw_rows:
            row = raw_rows[0]
        elif target_rows:
            row = target_rows[0]
        else:
            _fail(f"AFF-Definition '{raw}' und Ziel '{code}' fehlen.")
        plans.append({
            "id": row["id"],
            "old_code": row["code"],
            "code": code,
            "label": label,
            "vat_rate": row["vat_rate"],
            "update": row["code"] != code or row["label"] != label,
        })
    return plans


def _plan_students(bind):
    codes = tuple(STUDENT_ALIASES) + tuple(STUDENT_ALIASES.values())
    placeholders = ",".join(f":code{i}" for i in range(len(codes)))
    params = {f"code{i}": code for i, code in enumerate(codes)}
    rows = _rows(
        bind,
        "SELECT id, period_id, status_code, height_m, price_eur, ku_credit_payout_basis "
        f"FROM billing_price WHERE period_id = 2 AND status_code IN ({placeholders}) "
        "ORDER BY id",
        **params,
    )
    groups = {}
    for row in rows:
        key = (_student_code(row["status_code"]), int(row["height_m"]))
        groups.setdefault(key, []).append(row)

    deletes = []
    canonical = {}
    for (code, _height), items in groups.items():
        aliases = [row for row in items if row["status_code"] in STUDENT_ALIASES]
        targets = [row for row in items if row["status_code"] == code]
        if aliases:
            if len(targets) != 1:
                _fail(f"Kanonische Preiszeile fehlt oder ist mehrdeutig: '{code}'.")
            target = targets[0]
            for row in aliases:
                if not _same_price(row, target):
                    _fail(f"Preis-/KU-Konflikt bei '{code}' / {_height} m.")
                deletes.append(row)
            canonical[target["id"]] = dict(target)
        remaining = [row for row in items if row not in deletes]
        if len(remaining) > 1:
            _fail(f"Kanonisches Preisduplikat bleibt bei '{code}' / {_height} m.")
    return deletes, canonical


def _plan_tdv(bind):
    planned = {}
    for table, column in (
        ("status_definitions", "code"),
        ("billing_price", "status_code"),
        ("billing_orga_rule", "status_code"),
    ):
        planned[table] = [
            dict(row) for row in _rows(bind, f"SELECT * FROM {table} ORDER BY id")
            if _is_tdv(row[column])
        ]
    return planned


def _assert_no_fk_references(bind, planned_ids) -> None:
    inspector = sa.inspect(bind)
    for table in inspector.get_table_names():
        for fk in inspector.get_foreign_keys(table):
            referred = fk.get("referred_table")
            ids = planned_ids.get(referred)
            if not ids or fk.get("referred_columns") != ["id"]:
                continue
            columns = fk.get("constrained_columns") or []
            if len(columns) != 1:
                _fail(f"Zusammengesetzter Fremdschlüssel auf {referred} nicht prüfbar.")
            column = columns[0]
            params = {f"id{i}": value for i, value in enumerate(ids)}
            placeholders = ",".join(f":id{i}" for i in range(len(ids)))
            count = bind.execute(
                sa.text(
                    f'SELECT COUNT(*) FROM "{table}" WHERE "{column}" '
                    f"IN ({placeholders})"
                ),
                params,
            ).scalar_one()
            if count:
                _fail(f"{count} Fremdschlüsselreferenzen {table}.{column} auf {referred}.")


def _contains_aff_raw(value) -> bool:
    if value is None:
        return False
    text = str(value)
    return any(code in text for code in AFF_RAW_CODES)


def _assert_code_references(bind, tdv_status_ids) -> None:
    for row in _rows(
        bind,
        "SELECT id, status_code, status_definition_id, "
        "pricing_special_status_name_snapshot FROM load_entry",
    ):
        if (
            _is_tdv(row["status_code"])
            or _is_tdv(row["pricing_special_status_name_snapshot"])
            or row["status_definition_id"] in tdv_status_ids
            or _contains_aff_raw(row["status_code"])
        ):
            _fail(f"LoadEntry-Referenz ID {row['id']}.")

    for row in _rows(
        bind,
        "SELECT i.id, i.description, i.manual_position_code, "
        "i.pricing_special_status_name_snapshot, e.status_code AS entry_status_code "
        "FROM invoice_item i LEFT JOIN load_entry e ON e.id = i.load_entry_id",
    ):
        values = (
            row["description"], row["manual_position_code"],
            row["pricing_special_status_name_snapshot"], row["entry_status_code"],
        )
        if any(_is_tdv(value) or _contains_aff_raw(value) for value in values):
            _fail(f"Rechnungsreferenz invoice_item ID {row['id']}.")

    for row in _rows(bind, "SELECT id, code, name, student_status FROM course"):
        if any(
            _is_tdv(row[column]) or _contains_aff_raw(row[column])
            for column in ("code", "name", "student_status")
        ):
            _fail(f"Kursreferenz ID {row['id']}.")

    for row in _rows(bind, "SELECT id, name FROM pricing_special_status"):
        if _is_tdv(row["name"]) or _contains_aff_raw(row["name"]):
            _fail(f"Sonderstatusreferenz ID {row['id']}.")


def _apply_aff(bind, plans) -> None:
    for row in plans:
        if not row["update"]:
            continue
        result = bind.execute(
            sa.text(
                "UPDATE status_definitions SET code = :code, label = :label "
                "WHERE id = :id AND code = :old_code"
            ),
            row,
        )
        if result.rowcount != 1:
            _fail(f"AFF-Definition ID {row['id']} wurde parallel verändert.")


def _delete_row(bind, table: str, row) -> None:
    column = "code" if table == "status_definitions" else "status_code"
    result = bind.execute(
        sa.text(f"DELETE FROM {table} WHERE id = :id AND {column} = :code"),
        {"id": row["id"], "code": row[column]},
    )
    if result.rowcount != 1:
        _fail(f"Datensatz {table} ID {row['id']} wurde parallel verändert.")


def _postcheck(bind, aff_plans, canonical, before_counts, delete_counts) -> None:
    for table, before in before_counts.items():
        after = bind.execute(sa.text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
        expected = before - delete_counts.get(table, 0)
        if after != expected:
            _fail(f"Unerwarteter Bestand {table}: {after} statt {expected}.")

    for plan in aff_plans:
        rows = _rows(
            bind,
            "SELECT code, label, vat_rate FROM status_definitions WHERE id = :id",
            id=plan["id"],
        )
        if len(rows) != 1:
            _fail(f"AFF-Definition ID {plan['id']} fehlt nach der Migration.")
        row = rows[0]
        if (
            row["code"] != plan["code"]
            or row["label"] != plan["label"]
            or _decimal(row["vat_rate"]) != _decimal(plan["vat_rate"])
        ):
            _fail(f"AFF-Zielwert oder MwSt-Abweichung ID {plan['id']}.")

    for row_id, expected in canonical.items():
        rows = _rows(bind, "SELECT * FROM billing_price WHERE id = :id", id=row_id)
        if len(rows) != 1 or not _same_price(rows[0], expected):
            _fail(f"Kanonische Preiszeile ID {row_id} wurde verändert.")

    for table, column in (
        ("status_definitions", "code"),
        ("billing_price", "status_code"),
        ("billing_orga_rule", "status_code"),
    ):
        for row in _rows(bind, f"SELECT {column} FROM {table}"):
            if _is_tdv(row[column]):
                _fail(f"TD-Vereins-SchirmRest in {table}.")

    for row in _rows(
        bind,
        "SELECT status_code FROM billing_price WHERE period_id = 2",
    ):
        if row["status_code"] in STUDENT_ALIASES:
            _fail("Schüler-Aliaspreis blieb in Periode 2 erhalten.")


def upgrade() -> None:
    bind = op.get_bind()
    aff_plans = _plan_aff(bind)
    student_deletes, canonical = _plan_students(bind)
    tdv = _plan_tdv(bind)

    planned_ids = {
        "status_definitions": [
            row["id"] for row in aff_plans if row["update"]
        ] + [row["id"] for row in tdv["status_definitions"]],
        "billing_price": [row["id"] for row in student_deletes]
        + [row["id"] for row in tdv["billing_price"]],
        "billing_orga_rule": [row["id"] for row in tdv["billing_orga_rule"]],
    }
    has_changes = any(planned_ids.values()) or any(
        row["update"] for row in aff_plans
    )
    if has_changes:
        _assert_no_fk_references(bind, planned_ids)
        _assert_code_references(
            bind,
            {row["id"] for row in tdv["status_definitions"]},
        )

    tables = ("status_definitions", "billing_price", "billing_orga_rule")
    before_counts = {
        table: bind.execute(sa.text(f"SELECT COUNT(*) FROM {table}")).scalar_one()
        for table in tables
    }
    delete_counts = {
        "status_definitions": len(tdv["status_definitions"]),
        "billing_price": len(student_deletes) + len(tdv["billing_price"]),
        "billing_orga_rule": len(tdv["billing_orga_rule"]),
    }

    _apply_aff(bind, aff_plans)
    for row in student_deletes:
        _delete_row(bind, "billing_price", row)
    for table in tables:
        for row in tdv[table]:
            _delete_row(bind, table, row)

    _postcheck(bind, aff_plans, canonical, before_counts, delete_counts)


def downgrade() -> None:
    raise RuntimeError(
        "A2.2 ist nicht automatisch umkehrbar. "
        "Die geprüfte Sicherung ist für eine Wiederherstellung zu verwenden."
    )
