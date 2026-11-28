from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
from contextlib import contextmanager

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT))

from tools.license import install_runtime_secrets as initial


class ConfigurationError(ValueError):
    pass


def _object_without_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ConfigurationError("Die Konfiguration enthaelt doppelte JSON-Felder.")
        result[key] = value
    return result


def _reject_constant(_value):
    raise ConfigurationError("Die Konfiguration enthaelt ungueltige JSON-Zahlen.")


def _read_configuration(raw: bytes) -> dict:
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_object_without_duplicates,
                          parse_constant=_reject_constant)
    except (UnicodeError, json.JSONDecodeError) as exc:
        raise ConfigurationError("Die Konfiguration ist beschaedigt oder kein gueltiges JSON.") from exc
    if not isinstance(data, dict):
        raise ConfigurationError("Die Konfiguration muss ein JSON-Objekt sein.")
    return data


def _runtime_signature(data: dict) -> str:
    state = {
        "license_key": str(data.get("license_key", "")),
        "license_hwfp": str(data.get("license_hwfp", "")),
        "machine_fingerprint": str(data.get("machine_fingerprint", "")),
        "last_validated_utc": str(data.get("last_validated_utc", "")),
        "clock_tamper_locked": bool(data.get("clock_tamper_locked", False)),
        "clock_tamper_reason": str(data.get("clock_tamper_reason", "")),
    }
    payload = json.dumps(state, separators=(",", ":"), sort_keys=True).encode("utf-8")
    return hmac.new(data["runtime_state_key"].encode("utf-8"), payload, hashlib.sha256).hexdigest()


def _valid_password_hash(value: str) -> bool:
    parts = value.split("$")
    if len(parts) != 3 or not parts[1] or not re.fullmatch(r"[0-9a-fA-F]+", parts[2]):
        return False
    method = parts[0].split(":")
    try:
        if method[0] == "pbkdf2" and 1 <= len(method) <= 3:
            algorithm = method[1] if len(method) >= 2 else "sha256"
            if len(method) == 3 and int(method[2]) <= 0:
                return False
            return len(parts[2]) == hashlib.new(algorithm).digest_size * 2
        if method == ["scrypt"]:
            return len(parts[2]) == 128
        if method[0] == "scrypt" and len(method) == 4:
            n, r, p = (int(value) for value in method[1:])
            return n > 1 and n & (n - 1) == 0 and r > 0 and p > 0 and len(parts[2]) == 128
    except ValueError:
        return False
    return False


def _validate_and_extend(data: dict) -> dict:
    required = (
        "license_key", "license_hwfp", "machine_fingerprint",
        "admin_password_hash", "db_admin_password_hash", "secret_key", "runtime_state_key",
    )
    for key in required:
        if not isinstance(data.get(key), str) or not data[key].strip():
            raise ConfigurationError(f"Sicherheitsrelevantes Feld fehlt oder ist ungueltig: {key}.")
    for key in ("admin_password_hash", "db_admin_password_hash"):
        if not _valid_password_hash(data[key]):
            raise ConfigurationError(f"Passwort-Hash hat ein ungueltiges Format: {key}.")
    fingerprint = initial.get_machine_fingerprint()
    valid, reason, payload = initial.validate_license_key(data["license_key"], machine_fingerprint=fingerprint)
    if not valid or not payload:
        raise ConfigurationError(f"Die bestehende Lizenz ist ungueltig: {reason}.")
    if (data["license_hwfp"].strip().lower() != fingerprint.lower()
            or data["machine_fingerprint"].strip().lower() != fingerprint.lower()):
        raise ConfigurationError("Die gespeicherte Maschinenbindung stimmt nicht mit diesem Rechner ueberein.")
    signature = data.get("runtime_state_sig", "")
    if not isinstance(signature, str):
        raise ConfigurationError("Der Integritaetsnachweis hat ein ungueltiges Format.")
    if signature and (not re.fullmatch(r"[0-9a-f]{64}", signature)
                      or not hmac.compare_digest(signature, _runtime_signature(data))):
        raise ConfigurationError("Der Integritaetsnachweis der Konfiguration ist ungueltig.")
    updated = data.copy()
    if "license_exp" not in updated:
        updated["license_exp"] = payload.get("exp")
    if "license_tier" not in updated:
        updated["license_tier"] = payload["tier"]
    return updated


@contextmanager
def _open_existing(path: Path):
    if os.name != "nt":
        with path.open("rb") as stream:
            yield stream
        return
    import ctypes
    from ctypes import wintypes
    import msvcrt

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    create.restype = wintypes.HANDLE
    handle = create(str(path), 0x80000000, 0x00000001 | 0x00000004, None, 3, 0x80, None)
    if handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        descriptor = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except BaseException:
        kernel.CloseHandle(handle)
        raise
    with os.fdopen(descriptor, "rb") as stream:
        yield stream


