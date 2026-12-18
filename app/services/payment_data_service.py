from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from app.models.billing_config import BillingConfig

if TYPE_CHECKING:
    from app.models.invoice import Invoice


def _short_airfield_place(name: str) -> str:
    raw = (name or "").strip()
    if not raw:
        return ""

    lowered = raw.lower()
    prefixes = (
        "flugplatz ",
        "flugfeld ",
        "airfield ",
        "airport ",
        "dz ",
        "dropzone ",
    )
    for prefix in prefixes:
        if lowered.startswith(prefix):
            raw = raw[len(prefix):].strip(" -")
            break

    for sep in (" - ", " / ", ", ", "("):
        if sep in raw:
            raw = raw.split(sep, 1)[0].strip()
            break

    return raw.split()[0] if raw.split() else ""


def _invoice_airfield_and_date_range(invoice: Invoice):
    airfields = set()
    jump_dates = []

    for item in list(getattr(invoice, "items", []) or []):
        le = getattr(item, "load_entry", None)
        ld = getattr(le, "load", None) if le else None
        if not ld:
            continue

        airfield = getattr(ld, "airfield", None)
        airfield_name = getattr(airfield, "name", "") if airfield else ""
        short_name = _short_airfield_place(airfield_name)
        if short_name:
            airfields.add(short_name)

        dt_value = getattr(ld, "actual_time", None) or getattr(ld, "scheduled_time", None) or getattr(ld, "created_at", None)
        if dt_value:
            jump_dates.append(dt_value.date())

    airfield_text = ""
    if len(airfields) == 1:
        airfield_text = next(iter(airfields))
    elif len(airfields) > 1:
        airfield_text = "mehrere Orte"

    start_date = min(jump_dates) if jump_dates else None
    end_date = max(jump_dates) if jump_dates else None
    return airfield_text, start_date, end_date


def _format_purpose_date_range(start_date, end_date) -> str:
    if not start_date or not end_date:
        return ""
    if start_date == end_date:
        return f"vom {start_date.day}.{start_date.month}.{start_date.year}"
    if start_date.year == end_date.year:
        return (
            f"vom {start_date.day}.{start_date.month}. bis "
            f"{end_date.day}.{end_date.month}.{end_date.year}"
        )
    return (
        f"vom {start_date.day}.{start_date.month}.{start_date.year} bis "
        f"{end_date.day}.{end_date.month}.{end_date.year}"
    )


def invoice_year_of(invoice: Any) -> int:
    """Rechnungsjahr (= Finalisierungsjahr) einer Rechnung.

    Quelle ist ausschliesslich ``invoice_year``. Nur fuer Altbestand mit Nummer, aber ohne
    Jahr, wird (wie bei der Finalisierung) auf das Erstelljahr zurueckgegriffen. Entwuerfe
    haben noch kein Jahr und zeigen das laufende Jahr (Vorschau der kuenftigen Nummer).
    """
    year = getattr(invoice, "invoice_year", None)
    if year:
        return int(year)
    if getattr(invoice, "seq_number", None) is not None:
        created_at = getattr(invoice, "created_at", None)
        if created_at:
            return int(created_at.year)
    from app import now_local

    return int(now_local().year)


def invoice_is_manual_only(invoice: Any) -> bool:
    """True, wenn der Beleg nur manuelle Positionen und keine Sprungpositionen enthaelt."""
    has_manual_items = False
    has_load_items = False
    for item in list(getattr(invoice, "items", []) or []):
        if (getattr(item, "item_source", "") or "").strip().lower() == "manual":
            has_manual_items = True
        if getattr(item, "load_entry", None):
            has_load_items = True
    return has_manual_items and not has_load_items


_COURSE_NAMES_BY_CODE: dict[str, str] | None = None


def _course_names_by_code() -> dict[str, str]:
    """Kurskennung -> Anzeigename aus der bestehenden Kursdefinition."""
    global _COURSE_NAMES_BY_CODE
    if _COURSE_NAMES_BY_CODE is None:
        from app.services.neutral_install_seed import _COURSES

        _COURSE_NAMES_BY_CODE = {
            str(code): str(name) for code, name, *_rest in _COURSES
        }
    return _COURSE_NAMES_BY_CODE


def _manual_invoice_course_topic(invoice: Any) -> str | None:
    """Kursbezeichnung aus ``InvoiceItem.manual_position_code``.

    Liefert ``None`` für normale manuelle Rechnungen ohne Kurskennung.
    Anzahlungen werden als ``Anzahlung <Kurs>`` bezeichnet.
    """
    names = _course_names_by_code()
    for item in list(getattr(invoice, "items", []) or []):
        code = (getattr(item, "manual_position_code", "") or "").strip()
        if not code:
            continue
        if code.endswith("_deposit"):
            base_code = code[: -len("_deposit")]
            name = names.get(base_code)
            if name:
                return f"Anzahlung {name}"
            continue
        name = names.get(code)
        if name:
            return name
    return None


def compose_invoice_label(
    year: int,
    number: int | str,
    document_type: str | None = None,
    membership_year: int | None = None,
    is_manual: bool = False,
    course_topic: str | None = None,
) -> str:
    """Einheitliche sichtbare Rechnungsnummer.

    ``2026-Sprünge #193``, ``2026-Beitragsrechnung 2027 #223``,
    ``2026-Grundkurs 6 #140``, ``2026-manuell #62``.
    """
    if document_type == "membership":
        topic = f"Beitragsrechnung {membership_year}" if membership_year else "Beitragsrechnung"
    elif course_topic:
        topic = course_topic
    elif is_manual:
        topic = "manuell"
    else:
        topic = "Sprünge"
    return f"{int(year)}-{topic} #{number}"


