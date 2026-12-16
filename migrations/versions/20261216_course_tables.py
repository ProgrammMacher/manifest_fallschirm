"""Add Ausbildungskurs tables (course, course_price).

Revision ID: 20261216_course_tables
Revises: 20261209_aircraft_offered_height

Phase 1 (Ausbildungskurse): reine Stammdaten-Tabellen.
- `course`: Kursdefinition (Kennung, Name, enthaltene Sprünge, Schülerstatus,
  Aktiv-Flag, Sortierung). Statische Fachdaten; KEINE Kontingentlogik.
- `course_price`: Pauschalpreis + MwSt je Preisperiode (BillingPricePeriod),
  unabhängig von der Absprunghöhe.

Es werden KEINE bestehenden Tabellen/Spalten/Daten verändert. Rechnungen,
Loads und historische Daten bleiben unberührt.
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "20261216_course_tables"
down_revision = "20261209_aircraft_offered_height"
branch_labels = None
depends_on = None


COURSE_TABLE = "course"
COURSE_PRICE_TABLE = "course_price"


def upgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())

    if COURSE_TABLE not in existing_tables:
        op.create_table(
            COURSE_TABLE,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("code", sa.String(length=20), nullable=False),
            sa.Column("name", sa.String(length=100), nullable=False),
            sa.Column("jumps", sa.Integer(), nullable=False),
            sa.Column("student_status", sa.String(length=50), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False),
            sa.Column("sort_order", sa.Integer(), nullable=False),
        )
        # code ist eindeutig und indiziert -> ein UNIQUE INDEX (modellkonform).
        op.create_index(
            "ix_course_code",
            COURSE_TABLE,
            ["code"],
            unique=True,
        )

    if COURSE_PRICE_TABLE not in existing_tables:
        op.create_table(
            COURSE_PRICE_TABLE,
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "period_id",
                sa.Integer(),
                sa.ForeignKey("billing_price_period.id"),
                nullable=False,
            ),
            sa.Column(
                "course_id",
                sa.Integer(),
                sa.ForeignKey("course.id"),
                nullable=False,
            ),
            sa.Column("price_eur", sa.Numeric(10, 2), nullable=False),
            sa.Column("vat_rate", sa.Numeric(5, 2), nullable=False),
            sa.UniqueConstraint(
                "period_id",
                "course_id",
                name="uq_course_price_period_course",
            ),
        )
        op.create_index(
            "ix_course_price_period_id",
            COURSE_PRICE_TABLE,
            ["period_id"],
        )
        op.create_index(
            "ix_course_price_course_id",
            COURSE_PRICE_TABLE,
            ["course_id"],
        )


def downgrade() -> None:
    inspector = sa.inspect(op.get_bind())
    existing_tables = set(inspector.get_table_names())

    if COURSE_PRICE_TABLE in existing_tables:
        price_indexes = {idx["name"] for idx in inspector.get_indexes(COURSE_PRICE_TABLE)}
        if "ix_course_price_period_id" in price_indexes:
            op.drop_index("ix_course_price_period_id", table_name=COURSE_PRICE_TABLE)
        if "ix_course_price_course_id" in price_indexes:
            op.drop_index("ix_course_price_course_id", table_name=COURSE_PRICE_TABLE)
        op.drop_table(COURSE_PRICE_TABLE)

    if COURSE_TABLE in existing_tables:
        course_indexes = {idx["name"] for idx in inspector.get_indexes(COURSE_TABLE)}
        if "ix_course_code" in course_indexes:
            op.drop_index("ix_course_code", table_name=COURSE_TABLE)
        op.drop_table(COURSE_TABLE)
