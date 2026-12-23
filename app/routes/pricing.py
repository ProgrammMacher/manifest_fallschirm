# C:\manifest_fallschirm\app\routes\pricing.py
from __future__ import annotations

from datetime import datetime, date
from decimal import Decimal, InvalidOperation
from typing import Dict, Tuple, List, Optional, Set, Iterable
import os
import base64
import re

from flask import Blueprint, request, render_template, redirect, url_for, flash, session, current_app, make_response, abort
from sqlalchemy import or_, text

from app import db, now_local
from app.constants import get_valid_heights, TRAINING_STATUSES_ORDERED
from app.models.flugplatz import Flugplatz
from app.models.billing_config import (
    BillingConfig,
    BillingPrice,
    BillingPricePeriod,
    BillingOrgaRule,
)
from app.models.status_definition import StatusDefinition
from app.models.course import Course, CoursePrice
from app.models.price_audit_log import PriceAuditLog
from app.services.price_seed_service import (
    PriceSeedService,
    _canonical_price_status_code,
    _group_price_rows,
)
from app.helpers.status_code import (
    OFFICIAL_STATUS_CODES,
    is_ku_credit_payout_applicable_status,
    normalize_status_code,
    status_code_write_error,
    status_display_label,
)
from app.security.admin import admin_denied_message, redirect_to_admin_login

# Für Safety-Guard „Matrix darf nicht geändert werden, wenn Rechnungen existieren“
from app.models.invoice import Invoice
from app.models.invoice_item import InvoiceItem
from app.models.load_entry import LoadEntry
from app.models.load import Load  # benötigt pricing_model_id im Load-Model
from app.models.pricing_special_status import (
    PricingSpecialStatus,
    PricingSpecialStatusPrice,
)
from app.helpers.pdf_runtime import ensure_weasyprint_pdf_runtime
from app.services.billing_service import BillingService, _image_to_data_uri

# Service-Layer: extrahierte DB-Query-Helpers
from app.services.pricing_service import (
    _active_status_defs_canonical,
    _load_prices_map,
    _global_priced_period_ids,
    _period_is_active_today,
    _all_airfields,
    _orga_config_table_exists,
    _get_orga_cfg_db,
    _upsert_orga_cfg_db,
    _load_orga_for_period,
    _pricing_model_is_used_by_invoices,
    _used_jump_price_keys_by_invoices,
    _orga_price_is_used_by_invoices,
    _used_price_key_tokens,
    _used_vat_status_codes,
    PricingConfigurationError,
    activate_work_period,
    get_active_work_period,
    is_work_period_confirmed,
    validate_price_period_dates,
)


bp_pricing = Blueprint("pricing", __name__, url_prefix="/pricing")


# =========================================================
# 🔒 ADMIN-GUARD: Preismatrix nur für Admins
# =========================================================
@bp_pricing.before_request
def _pricing_admin_only():
    if not session.get("is_admin"):
        return redirect_to_admin_login(
            admin_denied_message(
                "Die Preismatrix",
                as_db_admin=bool(session.get("is_db_admin")),
            ),
            fallback_url=url_for("pricing.pricing_matrix"),
        )


# =========================================================
# ✅ Variante A – GLOBALER PREISMODUS (flugplatzunabhängig in der UI)
# =========================================================
# Technische Realität (DB): Preise sind global pro Periode/Status/Höhe.
# Speichern/Seed/Reset/Normalize arbeiten flugplatzunabhängig.
GLOBAL_PRICE_MODE = True


# ---------------------------------------------------------
# Gültige Absprunghöhen für die Preismatrix
# (zentral aus app.constants; aufsteigend für Preislisten)
# ---------------------------------------------------------
VALID_HEIGHTS: List[int] = get_valid_heights()

# ---------------------------------------------------------
# Filter: Status, die NICHT in der Sprungpreis-Matrix erscheinen
# ---------------------------------------------------------
EXCLUDE_STATUS_PREFIXES = (
    "Miete ",
    "Miete Fallschirm ",
)
EXCLUDE_CODES_EXACT = {"Orga"}

PARTNER_TOPUP_CODE = "Auffüller Partner-Verein"
MEMBER_TOPUP_CODE = "Auffüller Verein"
GUEST_TOPUP_CODE = "Auffüller Gast"
PARTNER_TOPUP_FALLBACK_LABEL = "Auffüller eines Tandemloads – Partner-Verein Auffüller Partner-Verein"



# ---------------------------------------------------------
# Helpers: Parsing
# ---------------------------------------------------------
def _dec(raw: Optional[str], default: Decimal = Decimal("0.00")) -> Decimal:
    """Robust: '22,00', '22.00', ' 22 ', '22 €'."""
    if raw is None:
        return default
    s = str(raw).strip().replace("€", "").replace(" ", "").replace(",", ".")
    if not s:
        return default
    try:
        return Decimal(s)
    except InvalidOperation:
        return default


def _informative_net_price_map(
    code: str,
    prices: Dict[int, Decimal],
    prices_active: Set[int],
    vat_rate: Optional[Decimal],
) -> Dict[int, Decimal]:
    """Informative Nettopreise ausschließlich für die vier KU-Status.

    Die Berechnung und Rundung entspricht bewusst der vorhandenen
    Abrechnungsfunktion. Fehlende Preise und 0 % MwSt erzeugen keinen Hinweis.
    """
    if not is_ku_credit_payout_applicable_status(code) or vat_rate is None:
        return {}
    vat = Decimal(str(vat_rate))
    if vat <= 0:
        return {}

    net_prices: Dict[int, Decimal] = {}
    for height_m in sorted(prices_active):
        gross = prices.get(height_m)
        if gross is None:
            continue
        net, _vat = BillingService.split_gross_into_net_and_vat(
            gross=Decimal(str(gross)),
            vat_rate=vat,
        )
        net_prices[int(height_m)] = net
    return net_prices


def _is_nz(raw: Optional[str]) -> bool:
    """
    Erkennt 'nz', 'NZ', 'Nz', 'nZ', 'nz.', 'NZ.' (case-insensitive)
    als Sonderwert "nicht zulässig".
    """
    if raw is None:
        return False
    return str(raw).strip().lower() in ("nz", "nz.")


def _parse_price_token(raw: Optional[str]) -> Tuple[str, Optional[Decimal]]:
    """
    Parst einen Preisfeld-Wert der Preismatrix.

    Rückgabe (kind, value):
      ("nz", None)       -> nicht zulässig (Zeile löschen / nicht anlegen)
      ("empty", None)    -> leere Eingabe (Validierungsfehler)
      ("invalid", None)  -> keine gültige Zahl und kein nz (Validierungsfehler)
      ("price", Decimal) -> gültiger Preis (auch 0,00 und negative Werte)

    raw is None bedeutet: Feld war nicht im Formular (NZ-Zelle) -> "nz".
    """
    if raw is None:
        return ("nz", None)
    s = str(raw).strip()
    if s == "":
        return ("empty", None)
    if s.lower() in ("nz", "nz."):
        return ("nz", None)
    cleaned = s.replace("€", "").replace(" ", "").replace(",", ".")
    try:
        return ("price", Decimal(cleaned))
    except InvalidOperation:
        return ("invalid", None)


def _membership_fee(raw: str) -> Decimal:
    value = raw.strip()
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+,\d{1,2}", value):
        value = value.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d+(?:[,.]\d{1,2})?", value):
        value = value.replace(",", ".")
    else:
        raise ValueError("Bitte einen gültigen positiven Beitrag mit höchstens zwei Nachkommastellen eingeben.")
    fee = Decimal(value)
    if fee <= 0 or fee > Decimal("99999999.99"):
        raise ValueError("Der Mitgliedsbeitrag muss größer als 0 und kleiner als 100.000.000 € sein.")
    return fee


def _int(raw: Optional[str], default: int = 0) -> int:
    try:
        if raw is None:
            return default
        s = str(raw).strip()
        if not s:
            return default
        return int(s)
    except Exception:
        return default


def _parse_date_any(s: str) -> Optional[date]:
    """Akzeptiert TT.MM.JJJJ oder YYYY-MM-DD."""
    s = (s or "").strip()
    if not s:
        return None
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise ValueError("invalid date")


# ---------------------------------------------------------
# Helper: Schirmmiete-Konfiguration für die Preismatrix
# ---------------------------------------------------------
def _build_canopy_rent_config(config: Optional[BillingConfig]) -> Dict[str, dict]:
    """
    Baut die Schirmmiete-Datenstruktur für das Template.
    Diese Werte sind NICHT höhenabhängig und gelten global.

    Keys müssen zum Template passen:
      - verein
      - gast
      - tandemmaster
    """
    z = Decimal("0.00")

    # Fallback: keine BillingConfig vorhanden
    if not config:
        return {
            "verein": {
                "label": BillingService._rent_category_label("member"),
                "price": z,
                "max_count": 0,
                "vat_rate": z,
            },
            "partner_verein": {
                "label": BillingService._rent_category_label("partner_member"),
                "price": z,
                "max_count": 0,
                "vat_rate": z,
            },
            "gast": {
                "label": BillingService._rent_category_label("guest"),
                "price": z,
                "max_count": 0,
                "vat_rate": z,
            },
            "tandemmaster": {
                "label": BillingService._rent_category_label("tm"),
                "price": z,
                "max_count": 0,
                "vat_rate": z,
            },
        }

    # Normale Konfiguration aus BillingConfig
    return {
        "verein": {
            "label": BillingService._rent_category_label("member"),
            "price": Decimal(str(getattr(config, "canopy_rent_member_eur", 0) or "0.00")),
            "max_count": int(getattr(config, "canopy_rent_member_max_count", 0) or 0),
            "vat_rate": Decimal(str(getattr(config, "canopy_rent_member_vat_rate", 0) or "0.00")),
        },
        # Partner-Verein nutzt dieselbe Logik/Preise wie Verein.
        "partner_verein": {
            "label": BillingService._rent_category_label("partner_member"),
            "price": Decimal(str(getattr(config, "canopy_rent_partner_member_eur", 0) or "0.00")),
            "max_count": int(getattr(config, "canopy_rent_partner_member_max_count", 0) or 0),
            "vat_rate": Decimal(str(getattr(config, "canopy_rent_partner_member_vat_rate", 0) or "0.00")),
        },
        "gast": {
            "label": BillingService._rent_category_label("guest"),
            "price": Decimal(str(getattr(config, "canopy_rent_guest_eur", 0) or "0.00")),
            "max_count": int(getattr(config, "canopy_rent_guest_max_count", 0) or 0),
            "vat_rate": Decimal(str(getattr(config, "canopy_rent_guest_vat_rate", 0) or "0.00")),
        },
        "tandemmaster": {
            "label": BillingService._rent_category_label("tm"),
            "price": Decimal(str(getattr(config, "canopy_rent_tm_eur", 0) or "0.00")),
            "max_count": int(getattr(config, "canopy_rent_tm_max_count", 0) or 0),
            "vat_rate": Decimal(str(getattr(config, "canopy_rent_tm_vat_rate", 0) or "0.00")),
        },
    }

# ---------------------------------------------------------
# Helpers: Status/Matrix
# ---------------------------------------------------------
def _clean_label(code: str, label: str) -> str:
    """Return official labels while preserving technical status descriptions."""
    canonical = normalize_status_code(code)
    if canonical in OFFICIAL_STATUS_CODES:
        return status_display_label(canonical)
    if not label:
        return label
    if code in ("Schüler Ek 1", "Schüler Ek 2", "Schüler GK 6"):
        label = (
            label
            .replace(" - 250 €", "")
            .replace(" - 290 €", "")
            .replace(" - 600 €", "")
            .replace(" 250 €", "")
            .replace(" 290 €", "")
            .replace(" 600 €", "")
        )
    return label


def _is_excluded_from_jump_matrix(code: str) -> bool:
    """Entfernt Miete-* und Orga aus der Sprungpreis-Matrix."""
    if code in EXCLUDE_CODES_EXACT:
        return True
    for pref in EXCLUDE_STATUS_PREFIXES:
        if code.startswith(pref):
            return True
    return False


