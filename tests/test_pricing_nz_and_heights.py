from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

import pytest


@pytest.fixture()
def nz_app(tmp_path, monkeypatch):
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
    from app.models.billing_config import BillingConfig, BillingPrice, BillingPricePeriod
    from app.models.status_definition import StatusDefinition

    app = create_app()
    app.config.update(TESTING=True)

    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)
        db.drop_all()
        db.create_all()

        db.session.add(BillingConfig(company_name="Test", street="S", zip_code="1", city="C"))
        period = BillingPricePeriod(name="P1", valid_from=date(2026, 1, 1), valid_to=None)
        db.session.add(period)
        db.session.flush()
        db.session.add_all([
            StatusDefinition(code="Gast", label="Gast", sort_order=10,
                             vat_rate=Decimal("19.00"), is_active=True, valid_from=datetime(2026, 1, 1)),
            StatusDefinition(code="Verein", label="Verein", sort_order=20,
                             vat_rate=Decimal("7.00"), is_active=True, valid_from=datetime(2026, 1, 1)),
        ])
        db.session.add_all([
            BillingPrice(period_id=period.id, status_code="Gast", height_m=3000,
                         price_eur=Decimal("35.00"), ku_credit_payout_basis="gross"),
            BillingPrice(period_id=period.id, status_code="Gast", height_m=6000,
                         price_eur=Decimal("55.00"), ku_credit_payout_basis="gross"),
            BillingPrice(period_id=period.id, status_code="Verein", height_m=3000,
                         price_eur=Decimal("-5.00"), ku_credit_payout_basis="gross"),
        ])
        db.session.commit()

    yield app
    with app.app_context():
        db.session.remove()


def _post(app, data):
    client = app.test_client()
    with client.session_transaction() as sess:
        sess["is_admin"] = True
        sess["active_pricing_model_id"] = 1
    return client.post("/pricing/save", data=data, follow_redirects=False), client


_CANOPY = {
    "canopy_rent_verein_eur": "15,00", "canopy_rent_verein_max_count": "3", "canopy_rent_verein_vat_rate": "7,00",
    "canopy_rent_partner_verein_eur": "15,00", "canopy_rent_partner_verein_max_count": "3", "canopy_rent_partner_verein_vat_rate": "7,00",
    "canopy_rent_gast_eur": "20,00", "canopy_rent_gast_max_count": "3", "canopy_rent_gast_vat_rate": "7,00",
    "canopy_rent_tandemmaster_eur": "25,00", "canopy_rent_tandemmaster_max_count": "50", "canopy_rent_tandemmaster_vat_rate": "19,00",
    "orga_fee_eur": "00,00",
}


def test_nz_variants_delete_billing_price_row(nz_app):
    from app.models.billing_config import BillingPrice

    for variant in ("nz", "NZ", "Nz", "nZ", "nz."):
        resp, _ = _post(nz_app, {
            "period_id": "1", "status_code": ["Gast"], "vat_Gast": "19.00",
            "price_Gast_3000": variant,
            **_CANOPY,
        })
        assert resp.status_code == 302
        with nz_app.app_context():
            row = BillingPrice.query.filter_by(period_id=1, status_code="Gast", height_m=3000).first()
            assert row is None, f"variant {variant!r} must delete the row"


def test_positive_zero_negative_prices_are_stored(nz_app):
    from app.models.billing_config import BillingPrice

    resp, _ = _post(nz_app, {
        "period_id": "1", "status_code": ["Gast"], "vat_Gast": "19.00",
        "price_Gast_3000": "35,00",
        "price_Gast_1500": "0",
        "price_Gast_4000": "-35",
        **_CANOPY,
    })
    assert resp.status_code == 302
    with nz_app.app_context():
        def price(h):
            r = BillingPrice.query.filter_by(period_id=1, status_code="Gast", height_m=h).first()
            return Decimal(str(r.price_eur)) if r else None
        assert price(3000) == Decimal("35.00")
        assert price(1500) == Decimal("0.00")
        assert price(4000) == Decimal("-35.00")


