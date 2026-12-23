# app/services/price_seed_service.py
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional, Dict, Tuple

from app import db
from app.constants import get_valid_heights
from app.models.billing_config import BillingConfig, BillingPrice, BillingPricePeriod
from app.models.status_definition import StatusDefinition
from app.helpers.status_code import normalize_status_code, status_code_write_error
from app.services.pricing_service import PricingConfigurationError


def _canonical_price_status_code(raw_code: str) -> str:
    """Validiert einen exakten offiziellen oder technischen Code ohne Aliasauflösung."""
    code = str(raw_code or "").strip()
    if not code:
        raise PricingConfigurationError("Eine Preiszeile ohne Statuscode kann nicht kopiert werden.")

    write_error = status_code_write_error(code)
    if write_error:
        raise PricingConfigurationError(write_error)
    return code


def _group_price_rows(rows, *, role: str) -> Dict[Tuple[str, int], list]:
    """Gruppiert exakte Codes und meldet jede Dublette als Konflikt."""
    groups: Dict[Tuple[str, int], list] = {}
    for row in rows:
        code = _canonical_price_status_code(row.status_code)
        try:
            height = int(row.height_m)
        except (TypeError, ValueError) as exc:
            raise PricingConfigurationError(
                f"Ungültige Höhe bei Statuscode '{row.status_code}' in {role}."
            ) from exc
        groups.setdefault((code, height), []).append(row)

    for (code, height), items in groups.items():
        if len(items) > 1:
            literals = ", ".join(repr(row.status_code) for row in items)
            raise PricingConfigurationError(
                f"Konflikt in {role}: '{code}' bei {height} m ist mehrfach vorhanden "
                f"({literals}). Kopie abgebrochen."
            )
    return groups


