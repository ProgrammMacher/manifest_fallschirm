"""Add load_entry.is_aff_single (einzelner kostenpflichtiger AFF-Sprung).

Revision ID: 20261219_loadentry_aff_single
Revises: 20261218_invoice_pricing_period

Phase 7 correction: Drei AFF-Sprungarten sauber unterscheiden.
- is_aff_repeat=False, is_aff_single=NULL/False -> regulaerer AFF-Kurssprung (0 EUR)
- is_aff_repeat=True,  is_aff_single=NULL/False -> AFF-Wiederholung mit Kurs (Matrixpreis)
- is_aff_repeat=False, is_aff_single=True        -> einzelner AFF-Sprung ohne Kurs (Matrixpreis)

Bestandseintraege erhalten NULL (keine Umklassifizierung historischer Daten).
Keine Aenderung an Rechnungen/Loads ausser der additiven Spalte.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20261219_loadentry_aff_single"
down_revision = "20261218_invoice_pricing_period"
branch_labels = None
depends_on = None


TABLE_NAME = "load_entry"
COLUMN_NAME = "is_aff_single"


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if TABLE_NAME not in inspector.get_table_names():
        return
    columns = {col["name"] for col in inspector.get_columns(TABLE_NAME)}
    if COLUMN_NAME in columns:
        return
    op.add_column(TABLE_NAME, sa.Column(COLUMN_NAME, sa.Boolean(), nullable=True))


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if TABLE_NAME not in inspector.get_table_names():
        return
    columns = {col["name"] for col in inspector.get_columns(TABLE_NAME)}
    if COLUMN_NAME not in columns:
        return
    with op.batch_alter_table(TABLE_NAME) as batch_op:
        batch_op.drop_column(COLUMN_NAME)