def test_empty_and_invalid_inputs_block_saving_atomically(nz_app):
    from app.models.billing_config import BillingPrice

    resp, client = _post(nz_app, {
        "period_id": "1", "status_code": ["Gast"], "vat_Gast": "19.00",
        "price_Gast_3000": "",          # leer -> Fehler
        "price_Gast_1500": "abc",       # ungültig -> Fehler
        **_CANOPY,
    })
    assert resp.status_code == 302
    with client.session_transaction() as sess:
        messages = " | ".join(m for _, m in sess.get("_flashes", []))
    assert "Preis oder" in messages and "nz" in messages
def test_matrix_renders_nz_cells_for_missing_prices(nz_app):
    client = nz_app.test_client()
    with client.session_transaction() as sess:
        sess["is_admin"] = True
        sess["active_pricing_model_id"] = 1
    html = client.get("/pricing/?period_id=1").get_data(as_text=True)

    # Neue Höhen als Spalten vorhanden
    assert "600 m" in html
    assert "6000 m" in html
    assert "7500 m" in html
    # NZ-Zellen vorhanden (Gast hat für z. B. 7500 keine Zeile)
    assert "pricing-not-allowed" in html
    assert ">NZ</span>" in html
    # Aktive Preisfelder weiterhin vorhanden
    assert 'name="price_Gast_3000"' in html


@pytest.mark.parametrize("height,present,absent", [
    (600, set(), {"Gast", "Verein", "Auffüller Gast", "Auffüller Verein", "Auffüller Partner-Verein"}),
    (3000, {"Gast", "Verein"}, {"Auffüller Gast", "Auffüller Verein", "Auffüller Partner-Verein"}),
    (6000, {"Gast"}, {"Verein", "Auffüller Gast", "Auffüller Verein", "Auffüller Partner-Verein"}),
    (7500, set(), {"Gast", "Verein", "Auffüller Gast", "Auffüller Verein", "Auffüller Partner-Verein"}),
])
def test_status_api_only_allowed_statuses_per_height(nz_app, height, present, absent):
    client = nz_app.test_client()
    resp = client.get("/loads/api/status/list", query_string={
        "height_m": height, "pricing_model_id": 1,
    })
    assert resp.status_code == 200
    codes = {row["code"] for row in resp.get_json()}
    for code in present:
        assert code in codes, f"{code} should be allowed at {height} m: {codes}"
    for code in absent:
        assert code not in codes, f"{code} must NOT be allowed at {height} m: {codes}"


def test_status_api_auffueller_included_only_when_priced_at_height(nz_app):
    from app import db
    from app.models.billing_config import BillingPrice

    client = nz_app.test_client()
    # Ohne Auffüller-Preis bei 6000 -> nicht enthalten
    codes = {r["code"] for r in client.get("/loads/api/status/list", query_string={
        "height_m": 6000, "pricing_model_id": 1,
    }).get_json()}
    assert "Auffüller Gast" not in codes

    # Preis für Auffüller Gast bei 6000 anlegen -> jetzt enthalten
    with nz_app.app_context():
        db.session.add(BillingPrice(
            period_id=1, status_code="Auffüller Gast", height_m=6000,
            price_eur=Decimal("40.00"), ku_credit_payout_basis="gross",
        ))
        db.session.commit()

    codes2 = {r["code"] for r in client.get("/loads/api/status/list", query_string={
        "height_m": 6000, "pricing_model_id": 1,
    }).get_json()}
    assert "Auffüller Gast" in codes2


def test_status_api_without_height_returns_unfiltered(nz_app):
    client = nz_app.test_client()
    codes = {r["code"] for r in client.get("/loads/api/status/list").get_json()}
    assert "Gast" in codes
    assert "Verein" in codes
    # Ohne Höhenkontext bleiben Auffüller ergänzt (altes Verhalten)
    assert "Auffüller Gast" in codes




def test_nz_deletes_legacy_status_code_spelling(nz_app):
    """Historische Schreibweise (z. B. 'GAST') muss durch NZ mitgelöscht werden."""
    from app import db
    from app.models.billing_config import BillingPrice

    with nz_app.app_context():
        # Legacy-Zeile mit abweichender Schreibweise, normalisiert zu "Gast"
        db.session.add(BillingPrice(
            period_id=1, status_code="GAST", height_m=4000,
            price_eur=Decimal("10.00"), ku_credit_payout_basis="gross",
        ))
        db.session.commit()

    resp, _ = _post(nz_app, {
        "period_id": "1", "status_code": ["Gast"], "vat_Gast": "19.00",
        "price_Gast_3000": "35,00",
        "price_Gast_4000": "nz",         # Legacy "GAST" 4000 muss gelöscht werden
        **_CANOPY,
    })
    assert resp.status_code == 302
    with nz_app.app_context():
        remaining_4000 = [
            r for r in BillingPrice.query.filter_by(period_id=1, height_m=4000).all()
            if __import__("app.helpers.status_code", fromlist=["normalize_status_code"]).normalize_status_code(r.status_code) == "Gast"
        ]
        assert remaining_4000 == []
        # 3000 (kanonisch) unverändert vorhanden
        assert BillingPrice.query.filter_by(period_id=1, status_code="Gast", height_m=3000).first() is not None