# ---------------------------------------------------------
# Preis-Matrix (GLOBAL) – via pricing_service
# ---------------------------------------------------------
def _format_price_conflict_label(
    code: str,
    height_m: int,
    statuses: Dict[str, StatusDefinition],
) -> str:
    sd = statuses.get(code)
    label = _clean_label(code, sd.label or code) if sd is not None else code
    return f"{label} ({height_m} m)"


def _find_used_price_conflicts(period_id: int, form) -> List[str]:
    """
    Prüft nur tatsächlich geänderte Preise. Bereits verwendete Preise dürfen
    nicht überschrieben werden; unbenutzte Preise derselben Matrix schon.
    """
    existing_prices = _load_prices_map(period_id)
    statuses = _active_status_defs_canonical()
    used_jump_keys = _used_jump_price_keys_by_invoices(period_id)

    conflicts: List[str] = []
    seen_conflicts: Set[str] = set()

    for code_raw in form.getlist("status_code"):
        code = normalize_status_code(code_raw)
        if _is_excluded_from_jump_matrix(code):
            continue

        vat_val = _dec(form.get(f"vat_{code}"), default=Decimal("0.00"))
        sd = (
            StatusDefinition.query
            .filter_by(code=code, is_active=True)
            .order_by(StatusDefinition.valid_from.desc())
            .first()
        )
        old_vat = (
            Decimal(str(sd.vat_rate))
            if sd is not None and sd.vat_rate is not None
            else Decimal("0.00")
        )
        if vat_val != old_vat and any(used_code == code for used_code, _ in used_jump_keys):
            label = _clean_label(code, sd.label or code) if sd is not None else code
            vat_conflict = f"MwSt für {label}"
            if vat_conflict not in seen_conflicts:
                conflicts.append(vat_conflict)
                seen_conflicts.add(vat_conflict)

        for h in VALID_HEIGHTS:
            new_price = _dec(form.get(f"price_{code}_{h}"), default=Decimal("0.00"))
            existing = existing_prices.get((code, int(h)))
            old_price = (
                Decimal(str(existing.price_eur))
                if existing is not None
                else Decimal("0.00")
            )
            if new_price == old_price:
                continue
            if (code, int(h)) not in used_jump_keys:
                continue

            label = _format_price_conflict_label(code, int(h), statuses)
            if label not in seen_conflicts:
                conflicts.append(label)
                seen_conflicts.add(label)

    old_orga_amount = Decimal(str(_load_orga_for_period(period_id).get("amount") or "0.00"))
    new_orga_amount = _dec(form.get("orga_fee_eur"), default=Decimal("0.00"))
    if new_orga_amount != old_orga_amount and _orga_price_is_used_by_invoices(period_id):
        conflicts.append("Orga – Organisationspauschale")

    return conflicts


# ---------------------------------------------------------
# Ausbildungskurse (Phase 2) – Kursdefinitionen + Kurspreise
# ---------------------------------------------------------
def _active_courses_ordered() -> List[Course]:
    """Aktive Kursdefinitionen in fachlicher Reihenfolge (sort_order, id).

    Entspricht der bestehenden Preismatrix-Logik, die nur aktive Statusdefinitionen
    zeigt: inaktive Kurse werden in der Kurssektion nicht angeboten/bearbeitet
    (sie bleiben in der DB für Historie erhalten, sind aber nicht buchbar).
    """
    return (
        Course.query
        .filter(Course.is_active.is_(True))
        .order_by(Course.sort_order.asc(), Course.id.asc())
        .all()
    )


def _course_price_map(period_id: Optional[int]) -> Dict[int, CoursePrice]:
    if not period_id:
        return {}
    rows = CoursePrice.query.filter_by(period_id=period_id).all()
    return {int(row.course_id): row for row in rows}


def _used_course_codes_for_period(period_id: Optional[int]) -> Set[str]:
    """
    Kurscodes, deren (pauschaler) Kurspreis in dieser Periode bereits in einer
    endgültigen Rechnung verwendet wurde (konservativ über Rechnungsdatum in der
    Perioden-Gültigkeit). In Phase 2 i. d. R. leer (Kursrechnungen ab Phase 3).
    Schützt vorhandene Kurspreise vor nachträglicher Änderung.
    """
    if not period_id:
        return set()
    period = db.session.get(BillingPricePeriod, int(period_id))
    if period is None:
        return set()

    known = {c.code for c in _active_courses_ordered()}
    q = (
        db.session.query(InvoiceItem.manual_position_code)
        .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
        .filter(
            Invoice.stage == "final",
            Invoice.is_deleted.is_(False),
            Invoice.pricing_period_id == int(period_id),
            InvoiceItem.manual_position_code.isnot(None),
        )
    )
    found = {row[0] for row in q.all() if row[0]}
    return {code for code in found if code in known}


def _course_rows_for_period(
    period_id: int,
    *,
    include_inactive_historical: bool = False,
) -> List[dict]:
    """Gemeinsame Kursdaten für HTML-Verwaltung und PDF-Dokumentation.

    Die Verwaltung erhält weiterhin nur aktive Kurse. Für das PDF werden
    zusätzlich inaktive Kurse aufgenommen, sofern die ausgewählte Periode einen
    gespeicherten Kurspreis enthält. Ein gespeicherter Preis von 0,00 € gilt
    dabei ausdrücklich als eingerichtet.
    """
    course_price_map = _course_price_map(period_id)
    used_course_codes = _used_course_codes_for_period(period_id)
    courses = _active_courses_ordered()

    if include_inactive_historical and course_price_map:
        active_course_ids = {int(course.id) for course in courses}
        historical_course_ids = [
            course_id for course_id in course_price_map
            if course_id not in active_course_ids
        ]
        if historical_course_ids:
            courses.extend(
                Course.query
                .filter(
                    Course.is_active.is_(False),
                    Course.id.in_(historical_course_ids),
                )
                .order_by(Course.sort_order.asc(), Course.id.asc())
                .all()
            )

    rows: List[dict] = []
    for course in courses:
        course_price = course_price_map.get(int(course.id))
        has_price = (
            course_price is not None and course_price.price_eur is not None
        )
        if not course.is_active and not has_price:
            continue
        rows.append({
            "code": course.code,
            "name": course.name,
            "price": course_price.price_eur if has_price else None,
            "vat_rate": course_price.vat_rate if has_price else None,
            "has_price": has_price,
            "is_active": bool(course.is_active),
            "locked": course.code in used_course_codes,
        })
    return rows


def _parse_course_decimal(raw: Optional[str]):
    """
    Strikte Dezimalprüfung für Kursfelder.
    Rückgabe (kind, value):
      ("empty", None)   – leeres Feld (keine Änderung / bleibt fehlend)
      ("invalid", None) – keine gültige, endliche Zahl
      ("price", Decimal) – endliche Zahl (>= 0, auf Cent gerundet)
    Akzeptiert deutsches Format (1.234,56) und Punkt-Dezimal (230.00).
    Lehnt NaN, Infinity, -Infinity, negative Werte und ungültige Zeichen ab.
    """
    if raw is None:
        return ("empty", None)
    s = str(raw).strip()
    if s == "":
        return ("empty", None)
    s = s.replace("€", "").replace(" ", "")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    try:
        value = Decimal(s)
    except InvalidOperation:
        return ("invalid", None)
    # NaN / sNaN / Infinity / -Infinity zuverlässig ausschließen.
    try:
        if not value.is_finite():
            return ("invalid", None)
    except Exception:
        return ("invalid", None)
    try:
        value = value.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return ("invalid", None)
    if not value.is_finite() or value < 0:
        return ("invalid", None)
    return ("price", value)


def _admin_actor() -> str:
    try:
        return (session.get("admin_user") or session.get("username") or "admin").strip() or "admin"
    except Exception:
        return "admin"


def _used_special_status_price_keys(period_id: int) -> Set[Tuple[int, int]]:
    """Sonderpreise abgeschlossener Loads oder nicht stornierter Rechnungen sperren."""
    completed_load_rows = (
        db.session.query(
            LoadEntry.pricing_special_status_id,
            LoadEntry.height_m,
        )
        .join(Load, Load.id == LoadEntry.load_id)
        .filter(
            Load.pricing_model_id == period_id,
            Load.status == "completed",
            LoadEntry.pricing_special_status_id.is_not(None),
        )
        .distinct()
        .all()
    )
    invoiced_rows = (
        db.session.query(
            LoadEntry.pricing_special_status_id,
            LoadEntry.height_m,
        )
        .select_from(Invoice)
        .join(InvoiceItem, InvoiceItem.invoice_id == Invoice.id)
        .join(LoadEntry, LoadEntry.id == InvoiceItem.load_entry_id)
        .join(Load, Load.id == LoadEntry.load_id)
        .filter(
            Invoice.is_deleted.is_(False),
            Load.pricing_model_id == period_id,
            LoadEntry.pricing_special_status_id.is_not(None),
        )
        .distinct()
        .all()
    )
    return {
        (int(status_id), int(height_m))
        for status_id, height_m in (*completed_load_rows, *invoiced_rows)
        if status_id is not None and height_m is not None
    }


def _special_status_use_reason(special_status: PricingSpecialStatus) -> Optional[str]:
    status_id = int(special_status.id)
    name = special_status.name
    status_snapshot_filter = or_(
        LoadEntry.pricing_special_status_id == status_id,
        LoadEntry.pricing_special_status_name_snapshot == name,
    )
    invoice = InvoiceItem.query.join(
        Invoice, Invoice.id == InvoiceItem.invoice_id
    )
    if invoice.filter(
        InvoiceItem.pricing_special_status_id == status_id
    ).first():
        return "Rechnung"
    if invoice.filter(
        InvoiceItem.pricing_special_status_name_snapshot == name
    ).first():
        return "Rechnungssnapshot"
    load_entry_invoice = (
        db.session.query(InvoiceItem.id)
        .join(Invoice, Invoice.id == InvoiceItem.invoice_id)
        .join(LoadEntry, LoadEntry.id == InvoiceItem.load_entry_id)
        .filter(status_snapshot_filter)
        .first()
    )
    if load_entry_invoice:
        return "Rechnung"
    completed_load_reference = (
        db.session.query(LoadEntry.id)
        .join(Load, Load.id == LoadEntry.load_id)
        .filter(status_snapshot_filter, Load.status == "completed")
        .first()
    )
    if completed_load_reference:
        return "abgeschlossenes Load"
    price_snapshot_reference = (
        db.session.query(LoadEntry.id)
        .join(Load, Load.id == LoadEntry.load_id)
        .filter(
            status_snapshot_filter,
            LoadEntry.pricing_special_status_price_snapshot_eur.is_not(None),
        )
        .first()
    )
    if price_snapshot_reference:
        return "Preissnapshot"
    return None


def _detach_special_status_load_entries(status_id: int) -> None:
    LoadEntry.query.filter_by(pricing_special_status_id=status_id).update(
        {LoadEntry.pricing_special_status_id: None},
        synchronize_session=False,
    )


def _find_inconsistent_ku_payout_basis(period_id: int, statuses: Optional[Dict[str, StatusDefinition]] = None) -> List[Dict[str, object]]:
    """Findet innerhalb derselben Periode inkonsistente KU-Vergütungsregeln pro Status."""
    rows = BillingPrice.query.filter_by(period_id=period_id).all()
    grouped: Dict[str, set[str]] = {}

    for row in rows:
        code = normalize_status_code(getattr(row, "status_code", "") or "")
        if not code or not is_ku_credit_payout_applicable_status(code):
            continue
        basis = (getattr(row, "ku_credit_payout_basis", None) or "gross").strip().lower()
        if basis not in {"gross", "net"}:
            basis = "gross"
        grouped.setdefault(code, set()).add(basis)

    inconsistencies: List[Dict[str, object]] = []
    for code, values in sorted(grouped.items()):
        if len(values) <= 1:
            continue
        label = code
        if statuses:
            sd = statuses.get(code)
            if sd is not None:
                label = _clean_label(code, sd.label or code)
        display_values = ["Brutto" if value == "gross" else "Netto" for value in sorted(values)]
        inconsistencies.append({
            "code": code,
            "label": label,
            "values": display_values,
        })

    return inconsistencies


