from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from harden_installer_stage import (
    NATIVE_BYTECODE, NATIVE_FILES, NATIVE_MODULES, _verify_bytecode, native_launcher, production_load_routes,
)


VERSION = "4.2"
MODULES = NATIVE_MODULES


def _run(args: list[str], *, env: dict[str, str], cwd: Path) -> None:
    subprocess.run(args, cwd=cwd, env=env, check=True)


def check_imports(stage: Path) -> None:
    target_python = stage / "runtime" / "python" / "python.exe"
    env = os.environ.copy()
    env["PYTHONHOME"] = str(target_python.parent)
    env["PYTHONPATH"] = str(stage)
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    script = """
import importlib, importlib.machinery, pathlib, sys
root = pathlib.Path.cwd()
for name in sys.argv[1:]:
    path = root.joinpath(*name.split('.')[:-1])
    spec = importlib.machinery.PathFinder.find_spec(name, [str(path)])
    expected = path / (name.rsplit('.', 1)[-1] + '.cp314-win_amd64.pyd')
    if spec is None or spec.origin is None or pathlib.Path(spec.origin).resolve() != expected.resolve():
        raise ImportError(f'Native extension not selected for {name}: {spec}')
    importlib.import_module(name)
    print(f'Import OK: {name}', flush=True)
from app.security import license, hardware_fingerprint
if not license.load_public_key() or len(hardware_fingerprint.get_machine_fingerprint()) != 64:
    raise RuntimeError('Lizenz-/Maschinenbindungs-Selbsttest fehlgeschlagen')
"""
    subprocess.run([str(target_python), "-B", "-c", script, *MODULES], cwd=stage, env=env, check=True)


