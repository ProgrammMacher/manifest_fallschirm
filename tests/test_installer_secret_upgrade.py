from __future__ import annotations

import json
import ast
import base64
import datetime as dt
import hashlib
import hmac
import os
from pathlib import Path

import pytest

from installer.inno import provision_runtime_secrets as provisioner


@pytest.fixture
def license_validation(monkeypatch):
    fingerprint = "a" * 64
    monkeypatch.setattr(provisioner.initial, "get_machine_fingerprint", lambda: fingerprint)
    monkeypatch.setattr(
        provisioner.initial, "validate_license_key",
        lambda key, machine_fingerprint: (
            key == "valid", "ungueltig",
            {"hwfp": fingerprint, "tier": "Unbegrenzt", "exp": None} if key == "valid" else None,
        ),
    )
    return fingerprint


@pytest.fixture
def config(license_validation):
    data = {
        "license_key": "valid",
        "license_hwfp": license_validation,
        "machine_fingerprint": license_validation,
        "license_exp": None,
        "license_tier": "Unbegrenzt",
        "admin_password_hash": "pbkdf2:sha256:260000$salt$" + "ab" * 32,
        "db_admin_password_hash": "pbkdf2:sha256:260000$other$" + "cd" * 32,
        "secret_key": "existing-secret",
        "runtime_state_key": "existing-state-key",
        "extra": {"future": [1, "preserve"]},
    }
    data["runtime_state_sig"] = provisioner._runtime_signature(data)
    return data


def _write(target: Path, data: dict) -> bytes:
    target.parent.mkdir(parents=True, exist_ok=True)
    raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
    target.write_bytes(raw)
    return raw


def test_new_install_creates_credentials_without_overwriting_existing(license_validation, tmp_path, monkeypatch):
    for key, value in {
        "MANIFEST_INSTALL_LICENSE_KEY": "valid",
        "MANIFEST_INSTALL_ADMIN_PASSWORD": "admin-password",
        "MANIFEST_INSTALL_ADMIN_PASSWORD_CONFIRM": "admin-password",
        "MANIFEST_INSTALL_DB_ADMIN_PASSWORD": "db-password",
        "MANIFEST_INSTALL_DB_ADMIN_PASSWORD_CONFIRM": "db-password",
    }.items():
        monkeypatch.setenv(key, value)
    target = tmp_path / "secrets" / "auth_config.json"
    provisioner.provision(target)
    result = json.loads(target.read_text(encoding="utf-8"))
    assert result["license_key"] == "valid"
    assert result["machine_fingerprint"] == license_validation
    assert result["admin_password_hash"] != "admin-password"
    assert result["secret_key"] and result["runtime_state_key"]
    assert not list(target.parent.glob("*.bak*"))


def test_upgrade_preserves_complete_config_byte_for_byte(config, tmp_path):
    target = tmp_path / "auth_config.json"
    original = _write(target, config)
    provisioner.provision(target)
    assert target.read_bytes() == original
    assert not list(tmp_path.glob("*.bak*"))


def test_upgrade_adds_missing_nonsecurity_fields_and_backs_up(config, tmp_path):
    del config["license_tier"]
    del config["license_exp"]
    target = tmp_path / "auth_config.json"
    original = _write(target, config)
    old_backup = target.with_name(target.name + ".bak")
    old_backup.write_bytes(b"existing backup")
    provisioner.provision(target)
    result = json.loads(target.read_text(encoding="utf-8"))
    assert result == {**config, "license_tier": "Unbegrenzt", "license_exp": None}
    assert old_backup.read_bytes() == b"existing backup"
    assert target.with_name(target.name + ".bak.1").read_bytes() == original


@pytest.mark.parametrize(
    "damage", ["json", "duplicate", "missing-license", "invalid-license", "missing-hash",
               "bad-hash", "missing-key", "wrong-machine", "bad-signature"],
)
def test_damaged_configuration_fails_without_modifying_it(config, tmp_path, damage):
    target = tmp_path / "auth_config.json"
    if damage == "json":
        original = b'{"license_key":'
        target.write_bytes(original)
    elif damage == "duplicate":
        original = b'{"license_key":"a","license_key":"b"}'
        target.write_bytes(original)
    else:
        if damage == "missing-license":
            del config["license_key"]
        elif damage == "invalid-license":
            config["license_key"] = "invalid"
        elif damage == "missing-hash":
            del config["admin_password_hash"]
        elif damage == "bad-hash":
            config["admin_password_hash"] = "not-a-hash"
        elif damage == "missing-key":
            del config["runtime_state_key"]
        elif damage == "wrong-machine":
            config["machine_fingerprint"] = "b" * 64
        elif damage == "bad-signature":
            config["runtime_state_sig"] = "bad"
        original = _write(target, config)
    with pytest.raises(provisioner.ConfigurationError):
        provisioner.provision(target)
    assert target.read_bytes() == original
    assert not list(tmp_path.glob("*.bak*"))


def test_failed_replace_keeps_original_and_backup(config, tmp_path, monkeypatch):
    del config["license_tier"]
    target = tmp_path / "auth_config.json"
    original = _write(target, config)
    def fail(_target, _temporary):
        raise OSError("simulierter Schreibfehler")
    monkeypatch.setattr(provisioner, "_replace_existing", fail)
    with pytest.raises(OSError, match="simulierter Schreibfehler"):
        provisioner.provision(target)
    assert target.read_bytes() == original
    assert target.with_name(target.name + ".bak").read_bytes() == original
    assert not list(tmp_path.glob(".auth-config-*.tmp"))


