from __future__ import annotations

from datetime import date
from decimal import Decimal

import pytest


@pytest.fixture()
def app(tmp_path, monkeypatch):
    runtime = tmp_path / "runtime"
    runtime.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(runtime / "manifest_test.db"))
    monkeypatch.setenv("MANIFEST_SECRETS_PATH", str(runtime / "secrets" / "auth_config.json"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")

    from app import create_app, db

    app = create_app()
    app.config.update(TESTING=True)
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)
        db.drop_all()
        db.create_all()
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


def _period(name: str, **kwargs):
    from app import db
    from app.models.billing_config import BillingPricePeriod

    period = BillingPricePeriod(
        name=name,
        valid_from=kwargs.pop("valid_from", date(2026, 1, 1)),
        valid_to=kwargs.pop("valid_to", None),
        **kwargs,
    )
    db.session.add(period)
    db.session.flush()
    return period


def _price(period, code: str, height: int, amount: str, basis: str = "gross"):
    from app import db
    from app.models.billing_config import BillingPrice

    row = BillingPrice(
        period_id=period.id,
        status_code=code,
        height_m=height,
        price_eur=Decimal(amount),
        ku_credit_payout_basis=basis,
    )
    db.session.add(row)
    return row


def _admin_client(app):
    client = app.test_client()
    with client.session_transaction() as session:
        session["is_admin"] = True
    return client


def _post_status(client, code: str, label: str | None = None):
    if label is None:
        from app.helpers.status_code import status_display_label
        central_label = status_display_label(code)
        label = central_label if central_label != code else "Testbezeichnung"
    response = client.post(
        "/settings/status/new",
        data={"code": code, "label": label, "sort_order": "100"},
        follow_redirects=False,
    )
    with client.session_transaction() as session:
        messages = session.pop("_flashes", [])
    return response, messages


def test_neutral_seed_uses_canonical_codes_without_price_duplicates(app):
    from app.models.billing_config import BillingPrice
    from app.models.status_definition import StatusDefinition
    from app.services.neutral_install_seed import seed_neutral_installation
    from app.helpers.status_code import normalize_status_code

    with app.app_context():
        assert seed_neutral_installation() is True
        statuses = StatusDefinition.query.all()
        prices = BillingPrice.query.all()

        assert len(prices) == 123
        assert all(normalize_status_code(row.code) == row.code for row in statuses)
        assert all(normalize_status_code(row.status_code) == row.status_code for row in prices)
        keys = [(row.status_code, row.height_m) for row in prices]
        assert len(keys) == len(set(keys))

        for code in ("Schüler Ek 1", "Schüler Ek 2", "Schüler GK 6"):
            rows = [row for row in prices if row.status_code == code]
            assert len(rows) == 5
            assert {row.height_m for row in rows} == {600, 1500, 3000, 3500, 4000}
            assert all(Decimal(str(row.price_eur)) == Decimal("0.00") for row in rows)
            assert all(row.ku_credit_payout_basis == "gross" for row in rows)

        vats = {row.code: Decimal(str(row.vat_rate)) for row in statuses}
        assert vats["Aff-Lehrer"] == Decimal("19.00")
        assert vats["Schueler-Aff-1"] == Decimal("19.00")
        assert vats["Schueler-Aff-2"] == Decimal("19.00")
        labels = {row.code: row.label for row in statuses}
        assert labels["Aff-Lehrer"] == "AFF-Lehrer"
        assert labels["Schueler-Aff-1"] == "Schüler-AFF-1"
        assert labels["Schueler-Aff-2"] == "Schüler-AFF-2"

        by_key = {(row.status_code, row.height_m): row for row in prices}
        assert Decimal(str(by_key[("Aff-Lehrer", 3000)].price_eur)) == Decimal("-53.55")
        assert by_key[("Aff-Lehrer", 3000)].ku_credit_payout_basis == "net"
        assert Decimal(str(by_key[("TD", 3000)].price_eur)) == Decimal("-89.25")
        assert by_key[("TD", 3000)].ku_credit_payout_basis == "net"
        assert Decimal(str(by_key[("Gast", 3500)].price_eur)) == Decimal("37.00")

        technical = next(row for row in statuses if row.code == "Miete Tandemmaster")
        assert technical.label == "Miete Fallschirm Tandemmaster"
        assert vats["Miete Tandemmaster"] == Decimal("19.00")
        assert all(row.code not in {"TD-Vereins-Schirm", "Td-Vereins-Schirm"} for row in statuses)
        assert all(row.status_code not in {"TD-Vereins-Schirm", "Td-Vereins-Schirm"} for row in prices)


def test_neutral_seed_aborts_on_legacy_status_without_creating_duplicate(app):
    from app import db
    from app.models.status_definition import StatusDefinition
    from app.services.neutral_install_seed import seed_neutral_installation

    with app.app_context():
        db.session.add(StatusDefinition(
            id=999,
            code="AFF-LEHRER",
            label="Bestehende Legacy-Definition",
        ))
        db.session.commit()

        with pytest.raises(ValueError, match="kein offizieller Sprungstatus"):
            seed_neutral_installation()

        rows = StatusDefinition.query.all()
        assert len(rows) == 1
        assert rows[0].id == 999
        assert rows[0].code == "AFF-LEHRER"


def test_price_seed_service_uses_official_codes_without_duplicates(app):
    from app.models.billing_config import BillingPrice, BillingPricePeriod
    from app.services.price_seed_service import PriceSeedService
    from app.helpers.status_code import OFFICIAL_STATUS_CODES, normalize_status_code

    with app.app_context():
        result = PriceSeedService.seed_prices_for_period(
            period_name="Direct seed",
            valid_from=date(2026, 1, 1),
        )
        period = BillingPricePeriod.query.filter_by(name="Direct seed").one()
        rows = BillingPrice.query.filter_by(period_id=period.id).all()

        assert result["prices_created"] == len(rows)
        assert rows
        assert {row.status_code for row in rows} <= set(OFFICIAL_STATUS_CODES)
        assert all(normalize_status_code(row.status_code) == row.status_code for row in rows)
        keys = [(row.status_code, row.height_m) for row in rows]
        assert len(keys) == len(set(keys))

        by_key = {(row.status_code, row.height_m): row for row in rows}
        assert Decimal(str(by_key[("Verein", 600)].price_eur)) == Decimal("14")
        assert Decimal(str(by_key[("TD", 1500)].price_eur)) == Decimal("-75")
        assert Decimal(str(by_key[("Schüler Ek 1", 600)].price_eur)) == Decimal("0")
        assert Decimal(str(by_key[("Mitflieger", 7500)].price_eur)) == Decimal("100")

        second = PriceSeedService.seed_prices_for_period(
            period_name="Direct seed",
            valid_from=date(2026, 1, 1),
        )
        assert second["prices_created"] == 0
        assert BillingPrice.query.filter_by(period_id=period.id).count() == len(rows)


def test_clone_preserves_official_prices_and_basis(app):
    from app import db
    from app.models.billing_config import BillingPrice
    from app.services.price_seed_service import PriceSeedService

    with app.app_context():
        source = _period("Clone source")
        target = _period("Clone target")
        _price(source, "Schüler Ek 1", 1500, "0.00")
        _price(source, "Aff-Lehrer", 3000, "-53.55", "net")
        _price(source, "Orga", 0, "0.00")
        db.session.commit()
        source_id, target_id = source.id, target.id

        result = PriceSeedService.clone_prices(
            source_period_id=source_id,
            target_period_id=target_id,
        )

        assert result == {"created": 3, "updated": 0}
        rows = BillingPrice.query.filter_by(period_id=target_id).all()
        assert len(rows) == 3
        by_key = {(row.status_code, row.height_m): row for row in rows}
        assert len(by_key) == 3
        assert Decimal(str(by_key[("Schüler Ek 1", 1500)].price_eur)) == Decimal("0.00")
        assert by_key[("Schüler Ek 1", 1500)].ku_credit_payout_basis == "gross"
        assert Decimal(str(by_key[("Aff-Lehrer", 3000)].price_eur)) == Decimal("-53.55")
        assert by_key[("Aff-Lehrer", 3000)].ku_credit_payout_basis == "net"
        assert ("Orga", 0) in by_key

        assert PriceSeedService.clone_prices(
            source_period_id=source_id,
            target_period_id=target_id,
        ) == {"created": 0, "updated": 0}
        assert BillingPrice.query.filter_by(period_id=target_id).count() == 3


def test_clone_overwrites_only_with_explicit_overwrite(app):
    from app import db
    from app.models.billing_config import BillingPrice
    from app.services.price_seed_service import PriceSeedService

    with app.app_context():
        source = _period("Overwrite source")
        target = _period("Overwrite target")
        _price(source, "Gast", 3000, "35.00", "net")
        _price(target, "Gast", 3000, "99.00", "gross")
        db.session.commit()
        source_id, target_id = source.id, target.id

        assert PriceSeedService.clone_prices(
            source_period_id=source_id,
            target_period_id=target_id,
            overwrite=False,
        ) == {"created": 0, "updated": 0}
        row = BillingPrice.query.filter_by(period_id=target_id).one()
        assert Decimal(str(row.price_eur)) == Decimal("99.00")
        assert row.ku_credit_payout_basis == "gross"

        assert PriceSeedService.clone_prices(
            source_period_id=source_id,
            target_period_id=target_id,
            overwrite=True,
        ) == {"created": 0, "updated": 1}
        row = BillingPrice.query.filter_by(period_id=target_id).one()
        assert row.status_code == "Gast"
        assert Decimal(str(row.price_eur)) == Decimal("35.00")
        assert row.ku_credit_payout_basis == "net"


@pytest.mark.parametrize(
    ("second_amount", "second_basis"),
    [("36.00", "gross"), ("35.00", "net")],
)
def test_group_price_rows_rejects_official_duplicates(
    second_amount, second_basis
):
    from types import SimpleNamespace
    from app.services.price_seed_service import _group_price_rows
    from app.services.pricing_service import PricingConfigurationError

    rows = [
        SimpleNamespace(
            id=1, status_code="Gast", height_m=3000,
            price_eur=Decimal("35.00"), ku_credit_payout_basis="gross",
        ),
        SimpleNamespace(
            id=2, status_code="Gast", height_m=3000,
            price_eur=Decimal(second_amount), ku_credit_payout_basis=second_basis,
        ),
    ]
    with pytest.raises(PricingConfigurationError, match="mehrfach vorhanden"):
        _group_price_rows(rows, role="Quelle")


def test_group_price_rows_rejects_identical_target_duplicates():
    from types import SimpleNamespace
    from app.services.price_seed_service import _group_price_rows
    from app.services.pricing_service import PricingConfigurationError

    rows = [
        SimpleNamespace(
            id=row_id, status_code="Gast", height_m=3000,
            price_eur=Decimal("35.00"), ku_credit_payout_basis="gross",
        )
        for row_id in (1, 2)
    ]
    with pytest.raises(PricingConfigurationError, match="mehrfach vorhanden"):
        _group_price_rows(rows, role="Ziel")


def test_matrix_copy_preserves_official_values(app):
    from app import db
    from app.models.billing_config import (
        BillingOrgaConfig,
        BillingOrgaRule,
        BillingPrice,
        BillingPricePeriod,
    )
    from app.models.course import Course, CoursePrice
    from app.models.pricing_special_status import PricingSpecialStatus, PricingSpecialStatusPrice

    with app.app_context():
        source = _period(
            "Matrix source",
            membership_fee_normal=Decimal("20.00"),
            membership_fee_reduced=Decimal("10.00"),
            orga_fee_eur=Decimal("12.00"),
            orga_fee_mode="day",
            orga_fee_vat_strategy="max_status",
        )
        _price(source, "Schüler Ek 1", 1500, "0.00")
        _price(source, "Aff-Lehrer", 3000, "-53.55", "net")
        _price(source, "Orga", 0, "0.00")
        db.session.add_all([
            BillingOrgaRule(period_id=source.id, status_code="Schüler Ek 1", apply_orga=False),
            BillingOrgaRule(period_id=source.id, status_code="Aff-Lehrer", apply_orga=True),
        ])
        course = Course(
            code="course_gk",
            name="Grundkurs 6",
            jumps=6,
            student_status="Schüler GK 6",
            is_active=True,
            sort_order=40,
        )
        special = PricingSpecialStatus(name="Ju-52", is_active=True)
        db.session.add_all([course, special])
        db.session.flush()
        db.session.add_all([
            CoursePrice(
                period_id=source.id,
                course_id=course.id,
                price_eur=Decimal("600.00"),
                vat_rate=Decimal("7.00"),
            ),
            PricingSpecialStatusPrice(
                period_id=source.id,
                special_status_id=special.id,
                height_m=3000,
                price_eur=Decimal("123.45"),
            ),
        ])
        db.session.commit()
        source_id, course_id, special_id = source.id, course.id, special.id
        db.session.remove()

        response = _admin_client(app).post(
            "/pricing/copy-from-matrix",
            data={
                "source_period_id": str(source_id),
                "name": "Matrix copy",
                "valid_from": "2027-01-01",
            },
            follow_redirects=False,
        )
        assert response.status_code == 302

        copied = BillingPricePeriod.query.filter_by(name="Matrix copy").first()
        assert copied is not None, response.headers.get("Location")
        assert copied.membership_fee_normal == Decimal("20.00")
        assert copied.membership_fee_reduced == Decimal("10.00")
        assert copied.orga_fee_eur == Decimal("12.00")
        assert copied.orga_fee_mode == "day"
        assert copied.orga_fee_vat_strategy == "max_status"
        assert copied.is_homebase_default is False

        prices = BillingPrice.query.filter_by(period_id=copied.id).all()
        assert len(prices) == 3
        by_key = {(row.status_code, row.height_m): row for row in prices}
        assert len(by_key) == 3
        assert Decimal(str(by_key[("Schüler Ek 1", 1500)].price_eur)) == Decimal("0.00")
        assert Decimal(str(by_key[("Aff-Lehrer", 3000)].price_eur)) == Decimal("-53.55")
        assert by_key[("Aff-Lehrer", 3000)].ku_credit_payout_basis == "net"
        assert ("Orga", 0) in by_key

        rules = BillingOrgaRule.query.filter_by(period_id=copied.id).all()
        assert len(rules) == 2
        assert {row.status_code: row.apply_orga for row in rules} == {
            "Schüler Ek 1": False,
            "Aff-Lehrer": True,
        }

        course_price = CoursePrice.query.filter_by(period_id=copied.id).one()
        assert course_price.course_id == course_id
        assert course_price.price_eur == Decimal("600.00")
        assert course_price.vat_rate == Decimal("7.00")

        special_price = PricingSpecialStatusPrice.query.filter_by(period_id=copied.id).one()
        assert special_price.special_status_id == special_id
        assert special_price.height_m == 3000
        assert special_price.price_eur == Decimal("123.45")

        orga_config = BillingOrgaConfig.query.filter_by(period_id=copied.id).one()
        assert orga_config.orga_fee_eur == Decimal("12.00")
        assert orga_config.orga_fee_mode == "day"
        assert orga_config.orga_fee_vat_strategy == "max_status"

        assert BillingPrice.query.filter_by(period_id=source_id).count() == 3


def _matrix_snapshot():
    from app.models.billing_config import (
        BillingOrgaConfig,
        BillingOrgaRule,
        BillingPrice,
        BillingPricePeriod,
    )
    from app.models.course import CoursePrice
    from app.models.pricing_special_status import PricingSpecialStatusPrice

    return {
        "periods": [
            (row.id, row.name, row.valid_from, row.valid_to, row.orga_fee_eur,
             row.orga_fee_mode, row.orga_fee_vat_strategy)
            for row in BillingPricePeriod.query.order_by(BillingPricePeriod.id).all()
        ],
        "prices": [
            (row.id, row.period_id, row.status_code, row.height_m,
             row.price_eur, row.ku_credit_payout_basis)
            for row in BillingPrice.query.order_by(BillingPrice.id).all()
        ],
        "rules": [
            (row.id, row.period_id, row.status_code, row.apply_orga)
            for row in BillingOrgaRule.query.order_by(BillingOrgaRule.id).all()
        ],
        "orga_configs": [
            (row.id, row.period_id, row.orga_fee_eur,
             row.orga_fee_mode, row.orga_fee_vat_strategy)
            for row in BillingOrgaConfig.query.order_by(BillingOrgaConfig.id).all()
        ],
        "course_prices": [
            (row.id, row.period_id, row.course_id, row.price_eur, row.vat_rate)
            for row in CoursePrice.query.order_by(CoursePrice.id).all()
        ],
        "special_prices": [
            (row.id, row.period_id, row.special_status_id, row.height_m, row.price_eur)
            for row in PricingSpecialStatusPrice.query.order_by(PricingSpecialStatusPrice.id).all()
        ],
    }


@pytest.mark.parametrize("conflict_kind", ["price", "basis", "orga"])
def test_matrix_copy_rejects_noncanonical_input_atomically(app, conflict_kind):
    from app import db
    from app.models.billing_config import BillingOrgaRule, BillingPricePeriod
    from app.models.course import Course, CoursePrice
    from app.models.pricing_special_status import PricingSpecialStatus, PricingSpecialStatusPrice

    with app.app_context():
        source = _period(f"Atomic {conflict_kind}")
        if conflict_kind == "price":
            _price(source, "GAST", 3000, "35.00", "gross")
            _price(source, "Gast", 3000, "36.00", "gross")
        elif conflict_kind == "basis":
            _price(source, "GAST", 3000, "35.00", "gross")
            _price(source, "Gast", 3000, "35.00", "net")
        else:
            _price(source, "Gast", 3000, "35.00", "gross")
            db.session.add_all([
                BillingOrgaRule(period_id=source.id, status_code="GAST", apply_orga=True),
                BillingOrgaRule(period_id=source.id, status_code="Gast", apply_orga=False),
            ])

        course = Course(
            code="course_ek2",
            name="Einweisungskurs 2",
            jumps=2,
            student_status="Schüler Ek 2",
            is_active=True,
            sort_order=20,
        )
        special = PricingSpecialStatus(name="DC-3", is_active=True)
        db.session.add_all([course, special])
        db.session.flush()
        db.session.add_all([
            CoursePrice(
                period_id=source.id,
                course_id=course.id,
                price_eur=Decimal("290.00"),
                vat_rate=Decimal("7.00"),
            ),
            PricingSpecialStatusPrice(
                period_id=source.id,
                special_status_id=special.id,
                height_m=3000,
                price_eur=Decimal("99.00"),
            ),
        ])
        db.session.commit()
        source_id = source.id
        before = _matrix_snapshot()
        db.session.remove()

        client = _admin_client(app)
        response = client.post(
            "/pricing/copy-from-matrix",
            data={
                "source_period_id": str(source_id),
                "name": f"Atomic copy {conflict_kind}",
                "valid_from": "2027-01-01",
            },
            follow_redirects=False,
        )
        with client.session_transaction() as session:
            messages = session.pop("_flashes", [])

        assert response.status_code == 302
        assert any("kein offizieller Sprungstatus" in message for _category, message in messages), (
            response.headers.get("Location"),
            messages,
        )
        db.session.remove()
        assert _matrix_snapshot() == before
        assert BillingPricePeriod.query.filter_by(
            name=f"Atomic copy {conflict_kind}"
        ).count() == 0


@pytest.mark.parametrize("second_apply", [True, False])
def test_group_orga_rules_rejects_official_duplicates(second_apply):
    from types import SimpleNamespace
    from app.routes.pricing import _group_orga_rules_for_copy
    from app.services.pricing_service import PricingConfigurationError

    rows = [
        SimpleNamespace(status_code="Gast", apply_orga=True),
        SimpleNamespace(status_code="Gast", apply_orga=second_apply),
    ]
    with pytest.raises(PricingConfigurationError, match="mehrfach vorhanden"):
        _group_orga_rules_for_copy(rows)


def test_active_status_definitions_reject_legacy_codes(app):
    from app import db
    from app.models.status_definition import StatusDefinition
    from app.services.pricing_service import (
        PricingConfigurationError,
        _active_status_defs_canonical,
    )

    with app.app_context():
        db.session.add(StatusDefinition(code="AFF-LEHRER", label="Legacy"))
        db.session.commit()
        with pytest.raises(PricingConfigurationError, match="Nichtkanonische Statusdefinition"):
            _active_status_defs_canonical()


def test_new_status_accepts_official_code_once_and_rejects_alias_and_duplicate(app):
    from app import db
    from app.models.status_definition import StatusDefinition

    client = app.test_client()
    response, messages = _post_status(client, "Aff-Lehrer")
    assert response.status_code == 302
    assert any(category == "success" for category, _message in messages)
    with app.app_context():
        assert StatusDefinition.query.filter_by(code="Aff-Lehrer").count() == 1

    response, messages = _post_status(client, "AFF-LEHRER")
    assert response.status_code == 302
    assert any("kein offizieller Sprungstatus" in message for _category, message in messages)
    with app.app_context():
        db.session.remove()
        assert StatusDefinition.query.count() == 1

    response, messages = _post_status(client, "Aff-Lehrer")
    assert response.status_code == 302
    assert any("bereits vorhanden" in message for _category, message in messages)
    with app.app_context():
        db.session.remove()
        assert StatusDefinition.query.count() == 1


def test_edit_status_cannot_reactivate_legacy_code(app):
    from app import db
    from app.models.status_definition import StatusDefinition

    with app.app_context():
        legacy = StatusDefinition(code="AFF-LEHRER", label="Legacy", is_active=True)
        db.session.add(legacy)
        db.session.commit()
        legacy_id = legacy.id

    client = app.test_client()
    response = client.post(
        f"/settings/status/edit/{legacy_id}",
        data={"reason": "Reaktivierung"},
        follow_redirects=False,
    )
    with client.session_transaction() as session:
        messages = session.pop("_flashes", [])
    assert response.status_code == 302
    assert any("darf nicht reaktiviert werden" in message for _category, message in messages)

    with app.app_context():
        db.session.remove()
        assert StatusDefinition.query.count() == 1
        assert db.session.get(StatusDefinition, legacy_id).is_active is True


def test_new_status_rejects_noncentral_aff_label(app):
    from app import db
    from app.models.status_definition import StatusDefinition

    response, messages = _post_status(
        app.test_client(), "Aff-Lehrer", label="Aff-Lehrer"
    )
    assert response.status_code == 302
    assert any("offizielle Label 'AFF-Lehrer'" in message for _category, message in messages)
    with app.app_context():
        db.session.remove()
        assert StatusDefinition.query.count() == 0


def test_edit_status_rejects_noncentral_aff_label(app):
    from app import db
    from app.models.status_definition import StatusDefinition

    with app.app_context():
        status = StatusDefinition(
            code="Aff-Lehrer", label="AFF-Lehrer", is_active=True
        )
        db.session.add(status)
        db.session.commit()
        status_id = status.id

    client = app.test_client()
    response = client.post(
        f"/settings/status/edit/{status_id}",
        data={"reason": "Labeländerung", "label": "Aff-Lehrer"},
        follow_redirects=False,
    )
    with client.session_transaction() as session:
        messages = session.pop("_flashes", [])
    assert response.status_code == 302
    assert any("offizielle Label 'AFF-Lehrer'" in message for _category, message in messages)
    with app.app_context():
        db.session.remove()
        assert StatusDefinition.query.count() == 1
        assert db.session.get(StatusDefinition, status_id).label == "AFF-Lehrer"


@pytest.mark.parametrize("code", ["GibtEsNicht", "alter-status", "course_ek1"])
def test_new_status_rejects_unknown_normal_codes(app, code):
    from app import db
    from app.models.status_definition import StatusDefinition

    response, messages = _post_status(app.test_client(), code)
    assert response.status_code == 302
    assert any("kein offizieller Sprungstatus" in message for _category, message in messages)
    with app.app_context():
        db.session.remove()
        assert StatusDefinition.query.count() == 0


def test_new_status_rejects_alias_of_existing_canonical_status(app):
    from app import db
    from app.models.status_definition import StatusDefinition

    with app.app_context():
        db.session.add(StatusDefinition(code="Schüler Ek 1", label="Bestehend"))
        db.session.commit()

    response, messages = _post_status(app.test_client(), "SCHUELER_EK1")
    assert response.status_code == 302
    assert any("kein offizieller Sprungstatus" in message for _category, message in messages)
    with app.app_context():
        db.session.remove()
        assert StatusDefinition.query.count() == 1
        assert StatusDefinition.query.one().code == "Schüler Ek 1"


@pytest.mark.parametrize("code", ["Orga", "Miete Verein"])
def test_new_status_keeps_existing_technical_status_path(app, code):
    from app import db
    from app.models.status_definition import StatusDefinition

    response, messages = _post_status(app.test_client(), code)
    assert response.status_code == 302
    assert any(category == "success" for category, _message in messages)
    with app.app_context():
        db.session.remove()
        assert StatusDefinition.query.filter_by(code=code).count() == 1


@pytest.mark.parametrize("code", ["TD-Vereins-Schirm", "Td-Vereins-Schirm"])
def test_new_status_rejects_retired_codes(app, code):
    from app.models.status_definition import StatusDefinition

    response, messages = _post_status(app.test_client(), code)
    assert response.status_code == 302
    assert any("kein offizieller Sprungstatus" in message for _category, message in messages)
    with app.app_context():
        assert StatusDefinition.query.count() == 0


def _make_load_entry(app, code: str):
    from app import db
    from app.models.aircraft import Aircraft
    from app.models.flugplatz import Flugplatz
    from app.models.load import Load
    from app.models.load_entry import LoadEntry
    from app.models.person import Person

    with app.app_context():
        field = Flugplatz(name="Status Test", color="#123456", active=True)
        aircraft = Aircraft(
            type="Test", registration="D-STATUS", seats=4,
            default_height=3000, active=True,
        )
        person = Person(
            first_name="Status", last_name="Test", phone="123", weight_kg=80,
            is_tandemmaster=True, is_aff_teacher=True, is_aff_student=True,
        )
        db.session.add_all([field, aircraft, person])
        db.session.flush()
        load = Load(
            load_number=1, status="open", height_m=3000,
            airfield_id=field.id, aircraft_id=aircraft.id,
        )
        db.session.add(load)
        db.session.commit()
        return LoadEntry(
            load_id=load.id, person_id=person.id, seat=1,
            status_code=code, height_m=3000,
        )


@pytest.mark.parametrize(
    "code",
    ["TD-Vereins-Schirm", "Td-Vereins-Schirm", "AFF-LEHRER", "SCHUELER-AFF-1"],
)
def test_load_entry_orm_rejects_retired_and_legacy_aff(app, code):
    from app import db
    from app.models.load_entry import LoadEntry

    entry = _make_load_entry(app, code)
    with app.app_context():
        db.session.add(entry)
        with pytest.raises(ValueError):
            db.session.flush()
        db.session.rollback()
        assert LoadEntry.query.count() == 0


@pytest.mark.parametrize("code", ["TD", "Aff-Lehrer", "Schueler-Aff-1", "Schueler-Aff-2"])
def test_load_entry_orm_keeps_official_td_and_aff_codes(app, code):
    from app import db

    entry = _make_load_entry(app, code)
    with app.app_context():
        db.session.add(entry)
        db.session.commit()
        assert entry.id is not None
        assert entry.status_code == code


@pytest.mark.parametrize(
    ("code", "expected_message"),
    [
        ("TD-Vereins-Schirm", "kein offizieller Sprungstatus"),
        ("Td-Vereins-Schirm", "kein offizieller Sprungstatus"),
        ("AFF-LEHRER", "kein offizieller Sprungstatus"),
        ("SCHUELER-AFF-1", "kein offizieller Sprungstatus"),
    ],
)
def test_clone_rejects_retired_and_legacy_aff_without_target_writes(
    app, code, expected_message
):
    from app import db
    from app.models.billing_config import BillingPrice
    from app.services.price_seed_service import PriceSeedService
    from app.services.pricing_service import PricingConfigurationError

    with app.app_context():
        source = _period(f"Rejected clone source {code}")
        target = _period(f"Rejected clone target {code}")
        _price(source, code, 3000, "1.00")
        db.session.commit()
        source_id, target_id = source.id, target.id

        with pytest.raises(PricingConfigurationError) as exc_info:
            PriceSeedService.clone_prices(
                source_period_id=source_id,
                target_period_id=target_id,
            )

        assert expected_message in str(exc_info.value)
        assert BillingPrice.query.filter_by(period_id=target_id).count() == 0
        source_row = BillingPrice.query.filter_by(period_id=source_id).one()
        assert source_row.status_code == code
        assert Decimal(str(source_row.price_eur)) == Decimal("1.00")


@pytest.mark.parametrize(
    ("code", "expected_message"),
    [
        ("TD-Vereins-Schirm", "kein offizieller Sprungstatus"),
        ("Td-Vereins-Schirm", "kein offizieller Sprungstatus"),
        ("AFF-LEHRER", "kein offizieller Sprungstatus"),
        ("SCHUELER-AFF-1", "kein offizieller Sprungstatus"),
    ],
)
def test_matrix_copy_rejects_retired_and_legacy_aff_atomically(
    app, code, expected_message
):
    from app import db
    from app.models.billing_config import BillingPricePeriod

    with app.app_context():
        source = _period(f"Rejected matrix source {code}")
        _price(source, code, 3000, "1.00")
        db.session.commit()
        source_id = source.id
        before = _matrix_snapshot()
        db.session.remove()

        client = _admin_client(app)
        response = client.post(
            "/pricing/copy-from-matrix",
            data={
                "source_period_id": str(source_id),
                "name": f"Rejected matrix copy {code}",
                "valid_from": "2027-01-01",
            },
            follow_redirects=False,
        )
        with client.session_transaction() as session:
            messages = session.pop("_flashes", [])

        assert response.status_code == 302
        assert any(expected_message in message for _category, message in messages)
        db.session.remove()
        assert _matrix_snapshot() == before
        assert BillingPricePeriod.query.filter_by(
            name=f"Rejected matrix copy {code}"
        ).count() == 0


def test_matrix_copy_rejects_retired_orga_rule_atomically(app):
    from app import db
    from app.models.billing_config import BillingOrgaRule, BillingPricePeriod

    with app.app_context():
        source = _period("Rejected retired orga source")
        _price(source, "Gast", 3000, "35.00")
        db.session.add(BillingOrgaRule(
            period_id=source.id,
            status_code="Td-Vereins-Schirm",
            apply_orga=False,
        ))
        db.session.commit()
        source_id = source.id
        before = _matrix_snapshot()
        db.session.remove()

        client = _admin_client(app)
        response = client.post(
            "/pricing/copy-from-matrix",
            data={
                "source_period_id": str(source_id),
                "name": "Rejected retired orga copy",
                "valid_from": "2027-01-01",
            },
            follow_redirects=False,
        )
        with client.session_transaction() as session:
            messages = session.pop("_flashes", [])

        assert response.status_code == 302
        assert any("kein offizieller Sprungstatus" in message for _category, message in messages)
        db.session.remove()
        assert _matrix_snapshot() == before
        assert BillingPricePeriod.query.filter_by(
            name="Rejected retired orga copy"
        ).count() == 0