def check_load_regressions(stage: Path) -> None:
    target_python = stage / "runtime" / "python" / "python.exe"
    env = os.environ.copy()
    env["PYTHONHOME"] = str(target_python.parent)
    env["PYTHONPATH"] = str(stage)
    env["PYTHONNOUSERSITE"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    subprocess.run(
        [str(target_python), "-B", str(Path(__file__).with_name("verify_nuitka_load_regressions.py"))],
        cwd=stage, env=env, check=True,
    )


def remove_bytecode(stage: Path, project: Path) -> None:
    manifest = json.loads((stage / "native-build-manifest.json").read_text(encoding="utf-8"))
    if manifest.get("nuitka") != VERSION or set(manifest.get("files", {})) != set(NATIVE_FILES):
        raise ValueError("Ungueltiges natives Build-Manifest.")
    for name in NATIVE_FILES:
        if hashlib.sha256((stage / name).read_bytes()).hexdigest() != manifest["files"][name]:
            raise ValueError(f"Natives Artefakt stimmt nicht mit Manifest ueberein: {name}")
    paths = [stage / name for name in NATIVE_BYTECODE]
    for path in paths:
        if not path.is_file():
            raise FileNotFoundError(f"Erwarteter Bytecode fehlt: {path}")
    expected_load = production_load_routes((project / "app/routes/load.py").read_text(encoding="utf-8"))
    _verify_bytecode(stage / "app/routes/load.pyc", expected_load)
    check_imports(stage)
    check_load_regressions(stage)
    for path in paths:
        path.unlink()


def build(stage: Path, project: Path) -> None:
    stage = stage.resolve(strict=True)
    project = project.resolve(strict=True)
    python_value = os.environ.get("MANIFEST_NUITKA_PYTHON", "").strip()
    if not python_value:
        raise RuntimeError("MANIFEST_NUITKA_PYTHON muss auf eine separate Python-3.14-Toolchain mit Nuitka 4.2 zeigen.")
    compiler_python = Path(python_value).resolve(strict=True)
    compiler = os.environ.get("MANIFEST_NUITKA_COMPILER", "msvc").strip().lower()
    if compiler not in {"msvc", "zig"}:
        raise ValueError("MANIFEST_NUITKA_COMPILER muss msvc oder zig sein.")
    if compiler == "zig" and not shutil.which("zig"):
        raise RuntimeError("Zig-Compiler fehlt im PATH.")

    env = os.environ.copy()
    env.pop("PYTHONHOME", None)
    env["NUITKA_UPDATE_CHECK"] = "never"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    version = subprocess.run(
        [str(compiler_python), "-B", "-m", "nuitka", "--version"],
        cwd=stage, env=env, text=True, capture_output=True, check=True,
    ).stdout.splitlines()
    if not version or version[0].strip() != VERSION:
        raise RuntimeError(f"Nuitka {VERSION} erforderlich; gefunden: {version[0] if version else 'keine Version'}")
    target_python = stage / "runtime" / "python" / "python.exe"
    identity = "import struct,sys; print('%d.%d:%d' % (*sys.version_info[:2], struct.calcsize('P') * 8))"
    target_id = subprocess.check_output([str(target_python), "-B", "-c", identity], cwd=stage, env=env, text=True).strip()
    compiler_id = subprocess.check_output([str(compiler_python), "-B", "-c", identity], cwd=stage, env=env, text=True).strip()
    if target_id != "3.14:64" or compiler_id != target_id:
        raise RuntimeError(f"Nicht kompatible Python-Toolchain: Ziel {target_id}, Compiler {compiler_id}")

    launcher = stage / "manifest_launcher.py"
    expected = native_launcher((project / "manifest_launcher.py").read_text(encoding="utf-8"))
    if launcher.read_text(encoding="utf-8") != expected:
        raise ValueError("Launcher-Staging entspricht nicht der gehaerteten Produktionsfassung.")
    for module in MODULES:
        relative = Path(*module.split(".")).with_suffix(".py")
        expected_source = (project / relative).read_bytes()
        if module == "app.routes.load":
            expected_source = production_load_routes((project / relative).read_text(encoding="utf-8")).encode("utf-8")
        if (stage / relative).read_bytes() != expected_source:
            raise ValueError(f"Modul im Staging stimmt nicht mit der Quelle ueberein: {module}")

    with tempfile.TemporaryDirectory(prefix="manifest-nuitka-") as tmp:
        out = Path(tmp)
        env["NUITKA_CACHE_DIR"] = str(out / "cache")
        flags = ["--zig"] if compiler == "zig" else ["--msvc=latest"]
        common = [str(compiler_python), "-B", "-m", "nuitka", *flags, "--nofollow-imports",
                  "--update-check=never"]
        print("[2/8] Launcher kompilieren", flush=True)
        _run([*common, f"--output-dir={out}", "--mode=accelerated",
              "--windows-console-mode=disable", str(launcher)], env=env, cwd=stage)
        launcher_output = out / "manifest_launcher.exe"
        if not launcher_output.is_file():
            raise FileNotFoundError(f"Nuitka-Artefakt fehlt: {launcher_output}")
        shutil.copy2(launcher_output, stage / "manifest_launcher.exe")
        for index, module in enumerate(MODULES):
            message = ("[3/8] Lizenzmodul kompilieren" if index == 0 else
                       "[4/8] Hardware-Fingerprint und Fachmodule kompilieren" if index == 1 else
                       f"  Fachmodul {index - 1}/{len(MODULES) - 2}: {module}")
            print(message, flush=True)
            source = stage / Path(*module.split(".")).with_suffix(".py")
            module_out = out / str(index)
            module_out.mkdir()
            _run([*common, f"--output-dir={module_out}", "--mode=module", str(source)], env=env, cwd=stage)
            name = module.replace(".", "/") + ".cp314-win_amd64.pyd"
            artifact = module_out / Path(name).name
            if not artifact.is_file():
                raise FileNotFoundError(f"Nuitka-Artefakt fehlt: {artifact}")
            shutil.copy2(artifact, stage / name)

    check_imports(stage)
    manifest = {"nuitka": VERSION, "files": {
        name: hashlib.sha256((stage / name).read_bytes()).hexdigest() for name in NATIVE_FILES
    }}
    (stage / "native-build-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Kompiliert den Produktions-Schutzblock im Installer-Staging.")
    parser.add_argument("--stage", required=True, type=Path)
    parser.add_argument("--project", type=Path)
    parser.add_argument("--remove-bytecode", action="store_true")
    args = parser.parse_args()
    try:
        if args.remove_bytecode and args.project is not None:
            remove_bytecode(args.stage.resolve(strict=True), args.project.resolve(strict=True))
        elif args.project is not None:
            build(args.stage, args.project)
        else:
            parser.error("--project is required for compilation")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"[FEHLER] Nuitka-Build fehlgeschlagen: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
