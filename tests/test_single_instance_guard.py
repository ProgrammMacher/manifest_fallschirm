"""Tests für den Single-Instance-Guard (Named Mutex + Handoff)."""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import types
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from app.helpers import single_instance
from app.helpers.single_instance import (
    InstanceGuard,
    acquire_instance_guard,
    handoff_to_existing_instance,
    is_manifest_health_ok,
)

ROOT = Path(__file__).resolve().parents[1]
GLOBAL_PREFIX = "Global\\MANIFeST-OU-Server-5000-"


def _unique_name() -> str:
    return rf"Local\MANIFeST-OU-Test-{uuid.uuid4().hex}"


class _HealthHandler(BaseHTTPRequestHandler):
    payload = b'{"ok": true}'
    status = 200

    def do_GET(self):  # noqa: N802 (http.server API)
        body = self.payload
        self.send_response(self.status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        return


@pytest.fixture
def health_server():
    created = []

    def factory(handler_cls=_HealthHandler):
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        created.append(server)
        port = server.server_address[1]
        return f"http://127.0.0.1:{port}/pwa/health"

    yield factory
    for server in created:
        server.shutdown()
        server.server_close()


def test_guard_acquire_release_cycle():
    name = _unique_name()
    first = InstanceGuard(name, allow_local_fallback=False)
    second = InstanceGuard(name, allow_local_fallback=False)

    assert first.acquire() is True
    assert first.acquired is True
    try:
        assert second.acquire() is False
        assert second.acquired is False
    finally:
        first.release()

    third = InstanceGuard(name, allow_local_fallback=False)
    assert third.acquire() is True
    third.release()
    third.release()  # idempotent


def test_guard_describe_existing_contains_name():
    guard = InstanceGuard(_unique_name(), allow_local_fallback=False)
    assert "Named-Mutex" in guard.describe_existing()


def test_scope_names_are_stable_and_distinct(tmp_path):
    first = acquire_instance_guard(str(tmp_path / "home-a"))
    second = acquire_instance_guard(str(tmp_path / "home-a"))
    other = acquire_instance_guard(str(tmp_path / "home-b"))

    assert first.name == second.name
    assert first.name != other.name
    assert first.name.startswith(GLOBAL_PREFIX)
    assert len(first.name) > len(GLOBAL_PREFIX)


def test_non_windows_is_noop(monkeypatch):
    guard = InstanceGuard(_unique_name(), allow_local_fallback=False)
    monkeypatch.setattr(single_instance, "os", types.SimpleNamespace(name="posix"))
    assert guard.acquire() is True
    assert guard.acquired is True
    guard.release()


def test_guard_blocks_second_process(tmp_path):
    name = _unique_name()
    ready = tmp_path / "ready.txt"
    stop = tmp_path / "stop.txt"
    child_code = (
        "import os, sys, time\n"
        "from app.helpers.single_instance import InstanceGuard\n"
        "guard = InstanceGuard(sys.argv[1], allow_local_fallback=False)\n"
        "ok = guard.acquire()\n"
        "open(sys.argv[2], 'w', encoding='utf-8').write('1' if ok else '0')\n"
        "while not os.path.exists(sys.argv[3]):\n"
        "    time.sleep(0.05)\n"
        "guard.release()\n"
    )
    env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
    child = subprocess.Popen(
        [sys.executable, "-B", "-c", child_code, name, str(ready), str(stop)],
        cwd=str(tmp_path),
        env=env,
    )
    parent = InstanceGuard(name, allow_local_fallback=False)
    try:
        deadline = time.time() + 15
        while not ready.exists() and time.time() < deadline:
            time.sleep(0.05)
        assert ready.read_text(encoding="utf-8") == "1"
        assert parent.acquire() is False
        stop.write_text("stop", encoding="utf-8")
        child.wait(timeout=15)
        assert child.returncode == 0
        assert parent.acquire() is True
    finally:
        parent.release()
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=5)


def test_guard_allows_restart_after_hard_process_kill(tmp_path):
    name = _unique_name()
    ready = tmp_path / "ready.txt"
    child_code = (
        "import os, sys, time\n"
        "from app.helpers.single_instance import InstanceGuard\n"
        "guard = InstanceGuard(sys.argv[1], allow_local_fallback=False)\n"
        "guard.acquire()\n"
        "open(sys.argv[2], 'w', encoding='utf-8').write('1')\n"
        "time.sleep(30)\n"
    )
    env = {**os.environ, "PYTHONPATH": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
    child = subprocess.Popen(
        [sys.executable, "-B", "-c", child_code, name, str(ready)],
        cwd=str(tmp_path),
        env=env,
    )
    try:
        deadline = time.time() + 15
        while not ready.exists() and time.time() < deadline:
            time.sleep(0.05)
        assert ready.exists()
        child.kill()
        child.wait(timeout=15)
    finally:
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=5)

    guard = InstanceGuard(name, allow_local_fallback=False)
    deadline = time.time() + 10
    while time.time() < deadline:
        if guard.acquire():
            break
        time.sleep(0.1)
    assert guard.acquired is True
    guard.release()


def test_health_check_true_for_ok_payload(health_server):
    assert is_manifest_health_ok(health_server(), timeout=1.0) is True


def test_health_check_false_for_error_status(health_server):
    class _ErrorHandler(_HealthHandler):
        status = 500

    assert is_manifest_health_ok(health_server(_ErrorHandler), timeout=1.0) is False


def test_health_check_false_for_ok_false(health_server):
    class _NotOkHandler(_HealthHandler):
        payload = b'{"ok": false}'

    assert is_manifest_health_ok(health_server(_NotOkHandler), timeout=1.0) is False


def test_health_check_false_when_nothing_listens():
    assert is_manifest_health_ok("http://127.0.0.1:1/pwa/health", timeout=0.3) is False


def test_handoff_opens_browser_for_healthy_instance(health_server, monkeypatch):
    url = health_server()
    opened, errors = [], []
    monkeypatch.setattr(
        single_instance, "_open_url", lambda target: opened.append(target) or True
    )
    monkeypatch.setattr(
        single_instance, "_show_error", lambda message, title="": errors.append(message)
    )

    assert handoff_to_existing_instance("http://localhost:5000/pwa", url) == 0
    assert opened == ["http://localhost:5000/pwa"]
    assert errors == []


def test_handoff_reports_unreachable_instance(health_server, monkeypatch):
    opened, errors = [], []
    monkeypatch.setattr(
        single_instance, "_open_url", lambda target: opened.append(target) or True
    )
    monkeypatch.setattr(
        single_instance, "_show_error", lambda message, title="": errors.append(message)
    )

    assert (
        handoff_to_existing_instance(
            "http://localhost:5000/pwa",
            "http://127.0.0.1:1/pwa/health",
            timeout=0.3,
        )
        == 2
    )
    assert opened == []
    assert errors and "läuft bereits" in errors[0]


def test_handoff_reports_browser_failure(health_server, monkeypatch):
    url = health_server()
    errors = []
    monkeypatch.setattr(single_instance, "_open_url", lambda target: False)
    monkeypatch.setattr(
        single_instance, "_show_error", lambda message, title="": errors.append(message)
    )

    assert handoff_to_existing_instance("http://localhost:5000/pwa", url) == 2
    assert errors and "Browser" in errors[0]
