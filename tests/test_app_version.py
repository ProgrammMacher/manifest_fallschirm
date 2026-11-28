from __future__ import annotations

import os
from pathlib import Path
import py_compile
import re
import shutil
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("MANIFEST_RUNTIME_HOME", str(tmp_path))
    monkeypatch.setenv("MANIFEST_DB_PATH", str(tmp_path / "manifest.db"))
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("MANIFEST_AUTO_CREATE_DB", "1")
    from app import create_app, db

    app = create_app()
    app.config["TESTING"] = True
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose(close=True)


@pytest.mark.parametrize(
    ("path", "status"),
    [
        ("/pwa/", 200),
        ("/admin/login", 200),
        ("/loads/display", 200),
        ("/loads/display-quer", 200),
        ("/persons/mobile-intake/invalid", 404),
    ],
)
def test_views_share_central_version(app, path, status):
    from app.version import APP_VERSION

    client = app.test_client()
    response = client.get(path)
    assert response.status_code == status
    versions = re.findall(r"Vers\.\s*([0-9.]+)", response.get_data(as_text=True))
    assert versions
    assert set(versions) == {APP_VERSION}

    app.jinja_env.globals["app_version"] = "9.8"
    response = client.get(path)
    assert set(re.findall(r"Vers\.\s*([0-9.]+)", response.get_data(as_text=True))) == {"9.8"}


def test_templates_have_no_hardcoded_display_version():
    templates = ROOT / "app" / "templates"
    matches = []
    for template in templates.rglob("*.html"):
        for line_number, line in enumerate(template.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"\b(?:Vers\.|Version)\s*\d+\.\d+", line, re.IGNORECASE):
                matches.append(f"{template}:{line_number}")
    assert not matches


def test_installer_build_uses_central_version():
    from app.version import APP_VERSION

    version = subprocess.check_output(
        [sys.executable, str(ROOT / "app" / "version.py")], text=True
    ).strip()
    assert version == APP_VERSION
    builder = (ROOT / "tools" / "build_inno_offline_setup.ps1").read_text(encoding="utf-8")
    inno = (ROOT / "installer" / "inno" / "manifest_offline_setup.iss").read_text(encoding="utf-8")
    workflow = (ROOT / ".github" / "workflows" / "build-installer.yml").read_text(encoding="utf-8")
    assert "& $runtimePython -B $versionFile" in builder
    assert "/DMyAppVersion=$appVersion" in builder
    assert "/DInstallerBaseFilename=$installerBaseFilename" in builder
    assert "AppVersion={#MyAppVersion}" in inno
    assert "OutputBaseFilename={#InstallerBaseFilename}" in inno
    assert "app\\version.py" in workflow
    assert "steps.installer.outputs.installer_path" in workflow
    assert "app\\version.pyc" in builder
    assert "app/version.pyc" in workflow


def test_version_module_works_without_source(tmp_path):
    from app.version import APP_VERSION

    compiled = tmp_path / "version.pyc"
    py_compile.compile(str(ROOT / "app" / "version.py"), cfile=str(compiled), doraise=True)
    version = subprocess.check_output([sys.executable, str(compiled)], text=True).strip()
    assert version == APP_VERSION


@pytest.mark.skipif(os.name != "nt", reason="Inno Setup requires Windows")
@pytest.mark.parametrize("override", [None, "9.8"])
def test_inno_compiler_embeds_version_and_filename(tmp_path, override):
    from app.version import APP_VERSION

    compiler = ROOT / "tools" / "inno" / "ISCC.exe"
    if not compiler.exists():
        pytest.skip("Bundled Inno Setup compiler is unavailable")
    stage = tmp_path / "stage"
    output = tmp_path / "output"
    stage.mkdir()
    output.mkdir()
    (stage / "sample.txt").write_text("test", encoding="utf-8")
    icon = stage / "app" / "static" / "img" / "manifest_ou.ico"
    icon.parent.mkdir(parents=True)
    shutil.copyfile(ROOT / "app" / "static" / "img" / "manifest_ou.ico", icon)
    version = override or APP_VERSION
    name = "manifest_ou_" + version.replace(".", "_")
    subprocess.run(
        [
            str(compiler), "/Q", f"/O{output}", f"/DStageDir={stage}",
            f"/DMyAppVersion={version}", f"/DInstallerBaseFilename={name}",
            str(ROOT / "installer" / "inno" / "manifest_offline_setup.iss"),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    exe = output / f"{name}.exe"
    assert exe.is_file()
    product_version = subprocess.check_output(
        ["powershell", "-NoProfile", "-Command", f"(Get-Item -LiteralPath '{exe}').VersionInfo.ProductVersion"],
        text=True,
    ).strip()
    assert product_version == version or product_version.startswith(version + ".")
