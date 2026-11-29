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
from harden_installer_stage import native_launcher, native_starter, native_vbs, prepare_stage, verify_stage


ROOT = Path(__file__).resolve().parents[1]


class NativePackagingTests(unittest.TestCase):
    def test_native_build_reports_each_step_before_compiling(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            (stage / "app" / "security").mkdir(parents=True)
            (stage / "manifest_launcher.py").write_text(
                native_launcher((ROOT / "manifest_launcher.py").read_text(encoding="utf-8")), encoding="utf-8"
            )
            for name in build_nuitka_protected.MODULES:
                (stage / "app" / "security" / f"{name}.py").write_bytes(
                    (ROOT / "app" / "security" / f"{name}.py").read_bytes()
                )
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
                (out / name).write_bytes(b"native")

            with (patch.dict(os.environ, {"MANIFEST_NUITKA_PYTHON": str(python), "MANIFEST_NUITKA_COMPILER": "msvc"}),
                  patch.object(build_nuitka_protected.subprocess, "run", return_value=SimpleNamespace(stdout="4.2\n")),
                  patch.object(build_nuitka_protected.subprocess, "check_output", return_value="3.14:64"),
                  patch.object(build_nuitka_protected, "_run", side_effect=compile_artifact),
                  redirect_stdout(output)):
                build_nuitka_protected.build(stage, ROOT)
            self.assertEqual(seen, ["[2/8] Launcher kompilieren", "[3/8] Lizenzmodul kompilieren",
                                    "[4/8] Hardware-Fingerprint kompilieren"])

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
            for name in ("app/__init__.py", "app/routes/load.py"):
                source = stage / name
                py_compile.compile(str(source), cfile=str(source) + "c", doraise=True)
                source.unlink()
            (stage / "manifest_launcher.py").unlink()
            files = ("manifest_launcher.exe", "app/security/license.cp314-win_amd64.pyd",
                     "app/security/hardware_fingerprint.cp314-win_amd64.pyd")
            for name in files:
                target = stage / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(b"MZ test artifact")
            manifest = {"nuitka": "4.2", "files": {
                name: hashlib.sha256((stage / name).read_bytes()).hexdigest() for name in files
            }}
            (stage / "native-build-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            verify_stage(stage, ROOT, False, native=True)
            target = stage / files[1]
            target.write_bytes(b"modified")
            with self.assertRaisesRegex(ValueError, "differs from build manifest"):
                verify_stage(stage, ROOT, False, native=True)
            target.write_bytes(b"MZ test artifact")
            target.unlink()
            with self.assertRaises(FileNotFoundError):
                verify_stage(stage, ROOT, False, native=True)
            target.write_bytes(b"MZ test artifact")
            (stage / "app/security/license.pyc").write_bytes(b"old")
            with self.assertRaisesRegex(ValueError, "Unprotected bytecode"):
                verify_stage(stage, ROOT, False, native=True)


if __name__ == "__main__":
    unittest.main()
