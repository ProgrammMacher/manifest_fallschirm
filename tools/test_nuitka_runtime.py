from __future__ import annotations

import base64
import hashlib
import importlib.machinery
import json
import os
from pathlib import Path
import py_compile
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile


@unittest.skipUnless(os.environ.get("MANIFEST_TEST_NATIVE_STAGE"), "requires a native installer staging directory")
class NativeRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        stage = Path(os.environ["MANIFEST_TEST_NATIVE_STAGE"]).resolve(strict=True)
        sys.path.insert(0, str(stage))
        from harden_installer_stage import NATIVE_MODULES
        for name in NATIVE_MODULES:
            directory = stage.joinpath(*name.split(".")[:-1])
            spec = importlib.machinery.PathFinder.find_spec(name, [str(directory)])
            expected = directory / (name.rsplit(".", 1)[-1] + ".cp314-win_amd64.pyd")
            if spec is None or not spec.origin or Path(spec.origin).resolve() != expected.resolve():
                raise RuntimeError(f"Native extension not found: {name}")
            importlib.import_module(name)

    @unittest.skipUnless(os.environ.get("MANIFEST_TEST_BPLUS_ZIP"), "requires previous B+ package")
    def test_downgrade_requires_removing_cplus_extensions(self) -> None:
        from harden_installer_stage import NATIVE_MODULES

        stage = Path(os.environ["MANIFEST_TEST_NATIVE_STAGE"])
        with tempfile.TemporaryDirectory() as tmp, zipfile.ZipFile(os.environ["MANIFEST_TEST_BPLUS_ZIP"]) as old:
            entries = {name.replace("\\", "/"): name for name in old.namelist()}
            checked = 0
            for name in NATIVE_MODULES[2:]:
                relative = name.replace(".", "/")
                if relative + ".pyc" not in entries:
                    continue
                checked += 1
                directory = Path(tmp).joinpath(*name.split(".")[:-1])
                directory.mkdir(parents=True, exist_ok=True)
                base = name.rsplit(".", 1)[-1]
                bytecode = directory / f"{base}.pyc"
                bytecode.write_bytes(old.read(entries[relative + ".pyc"]))
                native = directory / f"{base}.cp314-win_amd64.pyd"
                shutil.copy2(stage / (relative + ".cp314-win_amd64.pyd"), native)
                importlib.invalidate_caches()
                spec = importlib.machinery.PathFinder.find_spec(name, [str(directory)])
                if spec is None or spec.origin is None:
                    self.fail(f"Native extension not found: {name}")
                self.assertEqual(Path(spec.origin), native)
                native.unlink()
                importlib.invalidate_caches()
                spec = importlib.machinery.PathFinder.find_spec(name, [str(directory)])
                if spec is None or spec.origin is None:
                    self.fail(f"Fallback bytecode not found: {name}")
                self.assertEqual(Path(spec.origin), bytecode)
            self.assertGreater(checked, 0)

    def test_failed_real_native_import_keeps_all_bytecode(self) -> None:
        from harden_installer_stage import NATIVE_BYTECODE, NATIVE_FILES, production_load_routes

        stage = Path(os.environ["MANIFEST_TEST_NATIVE_STAGE"])
        with tempfile.TemporaryDirectory() as tmp:
            isolated = Path(tmp)
            shutil.copytree(stage / "app", isolated / "app")
            shutil.copy2(stage / "manifest_launcher.exe", isolated / "manifest_launcher.exe")
            (isolated / "runtime").mkdir()
            subprocess.run(
                [os.environ["COMSPEC"], "/c", "mklink", "/J", str(isolated / "runtime" / "python"),
                 str(stage / "runtime" / "python")], check=True, capture_output=True, text=True,
            )
            (isolated / NATIVE_FILES[-1]).write_bytes(b"invalid native extension")
            for name in NATIVE_BYTECODE:
                target = isolated / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"old bytecode")
            source = isolated / "load-reference.py"
            source.write_text(production_load_routes(
                (Path(__file__).parent.parent / "app" / "routes" / "load.py").read_text(encoding="utf-8")
            ), encoding="utf-8", newline="\n")
            py_compile.compile(str(source), cfile=str(isolated / "app" / "routes" / "load.pyc"), doraise=True)
            source.unlink()
            bytecodes_before = {name: (isolated / name).read_bytes() for name in NATIVE_BYTECODE}
            manifest = {"nuitka": "4.2", "files": {
                name: hashlib.sha256((isolated / name).read_bytes()).hexdigest() for name in NATIVE_FILES
            }}
            (isolated / "native-build-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            builder = Path(__file__).with_name("build_nuitka_protected.py")
            result = subprocess.run(
                [sys.executable, "-B", str(builder), "--stage", str(isolated),
                 "--project", str(builder.parent.parent), "--remove-bytecode"],
                cwd=isolated, capture_output=True, text=True, timeout=120,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("ImportError", result.stderr)
            self.assertTrue(all((isolated / name).read_bytes() == bytecodes_before[name] for name in NATIVE_BYTECODE))

    def test_native_fresh_database_upgrade_and_invoice_pdf(self) -> None:
        from decimal import Decimal
        from flask import template_rendered
        from app import create_app, db
        from app.models.billing_config import BillingConfig
        from app.models.invoice import Invoice
        from app.models.person import Person
        from app.services.billing_service import BillingService

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            settings = {
                "MANIFEST_RUNTIME_HOME": str(home),
                "MANIFEST_DB_PATH": str(home / "data" / "manifest.db"),
                "MANIFEST_SECRETS_PATH": str(home / "secrets" / "auth_config.json"),
                "MANIFEST_AUTO_CREATE_DB": "1",
                "MANIFEST_AUTO_DB_UPGRADE": "0",
                "MANIFEST_SECRET_KEY": "isolated-test-only",
                "MANIFEST_ADMIN_PASSWORD_HASH": "test-hash",
                "MANIFEST_DB_ADMIN_PASSWORD_HASH": "test-hash",
            }
            main = sys.modules["__main__"]
            with patch.dict(os.environ, settings), patch.object(
                main, "_MANIFEST_LICENSE_VALIDATED", True, create=True
            ):
                app = create_app()
                app.config.update(TESTING=True)
                with app.app_context():
                    person = Person(first_name="Native", last_name="Sentinel", phone="123", weight_kg=80)
                    config = BillingConfig(company_name="Native Test", street="Test 1",
                                           zip_code="12345", city="Test", logo_filename="HU_Bleistift.png")
                    db.session.add_all([person, config])
                    db.session.flush()
                    invoice = Invoice(person_id=person.id, stage="final", seq_number=1,
                                      payment_state="open", total_amount=Decimal("100.00"))
                    db.session.add(invoice)
                    db.session.commit()
                    person_id, invoice_id = person.id, invoice.id
                    client = app.test_client()
                    with client.session_transaction() as session:
                        session["is_admin"] = True
                    pricing_response = client.get("/pricing/")
                    self.assertEqual(pricing_response.status_code, 200)
                    invoice_response = client.get(f"/billing/invoice/{invoice_id}")
                    self.assertEqual(invoice_response.status_code, 200)
                    self.assertIn("Native Sentinel", invoice_response.get_data(as_text=True))
                    rendered = {}

                    def capture(sender, template, context, **extra):
                        if template.name == "billing/invoice_detail.html":
                            rendered.update(context)

                    template_rendered.connect(capture, app, weak=False)
                    try:
                        with app.test_request_context(f"/billing/invoice/{invoice_id}"):
                            pdf = BillingService.render_invoice_pdf(invoice, billing_config=config)
                    finally:
                        template_rendered.disconnect(capture, app)
                    self.assertTrue(pdf.startswith(b"%PDF-"))
                    self.assertTrue(rendered["logo_data_uri"].startswith("data:image/"))
                    db.session.remove()
                    db.engine.dispose(close=True)
                os.environ["MANIFEST_AUTO_DB_UPGRADE"] = "1"
                upgraded = create_app()
                with upgraded.app_context():
                    restored_person = db.session.get(Person, person_id)
                    restored_invoice = db.session.get(Invoice, invoice_id)
                    if restored_person is None or restored_invoice is None:
                        self.fail("Testdaten fehlen nach dem Upgrade")
                    self.assertEqual(restored_person.last_name, "Sentinel")
                    self.assertEqual(restored_invoice.total_amount, Decimal("100.00"))
                    db.session.remove()
                    db.engine.dispose(close=True)

    def test_signed_license_and_machine_binding(self) -> None:
        from app.security import hardware_fingerprint, license
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        fingerprint = hardware_fingerprint.get_machine_fingerprint()
        self.assertEqual(len(fingerprint), 64)
        self.assertEqual(fingerprint, hardware_fingerprint.get_machine_fingerprint())
        key = Ed25519PrivateKey.generate()
        payload = {"tier": "Unbegrenzt", "hwfp": fingerprint, "nbf": "2020-01-01T00:00:00+00:00"}
        encoded = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
        signature = base64.urlsafe_b64encode(key.sign(encoded.encode("ascii"))).decode().rstrip("=")
        signed = f"MFS2.{encoded}.{signature}"
        with tempfile.TemporaryDirectory() as tmp:
            public_key = Path(tmp) / "key.pem"
            public_key.write_bytes(key.public_key().public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            ))
            previous = license._PUBLIC_KEY_PATH
            try:
                license._PUBLIC_KEY_PATH = public_key
                self.assertTrue(license.validate_license_key(signed, fingerprint)[0])
                self.assertFalse(license.validate_license_key(signed, "0" * 64)[0])
                self.assertFalse(license.validate_license_key(signed + "x", fingerprint)[0])
            finally:
                license._PUBLIC_KEY_PATH = previous

    def test_native_payload_snapshot_and_archive_editor(self) -> None:
        from app import create_app, db
        from app.models.aircraft import Aircraft
        from app.models.flugplatz import Flugplatz
        from app.models.load import Load
        from app.models.load_entry import LoadEntry
        from app.models.person import Person

        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            settings = {
                "MANIFEST_RUNTIME_HOME": str(home),
                "MANIFEST_DB_PATH": str(home / "data" / "manifest.db"),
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
                client = app.test_client()
                with client.session_transaction() as session:
                    session["is_admin"] = True
                with app.app_context():
                    field = Flugplatz(name="Testplatz", color="#123456", active=True)
                    aircraft = Aircraft(type="Test", registration="D-NATIVE", seats=4, max_payload_kg=50)
                    person = Person(first_name="Native", last_name="Payload", phone="123", weight_kg=80)
                    load = Load(load_number=1, status="open", height_m=3000,
                                airfield=field, aircraft=aircraft)
                    db.session.add_all([field, aircraft, person, load])
                    db.session.flush()
                    db.session.add(LoadEntry(load=load, person=person, seat=1,
                                             status_code="Gast", height_m=3000))
                    db.session.commit()
                    self.assertEqual(load.payload_display_kg, 95)
                    self.assertEqual(load.payload_state, "red")
                    load_id = load.id
                    client.post(f"/loads/{load_id}/complete")
                    db.session.expire_all()
                    load = db.session.get(Load, load_id)
                    self.assertEqual(load.status, "completed")
                    self.assertEqual(load.max_payload_kg, 50)
                    aircraft.max_payload_kg = 200
                    db.session.commit()
                    html = client.get(f"/loads/{load_id}/edit").get_data(as_text=True)
                    self.assertIn("Nutzlast: 95 kg / 50 kg", html)
                    self.assertIn('data-payload-static="1"', html)
                    db.session.remove()
                    db.engine.dispose(close=True)

    def test_native_launcher_enforces_license_in_dev_environment(self) -> None:
        from app.security import hardware_fingerprint
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        stage = Path(os.environ["MANIFEST_TEST_NATIVE_STAGE"]).resolve(strict=True)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(stage / "runtime" / "python", root / "runtime" / "python")
            shutil.copy2(stage / "manifest_launcher.exe", root / "manifest_launcher.exe")
            security = root / "app" / "security"
            security.mkdir(parents=True)
            for name in ("license", "hardware_fingerprint"):
                matches = list((stage / "app" / "security").glob(f"{name}.*.pyd"))
                self.assertEqual(len(matches), 1)
                shutil.copy2(matches[0], security / matches[0].name)
            (security / "__init__.py").write_text("", encoding="utf-8")
            (security / "credentials.py").write_text(
                "def get_default_secrets_path(): return ''\n"
                "def get_runtime_home_dir(): return '.'\n"
                "def random_secret_key(): return 'test'\n", encoding="utf-8"
            )
            (root / "app" / "__init__.py").write_text(
                "def create_app():\n"
                " import os, sys\n"
                " assert os.environ['MANIFEST_ENV'] == 'production'\n"
                " assert getattr(sys.modules['__main__'], '_MANIFEST_LICENSE_VALIDATED', False)\n"
                " open(os.environ['TEST_PROOF'], 'w').write('passed')\n"
                " raise SystemExit(0)\n", encoding="utf-8"
            )
            helpers = root / "app" / "helpers"
            helpers.mkdir()
            (helpers / "__init__.py").write_text("", encoding="utf-8")
            (helpers / "runtime_control.py").write_text("def should_shutdown(*a): return False\n", encoding="utf-8")
            (root / "waitress.py").write_text("def serve(*a, **k): raise AssertionError('unexpected server')\n", encoding="utf-8")
            (root / "sitecustomize.py").write_text(
                "import threading\nthreading.Thread.start = lambda self: None\n", encoding="utf-8"
            )
            key = Ed25519PrivateKey.generate()
            (security / "license_public_key.pem").write_bytes(key.public_key().public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            ))
            fingerprint = hardware_fingerprint.get_machine_fingerprint()
            payload = {"tier": "Unbegrenzt", "hwfp": fingerprint, "nbf": "2020-01-01T00:00:00+00:00"}
            encoded = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
            sig = base64.urlsafe_b64encode(key.sign(encoded.encode("ascii"))).decode().rstrip("=")
            config = {"runtime_state_key": "test-key", "admin_password_hash": "test-hash",
                      "license_key": f"MFS2.{encoded}.{sig}"}
            config_path = root / "auth_config.json"
            proof = root / "proof.txt"
            home = root / "runtime" / "python"
            env = os.environ.copy()
            env.update({
                "MANIFEST_ENV": "dev", "MANIFEST_SECRETS_PATH": str(config_path),
                "MANIFEST_RUNTIME_HOME": str(root), "TEST_PROOF": str(proof),
                "PYTHONHOME": str(home), "PYTHONPATH": str(root), "PYTHONNOUSERSITE": "1",
                "NUITKA_PYTHONPATH": os.pathsep.join(map(str, (root, home / "DLLs", home / "Lib",
                                                               home, home / "Lib" / "site-packages"))),
                "PATH": os.pathsep.join((str(home), os.path.join(env["SYSTEMROOT"], "System32"), env["SYSTEMROOT"])),
            })
            config_path.write_text(json.dumps(config), encoding="utf-8")
            good = subprocess.run([str(root / "manifest_launcher.exe")], cwd=root, env=env,
                                  capture_output=True, text=True, timeout=30)
            self.assertEqual(good.returncode, 0, good.stdout + good.stderr)
            self.assertEqual(proof.read_text(encoding="utf-8"), "passed")
            proof.unlink()
            config["license_key"] = "invalid"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            bad = subprocess.run([str(root / "manifest_launcher.exe")], cwd=root, env=env,
                                 capture_output=True, text=True, timeout=30)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn("Lizenzpruefung fehlgeschlagen", bad.stderr)
            self.assertFalse(proof.exists())
            payload["hwfp"] = "0" * 64 if fingerprint != "0" * 64 else "1" * 64
            other_payload = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
            other_sig = base64.urlsafe_b64encode(key.sign(other_payload.encode("ascii"))).decode().rstrip("=")
            config["license_key"] = f"MFS2.{other_payload}.{other_sig}"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            other_machine = subprocess.run([str(root / "manifest_launcher.exe")], cwd=root, env=env,
                                           capture_output=True, text=True, timeout=30)
            self.assertNotEqual(other_machine.returncode, 0)
            self.assertIn("anderen Rechner", other_machine.stderr)
            self.assertFalse(proof.exists())
            config["license_key"] = f"MFS2.{encoded}.{sig}"
            config_path.write_text(json.dumps(config), encoding="utf-8")
            next(security.glob("license.*.pyd")).unlink()
            missing = subprocess.run([str(root / "manifest_launcher.exe")], cwd=root, env=env,
                                     capture_output=True, text=True, timeout=30)
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("ModuleNotFoundError", missing.stderr)
            self.assertFalse(proof.exists())


if __name__ == "__main__":
    unittest.main()
