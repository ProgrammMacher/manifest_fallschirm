# C:\manifest_fallschirm\app\models\invoice.py
from decimal import Decimal

from app import db, now_local
now_berlin = now_local  # Alias für Abwärtskompatibilität
from app.models.invoice_item import InvoiceItem
from app.constants import (
    INVOICE_PAYMENT_STATE_OPEN,
    INVOICE_PAYMENT_STATE_PAID,
    INVOICE_PAYMENT_STATE_SEPA_PENDING,
)


class Invoice(db.Model):
    __tablename__ = "invoice"
    __table_args__ = (
        # Eindeutigkeit der Rechnungsnummer je Rechnungsjahr.
        db.Index("ux_invoice_year_seq", "invoice_year", "seq_number", unique=True),
    )

    # Abweichende Rechnungsanschrift (optional, überschreibt Personendaten)
    billing_address_name = db.Column(db.String(200), nullable=True)
    billing_address_street = db.Column(db.String(200), nullable=True)
    billing_address_zip = db.Column(db.String(20), nullable=True)
    billing_address_city = db.Column(db.String(100), nullable=True)
    billing_address_email = db.Column(db.String(200), nullable=True)
    # Leistungsdatum (optional; bei manuellen Rechnungen verpflichtend)
    service_date = db.Column(db.Date, nullable=True)
    # Ueberschrift fuer manuelle Positionsbloecke / Verwendungszweck
    manual_title = db.Column(
        db.String(120),
        nullable=False,
        default="Manuelle Positionen",
        server_default="Manuelle Positionen",
    )

    id = db.Column(db.Integer, primary_key=True)

    # Fortlaufende Rechnungsnummer (unabhängig von DB-id, wird beim Finalisieren vergeben)
    # Rechnungsnummer: beginnt in jedem Rechnungsjahr bei 1. Eindeutig nur zusammen mit
    # invoice_year (Index ux_invoice_year_seq), nicht mehr global.
    seq_number = db.Column(db.Integer, nullable=True, index=True)
    # Rechnungsjahr = Finalisierungsjahr; wird zusammen mit seq_number einmalig vergeben.
    # Entwuerfe: NULL.
    invoice_year = db.Column(db.Integer, nullable=True)
    document_type = db.Column(
        db.String(20), nullable=False, default="invoice", server_default="invoice"
    )
    membership_year = db.Column(db.Integer, nullable=True)
    membership_type_snapshot = db.Column(db.String(10), nullable=True)
    membership_months = db.Column(db.Integer, nullable=True)

    # Verwendete Preisperiode (Phase 3: dauerhafte Zuordnung von Kursrechnungen).
    # NULL bei historischen Rechnungen, bei Load-basierten Rechnungen (Periode
    # steht am Load) und bei Rechnungen ohne Kursbezug.
    pricing_period_id = db.Column(
        db.Integer,
        db.ForeignKey("billing_price_period.id"),
        nullable=True,
        index=True,
    )
    pricing_period = db.relationship("BillingPricePeriod", lazy="selectin")


    # Zu welcher Person gehört die Rechnung?
    person_id = db.Column(
        db.Integer,
        db.ForeignKey("person.id", ondelete="RESTRICT"),
        nullable=False,
        index=True
    )
    person = db.relationship(
        "Person",
        back_populates="invoices",
        passive_deletes=False
    )

    # ---------------------------------------------------------
    # Zeitpunkt der Rechnungserstellung (Lokalzeit Berlin)
    # ---------------------------------------------------------
    created_at = db.Column(
        db.DateTime,
        nullable=False,
        default=lambda: now_berlin().replace(tzinfo=None),
    )

    # ---------------------------------------------------------
    # Zeitpunkt der Bezahlung (optional, Lokalzeit Berlin)
    # ---------------------------------------------------------
    paid_at = db.Column(db.DateTime, nullable=True)

    # Zahlungsart (nur relevant, wenn is_paid = True)
    # Mögliche Werte: "cash" | "card" | "transfer" | "wero" | "sepa"
    payment_method = db.Column(db.String(20), nullable=True)

    # Erweiterter Zahlungsstatus (legacy-kompatibel zu is_paid)
    payment_state = db.Column(
        db.String(20),
        nullable=False,
        default=INVOICE_PAYMENT_STATE_OPEN,
        server_default=INVOICE_PAYMENT_STATE_OPEN,
        index=True,
    )

    # Teilzahlung über Vorkasse / Gutschein (Bruttoanteil)
    prepaid_voucher_amount = db.Column(
        db.Numeric(10, 2),
        nullable=False,
        default=0,
        server_default="0"
    )

    # Gesamtsumme (wird automatisch berechnet)
    total_amount = db.Column(
        db.Numeric(10, 2),
        nullable=False,
        default=0,
        server_default="0"
    )

    # Wurde die Rechnung bezahlt?
    is_paid = db.Column(
        db.Boolean,
        nullable=False,
        default=False,
        server_default="0",
        index=True
    )

    # Soft-Delete (Storno)
    is_deleted = db.Column(
        db.Boolean,
        nullable=False,
        default=False,
        server_default="0",
        index=True
    )

    deleted_at = db.Column(db.DateTime, nullable=True)
    deleted_reason = db.Column(db.String(255), nullable=True)
    deleted_by = db.Column(db.String(100), nullable=True)

    # Beziehung zu den einzelnen Rechnungsposten
    items = db.relationship(
        "InvoiceItem",
        back_populates="invoice",
        cascade="all, delete-orphan",
        lazy="selectin"
    )

    sepa_exports = db.relationship(
        "SepaExportInvoice",
        back_populates="invoice",
        lazy="selectin",
        cascade="save-update, merge",
    )

    # ---------------------------------------------------------
    # Status der Rechnung
    # ---------------------------------------------------------
    # - 'draft' = erzeugt & prüfbar, aber noch nicht gespeichert
    # - 'final' = bewusst gespeichert, offiziell
    stage = db.Column(
        db.String(10),
        nullable=False,
        default="draft",
        server_default="draft",
        index=True
    )

    # ---------------------------------------------------------
    # E-Mail Versand Audit Trail
    # ---------------------------------------------------------
    email_last_attempt_at = db.Column(db.DateTime, nullable=True)
    email_last_error = db.Column(db.String(500), nullable=True)
    email_last_recipient = db.Column(db.String(255), nullable=True)
    email_last_message_id = db.Column(db.String(255), nullable=True)
    email_sent_at = db.Column(db.DateTime, nullable=True)
    email_first_sent_at = db.Column(db.DateTime, nullable=True)
    email_sent_ok = db.Column(
        db.Boolean,
        nullable=False,
        default=False,
        server_default="0"
    )
    email_delivery_confirmed_at = db.Column(db.DateTime, nullable=True)
    email_delivery_confirmed_by = db.Column(db.String(100), nullable=True)

    # Cached PDF bytes for faster email sending
    pdf_bytes = db.Column(db.LargeBinary, nullable=True)

    # §19 UStG-Override auf Beleg-Ebene (nur Tandemmaster-Sprungpositionen)
    is_tandem_kleinunternehmer = db.Column(
        db.Boolean,
        nullable=False,
        default=False,
        server_default="0",
        index=True,
    )

    # §19 UStG-Override auf Beleg-Ebene (nur Video-Sprungpositionen)
    is_video_kleinunternehmer = db.Column(
        db.Boolean,
        nullable=False,
        default=False,
        server_default="0",
        index=True,
    )

    # §19 UStG-Override auf Beleg-Ebene (nur AFF-Lehrer-Sprungpositionen)
    is_aff_teacher_kleinunternehmer = db.Column(
        db.Boolean,
        nullable=False,
        default=False,
        server_default="0",
        index=True,
    )

    # ---------------------------------------------------------
    # Methoden
    # ---------------------------------------------------------

    def calculate_total(self) -> None:
        """
        Berechnet die Gesamtsumme zuverlässig aus der DB (Snapshot),
        damit nachträgliche Änderungen (z.B. Transaktionskosten) immer
        in total_amount landen – unabhängig davon, ob self.items bereits
        geladen/alt ist.
        """
        # Wenn die Rechnung noch keine ID hat (noch nicht gespeichert),
        # fällt auf in-memory zurück.
        if not self.id:
            self.total_amount = sum((item.amount or 0) for item in self.items)
            return

        # Pending Deletes/Adds in dieser Session in die DB flushen,
        # damit die Summenabfrage den aktuellen Stand sieht.
        try:
            db.session.flush()
        except Exception:
            # Flush kann in seltenen Fällen fehlschlagen
            pass

        total = (
            db.session.query(db.func.coalesce(db.func.sum(InvoiceItem.amount), 0))
            .filter(InvoiceItem.invoice_id == self.id)
            .scalar()
        )

        self.total_amount = total if total is not None else Decimal("0.00")

    def mark_paid(self) -> None:
        """Markiert die Rechnung als bezahlt (Zahlungsart wird extern gesetzt)."""
        self.is_paid = True
        self.payment_state = INVOICE_PAYMENT_STATE_PAID
        self.paid_at = now_berlin().replace(tzinfo=None)

    def sync_payment_state_from_legacy(self) -> None:
        """Leitet den neuen payment_state robust aus Legacy-Feldern ab."""
        if self.is_paid:
            self.payment_state = INVOICE_PAYMENT_STATE_PAID
            return
        if (self.payment_method or "").strip().lower() == "sepa":
            self.payment_state = INVOICE_PAYMENT_STATE_SEPA_PENDING
            return
        self.payment_state = INVOICE_PAYMENT_STATE_OPEN

    @property
    def prepaid_voucher_amount_decimal(self) -> Decimal:
        return Decimal(str(self.prepaid_voucher_amount or 0))

    @property
    def onsite_amount_decimal(self) -> Decimal:
        total = Decimal(str(self.total_amount or 0))
        prepaid = self.prepaid_voucher_amount_decimal
        rest = total - prepaid
        return rest if rest > Decimal("0.00") else Decimal("0.00")

    def __repr__(self) -> str:
        return (
            f"<Invoice id={self.id} "
            f"person={self.person_id} "
            f"total={self.total_amount}>"
        )
