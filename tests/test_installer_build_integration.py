from __future__ import annotations

import os
from pathlib import Path
import py_compile
import shutil
import subprocess
import zipfile

import pytest

from tools.harden_installer_stage import prepare_stage


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtime" / "python"
BUILDER = ROOT / "tools" / "build_inno_offline_setup.ps1"
ISCC = Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe")

pytestmark = pytest.mark.skipif(
    os.name != "nt" or not ISCC.exists() or not (RUNTIME / "python.exe").exists(),
    reason="Windows, Inno Setup and the portable Python runtime are required",
)


def _write(root: Path, relative: str, data: bytes = b"fixture") -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _project(tmp_path: Path, *, packed_version: str = "1.2") -> Path:
    project = tmp_path / "Projekt [Test] & Straße"
    project.mkdir()
    runtime = project / "runtime" / "python"
    runtime.mkdir(parents=True)
    for name in ("python.exe", "python314.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        shutil.copy2(RUNTIME / name, runtime / name)
    _write(project, r"app\version.py", b'APP_VERSION = "1.2"\nprint(APP_VERSION)\n')
    for source in (
        r"installer\inno\manifest_offline_setup.iss",
        r"installer\inno\provision_runtime_secrets.py",
        r"installer\inno\manifest_wizard.bmp",
        r"installer\inno\manifest_wizard_small.png",
        r"app\static\img\manifest_ou.ico",
        r"tools\harden_installer_stage.py",
        r"manifest_launcher.py",
        r"app\__init__.py",
        r"app\routes\load.py",
        r"start_manifest_prod.bat",
        r"start_manifest_prod.vbs",
        r"splash.hta",
    ):
        _write(project, source, (ROOT / source).read_bytes())
    _write(project, r"tools\license\install_runtime_secrets.py")
    _write(project, r"tools\pin_taskbar.ps1")
    stage = project / "fixture-stage"
    for name in (
        r"app\services\neutral_install_seed.pyc",
        r"app\security\license_public_key.pem", r"migrations\env.pyc",
        r"runtime\python\python.exe",
        r"runtime\python\pythonw.exe", r"runtime\gtk\bin\libcairo-2.dll",
        "requirements.txt",
    ):
        _write(stage, name)
    _write(stage, r"app\static\img\manifest_ou.ico", (ROOT / r"app\static\img\manifest_ou.ico").read_bytes())
    for name in ("manifest_launcher.py", r"app\__init__.py", r"app\routes\load.py", "start_manifest_prod.bat"):
        _write(stage, name, (project / name).read_bytes())
    _write(stage, "start_manifest_prod.vbs", (project / "start_manifest_prod.vbs").read_bytes())
    _write(stage, "splash.hta", (project / "splash.hta").read_bytes())
    prepare_stage(stage)
    for name in ("manifest_launcher.py", r"app\__init__.py", r"app\routes\load.py"):
        source = stage / name
        py_compile.compile(str(source), cfile=str(source) + "c", doraise=True)
        source.unlink()
    wheel = stage / "packages" / "test.whl"
    wheel.parent.mkdir(parents=True)
    with zipfile.ZipFile(wheel, "w"):
        pass
    source = project / "fixture-version.py"
    source.write_text(f'APP_VERSION = "{packed_version}"\nprint(APP_VERSION)\n', encoding="utf-8")
    py_compile.compile(str(source), cfile=str(stage / "app" / "version.pyc"), doraise=True)
    archive = project / "fixture.zip"
    with zipfile.ZipFile(archive, "w") as out:
        for file in stage.rglob("*"):
            if file.is_file():
                out.write(file, file.relative_to(stage).as_posix())
    script = r"""
param([string]$ProjectRoot, [string]$PackageName)
if (-not $ProjectRoot) { $ProjectRoot = Split-Path -Parent $PSScriptRoot }
if (-not $PackageName) { $PackageName = 'manifest_offline_compiled_installer_new' }
Copy-Item -LiteralPath (Join-Path $ProjectRoot 'fixture.zip') -Destination (Join-Path $ProjectRoot "build\$PackageName.zip")
"""
    _write(project, r"tools\build_offline_compiled_installer_zip.ps1", script.encode())
    return project


def _run(project: Path) -> subprocess.CompletedProcess:
    env = os.environ.copy()
    env["PYTHONHOME"] = str(RUNTIME)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("PYTHONPATH", None)
    return subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(BUILDER), "-ProjectRoot", str(project)],
        capture_output=True, text=True, env=env, timeout=90,
    )


