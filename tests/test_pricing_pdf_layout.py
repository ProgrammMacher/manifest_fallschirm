from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest


@pytest.fixture()
def pdf_app(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    db_file = runtime / "manifest_test.db"
    runtime.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(db_file))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")

    from app import create_app, db
    from app.models.billing_config import BillingPricePeriod

    app = create_app()
    app.config.update(TESTING=True)
    with app.app_context():
        period = BillingPricePeriod(name="P-PDF", valid_from=date(2026, 1, 1), valid_to=None)
        db.session.add(period)
        db.session.commit()
        period_id = period.id
    yield app, period_id
    with app.app_context():
        db.session.remove()


def _render_pdf_html(app, period_id):
    from app import db
    from app.constants import get_valid_heights
    from app.models.billing_config import BillingPricePeriod

    heights = get_valid_heights()  # [600,1500,3000,3500,4000,6000,7500]
    with app.app_context():
        period = db.session.get(BillingPricePeriod, period_id)
        prices = {h: Decimal("35.00") for h in heights}
        prices[4000] = Decimal("-5.00")
        row = {
            "code": "Gast",
            "label": "Gast",
            "vat_rate": Decimal("19.00"),
            "prices": prices,
            "prices_active": {1500, 3000, 4000, 6000},  # 600/3500/7500 => NZ
        }
        special_rows = [{
            "name": "Ju-52",
            "prices": {h: Decimal("120.00") for h in heights},
            "prices_active": {4000},
            "locked_heights": {4000},
        }]
        html = app.jinja_env.get_template("billing/pricing_list_pdf.html").render(
            selected_period=period,
            heights=heights,
            matrix_rows=[row],
            special_status_rows=special_rows,
            used_price_keys={"Gast|3000"},
            orga_rules={"Gast": True},
            canopy_rent={},
            orga={"amount": Decimal("0.00"), "mode": "period", "vat_strategy": "max_status"},
            billing_config=None,
            logo_data_uri=None,
            generated_at_local=datetime(2026, 1, 1, 10, 0),
        )
    return html, heights


def test_pdf_landscape_all_heights_visible(pdf_app):
    app, period_id = pdf_app
    html, heights = _render_pdf_html(app, period_id)

    assert "size: A4 landscape" in html
    # alle 7 Höhen als Spaltenüberschrift vorhanden
    for h in (600, 1500, 3000, 3500, 4000, 6000, 7500):
        assert f"{h} m" in html, f"height header {h} m missing"


def test_pdf_shows_nz_used_and_negative(pdf_app):
    app, period_id = pdf_app
    html, heights = _render_pdf_html(app, period_id)

    # NZ-Zellen vorhanden (600/3500/7500 sind nicht aktiv)
    assert "cell-nz" in html
    assert ">NZ<" in html
    # Bereits verwendeter Preis (Gast|3000) rot markiert
    assert "cell-used" in html
    # Negativer Preis korrekt formatiert
    assert "-5,00 EUR" in html
    # 0,00-freie Normale Zelle weiterhin als Zahl (nicht NZ)
    assert "35,00 EUR" in html


def test_price_list_filename_is_short_and_stable(pdf_app):
    from app.routes.pricing import _price_list_filename

    assert _price_list_filename(
        "Dessau Saison ab August 2026 Kleinunternehmer brutt / netto"
    ) == "Dessau_Saison_ab_August_2026"
    assert _price_list_filename("Standardpreisliste ab 01.08.2026") == "Standardpreisliste_ab_01_08_2026"
    assert _price_list_filename("Saison 2026/2027") == "Saison_2026_2027"
    # Leerer Name -> Fallback (kein Crash, kein leerer Dateiname)
    assert _price_list_filename("") == "Preisliste"

