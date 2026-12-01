from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
import zipfile

from harden_installer_stage import NATIVE_BYTECODE, NATIVE_FILES


ROOT = Path(__file__).resolve().parents[1]
ISCC = Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe")


def copy_unlocked(source: str, destination: str) -> str:
    for attempt in range(60):
        try:
            return shutil.copy2(source, destination)
        except OSError as exc:
            if getattr(exc, "winerror", None) != 32 or attempt == 59:
                raise
            time.sleep(1)
    raise RuntimeError("Datei konnte nicht kopiert werden")


@unittest.skipUnless(
    os.environ.get("MANIFEST_TEST_NATIVE_STAGE") and os.environ.get("MANIFEST_TEST_BPLUS_ZIP") and ISCC.is_file(),
    "requires the C+ stage, the preceding B+ package and Inno Setup",
)
class IsolatedInstallationTests(unittest.TestCase):
    def test_fresh_install_and_bplus_upgrade(self) -> None:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        stage = Path(os.environ["MANIFEST_TEST_NATIVE_STAGE"]).resolve(strict=True)
        with tempfile.TemporaryDirectory(prefix="mc-", dir="C:\\") as tmp:
            root = Path(tmp)
            old, new = root / "old", root / "new"
            with zipfile.ZipFile(os.environ["MANIFEST_TEST_BPLUS_ZIP"]) as archive:
                for entry in archive.infolist():
                    name = entry.filename.replace("\\", "/")
                    if name.endswith("/") or not name.startswith(("app/", "runtime/python/", "runtime/gtk/", "migrations/")):
                        continue
                    relative = Path(*name.split("/"))
                    if relative.is_absolute() or ".." in relative.parts:
                        raise ValueError(f"Ungueltiger Archivpfad: {name}")
                    target = old / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with archive.open(entry) as source, target.open("wb") as output:
                        shutil.copyfileobj(source, output)
            for name in ("app", "runtime", "migrations"):
                shutil.copytree(stage / name, new / name, copy_function=copy_unlocked)
            shutil.copy2(stage / "manifest_launcher.exe", new / "manifest_launcher.exe")
            shutil.copy2(stage / "native-build-manifest.json", new / "native-build-manifest.json")
            old_launcher = old / "manifest_launcher.exe"
            with zipfile.ZipFile(os.environ["MANIFEST_TEST_BPLUS_ZIP"]) as archive:
                old_launcher.write_bytes(archive.read("manifest_launcher.exe"))

            key = Ed25519PrivateKey.generate()
            public = key.public_key().public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            )
            for package in (old, new):
                (package / "app" / "security" / "license_public_key.pem").write_bytes(public)
                provisioners = package / "tools" / "license"
                provisioners.mkdir(parents=True)
                shutil.copy2(ROOT / "tools" / "license" / "install_runtime_secrets.py", provisioners)
                shutil.copy2(ROOT / "installer" / "inno" / "provision_runtime_secrets.py", provisioners)

            env = os.environ.copy()
            for name in ("MANIFEST_SECRETS_PATH", "MANIFEST_RUNTIME_HOME", "MANIFEST_DB_PATH",
                         "PYTHONHOME", "PYTHONPATH"):
                env.pop(name, None)
            env.update(PYTHONDONTWRITEBYTECODE="1", PYTHONNOUSERSITE="1")
            fingerprint = subprocess.check_output(
                [str(new / "runtime" / "python" / "python.exe"), "-B", "-c",
                 "from app.security.hardware_fingerprint import get_machine_fingerprint; print(get_machine_fingerprint())"],
                cwd=new, env={**env, "PYTHONPATH": str(new)}, text=True,
            ).strip()
            payload = {"tier": "Unbegrenzt", "hwfp": fingerprint, "nbf": "2020-01-01T00:00:00+00:00"}
            encoded = base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
            signature = base64.urlsafe_b64encode(key.sign(encoded.encode("ascii"))).decode().rstrip("=")
            license_key = f"MFS2.{encoded}.{signature}"

            code = (ROOT / "installer" / "inno" / "manifest_offline_setup.iss").read_text(
                encoding="utf-8"
            ).split("[Code]", 1)[1]
            old_root = "Result := ExpandConstant('{commonappdata}\\ManifestFallschirm');"
            self.assertIn(old_root, code)
            code = code.replace(old_root, "Result := ParamValue('TESTDATAHOME');", 1)
            ps = (ROOT / "tools" / "build_inno_offline_setup.ps1").read_text(encoding="utf-8")
            chunks = ps.split("$issText += @'\n")
            self.assertEqual(len(chunks), 3)
            first = chunks[1].split("\n'@", 1)[0]
            last = chunks[2].split("\n'@", 1)[0]
            manifest = json.loads((new / "native-build-manifest.json").read_text(encoding="utf-8"))
            checks = [f"    VerifyNativeFile('{name.replace('/', chr(92))}', '{manifest['files'][name]}');"
                      for name in NATIVE_FILES]
            deletes = [f"    DeleteObsoleteBytecode('{name.replace('/', chr(92))}');" for name in NATIVE_BYTECODE]
            native_code = code + first + "\n" + "\n".join(checks + deletes) + "\n" + last

            def compile_setup(package: Path, name: str, setup_code: str) -> Path:
                script = (
                    "[Setup]\nAppName=Isolated MANIFeST C+ Test\nAppVersion=1.3\n"
                    "DefaultDirName={tmp}\\manifest-test\nPrivilegesRequired=lowest\n"
                    "Uninstallable=no\nCreateUninstallRegKey=no\nDisableProgramGroupPage=yes\nCompression=none\n"
                    f'OutputDir="{root}"\nOutputBaseFilename={name}\n'
                    f'\n[Files]\nSource: "{package}\\*"; DestDir: "{{app}}"; Flags: recursesubdirs createallsubdirs\n'
                    "\n[Code]\n" + setup_code
                )
                iss = root / f"{name}.iss"
                iss.write_text(script, encoding="utf-8")
                result = subprocess.run([str(ISCC), "/Qp", str(iss)], capture_output=True, text=True, timeout=600)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                return root / f"{name}.exe"

            old_setup = compile_setup(old, "old-setup", code)
            new_setup = compile_setup(new, "new-setup", native_code)

            def install(setup: Path, app: Path, data: Path, credentials: bool) -> None:
                log = root / f"{setup.stem}-{data.name}.log"
                args = [str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOICONS",
                        f"/DIR={app}", f"/TESTDATAHOME={data}", f"/LOG={log}"]
                if credentials:
                    args += [f"/LICENSEKEY={license_key}", "/ADMINPASSWORD=test-password",
                             "/DBADMINPASSWORD=test-db-password"]
                result = subprocess.run(args, cwd=root, env=env, capture_output=True, text=True, timeout=600)
                self.assertEqual(result.returncode, 0, log.read_text(encoding="utf-8-sig"))

            app, data = root / "installed", root / "data"
            install(old_setup, app, data, True)
            config = data / "secrets" / "auth_config.json"
            for name in NATIVE_BYTECODE[3:]:
                if (old / name).is_file():
                    self.assertTrue((app / name).is_file(), name)
            for name in ("app/routes/load.pyc",):
                self.assertTrue((old / name).is_file(), name)
                self.assertTrue((app / name).is_file(), name)

            app_env = {**env, "PYTHONPATH": str(app), "MANIFEST_RUNTIME_HOME": str(data),
                       "MANIFEST_DB_PATH": str(data / "data" / "manifest.db"),
                       "MANIFEST_AUTO_CREATE_DB": "1", "MANIFEST_AUTO_DB_UPGRADE": "1"}
            setup_db = (
                "import __main__; __main__._MANIFEST_LICENSE_VALIDATED=True\n"
                "from app import create_app, db\nfrom app.models.person import Person\n"
                "app=create_app()\n"
                "with app.app_context():\n"
                " db.session.add(Person(first_name='Upgrade', last_name='Sentinel', phone='123', weight_kg=80))\n"
                " db.session.commit()\n"
            )
            python = app / "runtime" / "python" / "python.exe"
            subprocess.run([str(python), "-B", "-c", setup_db], cwd=app, env=app_env, check=True, timeout=120)
            saved_config = config.read_bytes()
            old_values = json.loads(saved_config)
            install(new_setup, app, data, False)
            upgraded_config = config.read_bytes()
            new_values = json.loads(upgraded_config)
            self.assertEqual({name: new_values[name] for name in old_values}, old_values)
            self.assertEqual(set(new_values) - set(old_values), {"license_tier"} - set(old_values))
            if upgraded_config != saved_config:
                self.assertEqual(config.with_name(config.name + ".bak").read_bytes(), saved_config)
            for name in NATIVE_FILES:
                self.assertTrue((app / name).is_file(), name)
            for name in NATIVE_BYTECODE:
                self.assertFalse((app / name).exists(), name)
            check_db = (
                "import __main__; __main__._MANIFEST_LICENSE_VALIDATED=True\n"
                "from app import create_app\nfrom app.models.person import Person\n"
                "app=create_app()\n"
                "with app.app_context():\n"
                " assert Person.query.filter_by(first_name='Upgrade', last_name='Sentinel').count() == 1\n"
            )
            subprocess.run([str(python), "-B", "-c", check_db], cwd=app, env=app_env, check=True, timeout=120)
            install(new_setup, root / "fresh", root / "fresh-data", True)
            self.assertTrue((root / "fresh-data" / "secrets" / "auth_config.json").is_file())
            self.assertTrue(all((root / "fresh" / name).is_file() for name in NATIVE_FILES))


if __name__ == "__main__":
    unittest.main()
