from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import zipfile

import pytest

from installer.inno.provision_runtime_secrets import _runtime_signature


ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "runtime" / "python"
ISCC = Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe")
pytestmark = pytest.mark.skipif(
    os.name != "nt" or not ISCC.is_file() or not (RUNTIME / "python.exe").is_file(),
    reason="Windows, Inno Setup and the portable Python runtime are required",
)


@pytest.fixture(scope="module")
def isolated_setup(tmp_path_factory):
    root = tmp_path_factory.mktemp("isolated-secret-setup")
    stage = root / "stage"
    python_dir = stage / "runtime" / "python"
    python_dir.mkdir(parents=True)
    for name in ("python.exe", "python314.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll"):
        shutil.copy2(RUNTIME / name, python_dir / name)
    dlls = python_dir / "DLLs"
    dlls.mkdir()
    for source in (RUNTIME / "DLLs").iterdir():
        if source.suffix.lower() in (".dll", ".pyd"):
            shutil.copy2(source, dlls / source.name)
    lib = RUNTIME / "Lib"
    with zipfile.ZipFile(python_dir / "python314.zip", "w") as archive:
        for source in lib.rglob("*.py"):
            relative = source.relative_to(lib)
            if not any(part in {"site-packages", "test", "tests", "idlelib", "tkinter"} for part in relative.parts):
                archive.write(source, relative.as_posix())
    security = stage / "app" / "security"
    security.mkdir(parents=True)
    (stage / "app" / "__init__.py").write_text("", encoding="utf-8")
    (security / "hardware_fingerprint.py").write_text(
        'def get_machine_fingerprint(): return "a" * 64\n', encoding="utf-8",
    )
    (security / "license.py").write_text(
        'def validate_license_key(key, machine_fingerprint):\n'
        '    return key == "valid", "ungueltig", {"hwfp": "a" * 64, "tier": "Unbegrenzt", "exp": None}\n',
        encoding="utf-8",
    )
    (stage / "app" / "fixture.txt").write_text("fixture", encoding="utf-8")
    license_dir = stage / "tools" / "license"
    license_dir.mkdir(parents=True)
    shutil.copy2(ROOT / "tools" / "license" / "install_runtime_secrets.py", license_dir)
    shutil.copy2(ROOT / "installer" / "inno" / "provision_runtime_secrets.py", license_dir)
    werkzeug = python_dir / "Lib" / "site-packages" / "werkzeug"
    werkzeug.mkdir(parents=True)
    (werkzeug / "__init__.py").write_text("", encoding="utf-8")
    (werkzeug / "security.py").write_text(
        'def generate_password_hash(password, method):\n'
        '    return "pbkdf2:sha256:260000$salt$" + "ab" * 32\n',
        encoding="utf-8",
    )

    original = (ROOT / "installer" / "inno" / "manifest_offline_setup.iss").read_text(encoding="utf-8")
    code = original.split("[Code]", 1)[1]
    old = "Result := ExpandConstant('{commonappdata}\\ManifestFallschirm');"
    assert old in code
    code = code.replace(old, "Result := ParamValue('TESTDATAHOME');", 1)
    boundary = "\nend;\n\nfunction AlternateConfigurationExists"
    assert boundary in code
    code = code.replace(
        boundary,
        "\n  Log('LAYOUT ' + IntToStr(PasswordPage.Edits[3].Top + PasswordPage.Edits[3].Height)"
        " + ' ' + IntToStr(HintHeaderLabel.Top)"
        " + ' ' + IntToStr(HintBodyLabel.Top)"
        " + ' ' + IntToStr(HintBodyLabel.Height)"
        " + ' ' + IntToStr(PasswordPage.Surface.Height));"
        "\n  HintTop := HintBodyLabel.AdjustHeight;"
        "\n  Log('HINT_NEEDED ' + IntToStr(HintBodyLabel.Height));"
        "\n  for I := 0 to 3 do begin"
        "\n    Log('FIELD ' + IntToStr(I) + ' '"
        " + IntToStr(PasswordPage.PromptLabels[I].Top + PasswordPage.PromptLabels[I].Height)"
        " + ' ' + IntToStr(PasswordFrames[I].Top)"
        " + ' ' + IntToStr(PasswordFrames[I].Top + PasswordFrames[I].Height)"
        " + ' ' + IntToStr(PasswordPage.Edits[I].Height));"
        "\n    PasswordEditEnter(PasswordPage.Edits[I]);"
        "\n    Log('FOCUS ' + IntToStr(I) + ' ' + IntToStr(Ord(PasswordFrames[I].Color = clHighlight)));"
        "\n    PasswordEditExit(PasswordPage.Edits[I]);"
        "\n    Log('BLUR ' + IntToStr(I) + ' ' + IntToStr(Ord(PasswordFrames[I].Color = clWindowFrame)));"
        "\n  end;" + boundary,
        1,
    )
    script = (
        "[Setup]\nAppName=Isolated Secrets Setup Test\nAppVersion=1.3\n"
        "DefaultDirName={tmp}\\isolated-secrets-test\nPrivilegesRequired=lowest\n"
        "Uninstallable=no\nCreateUninstallRegKey=no\nDisableProgramGroupPage=yes\nCompression=none\nWizardStyle=modern\n"
        f'OutputDir="{root}"\nOutputBaseFilename=setup-test\n'
        f'\n[Files]\nSource: "{stage}\\*"; DestDir: "{{app}}"; Flags: recursesubdirs createallsubdirs\n'
        "\n[Code]\n" + code
    )
    iss = root / "setup-test.iss"
    iss.write_text(script, encoding="utf-8")
    subprocess.run([str(ISCC), "/Qp", str(iss)], check=True, capture_output=True, timeout=90)

    return root / "setup-test.exe"


