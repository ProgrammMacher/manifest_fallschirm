from __future__ import annotations

import importlib.machinery
import importlib.util
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch


ROOT = Path.cwd()
sys.path.insert(0, str(ROOT))

from app.routes import load as native


def load_reference():
    path = ROOT / "app" / "routes" / "load.pyc"
    name = "app.routes._load_regression_reference"
    loader = importlib.machinery.SourcelessFileLoader(name, str(path))
    spec = importlib.util.spec_from_loader(name, loader)
    if spec is None:
        raise ImportError("Referenz-Bytecode fuer Load nicht gefunden")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


class LoadRegressionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = ROOT / "app" / "routes"
        spec = importlib.machinery.PathFinder.find_spec("app.routes.load", [str(directory)])
        expected = directory / "load.cp314-win_amd64.pyd"
        if spec is None or spec.origin is None or Path(spec.origin).resolve() != expected.resolve():
            raise ImportError("Native Load-Route wurde nicht ausgewaehlt")
        cls.reference = load_reference()

    def test_load_business_rules_match_hardened_bytecode(self):
        load = SimpleNamespace(aircraft=SimpleNamespace(seats=4))
        cases = (
            ("empty", [], True),
            ("tandem", [(1, "G-TD", 3000), (2, "TD", 3000)], True),
            ("tandem_missing_master", [(1, "G-TD", 3000)], False),
            ("tandem_video", [(1, "G-TD-Video", 3000), (2, "TD", 3000), (3, "Video", 3000)], True),
            ("video_alone", [(1, "Video", 3000)], False),
            ("teacher_student", [(1, "Lehrer", 3000), (2, "Schüler", 3000)], True),
            ("teacher_alone", [(1, "Lehrer", 3000)], False),
            ("teacher_far", [(1, "Lehrer", 3000), (5, "Schüler", 3000)], False),
            ("aff1", [(1, "Aff-Lehrer", 3000), (2, "Schueler-Aff-1", 3000)], True),
            ("aff2_missing", [(1, "Aff-Lehrer", 3000), (2, "Schueler-Aff-2", 3000)], False),
            ("aff2", [(1, "Aff-Lehrer", 3000), (2, "Aff-Lehrer", 3000), (3, "Schueler-Aff-2", 3000)], True),
            ("filler", [(1, "G-TD", 3000), (2, "TD", 3000), (3, "Schüler", 3000),
                        (4, "Auffüller Gast", 3000)], True),
            ("filler_not_full", [(1, "G-TD", 3000), (2, "TD", 3000), (3, "Auffüller Gast", 3000)], False),
            ("filler_duplicate", [(1, "G-TD", 3000), (2, "TD", 3000), (3, "Auffüller Gast", 3000),
                                  (4, "Auffüller Verein", 3000)], False),
            ("unknown_status", [(1, "Unbekannt", 1500)], True),
        )
        for label, entries, expected in cases:
            with self.subTest(case=label):
                original = self.reference.validate_load_business_rules(load, entries)
                self.assertEqual(native.validate_load_business_rules(load, entries), original)
                self.assertEqual(original[0], expected)

    def test_status_rules_match_hardened_bytecode(self):
        from app.models.person import Person

        people = []
        fields = ("is_teacher", "is_aff_teacher", "is_student", "is_aff_student")
        for values in ((False, False, False, False), (True, False, False, False),
                       (False, False, True, False), (False, True, False, True)):
            person = Person()
            for field, value in zip(fields, values):
                setattr(person, field, value)
            people.append(person)
        for person in people:
            slot = self.reference._slot_for_person(person)
            self.assertEqual(native._slot_for_person(person), slot)
            for code in ("Gast", "Lehrer", "Schüler", "Aff-Lehrer", "Schueler-Aff-1", "Unbekannt"):
                with self.subTest(slot=slot, code=code):
                    self.assertEqual(
                        native._status_allowed_for_person_and_slot(code, code, person, slot),
                        self.reference._status_allowed_for_person_and_slot(code, code, person, slot),
                    )

    def test_save_height_and_status_match_hardened_bytecode(self):
        from app import create_app, db
        from app.models.aircraft import Aircraft
        from app.models.flugplatz import Flugplatz
        from app.models.load import Load
        from app.models.person import Person

        with tempfile.TemporaryDirectory(prefix="manifest-load-regression-") as tmp:
            home = Path(tmp)
            settings = {
                "MANIFEST_RUNTIME_HOME": str(home),
                # The regression exercises routing/model behavior, not SQLite
                # persistence. In-memory mode prevents any system DB discovery.
                "MANIFEST_DB_PATH": ":memory:",
                "MANIFEST_SECRETS_PATH": str(home / "secrets" / "auth_config.json"),
                "MANIFEST_AUTO_CREATE_DB": "1",
                "MANIFEST_AUTO_DB_UPGRADE": "0",
                "MANIFEST_SECRET_KEY": "isolated-test-only",
                "MANIFEST_ADMIN_PASSWORD_HASH": "test-hash",
                "MANIFEST_DB_ADMIN_PASSWORD_HASH": "test-hash",
            }
            with patch.dict(os.environ, settings), patch.object(
                sys.modules["__main__"], "_MANIFEST_LICENSE_VALIDATED", True, create=True
            ):
                app = create_app()
                app.config.update(TESTING=True)
                self.assertNotIn("/loads/debug", {rule.rule for rule in app.url_map.iter_rules()})
                with app.app_context():
                    airfield = Flugplatz(name="Testplatz", color="#123456", active=True)
                    aircraft = Aircraft(type="Cessna", registration="D-TEST", seats=4, active=True)
                    person = Person(first_name="Test", last_name="Person", phone="123", weight_kg=80)
                    db.session.add_all([airfield, aircraft, person])
                    db.session.commit()
                    client = app.test_client()
                    with client.session_transaction() as session:
                        session["is_admin"] = True

                    def save(view, load_height, seat_height, status):
                        load = Load(load_number=1, status="open", height_m=3000,
                                    airfield_id=airfield.id, aircraft_id=aircraft.id)
                        db.session.add(load)
                        db.session.commit()
                        app.view_functions["load.save_load"] = view
                        response = client.post(f"/loads/{load.id}/save", data={
                            "height_m": str(load_height),
                            "seat_1_person": str(person.id),
                            "seat_1_height_m": str(seat_height),
                            "seat_1_status_code": status,
                        })
                        with client.session_transaction() as session:
                            flashes = session.pop("_flashes", [])
                        # Both implementations share this in-memory database. Normalize
                        # only the auto-assigned ID of the load created by this call.
                        own_load_label = f"Load {load.id} "
                        flashes = [
                            (category, message.replace(own_load_label, "Load <id> "))
                            for category, message in flashes
                        ]
                        db.session.expire_all()
                        saved = db.session.get(Load, load.id)
                        if saved is None:
                            self.fail("Test-Load fehlt nach dem Speichern")
                        entries = [(e.status_code, e.height_m) for e in saved._entries_list()]
                        return response.status_code, flashes, saved.height_m, entries

                    for load_height, seat_height, status in (
                        (3000, 3000, "Gast"),
                        (1500, 4000, "Gast"),
                        (3000, 2000, "Gast"),
                        (3000, 3000, ""),
                        (3000, 3000, "Unbekannt"),
                    ):
                        with self.subTest(load_height=load_height, seat_height=seat_height, status=status):
                            original = save(self.reference.save_load, load_height, seat_height, status)
                            result = save(native.save_load, load_height, seat_height, status)
                            self.assertEqual(result, original)
                    db.session.remove()
                    db.engine.dispose(close=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
