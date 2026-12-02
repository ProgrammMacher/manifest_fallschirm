from __future__ import annotations

import hashlib
import io
import json
import os
from pathlib import Path
import py_compile
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from types import SimpleNamespace
from unittest.mock import patch

import build_nuitka_protected
from harden_installer_stage import (
    NATIVE_BYTECODE, NATIVE_FILES, native_launcher, native_starter, native_vbs, prepare_stage,
    production_load_routes, verify_stage,
)


ROOT = Path(__file__).resolve().parents[1]


class NativePackagingTests(unittest.TestCase):
    def test_native_build_reports_each_step_before_compiling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            (stage / "manifest_launcher.py").write_text(
                native_launcher((ROOT / "manifest_launcher.py").read_text(encoding="utf-8")), encoding="utf-8"
            )
            for name in build_nuitka_protected.MODULES:
                relative = Path(*name.split(".")).with_suffix(".py")
                (stage / relative).parent.mkdir(parents=True, exist_ok=True)
                source = (ROOT / relative).read_bytes()
                if name == "app.routes.load":
                    source = production_load_routes((ROOT / relative).read_text(encoding="utf-8")).encode("utf-8")
                (stage / relative).write_bytes(source)
            python = stage / "compiler.exe"
            python.touch()
            output = io.StringIO()
            seen = []

            def compile_artifact(args: list[str], **_kwargs: object) -> None:
                seen.append(output.getvalue().splitlines()[-1])
                out = Path(next(arg.split("=", 1)[1] for arg in args if arg.startswith("--output-dir=")))
                source = Path(args[-1])
                name = ("manifest_launcher.exe" if source.stem == "manifest_launcher"
                        else f"{source.stem}.cp314-win_amd64.pyd")
                (out / name).write_bytes(str(source).encode())

            with (patch.dict(os.environ, {"MANIFEST_NUITKA_PYTHON": str(python), "MANIFEST_NUITKA_COMPILER": "msvc"}),
                  patch.object(build_nuitka_protected.subprocess, "run", return_value=SimpleNamespace(stdout="4.2\n")),
                  patch.object(build_nuitka_protected.subprocess, "check_output", return_value="3.14:64"),
                  patch.object(build_nuitka_protected, "check_imports"),
                  patch.object(build_nuitka_protected, "_run", side_effect=compile_artifact),
                  redirect_stdout(output)):
                build_nuitka_protected.build(stage, ROOT)
            self.assertEqual(seen[:3], ["[2/8] Launcher kompilieren", "[3/8] Lizenzmodul kompilieren",
                                       "[4/8] Hardware-Fingerprint und Fachmodule kompilieren"])
            self.assertEqual(len(seen), 1 + len(build_nuitka_protected.MODULES))
            self.assertIn(f"Fachmodul {len(build_nuitka_protected.MODULES) - 2}/"
                          f"{len(build_nuitka_protected.MODULES) - 2}: app.routes.load", seen[-1])
            self.assertEqual((stage / "app/models/load.cp314-win_amd64.pyd").read_bytes(),
                             str(stage / "app/models/load.py").encode())
            self.assertEqual((stage / "app/routes/load.cp314-win_amd64.pyd").read_bytes(),
                             str(stage / "app/routes/load.py").encode())

            (stage / "app" / "routes" / "load.py").write_bytes((ROOT / "app" / "routes" / "load.py").read_bytes())
            with (patch.dict(os.environ, {"MANIFEST_NUITKA_PYTHON": str(python), "MANIFEST_NUITKA_COMPILER": "msvc"}),
                  patch.object(build_nuitka_protected.subprocess, "run", return_value=SimpleNamespace(stdout="4.2\n")),
                  patch.object(build_nuitka_protected.subprocess, "check_output", return_value="3.14:64"),
                  self.assertRaisesRegex(ValueError, "app.routes.load")):
                build_nuitka_protected.build(stage, ROOT)

    def test_native_routes_replace_their_bytecode(self) -> None:
        for module in ("app.routes.pricing", "app.routes.billing", "app.routes.load",
                       "app.services.load_rules", "app.models.aircraft", "app.models.billing_config",
                       "app.models.invoice", "app.models.invoice_item", "app.models.load",
                       "app.models.load_entry", "app.models.person", "app.models.pricing_special_status",
                       "app.models.status_definition"):
            relative = module.replace(".", "/")
            self.assertIn(relative + ".cp314-win_amd64.pyd", NATIVE_FILES)
            self.assertIn(relative + ".pyc", NATIVE_BYTECODE)

    def test_bytecode_is_kept_when_import_or_manifest_validation_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            for name in NATIVE_FILES + NATIVE_BYTECODE:
                target = stage / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"fixture")
            manifest = {"nuitka": "4.2", "files": {
                name: hashlib.sha256((stage / name).read_bytes()).hexdigest() for name in NATIVE_FILES
            }}
            (stage / "native-build-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with patch.object(build_nuitka_protected, "_verify_bytecode", side_effect=ValueError("invalid")):
                with self.assertRaises(ValueError):
                    build_nuitka_protected.remove_bytecode(stage, ROOT)
            self.assertTrue(all((stage / name).is_file() for name in NATIVE_BYTECODE))
            with patch.object(build_nuitka_protected, "_verify_bytecode"):
                with patch.object(build_nuitka_protected, "check_imports", side_effect=ImportError("failed")):
                    with self.assertRaises(ImportError):
                        build_nuitka_protected.remove_bytecode(stage, ROOT)
                self.assertTrue(all((stage / name).is_file() for name in NATIVE_BYTECODE))
                (stage / NATIVE_FILES[-1]).unlink()
                with self.assertRaises(FileNotFoundError):
                    build_nuitka_protected.remove_bytecode(stage, ROOT)
                self.assertTrue(all((stage / name).is_file() for name in NATIVE_BYTECODE))
                (stage / NATIVE_FILES[-1]).write_bytes(b"fixture")
                with (patch.object(build_nuitka_protected, "check_imports") as check,
                      patch.object(build_nuitka_protected, "check_load_regressions", side_effect=RuntimeError("failed"))):
                    with self.assertRaises(RuntimeError):
                        build_nuitka_protected.remove_bytecode(stage, ROOT)
                self.assertTrue(all((stage / name).is_file() for name in NATIVE_BYTECODE))
                with (patch.object(build_nuitka_protected, "check_imports") as check,
                      patch.object(build_nuitka_protected, "check_load_regressions") as regression):
                    build_nuitka_protected.remove_bytecode(stage, ROOT)
                check.assert_called_once()
                regression.assert_called_once()
                self.assertTrue(all(not (stage / name).exists() for name in NATIVE_BYTECODE))

    def test_build_fails_if_toolchain_is_not_configured(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            env = os.environ.copy()
            env.pop("MANIFEST_NUITKA_PYTHON", None)
            result = subprocess.run(
                [sys.executable, "-B", str(ROOT / "tools" / "build_nuitka_protected.py"),
                 "--stage", tmp, "--project", str(ROOT)],
                capture_output=True, text=True, env=env,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("MANIFEST_NUITKA_PYTHON", result.stderr)

    def test_native_starters_require_native_launcher(self) -> None:
        bat = native_starter((ROOT / "start_manifest_prod.bat").read_text(encoding="utf-8"))
        vbs = native_vbs((ROOT / "start_manifest_prod.vbs").read_text(encoding="utf-8"))
        self.assertIn('if not exist "%NATIVE_LAUNCHER%"', bat)
        self.assertIn('set "PYTHONPATH="', bat)
        self.assertNotIn('"%LOCAL_PYTHON%" "%APP_ENTRY%"', bat)
        self.assertIn("If Not fso.FileExists(entry) Then", vbs)
        self.assertIn('shell.Environment("Process").Item("PYTHONPATH") = ""', vbs)
        self.assertIn('shell.Run """" & entry & """", 0, False', vbs)
        self.assertNotIn('shell.Run """" & activePythonw & """ """ & entry', vbs)
        self.assertNotIn("manifest_launcher.pyc", vbs)

    def test_native_launcher_retains_license_gate(self) -> None:
        launcher = native_launcher((ROOT / "manifest_launcher.py").read_text(encoding="utf-8"))
        self.assertIn("_apply_runtime_secrets()\n_MANIFEST_LICENSE_VALIDATED = True", launcher)
        self.assertNotIn("_IS_DEV", launcher)

    def test_native_stage_rejects_missing_or_changed_artifacts_and_old_bytecode(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            for name in ("manifest_launcher.py", "app/__init__.py", "app/routes/load.py",
                         "start_manifest_prod.bat", "start_manifest_prod.vbs"):
                target = stage / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT / name).read_bytes())
            prepare_stage(stage, native=True)
            for name in ("app/__init__.py",):
                source = stage / name
                py_compile.compile(str(source), cfile=str(source) + "c", doraise=True)
                source.unlink()
            (stage / "app/routes/load.py").unlink()
            (stage / "manifest_launcher.py").unlink()
            files = NATIVE_FILES
            for name in files:
                target = stage / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"MZ test artifact")
            manifest = {"nuitka": "4.2", "files": {
                name: hashlib.sha256((stage / name).read_bytes()).hexdigest() for name in files
            }}
            (stage / "native-build-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            verify_stage(stage, ROOT, False, native=True)
            for name in files:
                target = stage / name
                with self.subTest(changed=name):
                    target.write_bytes(b"modified")
                    with self.assertRaisesRegex(ValueError, "differs from build manifest"):
                        verify_stage(stage, ROOT, False, native=True)
                    target.unlink()
                    with self.assertRaises(FileNotFoundError):
                        verify_stage(stage, ROOT, False, native=True)
                    target.write_bytes(b"MZ test artifact")
            for name in NATIVE_BYTECODE:
                target = stage / name
                with self.subTest(old_bytecode=name):
                    target.write_bytes(b"old")
                    with self.assertRaisesRegex(ValueError, "Unprotected bytecode"):
                        verify_stage(stage, ROOT, False, native=True)
                    target.unlink()


if __name__ == "__main__":
    unittest.main()
