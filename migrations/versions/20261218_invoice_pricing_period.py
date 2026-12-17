"""Add invoice.pricing_period_id (Preisperiodenzuordnung fuer Kursrechnungen).

Revision ID: 20261218_invoice_pricing_period
Revises: 20261217_loadentry_aff_repeat

Phase 3 (Ergaenzung): Dauerhafte, eindeutige Zuordnung einer Kursrechnung zu der
tatsaechlich verwendeten Preisperiode.

- Additive, nullable Spalte; bestehende Rechnungen erhalten NULL.
- Keine automatische Zuordnung historischer Rechnungen.
- Keine Aenderung an Betraegen, Rechnungsnummern, MwSt. oder Zahlungsinformationen.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20261218_invoice_pricing_period"
down_revision = "20261217_loadentry_aff_repeat"
branch_labels = None
depends_on = None


TABLE_NAME = "invoice"
COLUMN_NAME = "pricing_period_id"
INDEX_NAME = "ix_invoice_pricing_period_id"
FK_NAME = "fk_invoice_pricing_period_id"


def _column_exists(inspector, table: str, column: str) -> bool:
    return column in {col["name"] for col in inspector.get_columns(table)}


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if TABLE_NAME not in inspector.get_table_names():
        return
    if _column_exists(inspector, TABLE_NAME, COLUMN_NAME):
        return
    # SQLite: Spalte + FK + Index in einem Batch (Tabellen-Neuerstellung).
    with op.batch_alter_table(TABLE_NAME) as batch_op:
        batch_op.add_column(sa.Column(COLUMN_NAME, sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            FK_NAME, "billing_price_period", [COLUMN_NAME], ["id"]
        )
        batch_op.create_index(INDEX_NAME, [COLUMN_NAME], unique=False)


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if TABLE_NAME not in inspector.get_table_names():
        return
    if not _column_exists(inspector, TABLE_NAME, COLUMN_NAME):
        return
    index_names = {ix.get("name") for ix in inspector.get_indexes(TABLE_NAME)}
    with op.batch_alter_table(TABLE_NAME) as batch_op:
        if INDEX_NAME in index_names:
            batch_op.drop_index(INDEX_NAME)
        # Das Entfernen der Spalte entfernt zugleich die FK-Constraint.
        batch_op.drop_column(COLUMN_NAME)
