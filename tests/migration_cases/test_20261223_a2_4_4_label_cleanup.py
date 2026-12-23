from __future__ import annotations

from contextlib import closing
from pathlib import Path
import sqlite3

import pytest
from alembic import command
from flask import Flask
from flask_migrate import Migrate

ROOT = Path(__file__).resolve().parents[2]
REVISION = "20261223_a2_4_4_label_cleanup"
PREVIOUS = "20261223_a2_status_cleanup"
OLD_LABELS = {
    7: ("Video", "Videomann", 19),
    16: ("Miete Verein", "Miete Fallschirm Verein (max. 45 €/Tag)", 7),
    17: ("Miete Gast", "Miete Fallschirm Gast (max. 60 €/Tag)", 7),
    18: ("Miete Tandemmaster", "Miete Fallschirm Tandemmaster (ohne Maximalgrenze)", 19),
}
NEW_LABELS = {
    7: "Video",
    16: "Fallschirmmiete Verein",
    17: "Fallschirmmiete Gast",
    18: "Fallschirmmiete Tandemmaster",
}


def _migration_app(path):
    import sys
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from app import db

    app = Flask(__name__)
    app.config["SQLALCHEMY_DATABASE_URI"] = f"sqlite:///{path.as_posix()}"
    db.init_app(app)
    Migrate(app, db)
    return app


def _config(app):
    return app.extensions["migrate"].migrate.get_config(str(ROOT / "migrations"))


def _create_database(path, *, target_labels=False):
    with closing(sqlite3.connect(path)) as connection:
        connection.execute(
            "CREATE TABLE status_definitions "
            "(id INTEGER PRIMARY KEY, code TEXT NOT NULL, label TEXT, vat_rate NUMERIC)"
        )
        connection.execute("CREATE TABLE alembic_version (version_num VARCHAR(32) NOT NULL)")
        connection.execute("INSERT INTO alembic_version VALUES (?)", (PREVIOUS,))
        for row_id, (code, old_label, vat_rate) in OLD_LABELS.items():
            label = NEW_LABELS[row_id] if target_labels else old_label
            connection.execute(
                "INSERT INTO status_definitions (id, code, label, vat_rate) VALUES (?, ?, ?, ?)",
                (row_id, code, label, vat_rate),
            )
        connection.execute(
            "INSERT INTO status_definitions (id, code, label, vat_rate) VALUES (99, 'Kontrolle', 'Unveraendert', 7)"
        )
        connection.commit()


def _rows(path):
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute(
            "SELECT id, code, label, vat_rate FROM status_definitions ORDER BY id"
        ).fetchall()


def _version(path):
    with closing(sqlite3.connect(path)) as connection:
        return connection.execute("SELECT version_num FROM alembic_version").fetchone()[0]


def _upgrade(app, revision=REVISION):
    from app import db
    from sqlalchemy import text

    with app.app_context():
        db.session.execute(text("BEGIN IMMEDIATE"))
        connection = db.session.connection()
        config = _config(app)
        config.attributes["connection"] = connection
        try:
            command.upgrade(config, revision)
        except Exception:
            db.session.rollback()
            raise
        else:
            db.session.commit()
        finally:
            config.attributes.pop("connection", None)
            db.session.remove()


def _downgrade(app):
    from app import db
    from sqlalchemy import text

    with app.app_context():
        db.session.execute(text("BEGIN IMMEDIATE"))
        connection = db.session.connection()
        config = _config(app)
        config.attributes["connection"] = connection
        try:
            command.downgrade(config, PREVIOUS)
        except Exception:
            db.session.rollback()
            raise
        else:
            db.session.commit()
        finally:
            config.attributes.pop("connection", None)
            db.session.remove()


def _dispose(app):
    with app.app_context():
        from app import db
        db.session.remove()
        db.engine.dispose()


def test_label_cleanup_success_second_run_and_downgrade(tmp_path):
    path = tmp_path / "labels.db"
    _create_database(path)
    app = _migration_app(path)
    try:
        before = _rows(path)
        _upgrade(app)
        after = _rows(path)
        assert _version(path) == REVISION
        assert {row[0]: row[2] for row in after if row[0] in NEW_LABELS} == NEW_LABELS
        for before_row, after_row in zip(before, after):
            assert before_row[0] == after_row[0]
            assert before_row[1] == after_row[1]
            assert before_row[3] == after_row[3]
            if before_row[0] not in NEW_LABELS:
                assert before_row == after_row

        _upgrade(app)
        assert _rows(path) == after
        assert _version(path) == REVISION

        _downgrade(app)
        assert _rows(path) == before
        assert _version(path) == PREVIOUS
        _upgrade(app)
        assert _rows(path) == after
    finally:
        _dispose(app)


def test_already_corrected_labels_are_noop(tmp_path):
    path = tmp_path / "already-correct.db"
    _create_database(path, target_labels=True)
    app = _migration_app(path)
    try:
        before = _rows(path)
        _upgrade(app)
        assert _rows(path) == before
        assert _version(path) == REVISION
    finally:
        _dispose(app)


@pytest.mark.parametrize("conflict", ["code", "label", "missing"])
def test_conflicts_roll_back_every_label_change(tmp_path, conflict):
    path = tmp_path / f"conflict-{conflict}.db"
    _create_database(path)
    with closing(sqlite3.connect(path)) as connection:
        if conflict == "code":
            connection.execute("UPDATE status_definitions SET code = 'Abweichung' WHERE id = 16")
        elif conflict == "label":
            connection.execute("UPDATE status_definitions SET label = 'Unerwartet' WHERE id = 17")
        else:
            connection.execute("DELETE FROM status_definitions WHERE id = 18")
        connection.commit()
    before = _rows(path)
    app = _migration_app(path)
    try:
        with pytest.raises(RuntimeError, match="A2.4.4 abgebrochen"):
            _upgrade(app)
        assert _rows(path) == before
        assert _version(path) == PREVIOUS
        assert dict((row[0], row[2]) for row in _rows(path))[7] == "Videomann"
    finally:
        _dispose(app)
