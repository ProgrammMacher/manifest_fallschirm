"""Invoice numbers restart in every invoice year.

Revision ID: 20261208_invoice_number_per_year
Revises: 20261207_invoice_year

Der bisherige globale Unique-Index auf invoice.seq_number wird durch einen normalen
Index gleichen Namens ersetzt. Die Eindeutigkeit gilt nur noch je Rechnungsjahr
(Unique-Index ux_invoice_year_seq auf invoice_year + seq_number).

Es werden keine Rechnungsdaten veraendert: weder id, seq_number noch invoice_year
bestehender Rechnungen. Nur fuer nummerierte Rechnungen ohne Jahr (z. B. zwischen
zwei Anwendungsstaenden finalisiert) wird das Jahr wie in 20261207 aus created_at
abgeleitet.
"""

from alembic import op
import sqlalchemy as sa


revision = "20261208_invoice_number_per_year"
down_revision = "20261207_invoice_year"
branch_labels = None
depends_on = None

SEQ_INDEX = "ix_invoice_seq_number"
YEAR_SEQ_INDEX = "ux_invoice_year_seq"


def _indexes(bind) -> dict:
    return {index["name"]: index for index in sa.inspect(bind).get_indexes("invoice")}


def upgrade() -> None:
    bind = op.get_bind()

    op.execute(
        sa.text(
            "UPDATE invoice "
            "SET invoice_year = CAST(strftime('%Y', created_at) AS INTEGER) "
            "WHERE seq_number IS NOT NULL AND invoice_year IS NULL"
        )
    )

    # Die neue Eindeutigkeit (Jahr, Nummer) muss gelten, bevor die globale entfaellt.
    if YEAR_SEQ_INDEX not in _indexes(bind):
        op.create_index(YEAR_SEQ_INDEX, "invoice", ["invoice_year", "seq_number"], unique=True)

    current = _indexes(bind).get(SEQ_INDEX)
    if current is not None and current.get("unique"):
        op.drop_index(SEQ_INDEX, table_name="invoice")
        current = None
    if current is None:
        op.create_index(SEQ_INDEX, "invoice", ["seq_number"], unique=False)


def downgrade() -> None:
    bind = op.get_bind()
    duplicates = bind.execute(
        sa.text(
            "SELECT COUNT(*) FROM ("
            "SELECT seq_number FROM invoice WHERE seq_number IS NOT NULL "
            "GROUP BY seq_number HAVING COUNT(*) > 1)"
        )
    ).scalar()
    if duplicates:
        raise RuntimeError(
            "Downgrade nicht moeglich: Rechnungsnummern kommen in mehreren Rechnungsjahren "
            f"mehrfach vor ({duplicates} Nummern). Der globale Unique-Index kann nicht "
            "wiederhergestellt werden."
        )
    current = _indexes(bind).get(SEQ_INDEX)
    if current is not None and not current.get("unique"):
        op.drop_index(SEQ_INDEX, table_name="invoice")
        current = None
    if current is None:
        op.create_index(SEQ_INDEX, "invoice", ["seq_number"], unique=True)
