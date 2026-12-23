"""Schritt B: Collapse-Zustand in echten Statistik-PDFs, streng isoliert."""
import csv
import io
from datetime import datetime
from decimal import Decimal
from urllib.parse import urlencode

import pytest
from openpyxl import load_workbook

from statistics_pdf_helpers import assert_operational_tiles, render_statistics_pdf
from test_statistics_extra_position_filter import (
    _admin_client,
    _seed_statistics_data,
    _statistics_context,
)
from test_statistics_multiselect import (
    STATISTICS_BLOCK_IDS,
    _block_content_signature,
    _block_parser,
    _block_records,
    _collapse_data_signature,
)


PDF_BLOCK_HEADINGS = {
    "loads": "Load-Übersicht",
    "ranking": "Springer-Ranking",
    "positions": "Gefilterte Positionen",
    "invoices": "Rechnungen (1)",
    "rental": "Zusatzpositionen Fallschirmmiete",
    "orga": "Zusatzpositionen Organisationspauschale",
}


@pytest.fixture()
def collapsible_app(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime / "manifest_test.db"))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")
    monkeypatch.setenv("MANIFEST_ENABLE_MIGRATIONS", "0")

    from app import create_app, db

    app = create_app()
    app.config["TESTING"] = True
    with app.app_context():
        db.session.remove()
        db.drop_all()
        db.create_all()

    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


def _seed_collapse_data(app):
    from app import db
    from app.models.invoice import Invoice
    from app.models.invoice_item import InvoiceItem

    with app.app_context():
        ids = _seed_statistics_data(db)
        invoice = Invoice(
            person_id=ids["anna_id"],
            stage="final",
            service_date=datetime(2026, 6, 1).date(),
            created_at=datetime(2026, 6, 2, 12),
            invoice_year=2026,
            seq_number=900,
            manual_title="Collapse Rechnungsueberschrift",
            total_amount=Decimal("12.00"),
        )
        db.session.add(invoice)
        db.session.flush()
        db.session.add(InvoiceItem(
            invoice_id=invoice.id,
            load_entry_id=None,
            item_source="manual",
            manual_position_code="manual",
            description="Collapse Rechnungsposition",
            amount=Decimal("12.00"),
            net_amount=Decimal("12.00"),
            vat_amount=Decimal("0.00"),
            vat_rate=Decimal("0.00"),
            quantity=Decimal("1.00"),
            unit_price_gross=Decimal("12.00"),
        ))
        db.session.commit()
        ids["invoice_id"] = invoice.id
        return ids


def _content_signatures(parser):
    return {
        block_id: [
            _block_content_signature(record)
            for record in _block_records(parser, block_id)
        ]
        for block_id in STATISTICS_BLOCK_IDS
    }


def _record_text(record):
    return _block_content_signature(record)[2]


def _assert_collapsed_html_block(parser, block_id, heading):
    records = _block_records(parser, block_id)
    assert len(records) == 1, (block_id, len(records))
    record = records[0]
    assert record["tables"] == 0
    assert record["rows"] == 0
    assert _record_text(record) == heading


def _page_text(page):
    return " ".join(
        " ".join(
            str(getattr(box, "text", "") or "")
            for box in page._page_box.descendants()
        ).split()
    )


def _assert_pdf_page_geometry(document):
    assert document.pages
    for page in document.pages:
        assert _page_text(page), "Unerwartete leere PDF-Seite"
        for box in page._page_box.descendants():
            text = getattr(box, "text", None)
            if not text or not text.strip():
                continue
            assert box.position_x >= -1, (text, box.position_x)
            assert box.position_y >= -1, (text, box.position_y)
            assert box.position_x + box.width <= page.width + 1, text
            assert box.position_y + box.height <= page.height + 1, text