def test_price_canonicalizes_and_merges_legacy_duplicates(nz_app):
    from app import db
    from app.helpers.status_code import normalize_status_code
    from app.models.billing_config import BillingPrice

    with nz_app.app_context():
        # Legacy-Duplikat neben bestehender kanonischer Zeile (Gast 3000=35)
        db.session.add(BillingPrice(
            period_id=1, status_code="GAST", height_m=3000,
            price_eur=Decimal("33.00"), ku_credit_payout_basis="gross",
        ))
        db.session.commit()

    resp, _ = _post(nz_app, {
        "period_id": "1", "status_code": ["Gast"], "vat_Gast": "19.00",
        "price_Gast_3000": "40",          # Preis setzen -> kanonisieren + Duplikate weg
        "price_Gast_6000": "55,00",
        **_CANOPY,
    })
    assert resp.status_code == 302
    with nz_app.app_context():
        rows = [
            r for r in BillingPrice.query.filter_by(period_id=1, height_m=3000).all()
            if normalize_status_code(r.status_code) == "Gast"
        ]
        assert len(rows) == 1, f"expected one canonical Gast row, got {[(r.status_code, str(r.price_eur)) for r in rows]}"
        assert rows[0].status_code == "Gast"           # kanonisch
        assert Decimal(str(rows[0].price_eur)) == Decimal("40.00")


@pytest.mark.parametrize("canonical,legacy", [
    ("Schüler Ek 1", "Schueler_Ek1"),
    ("Schüler Ek 2", "Schueler_Ek2"),
    ("Schüler GK 6", "Schueler_Gk6"),
])
def test_student_nz_with_real_legacy_spelling(nz_app, canonical, legacy):
    """Realer Fall: Legacy-Schreibweise in billing_price, NZ muss alle Höhen löschen."""
    from app import db
    from app.helpers.status_code import normalize_status_code
    from app.models.billing_config import BillingPrice
    from app.models.status_definition import StatusDefinition

    heights = [600, 1500, 3000, 3500, 4000, 6000, 7500]
    with nz_app.app_context():
        if StatusDefinition.query.filter_by(code=canonical).first() is None:
            db.session.add(StatusDefinition(
                code=canonical, label=canonical, sort_order=40,
                vat_rate=0, is_active=True, valid_from=datetime(2026, 1, 1),
            ))
        for h in heights:
            db.session.add(BillingPrice(
                period_id=1, status_code=legacy, height_m=h,
                price_eur=Decimal("0.00"), ku_credit_payout_basis="gross",
            ))
        db.session.commit()

    data = {"period_id": "1", "status_code": [canonical], f"vat_{canonical}": "0.00", **_CANOPY}
    data[f"price_{canonical}_1500"] = "0"
    for h in (600, 3000, 3500, 4000, 6000, 7500):
        data[f"price_{canonical}_{h}"] = "nz"

    resp, _ = _post(nz_app, data)
    assert resp.status_code == 302

    with nz_app.app_context():
        rows = [
            r for r in BillingPrice.query.filter_by(period_id=1).all()
            if normalize_status_code(r.status_code) == canonical
        ]
        remaining_heights = sorted(int(r.height_m) for r in rows)
        # Nur 1500 bleibt übrig (als 0,00, kanonisch geschrieben)
        assert remaining_heights == [1500], f"{canonical}: {[(r.status_code, r.height_m) for r in rows]}"
        assert all(r.status_code == canonical for r in rows)
        assert Decimal(str(rows[0].price_eur)) == Decimal("0.00")


