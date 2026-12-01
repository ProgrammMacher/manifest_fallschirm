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
    from app.models.status_definition import StatusDefinition

    aliases = ("AFF-LEHRER", "SCHUELER-AFF-1", "SCHUELER-AFF-2")
    with app.app_context():
        StatusDefinition.query.filter(StatusDefinition.code.in_(aliases)).delete(
            synchronize_session=False
        )
        db.session.add_all(
            [
                StatusDefinition(code="AFF-LEHRER", label="Legacy AFF teacher"),
                StatusDefinition(code="SCHUELER-AFF-1", label="Legacy AFF student 1"),
                StatusDefinition(code="SCHUELER-AFF-2", label="Legacy AFF student 2"),
            ]
        )
        db.session.commit()

    teacher_statuses = client.get(
        "/loads/api/status/list?slot=teacher"
    ).get_json()
    student_statuses = client.get(
        "/loads/api/status/list?slot=student"
    ).get_json()

    assert {
        (status["code"], status["label"])
        for status in teacher_statuses
        if status["code"] == "Aff-Lehrer"
    } == {("Aff-Lehrer", "Aff-Lehrer")}
    assert {
        (status["code"], status["label"])
        for status in student_statuses
        if status["code"] in {"Schueler-Aff-1", "Schueler-Aff-2"}
    } == {
        ("Schueler-Aff-1", "Schueler-Aff-1"),
        ("Schueler-Aff-2", "Schueler-Aff-2"),
    }