def _run_setup(setup: Path, tmp_path: Path, credentials: bool, custom_secrets: Path | None = None):
    env = os.environ.copy()
    env["PYTHONHOME"] = str(tmp_path / "unrelated-python")
    env["PYTHONPATH"] = str(tmp_path / "unrelated-modules")
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    env.pop("MANIFEST_SECRETS_PATH", None)
    env.pop("MANIFEST_RUNTIME_HOME", None)
    if custom_secrets is not None:
        env["MANIFEST_SECRETS_PATH"] = str(custom_secrets)
    args = [
        str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOICONS",
        f"/DIR={tmp_path / 'installed'}", f"/TESTDATAHOME={tmp_path / 'data'}",
        f"/LOG={tmp_path / 'setup.log'}",
    ]
    if credentials:
        args += ["/LICENSEKEY=valid", "/ADMINPASSWORD=admin-password", "/DBADMINPASSWORD=db-password"]
    result = subprocess.run(args, env=env, capture_output=True, text=True, timeout=120)
    log = (tmp_path / "setup.log").read_text(encoding="utf-8-sig")
    return result.returncode, log


def _config():
    data = {
        "license_key": "valid", "license_hwfp": "a" * 64, "machine_fingerprint": "a" * 64,
        "license_exp": None, "license_tier": "Unbegrenzt",
        "admin_password_hash": "pbkdf2:sha256:260000$salt$" + "ab" * 32,
        "db_admin_password_hash": "pbkdf2:sha256:260000$salt$" + "cd" * 32,
        "secret_key": "unchanged", "runtime_state_key": "unchanged-state",
        "custom": {"retained": True},
    }
    data["runtime_state_sig"] = _runtime_signature(data)
    return data


@pytest.mark.parametrize("scenario", ["fresh", "upgrade", "upgrade-missing", "damaged", "invalid-license", "legacy", "custom"])
def test_setup_separates_fresh_upgrade_and_invalid_config(isolated_setup, tmp_path, scenario):
    setup = isolated_setup
    target = tmp_path / "data" / "secrets" / "auth_config.json"
    original = b""
    data = {}
    if scenario in ("legacy", "custom"):
        base = tmp_path / "installed" / "data" if scenario == "legacy" else tmp_path / "custom"
        target = base / "secrets" / "auth_config.json"
        target.parent.mkdir(parents=True)
        original = json.dumps(_config()).encode()
        target.write_bytes(original)
    elif scenario != "fresh":
        target.parent.mkdir(parents=True)
        data = _config()
        if scenario == "upgrade-missing":
            del data["license_tier"]
        if scenario == "invalid-license":
            data["license_key"] = "invalid"
        original = b'{"bad":' if scenario == "damaged" else json.dumps(data).encode()
        target.write_bytes(original)
    code, log = _run_setup(setup, tmp_path, credentials=scenario == "fresh",
                           custom_secrets=target if scenario == "custom" else None)
    if scenario in ("damaged", "invalid-license", "legacy", "custom"):
        assert code != 0, log
        assert target.read_bytes() == original
        assert not (tmp_path / "installed" / "app" / "fixture.txt").exists()
        if scenario in ("legacy", "custom"):
            assert not (tmp_path / "data" / "secrets" / "auth_config.json").exists()
    else:
        assert code == 0, log
        assert (tmp_path / "installed" / "app" / "fixture.txt").is_file()
        if scenario == "upgrade":
            assert target.read_bytes() == original
        elif scenario == "upgrade-missing":
            assert target.with_name(target.name + ".bak").read_bytes() == original
            assert json.loads(target.read_text(encoding="utf-8")) == {**data, "license_tier": "Unbegrenzt"}
        else:
            assert json.loads(target.read_text(encoding="utf-8"))["license_key"] == "valid"


def test_password_layout_has_space_for_retention_hint(isolated_setup, tmp_path):
    code, log = _run_setup(isolated_setup, tmp_path, credentials=True)
    assert code == 0, log
    match = re.search(r"LAYOUT (\d+) (\d+) (\d+) (\d+) (\d+)", log)
    assert match, log
    edit_bottom, header_top, body_top, body_height, surface_height = map(int, match.groups())
    assert edit_bottom < header_top < body_top
    needed = re.search(r"HINT_NEEDED (\d+)", log)
    assert needed, log
    assert 0 < int(needed.group(1)) <= body_height
    assert body_top + body_height <= surface_height
    fields = re.findall(r"FIELD (\d+) (\d+) (\d+) (\d+) (\d+)", log)
    assert len(fields) == 4, log
    previous_bottom = 0
    for index, label_bottom, frame_top, frame_bottom, edit_height in fields:
        assert previous_bottom < int(label_bottom) < int(frame_top) < int(frame_bottom)
        assert int(edit_height) > 0
        assert f"FOCUS {index} 1" in log
        assert f"BLUR {index} 1" in log
        previous_bottom = int(frame_bottom)
    assert previous_bottom < header_top
