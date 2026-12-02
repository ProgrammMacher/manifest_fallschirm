"""Add an optional payload limit to aircraft.

Revision ID: 20261204_aircraft_payload
Revises: 20261203_special_status_active_only
"""

from alembic import op
import sqlalchemy as sa


revision = "20261204_aircraft_payload"
down_revision = "20261203_special_status_active_only"
branch_labels = None
depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    if "aircraft" not in inspector.get_table_names():
        return
    if "max_payload_kg" not in {column["name"] for column in inspector.get_columns("aircraft")}:
        op.add_column("aircraft", sa.Column("max_payload_kg", sa.Float(), nullable=True))


def downgrade():
    inspector = sa.inspect(op.get_bind())
    if "aircraft" not in inspector.get_table_names():
        return
    if "max_payload_kg" in {column["name"] for column in inspector.get_columns("aircraft")}:
        with op.batch_alter_table("aircraft") as batch_op:
            batch_op.drop_column("max_payload_kg")
