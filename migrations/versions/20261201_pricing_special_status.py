"""Add separate pricing special statuses and period prices.

Revision ID: 20261201_pricing_special
Revises: 20261126_add_payment_reminders, 20260504_add_fuel_required_to_load
"""

from alembic import op
import sqlalchemy as sa


revision = "20261201_pricing_special"
down_revision = (
    "20261126_add_payment_reminders",
    "20260504_add_fuel_required_to_load",
)
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "pricing_special_status",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("description", sa.String(length=255), nullable=True),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("1"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
        if_not_exists=True,
    )
    op.create_index(
        "ix_pricing_special_status_is_active",
        "pricing_special_status",
        ["is_active"],
        unique=False,
        if_not_exists=True,
    )

    op.create_table(
        "pricing_special_status_price",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("period_id", sa.Integer(), nullable=False),
        sa.Column("special_status_id", sa.Integer(), nullable=False),
        sa.Column("height_m", sa.Integer(), nullable=False),
        sa.Column(
            "price_eur",
            sa.Numeric(precision=10, scale=2),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["period_id"],
            ["billing_price_period.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["special_status_id"],
            ["pricing_special_status.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "period_id",
            "special_status_id",
            "height_m",
            name="uq_special_status_price_period_height",
        ),
        if_not_exists=True,
    )
    op.create_index(
        "ix_pricing_special_status_price_period_id",
        "pricing_special_status_price",
        ["period_id"],
        unique=False,
        if_not_exists=True,
    )
    op.create_index(
        "ix_pricing_special_status_price_special_status_id",
        "pricing_special_status_price",
        ["special_status_id"],
        unique=False,
        if_not_exists=True,
    )

    inspector = sa.inspect(op.get_bind())
    columns = {column["name"] for column in inspector.get_columns("load_entry")}
    foreign_keys = inspector.get_foreign_keys("load_entry")
    has_fk = any(
        fk["constrained_columns"] == ["pricing_special_status_id"]
        and fk["referred_table"] == "pricing_special_status"
        for fk in foreign_keys
    )
    with op.batch_alter_table("load_entry") as batch_op:
        if "pricing_special_status_id" not in columns:
            batch_op.add_column(sa.Column("pricing_special_status_id", sa.Integer(), nullable=True))
        if "pricing_special_status_name_snapshot" not in columns:
            batch_op.add_column(sa.Column("pricing_special_status_name_snapshot", sa.String(length=100), nullable=True))
        if "pricing_special_status_price_snapshot_eur" not in columns:
            batch_op.add_column(sa.Column("pricing_special_status_price_snapshot_eur", sa.Numeric(precision=10, scale=2), nullable=True))
        if not has_fk:
            batch_op.create_foreign_key(
                "fk_load_entry_pricing_special_status_id",
                "pricing_special_status",
                ["pricing_special_status_id"],
                ["id"],
                ondelete="RESTRICT",
            )
    op.create_index(
        "ix_load_entry_pricing_special_status_id",
        "load_entry",
        ["pricing_special_status_id"],
        unique=False,
        if_not_exists=True,
    )


def downgrade() -> None:
    op.drop_index("ix_load_entry_pricing_special_status_id", table_name="load_entry")
    with op.batch_alter_table("load_entry") as batch_op:
        batch_op.drop_constraint(
            "fk_load_entry_pricing_special_status_id",
            type_="foreignkey",
        )
        batch_op.drop_column("pricing_special_status_price_snapshot_eur")
        batch_op.drop_column("pricing_special_status_name_snapshot")
        batch_op.drop_column("pricing_special_status_id")

    op.drop_index(
        "ix_pricing_special_status_price_special_status_id",
        table_name="pricing_special_status_price",
    )
    op.drop_index(
        "ix_pricing_special_status_price_period_id",
        table_name="pricing_special_status_price",
    )
    op.drop_table("pricing_special_status_price")
    op.drop_index("ix_pricing_special_status_is_active", table_name="pricing_special_status")
    op.drop_table("pricing_special_status")
