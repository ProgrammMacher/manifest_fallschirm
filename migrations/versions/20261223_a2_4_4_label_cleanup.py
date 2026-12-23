"""A2.4.4: Vier sichtbare Statuslabels vereinheitlichen.

Revision ID: 20261223_a2_4_4_label_cleanup
Revises: 20261223_a2_status_cleanup

Ausschließlich label-Werte der vier freigegebenen Statusdefinitionen.
Codes, IDs, MwSt und alle übrigen Daten bleiben unverändert. Bereits
korrigierte Labels sind ein No-op; unerwartete Ausgangslabels brechen ab.
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "20261223_a2_4_4_label_cleanup"
down_revision = "20261223_a2_status_cleanup"
branch_labels = None
depends_on = None

LABEL_ROWS = (
    (7, "Video", "Videomann", "Video"),
    (16, "Miete Verein", "Miete Fallschirm Verein (max. 45 €/Tag)", "Fallschirmmiete Verein"),
    (17, "Miete Gast", "Miete Fallschirm Gast (max. 60 €/Tag)", "Fallschirmmiete Gast"),
    (
        18,
        "Miete Tandemmaster",
        "Miete Fallschirm Tandemmaster (ohne Maximalgrenze)",
        "Fallschirmmiete Tandemmaster",
    ),
)


def _apply_labels(bind, *, reverse: bool) -> None:
    for row_id, code, old_label, new_label in LABEL_ROWS:
        expected_label, target_label = (
            (new_label, old_label) if reverse else (old_label, new_label)
        )
        row = bind.execute(
            sa.text("SELECT code, label FROM status_definitions WHERE id = :row_id"),
            {"row_id": row_id},
        ).mappings().first()
        if row is None:
            raise RuntimeError(f"A2.4.4 abgebrochen: Statusdefinition ID {row_id} fehlt.")
        if row["code"] != code:
            raise RuntimeError(
                f"A2.4.4 abgebrochen: ID {row_id} hat Code {row['code']!r} statt {code!r}."
            )
        if row["label"] == target_label:
            continue
        if row["label"] != expected_label:
            raise RuntimeError(
                f"A2.4.4 abgebrochen: ID {row_id} hat unerwartetes Label {row['label']!r}."
            )
        result = bind.execute(
            sa.text(
                "UPDATE status_definitions SET label = :target_label "
                "WHERE id = :row_id AND code = :code AND label = :expected_label"
            ),
            {
                "target_label": target_label,
                "row_id": row_id,
                "code": code,
                "expected_label": expected_label,
            },
        )
        if result.rowcount != 1:
            raise RuntimeError(
                f"A2.4.4 abgebrochen: Statusdefinition ID {row_id} wurde parallel verändert."
            )


def upgrade() -> None:
    _apply_labels(op.get_bind(), reverse=False)


def downgrade() -> None:
    _apply_labels(op.get_bind(), reverse=True)