def test_failed_backup_keeps_original_untouched(config, tmp_path, monkeypatch):
    del config["license_tier"]
    target = tmp_path / "auth_config.json"
    original = _write(target, config)
    def fail(_target, _raw):
        raise PermissionError("Sicherung verweigert")
    monkeypatch.setattr(provisioner, "_backup", fail)
    with pytest.raises(PermissionError, match="Sicherung verweigert"):
        provisioner.provision(target)
    assert target.read_bytes() == original
    assert not list(tmp_path.glob(".auth-config-*.tmp"))


@pytest.mark.skipif(os.name != "nt", reason="Windows-Ersetzungsverhalten")
def test_original_is_restored_if_windows_moves_it_before_failure(config, tmp_path, monkeypatch):
    del config["license_tier"]
    target = tmp_path / "auth_config.json"
    original = _write(target, config)
    def fail_after_move(source, _temporary, rollback):
        os.replace(source, rollback)
        raise OSError("Ersetzen fehlgeschlagen")
    monkeypatch.setattr(provisioner, "_windows_replace", fail_after_move)
    with pytest.raises(OSError, match="Ersetzen fehlgeschlagen"):
        provisioner.provision(target)
    assert target.read_bytes() == original
    assert target.with_name(target.name + ".bak").read_bytes() == original


@pytest.mark.skipif(os.name != "nt", reason="Windows-Ersetzungsverhalten")
def test_cleanup_failure_warns_without_undoing_successful_migration(config, tmp_path, monkeypatch, capsys):
    del config["license_tier"]
    target = tmp_path / "auth_config.json"
    original = _write(target, config)
    unlink = Path.unlink
    def fail_cleanup(path, *args, **kwargs):
        if (path.parent == tmp_path and path.name.startswith(".auth-config-rollback-")
                and "license_tier" in json.loads(target.read_text(encoding="utf-8"))):
            raise OSError("Aufraeumen fehlgeschlagen")
        return unlink(path, *args, **kwargs)
    monkeypatch.setattr(Path, "unlink", fail_cleanup)
    provisioner.provision(target)
    assert json.loads(target.read_text(encoding="utf-8"))["license_tier"] == "Unbegrenzt"
    assert target.with_name(target.name + ".bak").read_bytes() == original
    assert "Aufraeumen fehlgeschlagen" in capsys.readouterr().err


@pytest.mark.skipif(os.name != "nt", reason="Windows-Dateisperre")
def test_existing_config_is_locked_against_concurrent_writes(config, tmp_path):
    target = tmp_path / "auth_config.json"
    original = _write(target, config)
    with provisioner._open_existing(target):
        with pytest.raises(PermissionError):
            target.open("wb")
    assert target.read_bytes() == original


def test_state_signature_matches_existing_launcher(config):
    root = Path(__file__).resolve().parents[1]
    source = (root / "manifest_launcher.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    functions: list[ast.stmt] = [
        node for node in tree.body if isinstance(node, ast.FunctionDef)
        and node.name in ("_runtime_state_payload", "_runtime_state_signature")
    ]
    namespace: dict[str, object] = {"json": json, "hashlib": hashlib, "hmac": hmac}
    exec(compile(ast.Module(body=functions, type_ignores=[]), "<launcher>", "exec"), namespace)
    signature = namespace["_runtime_state_signature"]
    assert callable(signature)
    assert signature(config) == provisioner._runtime_signature(config)


@pytest.mark.parametrize("case", ["valid", "wrong-machine", "expired", "bad-signature"])
def test_existing_signed_license_validation(config, tmp_path, monkeypatch, case):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from app.security import license as licensing

    private = Ed25519PrivateKey.generate()
    fingerprint = "a" * 64
    monkeypatch.setattr(licensing, "load_public_key", lambda: private.public_key())
    monkeypatch.setattr(provisioner.initial, "validate_license_key", licensing.validate_license_key)
    monkeypatch.setattr(provisioner.initial, "get_machine_fingerprint", lambda: fingerprint)
    now = dt.datetime.now(dt.timezone.utc)
    payload = {
        "tier": "3 Monate",
        "hwfp": ("b" if case == "wrong-machine" else "a") * 64,
        "nbf": (now - dt.timedelta(days=2)).isoformat(),
        "exp": (now + dt.timedelta(days=-1 if case == "expired" else 1)).isoformat(),
    }
    b64 = lambda data: base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")
    encoded = b64(json.dumps(payload, separators=(",", ":")).encode())
    signature = private.sign(encoded.encode())
    if case == "bad-signature":
        signature = bytes([signature[0] ^ 1]) + signature[1:]
    config["license_key"] = "MFS2." + encoded + "." + b64(signature)
    config["runtime_state_sig"] = provisioner._runtime_signature(config)
    target = tmp_path / "auth_config.json"
    original = _write(target, config)
    if case == "valid":
        provisioner.provision(target)
    else:
        with pytest.raises(provisioner.ConfigurationError, match="Lizenz ist ungueltig"):
            provisioner.provision(target)
    assert target.read_bytes() == original
