"""Add manual payment reminder configuration and audit history.

Revision ID: 20261126_add_payment_reminders
Revises: 20260903_add_mobile_person_intake_draft
"""

from alembic import op
import sqlalchemy as sa


revision = "20261126_add_payment_reminders"
down_revision = "20260903_add_mobile_person_intake_draft"
branch_labels = None
depends_on = None


REMINDER_SUBJECT = (
    "Zahlungserinnerung fürs Fallschirmspringen vom Dessauer Fallschirmsportverein"
)
REMINDER_BODY = (
    "Liebe/r {first_name} {last_name},\n\n"
    "am {invoice_sent_date} hast Du die Rechnung für die Sprünge {invoice_date} "
    "auf dem Flugplatz {airfield_name} erhalten.\n\n"
    "Vermutlich hast Du die Zahlung lediglich vergessen. Daher senden wir Dir die Rechnung nochmals als PDF-Anlage.\n\n"
    "Bitte begleiche die Rechnung möglichst zeitnah. Fallschirmspringer bezahlen ihre Sprünge doch immer pünktlich.\n\n"
    "(Bitte antworte nicht auf diese E-Mail, da sie automatisiert generiert wurde. Ggf. Kontakt siehe unten.)\n\n"
    "Viele Grüße aus Dessau"
)


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    table_names = inspector.get_table_names()
    if "invoice" in table_names:
        invoice_columns = {column["name"] for column in inspector.get_columns("invoice")}
        if "email_first_sent_at" not in invoice_columns:
            with op.batch_alter_table("invoice") as batch_op:
                batch_op.add_column(sa.Column("email_first_sent_at", sa.DateTime(), nullable=True))
        op.execute(
            "UPDATE invoice SET email_first_sent_at = email_sent_at "
            "WHERE email_first_sent_at IS NULL AND email_sent_at IS NOT NULL"
        )

    if "billing_config" in table_names:
        columns = {column["name"] for column in inspector.get_columns("billing_config")}
        with op.batch_alter_table("billing_config") as batch_op:
            if "payment_reminder_subject_template" not in columns:
                batch_op.add_column(
                    sa.Column(
                        "payment_reminder_subject_template",
                        sa.String(length=255),
                        nullable=False,
                        server_default=REMINDER_SUBJECT,
                    )
                )
            if "payment_reminder_body_template" not in columns:
                batch_op.add_column(
                    sa.Column(
                        "payment_reminder_body_template",
                        sa.Text(),
                        nullable=False,
                        server_default=REMINDER_BODY,
                    )
                )

    if "invoice_payment_reminder" in inspector.get_table_names():
        return

    op.create_table(
        "invoice_payment_reminder",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("invoice_id", sa.Integer(), nullable=False),
        sa.Column("sent_at", sa.DateTime(), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("recipient", sa.String(length=255), nullable=False),
        sa.Column("cc_recipients", sa.Text(), nullable=True),
        sa.Column("subject", sa.String(length=255), nullable=False),
        sa.Column("message_id", sa.String(length=255), nullable=True),
        sa.Column("sent_by", sa.String(length=100), nullable=True),
        sa.ForeignKeyConstraint(["invoice_id"], ["invoice.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_invoice_payment_reminder_invoice_id",
        "invoice_payment_reminder",
        ["invoice_id"],
        unique=False,
    )
    op.create_index(
        "ix_invoice_payment_reminder_sent_at",
        "invoice_payment_reminder",
        ["sent_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_invoice_payment_reminder_sent_at", table_name="invoice_payment_reminder")
    op.drop_index("ix_invoice_payment_reminder_invoice_id", table_name="invoice_payment_reminder")
    op.drop_table("invoice_payment_reminder")
    with op.batch_alter_table("invoice") as batch_op:
        batch_op.drop_column("email_first_sent_at")
    with op.batch_alter_table("billing_config") as batch_op:
        batch_op.drop_column("payment_reminder_body_template")
        batch_op.drop_column("payment_reminder_subject_template")
