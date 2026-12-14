from __future__ import annotations

import ast
import os
from pathlib import Path
import py_compile
import shutil
import subprocess
import sys
import zipfile

import pytest

from tools.harden_installer_stage import prepare_stage, production_app, production_launcher, production_starter, verify_stage


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def production_stage(tmp_path: Path) -> Path:
    stage = tmp_path / "stage"
    for name in ("manifest_launcher.py", "app/__init__.py", "app/routes/load.py", "start_manifest_prod.bat", "start_manifest_prod.vbs"):
        destination = stage / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, destination)
    prepare_stage(stage)
    for name in ("manifest_launcher.py", "app/__init__.py", "app/routes/load.py"):
        path = stage / name
        py_compile.compile(str(path), cfile=str(path) + "c", doraise=True)
        path.unlink()
    return stage


@pytest.mark.parametrize("environment", ["dev", "development", "production", ""])
def test_packaged_launcher_cannot_skip_license_with_environment(production_stage: Path, tmp_path: Path, environment: str):
    env = os.environ.copy()
    env.update(
        MANIFEST_ENV=environment,
        FLASK_DEBUG="1",
        MANIFEST_RUNTIME_HOME=str(tmp_path),
        MANIFEST_SECRETS_PATH=str(tmp_path / "missing.json"),
        PYTHONPATH=str(ROOT),
        PYTHONDONTWRITEBYTECODE="1",
    )
    bundled_python = ROOT / "runtime" / "python" / "python.exe"
    python = str(bundled_python) if os.name == "nt" and bundled_python.is_file() else sys.executable
    result = subprocess.run(
        [python, "-B", "-c", (
            "import runpy, socket, sys\n"
            "_orig = socket.socket.connect_ex\n"
            "def _ce(self, address):\n"
            "    if tuple(address)[:2] == ('127.0.0.1', 5000):\n"
            "        return 1\n"
            "    return _orig(self, address)\n"
            "socket.socket.connect_ex = _ce\n"
            "runpy.run_path(sys.argv[1])\n"
        ), str(production_stage / "manifest_launcher.pyc")],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode != 0
    assert "Secrets-Datei fehlt" in result.stderr
    assert "Lizenz- und Secrets-Prüfung übersprungen" not in result.stdout


def test_production_stage_is_verified_and_debug_route_removed(production_stage: Path):
    verify_stage(production_stage, ROOT, installer=False)
    starter = (production_stage / "start_manifest_prod.bat").read_text(encoding="utf-8")
    assert "--dev" not in starter
    assert 'set "MANIFEST_ENV=production"' in starter
    assert "call :provision_runtime_secrets" in starter


def test_production_app_factory_rejects_unlicensed_entry_and_forces_environment(monkeypatch):
    source = production_app((ROOT / "app" / "__init__.py").read_text(encoding="utf-8"))
    tree = ast.parse(source)
    factory = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "create_app")
    factory.body = factory.body[:4] + [ast.parse('return os.environ["MANIFEST_ENV"], os.environ["FLASK_DEBUG"]').body[0]]
    namespace: dict[str, object] = {"os": os}
    exec(compile(ast.fix_missing_locations(ast.Module(body=[factory], type_ignores=[])), "<factory-test>", "exec"), namespace)
    create_app = namespace["create_app"]
    assert callable(create_app)
    main = sys.modules["__main__"]
    monkeypatch.delattr(main, "_MANIFEST_LICENSE_VALIDATED", raising=False)
    monkeypatch.setenv("MANIFEST_ENV", "dev")
    monkeypatch.setenv("FLASK_DEBUG", "1")
    with pytest.raises(RuntimeError, match="Lizenzpruefung"):
        create_app()
    monkeypatch.setattr(main, "_MANIFEST_LICENSE_VALIDATED", True, raising=False)
    assert create_app() == ("production", "0")


