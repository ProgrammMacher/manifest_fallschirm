from app import db, now_local


class InvoicePaymentReminder(db.Model):
    __tablename__ = "invoice_payment_reminder"

    id = db.Column(db.Integer, primary_key=True)
    invoice_id = db.Column(
        db.Integer,
        db.ForeignKey("invoice.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sent_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: now_local().replace(tzinfo=None),
        index=True,
    )
    recipient = db.Column(db.String(255), nullable=False)
    cc_recipients = db.Column(db.Text, nullable=True)
    subject = db.Column(db.String(255), nullable=False)
    message_id = db.Column(db.String(255), nullable=True)
    sent_by = db.Column(db.String(100), nullable=True)
