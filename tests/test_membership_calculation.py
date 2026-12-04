from datetime import date
from decimal import Decimal
import smtplib
import socket

import pytest

from app.models.billing_config import BillingPricePeriod
from app.models.person import Person
from app.models.sepa_export import SepaExport, SepaExportInvoice
from app.services.membership_service import calculate_membership_contribution


@pytest.fixture(autouse=True)
def disable_network_and_mail(monkeypatch):
    def blocked(*_args, **_kwargs):
        raise AssertionError("Network and SMTP are disabled")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket.socket, "connect_ex", blocked)
    monkeypatch.setattr(socket.socket, "sendto", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)
    monkeypatch.setattr(socket, "getaddrinfo", blocked)
    monkeypatch.setattr(socket, "gethostbyname", blocked)
    monkeypatch.setattr(socket, "gethostbyname_ex", blocked)
    monkeypatch.setattr(socket, "gethostbyaddr", blocked)
    monkeypatch.setattr(socket, "getnameinfo", blocked)
    monkeypatch.setattr(smtplib, "SMTP", blocked)
    monkeypatch.setattr(smtplib, "SMTP_SSL", blocked)


@pytest.mark.parametrize("since,kind,student,months,amount", [
    (date(2026, 12, 31), "normal", True, 12, "150.00"),
    (date(2027, 1, 1), "normal", False, 12, "150.00"),
    (date(2027, 4, 30), "normal", True, 9, "112.50"),
    (date(2027, 4, 1), "reduced", False, 9, "45.00"),
    (date(2027, 12, 31), "normal", False, 1, "12.50"),
])
def test_membership_months_and_amount(since, kind, student, months, amount):
    person = Person(is_member=True, membership_type=kind, membership_since=since, is_student=student)
    period = BillingPricePeriod(
        valid_from=date(2027, 1, 1),
        membership_fee_normal=Decimal("150"),
        membership_fee_reduced=Decimal("60"),
    )
    result = calculate_membership_contribution(person, 2027, period)
    assert (result.months, result.amount) == (months, Decimal(amount))


def test_membership_rounding_happens_after_proration():
    person = Person(is_member=True, membership_type="normal", membership_since=date(2027, 12, 1))
    period = BillingPricePeriod(valid_from=date(2027, 1, 1), membership_fee_normal=Decimal("10.00"))
    assert calculate_membership_contribution(person, 2027, period).amount == Decimal("0.83")


def test_future_membership_start_is_rejected():
    person = Person(is_member=True, membership_type="normal", membership_since=date(2028, 1, 1))
    period = BillingPricePeriod(
        valid_from=date(2027, 1, 1),
        membership_fee_normal=Decimal("150"),
    )
    with pytest.raises(ValueError, match="Eintritt liegt nach dem Beitragsjahr"):
        calculate_membership_contribution(person, 2027, period)


@pytest.mark.parametrize("person,period,year", [
    (Person(is_member=False), BillingPricePeriod(valid_from=date(2027, 1, 1)), 2027),
    (Person(is_member=True, membership_type="invalid"), BillingPricePeriod(valid_from=date(2027, 1, 1)), 2027),
    (Person(is_member=True, membership_type="normal"), BillingPricePeriod(valid_from=date(2027, 1, 1)), 2027),
    (Person(is_member=True, membership_type="normal", membership_since=date(2027, 1, 1)),
     BillingPricePeriod(valid_from=date(2027, 1, 1)), 2027),
    (Person(is_member=True, membership_type="normal", membership_since=date(2027, 1, 1)),
     BillingPricePeriod(valid_from=date(2027, 1, 1), membership_fee_normal=Decimal("150")), 0),
])
def test_invalid_membership_data_is_rejected(person, period, year):
    with pytest.raises(ValueError):
        calculate_membership_contribution(person, year, period)
