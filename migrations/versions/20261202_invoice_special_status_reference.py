"""Persist special-status usage on invoice items.

Revision ID: 20261202_invoice_special
Revises: 20261201_pricing_special
"""

from alembic import op
import sqlalchemy as sa


revision = "20261202_invoice_special"
down_revision = "20261201_pricing_special"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("invoice_item") as batch_op:
        batch_op.add_column(sa.Column("pricing_special_status_id", sa.Integer(), nullable=True))
        batch_op.add_column(
            sa.Column("pricing_special_status_name_snapshot", sa.String(length=100), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_invoice_item_pricing_special_status_id",
            "pricing_special_status",
            ["pricing_special_status_id"],
            ["id"],
            ondelete="RESTRICT",
        )
    op.create_index(
        "ix_invoice_item_pricing_special_status_id",
        "invoice_item",
        ["pricing_special_status_id"],
        unique=False,
    )

    op.execute(
        sa.text(
            """
            UPDATE invoice_item
            SET pricing_special_status_id = (
                    SELECT load_entry.pricing_special_status_id
                    FROM load_entry
                    WHERE load_entry.id = invoice_item.load_entry_id
                ),
                pricing_special_status_name_snapshot = (
                    SELECT COALESCE(
                        load_entry.pricing_special_status_name_snapshot,
                        pricing_special_status.name
                    )
                    FROM load_entry
                    LEFT JOIN pricing_special_status
                        ON pricing_special_status.id = load_entry.pricing_special_status_id
                    WHERE load_entry.id = invoice_item.load_entry_id
                )
            WHERE invoice_item.load_entry_id IS NOT NULL
              AND EXISTS (
                    SELECT 1
                    FROM load_entry
                    WHERE load_entry.id = invoice_item.load_entry_id
                      AND load_entry.pricing_special_status_id IS NOT NULL
                )
            """
        )
    )


def downgrade() -> None:
    op.drop_index("ix_invoice_item_pricing_special_status_id", table_name="invoice_item")
    with op.batch_alter_table("invoice_item") as batch_op:
        batch_op.drop_constraint(
            "fk_invoice_item_pricing_special_status_id",
            type_="foreignkey",
        )
        batch_op.drop_column("pricing_special_status_name_snapshot")
        batch_op.drop_column("pricing_special_status_id")
