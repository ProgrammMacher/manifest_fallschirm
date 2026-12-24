"""Fokussierte B2-Prüfungen ausschließlich mit isolierten Temp-Datenbanken."""
from __future__ import annotations

import importlib
import pkgutil

import pytest
from flask import Flask
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.pool import NullPool

from app import db
from app.helpers.db_migrations import ensure_load_pricing_model_id_column


def _import_models() -> None:
    import app.models as models

    for module in pkgutil.iter_modules(models.__path__):
        importlib.import_module(f"app.models.{module.name}")


_import_models()


@pytest.fixture
def app_factory(tmp_path, monkeypatch):
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(tmp_path / "runtime"))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(tmp_path / "unused.db"))
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "0")
    monkeypatch.setenv("MANIFEST_AUTO_DB_UPGRADE", "0")
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    apps = []

    def factory(name: str) -> Flask:
        app = Flask(name)
        app.config.update(
            SQLALCHEMY_DATABASE_URI=f"sqlite:///{tmp_path / (name + '.db')}",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
        )
        db.init_app(app)
        apps.append(app)
        return app

    yield factory
    for app in apps:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()


def test_listener_enables_fk_on_each_new_connection(tmp_path):
    engine = create_engine(
        f"sqlite:///{tmp_path / 'listener.db'}", poolclass=NullPool
    )
    try:
        for _ in range(2):
            with engine.connect() as connection:
                assert connection.execute(text("PRAGMA foreign_keys")).scalar_one() == 1

        with engine.begin() as connection:
            connection.execute(text("CREATE TABLE parent (id INTEGER PRIMARY KEY)"))
            connection.execute(text(
                "CREATE TABLE child (id INTEGER PRIMARY KEY, "
                "parent_id INTEGER REFERENCES parent(id))"
            ))
            connection.execute(text("INSERT INTO parent (id) VALUES (1)"))
            connection.execute(text("INSERT INTO child (id, parent_id) VALUES (1, 1)"))

        with pytest.raises(IntegrityError, match="FOREIGN KEY constraint failed"):
            with engine.begin() as connection:
                connection.execute(text("INSERT INTO child (id, parent_id) VALUES (2, 999)"))
    finally:
        engine.dispose()


def test_new_install_contains_load_matrix_fk(app_factory):
    app = app_factory("new_install")
    with app.app_context():
        db.create_all()
        rows = db.session.execute(text("PRAGMA foreign_key_list(load)")).fetchall()
        assert any(
            row[2] == "billing_price_period"
            and row[3] == "pricing_model_id"
            and row[4] == "id"
            for row in rows
        )
        assert db.session.execute(text("PRAGMA foreign_keys")).scalar_one() == 1


def test_startup_helper_adds_verified_fk_and_rejects_invalid_reference(app_factory):
    app = app_factory("helper_new")
    with app.app_context():
        db.session.execute(text("CREATE TABLE billing_price_period (id INTEGER PRIMARY KEY)"))
        db.session.execute(text("CREATE TABLE load (id INTEGER PRIMARY KEY)"))
        db.session.execute(text("INSERT INTO load (id) VALUES (1)"))
        db.session.commit()

        ensure_load_pricing_model_id_column()
        ensure_load_pricing_model_id_column()

        rows = db.session.execute(text("PRAGMA foreign_key_list(load)")).fetchall()
        assert any(
            row[2] == "billing_price_period"
            and row[3] == "pricing_model_id"
            and row[4] == "id"
            for row in rows
        )
        db.session.execute(text("INSERT INTO billing_price_period (id) VALUES (1)"))
        db.session.execute(text("UPDATE load SET pricing_model_id=1 WHERE id=1"))
        db.session.commit()
        with pytest.raises(IntegrityError, match="FOREIGN KEY constraint failed"):
            db.session.execute(text("UPDATE load SET pricing_model_id=999 WHERE id=1"))
            db.session.commit()
        db.session.rollback()



def test_legacy_column_without_fk_is_not_silently_accepted(app_factory):
    app = app_factory("helper_legacy")
    with app.app_context():
        db.session.execute(text("CREATE TABLE billing_price_period (id INTEGER PRIMARY KEY)"))
        db.session.execute(text(
            "CREATE TABLE load (id INTEGER PRIMARY KEY, pricing_model_id INTEGER)"
        ))
        db.session.execute(text("INSERT INTO billing_price_period (id) VALUES (1)"))
        db.session.execute(text("INSERT INTO load (id, pricing_model_id) VALUES (1, 1)"))
        db.session.commit()
        before_sql = db.session.execute(text(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='load'"
        )).scalar_one()

        with pytest.raises(RuntimeError, match="B3"):
            ensure_load_pricing_model_id_column()
        db.session.rollback()

        after_sql = db.session.execute(text(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='load'"
        )).scalar_one()
        assert after_sql == before_sql
        assert db.session.execute(text(
            "SELECT pricing_model_id FROM load WHERE id=1"
        )).scalar_one() == 1


def test_only_the_three_unused_ku_helpers_were_removed():
    from app.routes import billing as billing_routes
    from app.services.billing_service import BillingService

    assert not hasattr(BillingService, "_is_ku_eligible_jump_entry")
    assert not hasattr(billing_routes, "_is_ku_eligible_entry")
    assert not hasattr(billing_routes, "_is_ku_eligible_jump_item")
    assert hasattr(BillingService, "_is_ku_eligible_jump_item")
    assert hasattr(BillingService, "recalculate_invoice_tandemmaster_tax")