def test_build_in_path_with_spaces_and_wildcard_characters(tmp_path):
    project = _project(tmp_path)
    build = project / "build"
    build.mkdir()
    stale = build / "manifest_offline_compiled_installer_old.zip"
    stale.write_bytes(b"not a zip")
    os.utime(stale, (4102444800, 4102444800))
    legacy = build / "installer" / "manifest_ou.exe"
    legacy.parent.mkdir()
    legacy.write_bytes(b"legacy")
    result = _run(project)
    assert result.returncode == 0, result.stdout + result.stderr
    installer = project / "build" / "installer" / "manifest_ou_1_2.exe"
    assert installer.read_bytes().startswith(b"MZ")
    assert "1.2" in result.stdout
    result = _run(project)
    assert result.returncode == 0, result.stdout + result.stderr
    assert installer.read_bytes().startswith(b"MZ")
    assert legacy.read_bytes() == b"legacy"
    assert stale.read_bytes() == b"not a zip"


def test_packaged_version_mismatch_aborts_without_overwriting_old_installer(tmp_path):
    project = _project(tmp_path, packed_version="9.8")
    previous = project / "build" / "installer" / "manifest_ou_1_2.exe"
    previous.parent.mkdir(parents=True)
    previous.write_bytes(b"old installer")
    result = _run(project)
    assert result.returncode != 0
    assert "Paketierte Version stimmt nicht" in (result.stdout + result.stderr)
    assert previous.read_bytes() == b"old installer"


def test_missing_python_fails_with_specific_error(tmp_path):
    project = tmp_path / "missing runtime"
    project.mkdir()
    result = _run(project)
    assert result.returncode != 0
    assert "Runtime-Python fehlt" in result.stdout + result.stderr


def test_invalid_version_is_rejected(tmp_path):
    project = _project(tmp_path)
    _write(project, r"app\version.py", b'APP_VERSION = "1.2-invalid"\nprint(APP_VERSION)\n')
    result = _run(project)
    assert result.returncode != 0
    assert "Ungueltige Anwendungsversion" in result.stdout + result.stderr


def test_missing_fresh_zip_never_uses_old_zip(tmp_path):
    project = _project(tmp_path)
    build = project / "build"
    build.mkdir()
    shutil.copy2(project / "fixture.zip", build / "manifest_offline_compiled_installer_old.zip")
    _write(project, r"tools\build_offline_compiled_installer_zip.ps1", b"param($ProjectRoot, $PackageName)\n")
    result = _run(project)
    assert result.returncode != 0
    assert "Frisch erzeugtes compiled ZIP fehlt" in result.stdout + result.stderr


def test_failed_compile_preserves_old_installer(tmp_path):
    project = _project(tmp_path)
    _write(project, r"installer\inno\manifest_offline_setup.iss", b"invalid inno script")
    previous = project / "build" / "installer" / "manifest_ou_1_2.exe"
    previous.parent.mkdir(parents=True)
    previous.write_bytes(b"old installer")
    result = _run(project)
    assert result.returncode != 0
    assert "Inno Setup Build fehlgeschlagen" in result.stdout + result.stderr
    assert previous.read_bytes() == b"old installer"


def test_locked_build_reports_failure(tmp_path):
    project = _project(tmp_path)
    build = project / "build"
    build.mkdir()
    with (build / ".inno_build.lock").open("w"):
        result = _run(project)
    assert result.returncode != 0
    assert "Build-Sperre kann nicht geoeffnet werden" in result.stdout + result.stderr


def test_batch_entry_point_runs_from_another_directory(tmp_path):
    project = _project(tmp_path)
    batch = project / "tools" / "Installer bauen.bat"
    shutil.copy2(ROOT / "tools" / "Installer bauen.bat", batch)
    shutil.copy2(BUILDER, project / "tools" / "build_inno_non_native.ps1")
    _write(project, r"tools\build_inno_offline_setup.ps1", (
        "param([switch]$Nuitka)\n"
        "if (-not $Nuitka) { exit 1 }\n"
        "& (Join-Path $PSScriptRoot 'build_inno_non_native.ps1')\n"
    ).encode())
    env = os.environ.copy()
    env["PYTHONHOME"] = str(RUNTIME)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("PYTHONPATH", None)
    result = subprocess.run(
        f'call "{batch}"', shell=True, cwd=tmp_path, env=env,
        input="\n", capture_output=True, text=True, timeout=90,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "Version erkannt: 1.2" in result.stdout
    assert (project / "build" / "installer" / "manifest_ou_1_2.exe").is_file()


def test_zip_creation_supports_literal_paths(tmp_path):
    stage = tmp_path / "Ordner [Test] & Raum"
    stage.mkdir()
    (stage / "sample.txt").write_text("content", encoding="utf-8")
    output = tmp_path / "Ausgabe [Test] & Raum" / "test.zip"
    output.parent.mkdir()
    script = (
        "param($stage, $output) "
        "Compress-Archive -LiteralPath (Get-ChildItem -LiteralPath $stage -Force | "
        "ForEach-Object { $_.FullName }) -DestinationPath $output -CompressionLevel Optimal"
    )
    script_file = tmp_path / "zip-test.ps1"
    script_file.write_text(script, encoding="utf-8")
    result = subprocess.run(
        ["powershell", "-NoProfile", "-File", str(script_file), str(stage), str(output)],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    with zipfile.ZipFile(output) as archive:
        assert archive.read("sample.txt") == b"content"
