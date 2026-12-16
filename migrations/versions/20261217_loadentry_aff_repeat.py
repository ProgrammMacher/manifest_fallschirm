"""Add load_entry.is_aff_repeat (AFF-Wiederholungskennzeichen).

Revision ID: 20261217_loadentry_aff_repeat
Revises: 20261216_course_tables

Phase 1 (AFF-Korrektur): Einheitliche AFF-Logik ohne zusätzliche Status/Preise.
- `Schueler-Aff-1` / `Schueler-Aff-2` gelten sowohl für reguläre Kurssprünge als
  auch für kostenpflichtige Wiederholungen.
- `is_aff_repeat` unterscheidet: False = regulärer Kurssprung (Kontingent),
  True = kostenpflichtige Wiederholung (kein Kontingent).
- Bestehende Datensätze erhalten den Standardwert 0 (regulär). Das ist KEINE
  nachträgliche fachliche Bewertung historischer AFF-Sprünge.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20261217_loadentry_aff_repeat"
down_revision = "20261216_course_tables"
branch_labels = None
depends_on = None


TABLE_NAME = "load_entry"
COLUMN_NAME = "is_aff_repeat"


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if TABLE_NAME not in inspector.get_table_names():
        return
    columns = {col["name"] for col in inspector.get_columns(TABLE_NAME)}
    if COLUMN_NAME in columns:
        return
    op.add_column(
        TABLE_NAME,
        sa.Column(COLUMN_NAME, sa.Boolean(), nullable=False, server_default="0"),
    )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if TABLE_NAME not in inspector.get_table_names():
        return
    columns = {col["name"] for col in inspector.get_columns(TABLE_NAME)}
    if COLUMN_NAME not in columns:
        return
    # SQLite: Spalte per Batch-Modus entfernen (ohne Datenverlust anderer Spalten).
    with op.batch_alter_table(TABLE_NAME) as batch_op:
        batch_op.drop_column(COLUMN_NAME)
