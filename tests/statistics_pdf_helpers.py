"""Nur testseitige Hilfsfunktionen für gerenderte Statistik-PDFs."""
import re

from weasyprint import HTML


OPERATIONAL_TILE_LABELS = (
    "Durchgeführte Loads",
    "Tatsächliche Sprünge",
    "Tank-Stops",
    "Fallschirmmiete-Positionen",
    "Rechnungen",
)


def render_statistics_pdf(app, monkeypatch, query=""):
    """Rendert die Route echt und liefert HTML, WeasyPrint-Dokument und Bytes."""
    from app.routes import load as load_routes

    captured = {}

    def _render(html, **_kwargs):
        captured["html"] = html
        document = HTML(string=html, base_url=app.root_path).render()
        captured["document"] = document
        pdf_bytes = document.write_pdf(
            presentational_hints=True,
            optimize_size=("fonts", "images"),
        )
        return pdf_bytes, None

    monkeypatch.setattr(load_routes, "generate_pdf_from_html", _render)
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    url = "/loads/statistics/report.pdf" + (("?" + query) if query else "")
    response = client.get(url)
    assert response.status_code == 200
    assert response.data.startswith(b"%PDF")
    return captured["html"], captured["document"], response.data


def assert_html_tile(html, label, value, label_class, value_class):
    pattern = (
        rf'<div class="{re.escape(label_class)}">{re.escape(label)}</div>\s*'
        rf'<div class="{re.escape(value_class)}">{re.escape(str(value))}</div>'
    )
    assert re.search(pattern, html), (label, value)


def _summary_cards(document):
    cards = []
    for page_index, page in enumerate(document.pages):
        for box in page._page_box.descendants():
            element = getattr(box, "element", None)
            if element is None:
                continue
            if "summary-card" not in (element.get("class") or "").split():
                continue
            texts = []
            font_sizes = {}
            for child in box.descendants():
                text = getattr(child, "text", None)
                if text:
                    texts.append(text)
                child_element = getattr(child, "element", None)
                if child_element is None:
                    continue
                classes = (child_element.get("class") or "").split()
                for class_name in ("summary-label", "summary-value"):
                    if class_name in classes:
                        font_sizes[class_name] = child.style["font_size"]
            cards.append({
                "page_index": page_index,
                "page_width": page.width,
                "page_height": page.height,
                "box": box,
                "text": " ".join(" ".join(texts).split()),
                "font_sizes": font_sizes,
            })
    return cards


def assert_operational_tiles(document, expected_invoice_count):
    """Prüft Inhalt, Seitenumbruch, Grenzen und Schriftgrößen der KPI-Karten."""
    assert len(document.pages) >= 1
    cards = _summary_cards(document)
    assert len(cards) >= len(OPERATIONAL_TILE_LABELS)
    operational = cards[:len(OPERATIONAL_TILE_LABELS)]

    for card, label in zip(operational, OPERATIONAL_TILE_LABELS):
        assert card["text"].casefold().startswith(label.casefold()), card["text"]
        assert card["page_index"] == 0, (label, card["page_index"])
        box = card["box"]
        assert box.position_x >= -0.5, (label, box.position_x)
        assert box.position_y >= -0.5, (label, box.position_y)
        assert box.position_x + box.width <= card["page_width"] + 0.5
        assert box.position_y + box.height <= card["page_height"] + 0.5
        assert card["font_sizes"]["summary-label"] >= 10
        assert card["font_sizes"]["summary-value"] >= 16

    invoice_card = operational[-1]
    assert invoice_card["text"].casefold() == f"rechnungen {expected_invoice_count}"
    return operational
