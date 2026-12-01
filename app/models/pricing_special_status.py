from decimal import Decimal

from app import db


class PricingSpecialStatus(db.Model):
    __tablename__ = "pricing_special_status"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False, unique=True)
    description = db.Column(db.String(255), nullable=True)
    is_active = db.Column(
        db.Boolean,
        nullable=False,
        default=True,
        server_default="1",
        index=True,
    )
    price_rows = db.relationship(
        "PricingSpecialStatusPrice",
        back_populates="special_status",
        cascade="save-update, merge",
        lazy="selectin",
    )
    load_entries = db.relationship(
        "LoadEntry",
        back_populates="pricing_special_status",
        cascade="save-update, merge",
        lazy="selectin",
    )

class PricingSpecialStatusPrice(db.Model):
    __tablename__ = "pricing_special_status_price"

    id = db.Column(db.Integer, primary_key=True)
    period_id = db.Column(
        db.Integer,
        db.ForeignKey("billing_price_period.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    special_status_id = db.Column(
        db.Integer,
        db.ForeignKey("pricing_special_status.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    height_m = db.Column(db.Integer, nullable=False)
    price_eur = db.Column(db.Numeric(10, 2), nullable=False, default=Decimal("0.00"))

    period = db.relationship("BillingPricePeriod")
    special_status = db.relationship(
        "PricingSpecialStatus",
        back_populates="price_rows",
    )

    __table_args__ = (
        db.UniqueConstraint(
            "period_id",
            "special_status_id",
            "height_m",
            name="uq_special_status_price_period_height",
        ),
    )
