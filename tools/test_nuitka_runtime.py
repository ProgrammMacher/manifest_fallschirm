from __future__ import annotations

import base64
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


@unittest.skipUnless(os.environ.get("MANIFEST_TEST_NATIVE_STAGE"), "requires a native installer staging directory")
class NativeRuntimeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        stage = Path(os.environ["MANIFEST_TEST_NATIVE_STAGE"]).resolve(strict=True)
        sys.path.insert(0, str(stage))
        for name in ("license", "hardware_fingerprint"):
            spec = importlib.util.find_spec(f"app.security.{name}")
            if spec is None or not spec.origin or not spec.origin.lower().endswith(".pyd"):
                raise RuntimeError(f"Native extension not found: {name}")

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
