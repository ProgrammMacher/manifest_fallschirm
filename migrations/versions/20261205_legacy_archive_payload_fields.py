"""Add archive and payload fields missing from older databases.

Revision ID: 20261205_legacy_archive_payload
Revises: 20261204_aircraft_payload
"""

from alembic import op
import sqlalchemy as sa


revision = "20261205_legacy_archive_payload"
down_revision = "20261204_aircraft_payload"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    tables = set(inspector.get_table_names())
    additions = {
        "aircraft": [
            sa.Column("deleted_at", sa.DateTime(), nullable=True),
            sa.Column("deleted_reason", sa.String(255), nullable=True),
        ],
        "flugplatz": [
            sa.Column("active", sa.Boolean(), nullable=False, server_default="1"),
            sa.Column("deleted_at", sa.DateTime(), nullable=True),
            sa.Column("deleted_reason", sa.String(255), nullable=True),
        ],
        "load": [sa.Column("max_payload_kg", sa.Float(), nullable=True)],
        "load_entry": [sa.Column("payload_kg", sa.Float(), nullable=True)],
    }
    for table, columns in additions.items():
        if table not in tables:
            continue
        existing = {column["name"] for column in inspector.get_columns(table)}
        for column in columns:
            if column.name not in existing:
                op.add_column(table, column)


def downgrade() -> None:
    # These columns also existed before this revision on many installations.
    pass
