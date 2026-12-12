"""Zentrale Dateinamen-Erzeugung fuer Rechnungs-PDFs.

Der Dateiname einer Rechnung wird ausschliesslich hier erzeugt. Alle anderen
Stellen (Browser-Download, PDF-Vorschau, manueller und automatischer
E-Mail-Versand, Hintergrundjobs) verwenden :func:`build_invoice_pdf_filename`.

Zielformat::

    Rechnung <Rechnungsjahr>-<Rechnungsart> #<Rechnungsnummer>-<Person>.pdf

Beispiele::

    Rechnung 2026-Sprünge #24-Cornelia Guntowski.pdf
    Rechnung 2026-manuell #224-Marko Boudier.pdf
    Rechnung 2026-Beitragsrechnung 2027 #204-Sergey Zinov.pdf

Zeichenpolitik (Windows / Outlook / SMTP / Browser / Archivierung):

* Leerzeichen bleiben erhalten (menschenlesbar, in NTFS/Outlook/SMTP erlaubt).
* Deutsche Umlaute (ä ö ü Ä Ö Ü ß) bleiben erhalten; der Name wird auf
  Unicode-NFC normalisiert, damit Windows- und Archiv-Systeme identisch
  vergleichen. Python ``EmailMessage`` kodiert den Dateinamen per RFC 2231
  als UTF-8, Outlook/Exchange stellt ihn korrekt dar.
* Bindestrich und ``#`` bleiben erhalten (beide in NTFS erlaubt; ``#`` ist nur
  in URLs problematisch, der Dateiname landet aber nie in einer URL, sondern
  nur in ``Content-Disposition``/MIME-Parametern).
* Entfernt/ersetzt werden ausschliesslich echte Windows-Verbotszeichen
  (``< > : " / \\ | ? *``), Steuerzeichen, abschliessende Punkte/Leerzeichen
  sowie Ueberlaengen (NTFS-Grenze 255 Zeichen, UTF-8-Umlaute belegen 2 Byte).

Gutschriften (negativer Gesamtbetrag) behalten die bisherige fachliche
Bezeichnung ``Gutschrift ...`` bei; alle uebrigen Belege heissen ``Rechnung``.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation
from typing import Any

from app.services.payment_data_service import format_invoice_label

__all__ = [
    "INVOICE_PDF_EXTENSION",
    "INVOICE_PDF_FILENAME_MAX_STEM",
    "build_invoice_pdf_filename",
    "invoice_document_label",
    "invoice_filename_person_part",
    "sanitize_filename_part",
]

INVOICE_PDF_EXTENSION = ".pdf"

#: Maximal laenge des Dateinamens ohne Endung. NTFS erlaubt 255 Zeichen; da
#: Umlaute in UTF-8 zwei Byte belegen, bleibt mit 150 Zeichen genug Reserve.
INVOICE_PDF_FILENAME_MAX_STEM = 150

#: Windows-Verbotszeichen plus Steuerzeichen (0x00-0x1F, 0x7F).
_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')

#: Windows-Geraetenamen (nur zur Sicherheit; der Name beginnt immer mit
#: "Rechnung"/"Gutschrift", kann also nie ein Geraetename werden).
_RESERVED_DEVICE_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{index}" for index in range(1, 10)}
    | {f"LPT{index}" for index in range(1, 10)}
)


def _normalize_whitespace(value: str) -> str:
    """NFC-Normalisierung + alle Whitespace-Folgen zu einem Leerzeichen."""
    normalized = unicodedata.normalize("NFC", value or "")
    return " ".join(normalized.split())


def sanitize_filename_part(value: Any, *, fallback: str = "") -> str:
    """Bereinigt einen Teilstring fuer einen Windows-tauglichen Dateinamen.

    Leerzeichen, Umlaute, Bindestrich und ``#`` bleiben erhalten.
    """
    text = _normalize_whitespace(str(value or ""))
    text = _INVALID_FILENAME_CHARS.sub(" ", text)
    text = _normalize_whitespace(text)
    text = text.strip(" .")
    if not text or text.upper() in _RESERVED_DEVICE_NAMES:
        return fallback
    return text


def invoice_document_label(invoice: Any) -> str:
    """Fachliche Bezeichnung des Belegs: ``Rechnung`` oder ``Gutschrift``.

    Ein negativer Gesamtbetrag kennzeichnet eine Gutschrift (bisheriges
    Verhalten der Rechnungsansicht).
    """
    try:
        total_amount = Decimal(str(getattr(invoice, "total_amount", 0) or 0))
    except (InvalidOperation, ValueError, TypeError):
        total_amount = Decimal("0.00")
    if total_amount < Decimal("0.00"):
        return "Gutschrift"
    return "Rechnung"


def invoice_filename_person_part(invoice: Any) -> str:
    """Personenanteil des Dateinamens (``Vorname Nachname``), sonst ``""``."""
    person = getattr(invoice, "person", None)
    if person is None:
        return ""

    name = str(getattr(person, "full_name", None) or "").strip()
    if not name:
        first_name = str(getattr(person, "first_name", None) or "").strip()
        last_name = str(getattr(person, "last_name", None) or "").strip()
        name = " ".join(part for part in (first_name, last_name) if part)
    return sanitize_filename_part(name)


def _truncate_stem(stem: str, max_length: int = INVOICE_PDF_FILENAME_MAX_STEM) -> str:
    if len(stem) <= max_length:
        return stem
    return stem[:max_length].rstrip(" .-")


def build_invoice_pdf_filename(invoice: Any, *, number: int | str | None = None) -> str:
    """Erzeugt den kanonischen PDF-Dateinamen einer Rechnung.

    Args:
        invoice: Rechnung (``Invoice``) mit ``document_type``, ``invoice_year``,
            ``seq_number``/``membership_year``, ``total_amount`` und ``person``.
        number: Optional die sichtbare Rechnungsnummer (z. B. Vorschau-Nummer
            eines Entwurfs). Ohne Angabe wird ``invoice.seq_number`` genutzt.

    Returns:
        Dateiname inklusive ``.pdf``, z. B.
        ``Rechnung 2026-Sprünge #24-Cornelia Guntowski.pdf``.
    """
    label = format_invoice_label(invoice, number)
    label = sanitize_filename_part(label, fallback="Entwurf")

    stem = f"{invoice_document_label(invoice)} {label}"
    person_part = invoice_filename_person_part(invoice)
    if person_part:
        stem = f"{stem}-{person_part}"

    return _truncate_stem(stem) + INVOICE_PDF_EXTENSION
