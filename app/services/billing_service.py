
# ...existing imports...



from datetime import datetime, date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Optional, Tuple, List, Dict, Callable, Any
from collections import defaultdict
import logging
import os  # ✅ Punkt 2.1: base_url / Pfade für WeasyPrint
import base64
import io
import re

from flask import render_template  # ✅ Punkt 2.1: Template serverseitig rendern

from sqlalchemy.orm import joinedload
from sqlalchemy import func, or_  # case-insensitive Status-Lookups

from app import db
from app.models.invoice import Invoice
from app.models.invoice_item import InvoiceItem
from app.models.load_entry import LoadEntry
from app.models.person import Person  # (bleibt für Kompatibilität/Alt-Imports)
from app.models.load import Load
from app.models.status_definition import StatusDefinition
from app.models.billing_config import (
    BillingConfig,
    BillingPrice,
    BillingPricePeriod,
    BillingOrgaRule,  # ✅ NEU
)
from app.models.pricing_special_status import PricingSpecialStatusPrice
from app.helpers.status_code import (
    is_official_or_technical_status_code,
    normalize_status_code,
)
from app.services.pricing_service import (
    PricingConfigurationError,
    get_active_work_period_for_date,
    get_load_work_period,
)
from app.constants import (
    STUDENT_STATUSES,
    TANDEM_GUEST_STATUSES,
    TM_STATUSES,
    VIDEO_STATUSES,
    GUEST_STATUSES,
    PARTNER_MEMBER_STATUSES,
    MEMBER_STATUSES,
    NO_RENT_STATUSES,
)

_logger = logging.getLogger(__name__)

# --------------------------------------------------
# Hilfsfunktion für Bilder als Data-URIs (für PDF)
# --------------------------------------------------
def _image_to_data_uri(image_path: str) -> Optional[str]:
    """Konvertiert ein Bild zu einem data:image/...;base64,... URI."""
    if not image_path or not os.path.exists(image_path):
        return None
    try:
        with open(image_path, "rb") as f:
            data = f.read()
        ext = os.path.splitext(image_path)[1].lower()
        mime = {
            ".png": "image/png",
            ".jpg": "image/jpeg",
            ".jpeg": "image/jpeg",
            ".gif": "image/gif",
            ".webp": "image/webp",
        }.get(ext, "image/png")
        b64 = base64.b64encode(data).decode("ascii")
        return f"data:{mime};base64,{b64}"
    except Exception:
        return None


def _local_now_naive() -> datetime:
    """Aktuelle lokale Rechnerzeit als naive datetime (Speicherformat der DB), niemals UTC."""
    from app import now_local

    return now_local().replace(tzinfo=None)


def _invoice_payment_label(payment_method: str | None) -> str:
    """Übersetzt payment_method-Code in lesbaren Label."""
    mapping = {
        "cash": "Bar",
        "card": "Karte",
        "transfer": "Überweisung",
        "wero": "WERO",
        "sepa": "SEPA-Lastschrift",
        "voucher": "Vorkasse / Gutschein",
    }
    return mapping.get((payment_method or "").strip().lower(), "")


