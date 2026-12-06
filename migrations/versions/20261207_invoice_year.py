"""Add invoice.invoice_year (Rechnungsjahr).

Revision ID: 20261207_invoice_year
Revises: 20261206_membership_data

Phase A: Nur die neue Spalte wird beschrieben. `id`, `seq_number` und alle
Fachdaten bleiben unveraendert. Der bestehende globale Unique-Index auf
`seq_number` bleibt bestehen; zusaetzlich entsteht (invoice_year, seq_number).
Entwuerfe (ohne seq_number) behalten invoice_year = NULL.
"""

from alembic import op
import sqlalchemy as sa


revision = "20261207_invoice_year"
down_revision = "20261206_membership_data"
branch_labels = None
depends_on = None

INDEX_NAME = "ux_invoice_year_seq"


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)

    columns = {column["name"] for column in inspector.get_columns("invoice")}
    if "invoice_year" not in columns:
        op.add_column("invoice", sa.Column("invoice_year", sa.Integer(), nullable=True))

    # Jahr der bestehenden, nummerierten Rechnungen = Jahr von created_at
    # (dasselbe Jahr, das bisher auf PDF, Label und Verwendungszweck steht).
    op.execute(
        sa.text(
            "UPDATE invoice "
            "SET invoice_year = CAST(strftime('%Y', created_at) AS INTEGER) "
            "WHERE seq_number IS NOT NULL AND invoice_year IS NULL"
        )
    )

    missing = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM invoice "
            "WHERE seq_number IS NOT NULL AND invoice_year IS NULL"
        )
    ).scalar()
    if missing:
        raise RuntimeError(
            f"invoice_year konnte fuer {missing} nummerierte Rechnungen nicht bestimmt werden."
        )

    existing_indexes = {index["name"] for index in sa.inspect(bind).get_indexes("invoice")}
    if INDEX_NAME not in existing_indexes:
        op.create_index(INDEX_NAME, "invoice", ["invoice_year", "seq_number"], unique=True)


def downgrade() -> None:
    # Nur den neuen Index entfernen. Die Spalte bleibt erhalten, damit beim
    # Zurueckspielen einer aelteren Anwendungsversion keine Daten verloren gehen.
    existing_indexes = {index["name"] for index in sa.inspect(op.get_bind()).get_indexes("invoice")}
    if INDEX_NAME in existing_indexes:
        op.drop_index(INDEX_NAME, table_name="invoice")
