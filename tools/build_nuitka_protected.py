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

from harden_installer_stage import native_launcher


VERSION = "4.2"
MODULES = ("license", "hardware_fingerprint")


def _run(args: list[str], *, env: dict[str, str], cwd: Path) -> None:
    subprocess.run(args, cwd=cwd, env=env, check=True)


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
        relative = Path("app") / "security" / f"{module}.py"
        if (stage / relative).read_bytes() != (project / relative).read_bytes():
            raise ValueError(f"Sicherheitsmodul im Staging stimmt nicht mit der Quelle ueberein: {module}")

    with tempfile.TemporaryDirectory(prefix="manifest-nuitka-") as tmp:
        out = Path(tmp)
        env["NUITKA_CACHE_DIR"] = str(out / "cache")
        flags = ["--zig"] if compiler == "zig" else ["--msvc=latest"]
        common = [str(compiler_python), "-B", "-m", "nuitka", *flags, "--nofollow-imports",
                  "--update-check=never", f"--output-dir={out}"]
        print("[2/8] Launcher kompilieren", flush=True)
        _run([*common, "--mode=accelerated", "--windows-console-mode=disable", str(launcher)], env=env, cwd=stage)
        for module, message in zip(MODULES, ("[3/8] Lizenzmodul kompilieren",
                                            "[4/8] Hardware-Fingerprint kompilieren")):
            print(message, flush=True)
            _run([*common, "--mode=module", str(stage / "app" / "security" / f"{module}.py")], env=env, cwd=stage)
        names = ["manifest_launcher.exe", *(f"app/security/{name}.cp314-win_amd64.pyd" for name in MODULES)]
        for name in names:
            source = out / Path(name).name
            if not source.is_file():
                raise FileNotFoundError(f"Nuitka-Artefakt fehlt: {source}")
            shutil.copy2(source, stage / name)

    check_env = os.environ.copy()
    check_env["PYTHONHOME"] = str(target_python.parent)
    check_env["PYTHONPATH"] = str(stage)
    check_env["PYTHONNOUSERSITE"] = "1"
    check_env["PYTHONDONTWRITEBYTECODE"] = "1"
    script = (
        "import importlib.util; "
        "assert all(importlib.util.find_spec('app.security.' + n).origin.lower().endswith('.pyd') "
        "for n in ('license', 'hardware_fingerprint')); "
        "import app.security.license as a, app.security.hardware_fingerprint as b; "
        "assert a.load_public_key() and len(b.get_machine_fingerprint()) == 64"
    )
    subprocess.run([str(target_python), "-B", "-c", script], cwd=stage, env=check_env, check=True)
    manifest = {"nuitka": VERSION, "files": {
        name: hashlib.sha256((stage / name).read_bytes()).hexdigest() for name in names
    }}
    (stage / "native-build-manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Kompiliert den Produktions-Schutzblock im Installer-Staging.")
    parser.add_argument("--stage", required=True, type=Path)
    parser.add_argument("--project", required=True, type=Path)
    args = parser.parse_args()
    try:
        build(args.stage, args.project)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        print(f"[FEHLER] Nuitka-Build fehlgeschlagen: {exc}", file=sys.stderr)
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