def _assert_rendered_collapsed_block(document, block_id, heading):
    matches = []
    for page_index, page in enumerate(document.pages):
        for box in page._page_box.descendants():
            element = getattr(box, "element", None)
            if element is None or element.get("data-statistics-block") != block_id:
                continue
            texts = []
            font_sizes = []
            for child in box.descendants():
                text = getattr(child, "text", None)
                if text and text.strip():
                    texts.append(text)
                    font_sizes.append(child.style["font_size"])
            matches.append((page_index, box, page, texts, font_sizes))

    assert len(matches) == 1, (block_id, len(matches))
    page_index, box, page, texts, font_sizes = matches[0]
    assert page_index >= 0
    assert " ".join(" ".join(texts).split()) == heading
    assert font_sizes and min(font_sizes) >= 12
    assert box.position_x >= -1
    assert box.position_y >= -1
    assert box.position_x + box.width <= page.width + 1
    assert box.position_y + box.height <= page.height + 1


def _xlsx_signature(xlsx_bytes):
    workbook = load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
    return [
        (
            sheet.title,
            sheet.max_row,
            sheet.max_column,
            tuple(
                tuple((cell.value, cell.number_format) for cell in row)
                for row in sheet.iter_rows()
            ),
        )
        for sheet in workbook.worksheets
    ]


def test_step_b_direct_pdf_defaults_open_and_unknown_ids_are_ignored(collapsible_app, monkeypatch):
    app = collapsible_app
    ids = _seed_collapse_data(app)
    baseline_signature = _collapse_data_signature(_statistics_context(app))
    open_signatures = {}

    for query in ("", "compact=1", "collapsed=unbekannt", "compact=1&collapsed=unbekannt"):
        pdf_html, document, pdf_bytes = render_statistics_pdf(app, monkeypatch, query)
        assert pdf_bytes.startswith(b"%PDF")
        parser = _block_parser(pdf_html)
        signatures = _content_signatures(parser)
        assert all(signatures[block_id] for block_id in STATISTICS_BLOCK_IDS)
        assert len(signatures["ranking"]) == 2
        assert _block_records(parser, "loads")[0]["tables"] == 1
        assert _block_records(parser, "positions")[0]["tables"] == 2
        assert _block_records(parser, "invoices")[0]["tables"] == 2
        assert _block_records(parser, "rental")[0]["tables"] == 2
        assert _block_records(parser, "orga")[0]["tables"] == 2
        assert f'data-invoice-id="{ids["invoice_id"]}"' in pdf_html
        assert "Collapse Rechnungsposition" in pdf_html
        assert_operational_tiles(document, expected_invoice_count=1)
        _assert_pdf_page_geometry(document)

        mode = "compact" if "compact=1" in query else "normal"
        if query in ("", "compact=1"):
            open_signatures[mode] = signatures
        else:
            assert signatures == open_signatures[mode]
            context = _statistics_context(app, [("collapsed", "unbekannt")])
            assert context["collapsed_block_ids"] == []
            assert _collapse_data_signature(context) == baseline_signature


def test_step_b_each_pdf_block_collapses_in_normal_and_compact_mode(collapsible_app, monkeypatch):
    app = collapsible_app
    _seed_collapse_data(app)

    for compact in (False, True):
        compact_query = "compact=1" if compact else ""
        open_html, open_document, _ = render_statistics_pdf(app, monkeypatch, compact_query)
        open_parser = _block_parser(open_html)
        open_signatures = _content_signatures(open_parser)
        _assert_pdf_page_geometry(open_document)

        for collapsed_id in STATISTICS_BLOCK_IDS:
            args = [("collapsed", collapsed_id)]
            if compact:
                args.append(("compact", "1"))
            pdf_html, document, pdf_bytes = render_statistics_pdf(
                app, monkeypatch, urlencode(args),
            )
            assert pdf_bytes.startswith(b"%PDF")
            parser = _block_parser(pdf_html)
            _assert_collapsed_html_block(
                parser, collapsed_id, PDF_BLOCK_HEADINGS[collapsed_id],
            )
            _assert_rendered_collapsed_block(
                document, collapsed_id, PDF_BLOCK_HEADINGS[collapsed_id],
            )

            collapsed_signatures = _content_signatures(parser)
            for block_id in STATISTICS_BLOCK_IDS:
                if block_id == collapsed_id:
                    continue
                assert collapsed_signatures[block_id] == open_signatures[block_id], (
                    compact, collapsed_id, block_id,
                )

            assert_operational_tiles(document, expected_invoice_count=1)
            _assert_pdf_page_geometry(document)