def test_service_price_lookup_returns_none_for_nz(nz_app):
    from app import db
    from app.models.billing_config import BillingPricePeriod
    from app.services.billing_service import BillingService

    with nz_app.app_context():
        period = db.session.get(BillingPricePeriod, 1)
        # vorhanden
        assert BillingService.get_price_for_jump(
            period=period, status_code="Gast", height_m=3000
        ) == Decimal("35.00")
        # nicht zulässig (keine Zeile)
        assert BillingService.get_price_for_jump(
            period=period, status_code="Gast", height_m=7500
        ) is None


# ---------------------------------------------------------------------------
# Umkehrrichtung: Status -> zulässige Höhen (/loads/api/height/list)
# ---------------------------------------------------------------------------

def test_height_api_returns_only_priced_heights_for_status(nz_app):
    client = nz_app.test_client()

    gast = client.get("/loads/api/height/list", query_string={
        "status_code": "Gast", "pricing_model_id": 1,
    })
    assert gast.status_code == 200
    assert gast.get_json() == [3000, 6000]

    verein = client.get("/loads/api/height/list", query_string={
        "status_code": "Verein", "pricing_model_id": 1,
    })
    assert verein.get_json() == [3000]


def test_height_api_student_ek1_only_1500(nz_app):
    """Realfall: Schüler Ek 1 hat nur bei 1500 einen Preis -> nur 1500 zulässig."""
    from app import db
    from app.models.billing_config import BillingPrice
    from app.models.status_definition import StatusDefinition

    with nz_app.app_context():
        db.session.add(StatusDefinition(
            code="Schüler Ek 1", label="Schüler Ek 1", sort_order=40,
            vat_rate=0, is_active=True, valid_from=datetime(2026, 1, 1),
        ))
        # Legacy-Schreibweise, kanonisiert zu "Schüler Ek 1"
        db.session.add(BillingPrice(
            period_id=1, status_code="Schueler_Ek1", height_m=1500,
            price_eur=Decimal("0.00"), ku_credit_payout_basis="gross",
        ))
        db.session.commit()

    client = nz_app.test_client()
    resp = client.get("/loads/api/height/list", query_string={
        "status_code": "Schüler Ek 1", "pricing_model_id": 1,
    })
    assert resp.status_code == 200
    assert resp.get_json() == [1500]

    # Auch bei abweichender Schreibweise im Request greift die Normalisierung.
    legacy = client.get("/loads/api/height/list", query_string={
        "status_code": "Schueler_Ek1", "pricing_model_id": 1,
    })
    assert legacy.get_json() == [1500]


def test_height_api_unknown_status_returns_empty(nz_app):
    client = nz_app.test_client()
    resp = client.get("/loads/api/height/list", query_string={
        "status_code": "GibtEsNicht", "pricing_model_id": 1,
    })
    assert resp.status_code == 200
    assert resp.get_json() == []


def test_height_api_without_pricing_model_returns_empty(nz_app):
    client = nz_app.test_client()
    resp = client.get("/loads/api/height/list", query_string={"status_code": "Gast"})
    assert resp.status_code == 200
    assert resp.get_json() == []


def test_height_api_is_period_scoped(nz_app):
    """Erlaubte Höhen stammen immer aus der aktiven Preismatrix (period_id)."""
    from datetime import date

    from app import db
    from app.models.billing_config import BillingPrice, BillingPricePeriod

    with nz_app.app_context():
        period2 = BillingPricePeriod(name="P2", valid_from=date(2026, 6, 1), valid_to=None)
        db.session.add(period2)
        db.session.flush()
        db.session.add(BillingPrice(
            period_id=period2.id, status_code="Gast", height_m=7500,
            price_eur=Decimal("99.00"), ku_credit_payout_basis="gross",
        ))
        db.session.commit()
        period2_id = period2.id

    client = nz_app.test_client()
    p2 = client.get("/loads/api/height/list", query_string={
        "status_code": "Gast", "pricing_model_id": period2_id,
    })
    assert p2.get_json() == [7500]

    p1 = client.get("/loads/api/height/list", query_string={
        "status_code": "Gast", "pricing_model_id": 1,
    })
    assert p1.get_json() == [3000, 6000]


# ---------------------------------------------------------------------------
# Statusliste ohne Person: Schüler-/Lehrer-Status dürfen nicht künstlich
# ausgeblendet werden (Variante "Status zuerst"), NZ-Höhenfilter bleibt aktiv.
# ---------------------------------------------------------------------------

