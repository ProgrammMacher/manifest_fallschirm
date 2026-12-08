"""Persist one-time migration notices outside the customer database schema."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import tempfile
import threading
from typing import Any


_LOCK = threading.Lock()
_FILENAME = "migration_notice.json"


def _database_key(database_path: str) -> str:
    normalized = os.path.normcase(os.path.realpath(database_path))
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _marker_path(runtime_home: str) -> Path:
    return Path(runtime_home) / "data" / _FILENAME


def _read(path: Path) -> dict[str, Any]:
    try:
        with path.open("r", encoding="utf-8") as source:
            value = json.load(source)
    except FileNotFoundError:
        return {"version": 1, "databases": {}}
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"Migrationsstatus kann nicht gelesen werden: {path}") from exc
    if not isinstance(value, dict) or not isinstance(value.get("databases", {}), dict):
        raise ValueError(f"Ungültiger Migrationsstatus: {path}")
    return value


def _write_atomic(path: Path, value: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=path.parent,
            prefix=".migration_notice_", suffix=".tmp", delete=False,
        ) as output:
            temporary_path = Path(output.name)
            json.dump(value, output, ensure_ascii=False, indent=2, sort_keys=True)
            output.write("\n")
        temporary_path.replace(path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def queue_migration_notice(
    runtime_home: str,
    database_path: str,
    *,
    source_versions: list[str],
    target_versions: list[str],
    applied_revisions: list[str],
    app_version: str,
    report_path: str,
) -> dict[str, Any]:
    """Record a committed migration as pending until the user acknowledges it."""
    path = _marker_path(runtime_home)
    key = _database_key(database_path)
    event_identity = {
        "database_key": key,
        "source_versions": list(source_versions),
        "target_versions": list(target_versions),
        "applied_revisions": list(applied_revisions),
        "app_version": app_version,
    }
    event_id = hashlib.sha256(
        json.dumps(event_identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()
    event = {
        "event_id": event_id,
        "database": os.path.realpath(database_path),
        "source_versions": list(source_versions),
        "target_versions": list(target_versions),
        "applied_revisions": list(applied_revisions),
        "app_version": app_version,
        "report_path": report_path,
    }
    with _LOCK:
        state = _read(path)
        databases = state.setdefault("databases", {})
        entry = databases.setdefault(key, {})
        if event_id in entry.get("acknowledged", []):
            return event
        pending_events = entry.get("pending", [])
        if isinstance(pending_events, dict):
            pending_events = [pending_events]
        if not any(item.get("event_id") == event_id for item in pending_events if isinstance(item, dict)):
            pending_events.append(event)
        entry["pending"] = pending_events
        try:
            _write_atomic(path, state)
        except OSError:
            if event in pending_events:
                pending_events.remove(event)
            if pending_events:
                entry["pending"] = pending_events
            else:
                entry.pop("pending", None)
            if not entry:
                databases.pop(key, None)
            raise
    return event


def get_pending_migration_notice(runtime_home: str, database_path: str) -> dict[str, Any] | None:
    path = _marker_path(runtime_home)
    with _LOCK:
        state = _read(path)
        entry = state.get("databases", {}).get(_database_key(database_path), {})
        pending_events = entry.get("pending", []) if isinstance(entry, dict) else []
        if isinstance(pending_events, dict):
            pending_events = [pending_events]
        if isinstance(pending_events, list):
            return next(
                (dict(item) for item in pending_events if isinstance(item, dict)),
                None,
            )
        return None


def acknowledge_migration_notice(
    runtime_home: str, database_path: str, event_id: str
) -> bool:
    """Clear only the pending event shown to the user; preserve newer events."""
    path = _marker_path(runtime_home)
    key = _database_key(database_path)
    with _LOCK:
        state = _read(path)
        entry = state.get("databases", {}).get(key)
        if not isinstance(entry, dict):
            return False
        pending = entry.get("pending", [])
        if isinstance(pending, dict):
            pending = [pending]
        if not isinstance(pending, list):
            return False
        matching = next(
            (item for item in pending if isinstance(item, dict) and item.get("event_id") == event_id),
            None,
        )
        if matching is None:
            return False
        pending.remove(matching)
        if pending:
            entry["pending"] = pending
        else:
            entry.pop("pending", None)
        acknowledged = entry.setdefault("acknowledged", [])
        if event_id not in acknowledged:
            acknowledged.append(event_id)
        entry["acknowledged"] = acknowledged[-100:]
        if not entry:
            state["databases"].pop(key, None)
        try:
            _write_atomic(path, state)
        except OSError:
            pending.append(matching)
            entry["pending"] = pending
            if event_id in acknowledged:
                acknowledged.remove(event_id)
            if acknowledged:
                entry["acknowledged"] = acknowledged
            else:
                entry.pop("acknowledged", None)
            raise
        return True


def clear_database_migration_notices(runtime_home: str, database_path: str) -> None:
    """Remove stale status only when the new database was created from scratch."""
    path = _marker_path(runtime_home)
    key = _database_key(database_path)
    with _LOCK:
        state = _read(path)
        databases = state.get("databases", {})
        if key not in databases:
            return
        databases.pop(key, None)
        _write_atomic(path, state)


def remove_pending_migration_notice(
    runtime_home: str, database_path: str, event_id: str
) -> bool:
    """Remove a queued event when the database transaction it represents fails."""
    path = _marker_path(runtime_home)
    key = _database_key(database_path)
    with _LOCK:
        state = _read(path)
        entry = state.get("databases", {}).get(key)
        if not isinstance(entry, dict):
            return False
        pending = entry.get("pending", [])
        if isinstance(pending, dict):
            pending = [pending]
        if not isinstance(pending, list):
            return False
        matching = next(
            (item for item in pending if isinstance(item, dict) and item.get("event_id") == event_id),
            None,
        )
        if matching is None:
            return False
        pending.remove(matching)
        if pending:
            entry["pending"] = pending
        else:
            entry.pop("pending", None)
        if not entry:
            state["databases"].pop(key, None)
        _write_atomic(path, state)
        return True