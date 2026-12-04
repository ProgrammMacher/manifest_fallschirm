from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from app.models.billing_config import BillingPricePeriod
from app.models.person import Person
from app.services.billing_service import BillingService


@dataclass(frozen=True)
class MembershipContribution:
    year: int
    membership_type: str
    months: int
    annual_fee: Decimal
    amount: Decimal


def calculate_membership_contribution(
    person: Person, year: int, period: BillingPricePeriod
) -> MembershipContribution:
    if not isinstance(year, int) or isinstance(year, bool) or not 1 <= year <= 9999:
        raise ValueError("Bitte ein gültiges Beitragsjahr auswählen.")
    if not person.is_member:
        raise ValueError("Die Person ist kein Mitglied.")
    if person.membership_type not in {"normal", "reduced"}:
        raise ValueError("Der Beitragstyp fehlt oder ist ungültig.")
    if not isinstance(person.membership_since, date):
        raise ValueError("Das Eintrittsdatum fehlt oder ist ungültig.")
    if person.membership_since > date(year, 12, 31):
        raise ValueError("Eintritt liegt nach dem Beitragsjahr.")

    raw_fee = (
        period.membership_fee_normal
        if person.membership_type == "normal"
        else period.membership_fee_reduced
    )
    if raw_fee is None:
        raise ValueError("Der Mitgliedsbeitrag ist für diese Preisperiode nicht eingerichtet.")
    annual_fee = Decimal(str(raw_fee))
    if not annual_fee.is_finite() or annual_fee <= 0:
        raise ValueError("Der Mitgliedsbeitrag muss größer als 0 sein.")

    if person.membership_since.year < year:
        months = 12
    else:
        months = 13 - person.membership_since.month
    amount = BillingService._q2(annual_fee * Decimal(months) / Decimal(12))
    return MembershipContribution(year, person.membership_type, months, annual_fee, amount)
