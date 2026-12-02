from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import zipfile

import pytest

from tools.harden_installer_stage import NATIVE_FILES, native_starter, native_vbs


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "test_installer_build_integration.py"
spec = importlib.util.spec_from_file_location("installer_build_fixtures", FIXTURE)
assert spec is not None and spec.loader is not None
fixtures = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fixtures)

pytestmark = pytest.mark.skipif(
    os.name != "nt" or not fixtures.ISCC.exists() or not (fixtures.RUNTIME / "python.exe").exists(),
    reason="Windows, Inno Setup and the portable Python runtime are required",
)


def test_early_failure_still_reports_duration(tmp_path: Path) -> None:
    result = subprocess.run(
        ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(fixtures.BUILDER),
         "-ProjectRoot", str(tmp_path), "-Nuitka"],
        capture_output=True, text=True, timeout=30,
    )
    assert result.returncode != 0
    assert re.search(r"Gesamtdauer: \d{2,}:\d{2}:\d{2}", result.stdout)
    assert "[8/8] Fertig" not in result.stdout


@pytest.mark.parametrize("configured", [False, True])
def test_native_inno_build_and_failed_rebuild_preserves_installer(tmp_path: Path, configured: bool) -> None:
    project = fixtures._project(tmp_path)
    stage = project / "fixture-stage"
    (stage / "manifest_launcher.pyc").unlink()
    (stage / "app" / "routes" / "load.pyc").unlink()
    (stage / "start_manifest_prod.bat").write_text(
        native_starter((project / "start_manifest_prod.bat").read_text(encoding="utf-8")), encoding="utf-8"
    )
    (stage / "start_manifest_prod.vbs").write_text(
        native_vbs((project / "start_manifest_prod.vbs").read_text(encoding="utf-8")), encoding="utf-8"
    )
    names = NATIVE_FILES
    for name in names:
        path = stage / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"MZ test artifact")
    manifest = {"nuitka": "4.2", "files": {
        name: hashlib.sha256((stage / name).read_bytes()).hexdigest() for name in names
    }}
    (stage / "native-build-manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with zipfile.ZipFile(project / "fixture.zip", "w") as archive:
        for path in stage.rglob("*"):
            if path.is_file():
                archive.write(path, path.relative_to(stage).as_posix())
    script = (
        "param([string]$ProjectRoot, [string]$PackageName, [switch]$Nuitka)\n"
        "if (-not $Nuitka) { throw 'native flag missing' }\n"
        "if ($env:VERIFY_TOOLCHAIN -eq '1') {\n"
        "  if ($env:MANIFEST_NUITKA_PYTHON -ne $env:EXPECTED_NUITKA_PYTHON) { throw 'wrong toolchain Python' }\n"
        "  if ($env:MANIFEST_NUITKA_COMPILER -ne $env:EXPECTED_NUITKA_COMPILER) { throw 'wrong compiler' }\n"
        "  if ($env:EXPECTED_NUITKA_COMPILER -eq 'zig' -and -not (Get-Command zig.exe -ErrorAction SilentlyContinue)) { throw 'Zig path missing' }\n"
        "}\n"
        "Write-Host '[1/8] Runtime vorbereiten'\n"
        "Write-Host '[2/8] Launcher kompilieren'\n"
        "Write-Host '[3/8] Lizenzmodul kompilieren'\n"
        "Write-Host '[4/8] Hardware-Fingerprint kompilieren'\n"
        "Write-Host \"[5/8] Staging pr$([char]0x00FC)fen\"\n"
        "Write-Host '[6/8] ZIP erzeugen'\n"
        "Copy-Item -LiteralPath (Join-Path $ProjectRoot 'fixture.zip') "
        "-Destination (Join-Path $ProjectRoot \"build\\$PackageName.zip\")\n"
    )
    (project / "tools" / "build_offline_compiled_installer_zip.ps1").write_text(script, encoding="utf-8")
    builder_text = fixtures.BUILDER.read_text(encoding="utf-8")
    marker = "        $issFile = $stagedIss"
    assert builder_text.count(marker) == 1
    builder_text = builder_text.replace(
        marker, "        Copy-Item -LiteralPath $stagedIss -Destination (Join-Path $ProjectRoot 'generated.iss')\n" + marker
    )
    (project / "tools" / "build_inno_offline_setup.ps1").write_text(builder_text, encoding="utf-8")
    shutil.copy2(ROOT / "tools" / "Installer bauen.bat", project / "tools" / "Installer bauen.bat")
    env = os.environ.copy()
    env["PYTHONHOME"] = str(fixtures.RUNTIME)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("PYTHONPATH", None)
    env.pop("MANIFEST_NUITKA_PYTHON", None)
    env.pop("MANIFEST_NUITKA_COMPILER", None)
    env["LOCALAPPDATA"] = str(tmp_path / "local")
    env["VERIFY_TOOLCHAIN"] = "1"
    toolchain = Path(env["LOCALAPPDATA"]) / "MANIFeST-Build" / "py314"
    (toolchain / "Scripts").mkdir(parents=True)
    (toolchain / "Scripts" / "python.exe").touch()
    zig = toolchain / "Lib" / "site-packages" / "ziglang" / "zig.exe"
    zig.parent.mkdir(parents=True)
    zig.touch()
    if configured:
        env["MANIFEST_NUITKA_PYTHON"] = str(tmp_path / "custom-python.exe")
        env["MANIFEST_NUITKA_COMPILER"] = "msvc"
        env["EXPECTED_NUITKA_PYTHON"] = env["MANIFEST_NUITKA_PYTHON"]
        env["EXPECTED_NUITKA_COMPILER"] = "msvc"
    else:
        env["EXPECTED_NUITKA_PYTHON"] = str(toolchain / "Scripts" / "python.exe")
        env["EXPECTED_NUITKA_COMPILER"] = "zig"
    command = [
        "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(fixtures.BUILDER),
        "-ProjectRoot", str(project), "-Nuitka",
    ]
    batch = project / "tools" / "Installer bauen.bat"
    result = subprocess.run(
        f'call "{batch}"', shell=True, cwd=tmp_path, env=env,
        input="\n", capture_output=True, text=True, timeout=120,
    )
    assert result.returncode == 0, result.stdout[-12000:] + result.stderr
    assert "Installer erfolgreich erstellt." in result.stdout
    assert "Beliebige Taste druecken zum Schliessen" in result.stdout
    assert "Buildausgabe dauert lang. Vorgang nicht unterbrechen." in result.stdout
    positions = [result.stdout.index(f"[{number}/8]") for number in range(1, 9)]
    assert positions == sorted(positions)
    assert re.search(r"Gesamtdauer: \d{2,}:\d{2}:\d{2}", result.stdout)
    generated = (project / "generated.iss").read_text(encoding="utf-8")
    calls = generated.split("procedure CurStepChanged(CurStep: TSetupStep);", 1)[1]
    for name in NATIVE_FILES:
        installed_name = name.replace("/", "\\")
        bytecode = ("manifest_launcher.pyc" if name == "manifest_launcher.exe" else
                    installed_name.replace(".cp314-win_amd64.pyd", ".pyc"))
        assert f"VerifyNativeFile('{installed_name}'," in calls
        assert f"DeleteObsoleteBytecode('{bytecode}');" in calls
    assert calls.rindex("VerifyNativeFile(") < calls.index("DeleteObsoleteBytecode(")
    installer = project / "build" / "installer" / "manifest_ou_1_2.exe"
    previous = installer.read_bytes()
    assert previous.startswith(b"MZ")
    (project / "installer" / "inno" / "manifest_offline_setup.iss").write_text("invalid", encoding="utf-8")
    env.pop("VERIFY_TOOLCHAIN")
    result = subprocess.run(command, capture_output=True, text=True, env=env, timeout=120)
    assert result.returncode != 0
    assert "[8/8] Fertig" not in result.stdout
    assert re.search(r"Gesamtdauer: \d{2,}:\d{2}:\d{2}", result.stdout)
    assert installer.read_bytes() == previous


def test_batch_failure_reports_error_and_waits(tmp_path: Path) -> None:
    project = fixtures._project(tmp_path)
    batch = project / "tools" / "Installer bauen.bat"
    shutil.copy2(ROOT / "tools" / "Installer bauen.bat", batch)
    (project / "tools" / "build_inno_offline_setup.ps1").write_text("exit 7\n", encoding="utf-8")
    process = subprocess.Popen(
        f'call "{batch}"', shell=True, cwd=tmp_path,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            process.wait(timeout=3)
    finally:
        stdout, stderr = process.communicate(input="\n", timeout=30)
    assert process.returncode == 7, stderr
    assert "Installer-Erstellung fehlgeschlagen." in stdout
    assert "Beliebige Taste druecken zum Schliessen" in stdout


@pytest.mark.skipif(not os.environ.get("MANIFEST_TEST_NATIVE_ZIP"), reason="requires an actual native package")
def test_real_native_package_compiles_into_inno_installer(tmp_path: Path) -> None:
    project = fixtures._project(tmp_path)
    shutil.copy2(os.environ["MANIFEST_TEST_NATIVE_ZIP"], project / "fixture.zip")
    (project / "app" / "version.py").write_bytes((ROOT / "app" / "version.py").read_bytes())
    script = (
        "param([string]$ProjectRoot, [string]$PackageName, [switch]$Nuitka)\n"
        "if (-not $Nuitka) { throw 'native flag missing' }\n"
        "Copy-Item -LiteralPath (Join-Path $ProjectRoot 'fixture.zip') "
        "-Destination (Join-Path $ProjectRoot \"build\\$PackageName.zip\")\n"
    )
    (project / "tools" / "build_offline_compiled_installer_zip.ps1").write_text(script, encoding="utf-8")
    env = os.environ.copy()
    env["PYTHONHOME"] = str(fixtures.RUNTIME)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("PYTHONPATH", None)
    command = [
        "powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(fixtures.BUILDER),
        "-ProjectRoot", str(project), "-Nuitka",
    ]
    result = subprocess.run(command, capture_output=True, text=True, env=env, timeout=600)
    assert result.returncode == 0, result.stdout[-12000:] + result.stderr
    installers = list((project / "build" / "installer").glob("*.exe"))
    assert len(installers) == 1
    with installers[0].open("rb") as installer:
        assert installer.read(2) == b"MZ"
