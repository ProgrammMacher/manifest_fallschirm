"""Tests für die zentrale Rechnungs-PDF-Dateinamen-Erzeugung."""

from decimal import Decimal
from types import SimpleNamespace

from app.services.invoice_filename_service import (
    INVOICE_PDF_EXTENSION,
    build_invoice_pdf_filename,
    invoice_document_label,
    sanitize_filename_part,
)


def _person(name: str = "Cornelia Guntowski") -> SimpleNamespace:
    return SimpleNamespace(full_name=name)


def _invoice(**overrides) -> SimpleNamespace:
    """Minimal-Rechnung für die Namenslogik (kein DB-Zugriff nötig)."""
    base = dict(
        invoice_year=2026,
        seq_number=24,
        document_type="invoice",
        membership_year=None,
        total_amount=Decimal("120.00"),
        person=_person(),
        items=[],
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_jump_invoice_filename_matches_target_format():
    invoice = _invoice()
    assert (
        build_invoice_pdf_filename(invoice)
        == "Rechnung 2026-Sprünge #24-Cornelia Guntowski.pdf"
    )


def test_manual_invoice_filename_matches_target_format():
    invoice = _invoice(
        seq_number=224,
        person=_person("Marko Boudier"),
        items=[SimpleNamespace(item_source="manual", load_entry=None)],
    )
    assert (
        build_invoice_pdf_filename(invoice)
        == "Rechnung 2026-manuell #224-Marko Boudier.pdf"
    )


def test_membership_invoice_filename_matches_target_format():
    invoice = _invoice(
        seq_number=204,
        document_type="membership",
        membership_year=2027,
        person=_person("Sergey Zinov"),
    )
    assert (
        build_invoice_pdf_filename(invoice)
        == "Rechnung 2026-Beitragsrechnung 2027 #204-Sergey Zinov.pdf"
    )


def test_credit_note_keeps_gutschrift_label():
    invoice = _invoice(total_amount=Decimal("-25.00"))
    assert invoice_document_label(invoice) == "Gutschrift"
    assert (
        build_invoice_pdf_filename(invoice)
        == "Gutschrift 2026-Sprünge #24-Cornelia Guntowski.pdf"
    )


def test_invoice_without_person_has_no_person_part():
    invoice = _invoice(person=None)
    assert build_invoice_pdf_filename(invoice) == "Rechnung 2026-Sprünge #24.pdf"


def test_person_falls_back_to_first_and_last_name():
    invoice = _invoice(person=SimpleNamespace(first_name="Erika", last_name="Muster"))
    assert build_invoice_pdf_filename(invoice).endswith("-Erika Muster.pdf")


def test_umlauts_spaces_hyphen_and_hash_are_preserved():
    invoice = _invoice(person=_person("Cornelia Günter-Straße #7 ÄÖÜß"))
    filename = build_invoice_pdf_filename(invoice)
    assert filename == "Rechnung 2026-Sprünge #24-Cornelia Günter-Straße #7 ÄÖÜß.pdf"
    assert "#" in filename and " " in filename and "+" not in filename


def test_decomposed_umlaut_is_normalized_to_nfc():
    invoice = _invoice(person=_person("Mu\u0308ller"))  # u + Combining Diaeresis
    assert build_invoice_pdf_filename(invoice).endswith("-Müller.pdf")


def test_windows_forbidden_characters_are_replaced():
    invoice = _invoice(person=_person('Anna "Test"/Müller: 2026?'))
    filename = build_invoice_pdf_filename(invoice)
    for forbidden in '<>:"/\\|?*':
        assert forbidden not in filename
    assert filename == "Rechnung 2026-Sprünge #24-Anna Test Müller 2026.pdf"


def test_trailing_dots_and_spaces_are_trimmed():
    invoice = _invoice(person=_person("Max Muster ."))
    assert build_invoice_pdf_filename(invoice).endswith("-Max Muster.pdf")


def test_overlong_person_name_is_truncated():
    invoice = _invoice(person=_person("A" * 300))
    filename = build_invoice_pdf_filename(invoice)
    assert filename.endswith(INVOICE_PDF_EXTENSION)
    assert len(filename) <= 150 + len(INVOICE_PDF_EXTENSION)


def test_draft_uses_preview_number_when_supplied():
    draft = _invoice(seq_number=None, number=None)
    assert (
        build_invoice_pdf_filename(draft, number=225)
        == "Rechnung 2026-Sprünge #225-Cornelia Guntowski.pdf"
    )
    assert build_invoice_pdf_filename(draft) == "Rechnung 2026-Entwurf-Cornelia Guntowski.pdf"


def test_sanitize_filename_part_handles_reserved_device_names():
    assert sanitize_filename_part("CON") == ""
    assert sanitize_filename_part("CON", fallback="Rechnung") == "Rechnung"
