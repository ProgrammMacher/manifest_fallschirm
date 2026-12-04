"""Add membership contribution data.

Revision ID: 20261206_membership_data
Revises: 20261205_legacy_archive_payload
"""

from alembic import op
import sqlalchemy as sa


revision = "20261206_membership_data"
down_revision = "20261205_legacy_archive_payload"
branch_labels = None
depends_on = None


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    additions = {
        "person": [
            sa.Column("membership_type", sa.String(10), nullable=True),
            sa.Column("membership_since", sa.Date(), nullable=True),
        ],
        "billing_price_period": [
            sa.Column("membership_fee_normal", sa.Numeric(10, 2), nullable=True),
            sa.Column("membership_fee_reduced", sa.Numeric(10, 2), nullable=True),
        ],
        "invoice": [
            sa.Column("document_type", sa.String(20), nullable=False, server_default="invoice"),
            sa.Column("membership_year", sa.Integer(), nullable=True),
            sa.Column("membership_type_snapshot", sa.String(10), nullable=True),
            sa.Column("membership_months", sa.Integer(), nullable=True),
        ],
    }
    for table, columns in additions.items():
        existing = {column["name"] for column in inspector.get_columns(table)}
        for column in columns:
            if column.name not in existing:
                op.add_column(table, column)

    op.execute(
        sa.text(
            "UPDATE person SET membership_type = 'normal' "
            "WHERE is_member = 1 AND (membership_type IS NULL OR membership_type = '')"
        )
    )
    op.execute(
        sa.text(
            "UPDATE person SET membership_since = '2027-01-01' "
            "WHERE is_member = 1 AND (membership_since IS NULL OR membership_since = '')"
        )
    )


def downgrade() -> None:
    # Preserve membership data if an older version of the application is restored.
    pass
