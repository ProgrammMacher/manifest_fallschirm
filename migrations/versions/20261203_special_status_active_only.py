"""Remove legacy archive state from pricing special statuses.

Revision ID: 20261203_special_status_active_only
Revises: 20261202_invoice_special
"""

from alembic import op
import sqlalchemy as sa


revision = "20261203_special_status_active_only"
down_revision = "20261202_invoice_special"
branch_labels = None
depends_on = None


_TABLE_NAME = "pricing_special_status"
_ARCHIVE_CONSTRAINT = "ck_pricing_special_status_archived_inactive"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _TABLE_NAME not in inspector.get_table_names():
        return

    column_names = {
        column["name"] for column in inspector.get_columns(_TABLE_NAME)
    }
    archive_constraints = [
        constraint
        for constraint in inspector.get_check_constraints(_TABLE_NAME)
        if constraint.get("name") == _ARCHIVE_CONSTRAINT
        or "is_archived" in (constraint.get("sqltext") or "").lower()
    ]
    archive_indexes = [
        index
        for index in inspector.get_indexes(_TABLE_NAME)
        if "is_archived" in (index.get("column_names") or [])
    ]

    if (
        "is_archived" not in column_names
        and not archive_constraints
        and not archive_indexes
    ):
        return

    if "is_archived" in column_names:
        op.execute(
            sa.text(
                "UPDATE pricing_special_status "
                "SET is_active = 0 WHERE is_archived = 1"
            )
        )

    with op.batch_alter_table(_TABLE_NAME) as batch_op:
        for index in archive_indexes:
            batch_op.drop_index(index["name"])
        for constraint in archive_constraints:
            if constraint.get("name"):
                batch_op.drop_constraint(constraint["name"], type_="check")
        if "is_archived" in column_names:
            batch_op.drop_column("is_archived")


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if _TABLE_NAME not in inspector.get_table_names():
        return

    column_names = {
        column["name"] for column in inspector.get_columns(_TABLE_NAME)
    }
    if "is_archived" in column_names:
        return

    with op.batch_alter_table(_TABLE_NAME) as batch_op:
        batch_op.add_column(
            sa.Column(
                "is_archived",
                sa.Boolean(),
                server_default=sa.text("0"),
                nullable=False,
            )
        )
        batch_op.create_check_constraint(
            _ARCHIVE_CONSTRAINT,
            "is_archived = 0 OR is_active = 0",
        )