def _ku_payout_basis_map(period_id: int) -> Dict[str, List[dict]]:
    """Gespeicherte KU-Basis je Status und Höhe für HTML und PDF."""
    rows = (
        BillingPrice.query
        .filter_by(period_id=period_id)
        .order_by(
            BillingPrice.status_code.asc(),
            BillingPrice.height_m.asc(),
            BillingPrice.id.asc(),
        )
        .all()
    )
    grouped: Dict[str, List[dict]] = {}
    for price_row in rows:
        code = normalize_status_code(price_row.status_code)
        if not is_ku_credit_payout_applicable_status(code):
            continue
        basis = (price_row.ku_credit_payout_basis or "").strip().lower()
        grouped.setdefault(code, []).append({
            "height_m": int(price_row.height_m),
            "basis": basis,
            "label": {
                "gross": "Bruttopreis",
                "net": "Nettopreis",
            }.get(basis, "nicht eingerichtet"),
        })
    return grouped


def _ku_basis_display(bases: List[dict]) -> Tuple[Optional[str], List[dict]]:
    """Einheitliche Bezeichnung oder detaillierte Höhenangaben liefern."""
    if not bases:
        return None, []
    labels = sorted({item["label"] for item in bases})
    if len(labels) == 1 and labels[0] in {"Bruttopreis", "Nettopreis"}:
        return labels[0], []
    label = "Unterschiedlich je Höhe" if len(labels) > 1 else labels[0]
    return label, bases


# ---------------------------------------------------------
# GET: Preismatrix
# ---------------------------------------------------------
@bp_pricing.route("/", methods=["GET"])
def pricing_matrix():
    periods_all = BillingPricePeriod.query.order_by(BillingPricePeriod.valid_from.desc()).all()
    periods = periods_all
    show_inactive_special_statuses = (
        request.args.get("show_inactive_special_statuses") == "1"
    )
    has_inactive_special_statuses = PricingSpecialStatus.query.filter(
        PricingSpecialStatus.is_active.is_(False)
    ).first() is not None
    today = date.today()
    period_by_id = {p.id: p for p in periods}

    # Global: Perioden, die irgendwo Preise haben
    global_priced_period_ids = _global_priced_period_ids()

    # Valid heute + abgelaufen (für Anzeige)
    valid_today_ids: Set[int] = set()
    expired_ids: Set[int] = set()
    period_is_expired: Dict[int, bool] = {}

    for pid in global_priced_period_ids:
        p = period_by_id.get(pid)
        if not p:
            continue
        if _period_is_active_today(p, today):
            valid_today_ids.add(pid)
            period_is_expired[pid] = False
        else:
            expired_ids.add(pid)
            period_is_expired[pid] = True

    expired_periods_exist = bool(expired_ids)

    # Der DB-Marker wird unabhängig von Gültigkeit und Preisbestand angezeigt.
    # So bleibt auch eine Abweichung zwischen angezeigter und gespeicherter
    # Matrix sichtbar, bis der Benutzer ausdrücklich eine andere Matrix aktiviert.
    active_work_period_id: Optional[int] = None
    active_work_period: Optional[BillingPricePeriod] = None
    active_work_period_error: Optional[str] = None
    active_work_period_confirmed = False
    try:
        active_work_period = get_active_work_period()
        active_work_period_id = active_work_period.id
        active_work_period_confirmed = is_work_period_confirmed(active_work_period.id)
    except PricingConfigurationError as exc:
        active_work_period_error = str(exc)

    active_work_period_valid_today = bool(
        active_work_period and active_work_period.is_active_on(today)
    )
    active_work_period_has_prices = bool(
        active_work_period_id in global_priced_period_ids
    )

    # GET dient ausschließlich der Anzeige/Bearbeitung und verändert niemals
    # den Aktivmarker. Ohne explizite Auswahl wird lediglich eine bepreisete
    # Matrix zur Bearbeitung geöffnet; das ist keine Arbeitsmatrix-Auswahl.
    requested_period_id = request.args.get("period_id", type=int)
    selected_period_id: Optional[int] = None
    selected_period: Optional[BillingPricePeriod] = None
    explicit_request = requested_period_id is not None

    if requested_period_id is not None:
        selected_period = period_by_id.get(requested_period_id)
        if selected_period is None:
            flash(
                "Die gewählte Preismatrix existiert nicht. "
                "Bitte eine gültige Preismatrix auswählen.",
                "warning",
            )
        else:
            selected_period_id = selected_period.id
    elif not explicit_request:
        selected_period = next(
            (p for p in periods if p.id in global_priced_period_ids),
            None,
        )
        if selected_period is not None:
            selected_period_id = selected_period.id

    no_active_matrix = not active_work_period_confirmed

    # Matrix / Preise nur laden, wenn gesetzt
    statuses = _active_status_defs_canonical()
    matrix: Dict[str, dict] = {}
    prices_map: Dict[Tuple[str, int], BillingPrice] = {}
    ku_bases_by_code: Dict[str, List[dict]] = {}
    used_price_keys: Set[str] = set()
    used_vat_codes: Set[str] = set()
    orga_price_locked = False
    payout_basis_inconsistencies: List[Dict[str, object]] = []
    special_prices_map: Dict[Tuple[int, int], PricingSpecialStatusPrice] = {}
    special_used_price_keys: Set[Tuple[int, int]] = set()

    if selected_period_id:
        prices_map = _load_prices_map(selected_period_id)
        ku_bases_by_code = _ku_payout_basis_map(selected_period_id)
        used_price_keys = _used_price_key_tokens(selected_period_id)
        used_vat_codes = _used_vat_status_codes(selected_period_id)
        orga_price_locked = _orga_price_is_used_by_invoices(selected_period_id)
        special_prices_map = {
            (int(row.special_status_id), int(row.height_m)): row
            for row in PricingSpecialStatusPrice.query.filter_by(
                period_id=selected_period_id
            ).all()
        }
        special_used_price_keys = _used_special_status_price_keys(selected_period_id)
        payout_basis_inconsistencies = _find_inconsistent_ku_payout_basis(selected_period_id, statuses)
        if payout_basis_inconsistencies:
            status_labels = ", ".join(item["label"] for item in payout_basis_inconsistencies)
            flash(
                "Hinweis: Für folgende Status sind innerhalb der Periode unterschiedliche KU-Vergütungsregeln hinterlegt: "
                f"{status_labels}.",
                "warning",
            )


    codes_for_matrix = [c for c in statuses.keys() if not _is_excluded_from_jump_matrix(c)]

    # Sortierung: AFF-Lehrer unter Fallschirmsprunglehrer, Schüler-AFF-2-Lehrer unter Schüler GK 6, Schüler-AFF-1-Lehrer unter Schüler-AFF-2-Lehrer
    def move_after(code_list, code_to_move, after_code):
        move_norm = normalize_status_code(code_to_move)
        after_norm = normalize_status_code(after_code)

        move_code = next((c for c in code_list if normalize_status_code(c) == move_norm), None)
        after_ref = next((c for c in code_list if normalize_status_code(c) == after_norm), None)

        if move_code and after_ref and move_code != after_ref:
            code_list.remove(move_code)
            idx = code_list.index(after_ref) + 1
            code_list.insert(idx, move_code)

    # 1. AFF-Lehrer unter Fallschirmsprunglehrer ("Lehrer")
    move_after(codes_for_matrix, "Aff-Lehrer", "Lehrer")
    # Klassische Ausbildungskurse in fachlicher Reihenfolge halten,
    # unabhängig vom gespeicherten sort_order (auch Alt-Datenbanken).
    move_after(codes_for_matrix, "Schüler Ek 1", "Schüler")
    move_after(codes_for_matrix, "Schüler Ek 2", "Schüler Ek 1")
    move_after(codes_for_matrix, "Schüler Ergänz 4", "Schüler Ek 2")
    move_after(codes_for_matrix, "Schüler GK 6", "Schüler Ergänz 4")
    # 2. Schüler-AFF-2-Lehrer unter Schüler GK 6
    move_after(codes_for_matrix, "Schueler-Aff-2", "Schüler GK 6")
    # 3. Schüler-AFF-1-Lehrer unter Schüler-AFF-2-Lehrer
    move_after(codes_for_matrix, "Schueler-Aff-1", "Schueler-Aff-2")

    # Partner-Topup immer direkt hinter den letzten Auffüller-Status setzen.
    if PARTNER_TOPUP_CODE in codes_for_matrix:
        codes_for_matrix.remove(PARTNER_TOPUP_CODE)

    if GUEST_TOPUP_CODE in codes_for_matrix:
        idx = codes_for_matrix.index(GUEST_TOPUP_CODE) + 1
        codes_for_matrix.insert(idx, PARTNER_TOPUP_CODE)
    elif MEMBER_TOPUP_CODE in codes_for_matrix:
        idx = codes_for_matrix.index(MEMBER_TOPUP_CODE) + 1
        codes_for_matrix.insert(idx, PARTNER_TOPUP_CODE)
    else:
        codes_for_matrix.append(PARTNER_TOPUP_CODE)

    for code in codes_for_matrix:
        sd = statuses.get(code)

        if sd is not None:
            label = _clean_label(code, sd.label or code)
            vat_rate = sd.vat_rate if sd.vat_rate is not None else Decimal("0.00")
        elif code == PARTNER_TOPUP_CODE:
            label = PARTNER_TOPUP_FALLBACK_LABEL
            fallback_sd = statuses.get(MEMBER_TOPUP_CODE)
            vat_rate = (
                fallback_sd.vat_rate
                if fallback_sd is not None and fallback_sd.vat_rate is not None
                else Decimal("0.00")
            )
        else:
            label = code
            vat_rate = Decimal("0.00")

        row = {
            "code": code,
            "label": label,
            "vat_rate": vat_rate,
            "prices": {},
            "prices_active": set(),
            "ku_credit_payout_basis": "gross",
            "shows_ku_credit_payout_basis": is_ku_credit_payout_applicable_status(code),
        }
        for h in VALID_HEIGHTS:
            bp = prices_map.get((code, int(h)))
            if bp:
                row["prices"][h] = bp.price_eur
                row["prices_active"].add(h)
            elif code == PARTNER_TOPUP_CODE:
                fallback_bp = prices_map.get((MEMBER_TOPUP_CODE, int(h)))
                row["prices"][h] = fallback_bp.price_eur if fallback_bp else Decimal("0.00")
                if fallback_bp:
                    row["prices_active"].add(h)
            else:
                row["prices"][h] = Decimal("0.00")
        ku_bases = ku_bases_by_code.get(code, [])
        ku_basis_label, ku_basis_details = _ku_basis_display(ku_bases)
        row["ku_basis_label"] = ku_basis_label
        row["ku_basis_details"] = ku_basis_details
        row["ku_payout_bases"] = ku_bases
        if ku_basis_label == "Bruttopreis":
            row["ku_credit_payout_basis"] = "gross"
        elif ku_basis_label == "Nettopreis":
            row["ku_credit_payout_basis"] = "net"
        elif ku_bases:
            row["ku_credit_payout_basis"] = ku_bases[-1]["basis"] or "gross"
        row["net_prices"] = _informative_net_price_map(
            code,
            row["prices"],
            row["prices_active"],
            vat_rate,
        )
        matrix[code] = row

    special_matrix = []
    special_status_query = PricingSpecialStatus.query
    if not show_inactive_special_statuses:
        special_status_query = special_status_query.filter(
            PricingSpecialStatus.is_active.is_(True)
        )
    special_statuses = special_status_query.order_by(
        PricingSpecialStatus.is_active.desc(),
        PricingSpecialStatus.name.asc(),
    ).all()
    for special_status in special_statuses:
        special_matrix.append({
            "status": special_status,
            "use_reason": _special_status_use_reason(special_status),
            "prices": {
                height_m: (
                    special_prices_map[(special_status.id, int(height_m))].price_eur
                    if (special_status.id, int(height_m)) in special_prices_map
                    else Decimal("0.00")
                )
                for height_m in VALID_HEIGHTS
            },
            "prices_active": {
                height_m
                for height_m in VALID_HEIGHTS
                if (special_status.id, int(height_m)) in special_prices_map
            },
            "locked_heights": {
                height_m
                for height_m in VALID_HEIGHTS
                if (special_status.id, int(height_m)) in special_used_price_keys
            },
        })

    orga_rules: Dict[str, bool] = {}
    if selected_period_id:
        rules = BillingOrgaRule.query.filter_by(period_id=selected_period_id).all()
        orga_rules = {r.status_code: bool(r.apply_orga) for r in rules}

    config = BillingConfig.query.first()
    canopy_rent = _build_canopy_rent_config(config)

    orga = {"amount": Decimal("0.00"), "mode": "period", "vat_strategy": "max_status"}
    if selected_period_id:
        orga = _load_orga_for_period(selected_period_id)

    # --- Ausbildungskurse: gemeinsame Datenlogik für Verwaltung und PDF ---
    course_rows = []
    if selected_period_id:
        course_rows = _course_rows_for_period(selected_period_id)
    missing_course_prices = any(
        not row["has_price"] for row in course_rows
    )

    return render_template(
        "billing/index.html",
        periods=periods,
        heights=VALID_HEIGHTS,
        selected_period_id=selected_period_id,
        selected_period=selected_period,
        active_work_period_id=active_work_period_id,
        active_work_period=active_work_period,
        active_work_period_error=active_work_period_error,
        active_work_period_confirmed=active_work_period_confirmed,
        active_work_period_valid_today=active_work_period_valid_today,
        active_work_period_has_prices=active_work_period_has_prices,
        matrix=matrix,
        special_matrix=special_matrix,
        course_rows=course_rows,
        missing_course_prices=missing_course_prices,
        used_price_keys=used_price_keys,
        used_vat_codes=used_vat_codes,
        orga_price_locked=orga_price_locked,
        canopy_rent=canopy_rent,
        orga=orga,
        orga_rules=orga_rules,
        priced_period_ids=global_priced_period_ids,      # alle Matrizen mit Preisen (für Bearbeitung)
        global_priced_period_ids=global_priced_period_ids,
        valid_today_ids=valid_today_ids,                 # nur Statusanzeige "heute gültig"
        expired_period_ids=expired_ids,
        period_is_expired=period_is_expired,
        today=today,
        expired_warning=False,
        expired_name="",
        expired_on="",
        no_active_matrix=no_active_matrix,
        expired_periods_exist=expired_periods_exist,
        show_inactive_special_statuses=show_inactive_special_statuses,
        has_inactive_special_statuses=has_inactive_special_statuses,
        special_status_candidate_id=request.args.get(
            "special_status_candidate_id", type=int
        ),
    )


