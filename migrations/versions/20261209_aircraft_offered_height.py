"""Add per-aircraft offered jump heights (UI filter).

Revision ID: 20261209_aircraft_offered_height
Revises: 20261208_invoice_number_per_year

Reine UI-Auswahlhilfe: welche Absprunghöhen im Load-Editor für dieses
Aircraft angeboten werden. Es werden KEINE bestehenden Loads, Rechnungen
oder Statistikdaten verändert. Ohne Einträge gilt "alle Höhen angeboten".
"""

from alembic import op
import sqlalchemy as sa


revision = "20261209_aircraft_offered_height"
down_revision = "20261208_invoice_number_per_year"
branch_labels = None
depends_on = None


TABLE_NAME = "aircraft_offered_height"


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if TABLE_NAME in inspector.get_table_names():
        return

    op.create_table(
        TABLE_NAME,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("aircraft_id", sa.Integer(), sa.ForeignKey("aircraft.id"), nullable=False),
        sa.Column("height_m", sa.Integer(), nullable=False),
        sa.UniqueConstraint(
            "aircraft_id",
            "height_m",
            name="uq_aircraft_offered_height",
        ),
    )
    op.create_index(
        "ix_aircraft_offered_height_aircraft_id",
        TABLE_NAME,
        ["aircraft_id"],
    )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    if TABLE_NAME in inspector.get_table_names():
        op.drop_table(TABLE_NAME)