class PriceSeedService:
    """
    Stabiler Seed:
    - ausschließlich exakte offizielle Statuscodes
    - idempotent (ergänzt fehlende Zeilen)
    - optional overwrite (überschreibt bestehende)
    """

    VALID_HEIGHTS = tuple(get_valid_heights())

    @staticmethod
    def _get_or_create_period(
        *, period_name: str, valid_from: date, valid_to: Optional[date],
        orga_fee: Optional[Decimal], is_homebase_default: bool
    ) -> BillingPricePeriod:
        period = (
            BillingPricePeriod.query
            .filter_by(name=period_name, valid_from=valid_from, valid_to=valid_to)
            .first()
        )
        if not period:
            period = BillingPricePeriod(
                name=period_name,
                valid_from=valid_from,
                valid_to=valid_to,
                orga_fee_eur=orga_fee,
                # Legacy-Parameter bewusst ignorieren: Nur die ausdrückliche
                # Benutzeraktivierung darf eine Matrix als Arbeitsmatrix markieren.
                is_homebase_default=False,
            )
            db.session.add(period)
            db.session.flush()
        else:
            # optional: Orga Fee nachziehen
            if orga_fee is not None and period.orga_fee_eur is None:
                period.orga_fee_eur = orga_fee
        return period

    @staticmethod
    def seed_prices_for_period(
        *,
        period_name: str,
        valid_from: date,
        valid_to: Optional[date] = None,
        orga_fee: Optional[Decimal] = None,
        is_homebase_default: bool = False,
        overwrite: bool = False,
    ) -> Dict:
        """
        Legt/ergänzt BillingPrice-Zeilen für eine Preisperiode an.
        - exakte offizielle Statuscodes
        - ergänzt fehlende Kombinationen
        - overwrite=True überschreibt bestehende Preise
        """
        period = PriceSeedService._get_or_create_period(
            period_name=period_name,
            valid_from=valid_from,
            valid_to=valid_to,
            orga_fee=orga_fee,
            # Der Legacy-Parameter wird nicht als Aktivierung übernommen.
            is_homebase_default=False,
        )

        # Seed-Daten ausschließlich mit den offiziellen Statuscodes.
        PREISE = {
            "Verein": {600: 14, 1500: 22, 3000: 32, 3500: 33, 4000: 35, 6000: 50, 7500: 70},
            "Partner-Verein": {600: 14, 1500: 22, 3000: 32, 3500: 33, 4000: 35, 6000: 50, 7500: 70},
            "Gast": {600: 15, 1500: 25, 3000: 35, 3500: 36, 4000: 38, 6000: 55, 7500: 75},
            "Schüler": {600: 39, 1500: 59, 3000: 79, 3500: 82, 4000: 85},
            "Schüler Ek 1": {600: 0, 1500: 0, 3000: 0, 3500: 0, 4000: 0},
            "Schüler Ek 2": {600: 0, 1500: 0, 3000: 0, 3500: 0, 4000: 0},
            "Schüler GK 6": {600: 0, 1500: 0, 3000: 0, 3500: 0, 4000: 0},
            "Lehrer": {600: 0, 1500: 0, 3000: 0, 3500: 0, 4000: 0},
            "TD": {600: -49, 1500: -75, 3000: -75, 3500: -75, 4000: -75, 6000: -120, 7500: -150},
            "Video": {600: -25, 1500: -35, 3000: -35, 3500: -35, 4000: -35, 6000: -60, 7500: -80},
            "G-TD": {600: 150, 1500: 220, 3000: 220, 3500: 220, 4000: 220, 6000: 280, 7500: 350},
            "G-TD-Video": {600: 220, 1500: 310, 3000: 310, 3500: 310, 4000: 310, 6000: 390, 7500: 480},
            "Auffüller Verein": {600: 14, 1500: 22, 3000: 22, 3500: 23, 4000: 25, 6000: 38, 7500: 52},
            "Auffüller Gast": {600: 15, 1500: 25, 3000: 25, 3500: 26, 4000: 28, 6000: 40, 7500: 55},
            "Auffüller Partner-Verein": {600: 14, 1500: 22, 3000: 22, 3500: 23, 4000: 25, 6000: 38, 7500: 52},
            "Mitflieger": {600: 45, 1500: 50, 3000: 50, 3500: 50, 4000: 50, 6000: 80, 7500: 100},
        }

        # ✅ existierende Preise laden
        existing = (
            BillingPrice.query
            .filter_by(period_id=period.id)
            .all()
        )
        existing_map: Dict[Tuple[str, int], BillingPrice] = {
            (normalize_status_code(p.status_code), int(p.height_m)): p for p in existing
        }

        created = 0
        updated = 0
        with db.session.begin_nested():
            for status_code, heights in PREISE.items():
                for h in PriceSeedService.VALID_HEIGHTS:
                    if h not in heights:
                        continue
                    key = (status_code, int(h))
                    price_dec = Decimal(str(heights[h]))

                    if key in existing_map:
                        if overwrite:
                            existing_map[key].price_eur = price_dec
                            updated += 1
                    else:
                        db.session.add(
                            BillingPrice(
                                period_id=period.id,
                                status_code=status_code,
                                height_m=int(h),
                                price_eur=price_dec,
                            )
                        )
                        created += 1

        db.session.commit()
        return {
            "period": period,
            "prices_created": created,
            "prices_updated": updated,
            "message": "Seed abgeschlossen (idempotent).",
        }

    # ---------------------------------------------------------
    # Reset: alle Preise eines Flugplatzes in einer Periode löschen
    # ---------------------------------------------------------
    @staticmethod
    def reset_prices_for_period(*, period_id: int) -> int:
        q = BillingPrice.query.filter_by(period_id=period_id)
        count = q.count()
        with db.session.begin_nested():
            q.delete(synchronize_session=False)
        db.session.commit()
        return count

    # ---------------------------------------------------------
    # Clone: Preise von einer Periode in eine andere übernehmen
    # ---------------------------------------------------------
    @staticmethod
    def clone_prices(
        *,
        source_period_id: int,
        target_period_id: int,
        overwrite: bool = False,
    ) -> Dict:
        src_prices = (
            BillingPrice.query
            .filter_by(period_id=source_period_id)
            .order_by(BillingPrice.id.asc())
            .all()
        )
        existing = (
            BillingPrice.query
            .filter_by(period_id=target_period_id)
            .order_by(BillingPrice.id.asc())
            .all()
        )

        # Sämtliche Konfliktprüfungen erfolgen vor dem ersten Schreibzugriff.
        source_groups = _group_price_rows(src_prices, role="Quelle")
        existing_groups = _group_price_rows(existing, role="Ziel")
        existing_map = {key: items[0] for key, items in existing_groups.items()}

        created = 0
        updated = 0
        with db.session.begin_nested():
            for (status_code, height), items in source_groups.items():
                # Die Konfliktprüfung oben lässt genau eine Zeile je Schlüssel zu.
                source = items[0]
                key = (status_code, height)
                if key in existing_map:
                    if overwrite:
                        target = existing_map[key]
                        target.price_eur = source.price_eur
                        target.ku_credit_payout_basis = source.ku_credit_payout_basis
                        updated += 1
                    continue

                db.session.add(
                    BillingPrice(
                        period_id=target_period_id,
                        status_code=status_code,
                        height_m=height,
                        price_eur=source.price_eur,
                        ku_credit_payout_basis=source.ku_credit_payout_basis,
                    )
                )
                created += 1
        db.session.commit()
        return {"created": created, "updated": updated}
