"""
Pricing Service – Pure DB-Query und Berechnungs-Helpers.
Extrahiert aus routes/pricing.py (keine Flask-Route-Logik).
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from typing import Dict, Optional, Set, Tuple

from sqlalchemy import text

from app import db
from app.constants import TRAINING_STATUSES_ORDERED
from app.helpers.status_code import (
    normalize_status_code,
    status_code_write_error,
    status_display_label,
)
from app.models.billing_config import BillingPrice, BillingPricePeriod
from app.models.flugplatz import Flugplatz
from app.models.invoice import Invoice
from app.models.invoice_item import InvoiceItem
from app.models.load import Load
from app.models.load_entry import LoadEntry
from app.models.price_audit_log import PriceAuditLog
from app.models.status_definition import StatusDefinition


WORK_MATRIX_ACTIVATION_ACTION = "Zentrale Arbeitsmatrix ausdrücklich aktiviert"


class PricingConfigurationError(ValueError):
    """Fachlich ungültige oder mehrdeutige Preismatrix-Konfiguration."""


def validate_price_period_dates(
    valid_from: Optional[date],
    valid_to: Optional[date],
) -> None:
    """Prüft den chronologischen Gültigkeitszeitraum einer Preisperiode."""
    if valid_from is None:
        raise PricingConfigurationError("Das Gültig-ab-Datum ist erforderlich.")
    if valid_to is not None and valid_to < valid_from:
        raise PricingConfigurationError(
            "Das Gültig-bis-Datum darf nicht vor dem Gültig-ab-Datum liegen."
        )


def get_active_work_period() -> BillingPricePeriod:
    """Liefert genau einen zentralen DB-Marker; die Bestätigung wird separat geprüft."""
    periods = (
        BillingPricePeriod.query
        .filter(BillingPricePeriod.is_homebase_default.is_(True))
        .order_by(BillingPricePeriod.id.asc())
        .all()
    )
    if not periods:
        raise PricingConfigurationError(
            "Es ist keine zentrale Arbeitsmatrix aktiviert. "
            "Bitte aktivieren Sie eine Preismatrix ausdrücklich in der Preisverwaltung."
        )
    if len(periods) > 1:
        ids = ", ".join(str(period.id) for period in periods)
        raise PricingConfigurationError(
            "Es sind mehrere zentrale Arbeitsmatrizen markiert "
            f"(IDs {ids}). Bitte aktivieren Sie genau eine Preismatrix ausdrücklich neu."
        )
    return periods[0]


def is_work_period_confirmed(period_id: int) -> bool:
    """Prüft Marker und letzte ausdrückliche Benutzeraktivierung gemeinsam."""
    try:
        normalized_id = int(period_id)
    except (TypeError, ValueError):
        return False
    period = db.session.get(BillingPricePeriod, normalized_id)
    if period is None or not period.is_homebase_default:
        return False
    latest_activation = (
        PriceAuditLog.query
        .filter_by(action=WORK_MATRIX_ACTIVATION_ACTION)
        .order_by(PriceAuditLog.id.desc())
        .first()
    )
    return bool(
        latest_activation
        and (latest_activation.new_value or "").strip() == str(normalized_id)
    )


def get_confirmed_active_work_period() -> BillingPricePeriod:
    """Liefert nur die genau eine ausdrücklich bestätigte Arbeitsmatrix."""
    period = get_active_work_period()
    if not is_work_period_confirmed(period.id):
        raise PricingConfigurationError(
            f"Die markierte Preismatrix ID {period.id} ist noch nicht ausdrücklich "
            "bestätigt. Bitte bestätigen Sie die Aktivierung in der Preisverwaltung."
        )
    return period


def get_active_work_period_for_date(on_date: date) -> BillingPricePeriod:
    """Liefert die bestätigte Arbeitsmatrix nur bei Gültigkeit am Fachdatum."""
    if on_date is None:
        raise PricingConfigurationError("Für die Preisbindung wird ein Fachdatum benötigt.")
    period = get_confirmed_active_work_period()
    if not period.is_active_on(on_date):
        raise PricingConfigurationError(
            f"Die bestätigte Arbeitsmatrix ID {period.id} ist für das gewählte Datum "
            f"{on_date.strftime('%d.%m.%Y')} nicht gültig. "
            "Bitte aktivieren Sie eine passende Preismatrix."
        )
    return period


def get_load_work_period(load: Load) -> BillingPricePeriod:
    """Liefert ausschließlich die am Load gespeicherte Matrix, niemals einen Ersatz."""
    load_id = getattr(load, "id", None)
    period_id = getattr(load, "pricing_model_id", None)
    if period_id is None:
        raise PricingConfigurationError(
            f"Load {load_id if load_id is not None else '?'} hat keine gespeicherte "
            "Matrix-ID. Es wird keine Ersatzmatrix automatisch ausgewählt."
        )
    try:
        normalized_id = int(period_id)
    except (TypeError, ValueError) as exc:
        raise PricingConfigurationError(
            f"Load {load_id if load_id is not None else '?'} hat eine ungültige Matrix-ID."
        ) from exc
    period = db.session.get(BillingPricePeriod, normalized_id)
    if period is None:
        raise PricingConfigurationError(
            f"Die am Load {load_id if load_id is not None else '?'} gespeicherte "
            f"Preismatrix ID {normalized_id} existiert nicht."
        )
    return period


def activate_work_period(period_id: int, *, user: str) -> BillingPricePeriod:
    """Aktiviert eine Matrix und protokolliert die Benutzerbestätigung atomar."""
    actor = (user or "").strip()
    if not actor:
        raise PricingConfigurationError(
            "Die Aktivierung erfordert einen eindeutigen Benutzer."
        )
    period = None
    try:
        with db.session.begin():
            period = db.session.get(BillingPricePeriod, period_id)
            if period is None:
                raise PricingConfigurationError(
                    "Die ausgewählte Preismatrix existiert nicht."
                )
            validate_price_period_dates(period.valid_from, period.valid_to)
            previous_periods = (
                BillingPricePeriod.query
                .filter(BillingPricePeriod.is_homebase_default.is_(True))
                .order_by(BillingPricePeriod.id.asc())
                .all()
            )

            period_table = BillingPricePeriod.__table__
            db.session.execute(
                period_table.update()
                .where(period_table.c.is_homebase_default.is_(True))
                .values(is_homebase_default=False)
            )
            result = db.session.execute(
                period_table.update()
                .where(period_table.c.id == period_id)
                .values(is_homebase_default=True)
            )
            if result.rowcount != 1:
                raise PricingConfigurationError(
                    "Die Arbeitsmatrix konnte nicht eindeutig aktiviert werden."
                )
            db.session.add(PriceAuditLog(
                user=actor[:100],
                action=WORK_MATRIX_ACTIVATION_ACTION,
                old_value=(
                    ", ".join(str(item.id) for item in previous_periods) or None
                ),
                new_value=str(period.id),
                reason="Ausdrückliche Benutzeraktivierung in der Preisverwaltung",
            ))
    except Exception:
        db.session.rollback()
        raise
    return period


# ---------------------------------------------------------
# Status-Helpers
# ---------------------------------------------------------

def _active_status_defs_canonical() -> Dict[str, StatusDefinition]:
    """Liefert exakte offizielle/technische Definitionen oder meldet Konflikte."""
    all_rows = (
        StatusDefinition.query
        .order_by(StatusDefinition.sort_order.asc(), StatusDefinition.valid_from.desc())
        .all()
    )
    for sd in all_rows:
        if not sd.is_active:
            continue
        error = status_code_write_error(sd.code)
        if error:
            raise PricingConfigurationError(
                f"Nichtkanonische Statusdefinition ID {sd.id}: {error}"
            )

    out: Dict[str, StatusDefinition] = {}
    for sd in all_rows:
        if not sd.is_active:
            continue
        code = normalize_status_code(sd.code)
        if code in out:
            raise PricingConfigurationError(
                f"Doppelte aktive Statusdefinition '{code}' (ID {sd.id})."
            )
        out[code] = sd

    existing_any = {normalize_status_code(sd.code) for sd in all_rows}
    for offset, status_code in enumerate(TRAINING_STATUSES_ORDERED, start=1):
        code = normalize_status_code(status_code)
        if not code or code in out or code in existing_any:
            continue
        out[code] = SimpleNamespace(
            code=code,
            label=status_display_label(code),
            vat_rate=Decimal("0.00"),
            sort_order=200 + offset,
            valid_from=None,
            is_active=True,
        )
    return out


# ---------------------------------------------------------
# Preis-Map Helpers
# ---------------------------------------------------------

def _load_prices_map(
    period_id: int, *, include_historical: bool = False
) -> Dict[Tuple[str, int], BillingPrice]:
    """Lädt exakte Preisschlüssel; historische Rohcodes nur für PDF-Doku."""
    rows = (
        BillingPrice.query
        .filter_by(period_id=period_id)
        .order_by(BillingPrice.id.asc())
        .all()
    )
    tmp: Dict[Tuple[str, int], BillingPrice] = {}
    for row in rows:
        code = normalize_status_code(row.status_code)
        error = status_code_write_error(code)
        if error and not include_historical:
            raise PricingConfigurationError(
                f"Nichtkanonischer Preisstatus ID {row.id}: {error}"
            )
        key = (code, int(row.height_m))
        if key in tmp:
            raise PricingConfigurationError(
                f"Doppelter Preis '{key[0]}' / {key[1]} m in Periode {period_id}."
            )
        tmp[key] = row
    return tmp


def _global_priced_period_ids() -> Set[int]:
    """Alle Perioden, die irgendwo Preise enthalten (egal welcher Flugplatz)."""
    rows = (
        db.session.query(BillingPrice.period_id)
        .distinct()
        .all()
    )
    return {int(r[0]) for r in rows if r and r[0] is not None}


def _period_is_active_today(p: BillingPricePeriod, today_: date) -> bool:
    """valid_from <= today AND (valid_to is None OR valid_to >= today)"""
    if not p:
        return False
    if p.valid_from and p.valid_from > today_:
        return False
    if p.valid_to and p.valid_to < today_:
        return False
    return True


def _all_airfields() -> list:
    """Alle Flugplätze (für globalen Preismodus)."""
    return Flugplatz.query.order_by(Flugplatz.name.asc()).all()


# ---------------------------------------------------------
# OrgaConfig Helpers
# ---------------------------------------------------------

def _orga_config_table_exists() -> bool:
    try:
        res = db.session.execute(text(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='billing_orga_config'"
        )).fetchone()
        return bool(res)
    except Exception:
        return False


def _get_orga_cfg_db(period_id: int) -> Optional[dict]:
    """Liest Orga-Konfiguration aus billing_orga_config (falls Tabelle existiert)."""
    if not _orga_config_table_exists():
        return None

    row = db.session.execute(
        text(
            """
            SELECT orga_fee_eur, orga_fee_mode, orga_fee_vat_strategy
            FROM billing_orga_config
            WHERE period_id = :pid
            LIMIT 1
            """
        ),
        {"pid": period_id},
    ).fetchone()

    if not row:
        return None

    return {
        "amount": Decimal(str(row[0] or "0.00")),
        "mode": (row[1] or "period").strip(),
        "vat_strategy": (row[2] or "max_status").strip(),
    }


def _upsert_orga_cfg_db(
    *, period_id: int, amount: Decimal, mode: str, vat_strategy: str
) -> None:
    """Schreibt Orga-Konfiguration in billing_orga_config (UPSERT)."""
    if not _orga_config_table_exists():
        return

    db.session.execute(
        text(
            """
            INSERT INTO billing_orga_config (period_id, orga_fee_eur, orga_fee_mode, orga_fee_vat_strategy)
            VALUES (:pid, :amt, :mode, :vs)
            ON CONFLICT(period_id)
            DO UPDATE SET
                orga_fee_eur = excluded.orga_fee_eur,
                orga_fee_mode = excluded.orga_fee_mode,
                orga_fee_vat_strategy = excluded.orga_fee_vat_strategy
            """
        ),
        {"pid": period_id, "amt": str(amount), "mode": mode, "vs": vat_strategy},
    )


def _load_orga_for_period(period_id: int) -> dict:
    """
    Orga laden (global pro Periode):
    1) billing_orga_config (Periode) wenn vorhanden
    2) billing_price_period.orga_fee_* (Default/Fallback)
    """
    cfg = _get_orga_cfg_db(period_id)
    if cfg:
        return cfg

    amount = Decimal("0.00")
    mode = "period"
    vat_strategy = "max_status"

    period = BillingPricePeriod.query.get(period_id)
    if period:
        if getattr(period, "orga_fee_eur", None) is not None:
            amount = Decimal(str(period.orga_fee_eur or "0.00"))
        mode = (getattr(period, "orga_fee_mode", mode) or mode).strip()
        vat_strategy = (getattr(period, "orga_fee_vat_strategy", vat_strategy) or vat_strategy).strip()

    return {"amount": amount, "mode": mode, "vat_strategy": vat_strategy}


# ---------------------------------------------------------
# Invoice/Usage Guard Helpers
# ---------------------------------------------------------

def _pricing_model_is_used_by_invoices(period_id: int) -> bool:
    """
    True, wenn es mindestens eine NICHT stornierte Rechnung gibt,
    die Positionen aus Loads enthält, die an dieses Preismodell gebunden sind.
    """
    q = (
        db.session.query(Invoice.id)
        .join(InvoiceItem, InvoiceItem.invoice_id == Invoice.id)
        .join(LoadEntry, LoadEntry.id == InvoiceItem.load_entry_id)
        .join(Load, Load.id == LoadEntry.load_id)
        .filter(Invoice.is_deleted.is_(False))
        .filter(getattr(Load, "pricing_model_id") == period_id)
        .limit(1)
    )
    return q.first() is not None


def _used_jump_price_keys_by_invoices(period_id: int) -> Set[Tuple[str, int]]:
    """
    Liefert alle Sprungpreis-Schlüssel (status_code, height_m), die bereits
    in nicht stornierten Rechnungen für dieses Preismodell verwendet wurden.
    """
    rows = (
        db.session.query(LoadEntry.status_code, LoadEntry.height_m)
        .select_from(Invoice)
        .join(InvoiceItem, InvoiceItem.invoice_id == Invoice.id)
        .join(LoadEntry, LoadEntry.id == InvoiceItem.load_entry_id)
        .join(Load, Load.id == LoadEntry.load_id)
        .filter(Invoice.is_deleted.is_(False))
        .filter(InvoiceItem.description.like("Sprung %"))
        .filter(getattr(Load, "pricing_model_id") == period_id)
        .distinct()
        .all()
    )
    return {
        (normalize_status_code(status_code), int(height_m or 0))
        for status_code, height_m in rows
    }


def _orga_price_is_used_by_invoices(period_id: int) -> bool:
    """
    True, wenn die Orga-Pauschale dieses Preismodells bereits in nicht
    stornierten Rechnungen vorkommt.
    """
    q = (
        db.session.query(InvoiceItem.id)
        .select_from(Invoice)
        .join(InvoiceItem, InvoiceItem.invoice_id == Invoice.id)
        .join(LoadEntry, LoadEntry.id == InvoiceItem.load_entry_id)
        .join(Load, Load.id == LoadEntry.load_id)
        .filter(Invoice.is_deleted.is_(False))
        .filter(InvoiceItem.description.like("Organisationspauschale%"))
        .filter(getattr(Load, "pricing_model_id") == period_id)
        .limit(1)
    )
    return q.first() is not None


def _used_price_key_tokens(period_id: int) -> Set[str]:
    return {
        f"{code}|{height_m}"
        for code, height_m in _used_jump_price_keys_by_invoices(period_id)
    }


def _used_vat_status_codes(period_id: int) -> Set[str]:
    return {
        code
        for code, _ in _used_jump_price_keys_by_invoices(period_id)
    }