def _backup(path: Path, raw: bytes) -> Path:
    index = 0
    while True:
        suffix = ".bak" if index == 0 else f".bak.{index}"
        backup = path.with_name(path.name + suffix)
        try:
            if os.name == "nt":
                import ctypes
                from ctypes import wintypes
                copy = ctypes.WinDLL("kernel32", use_last_error=True).CopyFileW
                copy.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.BOOL)
                copy.restype = wintypes.BOOL
                if not copy(str(path), str(backup), True):
                    error = ctypes.get_last_error()
                    if error in (80, 183):
                        raise FileExistsError(str(backup))
                    raise ctypes.WinError(error)
            else:
                with backup.open("xb") as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                shutil.copystat(path, backup)
            if backup.read_bytes() != raw:
                raise OSError("Die Sicherung stimmt nicht mit der Originaldatei ueberein.")
            return backup
        except FileExistsError:
            index += 1


def _windows_replace(target: Path, temporary: Path, rollback: Path) -> None:
    import ctypes
    from ctypes import wintypes
    replace = ctypes.WinDLL("kernel32", use_last_error=True).ReplaceFileW
    replace.argtypes = (wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
                        wintypes.DWORD, wintypes.LPVOID, wintypes.LPVOID)
    replace.restype = wintypes.BOOL
    if not replace(str(target), str(temporary), str(rollback), 0, None, None):
        raise ctypes.WinError(ctypes.get_last_error())


def _replace_existing(target: Path, temporary: Path) -> None:
    if os.name != "nt":
        shutil.copymode(target, temporary)
        os.replace(temporary, target)
        return
    fd, name = tempfile.mkstemp(prefix=".auth-config-rollback-", suffix=".bak", dir=target.parent)
    os.close(fd)
    rollback = Path(name)
    rollback.unlink()
    try:
        _windows_replace(target, temporary, rollback)
    except OSError:
        if not target.exists() and rollback.exists():
            try:
                os.replace(rollback, target)
            except OSError as restore_error:
                raise OSError(
                    f"Ersetzen und Wiederherstellung fehlgeschlagen; Sicherung erhalten: {rollback}"
                ) from restore_error
        raise
    try:
        rollback.unlink(missing_ok=True)
    except OSError as exc:
        print(f"Warnung: Zusaetzliche Wiederherstellungsdatei konnte nicht entfernt werden: {exc}", file=sys.stderr)


def provision(target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    opened = False
    try:
        existing = _open_existing(target)
        with existing as stream:
            opened = True
            raw = stream.read()
            data = _read_configuration(raw)
            updated = _validate_and_extend(data)
            if updated == data:
                print("Bestehende Runtime-Konfiguration geprueft und unveraendert erhalten.")
                return
            encoded = json.dumps(updated, indent=2, ensure_ascii=False).encode("utf-8")
            _validate_and_extend(_read_configuration(encoded))
            fd, name = tempfile.mkstemp(prefix=".auth-config-", suffix=".tmp", dir=target.parent)
            temporary = Path(name)
            try:
                with os.fdopen(fd, "wb") as out:
                    out.write(encoded)
                    out.flush()
                    os.fsync(out.fileno())
                backup = _backup(target, raw)
                try:
                    _replace_existing(target, temporary)
                except OSError:
                    if not target.exists():
                        try:
                            os.link(backup, target)
                        except OSError as restore_error:
                            raise OSError(
                                f"Wiederherstellung fehlgeschlagen; Sicherung erhalten: {backup}"
                            ) from restore_error
                    raise
                print(f"Runtime-Konfiguration ergaenzt; Sicherung: {backup}")
            finally:
                temporary.unlink(missing_ok=True)
        return
    except FileNotFoundError:
        if opened or target.exists():
            raise

    fd, name = tempfile.mkstemp(prefix=".auth-config-", suffix=".tmp", dir=target.parent)
    os.close(fd)
    temporary = Path(name)
    try:
        result = initial.main(["--secrets-path", str(temporary)])
        if result:
            raise ConfigurationError(f"Neue Runtime-Konfiguration ist ungueltig (Code {result}).")
        _validate_and_extend(_read_configuration(temporary.read_bytes()))
        with temporary.open("rb+") as stream:
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, target)
        print(f"Neue Runtime-Konfiguration erstellt: {target}")
    finally:
        temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Provisioniert oder migriert Installer-Secrets sicher")
    parser.add_argument("--secrets-path", type=Path, required=True)
    parser.add_argument("--error-file", type=Path)
    args = parser.parse_args()
    try:
        provision(args.secrets_path)
    except (ConfigurationError, OSError, ValueError) as exc:
        message = f"Runtime-Konfiguration konnte nicht sicher eingerichtet werden: {exc}"
        print(message, file=sys.stderr)
        if args.error_file:
            args.error_file.write_text(message, encoding="utf-8")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
