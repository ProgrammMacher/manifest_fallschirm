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
    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("invoice_item")}
    has_fk = any(
        fk["constrained_columns"] == ["pricing_special_status_id"]
        and fk["referred_table"] == "pricing_special_status"
        for fk in inspector.get_foreign_keys("invoice_item")
    )
    with op.batch_alter_table("invoice_item") as batch_op:
        if "pricing_special_status_id" not in columns:
            batch_op.add_column(sa.Column("pricing_special_status_id", sa.Integer(), nullable=True))
        if "pricing_special_status_name_snapshot" not in columns:
            batch_op.add_column(
                sa.Column("pricing_special_status_name_snapshot", sa.String(length=100), nullable=True)
            )
        if not has_fk:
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
        if_not_exists=True,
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
            WHERE invoice_item.pricing_special_status_id IS NULL
              AND invoice_item.load_entry_id IS NOT NULL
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
    foreign_keys = sa.inspect(op.get_bind()).get_foreign_keys("invoice_item")
    with op.batch_alter_table("invoice_item") as batch_op:
        if any(fk["name"] == "fk_invoice_item_pricing_special_status_id" for fk in foreign_keys):
            batch_op.drop_constraint(
                "fk_invoice_item_pricing_special_status_id",
                type_="foreignkey",
            )
        batch_op.drop_column("pricing_special_status_name_snapshot")
        batch_op.drop_column("pricing_special_status_id")
