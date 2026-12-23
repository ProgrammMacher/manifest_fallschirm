import pytest


@pytest.fixture()
def app(tmp_path, monkeypatch):
    runtime_home = tmp_path / "runtime"
    runtime_home.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(runtime_home))
    monkeypatch.delenv("MANIFEST_DB_PATH", raising=False)
    monkeypatch.setenv("MANIFEST_ENV", "dev")

    from app import create_app

    app = create_app()
    app.config.update(TESTING=True)
    return app


@pytest.fixture()
def client(app):
    return app.test_client()


def test_status_list_serializes_aff_statuses_with_official_codes_and_labels(app, client):
    from app import db
    from app.models.person import Person
    from app.models.status_definition import StatusDefinition

    aliases = ("AFF-LEHRER", "SCHUELER-AFF-1", "SCHUELER-AFF-2")
    with app.app_context():
        StatusDefinition.query.filter(StatusDefinition.code.in_(aliases)).delete(
            synchronize_session=False
        )
        person = Person(
            first_name="AFF",
            last_name="Schüler",
            phone="123",
            weight_kg=80,
            is_aff_student=True,
        )
        db.session.add(person)
        db.session.add_all(
            [
                StatusDefinition(code="AFF-LEHRER", label="Legacy AFF teacher"),
                StatusDefinition(code="SCHUELER-AFF-1", label="Legacy AFF student 1"),
                StatusDefinition(code="SCHUELER-AFF-2", label="Legacy AFF student 2"),
                StatusDefinition(code="TD-Vereins-Schirm", label="Retired TD"),
                StatusDefinition(code="Td-Vereins-Schirm", label="Retired TD alias"),
            ]
        )
        db.session.commit()
        person_id = person.id

    teacher_statuses = client.get(
        "/loads/api/status/list?slot=teacher"
    ).get_json()
    student_statuses = client.get(
        f"/loads/api/status/list?slot=student&person_id={person_id}"
    ).get_json()

    aff_teachers = [
        status for status in teacher_statuses if status["code"] == "Aff-Lehrer"
    ]
    assert len(aff_teachers) == 1
    assert (aff_teachers[0]["code"], aff_teachers[0]["label"]) == (
        "Aff-Lehrer",
        "AFF-Lehrer",
    )

    expected_labels = {
        "Schueler-Aff-1": "Schüler-AFF-1",
        "Schueler-Aff-2": "Schüler-AFF-2",
    }
    for code, label in expected_labels.items():
        rows = [status for status in student_statuses if status["code"] == code]
        assert len(rows) == 1
        assert (rows[0]["code"], rows[0]["label"]) == (code, label)

    all_statuses = client.get("/loads/api/status/list").get_json()
    all_codes = {status["code"] for status in all_statuses}
    assert set(aliases).isdisjoint(all_codes)
    assert "TD" in all_codes
    assert "TD-Vereins-Schirm" not in all_codes
    assert "Td-Vereins-Schirm" not in all_codes


def test_height_list_hides_retired_status_but_keeps_td(app, client):
    from app import db
    from app.models.billing_config import BillingPrice, BillingPricePeriod

    with app.app_context():
        period = BillingPricePeriod.query.first()
        assert period is not None
        if not BillingPrice.query.filter_by(
            period_id=period.id, status_code="TD", height_m=6000
        ).first():
            db.session.add(BillingPrice(
                period_id=period.id,
                status_code="TD",
                height_m=6000,
                price_eur=-75,
                ku_credit_payout_basis="gross",
            ))
        db.session.add(BillingPrice(
            period_id=period.id,
            status_code="Td-Vereins-Schirm",
            height_m=6000,
            price_eur=-50,
            ku_credit_payout_basis="gross",
        ))
        db.session.commit()
        period_id = period.id

    for code in ("TD-Vereins-Schirm", "Td-Vereins-Schirm"):
        response = client.get(
            f"/loads/api/height/list?status_code={code}&pricing_model_id={period_id}"
        )
        assert response.status_code == 200
        assert response.get_json() == []

    response = client.get(
        f"/loads/api/height/list?status_code=TD&pricing_model_id={period_id}"
    )
    assert response.status_code == 200
    assert 6000 in response.get_json()