@bp_pricing.route("/special-status/manage", methods=["POST"])
def manage_special_status():
    period_id = request.form.get("period_id", type=int)
    show_inactive = request.form.get("show_inactive_special_statuses") == "1"
    action = request.form.get("action")
    candidate_id = None

    def redirect_to_matrix():
        return redirect(url_for(
            "pricing.pricing_matrix",
            period_id=period_id,
            show_inactive_special_statuses="1" if show_inactive else None,
            special_status_candidate_id=candidate_id,
        ))

    if action == "create":
        name = (request.form.get("special_status_new_name") or "").strip()
        description = (
            request.form.get("special_status_new_description") or ""
        ).strip()
        if not name or len(name) > 100:
            flash("Sonderstatusnamen müssen 1 bis 100 Zeichen lang sein.", "danger")
            return redirect_to_matrix()
        if len(description) > 255:
            flash("Sonderstatusbeschreibungen dürfen höchstens 255 Zeichen lang sein.", "danger")
            return redirect_to_matrix()

        duplicate = PricingSpecialStatus.query.filter(
            db.func.lower(PricingSpecialStatus.name) == name.lower()
        ).first()
        if duplicate:
            if duplicate.is_active:
                flash("Der Sonderstatus existiert bereits und ist aktiv.", "info")
            else:
                flash(
                    "Sonderstatus existiert bereits. Möchten Sie ihn reaktivieren?",
                    "warning",
                )
                show_inactive = True
                candidate_id = duplicate.id
        else:
            db.session.add(PricingSpecialStatus(
                name=name,
                description=description or None,
                is_active=request.form.get("special_status_new_active") == "1",
            ))
            db.session.commit()
            flash(f"Sonderstatus „{name}“ wurde angelegt.", "success")
        return redirect_to_matrix()

    status_id = request.form.get("manage_special_status_id", type=int)
    if not status_id:
        flash("Kein Sonderstatus ausgewählt.", "danger")
        return redirect_to_matrix()
    special_status = PricingSpecialStatus.query.get_or_404(status_id)

    if action == "delete":
        if _special_status_use_reason(special_status):
            flash(
                "Der Sonderstatus wurde bereits verwendet und kann nur deaktiviert werden.",
                "warning",
            )
        else:
            special_status_id = special_status.id
            special_status_name = special_status.name
            _detach_special_status_load_entries(special_status_id)
            PricingSpecialStatusPrice.query.filter_by(
                special_status_id=special_status_id
            ).delete(synchronize_session=False)
            db.session.delete(special_status)
            db.session.commit()
            flash(f"Sonderstatus „{special_status_name}“ wurde gelöscht.", "success")
        return redirect_to_matrix()

    if action == "reactivate":
        special_status.is_active = True
        db.session.commit()
        flash(f"Sonderstatus „{special_status.name}“ wurde reaktiviert.", "success")
        return redirect_to_matrix()

    name = (
        request.form.get(f"special_status_name_{special_status.id}") or ""
    ).strip()
    description = (
        request.form.get(f"special_status_description_{special_status.id}") or ""
    ).strip()
    if not name or len(name) > 100:
        flash("Sonderstatusnamen müssen 1 bis 100 Zeichen lang sein.", "danger")
        return redirect_to_matrix()
    if len(description) > 255:
        flash("Sonderstatusbeschreibungen dürfen höchstens 255 Zeichen lang sein.", "danger")
        return redirect_to_matrix()

    duplicate = (
        PricingSpecialStatus.query
        .filter(db.func.lower(PricingSpecialStatus.name) == name.lower())
        .filter(PricingSpecialStatus.id != special_status.id)
        .first()
    )
    if duplicate:
        if duplicate.is_active:
            flash("Der Sonderstatus existiert bereits und ist aktiv.", "info")
        else:
            flash(
                "Sonderstatus existiert bereits. Möchten Sie ihn reaktivieren?",
                "warning",
            )
            show_inactive = True
            candidate_id = duplicate.id
        return redirect_to_matrix()

    special_status.name = name
    special_status.description = description or None
    special_status.is_active = (
        request.form.get(f"special_status_active_{special_status.id}") == "1"
    )
    db.session.commit()
    flash(f"Sonderstatus „{special_status.name}“ wurde gespeichert.", "success")
    return redirect_to_matrix()


def _price_list_filename(period_name) -> str:
    """
    Kurzer, stabiler Dateiname für die PDF-Preisliste.

    Ergebnis: "Preisliste_<Periode>.pdf"
    - kein "Abrechnung_"-Präfix, kein Zeitstempel
    - interne Zusatzlabel (z. B. "Kleinunternehmer brutt / netto") werden entfernt
    - Umlaute transliteriert, unbedenkliche Zeichen zu Unterstrichen
    """
    s = str(period_name or "").strip()
    # Interne Zusatzbezeichnungen entfernen (nicht zur Unterscheidung nötig).
    s = re.sub(r"\bkleinunternehmer\b.*$", "", s, flags=re.IGNORECASE).strip()
    # Umlaute transliterieren (robust im Content-Disposition-Header).
    for _a, _b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"),
                   ("Ä", "Ae"), ("Ö", "Oe"), ("Ü", "Ue"), ("ß", "ss")):
        s = s.replace(_a, _b)
    # Nur unbedenkliche Zeichen behalten; Whitespace -> Unterstriche.
    s = re.sub(r"[^A-Za-z0-9 \-]+", " ", s)
    s = re.sub(r"\s+", " ", s).strip().replace(" ", "_")
    return s or "Preisliste"