def format_invoice_label(invoice: Any, number: int | str | None = None) -> str:
    """Sichtbare Rechnungsnummer einer Rechnung (Jahr aus ``invoice_year``).

    ``number`` ist nur fuer die Entwurfs-Vorschau gedacht. Ohne Nummer wird nie die DB-ID
    verwendet.
    """
    if number is None:
        number = getattr(invoice, "seq_number", None)
    year = invoice_year_of(invoice)
    if number is None:
        return f"{year}-Entwurf"
    return compose_invoice_label(
        year,
        number,
        getattr(invoice, "document_type", None),
        getattr(invoice, "membership_year", None),
        invoice_is_manual_only(invoice),
        course_topic=_manual_invoice_course_topic(invoice),
    )


def format_invoice_number_key(invoice: Any) -> str:
    """Kurzform ``JJJJ-N`` (z. B. fuer SEPA-Snapshot und InstrId)."""
    return f"{invoice_year_of(invoice)}-{int(invoice.seq_number)}"


def invoice_sort_value_from(year: int | None, number: int | None) -> int:
    """Numerischer Sortierwert aus (Rechnungsjahr, Nummer); ohne Nummer 0."""
    if not year or not number:
        return 0
    return int(year) * 1_000_000_000 + int(number)


def invoice_sort_value(invoice: Any, number: int | None = None) -> int:
    """Numerischer Sortierwert (invoice_year, Nummer): 2027-1 liegt hinter 2026-224."""
    if number is None:
        number = getattr(invoice, "seq_number", None)
    return invoice_sort_value_from(invoice_year_of(invoice), number) if number else invoice_year_of(invoice) * 1_000_000_000


def build_invoice_payment_purpose(invoice: "Invoice", doc_label: str = "Rechnung", invoice_number: int | None = None) -> str:
    inv_year = invoice_year_of(invoice)
    inv_no = invoice_number if invoice_number is not None else getattr(invoice, "seq_number", None) or getattr(invoice, "id", 0) or 0
    person_name = (getattr(getattr(invoice, "person", None), "full_name", "") or "").strip()

    if getattr(invoice, "document_type", None) == "membership":
        year = getattr(invoice, "membership_year", None)
        if not isinstance(year, int) or not 1 <= year <= 9999:
            raise ValueError("Das Beitragsjahr für den Verwendungszweck fehlt oder ist ungültig.")
        name = " ".join("".join(c if c.isprintable() else " " for c in person_name).split())
        purpose = f"{inv_year}-Beitragsrechnung {year} #{inv_no}"
        if name:
            purpose += f" {name}"
        if len(purpose) > 140:
            raise ValueError("Der Verwendungszweck ist länger als 140 Zeichen.")
        return purpose

    has_manual_items = False
    has_load_items = False
    for item in list(getattr(invoice, "items", []) or []):
        if (getattr(item, "item_source", "") or "").strip().lower() == "manual":
            has_manual_items = True
        if getattr(item, "load_entry", None):
            has_load_items = True

    purpose_topic = "Spruenge"
    if has_manual_items and not has_load_items:
        purpose_topic = (getattr(invoice, "manual_title", "") or "").strip() or "Manuelle Positionen"
    elif has_manual_items and has_load_items:
        purpose_topic = "Leistungen"

    parts = [f"{doc_label} {inv_year}-{purpose_topic}-Nr. {inv_no}"]
    airfield_text, start_date, end_date = _invoice_airfield_and_date_range(invoice)
    if (not start_date or not end_date) and getattr(invoice, "service_date", None):
        start_date = invoice.service_date
        end_date = invoice.service_date
    if airfield_text:
        parts.append(airfield_text)

    date_text = _format_purpose_date_range(start_date, end_date)
    if date_text:
        parts.append(date_text)

    if person_name:
        parts.append(person_name)

    return " - ".join(parts)


def build_payment_context(*, invoice: "Invoice", billing_config: BillingConfig | None, invoice_number: int | None = None, amount_eur: Decimal | None = None) -> dict[str, Any]:
    payment_purpose = build_invoice_payment_purpose(invoice, invoice_number=invoice_number)
    if billing_config is None:
        billing_config = BillingConfig()

    creditor_name = (getattr(billing_config, "company_name", "") or "").strip()
    creditor_iban = (getattr(billing_config, "iban", "") or "").strip()
    creditor_bic = (getattr(billing_config, "bic", "") or "").strip()

    amount_value = Decimal(str(amount_eur or "0.00"))
    amount_str = f"{amount_value:.2f}"
    remittance = payment_purpose

    lines = [
        "BCD",
        "002",
        "1",
        "SCT",
        (creditor_bic or "").strip(),
        (creditor_name or "").strip(),
        (creditor_iban or "").replace(" ", "").strip(),
        f"EUR{amount_str}",
        "",
        remittance,
        "",
    ]
    payload = "\n".join(lines)

    return {
        "company_name": creditor_name,
        "iban": creditor_iban,
        "bic": creditor_bic,
        "remittance_information": remittance,
        "epc_payload": payload,
    }