_STUDENT_STATUSES = ("Schüler", "Schüler Ek 1", "Schüler Ek 2", "Schüler GK 6")
_TEACHER_STATUSES = ("Lehrer", "Aff-Lehrer")


def _ensure_status_definitions(app, codes):
    from app import db
    from app.models.status_definition import StatusDefinition

    with app.app_context():
        for code in codes:
            if StatusDefinition.query.filter_by(code=code).first() is None:
                db.session.add(StatusDefinition(
                    code=code, label=code, sort_order=40,
                    vat_rate=0, is_active=True, valid_from=datetime(2026, 1, 1),
                ))
        db.session.commit()


def _add_prices_for_codes(app, codes, heights):
    from app import db
    from app.models.billing_config import BillingPrice

    with app.app_context():
        for code in codes:
            for h in heights:
                exists = BillingPrice.query.filter_by(
                    period_id=1, status_code=code, height_m=h
                ).first()
                if exists is None:
                    db.session.add(BillingPrice(
                        period_id=1, status_code=code, height_m=h,
                        price_eur=Decimal("0.00"), ku_credit_payout_basis="gross",
                    ))
        db.session.commit()


def _status_codes_at(client, *, person_id=None, height_m=None):
    params = {"pricing_model_id": 1}
    if person_id is not None:
        params["person_id"] = person_id
    if height_m is not None:
        params["height_m"] = height_m
    resp = client.get("/loads/api/status/list", query_string=params)
    assert resp.status_code == 200
    return {row["code"] for row in resp.get_json()}


def test_status_list_without_person_includes_student_and_teacher_statuses(nz_app):
    """Leerer Sitz (keine Person): Schüler- und Lehrer-Status müssen wählbar sein."""
    _ensure_status_definitions(nz_app, _STUDENT_STATUSES + _TEACHER_STATUSES)
    client = nz_app.test_client()

    codes = _status_codes_at(client)
    for code in _STUDENT_STATUSES:
        assert code in codes, f"{code} missing without person: {codes}"
    for code in _TEACHER_STATUSES:
        assert code in codes, f"{code} missing without person: {codes}"


def test_status_list_with_student_person_without_course_shows_schueler(nz_app):
    """Schüler-Person ohne Kursrechnung: nur Schüler, keine Kursstatus/Lehrer."""
    from app import db
    from app.models.person import Person

    _ensure_status_definitions(nz_app, _STUDENT_STATUSES + _TEACHER_STATUSES)
    with nz_app.app_context():
        person = Person(
            first_name="Schueler", last_name="Testperson", phone="999",
            weight_kg=80, is_student=True,
        )
        db.session.add(person)
        db.session.commit()
        person_id = person.id

    client = nz_app.test_client()
    codes = _status_codes_at(client, person_id=person_id)
    assert "Schüler" in codes
    for code in _STUDENT_STATUSES:
        if code == "Schüler":
            continue
        assert code not in codes, f"{code} unexpectedly offered: {codes}"
    assert "Lehrer" not in codes


def test_status_list_at_600_excludes_nz_student_statuses(nz_app):
    """Bewusst 600 m: Schülerstatus ohne 600-Preis (NZ) dürfen nicht erscheinen."""
    _ensure_status_definitions(nz_app, _STUDENT_STATUSES + _TEACHER_STATUSES)
    # Schülerstatus nur bei 1500 bepreist -> bei 600 NZ.
    _add_prices_for_codes(nz_app, _STUDENT_STATUSES, heights=(1500,))

    client = nz_app.test_client()
    codes = _status_codes_at(client, height_m=600)
    for code in _STUDENT_STATUSES:
        assert code not in codes, f"{code} must be NZ at 600 m: {codes}"


def test_status_list_at_1500_includes_priced_student_statuses(nz_app):
    """Höhe 1500 m: bepreiste Schülerstatus bleiben sichtbar (auch ohne Person)."""
    _ensure_status_definitions(nz_app, _STUDENT_STATUSES + _TEACHER_STATUSES)
    _add_prices_for_codes(nz_app, _STUDENT_STATUSES, heights=(1500,))

    client = nz_app.test_client()
    codes = _status_codes_at(client, height_m=1500)
    for code in _STUDENT_STATUSES:
        assert code in codes, f"{code} should be allowed at 1500 m: {codes}"