@bp_pricing.route("/price-list.pdf", methods=["GET"])
def price_list_pdf():
    # Der Export ist immer an die ausdrücklich ausgewählte Matrix gebunden.
    # Niemals stillschweigend auf die zentral aktive Arbeitsmatrix ausweichen.
    period_id = request.args.get("period_id", type=int)
    if period_id is None or period_id <= 0:
        abort(
            400,
            description=(
                "Für den PDF-Export ist eine gültige period_id erforderlich. "
                "Bitte die Preismatrix ausdrücklich auswählen."
            ),
        )

    selected_period = db.session.get(BillingPricePeriod, period_id)
    if selected_period is None:
        abort(
            404,
            description=(
                f"Die Preismatrix mit der ID {period_id} wurde nicht gefunden."
            ),
        )

    statuses = _active_status_defs_canonical()
    prices_map = _load_prices_map(period_id, include_historical=True)
    # Aktive Status entsprechen der HTML-Verwaltung. Deaktivierte oder nicht
    # mehr bekannte Status werden nur bei einem Preis in dieser Matrix ergänzt.
    pdf_statuses = dict(statuses)
    priced_status_codes = {code for code, _height in prices_map}
    historical_statuses = (
        StatusDefinition.query
        .order_by(
            StatusDefinition.sort_order.asc(),
            StatusDefinition.valid_from.desc(),
            StatusDefinition.id.desc(),
        )
        .all()
    )
    for status in historical_statuses:
        code = normalize_status_code(status.code)
        if code in pdf_statuses or code not in priced_status_codes:
            continue
        pdf_statuses[code] = status
    for code in sorted(priced_status_codes):
        if code not in pdf_statuses:
            pdf_statuses[code] = None

    # Gespeicherte historische Höhen gehen nicht durch die aktuelle Auswahlliste
    # verloren. Ohne solche Preise bleibt die Darstellung wie in der HTML-Ansicht.
    jump_price_codes = {
        code for code in priced_status_codes
        if not _is_excluded_from_jump_matrix(code)
    }
    pdf_heights = sorted(
        set(VALID_HEIGHTS).union(
            int(height_m)
            for code, height_m in prices_map
            if code in jump_price_codes
        )
    )

    # Gemeinsame KU-Daten für die HTML-ähnliche Spalte im PDF.
    ku_bases_by_code = _ku_payout_basis_map(period_id)

    try:
        used_price_keys = _used_price_key_tokens(period_id)
        special_locked_keys = _used_special_status_price_keys(period_id)
    except Exception:
        used_price_keys = set()
        special_locked_keys = set()

    codes_for_matrix = [
        code for code in pdf_statuses
        if not _is_excluded_from_jump_matrix(code)
    ]

    # Gleiche Sortierung wie pricing_matrix()-View
    def move_after(code_list, code_to_move, after_code):
        move_norm = normalize_status_code(code_to_move)
        after_norm = normalize_status_code(after_code)
        move_code = next((c for c in code_list if normalize_status_code(c) == move_norm), None)
        after_ref = next((c for c in code_list if normalize_status_code(c) == after_norm), None)
        if move_code and after_ref and move_code != after_ref:
            code_list.remove(move_code)
            idx = code_list.index(after_ref) + 1
            code_list.insert(idx, move_code)

    move_after(codes_for_matrix, "Aff-Lehrer", "Lehrer")
    move_after(codes_for_matrix, "Schüler Ek 1", "Schüler")
    move_after(codes_for_matrix, "Schüler Ek 2", "Schüler Ek 1")
    move_after(codes_for_matrix, "Schüler Ergänz 4", "Schüler Ek 2")
    move_after(codes_for_matrix, "Schüler GK 6", "Schüler Ergänz 4")
    move_after(codes_for_matrix, "Schueler-Aff-2", "Schüler GK 6")
    move_after(codes_for_matrix, "Schueler-Aff-1", "Schueler-Aff-2")

    if PARTNER_TOPUP_CODE in codes_for_matrix:
        codes_for_matrix.remove(PARTNER_TOPUP_CODE)
    if GUEST_TOPUP_CODE in codes_for_matrix:
        idx = codes_for_matrix.index(GUEST_TOPUP_CODE) + 1
        codes_for_matrix.insert(idx, PARTNER_TOPUP_CODE)
    elif MEMBER_TOPUP_CODE in codes_for_matrix:
        idx = codes_for_matrix.index(MEMBER_TOPUP_CODE) + 1
        codes_for_matrix.insert(idx, PARTNER_TOPUP_CODE)
    else:
        codes_for_matrix.append(PARTNER_TOPUP_CODE)

    matrix_rows: List[dict] = []
    for code in codes_for_matrix:
        sd = pdf_statuses.get(code)
        is_active = code in statuses or code == PARTNER_TOPUP_CODE
        if sd is not None:
            label = _clean_label(code, sd.label or code)
            vat_rate = sd.vat_rate if sd.vat_rate is not None else Decimal("0.00")
        elif code == PARTNER_TOPUP_CODE:
            label = PARTNER_TOPUP_FALLBACK_LABEL
            fallback_sd = statuses.get(MEMBER_TOPUP_CODE)
            vat_rate = (
                fallback_sd.vat_rate
                if fallback_sd is not None and fallback_sd.vat_rate is not None
                else Decimal("0.00")
            )
        else:
            label = code
            vat_rate = None

        prices_by_height: Dict[int, Decimal] = {}
        prices_active: set = set()
        for h in pdf_heights:
            bp = prices_map.get((code, int(h)))
            if bp:
                prices_by_height[h] = Decimal(str(bp.price_eur or "0.00"))
                prices_active.add(h)
            elif code == PARTNER_TOPUP_CODE:
                fallback_bp = prices_map.get((MEMBER_TOPUP_CODE, int(h)))
                if fallback_bp:
                    prices_by_height[h] = Decimal(str((fallback_bp.price_eur if fallback_bp else Decimal("0.00")) or "0.00"))
                    prices_active.add(h)
                else:
                    prices_by_height[h] = Decimal("0.00")
            else:
                prices_by_height[h] = Decimal("0.00")

        ku_bases = ku_bases_by_code.get(code, [])
        ku_basis_label, ku_basis_details = _ku_basis_display(ku_bases)

        matrix_rows.append(
            {
                "code": code,
                "label": label,
                "is_active": is_active,
                "vat_rate": (
                    Decimal(str(vat_rate)) if vat_rate is not None else None
                ),
                "prices": prices_by_height,
                "prices_active": prices_active,
                "net_prices": _informative_net_price_map(
                    code,
                    prices_by_height,
                    prices_active,
                    vat_rate,
                ),
                "shows_ku_credit_payout_basis": (
                    is_ku_credit_payout_applicable_status(code)
                ),
                "ku_basis_label": ku_basis_label,
                "ku_basis_details": ku_basis_details,
            }
        )

    special_prices = (
        PricingSpecialStatusPrice.query
        .filter_by(period_id=period_id)
        .order_by(
            PricingSpecialStatusPrice.special_status_id.asc(),
            PricingSpecialStatusPrice.height_m.asc(),
            PricingSpecialStatusPrice.id.asc(),
        )
        .all()
    )
    special_prices_map = {
        (int(row.special_status_id), int(row.height_m)): Decimal(
            str(row.price_eur if row.price_eur is not None else "0.00")
        )
        for row in special_prices
    }
    # Auch historische Höhen außerhalb der aktuellen Auswahlliste dürfen nicht
    # aus der Dokumentation gespeicherter Sonderpreiszeilen verschwinden.
    special_heights = sorted(
        set(pdf_heights).union(
            int(row.height_m) for row in special_prices
        )
    )
    special_status_rows = []
    special_statuses = (
        PricingSpecialStatus.query
        .order_by(
            PricingSpecialStatus.is_active.desc(),
            PricingSpecialStatus.name.asc(),
            PricingSpecialStatus.id.asc(),
        )
        .all()
    )
    for special_status in special_statuses:
        prices_by_height = {
            height_m: special_prices_map.get(
                (special_status.id, int(height_m)),
                Decimal("0.00"),
            )
            for height_m in special_heights
        }
        prices_active = {
            height_m
            for height_m in special_heights
            if (special_status.id, int(height_m)) in special_prices_map
        }
        # Nur Definitionen mit einem Preis in genau dieser Matrix gehören in
        # deren Dokumentation. Der Aktivstatus ändert daran nichts.
        if not prices_active:
            continue
        special_status_rows.append({
            "name": special_status.name,
            "description": special_status.description,
            "is_active": bool(special_status.is_active),
            "prices": prices_by_height,
            "prices_active": prices_active,
            "locked_heights": {
                height_m
                for height_m in special_heights
                if (special_status.id, int(height_m)) in special_locked_keys
            },
        })

    orga_rules = {
        r.status_code: bool(r.apply_orga)
        for r in BillingOrgaRule.query.filter_by(period_id=period_id).all()
    }

    config = BillingConfig.query.first()
    canopy_rent = _build_canopy_rent_config(config)
    orga = _load_orga_for_period(period_id)
    orga_configured = (
        _get_orga_cfg_db(period_id) is not None
        or selected_period.orga_fee_eur is not None
    )

    # Nur als kompakter Hinweis bei tatsächlich abweichenden Höhenregeln.
    # Die Einzelwerte stehen direkt in der Spalte "Kleinunternehmer erhält".
    payout_basis_inconsistencies = _find_inconsistent_ku_payout_basis(
        period_id, pdf_statuses
    )

    course_rows = _course_rows_for_period(
        period_id,
        include_inactive_historical=True,
    )

    static_img_dir = os.path.join(current_app.root_path, "static", "img")
    logo_filename = getattr(config, "logo_filename", None) or "Head_Logo.png"
    logo_data_uri = _image_to_data_uri(os.path.join(static_img_dir, logo_filename))

    generated_at_local = now_local().replace(tzinfo=None)
    html = render_template(
        "billing/pricing_list_pdf.html",
        selected_period=selected_period,
        heights=pdf_heights,
        matrix_rows=matrix_rows,
        special_status_rows=special_status_rows,
        special_heights=special_heights,
        payout_basis_inconsistencies=payout_basis_inconsistencies,
        course_rows=course_rows,
        used_price_keys=used_price_keys,
        orga_rules=orga_rules,
        canopy_rent=canopy_rent,
        orga=orga,
        orga_configured=orga_configured,
        billing_config=config,
        logo_data_uri=logo_data_uri,
        generated_at_local=generated_at_local,
    )

    try:
        from weasyprint import HTML

        pdf_bytes = HTML(string=html, base_url=current_app.root_path).write_pdf()
    except Exception:
        healed, detail = ensure_weasyprint_pdf_runtime()
        if healed:
            try:
                from weasyprint import HTML

                pdf_bytes = HTML(string=html, base_url=current_app.root_path).write_pdf()
            except Exception:
                current_app.logger.exception(
                    "PDF-Export Preisliste fehlgeschlagen trotz Selbstheilung (Detail: %s)",
                    detail,
                )
                flash(
                    "PDF konnte nicht erstellt werden. Die automatische Offline-Nachinstallation der PDF-Runtime hat nicht ausgereicht.",
                    "danger",
                )
                return redirect(url_for("pricing.pricing_matrix", period_id=period_id))
        else:
            current_app.logger.exception(
                "PDF-Export Preisliste fehlgeschlagen, Selbstheilung nicht moeglich (Detail: %s)",
                detail,
            )
            flash(
                "PDF konnte nicht erstellt werden. Die Offline-PDF-Runtime (GTK/Cairo/Pango) fehlt im Projektordner.",
                "danger",
            )
            return redirect(url_for("pricing.pricing_matrix", period_id=period_id))

    filename = f"Preisliste_{_price_list_filename(selected_period.name)}.pdf"

    response = make_response(pdf_bytes)
    response.headers["Content-Type"] = "application/pdf"
    response.headers["Content-Disposition"] = f'inline; filename="{filename}"'
    return response
    