class BillingService:

    @staticmethod
    def _find_existing_orga_invoice(person_id: int, period_id: int, mode: str, days: list):
        """
        Prüft, ob für die Person und Periode bereits eine Orga-Rechnung existiert.
        Gibt (invoice_nr, abgerechnete_tage) zurück.
        """
        from app.models.invoice import Invoice, InvoiceItem
        from sqlalchemy import and_, or_
        abgerechnete_tage = set()
        invoice_nr = None
        # Nur wirklich gespeicherte (seq_number gesetzt) und nicht stornierte Rechnungen
        invoices = Invoice.query.filter_by(person_id=person_id).filter(
            Invoice.is_deleted.is_(False),
            Invoice.seq_number.isnot(None),
        ).all()
        for inv in invoices:
            for item in inv.items:
                desc = (item.description or "")
                if desc.startswith("Organisationspauschale"):
                    # Prüfe auf Periode/Tag im Text
                    if mode == "period":
                        # Fachliche Rechnungsnummer (Jahr + Nummer), nie die DB-ID.
                        from app.services.payment_data_service import format_invoice_label
                        invoice_nr = format_invoice_label(inv)
                        break
                    elif mode == "day":
                        for d in days:
                            tag_str = d.strftime('%d.%m.%Y')
                            if tag_str in desc:
                                abgerechnete_tage.add(tag_str)
        return invoice_nr, abgerechnete_tage

    @staticmethod
    def _get_orga_config(period_id: int):
        """
        Liefert (Betrag, Modus, Fallback-VAT) für die Orga-Pauschale einer Periode.
        """
        from app.models.billing_config import BillingPricePeriod
        period = BillingPricePeriod.query.filter_by(id=period_id).first()
        if period is None:
            raise PricingConfigurationError(
                f"Die gespeicherte Preismatrix ID {period_id} existiert nicht."
            )
        amount = float(period.orga_fee_eur or 0)
        mode = period.orga_fee_mode or "period"
        # VAT-Strategie: max_status (Standard) → 19%, sonst 7%
        vat_rate = 19 if (period.orga_fee_vat_strategy or "max_status") == "max_status" else 7
        return (amount, mode, vat_rate)

    """
    Zentrale Abrechnungslogik.

    WICHTIG (Template-Kopplung):
    - InvoiceItem.description für Sprünge MUSS mit "Sprung" beginnen
    - Schirmmiete MUSS mit "Schirmmiete" beginnen
    - Orga MUSS mit "Organisationspauschale" beginnen
    """

    MONEY = Decimal("0.01")

    # Status-Sets aus app.constants (zentral gepflegt)
    TM_STATUSES = TM_STATUSES
    VIDEO_STATUSES = VIDEO_STATUSES
    GUEST_STATUSES = GUEST_STATUSES
    PARTNER_MEMBER_STATUSES = PARTNER_MEMBER_STATUSES
    MEMBER_STATUSES = MEMBER_STATUSES
    NO_RENT_STATUSES = NO_RENT_STATUSES
    NORMAL_RENT_STATUSES = (
        MEMBER_STATUSES
        | PARTNER_MEMBER_STATUSES
        | GUEST_STATUSES
        | VIDEO_STATUSES
    )

    # ---------------------------------------------------------
    # Helper: Rundung
    # ---------------------------------------------------------
    @staticmethod
    def _q2(x: Decimal) -> Decimal:
        return Decimal(str(x or "0.00")).quantize(
            BillingService.MONEY, rounding=ROUND_HALF_UP
        )

    @staticmethod
    def _is_tandemmaster_jump_entry(entry: LoadEntry | None) -> bool:
        if not entry:
            return False
        code = normalize_status_code(getattr(entry, "status_code", "") or "")
        return code in BillingService.TM_STATUSES

    @staticmethod
    def _is_video_jump_entry(entry: LoadEntry | None) -> bool:
        if not entry:
            return False
        code = normalize_status_code(getattr(entry, "status_code", "") or "")
        return code in BillingService.VIDEO_STATUSES

    @staticmethod
    def _is_ku_eligible_jump_entry(entry: LoadEntry | None) -> bool:
        return (
            BillingService._is_tandemmaster_jump_entry(entry)
            or BillingService._is_video_jump_entry(entry)
        )

    @staticmethod
    def _is_tandemmaster_jump_item(item: InvoiceItem | None) -> bool:
        if not item:
            return False
        desc = (getattr(item, "description", "") or "").strip()
        if not desc.startswith("Sprung"):
            return False
        return BillingService._is_tandemmaster_jump_entry(getattr(item, "load_entry", None))

    @staticmethod
    def _is_video_jump_item(item: InvoiceItem | None) -> bool:
        if not item:
            return False
        desc = (getattr(item, "description", "") or "").strip()
        if not desc.startswith("Sprung"):
            return False
        return BillingService._is_video_jump_entry(getattr(item, "load_entry", None))

    @staticmethod
    def _is_aff_teacher_jump_entry(entry: LoadEntry | None) -> bool:
        if not entry:
            return False
        return normalize_status_code(getattr(entry, "status_code", "") or "") == "Aff-Lehrer"

    @staticmethod
    def _is_aff_teacher_jump_item(item: InvoiceItem | None) -> bool:
        if not item:
            return False
        desc = (getattr(item, "description", "") or "").strip()
        if not desc.startswith("Sprung"):
            return False
        return BillingService._is_aff_teacher_jump_entry(getattr(item, "load_entry", None))

    @staticmethod
    def _is_ku_eligible_jump_item(item: InvoiceItem | None) -> bool:
        return (
            BillingService._is_tandemmaster_jump_item(item)
            or BillingService._is_video_jump_item(item)
            or BillingService._is_aff_teacher_jump_item(item)
        )

    @staticmethod
    def _is_ku_active_for_entry(
        entry: LoadEntry,
        *,
        invoice: Invoice | None = None,
        flags: Optional[Dict[str, bool]] = None,
    ) -> bool:
        """Verwendet Invoice-Flags vor Personen-Defaults, wie die Sprungabrechnung."""
        if invoice is not None:
            tandem_ku = bool(getattr(invoice, "is_tandem_kleinunternehmer", False))
            video_ku = bool(getattr(invoice, "is_video_kleinunternehmer", False))
            aff_ku = bool(getattr(invoice, "is_aff_teacher_kleinunternehmer", False))
        else:
            source = flags if flags is not None else getattr(entry, "person", None)
            tandem_ku = bool(
                source.get("is_tandem_kleinunternehmer", False)
                if isinstance(source, dict)
                else getattr(source, "is_tandem_kleinunternehmer", False)
            )
            video_ku = bool(
                source.get("is_video_kleinunternehmer", False)
                if isinstance(source, dict)
                else getattr(source, "is_video_kleinunternehmer", False)
            )
            aff_ku = bool(
                source.get("is_aff_teacher_kleinunternehmer", False)
                if isinstance(source, dict)
                else getattr(source, "is_aff_teacher_kleinunternehmer", False)
            )
        return (
            (tandem_ku and BillingService._is_tandemmaster_jump_entry(entry))
            or (video_ku and BillingService._is_video_jump_entry(entry))
            or (aff_ku and BillingService._is_aff_teacher_jump_entry(entry))
        )

    @staticmethod
    def get_jump_item_calculation(
        *,
        entry: LoadEntry | None,
        ku_active_for_entry: bool,
        fallback_gross: Decimal | None = None,
    ) -> Dict[str, Any]:
        """Berechnet den effektiven Betrag, MwSt und KU-Gutschriftsdaten für eine Sprungposition."""
        gross = BillingService._q2(BillingService.calculate_price_for_entry(entry)) if entry else Decimal("0.00")
        if gross == 0 and fallback_gross is not None:
            gross = BillingService._q2(fallback_gross)

        vat_rate = (
            BillingService._q2(
                BillingService.get_entry_vat_rate(
                    entry,
                    ku_active_for_entry=ku_active_for_entry,
                )
            )
            if entry
            else Decimal("0.00")
        )
        if ku_active_for_entry:
            payout_basis = BillingService.get_ku_credit_payout_basis_for_entry(entry=entry)
            payout_amount = BillingService.get_ku_credit_payout_amount_for_entry(
                entry=entry,
                fallback_gross=gross,
            )
            effective_amount = BillingService._q2(payout_amount if payout_amount is not None else gross)
            price_source_eur = BillingService._q2(BillingService.calculate_price_for_entry(entry)) if entry else Decimal("0.00")
            price_source_vat_rate = BillingService._q2(BillingService.get_entry_vat_rate(entry)) if entry else Decimal("0.00")
        else:
            payout_basis = None
            payout_amount = None
            effective_amount = gross
            price_source_eur = None
            price_source_vat_rate = None

        net, vat = BillingService.split_gross_into_net_and_vat(gross=effective_amount, vat_rate=vat_rate)
        return {
            "gross": gross,
            "effective_amount": effective_amount,
            "vat_rate": vat_rate,
            "net": net,
            "vat": vat,
            "payout_basis": payout_basis,
            "payout_amount": payout_amount,
            "price_source_eur": price_source_eur,
            "price_source_vat_rate": price_source_vat_rate,
        }

    @staticmethod
    def recalculate_invoice_tandemmaster_tax(invoice: Invoice) -> None:
        """
        Wendet §19 UStG ausschließlich auf Tandemmaster-Sprungpositionen an.
        Alle anderen Positionen bleiben unverändert.
        """
        is_kleinunternehmer = bool(getattr(invoice, "is_tandem_kleinunternehmer", False))

        for item in list(getattr(invoice, "items", []) or []):
            if not BillingService._is_tandemmaster_jump_item(item):
                continue

            gross = BillingService._q2(Decimal(str(getattr(item, "amount", 0) or "0.00")))
            if is_kleinunternehmer:
                vat_rate = Decimal("0.00")
            else:
                vat_rate = BillingService._q2(
                    BillingService.get_entry_vat_rate(getattr(item, "load_entry", None))
                )

            net, vat = BillingService.split_gross_into_net_and_vat(gross=gross, vat_rate=vat_rate)
            item.vat_rate = vat_rate
            item.net_amount = net
            item.vat_amount = vat

        invoice.calculate_total()

    @staticmethod
    def recalculate_invoice_ku_tax(invoice: Invoice) -> None:
        """Aktualisiert KU-Steuerwerte an Sprüngen und verlinkten automatischen Mieten."""
        items = list(getattr(invoice, "items", []) or [])
        rent_entries: Dict[int, LoadEntry] = {}
        for item in items:
            entry = getattr(item, "load_entry", None)
            description = (getattr(item, "description", "") or "").strip()
            if entry is None or not description.startswith(("Schirmmiete", "Fallschirmmiete")):
                continue
            try:
                BillingService._parse_rent_description(description)
                amount = Decimal(str(getattr(item, "amount", 0) or "0.00"))
            except (PricingConfigurationError, InvalidOperation, ValueError) as exc:
                raise PricingConfigurationError(
                    f"Mietposition ID {getattr(item, 'id', '?')} ist für die KU-Umschaltung nicht eindeutig: {exc}"
                ) from exc
            if not amount.is_finite() or amount <= 0:
                raise PricingConfigurationError(
                    f"Mietposition ID {getattr(item, 'id', '?')} hat keinen positiven Bruttobetrag."
                )
            rent_entries[id(item)] = entry

        for item in items:
            entry = rent_entries.get(id(item)) or getattr(item, "load_entry", None)
            if id(item) in rent_entries:
                # Miete ist keine Gutschrift: Brutto, Anzahl, Beschreibung und
                # KU-Gutschriftfelder bleiben unverändert.
                ku_active = BillingService._is_ku_active_for_entry(
                    entry,
                    invoice=invoice,
                )
                vat_rate = BillingService._q2(
                    BillingService.get_entry_vat_rate(
                        entry,
                        ku_active_for_entry=ku_active,
                    )
                )
                gross = BillingService._q2(
                    Decimal(str(getattr(item, "amount", 0) or "0.00"))
                )
                net, vat = BillingService.split_gross_into_net_and_vat(
                    gross=gross,
                    vat_rate=vat_rate,
                )
                item.vat_rate = vat_rate
                item.net_amount = net
                item.vat_amount = vat
                continue

            if not BillingService._is_ku_eligible_jump_item(item):
                continue
            ku_active_for_item = BillingService._is_ku_active_for_entry(
                entry,
                invoice=invoice,
            )
            gross = BillingService._q2(Decimal(str(getattr(item, "amount", 0) or "0.00")))
            calc = BillingService.get_jump_item_calculation(
                entry=entry,
                ku_active_for_entry=ku_active_for_item,
                fallback_gross=gross,
            )
            if ku_active_for_item:
                item.amount = calc["effective_amount"]
                item.ku_credit_payout_basis = calc["payout_basis"]
                item.ku_credit_payout_amount = calc["payout_amount"]
                item.price_source_eur = calc["price_source_eur"]
                item.price_source_vat_rate = calc["price_source_vat_rate"]
            else:
                item.amount = calc["effective_amount"]
                item.ku_credit_payout_basis = None
                item.ku_credit_payout_amount = None
                item.price_source_eur = None
                item.price_source_vat_rate = None

            item.vat_rate = calc["vat_rate"]
            item.net_amount = calc["net"]
            item.vat_amount = calc["vat"]

        invoice.calculate_total()

    # ---------------------------------------------------------
    # Helper: Brutto -> Netto/MwSt
    # ---------------------------------------------------------
    @staticmethod
    def split_gross_into_net_and_vat(
        *, gross: Decimal, vat_rate: Decimal
    ) -> Tuple[Decimal, Decimal]:
        gross = Decimal(str(gross or "0.00"))
        vat_rate = Decimal(str(vat_rate or "0.00"))

        if vat_rate <= 0:
            net = BillingService._q2(gross)
            vat = BillingService._q2(Decimal("0.00"))
            return net, vat

        factor = Decimal("1.00") + (vat_rate / Decimal("100.00"))
        net = BillingService._q2(gross / factor)
        vat = BillingService._q2(gross - net)
        return net, vat

    # ---------------------------------------------------------
    # MwSt-Satz für einen Entry bestimmen
    # ---------------------------------------------------------
    @staticmethod
    def get_entry_vat_rate(
        entry: LoadEntry,
        *,
        ku_active_for_entry: bool = False,
    ) -> Decimal:
        if ku_active_for_entry:
            return Decimal("0.00")
        code = normalize_status_code(getattr(entry, "status_code", "") or "")
        if not is_official_or_technical_status_code(code):
            return Decimal("0.00")

        relationship = getattr(entry, "status_definition", None)
        if (
            relationship is not None
            and normalize_status_code(relationship.code) == code
            and relationship.vat_rate is not None
        ):
            return Decimal(str(relationship.vat_rate))

        sd = (
            StatusDefinition.query
            .filter_by(code=code, is_active=True)
            .order_by(StatusDefinition.valid_from.desc())
            .first()
        )
        if sd and sd.vat_rate is not None:
            return Decimal(str(sd.vat_rate))
        return Decimal("0.00")

    # ---------------------------------------------------------
    # Globale Konfiguration
    # ---------------------------------------------------------
    @staticmethod
    def get_global_config() -> BillingConfig:
        config = BillingConfig.query.first()
        if not config:
            raise RuntimeError("Keine BillingConfig vorhanden.")
        return config

    # ---------------------------------------------------------
    # Bestätigte zentrale Preisperiode für neue matrixgebundene Vorgänge
    # ---------------------------------------------------------
    @staticmethod
    def get_active_price_period(
        *, day: date
    ) -> Optional[BillingPricePeriod]:
        """Liefert die bestätigte zentrale Matrix mit Preisen für ein Fachdatum."""
        try:
            period = get_active_work_period_for_date(day)
        except PricingConfigurationError:
            return None
        exists = BillingPrice.query.filter_by(period_id=period.id).first()
        return period if exists else None

    # ---------------------------------------------------------
    # Preis für einen Sprung
    # ---------------------------------------------------------
    @staticmethod
    def get_price_for_jump(
        *, period: BillingPricePeriod, status_code: str, height_m: int
    ) -> Optional[Decimal]:
        """
        Liefert den Bruttopreis für einen Sprung aus der globalen Preismatrix.

        Rückgabe:
          Decimal(>=0 oder <0) -> Preis vorhanden (0,00 = kostenlos, negativ = Vergütung)
          None                 -> Kombination NICHT zulässig (keine BillingPrice-Zeile)
        """
        price = (
            BillingPrice.query
            .filter_by(
                period_id=period.id,
                status_code=status_code,
                height_m=height_m,
            )
            .first()
        )
        if price is None:
            return None
        return Decimal(str(price.price_eur))

    @staticmethod
    def get_ku_credit_payout_basis_for_entry(
        *, entry: LoadEntry, period: Optional[BillingPricePeriod] = None
    ) -> str:
        """Liefert die für Kleinunternehmer-Gutschriften verwendete Basis für einen Entry."""
        if not entry:
            return "gross"

        code = normalize_status_code(getattr(entry, "status_code", "") or "")
        if code not in {"TD", "Video", "Aff-Lehrer"}:
            return "gross"

        period_obj = period
        if period_obj is None:
            load = getattr(entry, "load", None)
            if not load:
                return "gross"
            period_obj = get_load_work_period(load)

        price_row = (
            BillingPrice.query
            .filter_by(
                period_id=period_obj.id,
                status_code=code,
                height_m=int(getattr(entry, "height_m", 0) or 0),
            )
            .first()
        )
        basis = getattr(price_row, "ku_credit_payout_basis", None) or "gross"
        return str(basis).strip().lower() if str(basis).strip().lower() in {"gross", "net"} else "gross"

    @staticmethod
    def get_ku_credit_payout_amount_for_entry(
        *, entry: LoadEntry, period: Optional[BillingPricePeriod] = None, fallback_gross: Decimal | None = None
    ) -> Decimal:
        """Liefert den für eine Kleinunternehmer-Gutschrift auszuzahlenden Betrag."""
        gross = BillingService._q2(BillingService.calculate_price_for_entry(entry))
        if gross == 0 and fallback_gross is not None:
            gross = BillingService._q2(fallback_gross)
        vat_rate = BillingService._q2(BillingService.get_entry_vat_rate(entry))
        basis = BillingService.get_ku_credit_payout_basis_for_entry(entry=entry, period=period)
        if basis == "net":
            if vat_rate <= 0:
                return gross
            factor = Decimal("1.00") + (vat_rate / Decimal("100.00"))
            return BillingService._q2(gross / factor)
        return gross

    # ---------------------------------------------------------
    # Preisermittlung für LoadEntry
    # ---------------------------------------------------------
    @staticmethod
    def calculate_price_for_entry(entry: LoadEntry) -> Decimal:
        """
        Preisermittlung für einen einzelnen LoadEntry.

        Ausschließlich über die fest am Load gespeicherte Matrix-ID. Fehlt diese
        oder ist ungültig, wird ein Konfigurationsfehler statt eines Ersatzes gemeldet.
        """
        load = getattr(entry, "load", None)
        if not load:
            return Decimal("0.00")

        special_status_id = getattr(entry, "pricing_special_status_id", None)
        if special_status_id is not None:
            snapshot_price = getattr(
                entry,
                "pricing_special_status_price_snapshot_eur",
                None,
            )
            if snapshot_price is not None:
                return Decimal(str(snapshot_price))

        # Fest am Load gespeicherte Matrix; fehlende/ungültige Bindungen werden
        # ausdrücklich gemeldet und niemals durch eine andere Matrix ersetzt.
        period = get_load_work_period(load)

        if special_status_id is not None:
            special_price = PricingSpecialStatusPrice.query.filter_by(
                period_id=period.id,
                special_status_id=int(special_status_id),
                height_m=int(getattr(entry, "height_m", 0) or 0),
            ).first()
            return (
                Decimal(str(special_price.price_eur))
                if special_price is not None
                else Decimal("0.00")
            )

        # ✅ Statuscode kanonisieren (Preismatrix speichert canonical codes)
        code = normalize_status_code(getattr(entry, "status_code", "") or "")

        # Phase 7: Reguläre AFF-Kurssprünge sind mit der AFF-Kurspauschale
        # abgegolten (0 €). Wiederholungen mit Kurs und einzelne AFF-Sprünge
        # ohne Kurs werden zum bestehenden Matrixpreis berechnet.
        if code in ("Schueler-Aff-1", "Schueler-Aff-2") and not bool(
            getattr(entry, "is_aff_repeat", False)
        ) and not bool(getattr(entry, "is_aff_single", False)):
            return Decimal("0.00")

        price = BillingService.get_price_for_jump(
            period=period,
            status_code=code,
            height_m=int(getattr(entry, "height_m", 0) or 0),
        )
        # Fallback für Abrechnung/Statistik: fehlende Zeile ("nicht zulässig")
        # darf bestehende Auswertungen nicht mit None brechen.
        return price if price is not None else Decimal("0.00")

    # ---------------------------------------------------------
    # Offene Entries
    # ---------------------------------------------------------
    @staticmethod
    def get_open_entries_for_person(person_id: int):
        return (
            LoadEntry.query
            .join(LoadEntry.load)  # ✅ verbindet LoadEntry -> Load
            .options(
                joinedload(LoadEntry.load),
                joinedload(LoadEntry.person),
                joinedload(LoadEntry.status_definition),
            )
            .filter(
                LoadEntry.person_id == person_id,
                LoadEntry.billed.is_(False),
                Load.status == "completed",  # ✅ Fachregel
            )
            .order_by(LoadEntry.created_at.asc())
            .all()
        )

    # =========================================================
    # Schirmmiete
    # =========================================================
    @staticmethod
    def _entry_day(entry: LoadEntry, *, for_rent: bool = False) -> date:
        ld = getattr(entry, "load", None)
        if for_rent:
            dt = getattr(ld, "actual_time", None)
            if dt is None:
                load_id = getattr(ld, "id", None) or "?"
                raise PricingConfigurationError(
                    f"Load {load_id} hat keine Startzeit (actual_time). "
                    "Die Mietberechnung benötigt die im Loadeditor eingetragene Startzeit."
                )
            return dt.date()

        # Bestehender Nicht-Miet-Pfad (u. a. Orga) bleibt unverändert.
        dt = None
        if ld:
            dt = getattr(ld, "actual_time", None) or getattr(ld, "scheduled_time", None) or getattr(ld, "created_at", None)
        return (dt or getattr(entry, "created_at", None) or _local_now_naive()).date()

    @staticmethod
    def _person_main_status(person: Optional[Person]) -> str:
        """Zentrale Personenklassifikation für Billing und Mietkategorien."""
        if bool(getattr(person, "is_tandem_guest", False)):
            return "Tandemgast"
        if bool(getattr(person, "is_partner_verein", False)):
            return "Partner-Verein"
        if bool(getattr(person, "is_member", False)):
            return "Verein"
        return "Gast"

    @staticmethod
    def _rent_category_for_entry(entry: LoadEntry) -> Optional[str]:
        """Ermittelt die Mietkategorie aus Entry-Status und Personenmerkmalen."""
        if entry is None:
            return None
        status = normalize_status_code(getattr(entry, "status_code", "") or "")
        if status in BillingService.TM_STATUSES:
            return "tm"
        if status in BillingService.NO_RENT_STATUSES:
            return None
        if status not in BillingService.NORMAL_RENT_STATUSES:
            return None

        person = getattr(entry, "person", None)
        if person is None:
            # Keine erfundene Ersatzzuordnung ohne Personenkontext.
            return None
        main_status = BillingService._person_main_status(person)
        if main_status == "Partner-Verein":
            return "partner_member"
        if main_status == "Verein":
            return "member"
        return "guest"

    @staticmethod
    def _rent_category_label(category: str) -> str:
        return {
            "member": "Fallschirmmiete Verein",
            "partner_member": "Fallschirmmiete Partnerverein",
            "guest": "Fallschirmmiete Gast",
            "tm": "Fallschirmmiete Tandemmaster",
        }.get(category, category)

    @staticmethod
    def _is_rent_eligible(entry: LoadEntry) -> bool:
        if not getattr(entry, "gear_rental", False):
            return False
        return BillingService._rent_category_for_entry(entry) is not None

    @staticmethod
    def _validated_rent_price(raw: object, category: str) -> Decimal:
        try:
            text = str(raw).strip().replace("€", "").replace(" ", "").replace(",", ".")
            value = Decimal(text)
        except (InvalidOperation, ValueError, TypeError) as exc:
            raise PricingConfigurationError(
                f"Ungültiger Mietpreis für Kategorie '{category}': {raw!r}. "
                "Erforderlich ist ein positiver Bruttobetrag."
            ) from exc
        if not value.is_finite() or value <= 0:
            raise PricingConfigurationError(
                f"Ungültiger Mietpreis für Kategorie '{category}': {raw!r}. "
                "Erforderlich ist ein positiver Bruttobetrag."
            )
        return value

    @staticmethod
    def _validated_rent_cap(raw: object, category: str) -> int:
        valid = False
        value = 0
        if isinstance(raw, int) and not isinstance(raw, bool):
            value = raw
            valid = True
        elif isinstance(raw, str) and re.fullmatch(r"[0-9]+", raw.strip()):
            value = int(raw.strip())
            valid = True
        if not valid or value < 1:
            raise PricingConfigurationError(
                f"Ungültige Tageshöchstgrenze für Kategorie '{category}': {raw!r}. "
                "Erforderlich ist eine positive ganze Zahl ab 1."
            )
        return value

    @staticmethod
    def _rent_params(category: str, config: BillingConfig) -> Tuple[Decimal, int, Decimal]:
        if category == "member":
            return (
                BillingService._validated_rent_price(config.canopy_rent_member_eur, category),
                BillingService._validated_rent_cap(config.canopy_rent_member_max_count, category),
                Decimal(str(config.canopy_rent_member_vat_rate)),
            )
        if category == "partner_member":
            return (
                BillingService._validated_rent_price(
                    getattr(config, "canopy_rent_partner_member_eur", config.canopy_rent_member_eur),
                    category,
                ),
                BillingService._validated_rent_cap(
                    getattr(config, "canopy_rent_partner_member_max_count", config.canopy_rent_member_max_count),
                    category,
                ),
                Decimal(str(getattr(config, "canopy_rent_partner_member_vat_rate", config.canopy_rent_member_vat_rate))),
            )
        if category == "guest":
            return (
                BillingService._validated_rent_price(config.canopy_rent_guest_eur, category),
                BillingService._validated_rent_cap(config.canopy_rent_guest_max_count, category),
                Decimal(str(config.canopy_rent_guest_vat_rate)),
            )
        if category == "tm":
            return (
                BillingService._validated_rent_price(config.canopy_rent_tm_eur, category),
                BillingService._validated_rent_cap(config.canopy_rent_tm_max_count, category),
                Decimal(str(config.canopy_rent_tm_vat_rate)),
            )
        raise PricingConfigurationError(f"Unbekannte Mietkategorie '{category}'.")

    @staticmethod
    def _parse_rent_description(description: str) -> Tuple[date, str, int]:
        """Liest alte und neue automatische Mietbeschreibungen ohne Schätzung."""
        text = (description or "").strip()
        match = re.match(
            r"^(?:Schirmmiete|Fallschirmmiete|Miete Fallschirm)\s+(?P<label>.+?)\s+am\s+"
            r"(?P<day>\d{2}\.\d{2}\.\d{4}|\d{4}-\d{2}-\d{2})\s+"
            r"\((?P<count>[0-9]+)\s*×\s*[^)]+\)",
            text,
        )
        if not match:
            raise PricingConfigurationError(
                f"Mietpositionsbeschreibung ist nicht eindeutig lesbar: {text!r}."
            )

        label = match.group("label").strip()
        if label.startswith("Fallschirmmiete "):
            # Historischer Übergangsstand: 'Schirmmiete Fallschirmmiete …'.
            label = label[len("Fallschirmmiete "):].strip()
        # Alte Statuslabels enthielten Preis-/Cap-Zusätze in Klammern.
        label = re.sub(r"\s*\([^()]*\)\s*$", "", label).strip()
        category = {
            "Verein": "member",
            "member": "member",
            "Partner-Verein": "partner_member",
            "Partnerverein": "partner_member",
            "partner_member": "partner_member",
            "Gast": "guest",
            "guest": "guest",
            "Tandemmaster": "tm",
            "tm": "tm",
        }.get(label)
        if category is None:
            raise PricingConfigurationError(
                f"Mietkategorie in Positionsbeschreibung ist nicht eindeutig: {label!r}."
            )

        raw_day = match.group("day")
        try:
            day = datetime.strptime(
                raw_day,
                "%d.%m.%Y" if "." in raw_day else "%Y-%m-%d",
            ).date()
        except ValueError as exc:
            raise PricingConfigurationError(
                f"Mietdatum in Positionsbeschreibung ist ungültig: {raw_day!r}."
            ) from exc
        count = int(match.group("count"))
        if count < 1:
            raise PricingConfigurationError(
                f"Mietanzahl in Positionsbeschreibung muss positiv sein: {count}."
            )
        return day, category, count

    @staticmethod
    def _billed_rent_snapshots(person_ids: List[int]) -> List[Dict[str, Any]]:
        """Liest gültige Mietpositionen finaler Rechnungen einschließlich ihrer Snapshots."""
        ids = sorted({int(pid) for pid in (person_ids or []) if pid})
        if not ids:
            return []
        rows = (
            db.session.query(InvoiceItem, Invoice, LoadEntry, Load)
            .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
            .outerjoin(LoadEntry, LoadEntry.id == InvoiceItem.load_entry_id)
            .outerjoin(Load, Load.id == LoadEntry.load_id)
            .filter(
                Invoice.stage == "final",
                Invoice.is_deleted.is_(False),
                or_(
                    InvoiceItem.description.like("Schirmmiete%"),
                    InvoiceItem.description.like("Fallschirmmiete%"),
                    InvoiceItem.description.like("Miete Fallschirm Verein%"),
                    InvoiceItem.description.like("Miete Fallschirm Partner-Verein%"),
                    InvoiceItem.description.like("Miete Fallschirm Partnerverein%"),
                    InvoiceItem.description.like("Miete Fallschirm Gast%"),
                    InvoiceItem.description.like("Miete Fallschirm Tandemmaster%"),
                ),
                or_(
                    Invoice.person_id.in_(ids),
                    LoadEntry.person_id.in_(ids),
                ),
            )
            .order_by(InvoiceItem.id.asc())
            .all()
        )
        result: List[Dict[str, Any]] = []
        for item, invoice, entry, load in rows:
            try:
                day, category, count = BillingService._parse_rent_description(
                    getattr(item, "description", "") or ""
                )
                amount = Decimal(str(getattr(item, "amount", 0) or "0.00"))
                net_amount = Decimal(str(getattr(item, "net_amount", 0) or "0.00"))
                vat_amount = Decimal(str(getattr(item, "vat_amount", 0) or "0.00"))
                vat_rate = Decimal(str(getattr(item, "vat_rate", 0) or "0.00"))
            except (PricingConfigurationError, InvalidOperation, ValueError) as exc:
                raise PricingConfigurationError(
                    f"Historische Mietposition ID {getattr(item, 'id', '?')} ist nicht eindeutig auswertbar: {exc}"
                ) from exc
            if not amount.is_finite() or amount <= 0:
                raise PricingConfigurationError(
                    f"Historische Mietposition ID {item.id} hat keinen positiven Bruttobetrag."
                )

            invoice_person_id = getattr(invoice, "person_id", None)
            entry_person_id = getattr(entry, "person_id", None)
            if (
                invoice_person_id is not None
                and entry_person_id is not None
                and int(invoice_person_id) != int(entry_person_id)
            ):
                raise PricingConfigurationError(
                    f"Historische Mietposition ID {item.id} ist keiner eindeutigen Person zuordenbar."
                )
            person_id = invoice_person_id if invoice_person_id is not None else entry_person_id
            if person_id is None:
                raise PricingConfigurationError(
                    f"Historische Mietposition ID {item.id} hat keine eindeutige Person."
                )

            actual_time = getattr(load, "actual_time", None)
            sort_key = None
            if (
                actual_time is not None
                and actual_time.date() == day
                and entry is not None
                and load is not None
            ):
                sort_key = (
                    actual_time,
                    int(getattr(load, "id", 0) or 0),
                    int(getattr(entry, "id", 0) or 0),
                )
            person = getattr(invoice, "person", None) or getattr(entry, "person", None)
            result.append({
                "invoice_item_id": int(item.id),
                "invoice_id": int(invoice.id),
                "invoice": invoice,
                "load_entry_id": getattr(item, "load_entry_id", None),
                "person_id": int(person_id),
                "person_name": getattr(person, "full_name", "") or "",
                "day": day,
                "category": category,
                "count": count,
                "gross": BillingService._q2(amount),
                "net": BillingService._q2(net_amount),
                "vat": BillingService._q2(vat_amount),
                "vat_rate": BillingService._q2(vat_rate),
                "description": getattr(item, "description", "") or "",
                "item_type": "Schirmmiete",
                "item_source": getattr(item, "item_source", "") or "",
                "load_id": getattr(load, "id", None),
                "load_number": getattr(load, "load_number", "") or "",
                "airfield": getattr(getattr(load, "airfield", None), "name", "") or "",
                "sort_key": sort_key,
                "incomplete_collision_context": bool(count > 1 or sort_key is None),
            })
        return result

    @staticmethod
    def _rent_counts_from_snapshots(
        snapshots: List[Dict[str, Any]],
    ) -> Dict[Tuple[int, date, str], Dict[str, Any]]:
        """Aggregiert dieselben Cap-Zähler wie A2.4.2 aus gelesenen Snapshots."""
        result: Dict[Tuple[int, date, str], Dict[str, Any]] = {}
        for snapshot in snapshots:
            key = (
                int(snapshot["person_id"]),
                snapshot["day"],
                snapshot["category"],
            )
            info = result.setdefault(
                key,
                {"count": 0, "sort_keys": [], "incomplete_collision_context": False},
            )
            info["count"] += int(snapshot["count"])
            if snapshot.get("sort_key") is not None:
                info["sort_keys"].append(snapshot["sort_key"])
            if snapshot.get("incomplete_collision_context"):
                info["incomplete_collision_context"] = True
        return result

    @staticmethod
    def _billed_rent_counts(person_ids: List[int]) -> Dict[Tuple[int, date, str], Dict[str, Any]]:
        """Zählt tatsächlich vorhandene Mietpositionen finaler Rechnungen je Cap-Schlüssel."""
        return BillingService._rent_counts_from_snapshots(
            BillingService._billed_rent_snapshots(person_ids)
        )

    @staticmethod
    def _calculate_rent_lines(
        entries: List[LoadEntry],
        config: BillingConfig,
        *,
        invoice: Invoice | None = None,
        ku_flags: Optional[Dict[str, bool]] = None,
        open_only: bool = False,
        billed_counts: Optional[Dict[Tuple[int, date, str], Dict[str, Any]]] = None,
        exclude_entry_ids: Optional[set[int]] = None,
    ) -> Dict[str, Any]:
        """Gemeinsame Cap-Auswahl; MwSt-Gruppierung erfolgt erst danach."""
        groups: Dict[Tuple[int, date, str], List[Tuple[Tuple[datetime, int, int], LoadEntry]]] = {}
        for entry in list(entries or []):
            if entry is None:
                continue
            category = BillingService._rent_category_for_entry(entry)
            if not category or not bool(getattr(entry, "gear_rental", False)):
                continue
            if open_only and bool(getattr(entry, "billed", False)):
                continue
            day = BillingService._entry_day(entry, for_rent=True)
            person_id = getattr(entry, "person_id", None) or getattr(getattr(entry, "person", None), "id", None)
            if person_id is None:
                raise PricingConfigurationError(
                    f"Mietpflichtiger Entry ID {getattr(entry, 'id', '?')} hat keine eindeutige Person."
                )
            load = getattr(entry, "load", None)
            sort_key = (
                getattr(load, "actual_time"),
                int(getattr(load, "id", 0) or 0),
                int(getattr(entry, "id", 0) or 0),
            )
            groups.setdefault((int(person_id), day, category), []).append((sort_key, entry))

        if not groups:
            return {"lines": [], "conflicts": []}
        excluded_entry_ids = {int(entry_id) for entry_id in (exclude_entry_ids or set())}
        if open_only:
            if billed_counts is None:
                snapshots = BillingService._billed_rent_snapshots([key[0] for key in groups])
                counts = BillingService._rent_counts_from_snapshots(snapshots)
                excluded_entry_ids.update(
                    int(snapshot["load_entry_id"])
                    for snapshot in snapshots
                    if snapshot.get("load_entry_id") is not None
                )
            else:
                counts = billed_counts
            if excluded_entry_ids:
                groups = {
                    key: [
                        pair for pair in items
                        if int(getattr(pair[1], "id", 0) or 0) not in excluded_entry_ids
                    ]
                    for key, items in groups.items()
                }
                groups = {key: items for key, items in groups.items() if items}
            if not groups:
                return {"lines": [], "conflicts": []}
        else:
            counts = {}

        lines: List[Dict[str, Any]] = []
        conflicts: List[Dict[str, Any]] = []
        for key, items in groups.items():
            person_id, day, category = key
            items.sort(key=lambda pair: pair[0])
            price, cap, _legacy_config_vat = BillingService._rent_params(category, config)
            info = counts.get(
                key,
                {"count": 0, "sort_keys": [], "incomplete_collision_context": False},
            )
            already_billed = int(info["count"]) if open_only else 0
            remaining = max(cap - already_billed, 0)
            selected = items[:remaining]
            deferred = items[remaining:]

            if open_only and already_billed:
                billed_keys = info.get("sort_keys", [])
                collision_items = [
                    entry for sort_key, entry in items
                    if billed_keys and sort_key < max(billed_keys)
                ]
                if collision_items:
                    entry_ids = [getattr(entry, "id", None) for entry in collision_items]
                    message = (
                        f"Rückwirkungs-/Cap-Konflikt für Person {person_id} am {day.isoformat()} "
                        f"({category}): Entry-IDs {entry_ids} würden die chronologische Auswahl "
                        f"verändern. Bereits abgerechnete Anzahl {already_billed}; historische "
                        "Rechnungen und MwSt-Snapshots bleiben unverändert."
                    )
                    conflicts.append({
                        "type": "retroactive_cap",
                        "message": message,
                        "person_id": person_id,
                        "day": day,
                        "category": category,
                        "entry_ids": entry_ids,
                        "deferred_entry_ids": [getattr(entry, "id", None) for _, entry in deferred],
                        "billed_count": already_billed,
                        "cap": cap,
                    })
                if info.get("incomplete_collision_context"):
                    message = (
                        f"Kollisionskontext historischer Mietpositionen für Person {person_id} "
                        f"am {day.isoformat()} ({category}) ist unvollständig. Bestand bleibt "
                        "unverändert; offene Entries erhalten nur das nachweisbare Rest-Cap."
                    )
                    conflicts.append({
                        "type": "incomplete_billed_context",
                        "message": message,
                        "person_id": person_id,
                        "day": day,
                        "category": category,
                        "billed_count": already_billed,
                        "cap": cap,
                    })

            by_vat: Dict[Decimal, List[LoadEntry]] = {}
            for _sort_key, entry in selected:
                ku_active = BillingService._is_ku_active_for_entry(
                    entry,
                    invoice=invoice,
                    flags=ku_flags,
                )
                vat_rate = BillingService._q2(
                    BillingService.get_entry_vat_rate(
                        entry,
                        ku_active_for_entry=ku_active,
                    )
                )
                by_vat.setdefault(vat_rate, []).append(entry)
            for vat_rate, tax_entries in by_vat.items():
                count = len(tax_entries)
                gross = BillingService._q2(price * Decimal(count))
                net, vat = BillingService.split_gross_into_net_and_vat(
                    gross=gross,
                    vat_rate=vat_rate,
                )
                lines.append({
                    "person_id": person_id,
                    "day": day,
                    "category": category,
                    "entries": tax_entries,
                    "entry_id": getattr(tax_entries[0], "id", None),
                    "count": count,
                    "price": price,
                    "cap": cap,
                    "billed_count": already_billed,
                    "vat_rate": vat_rate,
                    "gross": gross,
                    "net": net,
                    "vat": vat,
                })

        lines.sort(key=lambda line: (
            line["person_id"], line["day"], line["category"],
            line["vat_rate"], line["entry_id"] or 0,
        ))
        for conflict in conflicts:
            _logger.warning(conflict["message"])
        return {"lines": lines, "conflicts": conflicts}

    @staticmethod
    def _select_rent_snapshots_for_entries(
        snapshots: List[Dict[str, Any]],
        entries: List[LoadEntry],
    ) -> List[Dict[str, Any]]:
        """Wählt Snapshots filterbezogen aus und dedupliziert über InvoiceItem.id."""
        entry_ids = {
            int(getattr(entry, "id", 0) or 0)
            for entry in entries
            if int(getattr(entry, "id", 0) or 0) > 0
        }
        billed_keys = set()
        for entry in entries:
            if not bool(getattr(entry, "billed", False)):
                continue
            category = BillingService._rent_category_for_entry(entry)
            if not category or not bool(getattr(entry, "gear_rental", False)):
                continue
            load = getattr(entry, "load", None)
            actual_time = getattr(load, "actual_time", None)
            person_id = getattr(entry, "person_id", None) or getattr(getattr(entry, "person", None), "id", None)
            if actual_time is not None and person_id is not None:
                billed_keys.add((int(person_id), actual_time.date(), category))

        selected: List[Dict[str, Any]] = []
        seen_item_ids = set()
        for snapshot in snapshots:
            item_id = int(snapshot["invoice_item_id"])
            if item_id in seen_item_ids:
                continue
            seen_item_ids.add(item_id)
            key = (
                int(snapshot["person_id"]),
                snapshot["day"],
                snapshot["category"],
            )
            if snapshot.get("load_entry_id") in entry_ids or key in billed_keys:
                selected.append(snapshot)
        return selected

    @staticmethod
    def _rent_snapshot_item(snapshot: Dict[str, Any]) -> Dict[str, Any]:
        """Übernimmt einen Miet-Snapshot unverändert in die Statistikzeile."""
        return {
            "date": snapshot["day"],
            "time": "",
            "load_id": snapshot.get("load_id"),
            "load_number": snapshot.get("load_number", ""),
            "airfield": snapshot.get("airfield", ""),
            "person_id": snapshot["person_id"],
            "person_name": snapshot.get("person_name", ""),
            "desc": snapshot["description"],
            "gross": snapshot["gross"],
            "net": snapshot["net"],
            "vat": snapshot["vat"],
            "vat_rate": snapshot["vat_rate"],
            "item_type": "Schirmmiete",
            "item_source": snapshot.get("item_source", ""),
            "category": snapshot["category"],
            "count": int(snapshot["count"]),
            "invoice_item_id": int(snapshot["invoice_item_id"]),
            "invoice_id": int(snapshot["invoice_id"]),
            "invoice": snapshot.get("invoice"),
            "load_entry_id": snapshot.get("load_entry_id"),
            "snapshot": True,
        }

    @staticmethod
    def compute_extras_for_entries(
        entries: List[LoadEntry],
        *,
        entry_matches: Optional[Callable[[LoadEntry], bool]] = None,
        include_rental_items: bool = False,
        include_orga_items: bool = False,
        include_billed_snapshots: bool = True,
        ku_flags: Optional[Dict[str, bool]] = None,
    ) -> Dict[str, Any]:
        """
        Zentrale Zusatzpositionsberechnung: Miet-Snapshots plus offene Live-Miete.
        Mit include_billed_snapshots=False werden nur offene Beträge ausgewiesen.
        """
        def _money(v) -> Decimal:
            try:
                return BillingService._q2(Decimal(str(v or "0.00")))
            except Exception:
                return Decimal("0.00")

        filtered_entries: List[LoadEntry] = []
        for e in (entries or []):
            if not e:
                continue
            if entry_matches is not None:
                try:
                    if not entry_matches(e):
                        continue
                except Exception:
                    continue
            filtered_entries.append(e)

        rental_items: List[Dict[str, Any]] = []
        orga_items: List[Dict[str, Any]] = []

        rental_sum_gross = Decimal("0.00")
        rental_sum_net = Decimal("0.00")
        rental_sum_vat = Decimal("0.00")

        orga_sum_gross = Decimal("0.00")
        orga_sum_net = Decimal("0.00")
        orga_sum_vat = Decimal("0.00")

        try:
            config = BillingService.get_global_config()
        except Exception:
            config = None

        # --- Schirmmiete: Snapshots unverändert, offene Entries live mit Rest-Cap ---
        rental_conflicts: List[Dict[str, Any]] = []
        open_entries = [e for e in filtered_entries if not bool(getattr(e, "billed", False))]
        rent_person_ids = set()
        snapshot_person_ids = set()
        for entry in filtered_entries:
            category = BillingService._rent_category_for_entry(entry)
            person_id = getattr(entry, "person_id", None) or getattr(getattr(entry, "person", None), "id", None)
            if person_id is not None:
                snapshot_person_ids.add(int(person_id))
            if category and person_id is not None and bool(getattr(entry, "gear_rental", False)):
                rent_person_ids.add(int(person_id))
        if not include_billed_snapshots:
            snapshot_person_ids = rent_person_ids
        need_snapshots = bool(snapshot_person_ids) and (
            include_billed_snapshots or bool(config and open_entries)
        )
        snapshots = (
            BillingService._billed_rent_snapshots(sorted(snapshot_person_ids))
            if need_snapshots
            else []
        )
        billed_counts = BillingService._rent_counts_from_snapshots(snapshots)
        if config:
            live_result = BillingService._calculate_rent_lines(
                open_entries,
                config,
                ku_flags=ku_flags,
                open_only=True,
                billed_counts=billed_counts,
                exclude_entry_ids={
                    int(snapshot["load_entry_id"])
                    for snapshot in snapshots
                    if snapshot.get("load_entry_id") is not None
                },
            )
        else:
            live_result = {"lines": [], "conflicts": []}
        rental_conflicts = live_result["conflicts"]

        rent_values: List[Dict[str, Any]] = []
        if include_billed_snapshots:
            selected_snapshots = BillingService._select_rent_snapshots_for_entries(
                snapshots,
                filtered_entries,
            )
            rent_values.extend(
                BillingService._rent_snapshot_item(snapshot)
                for snapshot in selected_snapshots
            )

        for line in live_result["lines"]:
            gross = line["gross"]
            net = line["net"]
            vat = line["vat"]
            vat_rate = line["vat_rate"]
            price = line["price"]
            charged = line["count"]
            day_key = line["day"]
            cat = line["category"]
            price_str = (
                "{:,.2f}".format(_money(price))
                .replace(",", "X")
                .replace(".", ",")
                .replace("X", ".")
            )
            person_names = []
            for entry in line["entries"]:
                person = getattr(entry, "person", None)
                if person:
                    name = f"{getattr(person, 'last_name', '')} {getattr(person, 'first_name', '')}".strip()
                else:
                    name = f"Person #{getattr(entry, 'person_id', '')}"
                if name and name not in person_names:
                    person_names.append(name)
            person_str = ", ".join(person_names)
            label = BillingService._rent_category_label(cat)
            desc = (
                f"{label} am {day_key.strftime('%Y-%m-%d')} "
                f"({charged} × {price_str})"
            )
            if person_str:
                desc += f" — {person_str}"
            first_entry = line["entries"][0]
            load = getattr(first_entry, "load", None)
            rent_values.append({
                "date": day_key,
                "time": "",
                "load_id": None,
                "load_number": "",
                "airfield": getattr(getattr(load, "airfield", None), "name", ""),
                "person_id": line["person_id"],
                "person_name": person_str,
                "desc": desc,
                "gross": gross,
                "net": net,
                "vat": vat,
                "vat_rate": vat_rate,
                "item_type": "Schirmmiete",
                "category": cat,
                "count": charged,
                "invoice_item_id": None,
                "invoice_id": None,
                "load_entry_id": line.get("entry_id"),
                "snapshot": False,
            })

        for item in rent_values:
            rental_sum_gross += item["gross"]
            rental_sum_net += item["net"]
            rental_sum_vat += item["vat"]
        rental_count = sum(int(item.get("count", 0) or 0) for item in rent_values)
        if include_rental_items:
            rental_items.extend(rent_values)

        # --- Orga: pro Person + Periode, mit Merge identischer Konfiguration ---
        by_person: Dict[int, List[LoadEntry]] = defaultdict(list)
        for e in filtered_entries:
            person_id = getattr(e, "person_id", None)
            if not person_id:
                continue
            by_person[int(person_id)].append(e)

        for person_id, entries_for_person in by_person.items():
            if not entries_for_person:
                continue

            ctx_map: Dict[int, List[LoadEntry]] = defaultdict(list)
            for e in entries_for_person:
                ld = getattr(e, "load", None)
                if not ld:
                    continue

                period = get_load_work_period(ld)
                ctx_map[int(period.id)].append(e)

            orga_merged: Dict[Tuple[Decimal, str], List[Any]] = {}
            for pid, entries_ctx in ctx_map.items():
                try:
                    amount_raw, mode_raw, _ = BillingService._get_orga_config(period_id=pid)
                except Exception:
                    continue

                merge_key = (_money(amount_raw), str(mode_raw or "period"))
                if merge_key not in orga_merged:
                    orga_merged[merge_key] = [pid, list(entries_ctx)]
                else:
                    orga_merged[merge_key][1].extend(entries_ctx)
                    if pid > orga_merged[merge_key][0]:
                        orga_merged[merge_key][0] = pid

            for (amount_gross, mode_raw), orga_data in orga_merged.items():
                pid = int(orga_data[0])
                entries_ctx = list(orga_data[1] or [])
                if amount_gross <= 0 or not entries_ctx:
                    continue

                try:
                    _, _, fallback_vat_rate = BillingService._get_orga_config(period_id=pid)
                except Exception:
                    fallback_vat_rate = Decimal("0.00")

                try:
                    rules = BillingOrgaRule.query.filter_by(period_id=pid).all()
                    rules_map = {r.status_code: bool(r.apply_orga) for r in rules}
                except Exception:
                    rules_map = {}

                relevant: List[LoadEntry] = []
                for x in entries_ctx:
                    code = normalize_status_code(getattr(x, "status_code", "") or "")
                    if rules_map.get(code, True):
                        relevant.append(x)
                if not relevant:
                    continue

                mode_s = str(mode_raw or "period").lower()
                if mode_s == "day":
                    days = {BillingService._entry_day(x) for x in relevant}
                    count = len(days)
                    orga_calc_label = "Pauschale pro Tag"
                else:
                    count = 1
                    orga_calc_label = "Pauschale pro Periode"

                if count <= 0:
                    continue

                vat_rates = []
                for x in relevant:
                    try:
                        vat_rates.append(_money(BillingService.get_entry_vat_rate(x)))
                    except Exception:
                        pass

                vat_rate = max(vat_rates) if vat_rates else _money(fallback_vat_rate)
                net_single, vat_single = BillingService.split_gross_into_net_and_vat(
                    gross=amount_gross,
                    vat_rate=vat_rate,
                )

                orga_gross_total = amount_gross * Decimal(count)
                orga_net_total = net_single * Decimal(count)
                orga_vat_total = vat_single * Decimal(count)

                orga_sum_gross += orga_gross_total
                orga_sum_net += orga_net_total
                orga_sum_vat += orga_vat_total

                if include_orga_items:
                    person = relevant[0].person if relevant else None
                    person_name = (
                        f"{getattr(person, 'last_name', '')} {getattr(person, 'first_name', '')}"
                        if person
                        else f"Person #{person_id}"
                    )

                    # Datum und Flugplatz aus erstem relevanten Eintrag bestimmen
                    date_val = None
                    airfield_val = ""
                    for e in relevant:
                        try:
                            date_val = BillingService._entry_day(e)
                            ld = getattr(e, "load", None)
                            if ld:
                                airfield_val = getattr(getattr(ld, "airfield", None), "name", "")
                            break
                        except Exception:
                            continue
                    orga_items.append({
                        "date": date_val,
                        "time": "",  # Uhrzeit entfällt
                        "load_number": "",
                        "airfield": airfield_val,
                        "person_id": person_id,
                        "person_name": person_name,
                        "desc": f"Organisationspauschale ({orga_calc_label}) — {person_name}",
                        "gross": orga_gross_total,
                        "net": orga_net_total,
                        "vat": orga_vat_total,
                        "vat_rate": vat_rate,
                        "item_type": "Orga",
                    })

        rental_items.sort(key=lambda r: (r.get("date") or datetime.min, r.get("time") or ""))
        orga_items.sort(key=lambda r: (r.get("date") or datetime.min, r.get("time") or ""))

        return {
            "rental_items": rental_items,
            "rental_count": rental_count,
            "rental_conflicts": rental_conflicts,
            "orga_items": orga_items,
            "rental_sum_net": rental_sum_net,
            "rental_sum_vat": rental_sum_vat,
            "rental_sum_gross": rental_sum_gross,
            "orga_sum_net": orga_sum_net,
            "orga_sum_vat": orga_sum_vat,
            "orga_sum_gross": orga_sum_gross,
        }

    # =========================================================
    # ORGA (statusbasierte MwSt, ohne Funktionsverlust)
    # =========================================================
    @staticmethod

    def _add_orga_items(*, invoice: Invoice, entries: list, period_id: int):
        """
        Orga als eigene InvoiceItem-Zeile(n). Gilt global pro Periode.
        """
        amount, mode, fallback_vat_rate = BillingService._get_orga_config(period_id=period_id)
        if amount <= 0:
            return

        # Orga-Regeln laden
        rules = (
            BillingOrgaRule.query
            .filter_by(period_id=period_id)
            .all()
        )
        rules_map = {r.status_code: bool(r.apply_orga) for r in rules}

        def _is_orga_relevant(e: LoadEntry) -> bool:
            code = normalize_status_code(getattr(e, "status_code", "") or "")
            return rules_map.get(code, True)

        relevant_entries = [e for e in entries if _is_orga_relevant(e)]
        if not relevant_entries:
            return

        rep_entry_id = relevant_entries[0].id if relevant_entries else None
        if not rep_entry_id:
            return

        vat_rates = [BillingService.get_entry_vat_rate(e) for e in relevant_entries]
        vat_rate = max(vat_rates) if vat_rates else fallback_vat_rate
        days = sorted({BillingService._entry_day(e) for e in relevant_entries})

        person_id = relevant_entries[0].person_id if relevant_entries else None
        if not person_id:
            return

        # --- NEU: Prüfen, ob Orga schon abgerechnet wurde ---
        invoice_nr, abgerechnete_tage = BillingService._find_existing_orga_invoice(person_id, period_id, mode, days)

        def _add(desc: str, betrag: float = None, note: str = None):
            betrag = amount if betrag is None else betrag
            net, vat = BillingService.split_gross_into_net_and_vat(gross=betrag, vat_rate=vat_rate)
            db.session.add(
                InvoiceItem(
                    invoice_id=invoice.id,
                    load_entry_id=rep_entry_id,
                    amount=betrag,
                    vat_rate=vat_rate,
                    net_amount=net,
                    vat_amount=vat,
                    description=desc if not note else f"{desc} – bereits in Rechnung {invoice_nr} enthalten",
                )
            )


        if mode == "period":
            if invoice_nr:
                # Orga wurde schon abgerechnet: Nur eine Hinweiszeile mit 0 € erzeugen, keine Duplikate
                day_count = len(days)
                if day_count > 1:
                    detail = f"(Zeitraum über {day_count} Tage)"
                elif day_count == 1:
                    detail = "(Zeitraum über 1 Tag)"
                else:
                    detail = "(Zeitraum)"
                # Prüfe, ob schon eine Hinweiszeile für diesen Zeitraum existiert
                existing_hints = [item for item in invoice.items if item.description and f"Organisationspauschale {detail}" in item.description and "bereits in Rechnung" in item.description]
                if not existing_hints:
                    _add(f"Organisationspauschale {detail}", betrag=0, note="hinweis")
                return  # KEINE weitere Orga-Position mit Betrag!
            else:
                # Orga normal abrechnen
                day_count = len(days)
                if day_count > 1:
                    detail = f"(Zeitraum über {day_count} Tage)"
                elif day_count == 1:
                    detail = "(Zeitraum über 1 Tag)"
                else:
                    detail = "(Zeitraum)"
                _add(f"Organisationspauschale {detail}")

        elif mode == "day":
            amount_str = (
                "{:,.2f}".format(amount)
                .replace(",", "X")
                .replace(".", ",")
                .replace("X", ".")
            )
            for d in days:
                tag_str = d.strftime('%d.%m.%Y')
                if tag_str in abgerechnete_tage:
                    _add(f"Organisationspauschale {tag_str} (1 × {amount_str})", betrag=0, note="hinweis")
                else:
                    _add(f"Organisationspauschale {tag_str} (1 × {amount_str})")
        else:
            # Fallback auf period
            if invoice_nr:
                day_count = len(days)
                if day_count > 1:
                    detail = f"(Zeitraum über {day_count} Tage)"
                elif day_count == 1:
                    detail = "(Zeitraum über 1 Tag)"
                else:
                    detail = "(Zeitraum)"
                _add(f"Organisationspauschale {detail}", betrag=0, note="hinweis")
            else:
                day_count = len(days)
                if day_count > 1:
                    detail = f"(Zeitraum über {day_count} Tage)"
                elif day_count == 1:
                    detail = "(Zeitraum über 1 Tag)"
                else:
                    detail = "(Zeitraum)"
                _add(f"Organisationspauschale {detail}")



    # =========================================================
    # INTERNAL REFACTOR HELPERS
    # =========================================================
    @staticmethod
    def _mark_entry_billed(entry: LoadEntry, gross: Decimal) -> None:
        """
        Kompatibler billed-Marker:
        - bevorzugt entry.mark_billed(price=...)
        - Fallback: entry.billed = True
        """
        try:
            if hasattr(entry, "mark_billed"):
                entry.mark_billed(price=float(gross))
            elif hasattr(entry, "billed"):
                entry.billed = True
        except Exception:
            # Billing darf nicht crashen; billed-Flag ist sekundär.
            pass

    @staticmethod
    def _add_jump_items(
        invoice: Invoice,
        entries: List[LoadEntry],
        *,
        mark_billed: bool
    ) -> None:
        """
        Sprungpositionen (1:1 Logik, zentralisiert).
        """
        for entry in entries:
            gross = BillingService._q2(
                BillingService.calculate_price_for_entry(entry)
            )
            ku_active_for_entry = BillingService._is_ku_active_for_entry(
                entry,
                invoice=invoice,
            )
            calc = BillingService.get_jump_item_calculation(
                entry=entry,
                ku_active_for_entry=ku_active_for_entry,
                fallback_gross=gross,
            )
            vat_rate = calc["vat_rate"]
            payout_basis = calc["payout_basis"]
            payout_amount = calc["payout_amount"]
            price_source_eur = calc["price_source_eur"]
            price_source_vat_rate = calc["price_source_vat_rate"]
            effective_amount = calc["effective_amount"]
            net, vat = calc["net"], calc["vat"]
            special_status_name = (
                getattr(entry, "pricing_special_status_name_snapshot", None)
                or getattr(getattr(entry, "pricing_special_status", None), "name", None)
            )
            description = f"Sprung {entry.height_m} m – {entry.status_code}"

            db.session.add(
                InvoiceItem(
                    invoice_id=invoice.id,
                    load_entry_id=entry.id,
                    amount=effective_amount,
                    vat_rate=vat_rate,
                    net_amount=net,
                    vat_amount=vat,
                    description=description,
                    pricing_special_status_id=getattr(
                        entry, "pricing_special_status_id", None
                    ),
                    pricing_special_status_name_snapshot=(
                        special_status_name
                        if getattr(entry, "pricing_special_status_id", None) is not None
                        else None
                    ),
                    price_source_eur=price_source_eur,
                    price_source_vat_rate=price_source_vat_rate,
                    ku_credit_payout_basis=payout_basis,
                    ku_credit_payout_amount=payout_amount,
                )
            )

            # ✅ NUR bei finaler Rechnung abrechnen
            if mark_billed:
                BillingService._mark_entry_billed(entry, gross)

    @staticmethod
    def _add_rent_items(
        invoice: Invoice,
        entries: List[LoadEntry],
        config: Optional[BillingConfig]
    ) -> List[Dict[str, Any]]:
        """Erzeugt ausschließlich neue, positive Mietpositionen für offene Entries."""
        if not config:
            return []
        result = BillingService._calculate_rent_lines(
            entries,
            config,
            invoice=invoice,
            open_only=True,
        )
        for line in result["lines"]:
            day = line["day"]
            cat = line["category"]
            charged = line["count"]
            price = line["price"]
            price_str = (
                "{:,.2f}".format(price)
                .replace(",", "X")
                .replace(".", ",")
                .replace("X", ".")
            )
            label = BillingService._rent_category_label(cat)
            description = (
                f"{label} am {day.strftime('%d.%m.%Y')} "
                f"({charged} × {price_str})"
            )
            db.session.add(
                InvoiceItem(
                    invoice_id=invoice.id,
                    load_entry_id=line["entry_id"],
                    amount=line["gross"],
                    vat_rate=line["vat_rate"],
                    net_amount=line["net"],
                    vat_amount=line["vat"],
                    description=description,
                )
            )
        return result["conflicts"]

    @staticmethod
    def _group_entries_for_orga(
        entries: List[LoadEntry]
    ) -> Dict[int, List[LoadEntry]]:
        """
        Gruppiert Entries nach period_id (global, ohne Flugplatz-Bezug).
        """
        ctx_map: Dict[int, List[LoadEntry]] = defaultdict(list)

        for e in entries:
            ld = getattr(e, "load", None)
            if not ld:
                continue

            period = get_load_work_period(ld)
            ctx_map[int(period.id)].append(e)

        return ctx_map

    @staticmethod
    def _build_invoice_items(
        invoice: Invoice,
        entries: List[LoadEntry],
        config: Optional[BillingConfig],
        *,
        mark_billed: bool
    ) -> None:
        """
        Zentrale Rechnungslogik: Sprünge + Schirmmiete + Orga + Total.
        """
        BillingService._add_jump_items(
            invoice,
            entries,
            mark_billed=mark_billed
        )

        BillingService._add_rent_items(
            invoice,
            entries,
            config
        )

        ctx_map = BillingService._group_entries_for_orga(entries)

        # Perioden-Gruppen mit identischer Orga-Konfiguration (gleicher Betrag + Modus)
        # zusammenführen, damit die gleiche Pauschale nicht mehrfach berechnet wird,
        # wenn Entries Loads mit unterschiedlichen pricing_model_id-Werten umfassen,
        # die aber dieselbe Orga-Config teilen (z.B. alte vs. neue Periode bei gleichem Tarif).
        orga_merged: dict = {}
        for pid, entries_ctx in ctx_map.items():
            _amt, _mode, _ = BillingService._get_orga_config(period_id=pid)
            _merge_key = (Decimal(str(_amt or "0.00")), _mode or "period")
            if _merge_key not in orga_merged:
                orga_merged[_merge_key] = [pid, list(entries_ctx)]
            else:
                orga_merged[_merge_key][1].extend(entries_ctx)
                if pid > orga_merged[_merge_key][0]:
                    orga_merged[_merge_key][0] = pid

        for orga_data in orga_merged.values():
            BillingService._add_orga_items(
                invoice=invoice,
                entries=orga_data[1],
                period_id=orga_data[0],
            )

        invoice.calculate_total()


    # =========================================================
    # Rechnung erzeugen
    # =========================================================
    @staticmethod
    def _split_entries_for_invoice_output(
        entries: List[LoadEntry] | None,
        *,
        is_tandem_kleinunternehmer: bool = False,
        is_video_kleinunternehmer: bool = False,
        is_aff_teacher_kleinunternehmer: bool = False,
    ) -> Dict[str, List[LoadEntry]]:
        negative_entries: List[LoadEntry] = []
        positive_entries: List[LoadEntry] = []

        for entry in list(entries or []):
            try:
                ku_active_for_entry = BillingService._is_ku_active_for_entry(
                    entry,
                    flags={
                        "is_tandem_kleinunternehmer": is_tandem_kleinunternehmer,
                        "is_video_kleinunternehmer": is_video_kleinunternehmer,
                        "is_aff_teacher_kleinunternehmer": is_aff_teacher_kleinunternehmer,
                    },
                )
                calc = BillingService.get_jump_item_calculation(
                    entry=entry,
                    ku_active_for_entry=ku_active_for_entry,
                    fallback_gross=Decimal(str(BillingService.calculate_price_for_entry(entry) or "0.00")),
                )
                amount = Decimal(str(calc.get("effective_amount") or "0.00"))
            except PricingConfigurationError:
                raise
            except Exception:
                amount = Decimal("0.00")

            if amount < Decimal("0.00"):
                negative_entries.append(entry)
            else:
                positive_entries.append(entry)

        return {
            "negative": negative_entries,
            "positive": positive_entries,
        }

    @staticmethod
    def create_invoice_for_person(
        person_id: int,
        billing_address_name: str = None,
        billing_address_street: str = None,
        billing_address_zip: str = None,
        billing_address_city: str = None,
        billing_address_email: str = None,
        prepaid_voucher_amount: Decimal | None = None,
        is_tandem_kleinunternehmer: bool | None = None,
        is_video_kleinunternehmer: bool | None = None,
        is_aff_teacher_kleinunternehmer: bool | None = None,
        entries_override: Optional[List[LoadEntry]] = None,
        clear_existing_drafts: bool = True,
    ) -> Optional[Invoice]:
        # 1) Offene Sprünge prüfen (VOR Transaktion)
        open_entries = list(entries_override or BillingService.get_open_entries_for_person(person_id))
        if not open_entries:
            return None

        try:
            config = BillingService.get_global_config()
        except Exception:
            config = None


        # 2) ALLE DB-Änderungen IN EINER Transaktion
        with db.session.begin_nested():
            person = db.session.get(Person, person_id)
            person_ku_default = bool(getattr(person, "is_tandem_kleinunternehmer", False)) if person else False
            person_video_ku_default = bool(getattr(person, "is_video_kleinunternehmer", False)) if person else False
            person_aff_teacher_ku_default = bool(getattr(person, "is_aff_teacher_kleinunternehmer", False)) if person else False
            invoice_ku_flag = person_ku_default if is_tandem_kleinunternehmer is None else bool(is_tandem_kleinunternehmer)
            invoice_video_ku_flag = person_video_ku_default if is_video_kleinunternehmer is None else bool(is_video_kleinunternehmer)
            invoice_aff_teacher_ku_flag = person_aff_teacher_ku_default if is_aff_teacher_kleinunternehmer is None else bool(is_aff_teacher_kleinunternehmer)

            if clear_existing_drafts:
                # ✅ SCHUTZ: Alte Entwurfs-Rechnungen der Person entfernen (inkl. Items)
                old_drafts = Invoice.query.filter_by(
                    person_id=person_id,
                    stage="draft"
                ).filter(Invoice.document_type != "membership").all()
                for draft in old_drafts:
                    # Alle zugehörigen InvoiceItems löschen
                    for item in getattr(draft, "items", []):
                        db.session.delete(item)
                    db.session.delete(draft)

            # ✅ Neue Entwurfs-Rechnung erzeugen
            invoice = Invoice(
                person_id=person_id,
                # Lokale Rechnerzeit (Rechnungsdatum), kein UTC.
                created_at=_local_now_naive(),
                total_amount=Decimal("0.00"),
                stage="draft",  # ✅ Entwurf
                billing_address_name=billing_address_name,
                billing_address_street=billing_address_street,
                billing_address_zip=billing_address_zip,
                billing_address_city=billing_address_city,
                billing_address_email=billing_address_email,
                is_tandem_kleinunternehmer=invoice_ku_flag,
                is_video_kleinunternehmer=invoice_video_ku_flag,
                is_aff_teacher_kleinunternehmer=invoice_aff_teacher_ku_flag,
            )
            db.session.add(invoice)

            # ✅ Flush erzwingt ID-Zuweisung jetzt
            db.session.flush()

            # ✅ Rechnungspositionen erzeugen
            BillingService._build_invoice_items(
                invoice,
                open_entries,
                config,
                mark_billed=False,  # ✅ ENTWURF blockiert nichts
            )

            # Optionaler Brutto-Teilbetrag "Vorkasse / Gutschein".
            # Gesamtbetrag der Rechnung bleibt unverändert; der Betrag darf nur ein Teil sein.
            prepaid = Decimal(str(prepaid_voucher_amount or "0.00"))
            if prepaid < Decimal("0.00"):
                prepaid = Decimal("0.00")
            total = Decimal(str(invoice.total_amount or "0.00"))
            if prepaid >= total:
                prepaid = Decimal("0.00")
            invoice.prepaid_voucher_amount = prepaid

            return invoice

    @staticmethod
    def create_manual_invoice(
        *,
        person_id: int,
        service_date: date,
        manual_title: str = "Manuelle Positionen",
        manual_lines: List[Dict[str, Any]],
        billing_address_name: str = None,
        billing_address_street: str = None,
        billing_address_zip: str = None,
        billing_address_city: str = None,
        billing_address_email: str = None,
        prepaid_voucher_amount: Decimal | None = None,
        clear_existing_drafts: bool = True,
    ) -> Optional[Invoice]:
        """
        Erstellt eine manuelle Entwurfsrechnung mit frei erfassbaren Positionen.

        Erwartete manual_lines Struktur je Position:
        {
            "description": str,
            "quantity": Decimal,
            "manual_unit": str,
            "unit_price_gross": Decimal,
            "vat_rate": Decimal,
            "manual_position_code": Optional[str],
        }
        """
        valid_lines: List[Dict[str, Any]] = []
        for line in list(manual_lines or []):
            desc = str((line or {}).get("description") or "").strip()
            if not desc:
                continue

            qty = Decimal(str((line or {}).get("quantity") or "0"))
            unit = Decimal(str((line or {}).get("unit_price_gross") or "0"))
            vat_rate = Decimal(str((line or {}).get("vat_rate") or "0"))

            if qty == 0:
                continue

            gross = BillingService._q2(qty * unit)
            if gross == Decimal("0.00"):
                continue

            valid_lines.append(
                {
                    "description": desc,
                    "quantity": BillingService._q2(qty),
                    "manual_unit": str((line or {}).get("manual_unit") or "").strip() or None,
                    "unit_price_gross": BillingService._q2(unit),
                    "vat_rate": BillingService._q2(vat_rate),
                    "gross": gross,
                    "manual_position_code": (line or {}).get("manual_position_code") or "manual",
                }
            )

        if not valid_lines:
            return None

        with db.session.begin_nested():
            # Alte Entwürfe der Person entfernen, damit es konsistent nur einen aktuellen Entwurf gibt.
            if clear_existing_drafts:
                old_drafts = Invoice.query.filter_by(
                    person_id=person_id,
                    stage="draft"
                ).filter(Invoice.document_type != "membership").all()
                for draft in old_drafts:
                    for item in getattr(draft, "items", []):
                        db.session.delete(item)
                    db.session.delete(draft)

            invoice = Invoice(
                person_id=person_id,
                # Lokale Rechnerzeit (Rechnungsdatum), kein UTC.
                created_at=_local_now_naive(),
                service_date=service_date,
                manual_title=(manual_title or "").strip() or "Manuelle Positionen",
                total_amount=Decimal("0.00"),
                stage="draft",
                billing_address_name=billing_address_name,
                billing_address_street=billing_address_street,
                billing_address_zip=billing_address_zip,
                billing_address_city=billing_address_city,
                billing_address_email=billing_address_email,
            )
            db.session.add(invoice)
            db.session.flush()

            for line in valid_lines:
                net, vat = BillingService.split_gross_into_net_and_vat(
                    gross=line["gross"],
                    vat_rate=line["vat_rate"],
                )
                db.session.add(
                    InvoiceItem(
                        invoice_id=invoice.id,
                        load_entry_id=None,
                        amount=line["gross"],
                        vat_rate=line["vat_rate"],
                        net_amount=net,
                        vat_amount=vat,
                        description=line["description"],
                        item_source="manual",
                        quantity=line["quantity"],
                        manual_unit=line["manual_unit"],
                        unit_price_gross=line["unit_price_gross"],
                        manual_position_code=line["manual_position_code"],
                    )
                )

            invoice.calculate_total()

            prepaid = Decimal(str(prepaid_voucher_amount or "0.00"))
            if prepaid < Decimal("0.00"):
                prepaid = Decimal("0.00")
            invoice.prepaid_voucher_amount = prepaid

            return invoice

    # ---------------------------------------------------------
    # Rechnung als bezahlt markieren
    # ---------------------------------------------------------
    @staticmethod
    def mark_invoice_paid(invoice_id: int, payment_method: Optional[str] = None) -> bool:
        """
        Markiert die Rechnung als bezahlt und speichert optional die Zahlungsart.
        payment_method: "cash" | "card" | "transfer" | "wero" | None
        """
        invoice = Invoice.query.get(invoice_id)
        if not invoice:
            return False

        allowed = {"cash", "card", "transfer", "wero"}

        if payment_method is not None:
            pm = (payment_method or "").strip().lower()
            if pm not in allowed:
                return False
        else:
            pm = None

        with db.session.begin_nested():
            if not getattr(invoice, "is_paid", False):
                invoice.mark_paid()
                for item in invoice.items:
                    if item.load_entry:
                        item.load_entry.mark_paid()

            invoice.payment_method = pm
            return True

    # ---------------------------------------------------------
    # DEV: Rechnung neu berechnen (Snapshot aktualisieren)
    # ---------------------------------------------------------
    @staticmethod
    def recalculate_invoice(invoice_id: int) -> bool:
        invoice = Invoice.query.get(invoice_id)
        if not invoice:
            return False

        if getattr(invoice, "is_deleted", False):
            return False

        if invoice.document_type == "membership":
            return False

        old_entries: List[LoadEntry] = []
        for it in list(invoice.items):
            le = getattr(it, "load_entry", None)
            if le:
                old_entries.append(le)

        try:
            config = BillingService.get_global_config()
        except Exception:
            config = None

        with db.session.begin_nested():
            # Items löschen (DEV-Recalc)
            for it in list(invoice.items):
                db.session.delete(it)
            db.session.flush()

            # Flags zurücksetzen (wie vorher)
            for e in old_entries:
                if hasattr(e, "billed"):
                    e.billed = False
                if hasattr(e, "paid"):
                    e.paid = False
                if hasattr(e, "paid_at"):
                    e.paid_at = None

            if getattr(invoice, "is_paid", False):
                invoice.is_paid = False
                invoice.paid_at = None

            open_entries = BillingService.get_open_entries_for_person(invoice.person_id)
            if not open_entries:
                invoice.total_amount = Decimal("0.00")
                return True

            BillingService._build_invoice_items(invoice, open_entries, config)
            return True
            
    # =========================================================
    # PDF: Rechnung aus invoice_detail.html rendern (für E-Mail)
    # =========================================================
    @staticmethod
    def render_invoice_pdf(
        invoice: Invoice,
        *,
        billing_config: Optional[BillingConfig] = None,
        epc_qr_data_uri: Optional[str] = None,
        invoice_purpose: Optional[str] = None,
    ) -> bytes:
        """
        Rendert die Rechnung serverseitig als PDF basierend auf dem bestehenden Template
        billing/invoice_detail.html und liefert PDF-Bytes für E-Mail Anhänge.
        """
        if billing_config is None:
            try:
                billing_config = BillingService.get_global_config()
            except Exception:
                billing_config = None

        # Import lokal, um zyklische Modulimporte beim App-Start zu vermeiden.
        from app.routes.billing import (
            _invoice_allows_prepaid_voucher,
            _invoice_display_number_for_detail,
            _invoice_number_label,
            _invoice_onsite_amount,
            _invoice_prepaid_amount,
            _invoice_payment_state,
            _invoice_payment_state_label,
            _invoice_split_payment_label,
        )
        from app.services.invoice_filename_service import invoice_document_label

        prepaid_voucher_amount = _invoice_prepaid_amount(invoice)
        onsite_amount = _invoice_onsite_amount(invoice)
        prepaid_allowed = _invoice_allows_prepaid_voucher(invoice)
        invoice_payment_state_code = _invoice_payment_state(invoice)
        invoice_payment_state_label = _invoice_payment_state_label(invoice)

        # --------------------------------------------------
        # Bilder als Data-URIs laden (für PDF-Kompatibilität)
        # --------------------------------------------------
        static_dir = os.path.join(os.path.dirname(__file__), "..", "static")
        logo_data_uri = None
        if billing_config and billing_config.logo_filename:
            logo_path = os.path.join(static_dir, "img", billing_config.logo_filename)
            logo_data_uri = _image_to_data_uri(logo_path)

        qr_instagram_data_uri = None
        if billing_config and billing_config.qr_instagram_filename:
            qr_path = os.path.join(static_dir, "img", "qr", billing_config.qr_instagram_filename)
            qr_instagram_data_uri = _image_to_data_uri(qr_path)

        qr_facebook_data_uri = None
        if billing_config and billing_config.qr_facebook_filename:
            qr_path = os.path.join(static_dir, "img", "qr", billing_config.qr_facebook_filename)
            qr_facebook_data_uri = _image_to_data_uri(qr_path)

        qr_website_data_uri = None
        if billing_config and billing_config.qr_website_filename:
            qr_path = os.path.join(static_dir, "img", "qr", billing_config.qr_website_filename)
            qr_website_data_uri = _image_to_data_uri(qr_path)

        invoice_ku_regular_vat_rates: dict[int, Decimal] = {}
        invoice_dynamic_fixed_net = Decimal("0.00")
        invoice_dynamic_fixed_vat = Decimal("0.00")
        has_tandem_ku_rows = False
        has_video_ku_rows = False
        for _item in list(getattr(invoice, "items", []) or []):
            _desc = (getattr(_item, "description", "") or "").strip()
            _is_jump_item = _desc.startswith("Sprung") and bool(getattr(_item, "load_entry", None))

            if BillingService._is_tandemmaster_jump_item(_item):
                has_tandem_ku_rows = True
            if BillingService._is_video_jump_item(_item):
                has_video_ku_rows = True

            if _is_jump_item:
                _entry = getattr(_item, "load_entry", None)
                _base_rate = BillingService.get_entry_vat_rate(_entry) if _entry else Decimal("0.00")
                if getattr(_item, "id", None) is not None:
                    invoice_ku_regular_vat_rates[int(_item.id)] = Decimal(str(_base_rate or "0.00"))
                continue

            invoice_dynamic_fixed_net += Decimal(str(getattr(_item, "net_amount", 0) or 0))
            invoice_dynamic_fixed_vat += Decimal(str(getattr(_item, "vat_amount", 0) or 0))

        invoice_dynamic_fixed_net = invoice_dynamic_fixed_net.quantize(Decimal("0.01"))
        invoice_dynamic_fixed_vat = invoice_dynamic_fixed_vat.quantize(Decimal("0.01"))

        # HTML exakt aus deinem bestehenden Template erzeugen
        html = render_template(
            "billing/invoice_detail.html",
            invoice=invoice,
            invoice_display_number=_invoice_display_number_for_detail(invoice),
            invoice_number_label=_invoice_number_label(invoice),
            invoice_doc_label=invoice_document_label(invoice),
            invoice_purpose=invoice_purpose,
            billing_config=billing_config,
            epc_qr_data_uri=epc_qr_data_uri,
            logo_data_uri=logo_data_uri,
            qr_instagram_data_uri=qr_instagram_data_uri,
            qr_facebook_data_uri=qr_facebook_data_uri,
            qr_website_data_uri=qr_website_data_uri,
            prepaid_voucher_amount=prepaid_voucher_amount,
            onsite_amount=onsite_amount,
            prepaid_allowed=prepaid_allowed,
            invoice_payment_state_code=invoice_payment_state_code,
            invoice_payment_state_label=invoice_payment_state_label,
            invoice_split_payment_label=_invoice_split_payment_label,
            invoice_has_tandem_jump_positions=has_tandem_ku_rows,
            invoice_has_video_jump_positions=has_video_ku_rows,
            invoice_has_ku_jump_positions=(has_tandem_ku_rows or has_video_ku_rows),
            invoice_ku_regular_vat_rates=invoice_ku_regular_vat_rates,
            invoice_dynamic_fixed_net=invoice_dynamic_fixed_net,
            invoice_dynamic_fixed_vat=invoice_dynamic_fixed_vat,
            is_pdf_render=True,
            is_dev_mode=False,   # im PDF keine Dev/UI-Elemente
        )

        # base_url: app-Ordner als Basis, damit static/img/... zuverlässig gefunden wird
        base_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))

        # WeasyPrint nur bei echtem PDF-Render laden, damit der App-Start nicht
        # unnötig GTK/GIO initialisiert.
        from pathlib import Path
        from urllib.parse import unquote, urlsplit
        from weasyprint import HTML, URLFetcher

        # base.html bindet Bootstrap/styles.css ueber absolute Pfade (/static/...) ein.
        # Diese werden hier auf app/static/ abgebildet; alles andere laeuft wie gewohnt.
        static_root = os.path.realpath(os.path.join(base_dir, "static"))
        default_fetcher = URLFetcher()

        def _static_url_fetcher(url, *args, **kwargs):
            parsed = urlsplit(url)
            if parsed.scheme == "file" and parsed.path.startswith("/static/"):
                candidate = os.path.realpath(
                    os.path.join(static_root, *unquote(parsed.path[len("/static/"):]).split("/"))
                )
                if os.path.commonpath([static_root, candidate]) == static_root and os.path.isfile(candidate):
                    url = Path(candidate).as_uri()
            return default_fetcher.fetch(url, *args, **kwargs)

        # WeasyPrint: HTML+CSS -> PDF Bytes
        pdf_bytes = HTML(string=html, base_url=base_dir, url_fetcher=_static_url_fetcher).write_pdf(
            stylesheets=None,  # Use default styles
            presentational_hints=True,
            optimize_size=('fonts', 'images'),  # Optimize for size
        )
        return pdf_bytes