def test_packaged_launcher_calls_license_validator_in_production_mode(production_stage: Path, tmp_path: Path):
    secrets = tmp_path / "secrets.json"
    secrets.write_text(
        '{"runtime_state_key":"test-key","admin_password_hash":"test-hash",'
        '"license_key":"test-license"}',
        encoding="utf-8",
    )
    script = """
import os, runpy, sys, types
def module(name):
    value = types.ModuleType(name)
    sys.modules[name] = value
    return value
module("waitress").serve = lambda *args, **kwargs: None
app = module("app")
app.__path__ = []
app.create_app = lambda: None
security = module("app.security")
security.__path__ = []
credentials = module("app.security.credentials")
credentials.get_default_secrets_path = lambda: os.environ["MANIFEST_SECRETS_PATH"]
credentials.get_runtime_home_dir = lambda: os.environ["MANIFEST_RUNTIME_HOME"]
credentials.random_secret_key = lambda: "test-secret"
module("app.security.hardware_fingerprint").get_machine_fingerprint = lambda: "test-machine"
calls = []
def validate(key, machine_fingerprint):
    calls.append((key, machine_fingerprint))
    return True, "ok", {"hwfp": "test-machine", "tier": "Unbegrenzt"}
module("app.security.license").validate_license_key = validate
helpers = module("app.helpers")
helpers.__path__ = []
module("app.helpers.runtime_control").should_shutdown = lambda **kwargs: (False, "")

class _NoopGuard:
    name = "test-mutex"
    acquired = True
    def acquire(self):
        return True
    def describe_existing(self):
        return "test"
    def release(self):
        pass

single = module("app.helpers.single_instance")
single.acquire_instance_guard = lambda scope=None: _NoopGuard()
single.handoff_to_existing_instance = lambda *args, **kwargs: 0
single.is_manifest_health_ok = lambda *args, **kwargs: True

import socket
_orig_connect_ex = socket.socket.connect_ex
def _connect_ex(self, address):
    if tuple(address)[:2] == ('127.0.0.1', 5000):
        return 1
    return _orig_connect_ex(self, address)
socket.socket.connect_ex = _connect_ex

try:
    runpy.run_path(sys.argv[1])
except SystemExit:
    pass
print(os.environ["MANIFEST_ENV"], os.environ["FLASK_DEBUG"], len(calls))
"""
    env = os.environ.copy()
    env.update(
        MANIFEST_ENV="dev",
        FLASK_DEBUG="1",
        MANIFEST_RUNTIME_HOME=str(tmp_path),
        MANIFEST_SECRETS_PATH=str(secrets),
        PYTHONDONTWRITEBYTECODE="1",
    )
    result = subprocess.run(
        [sys.executable, "-B", "-c", script, str(production_stage / "manifest_launcher.pyc")],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert "production 0 1" in result.stdout


@pytest.mark.parametrize("case", ["valid", "wrong-machine", "expired", "bad-signature"])
def test_packaged_launcher_checks_signed_license(production_stage: Path, tmp_path: Path, case: str):
    script = """
import base64, datetime as dt, json, os, runpy, sys, types
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import app
import app.security.hardware_fingerprint as hardware
import app.security.license as licensing

class _NoopGuard:
    name = "test-mutex"
    acquired = True
    def acquire(self):
        return True
    def describe_existing(self):
        return "test"
    def release(self):
        pass

single = types.ModuleType("app.helpers.single_instance")
single.acquire_instance_guard = lambda scope=None: _NoopGuard()
single.handoff_to_existing_instance = lambda *args, **kwargs: 0
single.is_manifest_health_ok = lambda *args, **kwargs: True
sys.modules["app.helpers.single_instance"] = single

import socket
_orig_connect_ex = socket.socket.connect_ex
def _connect_ex(self, address):
    if tuple(address)[:2] == ('127.0.0.1', 5000):
        return 1
    return _orig_connect_ex(self, address)
socket.socket.connect_ex = _connect_ex

private_key = Ed25519PrivateKey.generate()
licensing.load_public_key = lambda: private_key.public_key()
hardware.get_machine_fingerprint = lambda: "a" * 64
now = dt.datetime.now(dt.timezone.utc)
payload = {
    "customer": "Test",
    "hwfp": ("b" if sys.argv[2] == "wrong-machine" else "a") * 64,
    "tier": "3 Monate",
    "nbf": (now - dt.timedelta(days=2)).isoformat(),
    "exp": (now + dt.timedelta(days=-1 if sys.argv[2] == "expired" else 1)).isoformat(),
}
b64 = lambda data: base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")
encoded = b64(json.dumps(payload, separators=(",", ":")).encode())
signature = private_key.sign(encoded.encode())
if sys.argv[2] == "bad-signature":
    signature = bytes([signature[0] ^ 1]) + signature[1:]
license_key = "MFS2." + encoded + "." + b64(signature)
with open(os.environ["MANIFEST_SECRETS_PATH"], "w", encoding="utf-8") as file:
    json.dump({"runtime_state_key": "test-key", "admin_password_hash": "test-hash",
               "license_key": license_key}, file)
app.create_app = lambda: None
rejected = None
try:
    runpy.run_path(sys.argv[1])
except RuntimeError as error:
    rejected = error
except SystemExit:
    # Der Port-Check kann den Prozess regulär beenden (Port bereits belegt).
    pass
if rejected is not None:
    print("REJECTED:", rejected)
else:
    print("ACCEPTED:", os.environ["MANIFEST_ENV"])
"""
    env = os.environ.copy()
    env.update(
        MANIFEST_ENV="dev",
        FLASK_DEBUG="1",
        MANIFEST_RUNTIME_HOME=str(tmp_path),
        MANIFEST_SECRETS_PATH=str(tmp_path / "test-secrets.json"),
        PYTHONPATH=str(ROOT),
        PYTHONDONTWRITEBYTECODE="1",
    )
    bundled_python = ROOT / "runtime" / "python" / "python.exe"
    python = str(bundled_python) if os.name == "nt" and bundled_python.is_file() else sys.executable
    result = subprocess.run(
        [python, "-B", "-c", script, str(production_stage / "manifest_launcher.pyc"), case],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    assert ("ACCEPTED: production" if case == "valid" else "REJECTED: Lizenzpruefung fehlgeschlagen") in result.stdout


def test_rejects_unhardened_launcher(production_stage: Path):
    py_compile.compile(
        str(ROOT / "manifest_launcher.py"),
        cfile=str(production_stage / "manifest_launcher.pyc"),
        doraise=True,
    )
    with pytest.raises(ValueError, match="Unverified production bytecode"):
        verify_stage(production_stage, ROOT, installer=False)


def test_rejects_unhardened_application_factory(production_stage: Path):
    py_compile.compile(
        str(ROOT / "app" / "__init__.py"),
        cfile=str(production_stage / "app" / "__init__.pyc"),
        doraise=True,
    )
    with pytest.raises(ValueError, match="Unverified production bytecode"):
        verify_stage(production_stage, ROOT, installer=False)


def test_rejects_modified_installer_secret_provisioner(production_stage: Path):
    provisioner = production_stage / "tools" / "license" / "provision_runtime_secrets.py"
    provisioner.parent.mkdir(parents=True)
    provisioner.write_text("changed", encoding="utf-8")
    with pytest.raises(ValueError, match="Unverified installer secrets provisioner"):
        verify_stage(production_stage, ROOT, installer=True)


@pytest.mark.parametrize(
    "relative",
    [
        "setup_start_manifest.bat",
        "tools/dev.py",
        "migrations/list_tables.pyc",
        "app/routes/debug_helper.pyc",
        "runtime/python/Scripts/flask.exe",
        "secret.key",
    ],
)
def test_rejects_internal_tools_and_private_key_files(production_stage: Path, relative: str):
    path = production_stage / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("fixture", encoding="utf-8")
    with pytest.raises(ValueError):
        verify_stage(production_stage, ROOT, installer=False)


def test_rejects_private_key_inside_wheel(production_stage: Path):
    wheel = production_stage / "packages" / "fixture.whl"
    wheel.parent.mkdir()
    with zipfile.ZipFile(wheel, "w") as archive:
        archive.writestr("package/secret.key", "fixture")
    with pytest.raises(ValueError, match="Private key file in wheel"):
        verify_stage(production_stage, ROOT, installer=False)


def test_rejects_private_pem_content_without_private_filename(production_stage: Path):
    path = production_stage / "app" / "data.txt"
    path.write_text(
        "-----BEGIN PRIVATE KEY-----\n" + "A" * 64 + "\n-----END PRIVATE KEY-----\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Private key material"):
        verify_stage(production_stage, ROOT, installer=False)


def test_rejects_private_pem_escaped_in_json(production_stage: Path):
    path = production_stage / "app" / "data.json"
    path.write_text(
        '{"key":"-----BEGIN PRIVATE KEY-----\\n' + "A" * 64 + '\\n-----END PRIVATE KEY-----"}',
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="Private key material"):
        verify_stage(production_stage, ROOT, installer=False)


def test_changed_development_branch_fails_closed():
    source = (ROOT / "manifest_launcher.py").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="launcher license branch"):
        production_launcher(source.replace("if not _IS_DEV:", "if _IS_DEV:"))
    starter = (ROOT / "start_manifest_prod.bat").read_text(encoding="utf-8")
    with pytest.raises(ValueError, match="starter development option"):
        production_starter(starter.replace('if /i "%1"=="--dev"', 'if /i "%1"=="--developer"'))