# ---------------------------------------------------------
# POST: Preismatrix speichern
# VARIANTE A (GLOBAL):
# - UI ist flugplatzunabhängig
# - Preise/Regeln/Orga werden global pro Periode gespeichert
# ---------------------------------------------------------
@bp_pricing.route("/save", methods=["POST"])
def save_prices():
    # Vor jeder Sonderstatus- oder Preisaktion: abgeschaffte und historisch
    # gesperrte Codes vollständig ablehnen, ohne andere Formularaktionen auszuführen.
    for code_raw in request.form.getlist("status_code"):
        write_error = status_code_write_error(code_raw)
        if write_error:
            period_id = request.form.get("period_id", type=int)
            flash(write_error, "danger")
            return redirect(url_for("pricing.pricing_matrix", period_id=period_id))

    # Vor jedem Schreibzugriff dieser Route: alle Mietpreise/Caps validieren.
    # Fehlende Felder älterer Teilformulare behalten ihren gespeicherten Wert.
    period_id = request.form.get("period_id", type=int)
    rent_values: Dict[str, Tuple[Decimal, int]] = {}
    rent_config = BillingConfig.query.first()
    rent_fields = (
        ("member", "canopy_rent_verein_eur", "canopy_rent_verein_max_count", "canopy_rent_member_eur", "canopy_rent_member_max_count"),
        ("partner_member", "canopy_rent_partner_verein_eur", "canopy_rent_partner_verein_max_count", "canopy_rent_partner_member_eur", "canopy_rent_partner_member_max_count"),
        ("guest", "canopy_rent_gast_eur", "canopy_rent_gast_max_count", "canopy_rent_guest_eur", "canopy_rent_guest_max_count"),
        ("tm", "canopy_rent_tandemmaster_eur", "canopy_rent_tandemmaster_max_count", "canopy_rent_tm_eur", "canopy_rent_tm_max_count"),
    )
    if rent_config:
        for category, price_form, cap_form, price_attr, cap_attr in rent_fields:
            raw_price = request.form.get(price_form)
            raw_cap = request.form.get(cap_form)
            if raw_price is None:
                raw_price = getattr(rent_config, price_attr)
            if raw_cap is None:
                raw_cap = getattr(rent_config, cap_attr)
            try:
                rent_values[category] = (
                    BillingService._validated_rent_price(raw_price, category),
                    BillingService._validated_rent_cap(raw_cap, category),
                )
            except PricingConfigurationError as exc:
                flash(str(exc), "danger")
                return redirect(url_for("pricing.pricing_matrix", period_id=period_id))

    reactivate_status_id = request.form.get("reactivate_special_status_id", type=int)
    if reactivate_status_id:
        special_status = PricingSpecialStatus.query.get_or_404(reactivate_status_id)
        special_status.is_active = True
        db.session.commit()
        flash(f"Sonderstatus „{special_status.name}“ wurde reaktiviert.", "success")
        return redirect(url_for(
            "pricing.pricing_matrix",
            period_id=request.form.get("period_id", type=int),
            show_inactive_special_statuses="1",
        ))

    # -----------------------------------------------------
    # 0) Pflichtparameter: Preisperiode
    # -----------------------------------------------------
    if not period_id:
        flash("Preisperiode erforderlich.", "danger")
        return redirect(url_for("pricing.pricing_matrix"))

    delete_status_id = request.form.get("delete_special_status_id", type=int)
    if delete_status_id:
        special_status = PricingSpecialStatus.query.get_or_404(delete_status_id)
        if _special_status_use_reason(special_status):
            flash(
                "Der Sonderstatus wurde bereits verwendet und kann nur deaktiviert werden.",
                "warning",
            )
        else:
            try:
                special_status_id = special_status.id
                special_status_name = special_status.name
                _detach_special_status_load_entries(special_status_id)
                PricingSpecialStatusPrice.query.filter_by(
                    special_status_id=special_status_id
                ).delete(synchronize_session=False)
                PricingSpecialStatus.query.filter_by(
                    id=special_status_id
                ).delete(synchronize_session=False)
                db.session.commit()
                flash(f"Sonderstatus „{special_status_name}“ wurde gelöscht.", "success")
            except Exception as e:
                db.session.rollback()
                flash(f"Fehler beim Löschen des Sonderstatus: {e}", "danger")
        return redirect(url_for("pricing.pricing_matrix", period_id=period_id))

    membership_fees = None
    fee_fields = ("membership_fee_normal", "membership_fee_reduced")
    if any(field in request.form for field in fee_fields):
        raw_fees = [(request.form.get(field) or "").strip() for field in fee_fields]
        if any(raw_fees):
            try:
                membership_fees = tuple(_membership_fee(value) for value in raw_fees)
            except ValueError as exc:
                flash(str(exc), "danger")
                return redirect(url_for("pricing.pricing_matrix", period_id=period_id))
        else:
            flash("Leere Mitgliedsbeiträge wurden nicht geändert; bitte beide Beiträge eintragen.", "warning")

    # -----------------------------------------------------
    # 1) Status-Codes aus dem Formular
    # -----------------------------------------------------
    status_codes = request.form.getlist("status_code")

    used_price_tokens: Set[str] = set()
    used_vat_codes: Set[str] = set()
    orga_is_locked = False
    locked_labels: List[str] = []
    seen_locked_labels: Set[str] = set()
    used_special_price_keys = _used_special_status_price_keys(period_id)
    duplicate_new_special_status: Optional[PricingSpecialStatus] = None
    duplicate_new_status_id: Optional[int] = None
    duplicate_new_status_is_active: Optional[bool] = None

    try:
        used_price_tokens = _used_price_key_tokens(period_id)
        used_vat_codes = _used_vat_status_codes(period_id)
        orga_is_locked = _orga_price_is_used_by_invoices(period_id)
    except Exception:
        # konservativ: Feldsperren nicht blockierend, falls Feld/Join noch nicht existiert
        used_price_tokens = set()
        used_vat_codes = set()
        orga_is_locked = False

    statuses = _active_status_defs_canonical()

    def _remember_locked(label: str) -> None:
        if label in seen_locked_labels:
            return
        seen_locked_labels.add(label)
        locked_labels.append(label)

    # -----------------------------------------------------
    # 0) Vorab-Validierung der Preisfelder (alles oder nichts)
    # -----------------------------------------------------
    # Leere Felder oder ungültige Texte führen zu einem Abbruch der gesamten
    # Speicherung. "nz" (nicht zulässig) und Zahlen (inkl. 0 und negativ) sind gültig.
    price_input_errors: List[str] = []
    for code_raw in status_codes:
        code = normalize_status_code(code_raw)
        if _is_excluded_from_jump_matrix(code):
            continue
        sd_err = statuses.get(code)
        disp_err = _clean_label(code, sd_err.label or code) if sd_err is not None else code
        for h in VALID_HEIGHTS:
            raw_check = request.form.get(f"price_{code}_{h}")
            kind_check, _val_check = _parse_price_token(raw_check)
            if kind_check in ("empty", "invalid"):
                price_input_errors.append(f"{disp_err} · {h} m")
    for special_id_raw in request.form.getlist("special_status_id"):
        sid_check = _int(special_id_raw, default=0)
        if not sid_check:
            continue
        ss_check = PricingSpecialStatus.query.get(sid_check)
        ss_name = ss_check.name if ss_check is not None else f"Sonderstatus {sid_check}"
        for h in VALID_HEIGHTS:
            raw_sp = request.form.get(f"special_status_price_{sid_check}_{h}")
            kind_sp_check, _v_sp = _parse_price_token(raw_sp)
            if kind_sp_check in ("empty", "invalid"):
                price_input_errors.append(f"{ss_name} ({h} m)")

    # -----------------------------------------------------
    # 0b) Vorab-Validierung Kurspreise (Ausbildungskurse)
    # -----------------------------------------------------
    parsed_courses: List[Dict[str, object]] = []
    course_input_errors: List[str] = []
    known_courses = {c.code: c for c in _active_courses_ordered()}
    for raw_code in request.form.getlist("course_code"):
        code = (raw_code or "").strip()
        course = known_courses.get(code)
        if course is None:
            continue  # Schutz vor Manipulation fremder Kurs-IDs
        price_kind, price_val = _parse_course_decimal(request.form.get(f"course_price_{code}"))
        vat_kind, vat_val = _parse_course_decimal(request.form.get(f"course_vat_{code}"))
        if price_kind == "invalid":
            course_input_errors.append(f"Kurspreis {course.name}")
            continue
        if vat_kind == "invalid":
            course_input_errors.append(f"MwSt. {course.name}")
            continue
        if vat_val is not None and vat_val > Decimal("100.00"):
            course_input_errors.append(f"MwSt. {course.name}")
            continue
        if price_kind == "empty" and vat_kind == "empty":
            continue  # keine Änderung / bleibt fehlend (NICHT 0 €)
        parsed_courses.append({
            "code": code,
            "name": course.name,
            "price": price_val if price_kind == "price" else None,
            "vat": vat_val if vat_kind == "price" else None,
        })

    if price_input_errors or course_input_errors:
        if price_input_errors:
            flash(
                "Bitte geben Sie für folgende Felder einen Preis oder „nz“ ein: "
                + ", ".join(price_input_errors),
                "danger",
            )
        if course_input_errors:
            flash(
                "Bitte gültige Werte (Kurspreis ≥ 0, MwSt. 0–100) eingeben für: "
                + ", ".join(course_input_errors),
                "danger",
            )
        return redirect(url_for("pricing.pricing_matrix", period_id=period_id))

    try:
        with db.session.begin_nested():
            if membership_fees is not None:
                period = db.session.get(BillingPricePeriod, period_id)
                if period is None:
                    raise ValueError("Preisperiode nicht gefunden.")
                period.membership_fee_normal, period.membership_fee_reduced = membership_fees

            # =================================================
            # 4) SPRUNGPREISE + MwSt
            # =================================================
            for code_raw in status_codes:
                code = normalize_status_code(code_raw)

                if _is_excluded_from_jump_matrix(code):
                    continue

                # MwSt-Satz aktualisieren (StatusDefinition)
                vat_val = _dec(request.form.get(f"vat_{code}"), default=Decimal("0.00"))
                # Denselben exakten Datensatz wie in der HTML-Anzeige aktualisieren.
                sd = statuses.get(code)
                if not isinstance(sd, StatusDefinition):
                    sd = None
                if (
                    sd is None
                    and code in TRAINING_STATUSES_ORDERED
                    and StatusDefinition.query.filter_by(code=code).first() is None
                ):
                    sd = StatusDefinition(
                        code=code,
                        label=status_display_label(code),
                        sort_order=300 + TRAINING_STATUSES_ORDERED.index(code),
                        vat_rate=vat_val,
                        is_active=True,
                        valid_from=now_local(),
                    )
                    db.session.add(sd)
                    db.session.flush()
                old_vat = (
                    Decimal(str(sd.vat_rate))
                    if sd is not None and sd.vat_rate is not None
                    else Decimal("0.00")
                )
                if sd:
                    if vat_val != old_vat and code in used_vat_codes:
                        label = _clean_label(code, sd.label or code)
                        _remember_locked(f"MwSt für {label}")
                    else:
                        sd.vat_rate = vat_val

                # Preise je Höhe. Das bisherige Status-Select bleibt der
                # Standard; gemischte Höhen können eigene Felder mitliefern.
                payout_basis: Optional[str]
                if is_ku_credit_payout_applicable_status(code):
                    raw_payout_basis = request.form.get(f"ku_credit_basis_{code}")
                    if raw_payout_basis is None:
                        payout_basis = None
                    else:
                        payout_basis = raw_payout_basis.strip().lower()
                        if payout_basis not in {"gross", "net"}:
                            payout_basis = "gross"
                else:
                    payout_basis = "gross"

                for h in VALID_HEIGHTS:
                    raw_value = request.form.get(f"price_{code}_{h}")
                    kind, price_val = _parse_price_token(raw_value)
                    token = f"{code}|{int(h)}"

                    # Exakte Codes; Aliasse oder Dubletten werden nicht still bereinigt.
                    candidates = (
                        BillingPrice.query
                        .filter_by(period_id=period_id, height_m=int(h))
                        .order_by(BillingPrice.id.asc())
                        .all()
                    )
                    for cand in candidates:
                        candidate_error = status_code_write_error(cand.status_code)
                        if candidate_error:
                            raise PricingConfigurationError(
                                f"Nichtkanonischer Preisstatus ID {cand.id}: {candidate_error}"
                            )
                    canonical_rows = [
                        cand for cand in candidates if cand.status_code == code
                    ]
                    if len(canonical_rows) > 1:
                        raise PricingConfigurationError(
                            f"Doppelter Preis '{code}' / {int(h)} m in Periode {period_id}."
                        )

                    # NZ: nur exakt zugehörige Zeilen; verwendete Preise bleiben gesperrt.
                    if kind == "nz":
                        if canonical_rows:
                            if token in used_price_tokens:
                                _remember_locked(
                                    _format_price_conflict_label(code, int(h), statuses)
                                )
                            else:
                                for row_to_delete in canonical_rows:
                                    db.session.delete(row_to_delete)
                        continue

                    if kind != "price":
                        # Durch Vorab-Validierung ausgeschlossen; defensiv überspringen.
                        continue

                    # Referenzzeile für alten Preis: nur der exakte Official-Code.
                    bp = canonical_rows[0] if canonical_rows else None
                    old_price = (
                        Decimal(str(bp.price_eur))
                        if bp is not None and bp.price_eur is not None
                        else Decimal("0.00")
                    )
                    old_basis = (
                        (bp.ku_credit_payout_basis or "gross").strip().lower()
                        if bp is not None
                        else "gross"
                    )
                    raw_height_basis = (
                        request.form.get(f"ku_credit_basis_{code}_{h}")
                        if is_ku_credit_payout_applicable_status(code)
                        else None
                    )
                    if raw_height_basis is not None:
                        payout_basis_for_height = raw_height_basis.strip().lower()
                        if payout_basis_for_height not in {"gross", "net"}:
                            payout_basis_for_height = "gross"
                    elif payout_basis is not None:
                        payout_basis_for_height = payout_basis
                    else:
                        # Ohne KU-Feld die vorhandene Höhenregel nicht überschreiben.
                        payout_basis_for_height = old_basis

                    is_locked_change = token in used_price_tokens and (
                        price_val != old_price or payout_basis_for_height != old_basis
                    )

                    if is_locked_change:
                        _remember_locked(_format_price_conflict_label(code, int(h), statuses))
                        continue

                    if bp is not None:
                        # Vorhandene exakte Preiszeile aktualisieren.
                        bp.price_eur = price_val
                        bp.ku_credit_payout_basis = payout_basis_for_height
                    else:
                        db.session.add(
                            BillingPrice(
                                period_id=period_id,
                                status_code=code,
                                height_m=int(h),
                                price_eur=price_val,
                                ku_credit_payout_basis=payout_basis_for_height,
                            )
                        )

            # =================================================
            # 4b) KURSPREISE (Ausbildungskurse) – ausschließlich course_price
            # =================================================
            used_course_codes = _used_course_codes_for_period(period_id)
            for item in parsed_courses:
                code = str(item["code"])
                course = known_courses.get(code)
                if course is None:
                    continue
                new_price = item["price"]
                new_vat = item["vat"]
                cp = (
                    CoursePrice.query
                    .filter_by(period_id=period_id, course_id=course.id)
                    .first()
                )
                if code in used_course_codes:
                    locked_change = (
                        cp is None
                        or (new_price is not None and new_price != cp.price_eur)
                        or (new_vat is not None and new_vat != cp.vat_rate)
                    )
                    if locked_change:
                        _remember_locked(f"Kurs {course.name}")
                        continue
                old_price = cp.price_eur if cp is not None else None
                old_vat = cp.vat_rate if cp is not None else None
                if cp is None:
                    if new_price is None:
                        continue  # ohne Preis keine Neuanlage
                    cp = CoursePrice(
                        period_id=period_id,
                        course_id=course.id,
                        price_eur=new_price,
                        vat_rate=new_vat if new_vat is not None else Decimal("0.00"),
                    )
                    db.session.add(cp)
                else:
                    if new_price is not None:
                        cp.price_eur = new_price
                    if new_vat is not None:
                        cp.vat_rate = new_vat
                final_price = cp.price_eur
                final_vat = cp.vat_rate
                if old_price != final_price or old_vat != final_vat:
                    db.session.add(
                        PriceAuditLog(
                            user=_admin_actor(),
                            action=f"Kurspreis '{course.name}' geändert",
                            old_value=str({
                                "price_eur": str(old_price) if old_price is not None else None,
                                "vat_rate": str(old_vat) if old_vat is not None else None,
                            }),
                            new_value=str({
                                "price_eur": str(final_price),
                                "vat_rate": str(final_vat),
                            }),
                            reason=f"Preismatrix Ausbildungskurse (Periode {period_id})",
                        )
                    )

            # =================================================
            # 4a) SONDERSTATUS UND PERIODENPREISE
            # =================================================
            for status_id_raw in request.form.getlist("special_status_id"):
                special_status_id = _int(status_id_raw, default=0)
                if not special_status_id:
                    continue
                special_status = PricingSpecialStatus.query.get(special_status_id)
                if special_status is None:
                    raise ValueError(f"Unbekannter Sonderstatus: {special_status_id}")

                name = (request.form.get(f"special_status_name_{special_status.id}") or "").strip()
                description = (
                    request.form.get(f"special_status_description_{special_status.id}") or ""
                ).strip()
                if not name or len(name) > 100:
                    raise ValueError("Sonderstatusnamen müssen 1 bis 100 Zeichen lang sein.")
                if len(description) > 255:
                    raise ValueError("Sonderstatusbeschreibungen dürfen höchstens 255 Zeichen lang sein.")
                duplicate = (
                    PricingSpecialStatus.query
                    .filter(db.func.lower(PricingSpecialStatus.name) == name.lower())
                    .filter(PricingSpecialStatus.id != special_status.id)
                    .first()
                )
                if duplicate:
                    raise ValueError(f"Der Sonderstatus „{name}“ existiert bereits.")

                special_status.name = name
                special_status.description = description or None
                special_status.is_active = (
                    request.form.get(f"special_status_active_{special_status.id}") == "1"
                )

                for height_m in VALID_HEIGHTS:
                    raw_price = request.form.get(
                        f"special_status_price_{special_status.id}_{height_m}"
                    )
                    # Feld nicht im Formular (z. B. NZ-Zelle) -> unverändert lassen.
                    # Nur explizites "nz" entfernt eine Sonderpreis-Zeile.
                    if raw_price is None:
                        continue
                    kind_sp, price_value = _parse_price_token(raw_price)
                    price_row = PricingSpecialStatusPrice.query.filter_by(
                        period_id=period_id,
                        special_status_id=special_status.id,
                        height_m=int(height_m),
                    ).first()

                    # NZ: Sonderpreis-Zeile entfernen (außer bereits historisch verwendet).
                    if kind_sp == "nz":
                        if price_row is not None:
                            key_sp = (special_status.id, int(height_m))
                            if key_sp in used_special_price_keys:
                                _remember_locked(f"{special_status.name} ({height_m} m)")
                            else:
                                db.session.delete(price_row)
                        continue

                    if kind_sp != "price":
                        continue

                    old_price = (
                        Decimal(str(price_row.price_eur))
                        if price_row is not None and price_row.price_eur is not None
                        else Decimal("0.00")
                    )
                    key = (special_status.id, int(height_m))
                    if key in used_special_price_keys and (
                        price_row is None or price_value != old_price
                    ):
                        _remember_locked(f"{special_status.name} ({height_m} m)")
                        continue
                    if price_row is None:
                        db.session.add(PricingSpecialStatusPrice(
                            period_id=period_id,
                            special_status_id=special_status.id,
                            height_m=int(height_m),
                            price_eur=price_value,
                        ))
                    else:
                        price_row.price_eur = price_value

            new_special_name = (request.form.get("special_status_new_name") or "").strip()
            if new_special_name:
                if len(new_special_name) > 100:
                    raise ValueError("Sonderstatusnamen dürfen höchstens 100 Zeichen lang sein.")
                new_special_description = (
                    request.form.get("special_status_new_description") or ""
                ).strip()
                if len(new_special_description) > 255:
                    raise ValueError("Sonderstatusbeschreibungen dürfen höchstens 255 Zeichen lang sein.")
                duplicate = (
                    PricingSpecialStatus.query
                    .filter(db.func.lower(PricingSpecialStatus.name) == new_special_name.lower())
                    .first()
                )
                if duplicate:
                    duplicate_new_special_status = duplicate
                    duplicate_new_status_id = duplicate.id
                    duplicate_new_status_is_active = bool(duplicate.is_active)
                else:
                    new_special_status = PricingSpecialStatus(
                        name=new_special_name,
                        description=new_special_description or None,
                        is_active=request.form.get("special_status_new_active") == "1",
                    )
                    db.session.add(new_special_status)
                    db.session.flush()
                    for height_m in VALID_HEIGHTS:
                        raw_new = request.form.get(f"special_status_new_price_{height_m}")
                        kind_new, price_new = _parse_price_token(raw_new)
                        if kind_new != "price":
                            # nz / leer -> keine Preiszelle für diese Höhe anlegen.
                            continue
                        db.session.add(PricingSpecialStatusPrice(
                            period_id=period_id,
                            special_status_id=new_special_status.id,
                            height_m=int(height_m),
                            price_eur=price_new,
                        ))

            # =================================================
            # 5) ORGA-CHECKBOXEN (BillingOrgaRule)
            # =================================================
            BillingOrgaRule.query.filter_by(
                period_id=period_id
            ).delete(synchronize_session=False)

            for code_raw in status_codes:
                code = normalize_status_code(code_raw)

                if _is_excluded_from_jump_matrix(code):
                    continue

                apply_orga = request.form.get(f"orga_{code}") == "1"
                db.session.add(
                    BillingOrgaRule(
                        period_id=period_id,
                        status_code=code,
                        apply_orga=apply_orga,
                    )
                )

            # =================================================
            # 6) SCHIRMMIETE (BillingConfig – global)
            # =================================================
            config = rent_config
            if config:
                config.canopy_rent_member_eur = rent_values["member"][0]
                config.canopy_rent_member_max_count = rent_values["member"][1]
                config.canopy_rent_member_vat_rate = _dec(request.form.get("canopy_rent_verein_vat_rate"))

                config.canopy_rent_partner_member_eur = rent_values["partner_member"][0]
                config.canopy_rent_partner_member_max_count = rent_values["partner_member"][1]
                config.canopy_rent_partner_member_vat_rate = _dec(request.form.get("canopy_rent_partner_verein_vat_rate"))

                config.canopy_rent_guest_eur = rent_values["guest"][0]
                config.canopy_rent_guest_max_count = rent_values["guest"][1]
                config.canopy_rent_guest_vat_rate = _dec(request.form.get("canopy_rent_gast_vat_rate"))

                config.canopy_rent_tm_eur = rent_values["tm"][0]
                config.canopy_rent_tm_max_count = rent_values["tm"][1]
                config.canopy_rent_tm_vat_rate = _dec(request.form.get("canopy_rent_tandemmaster_vat_rate"))
            else:
                flash(
                    "Hinweis: Keine BillingConfig vorhanden – Fallschirmmiete wurde nicht gespeichert.",
                    "warning",
                )

            # =================================================
            # 7) ORGA-KONFIGURATION (billing_orga_config)
            # =================================================
            old_orga_amount = Decimal(str(_load_orga_for_period(period_id).get("amount") or "0.00"))
            orga_amount = _dec(request.form.get("orga_fee_eur"), default=Decimal("0.00"))
            orga_mode = (request.form.get("orga_fee_mode") or "period").strip()
            vat_strategy = (request.form.get("orga_fee_vat_strategy") or "max_status").strip()

            if orga_amount != old_orga_amount and orga_is_locked:
                _remember_locked("Orga – Organisationspauschale")
            else:
                _upsert_orga_cfg_db(
                    period_id=period_id,
                    amount=orga_amount,
                    mode=orga_mode,
                    vat_strategy=vat_strategy,
                )

                # Perioden-Default (Fallback)
                period = BillingPricePeriod.query.get(period_id)
                if period:
                    period.orga_fee_eur = orga_amount
                    period.orga_fee_mode = orga_mode
                    period.orga_fee_vat_strategy = vat_strategy

                # Legacy: BillingPrice(status_code="Orga", height_m=0)
                bp_orga = (
                    BillingPrice.query
                    .filter_by(
                        period_id=period_id,
                        status_code="Orga",
                        height_m=0,
                    )
                    .first()
                )
                if bp_orga:
                    bp_orga.price_eur = orga_amount
                else:
                    db.session.add(
                        BillingPrice(
                            period_id=period_id,
                            status_code="Orga",
                            height_m=0,
                            price_eur=orga_amount,
                        )
                    )

            # =================================================
            # 8) COMMIT
            # =================================================
            db.session.commit()
            if locked_labels:
                flash(
                    "Folgende bereits verwendete Felder wurden nicht gespeichert: "
                    + ", ".join(locked_labels),
                    "warning",
                )
            if duplicate_new_special_status is not None:
                if duplicate_new_status_is_active:
                    flash(
                        "Der Sonderstatus existiert bereits und ist aktiv.",
                        "info",
                    )
                else:
                    flash(
                        "Sonderstatus existiert bereits. Möchten Sie ihn reaktivieren?",
                        "warning",
                    )
            else:
                flash("Preismatrix gespeichert.", "success")

        if duplicate_new_special_status is not None:
            return redirect(url_for(
                "pricing.pricing_matrix",
                period_id=period_id,
                show_inactive_special_statuses=(
                    "1" if not duplicate_new_status_is_active else None
                ),
                special_status_candidate_id=(
                    duplicate_new_status_id
                    if not duplicate_new_status_is_active
                    else None
                ),
            ))

    except Exception as e:
        db.session.rollback()
        flash(f"Fehler beim Speichern: {e}", "danger")

    return redirect(url_for("pricing.pricing_matrix", period_id=period_id))

