# app/services/price_seed_service.py
from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Optional, Dict, Tuple

from app import db
from app.constants import get_valid_heights
from app.models.billing_config import BillingConfig, BillingPrice, BillingPricePeriod
from app.models.status_definition import StatusDefinition
from app.helpers.status_code import normalize_status_code


class PriceSeedService:
    """
    Stabiler Seed:
    - kanonisiert Statuscodes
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
        - kanonische Statuscodes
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

        # ✅ Seed-Daten (könnt ihr später aus einer externen Vorlage/JSON laden)
        # Wichtig: Wir dürfen hier UPPERCASE/Underscore stehen lassen – wir normalisieren danach.
        PREISE_RAW = {
            "VEREIN": {600: 14, 1500: 22, 3000: 32, 3500: 33, 4000: 35, 6000: 50, 7500: 70},
            "PARTNER_VEREIN": {600: 14, 1500: 22, 3000: 32, 3500: 33, 4000: 35, 6000: 50, 7500: 70},
            "GAST": {600: 15, 1500: 25, 3000: 35, 3500: 36, 4000: 38, 6000: 55, 7500: 75},
            "SCHUELER": {600: 39, 1500: 59, 3000: 79, 3500: 82, 4000: 85},
            "SCHUELER_EK1": {600: 0, 1500: 0, 3000: 0, 3500: 0, 4000: 0},
            "SCHUELER_EK2": {600: 0, 1500: 0, 3000: 0, 3500: 0, 4000: 0},
            "SCHUELER_GK6": {600: 0, 1500: 0, 3000: 0, 3500: 0, 4000: 0},
            "LEHRER": {600: 0, 1500: 0, 3000: 0, 3500: 0, 4000: 0},
            "TD": {600: -49, 1500: -75, 3000: -75, 3500: -75, 4000: -75, 6000: -120, 7500: -150},
            "TD_VEREINS_SCHIRM": {600: -39, 1500: -50, 3000: -50, 3500: -50, 4000: -50, 6000: -90, 7500: -110},
            "VIDEO": {600: -25, 1500: -35, 3000: -35, 3500: -35, 4000: -35, 6000: -60, 7500: -80},
            "G_TD": {600: 150, 1500: 220, 3000: 220, 3500: 220, 4000: 220, 6000: 280, 7500: 350},
            "G_TD_VIDEO": {600: 220, 1500: 310, 3000: 310, 3500: 310, 4000: 310, 6000: 390, 7500: 480},
            "AUFFUELLER_VEREIN": {600: 14, 1500: 22, 3000: 22, 3500: 23, 4000: 25, 6000: 38, 7500: 52},
            "AUFFUELLER_GAST": {600: 15, 1500: 25, 3000: 25, 3500: 26, 4000: 28, 6000: 40, 7500: 55},
            "AUFFUELLER_PARTNER_VEREIN": {600: 14, 1500: 22, 3000: 22, 3500: 23, 4000: 25, 6000: 38, 7500: 52},
            "MITFLIEGER": {600: 45, 1500: 50, 3000: 50, 3500: 50, 4000: 50, 6000: 80, 7500: 100},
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
            for raw_code, heights in PREISE_RAW.items():
                status_code = normalize_status_code(raw_code)  # ✅ canonical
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
            .all()
        )

        existing = (
            BillingPrice.query
            .filter_by(period_id=target_period_id)
            .all()
        )
        existing_map = {(normalize_status_code(p.status_code), int(p.height_m)): p for p in existing}

        created = 0
        updated = 0
        with db.session.begin_nested():
            for p in src_prices:
                key = (normalize_status_code(p.status_code), int(p.height_m))
                if key in existing_map:
                    if overwrite:
                        existing_map[key].price_eur = p.price_eur
                        updated += 1
                else:
                    db.session.add(
                        BillingPrice(
                            period_id=target_period_id,
                            status_code=p.status_code,
                            height_m=int(p.height_m),
                            price_eur=p.price_eur,
                        )
                    )
                    created += 1
        db.session.commit()
        return {"created": created, "updated": updated}