def test_step_b_all_collapsed_preserve_data_finances_and_exports(collapsible_app, monkeypatch):
    app = collapsible_app
    _seed_collapse_data(app)
    baseline_context = _statistics_context(app)
    baseline_signature = _collapse_data_signature(baseline_context)
    assert baseline_context["total_loads"] == 2
    assert baseline_context["total_entries"] == 3
    assert baseline_context["invoice_count"] == 1
    assert len(baseline_context["extra_rental_items"]) == 2
    assert len(baseline_context["extra_orga_items"]) == 2

    all_args = [("collapsed", block_id) for block_id in STATISTICS_BLOCK_IDS]
    all_args.append(("collapsed", "unbekannt"))
    collapsed_context = _statistics_context(app, all_args)
    assert collapsed_context["collapsed_block_ids"] == list(STATISTICS_BLOCK_IDS)
    assert _collapse_data_signature(collapsed_context) == baseline_signature

    for compact in (False, True):
        args = list(all_args)
        if compact:
            args.append(("compact", "1"))
        pdf_html, document, pdf_bytes = render_statistics_pdf(
            app, monkeypatch, urlencode(args),
        )
        assert pdf_bytes.startswith(b"%PDF")
        parser = _block_parser(pdf_html)
        for block_id in STATISTICS_BLOCK_IDS:
            heading = PDF_BLOCK_HEADINGS[block_id]
            _assert_collapsed_html_block(parser, block_id, heading)
            _assert_rendered_collapsed_block(document, block_id, heading)
        assert_operational_tiles(document, expected_invoice_count=1)
        _assert_pdf_page_geometry(document)

    client = _admin_client(app)
    query = urlencode(all_args)
    csv_baseline = client.get("/loads/statistics/export.csv")
    csv_collapsed = client.get("/loads/statistics/export.csv?" + query)
    assert csv_baseline.status_code == csv_collapsed.status_code == 200
    assert csv_collapsed.data == csv_baseline.data
    csv_rows = list(csv.DictReader(
        io.StringIO(csv_baseline.data.decode("utf-8-sig")), delimiter=";",
    ))
    row_type_counts = {
        row_type: sum(row["Zeilentyp"] == row_type for row in csv_rows)
        for row_type in {row["Zeilentyp"] for row in csv_rows}
    }
    # Fixture: 3 Sprünge + 2 Mieten + 2 Orga + 1 manuelle Rechnung + Summenzeile.
    assert row_type_counts == {
        "entry": 3,
        "extra": 4,
        "manual_invoice": 1,
        "summe": 1,
    }
    assert sum(
        row["Zeilentyp"] == "extra" and row["Positionstyp"] == "Schirmmiete"
        for row in csv_rows
    ) == 2
    assert sum(
        row["Zeilentyp"] == "extra" and row["Positionstyp"] == "Orga"
        for row in csv_rows
    ) == 2
    assert any(
        row.get("Beschreibung") == "Collapse Rechnungsposition"
        or row.get("item_desc") == "Collapse Rechnungsposition"
        for row in csv_rows
    )

    xlsx_baseline = client.get("/loads/statistics/export.xlsx")
    xlsx_collapsed = client.get("/loads/statistics/export.xlsx?" + query)
    assert xlsx_baseline.status_code == xlsx_collapsed.status_code == 200
    baseline_xlsx_signature = _xlsx_signature(xlsx_baseline.data)
    assert _xlsx_signature(xlsx_collapsed.data) == baseline_xlsx_signature
    workbook = load_workbook(io.BytesIO(xlsx_baseline.data), data_only=False)
    assert any(
        cell.value == "Collapse Rechnungsposition"
        for sheet in workbook.worksheets
        for row in sheet.iter_rows()
        for cell in row
    )