# ---------------------------------------------------------
# POST: Arbeitsmatrix ausdrücklich aktivieren
# ---------------------------------------------------------
@bp_pricing.route("/activate", methods=["POST"])
def activate_pricing_matrix():
    period_id = request.form.get("period_id", type=int)
    if not period_id:
        flash("Keine Preismatrix zur Aktivierung angegeben.", "danger")
        return redirect(url_for("pricing.pricing_matrix"))
    if request.form.get("confirm_activation") != "1":
        flash("Bitte bestätigen Sie die Aktivierung ausdrücklich.", "warning")
        return redirect(url_for("pricing.pricing_matrix", period_id=period_id))

    try:
        period = activate_work_period(period_id, user=_admin_actor())
        flash(
            f"Preismatrix ID {period.id} („{period.name}“) ist jetzt die zentrale "
            "Arbeitsmatrix dieser Datenbank; die Bestätigung wurde protokolliert. "
            "Bestehende Loads und Rechnungen wurden nicht verändert.",
            "success",
        )
    except Exception as exc:
        flash(f"Aktivierung fehlgeschlagen: {exc}", "danger")
    return redirect(url_for("pricing.pricing_matrix", period_id=period_id))


# ---------------------------------------------------------
# POST: neue Preisperiode
# ---------------------------------------------------------
@bp_pricing.route("/period/new", methods=["POST"])
def period_new():
    name = (request.form.get("name") or "").strip()
    valid_from = (request.form.get("valid_from") or "").strip()
    valid_to = (request.form.get("valid_to") or "").strip() or None
    orga_fee_eur = (request.form.get("orga_fee_eur") or "").strip() or None
    orga_fee_mode = (request.form.get("orga_fee_mode") or "period").strip()
    orga_fee_vat_strategy = (request.form.get("orga_fee_vat_strategy") or "max_status").strip()

    if not name or not valid_from:
        flash("Name und gültig ab sind Pflicht.", "danger")
        return redirect(url_for("pricing.pricing_matrix"))

    try:
        vf = _parse_date_any(valid_from)
        vt = _parse_date_any(valid_to) if valid_to else None
    except Exception:
        flash("Datum ungültig (Format TT.MM.JJJJ oder YYYY-MM-DD).", "danger")
        return redirect(url_for("pricing.pricing_matrix"))
    try:
        validate_price_period_dates(vf, vt)
    except PricingConfigurationError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("pricing.pricing_matrix"))

    try:
        with db.session.begin():
            period = BillingPricePeriod(
                name=name,
                valid_from=vf,
                valid_to=vt,
                # Neuanlagen werden niemals implizit zur Arbeitsmatrix.
                is_homebase_default=False,
            )
            db.session.add(period)
            db.session.flush()

            if orga_fee_eur is not None:
                amount = _dec(orga_fee_eur, default=Decimal("0.00"))
                _upsert_orga_cfg_db(
                    period_id=period.id,
                    amount=amount,
                    mode=orga_fee_mode,
                    vat_strategy=orga_fee_vat_strategy,
                )
    except Exception as e:
        db.session.rollback()
        flash(f"Fehler beim Speichern: {e}", "danger")
        return redirect(url_for("pricing.pricing_matrix"))

    flash("Preisperiode angelegt. Sie ist noch nicht als Arbeitsmatrix aktiviert.", "success")
    return redirect(url_for("pricing.pricing_matrix", period_id=period.id))


def _group_orga_rules_for_copy(rows) -> Dict[str, list]:
    """Gruppiert exakte Orga-Codes und meldet jede Dublette als Konflikt."""
    groups: Dict[str, list] = {}
    for row in rows:
        code = _canonical_price_status_code(row.status_code)
        groups.setdefault(code, []).append(row)
    for code, items in groups.items():
        if len(items) > 1:
            literals = ", ".join(repr(row.status_code) for row in items)
            raise PricingConfigurationError(
                f"Konflikt in der Orga-Quelle: '{code}' ist mehrfach vorhanden "
                f"({literals}). Kopie abgebrochen."
            )
    return groups


# ---------------------------------------------------------
# POST – Preismatrix aus bestehender Preismatrix kopieren
# (GLOBAL: Preismatrix gilt flugplatzunabhängig)
# ---------------------------------------------------------
@bp_pricing.route("/copy-from-matrix", methods=["POST"])
def copy_from_matrix():
    # UI sendet keinen Flugplatz mehr -> target_flugplatz_id wird ignoriert
    source_period_id = request.form.get("source_period_id", type=int)

    name = (request.form.get("name") or "").strip()
    valid_from_raw = (request.form.get("valid_from") or "").strip()
    valid_to_raw = (request.form.get("valid_to") or "").strip() or None

    if not source_period_id:
        flash("Vorlage-Preismatrix fehlt.", "danger")
        return redirect(url_for("pricing.pricing_matrix"))
    if not name or not valid_from_raw:
        flash("Name und gültig ab sind Pflicht.", "danger")
        return redirect(url_for("pricing.pricing_matrix"))

    try:
        vf = _parse_date_any(valid_from_raw)
        vt = _parse_date_any(valid_to_raw) if valid_to_raw else None
    except Exception:
        flash("Datum ungültig (Format TT.MM.JJJJ oder YYYY-MM-DD).", "danger")
        return redirect(url_for("pricing.pricing_matrix"))
    try:
        validate_price_period_dates(vf, vt)
    except PricingConfigurationError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("pricing.pricing_matrix", period_id=source_period_id))

    # ✅ GLOBAL-MODUS: Preismatrix gilt flugplatzunabhängig
    try:
        # Quelle lesen und sämtliche Kopierschreibzugriffe in einer echten
        # äußeren Transaktion: Erfolg committed, jeder Fehler rollt alles zurück.
        with db.session.begin():
            source_period = db.session.get(BillingPricePeriod, source_period_id)
            if source_period is None:
                raise PricingConfigurationError("Die Vorlage-Preismatrix existiert nicht.")

            # Preise aus der Vorlage-Periode
            src_prices = (
                BillingPrice.query
                .filter_by(period_id=source_period_id)
                .order_by(BillingPrice.id.asc())
                .all()
            )
            src_special_prices = (
                PricingSpecialStatusPrice.query
                .filter_by(period_id=source_period_id)
                .all()
            )

            # Orga-Regeln aus der Vorlage-Periode
            src_rules = (
                BillingOrgaRule.query
                .filter_by(period_id=source_period_id)
                .order_by(BillingOrgaRule.id.asc())
                .all()
            )

            # Orga-Config inklusive Legacy-Fallback aus der Vorlage-Periode
            src_cfg = _load_orga_for_period(source_period_id)

            # Ausbildungskurse: Kurspreise der Vorlage-Periode übernehmen (falls vorhanden).
            src_course_prices = (
                CoursePrice.query
                .filter_by(period_id=source_period_id)
                .all()
            )

            # Erst nach vollständiger Konfliktprüfung wird die Zielperiode angelegt.
            price_groups = _group_price_rows(src_prices, role="Quelle")
            rule_groups = _group_orga_rules_for_copy(src_rules)

            new_period = BillingPricePeriod(
                name=name,
                valid_from=vf,
                valid_to=vt,
                is_homebase_default=False,
                membership_fee_normal=source_period.membership_fee_normal,
                membership_fee_reduced=source_period.membership_fee_reduced,
                orga_fee_eur=source_period.orga_fee_eur,
                orga_fee_mode=source_period.orga_fee_mode,
                orga_fee_vat_strategy=source_period.orga_fee_vat_strategy,
            )
            db.session.add(new_period)
            db.session.flush()

            for (status_code, height), items in price_groups.items():
                source = items[0]
                db.session.add(
                    BillingPrice(
                        period_id=new_period.id,
                        status_code=status_code,
                        height_m=height,
                        price_eur=source.price_eur,
                        ku_credit_payout_basis=source.ku_credit_payout_basis,
                    )
                )

            for p in src_course_prices:
                db.session.add(
                    CoursePrice(
                        period_id=new_period.id,
                        course_id=p.course_id,
                        price_eur=p.price_eur,
                        vat_rate=p.vat_rate,
                    )
                )

            for p in src_special_prices:
                db.session.add(PricingSpecialStatusPrice(
                    period_id=new_period.id,
                    special_status_id=p.special_status_id,
                    height_m=int(p.height_m),
                    price_eur=p.price_eur,
                ))

            for status_code, items in rule_groups.items():
                source = items[0]
                db.session.add(
                    BillingOrgaRule(
                        period_id=new_period.id,
                        status_code=status_code,
                        apply_orga=bool(source.apply_orga),
                    )
                )

            if src_cfg:
                _upsert_orga_cfg_db(
                    period_id=new_period.id,
                    amount=Decimal(str(src_cfg["amount"])),
                    mode=src_cfg["mode"],
                    vat_strategy=src_cfg["vat_strategy"],
                )

        # Erfolgs-Flash/Redirect erst nach dem Commit der äußeren Transaktion.
        flash("Preismatrix wurde vollständig kopiert und ist noch nicht aktiviert.", "success")
        return redirect(url_for("pricing.pricing_matrix", period_id=new_period.id))

    except Exception as e:
        # rollback außerhalb des Context-Managers ist ok
        db.session.rollback()
        flash(f"Fehler beim Kopieren: {e}", "danger")
        return redirect(url_for("pricing.pricing_matrix"))

# ---------------------------------------------------------
# POST: Seed (global tolerant)
# ---------------------------------------------------------
# HTTP-Endpunkt deaktiviert; die Funktion bleibt intern aufrufbar.
def seed_prices():
    period_id = request.form.get("period_id", type=int)
    overwrite = bool(request.form.get("overwrite"))

    if not period_id:
        flash("Bitte Preisperiode auswählen.", "warning")
        return redirect(url_for("pricing.pricing_matrix"))

    period = BillingPricePeriod.query.get_or_404(period_id)

    try:
        res = PriceSeedService.seed_prices_for_period(
            period_name=period.name,
            valid_from=period.valid_from,
            valid_to=period.valid_to,
            orga_fee=period.orga_fee_eur,
            is_homebase_default=period.is_homebase_default,
            overwrite=overwrite,
        )
    except Exception as e:
        flash(f"Seed-Fehler: {e}", "danger")
        return redirect(url_for("pricing.pricing_matrix", period_id=period_id))

    created_total = int(res.get("prices_created", 0) or 0)
    updated_total = int(res.get("prices_updated", 0) or 0)

    flash(f"Seed: +{created_total} / überschrieben {updated_total}", "success")
    return redirect(url_for("pricing.pricing_matrix", period_id=period_id))


# ---------------------------------------------------------
# POST: Reset (global tolerant)
# ---------------------------------------------------------
# HTTP-Endpunkt deaktiviert; die Funktion bleibt intern aufrufbar.
def reset_prices():
    period_id = request.form.get("period_id", type=int)

    if not period_id:
        flash("Bitte Preisperiode auswählen.", "warning")
        return redirect(url_for("pricing.pricing_matrix"))

    deleted_total = int(PriceSeedService.reset_prices_for_period(period_id=period_id) or 0)

    flash(f"{deleted_total} Preiszeilen gelöscht.", "warning")
    return redirect(url_for("pricing.pricing_matrix", period_id=period_id))


# ---------------------------------------------------------
# POST: Einzelpreis editieren (fallback) – kompatibel
# ---------------------------------------------------------
@bp_pricing.route("/price/<int:price_id>/edit", methods=["POST"])
def edit_price(price_id: int):
    p = BillingPrice.query.get_or_404(price_id)
    raw = request.form.get("price_eur") or ""
    p.price_eur = _dec(raw, default=Decimal(str(p.price_eur or "0.00")))
    try:
        db.session.commit()
        flash("Preis gespeichert.", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Fehler beim Speichern: {e}", "danger")
    return redirect(url_for("pricing.pricing_matrix", period_id=p.period_id))


# ---------------------------------------------------------
# POST: Preismatrix löschen (Admin / Dev)
# ---------------------------------------------------------
@bp_pricing.route("/period/delete", methods=["POST"])
def period_delete():
    if not session.get("is_admin"):
        flash("Nur im Admin-Modus erlaubt.", "danger")
        return redirect(url_for("pricing.pricing_matrix"))

    period_id = request.form.get("period_id", type=int)
    if not period_id:
        flash("Keine Preismatrix angegeben.", "danger")
        return redirect(url_for("pricing.pricing_matrix"))

    period = BillingPricePeriod.query.get_or_404(period_id)
    if period.is_homebase_default:
        flash(
            "Die zentral aktive Arbeitsmatrix kann nicht gelöscht werden. "
            "Bitte aktivieren Sie zuerst eine andere Matrix ausdrücklich.",
            "danger",
        )
        return redirect(url_for("pricing.pricing_matrix", period_id=period_id))

    special_history = (
        LoadEntry.query
        .join(Load, Load.id == LoadEntry.load_id)
        .filter(
            Load.pricing_model_id == period_id,
            LoadEntry.pricing_special_status_id.is_not(None),
        )
        .first()
    )
    if special_history is not None:
        flash(
            "Diese Preismatrix wird von Load-Einträgen mit Sonderstatus verwendet und kann nicht gelöscht werden.",
            "danger",
        )
        return redirect(url_for("pricing.pricing_matrix"))

    try:
        BillingPrice.query.filter_by(period_id=period_id).delete(synchronize_session=False)
        PricingSpecialStatusPrice.query.filter_by(
            period_id=period_id
        ).delete(synchronize_session=False)
        BillingOrgaRule.query.filter_by(period_id=period_id).delete(synchronize_session=False)
        db.session.execute(text("DELETE FROM billing_orga_config WHERE period_id = :pid"), {"pid": period_id})
        db.session.delete(period)
        db.session.commit()
        flash(f"Preismatrix „{period.name}“ wurde gelöscht.", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Fehler beim Löschen der Preismatrix: {e}", "danger")

    return redirect(url_for("pricing.pricing_matrix"))
 
    
